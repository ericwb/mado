# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import ascii_str
from mado.rfb import pixel_format
from mado.rfb import util


# +--------------+--------------+------------------------------+
# | No. of bytes | Type [Value] | Description                  |
# +--------------+--------------+------------------------------+
# | 2            | U16          | framebuffer-width in pixels  |
# | 2            | U16          | framebuffer-height in pixels |
# | 16           | PIXEL_FORMAT | server-pixel-format          |
# | 4            | U32          | name-length                  |
# | name-length  | U8 array     | name-string                  |
# +--------------+--------------+------------------------------+
FORMAT = "!HH"


class ServerInitMsg:
    def __init__(self, reader):
        self.read(reader)

    def read(self, reader):
        data = util.read_exact(reader, struct.calcsize(FORMAT))
        self.fb_width, self.fb_height = struct.unpack(FORMAT, data)
        self.pix_format = pixel_format.PixelFormat.read(reader)
        self.name = ascii_str.read(reader)

    def __repr__(self):
        return f"ServerInitMsg: {vars(self)}"

    __str__ = __repr__
