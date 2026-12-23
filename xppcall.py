# -*- coding: utf-8 -*-
"""
Run XPPAUT version 8 without its own window and read back the result.

Based on Py_XPPCALL by Ilya Prokin. Since changed: Python 3 and XPP 8 only, and
the user's ODE file is never rewritten. XPP itself applies changed values.

How values reach XPP:
  options                 '@ name=value' lines added to a temporary copy of the
                          model. '-with' is not used for these because XPP
                          crashes on some options there (e.g. maxstor).
  parameters and inits    XPP's '-with' argument, only for values that differ
                          from the model. XPP can hold 1023 characters there.
"""

# (ɔ) Py_XPPCALL - a python binding to amazing XPPAUT
#
#     Copyright 2015 Ilya Prokin
#     https://sites.google.com/site/ilyaprokin/
#
#     This program is free software: you can redistribute it and/or modify
#     it under the terms of the GNU General Public License as published by
#     the Free Software Foundation, either version 3 of the License, or
#     (at your option) any later version.
#
#     This program is distributed in the hope that it will be useful,
#     but WITHOUT ANY WARRANTY; without even the implied warranty of
#     MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#     GNU General Public License for more details.
#
#     You should have received a copy of the GNU General Public License
#     along with this program.  If not, see <http://www.gnu.org/licenses/>

import io
import os
import re
import subprocess
import tempfile
from collections import namedtuple

import numpy as np

# XPP copies the '-with' argument into a 1024 byte buffer without checking it.
MAX_WITH = 1023

_ASSIGNMENT = re.compile(r'([A-Za-z_]\w*)\s*=\s*([^\s,=]+)')
# XPP looks only at the first letter of a command: P(ar), I(nit), D(one).
_COMMAND = re.compile(r'\s*([pid])[a-z]*(?:\s+(?![=\s])(.*))?$', re.I | re.S)
_ONLY = re.compile(r'\s*on[a-z]*\s+[^=\s]', re.I)
_INITIAL_VALUE = re.compile(r'\s*([A-Za-z_]\w*)\s*\(\s*0\s*\)\s*=(.+)$', re.S)
_NOT_RECOGNIZED = re.compile(r'!! Option (\S+) not recognized')


class XPPError(Exception):
    """XPP could not be started, or it did not produce a solution."""


# data:     array, column 0 is time and column i+1 belongs to names[i]
# names:    lower case names of the variables and auxiliary quantities
# raw:      the text of XPP's output file
# warnings: list of messages, empty if all went well
Result = namedtuple('Result', 'data names raw warnings')


def _statements(text):
    """
    Yield (line number, statement) up to the 'done' line, with continued lines
    joined and comments removed. The 'done' line itself is the last item.
    """
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        start, statement = i, lines[i]
        while statement.endswith('\\') and i + 1 < len(lines):
            i += 1
            statement = statement[:-1] + ' ' + lines[i]
        i += 1
        if statement.startswith(('#', '"')):
            continue
        statement = statement.split('#')[0].rstrip()
        yield start, statement
        if _command(statement)[0] == 'd':
            return


def _command(statement):
    """Return (first letter, rest) of a par, init or done line."""
    match = _COMMAND.match(statement)
    if match is None:
        return None, ''
    return match.group(1).lower(), match.group(2) or ''


def _assignments(text):
    return {name.lower(): value for name, value in _ASSIGNMENT.findall(text)}


def read_pars(text):
    """Return the parameters of an ODE model as {name: value}, all strings."""
    pars = {}
    for _, statement in _statements(text):
        letter, rest = _command(statement)
        if letter == 'p':
            pars.update(_assignments(rest))
    return pars


def read_inits(text):
    """
    Return the initial conditions as {name: value}, all strings. Both
    'init x=1' and 'x(0)=1' are read; arrays such as x[1..5] are not.
    """
    inits = {}
    for _, statement in _statements(text):
        letter, rest = _command(statement)
        if letter == 'i':
            inits.update(_assignments(rest))
        else:
            match = _INITIAL_VALUE.match(statement)
            if match:
                inits[match.group(1).lower()] = match.group(2).replace(' ', '')
    return inits


def read_numerics(text):
    """Return the '@' options as {name: value}, all strings."""
    opts = {}
    for _, statement in _statements(text):
        if statement.startswith('@'):
            opts.update(_assignments(statement))
    return opts


def values_to_text(values):
    """Convert {'g': 10, 'n': 2} to 'g=10\\nn=2'."""
    return '\n'.join('%s=%s' % item for item in values.items())


def text_to_values(text):
    """
    Convert 'g=10\\nn=2' or 'g=10, n = 2' to {'g': '10', 'n': '2'}.
    Raise ValueError on anything that is not name=value.
    """
    values = {}
    for item in re.split(r'[\s,;]+', re.sub(r'\s*=\s*', '=', text)):
        if not item:
            continue
        name, _, value = item.partition('=')
        if not re.fullmatch(r'[A-Za-z_]\w*', name) or not value or '=' in value:
            raise ValueError("Expected name=value but found '%s'." % item)
        values[name.lower()] = value
    return values


def merge_edits(old, new, values):
    """
    Return values after applying to it whatever changed between old and new.
    Used when the equations are edited: a value changed there wins, and every
    other value keeps what the user typed in its own box.
    """
    merged = {k: v for k, v in values.items() if k in new or k not in old}
    merged.update({k: v for k, v in new.items() if old.get(k) != v})
    return merged


