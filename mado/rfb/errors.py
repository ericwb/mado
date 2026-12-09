# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later


class RFBError(Exception):
    """Base class for RFB protocol errors."""


class ProtocolError(RFBError):
    """The server sent something that violates the protocol."""


class UnsupportedSecurityError(RFBError):
    """No mutually supported security type could be negotiated."""


class ConnectionFailed(RFBError):
    """The server refused the connection and gave a reason."""


class ConnectionCancelled(RFBError):
    """The connection was closed before it was established."""
