# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import queue
import socket
import struct
import threading

from mado.rfb import callback
from mado.rfb import framebuffer
from mado.rfb import pixel_format


def pixel(r, g, b):
    """A pixel in the client pixel format (BGRX)."""
    return bytes((b, g, r, 0))


def cpixel(r, g, b):
    """A compressed pixel (TRLE/ZRLE) in the client pixel format."""
    return bytes((b, g, r))


class Rect:
    def __init__(self, x, y, width, height, encoding=0):
        self.x, self.y = x, y
        self.width, self.height = width, height
        self.encoding = encoding


def rect_header(x, y, width, height, encoding):
    return struct.pack("!HHHHi", x, y, width, height, encoding)


def expected_fb(width, height, ops):
    """Build a reference framebuffer by applying simple fill operations."""
    fb = framebuffer.Framebuffer(width, height)
    for x, y, w, h, pix in ops:
        fb.fill_rect(x, y, w, h, pix)
    return bytes(fb.data)


class RecordingCallback(callback.ClientCallback):
    """Records every callback in a thread safe queue."""

    def __init__(self):
        self.events = queue.Queue()

    def _record(self, name, *args):
        self.events.put((name, args))

    def fb_resize(self, width, height):
        self._record("fb_resize", width, height)

    def fb_update(self, x, y, width, height):
        self._record("fb_update", x, y, width, height)

    def cursor_update(self, hot_x, hot_y, width, height, rgba):
        self._record("cursor_update", hot_x, hot_y, width, height, rgba)

    def desktop_name(self, name):
        self._record("desktop_name", name)

    def bell(self):
        self._record("bell")

    def server_cut_text(self, text):
        self._record("server_cut_text", text)

    def desktop_resize_refused(self, status):
        self._record("desktop_resize_refused", status)

    def disconnected(self, error):
        self._record("disconnected", error)

    def wait_for(self, name, timeout=5):
        """Return the args of the next event called ``name``."""
        while True:
            event, args = self.events.get(timeout=timeout)
            if event == name:
                return args


class FakeServer:
    """A scripted RFB server running on a background thread.

    ``script`` is called with a :class:`ServerConnection` once a client
    connects.  Exceptions raised by the script are re-raised by
    :meth:`join`.
    """

    def __init__(self, script):
        self.script = script
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.error = None
        self.conn = None
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            sock, _ = self.listener.accept()
            self.conn = ServerConnection(sock)
            self.script(self.conn)
        except Exception as exc:  # pylint: disable=broad-except
            self.error = exc
        finally:
            if self.conn is not None:
                self.conn.close()
            self.listener.close()

    def join(self, timeout=5):
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "fake server script hung"
        if self.error:
            raise self.error

    def close(self):
        if self.conn:
            self.conn.close()
        self.listener.close()


class ServerConnection:
    def __init__(self, sock):
        self.sock = sock
        self.reader = sock.makefile("rb")

    def send(self, data):
        self.sock.sendall(data)

    def recv(self, size):
        data = self.reader.read(size)
        assert len(data) == size, f"wanted {size} bytes, got {data!r}"
        return data

    def expect(self, data):
        got = self.recv(len(data))
        assert got == data, f"expected {data!r}, got {got!r}"

    def handshake(self, version=b"RFB 003.008\n", sec_types=(1,)):
        """Do a 3.8 style handshake that accepts security type None."""
        self.send(version)
        # Clients answer Apple's 3.889 with 3.8
        ard = version == b"RFB 003.889\n"
        self.expect(b"RFB 003.008\n" if ard else version)
        self.send(bytes([len(sec_types)]) + bytes(sec_types))
        chosen = self.recv(1)[0]
        return chosen

    def server_init(self, width=4, height=2, name=b"fake"):
        self.client_init = self.recv(1)[0]
        self.send(
            struct.pack("!HH", width, height)
            + pixel_format.PixelFormat().pack()
            + struct.pack("!I", len(name))
            + name
        )
        # SetPixelFormat, SetEncodings and the first update request
        msg = self.recv(20)
        assert msg[0] == 0
        header = self.recv(4)
        assert header[0] == 2
        count = struct.unpack("!H", header[2:])[0]
        self.recv(count * 4)
        request = self.recv(10)
        assert request[0] == 3 and request[1] == 0  # non-incremental

    def recv_update_request(self):
        request = self.recv(10)
        assert request[0] == 3
        return struct.unpack("!BBHHHH", request)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.reader.close()
        self.sock.close()
