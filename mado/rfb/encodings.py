# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct
from enum import IntEnum

from mado.rfb import msg_types


class EncodingTypes(IntEnum):
    RAW = 0
    COPY_RECT = 1
    RRE = 2
    CORRE = 4
    HEXTILE = 5
    ZLIB = 6
    ZLIBHEX = 8
    TRLE = 15
    ZRLE = 16

    # Pseudo-encodings
    DESKTOP_SIZE = -223
    LAST_RECT = -224
    CURSOR = -239
    DESKTOP_NAME = -307
    EXTENDED_DESKTOP_SIZE = -308
    XVP = -309
    CONTINUOUS_UPDATES = -313


# Encodings mado understands, in order of preference.  The server picks the
# first one in this list that it supports for each rectangle.
SUPPORTED_ENCODINGS = [
    EncodingTypes.ZRLE,
    EncodingTypes.TRLE,
    EncodingTypes.HEXTILE,
    EncodingTypes.ZLIB,
    EncodingTypes.CORRE,
    EncodingTypes.RRE,
    EncodingTypes.COPY_RECT,
    EncodingTypes.RAW,
    EncodingTypes.DESKTOP_SIZE,
    EncodingTypes.EXTENDED_DESKTOP_SIZE,
    EncodingTypes.LAST_RECT,
    EncodingTypes.CURSOR,
    EncodingTypes.DESKTOP_NAME,
]


def pack(supported_encodings):
    """Build a SetEncodings message (RFC 6143 section 7.5.2)."""
    return struct.pack(
        f"!BxH{len(supported_encodings)}i",
        msg_types.ClientMessageTypes.SET_ENCODINGS,
        len(supported_encodings),
        *(int(encoding) for encoding in supported_encodings),
    )


def write(writer, supported_encodings):
    writer.write(pack(supported_encodings))
    writer.flush()
