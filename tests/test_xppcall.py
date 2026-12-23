"""
Tests for xppcall.py. Run with: python3 -m pytest
Tests that solve a model need XPPAUT version 8 (see the XPPAUT environment
variable in the README) and are skipped without it.
"""
import os
import re
import shutil
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import xppcall
from xppcall import (XPPError, merge_edits, read_inits, read_numerics,
                     read_pars, text_to_values, values_to_text, xpprun)

ROOT = os.path.join(os.path.dirname(__file__), '..')


def have_xpp8():
    program = shutil.which(os.environ.get('XPPAUT') or 'xppaut')
    if program is None:
        return False
    out = subprocess.run([program, '-version'], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    found = re.search(rb'XPPAUT Version (\d+)', out.stdout)
    return found is not None and int(found.group(1)) >= 8


needs_xpp = pytest.mark.skipif(not have_xpp8(), reason='needs XPPAUT 8')

DECAY = """# comment, par z=9
dx/dt = -a*x
y' = b
aux total2 = x+y
par a=1, b=2
init x=1
@ total=1,dt=.1,meth=euler
done
par late=3
"""


@pytest.fixture
def model(tmp_path):
    def write(text, name='model.ode'):
        path = tmp_path / name
        path.write_text(text)
        return str(path)
    return write


# reading a model

def test_read():
    assert read_pars(DECAY) == {'a': '1', 'b': '2'}
    assert read_inits(DECAY) == {'x': '1'}
    assert read_numerics(DECAY) == {'total': '1', 'dt': '.1', 'meth': 'euler'}


def test_read_other_forms():
    text = ("p A = 1e-3 b=-2 # c=3\nparam d=4, \\\n  e=5\n!f=2*a\n"
            "i x=1\nX2(0) = 7\np1=6\ninit=3\n")
    assert read_pars(text) == {'a': '1e-3', 'b': '-2', 'd': '4', 'e': '5'}
    assert read_inits(text) == {'x': '1', 'x2': '7'}


def test_read_example_files():
    for name in ('lamom.ode', 'simple.ode', 'simple_for_testing.ode'):
        text = xppcall.read_text(os.path.join(ROOT, name))
        assert 'q' in read_pars(text)
        assert read_inits(text) and read_numerics(text)


# the text boxes

def test_text_to_values():
    assert text_to_values('') == {}
    assert text_to_values('q=2\n\n R = 1.1 ,s=3 t=4\n') == {
        'q': '2', 'r': '1.1', 's': '3', 't': '4'}
    values = {'a': '1', 'meth': 'euler'}
    assert text_to_values(values_to_text(values)) == values


@pytest.mark.parametrize('text', ['q', 'q=', '=2', 'a=1=2', '2a=1',
                                  'a=1 foo'])
def test_text_to_values_bad(text):
    with pytest.raises(ValueError, match='name=value'):
        text_to_values(text)


def test_merge_edits():
    old = {'a': '1', 'b': '2', 'gone': '3'}
    new = {'a': '10', 'b': '2', 'c': '4'}
    box = {'a': '5', 'b': '6', 'gone': '3', 'typed': '7'}
    assert merge_edits(old, new, box) == {
        'a': '10', 'b': '6', 'typed': '7', 'c': '4'}


# running XPP

@needs_xpp
def test_run_unchanged(model):
    path = model(DECAY)
    result = xpprun(path)
    assert result.names == ['x', 'y', 'total2']
    assert result.data.shape == (11, 4)
    assert result.warnings == []
    # the Euler method gives (1 - a*dt)^n
    assert np.allclose(result.data[:, 1], 0.9 ** np.arange(11))
    assert os.listdir(os.path.dirname(path)) == ['model.ode']


@needs_xpp
def test_run_changed(model):
    path = model(DECAY)
    # y has no initial condition in the model
    result = xpprun(path, parameters={'a': '0'}, inits={'x': 3, 'Y': '-1'},
                    options={'total': '2'})
    assert np.allclose(result.data[-1], [2, 3, 3, 6])
    with open(path) as f:
        assert f.read() == DECAY


@needs_xpp
def test_run_edited_text(model):
    result = xpprun(model(DECAY), text=DECAY.replace("y' = b", "y' = 5"))
    assert np.isclose(result.data[-1, 2], 5)


@needs_xpp
def test_maxstor_option(model):
    result = xpprun(model("x'=-x\ninit x=1\n@ dt=.1\ndone\n"),
                    options={'total': '600', 'maxstor': '9000'})
    assert len(result.data) == 6001


@needs_xpp
def test_derived_parameter(model):
    text = "par a=1\n!c=2*a\nx'=c\ninit x=0\n@ total=1\ndone\n"
    result = xpprun(model(text), parameters={'a': '5'})
    assert np.isclose(result.data[-1, 1], 10)


@needs_xpp
def test_arrays_and_map(model):
    text = "x[1..3]'=-x[j]\ninit x[1..3]=1\n@ total=1\ndone\n"
    result = xpprun(model(text), inits={'x2': '5'})
    assert result.names == ['x1', 'x2', 'x3']
    assert list(result.data[0]) == [0, 1, 5, 1]
    text = "x(t+1)=2*x\ninit x=1\n@ total=3,meth=discrete\ndone\n"
    assert list(xpprun(model(text)).data[:, 1]) == [1, 2, 4, 8]


@needs_xpp
def test_only_keeps_time(model):
    result = xpprun(model("only x\n" + DECAY))
    assert result.names == ['x', 'y', 'total2']
    assert result.data[-1, 0] == 1


@needs_xpp
def test_data_file_and_spaces(tmp_path):
    folder = tmp_path / 'my models; echo'
    folder.mkdir()
    (folder / 'w.tab').write_text('3\n0\n2\n1\n2\n3\n')
    path = folder / 'it is $HOME.ode'
    path.write_text("table w w.tab\nx'=w(t)\n@ total=1\ndone\n")
    assert np.isclose(xpprun(str(path)).data[-1, 1], 1.5)


@needs_xpp
def test_warnings(model):
    result = xpprun(model("x'=x^2\ninit x=1\n@ total=5\ndone\n"),
                    inits={'nope': '1'})
    assert any('nope' in w for w in result.warnings)
    assert any('out of bounds' in w for w in result.warnings)


@needs_xpp
def test_errors(model):
    path = model(DECAY)
    with pytest.raises(ValueError, match='not a number'):
        xpprun(path, parameters={'a': 'foo'})
    with pytest.raises(ValueError, match='no parameter named nope'):
        xpprun(path, parameters={'nope': '1'})
    with pytest.raises(ValueError, match='Too many'):
        xpprun(path, inits={'x%d' % i: '1' for i in range(300)})
    with pytest.raises(XPPError, match='ERROR compiling'):
        xpprun(path, text="x'=-zz*x\ndone\n")
    ranged = "@ range=1,rangeover=a,rangestep=2,rangelow=0,rangehigh=1\n"
    with pytest.raises(XPPError, match='range=0'):
        xpprun(path, text=ranged + DECAY)
    assert len(xpprun(path, text=ranged + DECAY,
                      options={'range': '0'}).data) == 11


def test_xpp_missing_or_old(model, tmp_path):
    path = model(DECAY)
    with pytest.raises(XPPError, match='Could not find'):
        xpprun(path, xppname='no-such-xpp')
    old = tmp_path / 'xpp6'
    old.write_text('#!/bin/sh\necho "XPPAUT 6.11 Copyright (C) 2002-2011"\n')
    old.chmod(0o755)
    with pytest.raises(XPPError, match='version 8 is needed'):
        xpprun(path, xppname=str(old))
