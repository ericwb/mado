# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from mado.rfb import errors


class AuthException(errors.RFBError):
    """
    Exception raised when authentication has failed.
    """

    def __init__(self, secresult, reason=""):
        super().__init__(reason or f"Authentication failed ({secresult!r})")
        self.secresult = secresult
        self.reason = reason
