# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export and import saved connections.

Mado's own format is JSON.  Connection files saved by other viewers can be
imported too: TigerVNC (``.tigervnc``, ``.vnc``), RealVNC and UltraVNC
(``.vnc``) and macOS Screen Sharing (``.vncloc``).

Passwords are never exported, and any password in an imported file is
ignored: Mado keeps passwords only in the Keychain.
"""
import dataclasses
import datetime
import ipaddress
import json
import os
import plistlib
import xml.parsers.expat

from mado.rfb import address as rfb_address
from mado.ui import prefs

FORMAT = "mado-connections"
VERSION = 1
# Extensions of files from other viewers
VIEWER_EXTENSIONS = (".vnc", ".tigervnc", ".vncloc")

SKIP, REPLACE, RENAME = "skip", "replace", "rename"


class FileFormatError(ValueError):
    """A file could not be imported."""


# ----------------------------------------------------------------------
# Mado's JSON format


def export_json(connections, now=None):
    """The JSON text for a list of :class:`prefs.Connection`."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    data = {
        "format": FORMAT,
        "version": VERSION,
        "exported": now.isoformat(timespec="seconds"),
        "connections": [
            c.to_dict()
            for c in sorted(connections, key=lambda c: c.name.casefold())
        ],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def parse_json(text):
    """:returns: (connections, problems) from Mado's JSON format

    :raises FileFormatError: if the text is not a Mado connections file
    """
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise FileFormatError(f"It is not valid JSON ({exc}).") from None
    if isinstance(data, dict):
        if data.get("format") != FORMAT:
            raise FileFormatError("It is not a Mado connections file.")
        if not isinstance(data.get("version"), int) or (
            data["version"] > VERSION
        ):
            raise FileFormatError(
                "It was saved by a newer version of Mado.  Please update "
                "Mado to import it."
            )
        items = data.get("connections")
    else:
        items = data
    if not isinstance(items, list):
        raise FileFormatError("It holds no connections.")

    connections, problems = [], []
    for number, item in enumerate(items, 1):
        connection = prefs.Connection.from_dict(item)
        if connection is None:
            problems.append(f"Entry {number} is not a connection.")
            continue
        try:
            connection.validate()
        except ValueError as exc:
            problems.append(f"{connection.name or f'Entry {number}'}: {exc}")
            continue
        connections.append(connection)
    return connections, problems


# ----------------------------------------------------------------------
# Other viewers' files


def _settings(text):
    """Key=value lines, with [sections] ignored; keys are lowercased."""
    settings = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#;[":
            continue
        key, sep, value = line.partition("=")
        if sep:
            settings.setdefault(key.strip().casefold(), value.strip())
    return settings


def _viewer_address(server, port=None):
    """A Mado address from a viewer's server and optional port setting.

    TigerVNC and RealVNC write ``host:N`` for display N and ``host::P``
    for TCP port P.
    """
    server = server.strip()
    if not server:
        raise FileFormatError("It has no server address.")
    if port:
        if not port.strip().isdigit():
            raise FileFormatError(f"Invalid port: {port}")
        return rfb_address.format_address(server.strip("[]"), int(port))
    if server.startswith("["):
        # [IPv6], [IPv6]:N or [IPv6]::P
        host, _sep, rest = server[1:].partition("]")
        if rest.startswith("::"):
            return _host_and_port(host, rest[2:], server)
    elif "::" in server and not _is_ipv6(server):
        host, _sep, tcp_port = server.rpartition("::")
        return _host_and_port(host, tcp_port, server)
    host, tcp_port = rfb_address.parse_address(server)
    return rfb_address.format_address(host, tcp_port)


def _host_and_port(host, tcp_port, server):
    if not host or not tcp_port.isdigit():
        raise FileFormatError(f"Invalid address: {server}")
    return rfb_address.format_address(host, int(tcp_port))


