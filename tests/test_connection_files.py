# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import datetime
import json
import plistlib

import pytest

from mado.ui import connection_files as files
from mado.ui import prefs
from mado.ui.prefs import Connection

NOW = datetime.datetime(2026, 12, 9, 12, 0, tzinfo=datetime.timezone.utc)

TIGERVNC = b"""TigerVNC Configuration file Version 1.0

ServerName=ubuntu.local:1
X509CA=
Shared=0
PasswordFile=
"""

TIGERVNC_PORT = (
    b"TigerVNC Configuration file Version 1.0\n\nServerName=[fe80::1]::5905\n"
)

REALVNC = b"""[Connection]
Host=imac.local
Password=6a2f3e4d5c6b7a89
[Options]
UseLocalCursor=1
Shared=1
UserName=eric
"""

ULTRAVNC = b"""[connection]
host=10.0.0.5
port=5901
password=0123456789abcdef
[options]
shared=1
"""


# ----------------------------------------------------------------------
# JSON


def test_export_has_no_passwords_and_round_trips():
    connections = [
        Connection("zeta", "z.example:5901", "bob", 0.5, False, True),
        Connection("Alpha", "a.example"),
    ]
    text = files.export_json(connections, now=NOW)
    data = json.loads(text)
    assert data["format"] == "mado-connections"
    assert data["version"] == 1
    assert data["exported"] == "2026-12-09T12:00:00+00:00"
    assert [c["name"] for c in data["connections"]] == ["Alpha", "zeta"]
    assert "password" not in text.casefold()
    assert files.parse_json(text) == (sorted_by_name(connections), [])


def sorted_by_name(connections):
    return sorted(connections, key=lambda c: c.name.casefold())


def test_parse_json_reports_bad_entries():
    text = json.dumps(
        {
            "format": "mado-connections",
            "version": 1,
            "connections": [
                {"name": "Good", "address": "good.example", "extra": 1},
                {"name": "No address"},
                "nonsense",
                {"name": "Bad", "address": "host:notaport"},
            ],
        }
    )
    connections, problems = files.parse_json(text)
    assert connections == [Connection("Good", "good.example")]
    assert len(problems) == 3
    assert problems[1] == "Entry 3 is not a connection."
    assert problems[2].startswith("Bad: ")


def test_parse_json_accepts_a_bare_list():
    text = json.dumps([{"name": "A", "address": "a"}])
    assert files.parse_json(text) == ([Connection("A", "a")], [])


@pytest.mark.parametrize(
    "text,message",
    [
        ("not json", "not valid JSON"),
        ('{"format": "other"}', "not a Mado connections file"),
        ('{"format": "mado-connections", "version": 99}', "newer version"),
        ('{"format": "mado-connections", "version": 1}', "no connections"),
        ('"just a string"', "no connections"),
    ],
)
def test_parse_json_rejects(text, message):
    with pytest.raises(files.FileFormatError, match=message):
        files.parse_json(text)


# ----------------------------------------------------------------------
# Other viewers' files


@pytest.mark.parametrize(
    "data,expected",
    [
        (TIGERVNC, Connection("f", "ubuntu.local:5901", shared=False)),
        (TIGERVNC_PORT, Connection("f", "[fe80::1]:5905")),
        (REALVNC, Connection("f", "imac.local", "eric")),
        (ULTRAVNC, Connection("f", "10.0.0.5:5901")),
        (
            b"\xef\xbb\xbfServerName=host::6000\r\n",
            Connection("f", "host:6000"),
        ),
    ],
)
def test_viewer_files(data, expected):
    connection = files.parse_viewer_file(data, "f")
    assert connection == expected
    # Passwords in the files are never read
    assert "6a2f" not in repr(connection) and "0123" not in repr(connection)


@pytest.mark.parametrize("binary", [False, True])
def test_screen_sharing_vncloc(binary):
    fmt = plistlib.FMT_BINARY if binary else plistlib.FMT_XML
    data = plistlib.dumps({"URL": "vnc://eric:pw@imac.local:5901"}, fmt=fmt)
    assert files.parse_viewer_file(data, "iMac") == Connection(
        "iMac", "imac.local:5901", "eric"
    )


