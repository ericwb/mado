# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct


EXCLUSIVE = 0x00
SHARED = 0x01


def pack(shared=True):
    """Build a ClientInit message (RFC 6143 section 7.3.1).

    :param bool shared: leave other clients connected (default) rather than
        asking the server to disconnect them
    """
    return struct.pack("!B", SHARED if shared else EXCLUSIVE)


def write(writer, shared=True):
    writer.write(pack(shared))
    writer.flush()
