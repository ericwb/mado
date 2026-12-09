# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import errno


def read_exact(reader, size):
    """Read exactly ``size`` bytes from ``reader`` or raise.

    :raises ConnectionAbortedError: if the stream ends early
    """
    if size == 0:
        return b""
    data = reader.read(size)
    if data is None or len(data) != size:
        raise ConnectionAbortedError(
            errno.ECONNABORTED, "Connection closed by server"
        )
    return data
