# mado - a window view into your systems

## Quick Start

Install dependencies
```bash
brew install python-tk
pyenv install 3.12
pip install -r requirements.txt
```
To run:
```bash
python main.py
```

Started without an address, Mado opens on your saved connections; it
returns to them whenever a connection is closed.  Add servers with New… or
with File > Save Connection… while connected.  Each saved connection
remembers its address, an optional username, its zoom and whether to share
the session.  Connect with a double-click, File > Saved Connections, or by
name:
```bash
python main.py "Office iMac"
```

To look for servers, use File > Find Servers on Network… or the Find on
Network… button below your saved connections.  Mado lists servers that announce
themselves with Bonjour (such as macOS Screen Sharing) and scans your local
networks on ports 5900–5903 for any others.  The scan only reads each
server's greeting; it never tries to log in.  Connect to a server from the
list or save it as a connection.

Or connect to any address straight away (add `--debug` for protocol
logging):
```bash
python main.py myhost          # port 5900
python main.py myhost:1        # display 1, port 5901
python main.py myhost:5905     # port 5905
python main.py [fe80::1]:5900  # IPv6
```

To build into macOS App:

```bash
python setup.py py2app
```

You can run this compiled app like so:

```bash
open dist/Mado.app
```
Alternatively you can run in a debug mode with console logging like so:

```bash
open dist/Mado.app/Contents/MacOS/Mado
```

## Features

Mado is a pure Python implementation of the RFB (VNC) protocol as
described in [RFC 6143](spec/rfc6143.txt), with a Tk user interface.

* Protocol versions 3.3, 3.7, 3.8 and Apple Remote Desktop (3.889)
* Security types: None, VNC Authentication and Apple Remote Desktop
  Diffie-Hellman (username and password)
* Encodings: Raw, CopyRect, RRE, CoRRE, Hextile, Zlib, TRLE and ZRLE
* Pseudo-encodings: Cursor (drawn locally), DesktopSize,
  ExtendedDesktopSize, LastRect and DesktopName
* Keyboard, mouse buttons, scroll wheel and touchpad scrolling
* Clipboard sharing in both directions (Latin-1, as defined by RFC 6143)
* Zoom to fit (the default) scales the remote screen to your display and
  follows the window size.  View > Zoom In / Zoom Out / Actual Size
  (Command-Control = / - / 0, or Ctrl+Alt on other platforms) switch to a
  fixed zoom with scrollbars.  `--scale 0.5` starts at a fixed zoom.
* Connection > Send Ctrl-Alt-Del, Send Clipboard and Refresh Screen

The protocol code in `mado/rfb` has no GUI dependencies and can be used on
its own:

```python
from mado.rfb import callback, client

class Printer(callback.ClientCallback):
    def fb_update(self, x, y, width, height):
        print("updated", x, y, width, height)

rfb = client.Client(Printer())
rfb.connect("myhost", 5900)
rfb.authenticate(password="secret")
# rfb.framebuffer.data holds the screen as BGRX pixels
```

## Development

```bash
pip install -r requirements.txt -r test-requirements.txt
pytest            # unit and protocol tests (no GUI or server needed)
tox -e pep8       # flake8 and pylint
```

GitHub Actions runs the tests on macOS and Linux with Python 3.12 to 3.15
and lints every push and pull request.  Pull requests also build Mado.app
and check that it starts and connects (`python tools/smoke_app.py
dist/Mado.app` does the same locally).

The version comes from git tags via
[setuptools_scm](https://setuptools-scm.readthedocs.io/).  To release,
publish a release on GitHub with a new tag such as `v1.1.0`, or push a
tag:

```bash
git tag -a v1.1.0 -m "Mado 1.1.0"
git push origin v1.1.0
```

Either way the Build app workflow builds Mado.app and attaches it to the
release as `Mado-1.1.0-macos-arm64.zip`, creating the release for a bare
tag.  The app is signed ad hoc rather than with a Developer ID, so the
first time it is opened macOS asks to confirm it in System Settings >
Privacy & Security.

Untagged commits get a development version such as `1.1.1.dev3+g1234abc`.
