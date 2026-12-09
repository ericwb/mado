# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import struct
import threading
import time

import pytest
from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
from cryptography.hazmat.primitives.ciphers import algorithms
from cryptography.hazmat.primitives.ciphers import Cipher
from cryptography.hazmat.primitives.ciphers import modes

from mado.rfb import auth_exception
from mado.rfb import client
from mado.rfb import desktop_size
from mado.rfb import errors
from mado.rfb import sec_result
from mado.rfb import sec_types
from mado.rfb.desktop_size import Screen
from tests.helpers import FakeServer
from tests.helpers import pixel
from tests.helpers import RecordingCallback
from tests.helpers import rect_header


RED = pixel(255, 0, 0)
GREEN = pixel(0, 255, 0)

# RFC 2409 1024-bit MODP group, as used by Apple Remote Desktop
DH_PRIME = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE65381"
    "FFFFFFFFFFFFFFFF",
    16,
)


def run(script, auth=None, **client_kwargs):
    """Connect a client to a fake server running ``script``."""
    callback = RecordingCallback()
    server = FakeServer(script)
    rfb = client.Client(callback, **client_kwargs)
    try:
        rfb.connect("127.0.0.1", server.port, timeout=5)
        if auth is not None:
            auth(rfb)
    except BaseException:
        server.close()
        raise
    return rfb, server, callback


@pytest.mark.parametrize(
    "server_version,sent,version",
    [
        ("RFB 003.003\n", client.RFB_VERSION_3_3, (3, 3)),
        ("RFB 003.005\n", client.RFB_VERSION_3_3, (3, 3)),
        ("RFB 003.007\n", client.RFB_VERSION_3_7, (3, 7)),
        ("RFB 003.008\n", client.RFB_VERSION_3_8, (3, 8)),
        ("RFB 004.001\n", client.RFB_VERSION_3_8, (3, 8)),
        ("RFB 003.889\n", client.RFB_VERSION_3_8, (3, 8)),
    ],
)
def test_negotiate_version(server_version, sent, version):
    assert client.negotiate_version(server_version) == (sent, version)


@pytest.mark.parametrize("bad", ["HTTP/1.1 400", "RFB 002.000\n"])
def test_negotiate_version_rejects(bad):
    with pytest.raises(errors.ProtocolError):
        client.negotiate_version(bad)


def test_no_auth_and_message_loop():
    done = threading.Event()
    # The test has seen the name from ServerInit, before it is changed
    name_checked = threading.Event()
    received = {}

    def script(conn):
        assert conn.handshake(sec_types=(2, 1)) == 1
        conn.send(struct.pack("!I", 0))  # SecurityResult OK
        conn.server_init(width=4, height=2, name=b"desk")

        # Raw rectangle and a CopyRect in one update
        conn.send(
            struct.pack("!BxH", 0, 2)
            + rect_header(0, 0, 2, 2, 0)
            + RED * 2
            + GREEN * 2
            + rect_header(2, 0, 2, 2, 1)
            + struct.pack("!HH", 0, 0)
        )
        received["request"] = conn.recv_update_request()

        # Bell, server cut text, set colour map
        conn.send(b"\x02")
        conn.send(struct.pack("!BxxxI", 3, 3) + b"caf\xe9"[:3])
        conn.send(struct.pack("!BxHH", 1, 0, 1) + struct.pack("!HHH", 1, 2, 3))

        # Pseudo encodings with an open ended (LastRect) update
        name_checked.wait(5)
        conn.send(
            struct.pack("!BxH", 0, 0xFFFF)
            + rect_header(0, 0, 0, 0, -307)
            + struct.pack("!I", 5)
            + b"other"
            + rect_header(1, 1, 1, 1, -239)
            + RED
            + b"\x80"
            + rect_header(0, 0, 6, 3, -223)
            + rect_header(0, 0, 0, 0, -224)
        )
        received["resize_request"] = conn.recv_update_request()

        # Input from the client
        received["key"] = conn.recv(8)
        received["pointer"] = conn.recv(6 * 2)
        received["cut"] = conn.recv(8 + 2)
        done.wait(5)

    rfb, server, callback = run(script, auth=lambda c: c.authenticate())
    try:
        assert rfb.display_name == "desk"
        name_checked.set()
        assert callback.wait_for("fb_update") == (0, 0, 2, 2)
        assert callback.wait_for("fb_update") == (2, 0, 2, 2)
        assert bytes(rfb.framebuffer.data) == RED * 4 + GREEN * 4
        assert callback.wait_for("bell") == ()
        assert callback.wait_for("server_cut_text") == ("caf",)
        assert callback.wait_for("desktop_name") == ("other",)
        assert callback.wait_for("cursor_update") == (
            1,
            1,
            1,
            1,
            bytes((255, 0, 0, 255)),
        )
        assert callback.wait_for("fb_resize") == (6, 3)
        assert rfb.color_map == {0: (1, 2, 3)}
        assert (rfb.fb_width, rfb.fb_height) == (6, 3)

        rfb.key_down("Return")
        rfb.mouse_down(1, 3, 4)
        rfb.mouse_move(5, 6)
        rfb.client_cut_text("hi")
        done.set()
        server.join()
    finally:
        rfb.close()

    assert received["request"] == (3, 1, 0, 0, 4, 2)
    assert received["resize_request"] == (3, 0, 0, 0, 6, 3)
    assert received["key"] == struct.pack("!BBxxI", 4, 1, 0xFF0D)
    assert received["pointer"] == struct.pack(
        "!BBHHBBHH", 5, 1, 3, 4, 5, 1, 5, 6
    )
    assert received["cut"] == struct.pack("!BxxxI", 6, 2) + b"hi"


