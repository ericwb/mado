# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import msg_types


# RFC 6143 defines cut text as ISO 8859-1 (Latin-1).  Characters outside of
# Latin-1 cannot be represented and are replaced.
ENCODING = "latin-1"


def pack(text):
    """Build a ClientCutText message (RFC 6143 section 7.5.6)."""
    data = text.replace("\r\n", "\n").encode(ENCODING, errors="replace")
    return (
        struct.pack(
            "!BxxxI", msg_types.ClientMessageTypes.CLIENT_CUT_TEXT, len(data)
        )
        + data
    )


def write(writer, text):
    writer.write(pack(text))
    writer.flush()