def _is_ipv6(text):
    try:
        ipaddress.IPv6Address(text.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _flag(value, default=True):
    if value is None:
        return default
    return value.strip().casefold() in ("1", "true", "yes", "on")


def parse_viewer_file(data, name):
    """A connection from another viewer's file.

    :param data: the file's bytes
    :param name: the name for the connection, usually the file's name
    :raises FileFormatError: if it is not a connection file Mado understands
    """
    try:
        if data.lstrip().startswith((b"<?xml", b"bplist")):
            return _parse_vncloc(data, name)
        text = data.decode("utf-8-sig", errors="replace")
        settings = _settings(text)
        server = settings.get("servername") or settings.get("host")
        if server is None:
            raise FileFormatError("It is not a VNC connection file.")
        address = _viewer_address(server, settings.get("port"))
        username = settings.get("username") or settings.get("user") or ""
        return prefs.Connection(
            name=name,
            address=address,
            username=username,
            shared=_flag(settings.get("shared")),
        )
    except ValueError as exc:
        if isinstance(exc, FileFormatError):
            raise
        raise FileFormatError(str(exc)) from None


def _parse_vncloc(data, name):
    """macOS Screen Sharing's .vncloc: a plist holding a vnc:// URL."""
    try:
        plist = plistlib.loads(data)
    except (
        plistlib.InvalidFileException,
        ValueError,
        xml.parsers.expat.ExpatError,
    ) as exc:
        raise FileFormatError(
            f"It is not a valid .vncloc file ({exc})."
        ) from None
    url = plist.get("URL") if isinstance(plist, dict) else None
    if not isinstance(url, str):
        raise FileFormatError("The .vncloc file has no vnc:// URL.")
    address, username = rfb_address.parse_vnc_url(url)
    return prefs.Connection(
        name=name, address=address, username=username or ""
    )


def read_file(path):
    """:returns: (connections, problems) from any supported file

    :raises FileFormatError: if the file cannot be imported at all
    :raises OSError: if it cannot be read
    """
    with open(path, "rb") as stream:
        data = stream.read()
    stem, extension = os.path.splitext(os.path.basename(path))
    extension = extension.casefold()
    if extension == ".json":
        return parse_json(data.decode("utf-8-sig", errors="replace"))
    if extension not in VIEWER_EXTENSIONS:
        # Perhaps a renamed export
        try:
            return parse_json(data.decode("utf-8-sig", errors="replace"))
        except FileFormatError:
            pass
    return [parse_viewer_file(data, stem or "Imported")], []


# ----------------------------------------------------------------------
# Merging into the saved connections


def unique_name(name, taken):
    """``name``, or ``name (2)``, ``name (3)``… if that is taken."""
    taken = {t.casefold() for t in taken}
    if name.casefold() not in taken:
        return name
    number = 2
    while f"{name} ({number})".casefold() in taken:
        number += 1
    return f"{name} ({number})"


@dataclasses.dataclass
class MergeResult:
    connections: list
    added: int = 0
    replaced: int = 0
    renamed: int = 0
    skipped: int = 0
    unchanged: int = 0

    def summary(self):
        parts = []
        for count, text in (
            (self.added, "added"),
            (self.replaced, "replaced"),
            (self.renamed, "added under a new name"),
            (self.unchanged, "already saved"),
            (self.skipped, "skipped"),
        ):
            if count:
                parts.append(f"{count} {text}")
        return ", ".join(parts) or "nothing to import"


def merge(existing, incoming, decide):
    """Merge imported connections into the saved ones.

    :param decide: called as ``decide(incoming, saved)`` when a name is
        already taken by a different connection; returns SKIP, REPLACE or
        RENAME
    :returns: a :class:`MergeResult`; nothing is saved
    """
    result = MergeResult(list(existing))
    for connection in incoming:
        clash = prefs.find_connection(result.connections, name=connection.name)
        if clash is None:
            result.connections.append(connection)
            result.added += 1
        elif clash == connection:
            result.unchanged += 1
        else:
            choice = decide(connection, clash)
            if choice == REPLACE:
                result.connections.remove(clash)
                result.connections.append(connection)
                result.replaced += 1
            elif choice == RENAME:
                name = unique_name(
                    connection.name, [c.name for c in result.connections]
                )
                result.connections.append(
                    dataclasses.replace(connection, name=name)
                )
                result.renamed += 1
            else:
                result.skipped += 1
    return result