def test_version_3_7_none_has_no_security_result():
    def script(conn):
        conn.handshake(version=b"RFB 003.007\n")
        conn.server_init()

    rfb, server, _ = run(script, auth=lambda c: c.no_auth())
    server.join()
    rfb.close()
    assert rfb.version == (3, 7)


def _vnc_response(password, challenge):
    key = bytes(int(f"{c:08b}"[::-1], 2) for c in password.ljust(8, b"\0"))
    encryptor = Cipher(TripleDES(key * 3), modes.ECB()).encryptor()
    return encryptor.update(challenge) + encryptor.finalize()


def test_version_3_3_vnc_auth():
    challenge = bytes(range(16))

    def script(conn):
        conn.send(b"RFB 003.003\n")
        conn.expect(b"RFB 003.003\n")
        conn.send(struct.pack("!I", 2))
        conn.send(challenge)
        conn.expect(_vnc_response(b"secret", challenge))
        conn.send(struct.pack("!I", 0))
        conn.server_init()

    rfb, server, _ = run(script)
    assert rfb.sec_type == sec_types.SecTypes.VNC_AUTH
    rfb.authenticate(password="secret")
    server.join()
    rfb.close()


def test_vnc_auth_truncates_long_password():
    challenge = b"\xaa" * 16
    assert client.vnc_auth_response("password123", challenge) == _vnc_response(
        b"password", challenge
    )


def test_vnc_auth_failure_has_reason():
    def script(conn):
        conn.handshake(sec_types=(2,))
        conn.send(b"\x00" * 16)
        conn.recv(16)
        conn.send(struct.pack("!I", 1) + struct.pack("!I", 3) + b"bad")

    rfb, server, _ = run(script)
    with pytest.raises(auth_exception.AuthException) as exc_info:
        rfb.vnc_auth("wrong")
    server.join()
    assert exc_info.value.secresult == sec_result.SecResult.FAILED
    assert exc_info.value.reason == "bad"
    assert str(exc_info.value) == "bad"


def test_version_3_7_auth_failure_has_no_reason():
    def script(conn):
        conn.handshake(version=b"RFB 003.007\n", sec_types=(2,))
        conn.send(b"\x00" * 16)
        conn.recv(16)
        conn.send(struct.pack("!I", 2))

    rfb, server, _ = run(script)
    with pytest.raises(auth_exception.AuthException) as exc_info:
        rfb.vnc_auth("wrong")
    server.join()
    assert (
        exc_info.value.secresult
        == sec_result.SecResult.FAILED_TOO_MANY_ATTEMPTS
    )
    assert exc_info.value.reason == ""


def test_ard_diffie_hellman_auth():
    server_private = 0x1234567890ABCDEF1234567890ABCDEF
    key_size = 128
    received = {}

    def script(conn):
        conn.send(b"RFB 003.889\n")
        conn.expect(b"RFB 003.008\n")
        conn.send(bytes([1, 30]))
        assert conn.recv(1)[0] == 30
        server_public = pow(2, server_private, DH_PRIME)
        conn.send(
            struct.pack("!HH", 2, key_size)
            + DH_PRIME.to_bytes(key_size, "big")
            + server_public.to_bytes(key_size, "big")
        )
        ciphertext = conn.recv(128)
        client_public = int.from_bytes(conn.recv(key_size), "big")
        shared = pow(client_public, server_private, DH_PRIME)
        key = hashlib.md5(shared.to_bytes(key_size, "big")).digest()
        decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        plain = decryptor.update(ciphertext) + decryptor.finalize()
        received["username"] = plain[:64].split(b"\0")[0]
        received["password"] = plain[64:].split(b"\0")[0]
        conn.send(struct.pack("!I", 0))
        conn.server_init()

    rfb, server, _ = run(script)
    assert rfb.sec_type == sec_types.SecTypes.DIFFIE_HELLMAN_AUTH
    rfb.authenticate(username="alice", password="pässword")
    server.join()
    rfb.close()
    assert received == {
        "username": b"alice",
        "password": "pässword".encode(),
    }


