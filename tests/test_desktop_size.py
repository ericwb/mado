# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import io
import struct

import pytest

from mado.rfb import desktop_size
from mado.rfb.desktop_size import Screen


def test_layout_round_trip():
    screens = [Screen(7, 0, 0, 1920, 1080, 0), Screen(9, 1920, 0, 800, 600)]
    data = desktop_size.pack_layout(screens)
    assert len(data) == 4 + 2 * 16
    assert desktop_size.read_layout(io.BytesIO(data)) == screens


def test_empty_layout():
    assert desktop_size.read_layout(io.BytesIO(b"\x00\x00\x00\x00")) == []


def test_set_desktop_size_message():
    screens = [Screen(7, 0, 0, 1280, 800, 3)]
    assert desktop_size.pack_set_desktop_size(1280, 800, screens) == (
        struct.pack("!BxHHBx", 251, 1280, 800, 1)
        + struct.pack("!IHHHHI", 7, 0, 0, 1280, 800, 3)
    )


@pytest.mark.parametrize("size", [(0, 10), (10, 0), (65536, 10)])
def test_set_desktop_size_range(size):
    with pytest.raises(ValueError):
        desktop_size.pack_set_desktop_size(*size, [])


def test_single_screen_keeps_server_screen_id_and_flags():
    current = [Screen(42, 0, 0, 100, 100, 5)]
    assert desktop_size.single_screen(300, 200, current) == [
        Screen(42, 0, 0, 300, 200, 5)
    ]
    assert desktop_size.single_screen(300, 200) == [
        Screen(0, 0, 0, 300, 200, 0)
    ]


def test_single_screen_refuses_to_replace_several():
    current = [Screen(1, 0, 0, 10, 10), Screen(2, 10, 0, 10, 10)]
    with pytest.raises(ValueError):
        desktop_size.single_screen(300, 200, current)


def test_status_messages():
    for status in desktop_size.Status:
        assert status.message
