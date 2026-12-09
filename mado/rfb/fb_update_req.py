# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import msg_types


def pack(x, y, width, height, incremental=True):
    """Build a FramebufferUpdateRequest (RFC 6143 section 7.5.3)."""
    return struct.pack(
        "!BBHHHH",
        msg_types.ClientMessageTypes.FRAMEBUFFER_UPDATE_REQUEST,
        1 if incremental else 0,
        x,
        y,
        width,
        height,
    )


def write(writer, x, y, width, height, incremental=True):
    writer.write(pack(x, y, width, height, incremental))
    writer.flush()
