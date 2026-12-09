# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
from PIL import Image

from mado.ui import scaling


def test_fit_scale_shrinks_to_fit():
    # Width is the limiting side here
    assert scaling.fit_scale(5120, 2880, 1472, 862) == pytest.approx(
        1472 / 5120
    )
    assert scaling.fit_scale(5120, 2880, 2000, 862) == pytest.approx(
        862 / 2880
    )


def test_fit_scale_does_not_upscale_by_default():
    assert scaling.fit_scale(800, 600, 1920, 1080) == 1.0
    assert scaling.fit_scale(800, 600, 1600, 1200, upscale=True) == 2.0


def test_zoom_steps():
    assert scaling.zoom_in(1.0) == 1.25
    assert scaling.zoom_out(1.0) == 0.9
    # From an in-between fit scale, go to the neighbouring step
    assert scaling.zoom_in(0.3) == 0.33
    assert scaling.zoom_out(0.3) == 0.25
    # Clamped at the ends
    assert scaling.zoom_out(0.25) == 0.25
    assert scaling.zoom_in(3.0) == 3.0


def test_map_region_identity():
    src, box, dest = scaling.map_region((10, 20, 30, 40), 100, 100, 1.0)
    assert src == (10, 20, 20, 20)
    assert box == (0, 0, 20, 20)
    assert dest == (10, 20, 20, 20)


def test_map_region_outside_is_none():
    assert scaling.map_region((100, 100, 120, 120), 100, 100, 0.5) is None


@pytest.mark.parametrize("scale", [0.3, 0.5, 0.67, 1.5])
def test_partial_redraws_match_full_resize(scale):
    """Redrawing tiles one at a time must match resizing the whole frame."""
    width, height = 97, 61
    source = Image.effect_noise((width, height), 64).convert("RGB")
    out_size = scaling.scaled_size(width, height, scale)
    full = source.resize(out_size, Image.Resampling.BILINEAR)

    canvas = Image.new("RGB", out_size)
    for y in range(0, height, 16):
        for x in range(0, width, 16):
            region = scaling.map_region(
                (x, y, x + 16, y + 16), width, height, scale
            )
            if region is None:
                continue
            src, box, dest = region
            tile = source.crop(
                (src[0], src[1], src[0] + src[2], src[1] + src[3])
            )
            tile = tile.resize(
                (dest[2], dest[3]), Image.Resampling.BILINEAR, box=box
            )
            canvas.paste(tile, (dest[0], dest[1]))

    diff = max(abs(a - b) for a, b in zip(canvas.tobytes(), full.tobytes()))
    assert diff <= 1
