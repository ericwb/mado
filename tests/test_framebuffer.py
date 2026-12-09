# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from mado.rfb import framebuffer
from tests.helpers import expected_fb
from tests.helpers import pixel


RED = pixel(255, 0, 0)
GREEN = pixel(0, 255, 0)


def test_fill_rect_is_clipped():
    fb = framebuffer.Framebuffer(4, 4)
    fb.fill_rect(2, 2, 10, 10, RED)
    assert len(fb.data) == 4 * 4 * 4
    assert fb.data == expected_fb(4, 4, [(2, 2, 2, 2, RED)])


def test_put_rect_is_clipped():
    fb = framebuffer.Framebuffer(3, 3)
    fb.put_rect(2, 1, 2, 2, RED + GREEN + GREEN + RED)
    assert len(fb.data) == 3 * 3 * 4
    assert fb.data == expected_fb(
        3, 3, [(2, 1, 1, 1, RED), (2, 2, 1, 1, GREEN)]
    )


def test_put_rect_rejects_short_data():
    fb = framebuffer.Framebuffer(3, 3)
    with pytest.raises(ValueError):
        fb.put_rect(0, 0, 2, 2, RED)


def test_put_rect_full_width():
    fb = framebuffer.Framebuffer(2, 2)
    fb.put_rect(0, 0, 2, 2, RED * 2 + GREEN * 2)
    assert fb.data == RED * 2 + GREEN * 2


def test_out_of_bounds_is_ignored():
    fb = framebuffer.Framebuffer(2, 2)
    fb.fill_rect(5, 5, 1, 1, RED)
    fb.put_rect(5, 5, 1, 1, RED)
    fb.copy_rect(0, 0, 5, 5, 1, 1)
    assert fb.data == bytes(16)


def test_copy_rect_upwards_overlap():
    fb = framebuffer.Framebuffer(1, 3)
    fb.put_rect(0, 0, 1, 3, RED + GREEN + RED)
    fb.copy_rect(0, 1, 0, 0, 1, 2)
    assert fb.data == GREEN + RED + RED


def test_copy_rect_sideways_overlap():
    fb = framebuffer.Framebuffer(3, 1)
    fb.put_rect(0, 0, 3, 1, RED + GREEN + RED)
    fb.copy_rect(0, 0, 1, 0, 2, 1)
    assert fb.data == RED + RED + GREEN


def test_resize_preserves_contents():
    fb = framebuffer.Framebuffer(2, 2)
    fb.fill_rect(0, 0, 2, 2, RED)
    fb.resize(3, 1)
    assert fb.data == RED + RED + bytes(4)


def test_get_rect():
    fb = framebuffer.Framebuffer(3, 2)
    fb.fill_rect(1, 0, 2, 2, GREEN)
    assert fb.get_rect(0, 0, 2, 2) == bytes(4) + GREEN + bytes(4) + GREEN
    assert fb.get_pixel(2, 1) == GREEN
