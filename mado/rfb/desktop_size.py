# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ExtendedDesktopSize extension: screen layouts and SetDesktopSize.

See the RFB community specification ("ExtendedDesktopSize Pseudo-encoding"
and "SetDesktopSize").  A server that supports it lets the client ask for
a new desktop size, and describes the desktop as a list of screens.
"""
import dataclasses
import enum
import struct

from mado.rfb import msg_types
from mado.rfb import util

# Each screen in a layout is id, x, y, width, height, flags
SCREEN = struct.Struct("!IHHHHI")
# Largest size the message can describe
MAX_SIZE = 0xFFFF


class Reason(enum.IntEnum):
    """Why the server sent an ExtendedDesktopSize rectangle (its x)."""

    SERVER = 0  # changed on the server, or the initial reply
    THIS_CLIENT = 1  # in reply to our SetDesktopSize
    OTHER_CLIENT = 2  # another viewer resized the desktop


class Status(enum.IntEnum):
    """The result of a SetDesktopSize request (the rectangle's y)."""

    OK = 0
    PROHIBITED = 1
    OUT_OF_RESOURCES = 2
    INVALID_LAYOUT = 3

    @property
    def message(self):
        return {
            Status.OK: "The desktop was resized.",
            Status.PROHIBITED: "The server does not allow viewers to resize "
            "its desktop.",
            Status.OUT_OF_RESOURCES: "The server does not have the "
            "resources to resize its desktop.",
            Status.INVALID_LAYOUT: "The server rejected the requested "
            "screen layout.",
        }[self]


@dataclasses.dataclass(frozen=True)
class Screen:
    id: int
    x: int
    y: int
    width: int
    height: int
    flags: int = 0


def read_layout(reader):
    """Read the screen list that follows an ExtendedDesktopSize header.

    :returns: list of :class:`Screen`
    """
    count = util.read_exact(reader, 4)[0]  # number-of-screens, 3 padding
    data = util.read_exact(reader, count * SCREEN.size)
    return [
        Screen(*SCREEN.unpack_from(data, i * SCREEN.size))
        for i in range(count)
    ]


def pack_layout(screens):
    """The screen list as sent in an ExtendedDesktopSize rectangle."""
    return struct.pack("!B3x", len(screens)) + b"".join(
        SCREEN.pack(s.id, s.x, s.y, s.width, s.height, s.flags)
        for s in screens
    )


def single_screen(width, height, current=()):
    """A one-screen layout covering ``width`` by ``height``.

    Keeps the id and flags of the server's screen, if it has just one.

    :raises ValueError: if the server's desktop has several screens, which
        a single screen would replace
    """
    if len(current) > 1:
        raise ValueError("The remote desktop has more than one screen.")
    screen_id, flags = (current[0].id, current[0].flags) if current else (0, 0)
    return [Screen(screen_id, 0, 0, width, height, flags)]


def pack_set_desktop_size(width, height, screens):
    """Build a SetDesktopSize message (client message type 251).

    :raises ValueError: if the size is out of range
    """
    if not (1 <= width <= MAX_SIZE and 1 <= height <= MAX_SIZE):
        raise ValueError(f"Desktop size {width}x{height} is out of range")
    return struct.pack(
        "!BxHHBx",
        msg_types.ClientMessageTypes.SET_DESKTOP_SIZE,
        width,
        height,
        len(screens),
    ) + b"".join(
        SCREEN.pack(s.id, s.x, s.y, s.width, s.height, s.flags)
        for s in screens
    )
