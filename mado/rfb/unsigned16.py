# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from mado.rfb import util


SIZE = 2


def read(reader):
    return int.from_bytes(
        util.read_exact(reader, SIZE), byteorder="big", signed=False
    )


def pack(data):
    return data.to_bytes(SIZE, byteorder="big", signed=False)


def write(writer, data):
    writer.write(pack(data))
    writer.flush()