def test_security_preference_order():
    def script(conn):
        assert conn.handshake(sec_types=(1, 2, 30)) == 2

    rfb, server, _ = run(
        script,
        security_types=(
            sec_types.SecTypes.VNC_AUTH,
            sec_types.SecTypes.NONE,
        ),
    )
    server.join()
    rfb.close()


def test_unsupported_security_types():
    def script(conn):
        conn.send(b"RFB 003.008\n")
        conn.expect(b"RFB 003.008\n")
        conn.send(bytes([2, 18, 19]))

    with pytest.raises(errors.UnsupportedSecurityError):
        run(script)


def test_connection_failed_with_reason():
    def script(conn):
        conn.send(b"RFB 003.008\n")
        conn.expect(b"RFB 003.008\n")
        conn.send(b"\x00" + struct.pack("!I", 4) + b"busy")

    with pytest.raises(errors.ConnectionFailed, match="busy"):
        run(script)


def test_server_disconnect_is_reported():
    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.server_init()
        conn.close()

    rfb, server, callback = run(script, auth=lambda c: c.no_auth())
    server.join()
    error = callback.wait_for("disconnected")[0]
    assert isinstance(error, ConnectionError)
    rfb.close()


def test_unsupported_encoding_is_reported():
    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.server_init()
        conn.send(struct.pack("!BxH", 0, 1) + rect_header(0, 0, 1, 1, 7))
        conn.reader.read()  # wait for the client to hang up

    rfb, server, callback = run(script, auth=lambda c: c.no_auth())
    error = callback.wait_for("disconnected")[0]
    assert isinstance(error, errors.ProtocolError)
    rfb.close()
    server.join()


def test_close_reports_clean_disconnect():
    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.server_init()
        conn.reader.read()

    rfb, server, callback = run(script, auth=lambda c: c.no_auth())
    assert rfb.connected
    rfb.close()
    assert callback.wait_for("disconnected") == (None,)
    assert not rfb.connected
    # Input after close is silently dropped
    rfb.key_down("a")
    server.join()


@pytest.mark.parametrize(
    "version,shared,expected",
    [
        (b"RFB 003.008\n", None, 1),
        (b"RFB 003.889\n", None, 1),
        (b"RFB 003.889\n", False, 0),
        (b"RFB 003.008\n", False, 0),
    ],
)
def test_client_init_shared_flag(version, shared, expected):
    flags = []

    def script(conn):
        conn.handshake(version=version)
        conn.send(struct.pack("!I", 0))
        conn.server_init()
        flags.append(conn.client_init)

    rfb, server, _ = run(script, auth=lambda c: c.no_auth(), shared=shared)
    server.join()
    rfb.close()
    assert flags == [expected]


def test_server_init_timeout_is_explained():
    release = threading.Event()

    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.recv(1)  # ClientInit, then never send ServerInit
        release.wait(5)

    callback = RecordingCallback()
    server = FakeServer(script)
    rfb = client.Client(callback, init_timeout=0.5)
    rfb.connect("127.0.0.1", server.port, timeout=5)
    with pytest.raises(errors.ConnectionFailed, match="did not start"):
        rfb.authenticate()
    release.set()
    rfb.close()
    server.join()


def test_ard_auth_failure_has_no_reason():
    def script(conn):
        conn.handshake(version=b"RFB 003.889\n", sec_types=(2,))
        conn.send(b"\x00" * 16)
        conn.recv(16)
        conn.send(struct.pack("!I", 1))  # no reason string follows
        conn.reader.read()

    rfb, server, _ = run(script)
    with pytest.raises(auth_exception.AuthException) as exc_info:
        rfb.vnc_auth("wrong")
    assert exc_info.value.reason == ""
    server.join()


def test_slow_server_init_is_tolerated():
    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        time.sleep(1.5)  # longer than the connect timeout below
        conn.server_init()

    rfb, server, _ = run(script, auth=None)
    rfb.sock.settimeout(0.5)  # as if the connect timeout were 0.5s
    rfb.no_auth()
    server.join()
    rfb.close()


# ----------------------------------------------------------------------
# Cancelling a connection from another thread


def _close_after(rfb, delay):
    timer = threading.Timer(delay, rfb.close)
    timer.start()
    return timer


