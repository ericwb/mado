# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import msg_types


# RFB button numbers (bit n-1 of the button mask)
LEFT = 1
MIDDLE = 2
RIGHT = 3
WHEEL_UP = 4
WHEEL_DOWN = 5
WHEEL_LEFT = 6
WHEEL_RIGHT = 7


def button_bit(button):
    return 1 << (button - 1)


def pack(button_mask, x, y):
    """Build a PointerEvent message (RFC 6143 section 7.5.5)."""
    return struct.pack(
        "!BBHH",
        msg_types.ClientMessageTypes.POINTER_EVENT,
        button_mask & 0xFF,
        max(0, min(x, 0xFFFF)),
        max(0, min(y, 0xFFFF)),
    )


def write(writer, button_mask, x, y):
    writer.write(pack(button_mask, x, y))
    writer.flush()
