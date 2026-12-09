# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import dataclasses
import struct

from mado.rfb import msg_types
from mado.rfb import util


# +--------------+--------------+-----------------+
# | No. of bytes | Type [Value] | Description     |
# +--------------+--------------+-----------------+
# | 1            | U8           | bits-per-pixel  |
# | 1            | U8           | depth           |
# | 1            | U8           | big-endian-flag |
# | 1            | U8           | true-color-flag |
# | 2            | U16          | red-max         |
# | 2            | U16          | green-max       |
# | 2            | U16          | blue-max        |
# | 1            | U8           | red-shift       |
# | 1            | U8           | green-shift     |
# | 1            | U8           | blue-shift      |
# | 3            |              | padding         |
# +--------------+--------------+-----------------+
FORMAT = "!BBBBHHHBBBxxx"
SIZE = struct.calcsize(FORMAT)


@dataclasses.dataclass
class PixelFormat:
    bits_per_pixel: int = 32
    depth: int = 24
    big_endian: int = 0
    true_color: int = 1
    red_max: int = 255
    green_max: int = 255
    blue_max: int = 255
    red_shift: int = 16
    green_shift: int = 8
    blue_shift: int = 0

    @classmethod
    def read(cls, reader):
        return cls.unpack(util.read_exact(reader, SIZE))

    @classmethod
    def unpack(cls, data):
        return cls(*struct.unpack(FORMAT, data))

    def pack(self):
        return struct.pack(FORMAT, *dataclasses.astuple(self))

    @property
    def bytes_per_pixel(self):
        return self.bits_per_pixel // 8


# The pixel format mado always asks the server to use: 32 bits per pixel,
# little-endian, 8 bits per channel.  In memory each pixel is laid out as
# the bytes B, G, R, X which maps directly to Pillow's "BGRX" raw mode and
# lets the decoders copy server data straight into the framebuffer.
CLIENT_PIXEL_FORMAT = PixelFormat()


def pack_set_pixel_format(pix_format):
    """Build a SetPixelFormat message (RFC 6143 section 7.5.1)."""
    return (
        struct.pack("!Bxxx", msg_types.ClientMessageTypes.SET_PIXEL_FORMAT)
        + pix_format.pack()
    )
