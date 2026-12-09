# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from enum import IntEnum


class ServerMessageTypes(IntEnum):
    """Messages sent from server to client (RFC 6143 section 7.6)."""

    FRAMEBUFFER_UPDATE = 0
    SET_COLOR_MAP_ENTRIES = 1
    BELL = 2
    SERVER_CUT_TEXT = 3


class ClientMessageTypes(IntEnum):
    """Messages sent from client to server (RFC 6143 section 7.5)."""

    SET_PIXEL_FORMAT = 0
    FIX_COLOR_MAP_ENTRIES = 1  # obsolete, never sent
    SET_ENCODINGS = 2
    FRAMEBUFFER_UPDATE_REQUEST = 3
    KEY_EVENT = 4
    POINTER_EVENT = 5
    CLIENT_CUT_TEXT = 6
    SET_DESKTOP_SIZE = 251  # ExtendedDesktopSize extension
