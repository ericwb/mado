# mado - a window view into your systems

## Install

Mado runs on Macs with Apple Silicon (M1 or later).

1. Download `Mado-<version>-macos-arm64.dmg` from the
   [latest release](https://github.com/ericwb/mado/releases/latest).
2. Open the downloaded file, then drag **Mado** onto the **Applications**
   shortcut in the window that appears.
3. Eject the Mado disk image (in Finder's sidebar, or drag it to the
   Trash).

Mado is not signed with an Apple Developer ID, so the first time you open
it macOS says it cannot verify the app.  Click **Done**, then open
**System Settings > Privacy & Security**, scroll down to **Security**, and
click **Open Anyway** next to the message about Mado.  Confirm with your
password; after that Mado opens normally.

Each release also has a `.sha256` file for checking the download:
```bash
shasum -a 256 -c Mado-<version>-macos-arm64.dmg.sha256
```

## Run from source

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

## Using Mado

Started without an address, Mado opens on your saved connections; it
returns to them whenever a connection is closed.  Add servers with New… or
with File > Save Connection… while connected.  Each saved connection
remembers its address, an optional username, its zoom and whether to share
the session.  Connect with a double-click, File > Saved Connections, or by
name:
```bash
python main.py "Office iMac"
```

On Linux and Windows servers, Mado sends the Command key as Control, so
Command-C, Command-V and the other shortcuts you are used to work there
too; Macs get Command as usual.  Turn this off or on for the current
session with Connection > **Map Command to Control**, or set the Command
key for a saved connection in its settings.  Shortcuts that macOS keeps for
itself, such as Command-Tab, Command-Space, Ctrl-Alt-Backspace and
Ctrl-Alt-F1…F12, can be sent with Connection > **Send Keys**.

To wake a server that is asleep, give its connection a MAC address
(Wake-on-LAN).  Mado fills it in for you when you save a server found with
Find on Network…, or after you first connect to a saved server on your
network; you can also click **Look Up** or type it in the connection's
settings.  When such a server does not answer, Mado offers **Wake and
Connect**: it sends a Wake-on-LAN signal and connects as soon as the server
is up, trying for up to a minute.  Wake-on-LAN only works on the server's
own network, and the server must allow it; on a Mac, turn on Wake for
network access in System Settings > Energy (or Battery > Options).

To move your connections to another Mac or keep a backup, use File >
**Export Connections…**, then File > **Import Connections…** on the other
Mac.  Import also reads connection files saved by other viewers: TigerVNC
(`.tigervnc`, `.vnc`), RealVNC and UltraVNC (`.vnc`) and Screen Sharing
(`.vncloc`).  If an imported connection has the same name as a saved one,
Mado asks whether to skip it, replace the saved one or keep both.
Passwords are never exported, and any password in an imported file is
ignored; they stay in the Keychain.

The dot beside each saved connection shows whether its server is up: green
when a VNC server answers, yellow when something answers that is not VNC
(check the port), and grey when nothing answers.  Mado checks when the list
appears and every minute while it is shown, by reading the server's
greeting only; it never logs in.

Some servers, such as TigerVNC's `Xvnc`/`vncserver` and QEMU, can change
their desktop size.  With them, View > **Resize Remote to Fit Window** shows
the remote screen 1:1 and resizes the remote desktop to match whenever you
resize Mado's window.  Turn it on for a saved connection with "Resize the
remote desktop to fit the window" in the connection's settings.  Zooming
switches it off, and it is greyed out for servers that cannot resize, such
as macOS Screen Sharing.

To skip the password prompt next time, tick **Remember password in
Keychain** when you log in.  The password is kept in your macOS login
keychain (as a "Mado" item), never in Mado's preferences, and is saved only
after a successful login.  If it stops working, for example because it was
changed on the server, Mado removes it and asks again.  To forget it, edit
the connection and click **Forget**; deleting a connection also removes its
password unless another connection uses the same server.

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

You can also connect with a `vnc://` link, such as
`vnc://imac.local`, `vnc://eric@imac.local` or `vnc://10.0.0.5:5901`
(in a link the number after the colon is always a TCP port).  Give one on
the command line, or send one to the app with
`open -a Mado vnc://imac.local`.  A saved connection for the same server
supplies its settings.  Any password in a link is ignored.

macOS opens `vnc://` links in Screen Sharing.  To have Mado open them
instead, including links you click and Finder's Go > Connect to Server,
choose Mado > **Open vnc:// Links in Mado** in the app; choose it again to
give them back to Screen Sharing.

If something goes wrong, Help > **Show Log** shows Mado's recent messages
(the last 1,000), with buttons to copy them or save them to a file, for
example to attach to a bug report.  Turn on Help > **Debug Logging** (or the
checkbox in the log window) to include protocol details, then try again; it
stays on until you turn it off or quit.  Passwords are never logged.

## Build the app

To build Mado.app and package it as a disk image:

```bash
pip install py2app
rm -rf build dist
python setup.py py2app
tools/make_dmg.sh dist/Mado.app Mado.dmg
```

You can run the built app like so:

```bash
open dist/Mado.app
```
Alternatively, run it from a terminal to see warnings and errors there
(Help > Show Log has more):

```bash
open dist/Mado.app/Contents/MacOS/Mado
```

To check that a built app starts and connects (it is launched against a
small test server):

```bash
python tools/smoke_app.py dist/Mado.app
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
* Connection > Send Keys (Ctrl-Alt-Del, Command-Tab, Ctrl-Alt-F1…F12 and
  more), Map Command to Control, Send Clipboard and Refresh Screen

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

Either way the Build app workflow builds Mado.app, checks that it runs,
and attaches it to the release as the disk image
`Mado-1.1.0-macos-arm64.dmg` with its `.sha256` checksum, creating the
release for a bare tag.  The app is signed ad hoc rather than with a
Developer ID; see [Install](#install) for what users see the first time.

Untagged commits get a development version such as `1.1.1.dev3+g1234abc`.