def test_close_cancels_waiting_for_greeting():
    """A server that accepts but never speaks can be abandoned."""
    release = threading.Event()

    def script(_conn):
        release.wait(10)

    server = FakeServer(script)
    rfb = client.Client(RecordingCallback())
    _close_after(rfb, 0.3)
    start = time.monotonic()
    with pytest.raises((OSError, errors.RFBError)):
        rfb.connect("127.0.0.1", server.port, timeout=10)
    assert time.monotonic() - start < 3
    release.set()
    server.join()


def test_close_cancels_waiting_for_server_init():
    """Logged in, but the session never starts: Cancel ends the wait."""
    release = threading.Event()

    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.recv(1)  # ClientInit
        release.wait(10)

    rfb, server, callback = run(script)
    _close_after(rfb, 0.3)
    start = time.monotonic()
    with pytest.raises((OSError, errors.RFBError)):
        rfb.no_auth()
    assert time.monotonic() - start < 3
    assert rfb.closed
    release.set()
    server.join()
    assert callback.events.empty()


def test_close_during_tcp_connect(monkeypatch):
    """close() while the TCP connection is still being made."""
    server = FakeServer(lambda conn: None)
    rfb = client.Client(RecordingCallback())
    made = []
    real_create = client.socket.create_connection

    def create_connection(*args, **kwargs):
        rfb.close()  # the user cancels before the connection is made
        sock = real_create(*args, **kwargs)
        made.append(sock)
        return sock

    monkeypatch.setattr(client.socket, "create_connection", create_connection)
    with pytest.raises(errors.ConnectionCancelled):
        rfb.connect("127.0.0.1", server.port, timeout=5)
    assert made[0].fileno() == -1  # the late socket was closed
    assert rfb.sock is None
    server.join()


def test_connect_after_close_is_refused():
    rfb = client.Client(RecordingCallback())
    rfb.close()
    with pytest.raises(errors.ConnectionCancelled):
        rfb.connect("127.0.0.1", 9)


# ----------------------------------------------------------------------
# ExtendedDesktopSize and SetDesktopSize


def _extended_desktop_size(reason, status, width, height, screens):
    return (
        struct.pack("!BxH", 0, 1)
        + rect_header(reason, status, width, height, -308)
        + desktop_size.pack_layout(screens)
    )


def test_set_desktop_size():
    received = {}
    step = threading.Event()

    def script(conn):
        conn.handshake()
        conn.send(struct.pack("!I", 0))
        conn.server_init(width=4, height=2)
        # The initial reply that shows the server supports resizing
        conn.send(
            _extended_desktop_size(0, 0, 4, 2, [Screen(7, 0, 0, 4, 2, 1)])
        )
        conn.recv_update_request()
        step.wait(5)
        received["request"] = conn.recv(8 + 16)
        # Accept it
        conn.send(
            _extended_desktop_size(1, 0, 8, 6, [Screen(7, 0, 0, 8, 6, 1)])
        )
        received["after_resize"] = conn.recv_update_request()
        received["second"] = conn.recv(8 + 16)
        # Refuse the next one; the size stays the same
        conn.send(
            _extended_desktop_size(1, 1, 8, 6, [Screen(7, 0, 0, 8, 6, 1)])
        )
        conn.recv_update_request()

    rfb, server, callback = run(script)
    try:
        assert not rfb.can_resize_desktop
        rfb.no_auth()
        assert callback.wait_for("fb_resize") == (4, 2)
        assert rfb.can_resize_desktop
        assert rfb.screens == [Screen(7, 0, 0, 4, 2, 1)]

        rfb.set_desktop_size(8, 6)
        step.set()
        assert callback.wait_for("fb_resize") == (8, 6)
        assert (rfb.fb_width, rfb.fb_height) == (8, 6)

        rfb.set_desktop_size(16, 12)
        assert callback.wait_for("desktop_resize_refused") == (
            desktop_size.Status.PROHIBITED,
        )
        server.join()
        assert (rfb.fb_width, rfb.fb_height) == (8, 6)
    finally:
        rfb.close()

    # The server's screen id and flags are kept in the request
    assert received["request"] == struct.pack(
        "!BxHHBx", 251, 8, 6, 1
    ) + struct.pack("!IHHHHI", 7, 0, 0, 8, 6, 1)
    assert received["second"][2:6] == struct.pack("!HH", 16, 12)
    # After a resize the whole new screen is requested
    assert received["after_resize"] == (3, 0, 0, 0, 8, 6)


def test_set_desktop_size_with_several_screens_is_refused_locally():
    rfb = client.Client(RecordingCallback())
    rfb.screens = [Screen(1, 0, 0, 10, 10), Screen(2, 10, 0, 10, 10)]
    with pytest.raises(ValueError):
        rfb.set_desktop_size(20, 10)