@pytest.mark.parametrize(
    "data,message",
    [
        (b"[Options]\nShared=1\n", "not a VNC connection file"),
        (b"Host=\n", "no server address"),
        (b"host=h\nport=abc\n", "Invalid port"),
        (b"ServerName=host::abc\n", "Invalid address"),
        (b"ServerName=host:notaport\n", "Invalid address"),
        (plistlib.dumps({"Other": 1}), "no vnc:// URL"),
        (plistlib.dumps({"URL": "http://x"}), "Not a vnc:// URL"),
        (b"<?xml version='1.0'?><broken", "not a valid .vncloc"),
    ],
)
def test_viewer_files_rejected(data, message):
    with pytest.raises(files.FileFormatError, match=message):
        files.parse_viewer_file(data, "f")


def test_read_file(tmp_path):
    vnc = tmp_path / "Office iMac.vnc"
    vnc.write_bytes(REALVNC)
    assert files.read_file(str(vnc)) == (
        [Connection("Office iMac", "imac.local", "eric")],
        [],
    )
    exported = tmp_path / "backup.json"
    exported.write_text(files.export_json([Connection("A", "a")]))
    assert files.read_file(str(exported)) == ([Connection("A", "a")], [])
    # JSON is recognised by its content too
    renamed = tmp_path / "backup.txt"
    renamed.write_text(exported.read_text())
    assert files.read_file(str(renamed))[0] == [Connection("A", "a")]
    with pytest.raises(OSError):
        files.read_file(str(tmp_path / "missing.vnc"))


# ----------------------------------------------------------------------
# Merging


def test_unique_name():
    assert files.unique_name("iMac", ["Mac"]) == "iMac"
    assert files.unique_name("iMac", ["IMAC"]) == "iMac (2)"
    assert files.unique_name("iMac", ["imac", "iMac (2)"]) == "iMac (3)"


class Decider:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, incoming, saved):
        self.asked.append((incoming.name, saved.name))
        return self.answers.pop(0)


def test_merge():
    existing = [
        Connection("iMac", "imac.local"),
        Connection("Ubuntu", "ubuntu:1"),
        Connection("Same", "same"),
    ]
    incoming = [
        Connection("New", "new"),
        Connection("Same", "same"),  # identical: nothing to ask
        Connection("imac", "other-imac"),
        Connection("UBUNTU", "ubuntu:2"),
        Connection("Ubuntu", "ubuntu:3"),
    ]
    decide = Decider(files.REPLACE, files.RENAME, files.SKIP)
    result = files.merge(existing, incoming, decide)
    assert decide.asked == [
        ("imac", "iMac"),
        ("UBUNTU", "Ubuntu"),
        ("Ubuntu", "Ubuntu"),
    ]
    assert sorted_by_name(result.connections) == [
        Connection("imac", "other-imac"),
        Connection("New", "new"),
        Connection("Same", "same"),
        Connection("Ubuntu", "ubuntu:1"),
        Connection("UBUNTU (2)", "ubuntu:2"),
    ]
    assert (
        result.added,
        result.replaced,
        result.renamed,
        result.skipped,
        result.unchanged,
    ) == (1, 1, 1, 1, 1)
    assert result.summary() == (
        "1 added, 1 replaced, 1 added under a new name, 1 already saved, "
        "1 skipped"
    )
    # Nothing was saved
    assert existing[0] == Connection("iMac", "imac.local")


def test_merge_nothing():
    assert files.merge([], [], Decider()).summary() == "nothing to import"


def test_import_saves_through_prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(prefs, "PLIST_FILE", str(tmp_path / "mado.plist"))
    prefs.put_connection(Connection("A", "a"))
    result = files.merge(
        prefs.load_connections(), [Connection("B", "b")], Decider()
    )
    prefs.save_connections(result.connections)
    assert [c.name for c in prefs.load_connections()] == ["A", "B"]