def _prepare(text, options):
    """
    Return the model with '@ name=value' lines added before 'done', and without
    'only' lines, which would make XPP leave out columns, even time.
    """
    lines = text.splitlines()
    end = len(lines)
    for number, statement in _statements(text):
        if _command(statement)[0] == 'd':
            end = number
        elif _ONLY.match(statement):
            lines[number] = '# ' + lines[number]
    lines[end:end] = ['@ %s=%s' % item for item in options.items()]
    return '\n'.join(lines) + '\n'


def _changed(values, original, kind):
    """Return the 'name=value' strings for values that differ from original."""
    changed = []
    for name, value in values.items():
        if str(value) == original.get(name):
            continue
        try:
            float(value)
        except ValueError:
            # XPP would silently read this as 0
            raise ValueError("%s %s=%s is not a number." % (kind, name, value))
        changed.append('%s=%s' % (name, value))
    return changed


def _call(command, folder, outputpath):
    """Run XPP and return what it prints."""
    try:
        done = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except FileNotFoundError:
        raise XPPError("Could not find '%s'. Install XPPAUT version 8, or set "
                       "the environment variable XPPAUT to its path."
                       % command[0])
    except OSError as error:
        raise XPPError("Could not start '%s': %s" % (command[0], error))

    # XPP starts its messages with the output path, without a line break
    log = done.stdout.decode('utf-8', 'replace').replace(outputpath, '')
    version = re.search(r'XPPAUT (\d+)[.\d]* Copyright', log)
    if ('Problem reading option' in log
            or (version and int(version.group(1)) < 8)):
        raise XPPError("'%s' is too old. XPPAUT version 8 is needed."
                       % command[0])
    if os.path.isfile(outputpath + '.0'):
        raise XPPError("This model asks for a range of runs, which cannot be "
                       "shown here. Add range=0 to the options.")
    if not os.path.isfile(outputpath) or not os.path.getsize(outputpath):
        message = [line for line in log.splitlines() if line.strip()][-8:]
        if done.returncode < 0:
            message.append('XPP crashed (signal %d).' % -done.returncode)
        raise XPPError("XPP did not produce any output.\n\n"
                       + '\n'.join(message))
    return log


def xpprun(filepath, text=None, parameters=None, inits=None, options=None,
           xppname=None):
    """
    Solve an ODE model with XPP and return a Result.

    filepath   - path to the ODE file. Data files named in the model are looked
                 up in its folder.
    text       - the model itself, if it differs from what is in the file
    parameters, inits, options - {name: value} to use instead of the values in
                 the model
    xppname    - the XPP program. Default: environment variable XPPAUT, or else
                 'xppaut'

    Raises XPPError if XPP fails, and ValueError if a value cannot be used.

    Ex.: r = xpprun('simple.ode', parameters={'q': 2}, options={'total': 10})
         plt.plot(r.data[:, 0], r.data[:, 1 + r.names.index('u')])
    """
    xppname = xppname or os.environ.get('XPPAUT') or 'xppaut'
    if text is None:
        text = read_text(filepath)
    parameters = {k.lower(): v for k, v in (parameters or {}).items()}
    inits = {k.lower(): v for k, v in (inits or {}).items()}

    changed = (_changed(parameters, read_pars(text), 'Parameter')
               + _changed(inits, read_inits(text), 'Initial condition'))
    with_arg = ';'.join(changed)
    if len(with_arg) > MAX_WITH:
        raise ValueError("Too many changed values for XPP to accept at once. "
                         "Put some of them in the equations instead.")

    folder = os.path.dirname(os.path.abspath(filepath))
    with tempfile.TemporaryDirectory(prefix='pyxppgui') as tmp:
        # the extension is kept because XPP treats .dis files as discrete
        model = os.path.join(tmp, 'model' + os.path.splitext(filepath)[1])
        with open(model, 'w', encoding='utf-8',
                  errors='surrogateescape') as f:
            f.write(_prepare(text, options or {}))

        command = [xppname, model, '-silent', '-runnow']
        if with_arg:
            command += ['-with', with_arg]

        output = os.path.join(tmp, 'output.dat')
        log = _call(command + ['-outfile', output], folder, output)
        with open(output) as f:
            raw = f.read()

        # XPP lists the name of every output column when asked for the inits
        query = os.path.join(tmp, 'names.dat')
        _call(command + ['-qics', '-outfile', query], folder, query)
        with open(query) as f:
            names = [line.split()[0].lower() for line in f
                     if line.strip() and not line.startswith('#')]

    unknown = [name.lower() for name in _NOT_RECOGNIZED.findall(log)]
    bad = [name for name in parameters if name in unknown]
    if bad:
        raise ValueError("The model has no parameter named %s."
                         % ', '.join(bad))

    warnings = ["'%s' is not in the model and was ignored" % name
                for name in dict.fromkeys(unknown)]
    warnings += [line.strip() for line in log.splitlines()
                 if 'out of bounds' in line]

    data = np.loadtxt(io.StringIO(raw), ndmin=2)
    return Result(data, names, raw, warnings)


def read_text(filepath):
    """Read an ODE file. Old files are often not valid UTF-8."""
    with open(filepath, encoding='utf-8', errors='surrogateescape') as f:
        return f.read()
