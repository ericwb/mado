# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""An RFB (VNC) client implementing RFC 6143."""
import hashlib
import logging
import os
import re
import secrets
import socket
import struct
import threading
import time

from cryptography.hazmat.primitives.ciphers import algorithms
from cryptography.hazmat.primitives.ciphers import Cipher
from cryptography.hazmat.primitives.ciphers import modes
from des import DesKey

from mado.rfb import ascii_str
from mado.rfb import auth_exception
from mado.rfb import bigint
from mado.rfb import callback as callback_mod
from mado.rfb import client_init
from mado.rfb import cut_text
from mado.rfb import decoders
from mado.rfb import desktop_size
from mado.rfb import encodings
from mado.rfb import errors
from mado.rfb import fb_update_req
from mado.rfb import framebuffer
from mado.rfb import key_event
from mado.rfb import msg_types
from mado.rfb import pixel_format
from mado.rfb import pointer_event
from mado.rfb import rectangle
from mado.rfb import sec_result
from mado.rfb import sec_types
from mado.rfb import server_init
from mado.rfb import unsigned16
from mado.rfb import unsigned32
from mado.rfb import unsigned8
from mado.rfb import util


LOG = logging.getLogger(__name__)

# Protocol versions supported
RFB_VERSION_ARD = "RFB 003.889\n"
RFB_VERSION_3_8 = "RFB 003.008\n"
RFB_VERSION_3_7 = "RFB 003.007\n"
RFB_VERSION_3_3 = "RFB 003.003\n"

RFB_PORT = 5900
TIMEOUT = 15
# How long to wait for the server to start the session after login.  Apple's
# server can take a while, e.g. when the display is asleep.
INIT_TIMEOUT = 120

# Security types mado can use, in order of preference
DEFAULT_SECURITY_TYPES = (
    sec_types.SecTypes.NONE,
    sec_types.SecTypes.VNC_AUTH,
    sec_types.SecTypes.DIFFIE_HELLMAN_AUTH,
)

_VERSION_RE = re.compile(r"RFB (\d{3})\.(\d{3})\n")
_EncodingTypes = encodings.EncodingTypes


def negotiate_version(server_version):
    """Pick the protocol version to use given the server's version string.

    :returns: tuple of (version string to send, (major, minor))
    :raises ProtocolError: if the server did not send an RFB version
    """
    match = _VERSION_RE.fullmatch(server_version)
    if not match:
        raise errors.ProtocolError(
            f"Not an RFB server, received {server_version!r}"
        )
    version = (int(match.group(1)), int(match.group(2)))
    if version == (3, 889):
        # Apple Remote Desktop.  Replying 3.889 tells macOS to expect Apple's
        # own client extensions and the session stalls after ClientInit, so
        # answer 3.8 like other VNC clients do.
        return RFB_VERSION_3_8, (3, 8)
    if version < (3, 3):
        raise errors.ProtocolError(
            f"Unsupported version: {server_version.strip()}"
        )
    if version >= (3, 8):
        return RFB_VERSION_3_8, (3, 8)
    if version == (3, 7):
        return RFB_VERSION_3_7, (3, 7)
    # Anything else, including the 3.4 and 3.6 versions some servers
    # advertise, must be treated as 3.3.
    return RFB_VERSION_3_3, (3, 3)


def vnc_auth_response(password, challenge):
    """Encrypt the VNC authentication challenge with the password.

    The password is truncated or zero padded to 8 bytes and used as a DES
    key.  VNC treats the lowest bit of each byte as the first bit, which is
    the reverse of standard DES, so each key byte is bit reversed.
    """
    password = (password or "").encode("latin-1", errors="replace")
    password = password[:8].ljust(8, b"\0")
    key = bytes(int(f"{c:08b}"[::-1], 2) for c in password)
    return DesKey(key).encrypt(challenge)


