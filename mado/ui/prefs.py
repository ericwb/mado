# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent preferences: recent and saved connections.

Kept free of Tk so it can be unit tested.
"""
import contextlib
import dataclasses
import os
import plistlib
import sys
import tempfile

from mado import wol
from mado.rfb import address as rfb_address

if sys.platform == "darwin":
    PLIST_FILE = os.path.expanduser(
        "~/Library/Preferences/com.github.mado.plist"
    )
else:
    PLIST_FILE = os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
        "mado",
        "mado.plist",
    )


def load_prefs():
    try:
        with open(PLIST_FILE, "rb") as file:
            data = plistlib.load(file)
    except (OSError, plistlib.InvalidFileException, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("recent"), dict):
        data["recent"] = {}
    if not isinstance(data.get("connections"), list):
        data["connections"] = []
    return data


def save_prefs(data):
    """Replace the plist only after the entire new file closes successfully."""
    directory = os.path.dirname(PLIST_FILE)
    os.makedirs(directory, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    try:
        with temp:
            plistlib.dump(data, temp)
        os.replace(temp.name, PLIST_FILE)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp.name)


def update_recent(display_name=None, address=None):
    """Record a recent server, or clear the list when called without one."""
    data = load_prefs()
    recent = {}
    if address is not None:
        label = display_name or address
        recent[label] = address
        recent.update(
            (name, addr)
            for name, addr in data["recent"].items()
            if name != label and addr != address
        )
    data["recent"] = dict(list(recent.items())[:10])
    save_prefs(data)


@dataclasses.dataclass
class Connection:
    """A saved connection."""

    name: str
    address: str
    username: str = ""
    # None means zoom to fit, otherwise a fixed zoom factor
    scale: float | None = None
    shared: bool = True
    # Ask the server to resize its desktop to the window, if it can
    resize_remote: bool = False
    # The server's MAC address, for Wake-on-LAN, like 3c:22:fb:12:34:56
    mac: str = ""
    # How to send the Command key: "auto" (as Control unless the server
    # is a Mac), "control" or "command"
    command_key: str = "auto"

    def validate(self):
        """:raises ValueError: if the connection is not usable"""
        if not self.name.strip():
            raise ValueError("Please enter a name for the connection.")
        rfb_address.parse_address(self.address)
        if self.mac and not wol.is_usable(self.mac):
            raise ValueError(
                f"“{self.mac}” is not a MAC address, such as "
                "3c:22:fb:12:34:56."
            )

    def to_dict(self):
        data = {
            "name": self.name,
            "address": self.address,
            "username": self.username,
            "shared": self.shared,
            "resize_remote": self.resize_remote,
        }
        if self.mac:
            data["mac"] = self.mac
        if self.command_key != "auto":
            data["command_key"] = self.command_key
        # plist cannot store None, so zoom to fit is a missing key
        if self.scale is not None:
            data["scale"] = float(self.scale)
        return data

    @classmethod
    def from_dict(cls, data):
        """Build a connection from saved data, or None if it is invalid."""
        if not isinstance(data, dict):
            return None
        name, address = data.get("name"), data.get("address")
        if not isinstance(name, str) or not isinstance(address, str):
            return None
        scale = data.get("scale")
        if not isinstance(scale, (int, float)) or scale <= 0:
            scale = None
        username = data.get("username")
        return cls(
            name=name,
            address=address,
            username=username if isinstance(username, str) else "",
            scale=scale,
            shared=bool(data.get("shared", True)),
            resize_remote=bool(data.get("resize_remote", False)),
            mac=_mac(data.get("mac")),
            command_key=_command_key(data.get("command_key")),
        )


def _command_key(value):
    return value if value in ("auto", "control", "command") else "auto"


def _mac(value):
    """A saved MAC address in standard form, or "" if there is none."""
    if not isinstance(value, str) or not wol.is_usable(value):
        return ""
    return wol.format_mac(value)


def load_connections():
    connections = []
    for item in load_prefs()["connections"]:
        connection = Connection.from_dict(item)
        if connection is not None:
            connections.append(connection)
    return connections


def save_connections(connections):
    data = load_prefs()
    data["connections"] = [
        c.to_dict()
        for c in sorted(connections, key=lambda c: c.name.casefold())
    ]
    save_prefs(data)


def find_connection(connections, name=None, address=None):
    """Find a saved connection by name (case-insensitive) or address."""
    for connection in connections:
        if name is not None and (
            connection.name.casefold() == name.strip().casefold()
        ):
            return connection
        if address is not None and rfb_address.same_server(
            connection.address, address
        ):
            return connection
    return None


def put_connection(connection, replacing=None):
    """Add or update a saved connection.

    :param replacing: the name of the connection being edited, if any
    :raises ValueError: if the connection is invalid or its name is taken
    """
    connection.validate()
    connections = load_connections()
    if replacing is not None:
        old = find_connection(connections, name=replacing)
        if old is not None:
            connections.remove(old)
    clash = find_connection(connections, name=connection.name)
    if clash is not None:
        raise ValueError(f"A connection named “{clash.name}” already exists.")
    connections.append(connection)
    save_connections(connections)


def delete_connection(name):
    connections = load_connections()
    old = find_connection(connections, name=name)
    if old is not None:
        connections.remove(old)
        save_connections(connections)
