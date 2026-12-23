# pyxppgui

A Python GUI for XPP with graphical output with matplotlib.

The current plan is to roughly follow the layout of this excellent web-based xpp interface https://github.com/m1so/xpp-web

## Requirements

- XPPAUT version 8 (https://github.com/Ermentrout/xppaut). Older versions do not work. Some Linux distributions still package version 6.
- Python 3 with wxPython 4, matplotlib 3.5 or later, and numpy

`xppcall.py` is based on https://github.com/iprokin/Py_XPPCALL.

## Use

```
python3 pyxppgui.py [file.ode]
```

If `xppaut` is not on your path, or that name is an older version, give the path to version 8:

```
XPPAUT=/path/to/xppaut python3 pyxppgui.py
```

Run uses what is in the four text boxes and never changes your ODE file. If you edit a value in the equations, its own box is updated when you press Run. Models that ask for a range of runs (`@ range=1`) need `range=0` in the options.

## Tests

```
python3 -m pytest
```

Tests that need XPPAUT 8 or a display are skipped if there is none. Without a screen, use `xvfb-run -a -s -noreset python3 -m pytest`.

This project is just for fun.

It is worth mentioning that there is another non-graphical wrapper to Python called XPPy, originally written by Jakub Nowacki https://github.com/jsnowacki/xppy, but examples are lacking. I have added some rudimentary examples in my fork here https://github.com/youngmp/xppy.