class Client:
    """An RFB client.

    Typical use::

        client = Client(my_callback)
        sec_type = client.connect("host", 5900)
        client.authenticate(username=..., password=...)
        # client.framebuffer now updates from a background thread and
        # my_callback receives events.
        client.key_down("a")
        client.close()
    """

    def __init__(
        self,
        callback=None,
        security_types=DEFAULT_SECURITY_TYPES,
        shared=None,
        supported_encodings=None,
        init_timeout=INIT_TIMEOUT,
    ):
        self.init_timeout = init_timeout
        self.callback = callback or callback_mod.ClientCallback()
        self.security_types = [int(t) for t in security_types]
        # None picks a default once the server is known, see _do_init
        self.shared = shared
        self.encodings = list(
            supported_encodings or encodings.SUPPORTED_ENCODINGS
        )

        self.sock = None
        self.reader = None
        self._send_lock = threading.Lock()
        # Guards sock and _closing so close() can cancel a connect
        self._state_lock = threading.Lock()
        self._thread = None
        self._closing = False
        self._disconnect_reported = False
        # True once the connection has ended for any reason
        self.closed = False

        self.proto_ver = None
        self.version = None
        self.server_version = None
        self.server_sec_types = []
        self.sec_type = None

        self.framebuffer = framebuffer.Framebuffer()
        self.server_pix_format = None
        self.pix_format = pixel_format.CLIENT_PIXEL_FORMAT
        self.display_name = None
        # ExtendedDesktopSize: whether the server supports it, and its
        # current screen layout
        self.can_resize_desktop = False
        self.screens = []
        self.color_map = {}
        self.button_mask = 0

        self._zlib = decoders.ZlibDecoder()
        self._zrle = decoders.ZRLEDecoder()
        self._decoders = {
            _EncodingTypes.RAW: decoders.decode_raw,
            _EncodingTypes.COPY_RECT: decoders.decode_copy_rect,
            _EncodingTypes.RRE: decoders.decode_rre,
            _EncodingTypes.CORRE: decoders.decode_corre,
            _EncodingTypes.HEXTILE: decoders.decode_hextile,
            _EncodingTypes.ZLIB: self._zlib.decode,
            _EncodingTypes.TRLE: decoders.decode_trle,
            _EncodingTypes.ZRLE: self._zrle.decode,
        }

    @property
    def fb_width(self):
        return self.framebuffer.width

    @property
    def fb_height(self):
        return self.framebuffer.height

    @property
    def connected(self):
        return (
            not self.closed
            and self._thread is not None
            and self._thread.is_alive()
        )

    # ------------------------------------------------------------------
    # Handshake

    def connect(self, hostname, port=RFB_PORT, timeout=TIMEOUT):
        """
        Connect to an RFB server and negotiate the security type.

        Call :meth:`authenticate` (or one of the specific ``*_auth``
        methods) afterwards to complete the handshake.

        :param str hostname: the address to connect to
        :param int port: the port used to connect with (default=5900)
        :param int timeout: the timeout to connect in seconds (default=15)
        :returns: the security type selected
        :rtype: sec_types.SecTypes

        :raises socket.gaierror: error occurred getting address
        :raises ConnectionRefusedError: when a socket connection is refused
        :raises TimeoutError: when a socket connection times out
        :raises errors.ConnectionFailed: the server refused the connection
        :raises errors.UnsupportedSecurityError: no common security type
        :raises errors.ProtocolError: the server is not an RFB server
        :raises errors.ConnectionCancelled: :meth:`close` was called

        :meth:`close` may be called from another thread to abandon the
        connection at any stage, including while the TCP connection is
        being made.
        """
        if self._closing:
            raise errors.ConnectionCancelled("Connection cancelled")
        LOG.info("Connecting to %s port %d", hostname, port)
        sock = socket.create_connection((hostname, port), timeout)
        with self._state_lock:
            if self._closing:
                sock.close()
                raise errors.ConnectionCancelled("Connection cancelled")
            self.sock = sock
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.reader = sock.makefile(mode="rb")

        try:
            return self._negotiate()
        except BaseException:
            self.close()
            raise

    def _negotiate(self):
        server_version = ascii_str.read_ver(self.reader)
        LOG.debug("Server protocol version: %r", server_version)
        self.server_version = server_version
        self.proto_ver, self.version = negotiate_version(server_version)
        LOG.debug("Replying with protocol version: %r", self.proto_ver)
        self._send(self.proto_ver.encode("ascii"))

        if self.version == (3, 3):
            # The server decides the security type
            sec_type = unsigned32.read(self.reader)
            if sec_type == sec_types.SecTypes.INVALID:
                raise errors.ConnectionFailed(ascii_str.read(self.reader))
            self.server_sec_types = [sec_type]
            if sec_type not in self.security_types:
                raise errors.UnsupportedSecurityError(
                    f"Unsupported security type: {sec_type}"
                )
        else:
            count = unsigned8.read(self.reader)
            if count == 0:
                raise errors.ConnectionFailed(ascii_str.read(self.reader))
            self.server_sec_types = list(util.read_exact(self.reader, count))
            LOG.debug("Server security types: %s", self.server_sec_types)
            for sec_type in self.security_types:
                if sec_type in self.server_sec_types:
                    break
            else:
                raise errors.UnsupportedSecurityError(
                    "No supported security type, server offers "
                    f"{self.server_sec_types}"
                )
            self._send(unsigned8.pack(sec_type))

        self.sec_type = sec_types.SecTypes(sec_type)
        LOG.info(
            "Server speaks %s; using %s security",
            server_version.strip(),
            self.sec_type.name,
        )
        return self.sec_type

    def authenticate(self, password=None, username=None):
        """Complete authentication using the negotiated security type.

        :raises auth_exception.AuthException: if authentication fails
        """
        if self.sec_type == sec_types.SecTypes.NONE:
            self.no_auth()
        elif self.sec_type == sec_types.SecTypes.VNC_AUTH:
            self.vnc_auth(password)
        elif self.sec_type == sec_types.SecTypes.DIFFIE_HELLMAN_AUTH:
            self.dh_auth(username, password)
        else:
            raise errors.UnsupportedSecurityError(
                f"Unsupported security type: {self.sec_type}"
            )

    def _check_security_result(self):
        result = unsigned32.read(self.reader)
        if result == sec_result.SecResult.OK:
            return
        try:
            result = sec_result.SecResult(result)
        except ValueError:
            pass
        reason = ""
        # Apple's server does not send the reason string 3.8 requires
        if self.version >= (3, 8) and self.server_version != RFB_VERSION_ARD:
            try:
                reason = ascii_str.read(self.reader)
            except OSError:
                pass
        self.close()
        raise auth_exception.AuthException(result, reason)

    def no_auth(self):
        # Before 3.8 there is no SecurityResult for the None type
        if self.version >= (3, 8):
            self._check_security_result()
        self._do_init()

    def vnc_auth(self, password):
        """VNC Authentication (RFC 6143 section 7.2.2)."""
        challenge = util.read_exact(self.reader, 16)
        self._send(vnc_auth_response(password, challenge))
        self._check_security_result()
        self._do_init()

    def dh_auth(self, username, password):
        """Apple Remote Desktop Diffie-Hellman authentication (type 30)."""
        generator = unsigned16.read(self.reader)
        key_size = unsigned16.read(self.reader)
        prime = bigint.read_len(self.reader, key_size)
        server_public = bigint.read_len(self.reader, key_size)
        if not 1 < server_public < prime - 1:
            raise errors.ProtocolError("Invalid Diffie-Hellman public key")

        private = secrets.randbelow(prime - 3) + 2
        client_public = pow(generator, private, prime)
        shared_secret = pow(server_public, private, prime)
        aes_key = hashlib.md5(
            bigint.pack_len(shared_secret, key_size), usedforsecurity=False
        ).digest()

        # Username and password are each NUL terminated in a 64 byte field
        # padded with random data.
        credentials = bytearray(os.urandom(128))
        for offset, value in ((0, username), (64, password)):
            data = (value or "").encode("utf-8")[:63]
            credentials[offset : offset + len(data)] = data
            credentials[offset + len(data)] = 0

        encryptor = Cipher(algorithms.AES(aes_key), modes.ECB()).encryptor()
        ciphertext = encryptor.update(bytes(credentials))
        ciphertext += encryptor.finalize()

        self._send(ciphertext + bigint.pack_len(client_public, key_size))
        self._check_security_result()
        self._do_init()

    def _do_init(self):
        shared = True if self.shared is None else self.shared
        LOG.debug("ClientInit shared=%s", shared)
        self._send(client_init.pack(shared))

        start = time.monotonic()
        sock = self.sock
        if sock is None:
            raise errors.ConnectionCancelled("Connection cancelled")
        sock.settimeout(self.init_timeout)
        try:
            server_init_msg = server_init.ServerInitMsg(self.reader)
        except TimeoutError as exc:
            raise errors.ConnectionFailed(
                "Logged in, but the server did not start the session within "
                f"{self.init_timeout} seconds."
            ) from exc
        LOG.debug(
            "ServerInit after %.1fs: %s",
            time.monotonic() - start,
            server_init_msg,
        )
        LOG.info(
            "Session started: %r, %dx%d",
            server_init_msg.name,
            server_init_msg.fb_width,
            server_init_msg.fb_height,
        )
        self.server_pix_format = server_init_msg.pix_format
        self.display_name = server_init_msg.name
        self.framebuffer.resize(
            server_init_msg.fb_width, server_init_msg.fb_height
        )

        # From here on reads block on the network thread
        sock.settimeout(None)

        # Ask for pixels in the one format the decoders understand, list
        # the encodings we support and request the whole screen.
        self._send(
            pixel_format.pack_set_pixel_format(self.pix_format)
            + encodings.pack(self.encodings)
            + fb_update_req.pack(
                0, 0, self.fb_width, self.fb_height, incremental=False
            )
        )

        with self._state_lock:
            if self._closing:
                raise errors.ConnectionCancelled("Connection cancelled")
            self._thread = threading.Thread(
                target=self._run, name="rfb-client", daemon=True
            )
            self._thread.start()

    # ------------------------------------------------------------------
    # Server to client messages (runs on the network thread)

    def _run(self):
        error = None
        try:
            while not self._closing:
                self._handle_message()
        except Exception as exc:  # pylint: disable=broad-except
            if not self._closing:
                LOG.exception("Connection error")
                error = exc
        finally:
            self._report_disconnect(error)

    def _report_disconnect(self, error):
        self.closed = True
        if not self._disconnect_reported:
            self._disconnect_reported = True
            if error is None:
                LOG.info("Disconnected")
            else:
                LOG.warning("Disconnected: %s", error)
            self.callback.disconnected(error)

    def _handle_message(self):
        msg_type = unsigned8.read(self.reader)

        if msg_type == msg_types.ServerMessageTypes.FRAMEBUFFER_UPDATE:
            self._handle_fb_update()
        elif msg_type == msg_types.ServerMessageTypes.SET_COLOR_MAP_ENTRIES:
            self._handle_color_map()
        elif msg_type == msg_types.ServerMessageTypes.BELL:
            self.callback.bell()
        elif msg_type == msg_types.ServerMessageTypes.SERVER_CUT_TEXT:
            self._handle_cut_text()
        else:
            raise errors.ProtocolError(f"Unknown message type: {msg_type}")

    def _handle_fb_update(self):
        (num_rects,) = struct.unpack("!xH", util.read_exact(self.reader, 3))
        resized = False

        # 0xFFFF means "until a LastRect pseudo-rectangle" when the LastRect
        # encoding is in use.
        count = 0
        while num_rects == 0xFFFF or count < num_rects:
            count += 1
            rect = rectangle.Rectangle(self.reader)
            if rect.encoding == _EncodingTypes.LAST_RECT:
                break
            resized |= self._handle_rect(rect)

        fb = self.framebuffer
        if resized:
            self.callback.fb_resize(fb.width, fb.height)
        self._send(
            fb_update_req.pack(
                0, 0, fb.width, fb.height, incremental=not resized
            )
        )

    def _handle_rect(self, rect):
        """Decode one rectangle of a FramebufferUpdate.

        The framebuffer lock is only held per rectangle so the UI can keep
        drawing while a large update arrives.

        :returns: True if the framebuffer was resized
        """
        fb = self.framebuffer
        encoding = rect.encoding
        decoder = self._decoders.get(encoding)

        if decoder is not None:
            with fb.lock:
                decoder(self.reader, rect, fb)
            self.callback.fb_update(rect.x, rect.y, rect.width, rect.height)
        elif encoding == _EncodingTypes.CURSOR:
            rgba = decoders.decode_cursor(self.reader, rect)
            self.callback.cursor_update(
                rect.x, rect.y, rect.width, rect.height, rgba
            )
        elif encoding == _EncodingTypes.DESKTOP_SIZE:
            with fb.lock:
                fb.resize(rect.width, rect.height)
            return True
        elif encoding == _EncodingTypes.EXTENDED_DESKTOP_SIZE:
            return self._handle_extended_desktop_size(rect)
        elif encoding == _EncodingTypes.DESKTOP_NAME:
            self.display_name = ascii_str.read(self.reader)
            self.callback.desktop_name(self.display_name)
        else:
            raise errors.ProtocolError(f"Unsupported encoding: {encoding}")
        return False

    def _handle_extended_desktop_size(self, rect):
        # rect.x is the reason for the change, rect.y the status.  A non
        # zero status is an error reply to a SetDesktopSize request.
        screens = desktop_size.read_layout(self.reader)
        # Servers send one of these once the client says it understands
        # them, which is how support is known
        self.can_resize_desktop = True
        if rect.y != desktop_size.Status.OK:
            LOG.debug("SetDesktopSize refused, status %d", rect.y)
            try:
                status = desktop_size.Status(rect.y)
            except ValueError:
                status = desktop_size.Status.PROHIBITED
            self.callback.desktop_resize_refused(status)
            return False
        self.screens = screens
        LOG.debug(
            "Desktop %dx%d, reason %d, screens %s",
            rect.width,
            rect.height,
            rect.x,
            screens,
        )
        with self.framebuffer.lock:
            self.framebuffer.resize(rect.width, rect.height)
        return True

    def _handle_color_map(self):
        first, count = struct.unpack("!xHH", util.read_exact(self.reader, 5))
        data = util.read_exact(self.reader, count * 6)
        for i in range(count):
            self.color_map[first + i] = struct.unpack_from("!HHH", data, i * 6)

    def _handle_cut_text(self):
        util.read_exact(self.reader, 3)
        length = unsigned32.read(self.reader)
        if length & 0x80000000:
            # Extended clipboard message.  Not negotiated by mado, so
            # discard it rather than lose sync with the server.
            util.read_exact(self.reader, (-length) & 0xFFFFFFFF)
            return
        text = util.read_exact(self.reader, length).decode(cut_text.ENCODING)
        self.callback.server_cut_text(text)

    # ------------------------------------------------------------------
    # Client to server messages (safe to call from any thread)

    def _send(self, data):
        sock = self.sock
        if sock is None:
            raise ConnectionError("Not connected")
        with self._send_lock:
            sock.sendall(data)

    def _send_quietly(self, data):
        """Send input events, ignoring errors once the connection is gone.

        Failures are reported through ``callback.disconnected`` by the
        network thread.
        """
        try:
            self._send(data)
        except OSError:
            LOG.debug("Dropped message, connection closed")

    def request_update(self, incremental=True):
        self._send_quietly(
            fb_update_req.pack(
                0, 0, self.fb_width, self.fb_height, incremental
            )
        )

    def key_down(self, key):
        """Send a key press.

        :param key: an X11 keysym number or a Tk keysym name
        """
        self._send_quietly(key_event.pack(True, key))

    def key_up(self, key):
        self._send_quietly(key_event.pack(False, key))

    def pointer_event(self, button_mask, x, y):
        self.button_mask = button_mask
        self._send_quietly(pointer_event.pack(button_mask, x, y))

    def mouse_move(self, x, y):
        self.pointer_event(self.button_mask, x, y)

    def mouse_down(self, button, x, y):
        self.pointer_event(
            self.button_mask | pointer_event.button_bit(button), x, y
        )

    def mouse_up(self, button, x, y):
        self.pointer_event(
            self.button_mask & ~pointer_event.button_bit(button), x, y
        )

    def scroll(self, button, x, y, clicks=1):
        """Scroll by clicking a wheel button (4-7) ``clicks`` times."""
        bit = pointer_event.button_bit(button)
        data = b"".join(
            pointer_event.pack(self.button_mask | bit, x, y)
            + pointer_event.pack(self.button_mask & ~bit, x, y)
            for _ in range(clicks)
        )
        self._send_quietly(data)

    def set_desktop_size(self, width, height):
        """Ask the server to resize its desktop to ``width`` x ``height``.

        Only for servers with :attr:`can_resize_desktop`.  The server
        replies by resizing (``callback.fb_resize``) or refusing
        (``callback.desktop_resize_refused``).

        :raises ValueError: if the size is out of range, or the desktop has
            several screens
        """
        screens = desktop_size.single_screen(width, height, self.screens)
        self._send_quietly(
            desktop_size.pack_set_desktop_size(width, height, screens)
        )

    def client_cut_text(self, text):
        """Send the local clipboard contents to the server."""
        self._send_quietly(cut_text.pack(text))

    def close(self):
        """Close the connection.

        Safe to call from any thread, and at any time: a :meth:`connect` or
        :meth:`authenticate` running on another thread fails promptly.
        """
        with self._state_lock:
            self._closing = True
            self.closed = True
            sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)
        reader = self.reader
        if reader is not None and (thread is None or not thread.is_alive()):
            try:
                reader.close()
            except OSError:
                pass
