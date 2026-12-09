# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import encodings
from mado.rfb import util


# +--------------+--------------+---------------+
# | No. of bytes | Type [Value] | Description   |
# +--------------+--------------+---------------+
# | 2            | U16          | x-position    |
# | 2            | U16          | y-position    |
# | 2            | U16          | width         |
# | 2            | U16          | height        |
# | 4            | S32          | encoding-type |
# +--------------+--------------+---------------+
FORMAT = "!HHHHi"
SIZE = struct.calcsize(FORMAT)


class Rectangle:
    def __init__(self, reader=None, x=0, y=0, width=0, height=0, encoding=0):
        if reader is not None:
            self.read(reader)
        else:
            self.x, self.y = x, y
            self.width, self.height = width, height
            self.encoding = encoding

    def read(self, reader):
        self.x, self.y, self.width, self.height, encoding = struct.unpack(
            FORMAT, util.read_exact(reader, SIZE)
        )
        try:
            self.encoding = encodings.EncodingTypes(encoding)
        except ValueError:
            # Leave unknown encodings as a plain int so the caller can
            # report it.
            self.encoding = encoding

    def __repr__(self):
        return f"Rectangle: {vars(self)}"

    __str__ = __repr__
