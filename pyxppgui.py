#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A GUI for XPPAUT version 8 with graphs drawn by matplotlib.

Usage: python3 pyxppgui.py [file.ode]
"""

import os
import sys

import wx
import matplotlib
matplotlib.use('WXAgg')
from matplotlib.backends.backend_wxagg import (FigureCanvasWxAgg,
                                               NavigationToolbar2WxAgg)
from matplotlib.figure import Figure

from xppcall import (XPPError, merge_edits, read_inits, read_numerics,
                     read_pars, read_text, text_to_values, values_to_text,
                     xpprun)

# plot style name -> (line style, marker, marker size)
STYLES = {'Continuous': ('-', '', 1),
          'Discrete': ('', 'o', 3),
          'Mixed': ('-', 'o', 5),
          '--': ('--', '', 1),
          '-.': ('-.', '', 1)}

COLORS = ['Blue', 'Green', 'Red', 'Orange']


class PlotPanel(wx.Panel):
    """A matplotlib figure with one curve, and its toolbar."""

    def __init__(self, parent):
        wx.Panel.__init__(self, parent, -1)

        self.fig = Figure(layout='tight')
        self.ax = self.fig.add_subplot(111)
        self.line, = self.ax.plot([], [], linewidth=2)

        self.canvas = FigureCanvasWxAgg(self, -1, self.fig)
        # its minimum is its first size, so the graph would be cut off in a
        # smaller window
        self.canvas.SetMinSize((100, 100))
        self.toolbar = NavigationToolbar2WxAgg(self.canvas)
        self.toolbar.Realize()

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.canvas, 1, wx.EXPAND)
        sizer.Add(self.toolbar, 0, wx.EXPAND)
        self.SetSizer(sizer)

    def draw(self, x, y, xlabel, ylabel, style, color, fit=False):
        """
        Draw y against x. Limits that the user set by zooming are kept, unless
        fit is True.
        """
        ls, marker, markersize = STYLES[style]
        self.line.set_data(x, y)
        self.line.set_linestyle(ls)
        self.line.set_marker(marker)
        self.line.set_markersize(markersize)
        self.line.set_color(color.lower())
        self.ax.set_xlabel(xlabel)
        self.ax.set_ylabel(ylabel)

        self.ax.relim()
        if fit:
            self.ax.autoscale(True)
            # forget earlier zooms, so that Home returns to this view
            self.toolbar.update()
        self.ax.autoscale_view()
        self.canvas.draw()


class MainFrame(wx.Frame):
    def __init__(self, parent):
        wx.Frame.__init__(self, parent, title='pyxppgui', size=(800, 650))

        self.fullname = ''      # path of the loaded file
        self.loaded_text = ''   # equations that the other boxes agree with
        self.result = None      # what xpprun returned last
        self.undo_list = []     # states of the text boxes, see GetState

        self.m_notebook1 = wx.Notebook(self)
        self.m_notebook1.AddPage(self.MakeEquationsPage(), 'Equations', True)
        self.m_notebook1.AddPage(self.MakeOutputPage(), 'Output')
        self.m_notebook1.AddPage(self.MakeGraphsPage(), 'Graphs')

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.m_notebook1, 1, wx.EXPAND | wx.ALL, 5)
        self.SetSizer(sizer)

        self.CreateStatusBar()
        self.MakeMenus()
        self.Layout()
        self.Show(True)

    ## window contents

    def MakeEquationsPage(self):
        page = wx.Panel(self.m_notebook1)

        self.eqnDisplay = wx.TextCtrl(page, style=wx.TE_MULTILINE)
        self.paramDisplay = wx.TextCtrl(page, style=wx.TE_MULTILINE)
        self.initDisplay = wx.TextCtrl(page, style=wx.TE_MULTILINE)
        self.optDisplay = wx.TextCtrl(page, style=wx.TE_MULTILINE)
        self.boxes = [self.eqnDisplay, self.paramDisplay,
                      self.initDisplay, self.optDisplay]
        # how to read the contents of each box after the first from a model
        self.readers = [read_pars, read_inits, read_numerics]

        grid = wx.GridSizer(2, 2, 0, 0)
        for box, title in zip(self.boxes, ['Equations', 'Parameters',
                                           'Initial Conditions', 'Options']):
            cell = wx.BoxSizer(wx.VERTICAL)
            cell.Add(wx.StaticText(page, label=title), 0, wx.ALL, 5)
            cell.Add(box, 1, wx.ALL | wx.EXPAND, 5)
            grid.Add(cell, 1, wx.EXPAND)
            box.Bind(wx.EVT_TEXT, self.addUndo)

        self.filenameDisplay = wx.StaticText(page, label='No ODE file loaded.')
        self.openButton = wx.Button(page, label='Open...')
        self.runButton = wx.Button(page, label='Run')
        self.openButton.Bind(wx.EVT_BUTTON, self.OnOpen)
        self.runButton.Bind(wx.EVT_BUTTON, self.OnRun)

        bottom = wx.BoxSizer(wx.HORIZONTAL)
        bottom.Add(self.filenameDisplay, 1, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        bottom.Add(self.openButton, 0, wx.ALL, 5)
        bottom.Add(self.runButton, 0, wx.ALL, 5)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(grid, 1, wx.EXPAND)
        sizer.Add(bottom, 0, wx.EXPAND)
        page.SetSizer(sizer)
        return page

    def MakeOutputPage(self):
        page = wx.Panel(self.m_notebook1)
        self.outDisplay = wx.TextCtrl(
            page, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.outDisplay, 1, wx.ALL | wx.EXPAND, 5)
        page.SetSizer(sizer)
        return page

    def MakeGraphsPage(self):
        page = wx.Panel(self.m_notebook1)
        controls = wx.BoxSizer(wx.HORIZONTAL)

        def add_choice(title, choices, handler):
            choice = wx.Choice(page, choices=choices)
            choice.SetSelection(0)
            choice.Bind(wx.EVT_CHOICE, handler)
            controls.Add(wx.StaticText(page, label=title), 0,
                         wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 10)
            controls.Add(choice, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 5)
            return choice

        self.sv_choicex = add_choice('Plot x:', ['-'], self.onVariableSelect)
        self.sv_choicey = add_choice('Plot y:', ['-'], self.onVariableSelect)
        self.style_opts = add_choice('Plot Style:', list(STYLES),
                                     self.onLookSelect)
        self.plt_color_opts = add_choice('Plot Color:', COLORS,
                                         self.onLookSelect)

        self.plotpanel = PlotPanel(page)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(controls, 0, wx.EXPAND | wx.TOP, 5)
        sizer.Add(self.plotpanel, 1, wx.EXPAND | wx.ALL, 5)
        page.SetSizer(sizer)
        return page

    def MakeMenus(self):
        menubar = wx.MenuBar()

        def add_item(menu, item_id, label, hint, handler):
            self.Bind(wx.EVT_MENU, handler, menu.Append(item_id, label, hint))

        filemenu = wx.Menu()
        recent = wx.Menu()
        add_item(filemenu, wx.ID_OPEN, '&Open...\tCtrl+O', 'Open an ODE file',
                 self.OnOpen)
        filemenu.AppendSubMenu(recent, '&Recent Files')
        add_item(filemenu, wx.ID_ANY, 'R&un\tCtrl+R', 'Solve the equations',
                 self.OnRun)
        add_item(filemenu, wx.ID_EXIT, 'E&xit\tCtrl+Q', 'Close the program',
                 self.OnExit)
        menubar.Append(filemenu, '&File')

        editmenu = wx.Menu()
        add_item(editmenu, wx.ID_UNDO, '&Undo\tCtrl+Z', '', self.OnUndo)
        add_item(editmenu, wx.ID_CUT, 'Cu&t\tCtrl+X', '', self.OnClipboard)
        add_item(editmenu, wx.ID_COPY, '&Copy\tCtrl+C', '', self.OnClipboard)
        add_item(editmenu, wx.ID_PASTE, '&Paste\tCtrl+V', '', self.OnClipboard)
        menubar.Append(editmenu, '&Edit')

        windowmenu = wx.Menu()
        add_item(windowmenu, wx.ID_ANY, '&Fit\tCtrl+F',
                 'Fit the graph to the data', self.WindowFit)
        menubar.Append(windowmenu, '&Window')
        self.SetMenuBar(menubar)

        self.config = wx.Config('pyxppgui')
        self.filehistory = wx.FileHistory(9)
        self.filehistory.UseMenu(recent)
        self.filehistory.Load(self.config)
        self.Bind(wx.EVT_MENU_RANGE, self.on_file_history,
                  id=wx.ID_FILE1, id2=wx.ID_FILE9)

    ## files

    def OnExit(self, e):
        self.Close(True)

    def OnOpen(self, e):
        with wx.FileDialog(
                self, 'Choose a file', os.path.dirname(self.fullname),
                wildcard='ODE files (*.ode)|*.ode|All Files (*.*)|*.*',
                style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        self.LoadFile(path)

    def on_file_history(self, e):
        number = e.GetId() - wx.ID_FILE1
        path = self.filehistory.GetHistoryFile(number)
        if not self.LoadFile(path):
            self.filehistory.RemoveFileFromHistory(number)
            self.SaveHistory()

    def SaveHistory(self):
        self.filehistory.Save(self.config)
        self.config.Flush()

    def LoadFile(self, path):
        """Show an ODE file. Return False if it cannot be read."""
        path = os.path.abspath(path)
        try:
            text = read_text(path)
        except OSError as error:
            self.ShowError('Could not open the file.\n\n%s' % error)
            return False

        self.fullname = path
        self.loaded_text = text
        # characters that are not valid UTF-8 cannot be displayed
        shown = text.encode('utf-8', 'replace').decode('utf-8')
        self.SetState([shown] + [values_to_text(read(text))
                                 for read in self.readers])
        self.loaded_text = self.eqnDisplay.GetValue()
        self.undo_list = [self.GetState()]

        # do not show results of the previous model next to this one
        self.result = None
        self.outDisplay.ChangeValue('')
        for choice in (self.sv_choicex, self.sv_choicey):
            choice.SetItems(['-'])
            choice.SetSelection(0)
        self.UpdatePlot(fit=True)

        name = os.path.basename(path)
        self.filenameDisplay.SetLabel('Loaded ' + name)
        self.SetTitle('pyxppgui - ' + name)
        self.SetStatusText('')
        self.filehistory.AddFileToHistory(path)
        self.SaveHistory()
        return True

    ## text boxes

    def GetState(self):
        """Return the text of every box."""
        return [box.GetValue() for box in self.boxes]

    def SetState(self, state):
        """Set the text of every box, without triggering addUndo."""
        for box, text in zip(self.boxes, state):
            if box.GetValue() != text:
                position = box.GetInsertionPoint()
                box.ChangeValue(text)
                box.SetInsertionPoint(min(position, box.GetLastPosition()))

    def addUndo(self, e):
        """Remember the text boxes each time the user changes one."""
        state = self.GetState()
        if not self.undo_list or state != self.undo_list[-1]:
            self.undo_list.append(state)
        e.Skip()

    def OnUndo(self, e):
        """Go back one change, at most to when the file was loaded."""
        if len(self.undo_list) > 1:
            self.undo_list.pop()
            self.SetState(self.undo_list[-1])

    def OnClipboard(self, e):
        """Cut, copy or paste in whichever text box has the cursor."""
        box = wx.Window.FindFocus()
        if isinstance(box, wx.TextEntry):
            {wx.ID_CUT: box.Cut, wx.ID_COPY: box.Copy,
             wx.ID_PASTE: box.Paste}[e.GetId()]()

    def ShowError(self, message):
        wx.MessageBox(message, 'Error', wx.OK | wx.ICON_ERROR, self)

    ## running

    def ReadBoxes(self):
        """
        Return the model and its parameters, initial conditions and options.
        Values that were edited in the equations are first copied to their box.
        Raise ValueError if a box cannot be understood.
        """
        text = self.eqnDisplay.GetValue()
        values = [text_to_values(box.GetValue()) for box in self.boxes[1:]]
        if text != self.loaded_text:
            values = [merge_edits(read(self.loaded_text), read(text), v)
                      for read, v in zip(self.readers, values)]
            self.SetState([text] + [values_to_text(v) for v in values])
            self.loaded_text = text
            if self.GetState() != self.undo_list[-1]:
                self.undo_list.append(self.GetState())
        return [text] + values

    def OnRun(self, e):
        if not self.fullname:
            self.ShowError('Please load an ODE file first.')
            return
        try:
            text, parameters, inits, options = self.ReadBoxes()
            with wx.BusyCursor():
                result = xpprun(self.fullname, text=text, inits=inits,
                                parameters=parameters, options=options)
        except (XPPError, ValueError, OSError) as error:
            self.SetStatusText('Run failed')
            self.ShowError(str(error))
            return

        same_names = (self.result is not None
                      and self.result.names == result.names)
        self.result = result
        self.outDisplay.ChangeValue(
            ' '.join(['t'] + result.names) + '\n' + result.raw)

        if not same_names:
            # plot the first variable against time by default
            for choice, selected in ((self.sv_choicex, 0),
                                     (self.sv_choicey, 1)):
                choice.SetItems(['t'] + result.names)
                choice.SetSelection(selected)
                choice.GetParent().Layout()
        self.UpdatePlot(fit=not same_names)
        self.SetStatusText('; '.join(result.warnings) or 'Run complete')

    ## graph

    def UpdatePlot(self, fit=False):
        x = y = []
        xlabel = ylabel = ''
        if self.result is not None:
            # the menus list t and then the names, the same order as the data
            x = self.result.data[:, self.sv_choicex.GetSelection()]
            y = self.result.data[:, self.sv_choicey.GetSelection()]
            xlabel = self.sv_choicex.GetStringSelection()
            ylabel = self.sv_choicey.GetStringSelection()
        self.plotpanel.draw(x, y, xlabel, ylabel,
                            self.style_opts.GetStringSelection(),
                            self.plt_color_opts.GetStringSelection(), fit)

    def onVariableSelect(self, e):
        self.UpdatePlot(fit=True)

    def onLookSelect(self, e):
        self.UpdatePlot()

    def WindowFit(self, e):
        self.UpdatePlot(fit=True)


def main():
    app = wx.App()
    frame = MainFrame(None)
    if len(sys.argv) > 1:
        frame.LoadFile(sys.argv[1])
    app.MainLoop()


if __name__ == '__main__':
    main()
