# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from mado.rfb import unsigned32
from mado.rfb import util


def read_ver(reader):
    return str(util.read_exact(reader, 12), encoding="ascii")


def write_ver(writer, data):
    writer.write(data.encode("ascii"))
    writer.flush()


def read(reader, encoding="utf-8"):
    """Read a U32 length-prefixed string."""
    length = unsigned32.read(reader)
    return read_len(reader, length, encoding)


def read_len(reader, length, encoding="utf-8"):
    return util.read_exact(reader, length).decode(encoding, errors="replace")


def pack(data, encoding="utf-8"):
    if isinstance(data, str):
        data = data.encode(encoding, errors="replace")
    return unsigned32.pack(len(data)) + data


def write(writer, data, encoding="utf-8"):
    writer.write(pack(data, encoding))
    writer.flush()
