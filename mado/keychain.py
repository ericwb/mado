# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Remember server passwords in the macOS Keychain.

Passwords never go in mado's preferences file.  They are kept as generic
password items in the login keychain, under the service name ``Mado``, and
are read and written with macOS's ``security`` tool, so mado needs no
extra libraries.  Each item is keyed by the server address and, for Apple
logins, the username.

The password is passed to ``security`` on standard input, never on the
command line where other processes could see it.  ``security`` prints
some passwords as hex, so they are stored base64-encoded to read back
unambiguously; Keychain Access shows that encoded form.

On other systems every function is a harmless no-op.
"""
import base64
import binascii
import getpass
import logging
import shutil
import subprocess
import sys

from mado.rfb import address as rfb_address

LOG = logging.getLogger(__name__)

SERVICE = "Mado"
SECURITY = "/usr/bin/security"
# Reading may wait for the user to unlock the keychain
TIMEOUT = 60
# security's status when no matching item exists
NOT_FOUND = 44
# security keeps at most 128 characters of a password given on stdin,
# which after base64 encoding leaves room for 96 bytes
MAX_ENCODED = 128
MAX_PASSWORD_BYTES = MAX_ENCODED // 4 * 3


def available():
    """Whether passwords can be remembered on this system."""
    return sys.platform == "darwin" and shutil.which(SECURITY) is not None


def account(address, username=None):
    """The Keychain account name for a server and optional username.

    The address is normalised, so ``myhost``, ``myhost:0`` and
    ``myhost:5900`` share one password.

    :raises ValueError: if the address is not valid
    """
    host, port = rfb_address.parse_address(address)
    if ":" in host:
        host = f"[{host}]"
    server = f"{host}:{port}"
    return f"{username}@{server}" if username else server


def _run(args, stdin=None):
    return subprocess.run(
        [SECURITY, *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
        # Without a controlling terminal security reads the password from
        # stdin; with one (mado started from a shell) it would prompt on
        # the terminal instead and never finish
        start_new_session=True,
    )


def get_password(address, username=None):
    """The remembered password, or None if there is none."""
    if not available():
        return None
    try:
        name = account(address, username)
        result = _run(
            ["find-generic-password", "-s", SERVICE, "-a", name, "-w"]
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        LOG.debug("Keychain lookup failed", exc_info=True)
        return None
    if result.returncode != 0:
        if result.returncode != NOT_FOUND:
            LOG.debug("Keychain lookup failed: %s", result.stderr.strip())
        return None
    try:
        return base64.b64decode(result.stdout.strip(), validate=True).decode(
            "utf-8"
        )
    except (binascii.Error, UnicodeDecodeError):
        LOG.debug("Keychain item for %s is not one of mado's", name)
        return None


def set_password(address, password, username=None):
    """Remember a password, replacing any already stored.

    Passwords longer than ``MAX_PASSWORD_BYTES`` (in UTF-8) cannot be
    stored.

    :returns: True if it was stored and reads back correctly
    """
    if not available() or not can_store(password):
        return False
    try:
        name = account(address, username)
    except ValueError:
        return False
    encoded = base64.b64encode(password.encode("utf-8")).decode("ascii")
    try:
        # With -w last, security asks for the password twice on stdin
        result = _run(
            [
                "add-generic-password",
                "-U",
                "-s",
                SERVICE,
                "-a",
                name,
                "-l",
                f"{SERVICE} ({name})",
                "-D",
                "VNC password",
                "-w",
            ],
            stdin=f"{encoded}\n{encoded}\n",
        )
    except (OSError, subprocess.SubprocessError):
        LOG.debug("Keychain store failed", exc_info=True)
        return False
    if result.returncode != 0:
        LOG.debug("Keychain store failed: %s", result.stderr.strip())
        return False
    if get_password(address, username) != password:
        LOG.warning("Password for %s did not read back correctly", name)
        delete_password(address, username)
        return False
    return True


def delete_password(address, username=None):
    """Forget a remembered password.

    :returns: True if one was removed
    """
    if not available():
        return False
    try:
        name = account(address, username)
        result = _run(["delete-generic-password", "-s", SERVICE, "-a", name])
    except (ValueError, OSError, subprocess.SubprocessError):
        LOG.debug("Keychain delete failed", exc_info=True)
        return False
    return result.returncode == 0


def can_store(password):
    """Whether ``password`` is short enough to be remembered."""
    return len(password.encode("utf-8")) <= MAX_PASSWORD_BYTES


def _usernames(username):
    # A saved connection with no username logs in as the local user
    return [None, username or getpass.getuser()]


def has_server_password(address, username=None):
    """Whether any password is remembered for a saved connection.

    Checks both the server's VNC password and the Apple login password
    for ``username`` (the local user if empty).
    """
    return any(
        get_password(address, user) is not None
        for user in _usernames(username)
    )


def forget_server(address, username=None):
    """Forget the passwords :func:`has_server_password` looks for.

    :returns: True if any were removed
    """
    removed = [delete_password(address, user) for user in _usernames(username)]
    return any(removed)
