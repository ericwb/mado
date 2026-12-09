# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import io
import struct

import pytest

from mado.rfb import ascii_str
from mado.rfb import client_init
from mado.rfb import cut_text
from mado.rfb import encodings
from mado.rfb import fb_update_req
from mado.rfb import key_event
from mado.rfb import pixel_format
from mado.rfb import pointer_event
from mado.rfb import rectangle
from mado.rfb import signed32
from mado.rfb import unsigned16


def test_int_round_trip():
    assert unsigned16.read(io.BytesIO(unsigned16.pack(0xBEEF))) == 0xBEEF
    assert signed32.read(io.BytesIO(signed32.pack(-308))) == -308


def test_short_read_raises():
    with pytest.raises(ConnectionAbortedError):
        unsigned16.read(io.BytesIO(b"\x01"))
    with pytest.raises(ConnectionAbortedError):
        ascii_str.read(io.BytesIO(b"\x00\x00\x00\x05abc"))


def test_string_round_trip():
    data = ascii_str.pack("héllo")
    assert ascii_str.read(io.BytesIO(data)) == "héllo"


def test_pixel_format_round_trip():
    fmt = pixel_format.PixelFormat(16, 16, 1, 1, 31, 63, 31, 11, 5, 0)
    assert pixel_format.PixelFormat.unpack(fmt.pack()) == fmt
    assert fmt.bytes_per_pixel == 2


def test_set_pixel_format():
    msg = pixel_format.pack_set_pixel_format(pixel_format.CLIENT_PIXEL_FORMAT)
    assert msg == bytes(
        [0, 0, 0, 0, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0]
    )


def test_set_encodings():
    msg = encodings.pack(
        [encodings.EncodingTypes.RAW, encodings.EncodingTypes.CURSOR]
    )
    assert msg == struct.pack("!BxHii", 2, 2, 0, -239)


def test_fb_update_request():
    assert fb_update_req.pack(1, 2, 3, 4, False) == struct.pack(
        "!BBHHHH", 3, 0, 1, 2, 3, 4
    )


def test_client_init_defaults_to_shared():
    assert client_init.pack() == b"\x01"
    assert client_init.pack(shared=False) == b"\x00"


def test_pointer_event_clamps():
    assert pointer_event.pack(0b101, -5, 70000) == struct.pack(
        "!BBHH", 5, 5, 0, 0xFFFF
    )


def test_cut_text():
    msg = cut_text.pack("a\r\nb€")
    assert msg == struct.pack("!BxxxI", 6, 4) + b"a\nb?"


def test_rectangle_unknown_encoding_kept_as_int():
    rect = rectangle.Rectangle(
        io.BytesIO(struct.pack("!HHHHi", 1, 2, 3, 4, 99))
    )
    assert (rect.x, rect.y, rect.width, rect.height) == (1, 2, 3, 4)
    assert rect.encoding == 99


@pytest.mark.parametrize(
    "keysym,keysym_num,char,expected",
    [
        ("a", 97, "a", 0x61),
        ("A", 65, "A", 0x41),
        ("Return", 0xFF0D, "\r", 0xFF0D),
        ("Tab", 0xFF09, "\t", 0xFF09),
        ("Caps_Lock", 0xFFE5, "", 0xFFE5),
        ("Prior", 0xFF55, "", 0xFF55),
        ("Next", 0xFF56, "", 0xFF56),
        ("KP_Enter", 0xFF8D, "\r", 0xFF8D),
        ("F12", 0xFFC9, "", 0xFFC9),
        ("Super_L", 0xFFEB, "", 0xFFEB),
        ("Option_L", 0, "", 0xFFE9),
        ("Command", 0, "", 0xFFE7),
        ("space", 32, " ", 0x20),
        ("bracketleft", 91, "[", 0x5B),
        ("adiaeresis", 0xE4, "ä", 0xE4),
        ("EuroSign", 0x20AC, "€", 0x20AC),
        ("??", 0, "€", 0x010020AC),
        ("??", 0, "", None),
    ],
)
def test_keysym_for(keysym, keysym_num, char, expected):
    assert key_event.keysym_for(keysym, keysym_num, char) == expected


def test_key_event_pack():
    assert key_event.pack(True, "Tab") == struct.pack("!BBxxI", 4, 1, 0xFF09)
    assert key_event.pack(False, 0x61) == struct.pack("!BBxxI", 4, 0, 0x61)
    with pytest.raises(ValueError):
        key_event.pack(True, "NotAKey")
