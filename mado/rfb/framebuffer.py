# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import threading


# Bytes per pixel.  The framebuffer always stores pixels in
# pixel_format.CLIENT_PIXEL_FORMAT, which is B, G, R, X in memory.
BPP = 4


class Framebuffer:
    """A local copy of the remote framebuffer.

    Pixels are stored as a contiguous ``bytearray`` of 32-bit BGRX values,
    row by row.  All drawing operations are clipped to the framebuffer so a
    misbehaving server cannot corrupt memory or change the buffer size.

    The ``lock`` must be held by anyone reading ``data`` from another thread
    while the client thread may be drawing.
    """

    def __init__(self, width=0, height=0):
        self.lock = threading.RLock()
        self.width = 0
        self.height = 0
        self.data = bytearray()
        self.resize(width, height)

    def resize(self, width, height):
        with self.lock:
            old_data, old_width, old_height = (
                self.data,
                self.width,
                self.height,
            )
            self.width = width
            self.height = height
            self.data = bytearray(width * height * BPP)
            # Preserve whatever overlaps the old contents
            copy_w = min(width, old_width) * BPP
            for row in range(min(height, old_height)):
                src = row * old_width * BPP
                dst = row * width * BPP
                self.data[dst : dst + copy_w] = old_data[src : src + copy_w]

    def _clip(self, x, y, width, height):
        """Return the visible part of a rectangle or None."""
        x2 = min(x + width, self.width)
        y2 = min(y + height, self.height)
        if x >= x2 or y >= y2 or x < 0 or y < 0:
            return None
        return x, y, x2 - x, y2 - y

    def fill_rect(self, x, y, width, height, pixel):
        """Fill a rectangle with a single 4-byte pixel value."""
        clipped = self._clip(x, y, width, height)
        if clipped is None:
            return
        x, y, width, height = clipped
        row = bytes(pixel) * width
        stride = self.width * BPP
        offset = (y * self.width + x) * BPP
        data = self.data
        n = len(row)
        for _ in range(height):
            data[offset : offset + n] = row
            offset += stride

    def put_rect(self, x, y, width, height, pixels):
        """Copy ``width * height`` BGRX pixels into the framebuffer."""
        src_stride = width * BPP
        if len(pixels) < src_stride * height:
            raise ValueError("Not enough pixel data for rectangle")
        clipped = self._clip(x, y, width, height)
        if clipped is None:
            return
        _, _, cw, ch = clipped
        n = cw * BPP
        stride = self.width * BPP
        offset = (y * self.width + x) * BPP
        data = self.data
        if n == src_stride == stride:
            data[offset : offset + n * ch] = pixels[: n * ch]
            return
        src = 0
        for _ in range(ch):
            data[offset : offset + n] = pixels[src : src + n]
            offset += stride
            src += src_stride

    def copy_rect(self, src_x, src_y, x, y, width, height):
        """Copy a rectangle from one place in the framebuffer to another."""
        src = self._clip(src_x, src_y, width, height)
        dst = self._clip(x, y, width, height)
        if src is None or dst is None:
            return
        width = min(src[2], dst[2])
        height = min(src[3], dst[3])
        n = width * BPP
        rows = range(height)
        if y > src_y:
            # Copy bottom-up so overlapping regions are not clobbered
            rows = reversed(rows)
        data = self.data
        for row in rows:
            s = ((src_y + row) * self.width + src_x) * BPP
            d = ((y + row) * self.width + x) * BPP
            data[d : d + n] = data[s : s + n]

    def get_rect(self, x, y, width, height):
        """Return a copy of the pixels in a rectangle as bytes."""
        clipped = self._clip(x, y, width, height)
        if clipped is None:
            return b""
        x, y, width, height = clipped
        stride = self.width * BPP
        n = width * BPP
        offset = (y * self.width + x) * BPP
        return b"".join(
            bytes(self.data[o : o + n])
            for o in range(offset, offset + stride * height, stride)
        )

    def get_pixel(self, x, y):
        offset = (y * self.width + x) * BPP
        return bytes(self.data[offset : offset + BPP])
