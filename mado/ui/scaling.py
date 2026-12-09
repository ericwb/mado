# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Display scaling helpers, kept free of Tk so they can be unit tested."""
import math

ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.25, 1.5, 2.0, 3.0)
MIN_SCALE = 0.05
MAX_SCALE = 4.0
_EPSILON = 0.005


def clamp_scale(scale):
    return max(MIN_SCALE, min(MAX_SCALE, scale))


def fit_scale(fb_width, fb_height, avail_width, avail_height, upscale=False):
    """Largest scale at which the framebuffer fits in the available area."""
    if fb_width <= 0 or fb_height <= 0:
        return 1.0
    scale = min(avail_width / fb_width, avail_height / fb_height)
    if not upscale:
        scale = min(scale, 1.0)
    return clamp_scale(scale)


def zoom_in(scale):
    for step in ZOOM_STEPS:
        if step > scale + _EPSILON:
            return step
    return clamp_scale(scale)


def zoom_out(scale):
    for step in reversed(ZOOM_STEPS):
        if step < scale - _EPSILON:
            return step
    return clamp_scale(scale)


def scaled_size(width, height, scale):
    return max(1, round(width * scale)), max(1, round(height * scale))


def map_region(box, fb_width, fb_height, scale):
    """Work out how to redraw a dirty framebuffer region at a scale.

    :param box: dirty region in framebuffer pixels as (x1, y1, x2, y2)
    :returns: None if nothing is visible, otherwise a tuple of

        * ``src``: integer (x, y, width, height) of framebuffer pixels to
          read, padded so the resampling filter has the neighbours it needs
        * ``resize_box``: float (x1, y1, x2, y2) within ``src`` for
          ``Image.resize(box=...)``
        * ``dest``: integer (x, y, width, height) in scaled pixels
    """
    out_w, out_h = scaled_size(fb_width, fb_height, scale)
    dx1 = max(0, math.floor(box[0] * scale))
    dy1 = max(0, math.floor(box[1] * scale))
    dx2 = min(out_w, math.ceil(box[2] * scale))
    dy2 = min(out_h, math.ceil(box[3] * scale))
    if dx1 >= dx2 or dy1 >= dy2:
        return None

    # Exact source area covered by the destination pixels.  Using the same
    # source-to-destination mapping as a full resize keeps separately
    # redrawn regions seamless.
    sx_scale = fb_width / out_w
    sy_scale = fb_height / out_h
    fx1, fx2 = dx1 * sx_scale, dx2 * sx_scale
    fy1, fy2 = dy1 * sy_scale, dy2 * sy_scale

    if (out_w, out_h) == (fb_width, fb_height):
        pad = 0  # 1:1, no resampling needed
    else:
        pad = math.ceil(max(sx_scale, sy_scale)) + 1
    sx1 = max(0, math.floor(fx1) - pad)
    sy1 = max(0, math.floor(fy1) - pad)
    sx2 = min(fb_width, math.ceil(fx2) + pad)
    sy2 = min(fb_height, math.ceil(fy2) + pad)

    return (
        (sx1, sy1, sx2 - sx1, sy2 - sy1),
        (fx1 - sx1, fy1 - sy1, fx2 - sx1, fy2 - sy1),
        (dx1, dy1, dx2 - dx1, dy2 - dy1),
    )


FIT_LABEL = "Zoom to fit"
ZOOM_CHOICES = [
    (FIT_LABEL, None),
    ("25%", 0.25),
    ("50%", 0.5),
    ("75%", 0.75),
    ("100%", 1.0),
    ("150%", 1.5),
    ("200%", 2.0),
]


def zoom_label(scale):
    for label, value in ZOOM_CHOICES:
        if value == scale:
            return label
    return f"{round(scale * 100)}%"


def parse_zoom(label):
    """Convert a zoom label such as "Zoom to fit" or "80%" to a scale."""
    label = label.strip()
    if label == FIT_LABEL or not label:
        return None
    try:
        value = float(label.rstrip("%").strip()) / 100
    except ValueError as exc:
        raise ValueError(
            "Zoom must be “Zoom to fit” or a percentage."
        ) from exc
    if not 0.05 <= value <= 4:
        raise ValueError("Zoom must be between 5% and 400%.")
    return value
