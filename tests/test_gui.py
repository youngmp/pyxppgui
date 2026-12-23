"""
Tests for the window itself. They need wxPython, matplotlib, a display and
XPPAUT version 8, and are skipped otherwise. Without a screen, run:
xvfb-run -a -s -noreset python3 -m pytest
(-noreset stops Xvfb from restarting just as wxPython connects to it)
"""
import os
import sys

import numpy as np
import pytest

wx = pytest.importorskip('wx')
pytest.importorskip('matplotlib')
sys.path.insert(0, os.path.dirname(__file__))
from test_xppcall import DECAY, ROOT, have_xpp8

if not have_xpp8():
    pytest.skip('needs XPPAUT 8', allow_module_level=True)
if sys.platform.startswith('linux') and not (
        os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
    pytest.skip('needs a display', allow_module_level=True)

import pyxppgui


@pytest.fixture(scope='module')
def app():
    return wx.App()


@pytest.fixture
def frame(app, tmp_path, monkeypatch):
    # keep the user's own list of recent files out of the tests
    monkeypatch.setattr(pyxppgui.wx, 'Config', lambda name: wx.FileConfig(
        name, localFilename=str(tmp_path / 'config')))
    frame = pyxppgui.MainFrame(None)
    frame.errors = []
    monkeypatch.setattr(frame, 'ShowError', frame.errors.append)
    yield frame
    frame.Destroy()
    wx.Yield()


@pytest.fixture
def model(tmp_path):
    path = tmp_path / 'model.ode'
    path.write_text(DECAY)
    return str(path)


def click(button):
    event = wx.CommandEvent(wx.wxEVT_BUTTON, button.GetId())
    event.SetEventObject(button)
    button.ProcessWindowEvent(event)


def choose(choice, name):
    assert choice.SetStringSelection(name)
    event = wx.CommandEvent(wx.wxEVT_CHOICE, choice.GetId())
    event.SetEventObject(choice)
    choice.ProcessWindowEvent(event)


def menu(frame, item_id):
    frame.ProcessWindowEvent(wx.CommandEvent(wx.wxEVT_MENU, item_id))


def curve(frame):
    return frame.plotpanel.line.get_data()


def test_nothing_loaded(frame):
    click(frame.runButton)
    assert 'load an ODE file' in frame.errors[0]
    menu(frame, wx.ID_UNDO)
    frame.WindowFit(None)
    choose(frame.plt_color_opts, 'Red')
    choose(frame.sv_choicex, '-')


def test_example_files(frame):
    for name in ('lamom.ode', 'simple.ode', 'simple_for_testing.ode'):
        assert frame.LoadFile(os.path.join(ROOT, name))
        click(frame.runButton)
        assert frame.errors == []
        assert len(curve(frame)[0]) > 600
        assert len(frame.sv_choicey.GetItems()) == 3


def test_run_with_box_values(frame, model):
    frame.LoadFile(model)
    assert frame.paramDisplay.GetValue() == 'a=1\nb=2'
    frame.paramDisplay.SetValue('a=0\nb=1\n')
    frame.initDisplay.SetValue('x=4\ny=1')
    click(frame.runButton)
    assert frame.errors == []
    assert np.allclose(frame.result.data[-1], [1, 4, 2, 6])
    assert frame.outDisplay.GetValue().startswith('t x y total2\n0 4 1 5')
    # y was not in the file; a value the model does not know is only reported
    frame.initDisplay.SetValue('x=4, z=1')
    click(frame.runButton)
    assert frame.errors == [] and "'z'" in frame.GetStatusBar().GetStatusText()


def test_bad_values_are_reported(frame, model):
    frame.LoadFile(model)
    for text in ('a=', 'a', 'a=foo', 'nope=1'):
        frame.paramDisplay.SetValue(text)
        click(frame.runButton)
    assert len(frame.errors) == 4
    assert frame.result is None


def test_edit_equations(frame, model):
    frame.LoadFile(model)
    frame.paramDisplay.SetValue('a=0\nb=2')
    frame.eqnDisplay.SetValue(
        DECAY.replace('b=2', 'b=7').replace("y' = b", "y' = b\nz'=1"))
    click(frame.runButton)
    # b was changed in the equations, a in its own box
    assert frame.paramDisplay.GetValue() == 'a=0\nb=7'
    assert frame.sv_choicex.GetItems() == ['t', 'x', 'y', 'z', 'total2']
    assert np.allclose(frame.result.data[-1, 1:], [1, 7, 1, 8])


def test_undo(frame, model):
    frame.LoadFile(model)
    loaded = frame.GetState()
    frame.paramDisplay.SetValue('a=3')
    frame.initDisplay.SetValue('x=3')
    click(frame.runButton)
    menu(frame, wx.ID_UNDO)
    assert frame.initDisplay.GetValue() == 'x=1'
    assert frame.paramDisplay.GetValue() == 'a=3'
    for _ in range(3):
        menu(frame, wx.ID_UNDO)
        assert frame.GetState() == loaded
    frame.optDisplay.SetValue('total=2')
    menu(frame, wx.ID_UNDO)
    assert frame.GetState() == loaded


def test_plot_menus(frame, model):
    frame.LoadFile(model)
    click(frame.runButton)
    t, x, y, total = frame.result.data.T
    choose(frame.sv_choicex, 'x')
    choose(frame.sv_choicey, 'total2')
    assert np.array_equal(curve(frame), [x, total])
    ax = frame.plotpanel.ax
    assert (ax.get_xlabel(), ax.get_ylabel()) == ('x', 'total2')

    for name, (ls, marker, _) in pyxppgui.STYLES.items():
        choose(frame.style_opts, name)
        line = frame.plotpanel.line
        assert line.get_marker() == marker
        assert line.get_linestyle() == (ls or 'None')
    for name in pyxppgui.COLORS:
        choose(frame.plt_color_opts, name)
        assert frame.plotpanel.line.get_color() == name.lower()

    # a second run keeps the selection
    frame.paramDisplay.SetValue('a=2\nb=2')
    click(frame.runButton)
    assert np.array_equal(curve(frame)[0], frame.result.data[:, 1])


def test_fit(frame, model):
    frame.LoadFile(model)
    click(frame.runButton)
    ax = frame.plotpanel.ax
    ax.set_xlim(0.4, 0.5)
    choose(frame.style_opts, 'Discrete')
    assert ax.get_xlim() == (0.4, 0.5)
    frame.WindowFit(None)
    assert ax.get_xlim()[0] <= 0 and ax.get_xlim()[1] >= 1
    # the graph keeps following the data after a fit
    frame.optDisplay.SetValue('total=5')
    click(frame.runButton)
    assert ax.get_xlim()[1] >= 5


def test_open_second_file(frame, model):
    frame.LoadFile(model)
    click(frame.runButton)
    frame.LoadFile(os.path.join(ROOT, 'simple.ode'))
    assert frame.result is None and len(curve(frame)[0]) == 0
    assert frame.sv_choicey.GetItems() == ['-']
    click(frame.runButton)
    assert frame.sv_choicey.GetItems() == ['t', 'u', 'v']


def test_recent_files(frame, model):
    frame.LoadFile(model)
    frame.LoadFile(os.path.join(ROOT, 'simple.ode'))
    menu(frame, wx.ID_FILE2)
    assert frame.fullname == model
    os.remove(model)
    menu(frame, wx.ID_FILE1)
    assert 'Could not open' in frame.errors[0]
    assert frame.filehistory.GetCount() == 1


def test_file_that_is_not_utf8(frame, tmp_path):
    path = tmp_path / 'old.ode'
    path.write_bytes(b"# caf\xe9\r\nx'=-x\r\ninit x=1\r\n@ total=1\r\ndone\r\n")
    frame.LoadFile(str(path))
    click(frame.runButton)
    assert frame.errors == [] and frame.result.names == ['x']


def test_resize(frame, model):
    frame.m_notebook1.SetSelection(2)

    def canvas_size(window_size):
        frame.SetSize(window_size)
        # the window system answers some time later
        for _ in range(20):
            wx.MilliSleep(20)
            wx.Yield()
        size = frame.plotpanel.canvas.GetSize()
        # the graph fills the canvas exactly, so nothing is cut off
        assert np.allclose(frame.plotpanel.fig.bbox.size, size)
        return size

    small = canvas_size((600, 500))
    large = canvas_size((1000, 800))
    assert large[0] > small[0] + 300 and large[1] > small[1] + 200
