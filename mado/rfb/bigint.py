# Copyright © 2024 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from mado.rfb import unsigned32
from mado.rfb import util


def read(reader) -> int:
    length = unsigned32.read(reader)
    return read_len(reader, length)


def read_len(reader, length: int) -> int:
    return int.from_bytes(util.read_exact(reader, length), byteorder="big")


def pack_len(num: int, length: int) -> bytes:
    return num.to_bytes(length, byteorder="big", signed=False)


def write_len(writer, num: int, length: int) -> None:
    writer.write(pack_len(num, length))
    writer.flush()
