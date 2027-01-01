# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import plistlib

import pytest

from mado.ui import prefs
from mado.ui import scaling


@pytest.fixture(autouse=True)
def plist(tmp_path, monkeypatch):
    path = tmp_path / "prefs" / "mado.plist"
    monkeypatch.setattr(prefs, "PLIST_FILE", str(path))
    return path


def test_missing_file_gives_defaults():
    assert prefs.load_prefs() == {"recent": {}, "connections": []}
    assert prefs.load_connections() == []


def test_corrupt_file_gives_defaults(plist):
    plist.parent.mkdir()
    plist.write_bytes(b"not a plist")
    assert prefs.load_connections() == []


def test_existing_recent_list_is_kept(plist):
    plist.parent.mkdir()
    plist.write_bytes(plistlib.dumps({"recent": {"iMac": "10.0.0.2"}}))
    prefs.put_connection(prefs.Connection("Office", "office:1"))
    data = plistlib.loads(plist.read_bytes())
    assert data["recent"] == {"iMac": "10.0.0.2"}
    assert data["connections"][0]["name"] == "Office"


@pytest.mark.parametrize("failure", ["write", "replace"])
def test_failed_save_preserves_connections(plist, monkeypatch, failure):
    office = prefs.Connection("Office", "office:1")
    prefs.put_connection(office)
    original = plist.read_bytes()

    def fail_write(data, file):
        file.write(b"partial")
        raise OSError("disk full")

    def fail_replace(source, destination):
        raise OSError("replace failed")

    if failure == "write":
        monkeypatch.setattr(plistlib, "dump", fail_write)
    else:
        monkeypatch.setattr(prefs.os, "replace", fail_replace)
    with pytest.raises(OSError):
        prefs.put_connection(prefs.Connection("Home", "home:1"))

    assert plist.read_bytes() == original
    assert prefs.load_connections() == [office]
    assert list(plist.parent.iterdir()) == [plist]


def test_update_and_clear_recent_preserve_connections():
    office = prefs.Connection("Office", "office:1")
    prefs.put_connection(office)
    prefs.update_recent("First", "home:1")
    prefs.update_recent("Home", "home:1")
    assert prefs.load_prefs()["recent"] == {"Home": "home:1"}
    prefs.update_recent()
    assert prefs.load_prefs()["recent"] == {}
    assert prefs.load_connections() == [office]


def test_round_trip_and_sorting():
    prefs.put_connection(
        prefs.Connection("zeta", "z.example", "bob", scale=0.5, shared=False)
    )
    prefs.put_connection(prefs.Connection("Alpha", "a.example"))
    assert prefs.load_connections() == [
        prefs.Connection("Alpha", "a.example", "", None, True),
        prefs.Connection("zeta", "z.example", "bob", 0.5, False),
    ]


def test_resize_remote_round_trip_and_old_entries(plist):
    prefs.put_connection(
        prefs.Connection("Ubuntu", "u.example", resize_remote=True)
    )
    assert prefs.load_connections()[0].resize_remote
    # Connections saved before the setting existed load with it off
    plist.write_bytes(
        plistlib.dumps(
            {"connections": [{"name": "Old", "address": "o.example"}]}
        )
    )
    assert not prefs.load_connections()[0].resize_remote


def test_find_connection_by_equivalent_address():
    prefs.put_connection(prefs.Connection("iMac", "iMac.local:0"))
    prefs.put_connection(prefs.Connection("Other", "imac.local:1"))
    connections = prefs.load_connections()
    assert prefs.find_connection(connections, address="imac.local").name == (
        "iMac"
    )
    assert prefs.find_connection(
        connections, address="imac.local:5901"
    ).name == ("Other")
    assert prefs.find_connection(connections, address="imac.local:2") is None


def test_mac_address(plist):
    prefs.put_connection(
        prefs.Connection("iMac", "imac.local", mac="3c:22:fb:12:34:56")
    )
    assert prefs.load_connections()[0].mac == "3c:22:fb:12:34:56"
    with pytest.raises(ValueError, match="not a MAC address"):
        prefs.put_connection(prefs.Connection("Bad", "b", mac="nonsense"))
    # Saved in another form, or broken, by hand
    plist.write_bytes(
        plistlib.dumps(
            {
                "connections": [
                    {"name": "A", "address": "a", "mac": "3C-22-FB-2-4-A"},
                    {"name": "B", "address": "b", "mac": "garbage"},
                    {"name": "C", "address": "c", "mac": 42},
                ]
            }
        )
    )
    assert [c.mac for c in prefs.load_connections()] == [
        "3c:22:fb:02:04:0a",
        "",
        "",
    ]


def test_command_key(plist):
    prefs.put_connection(
        prefs.Connection("Ubuntu", "u", command_key="command")
    )
    assert prefs.load_connections()[0].command_key == "command"
    # The default is not stored
    prefs.put_connection(prefs.Connection("Mac", "m"))
    data = plistlib.loads(plist.read_bytes())
    assert "command_key" not in data["connections"][0]
    plist.write_bytes(
        plistlib.dumps(
            {"connections": [{"name": "A", "address": "a", "command_key": 7}]}
        )
    )
    assert prefs.load_connections()[0].command_key == "auto"


def test_duplicate_name_rejected():
    prefs.put_connection(prefs.Connection("iMac", "a"))
    with pytest.raises(ValueError, match="already exists"):
        prefs.put_connection(prefs.Connection("IMAC", "b"))


def test_edit_and_rename():
    prefs.put_connection(prefs.Connection("iMac", "a"))
    prefs.put_connection(prefs.Connection("Mac", "b"))
    prefs.put_connection(
        prefs.Connection("Studio iMac", "a:5901"), replacing="iMac"
    )
    names = [c.name for c in prefs.load_connections()]
    assert names == ["Mac", "Studio iMac"]
    # Saving an edit without renaming is not a clash with itself
    prefs.put_connection(
        prefs.Connection("Mac", "c", scale=1.0), replacing="Mac"
    )
    assert prefs.find_connection(prefs.load_connections(), name="mac") == (
        prefs.Connection("Mac", "c", scale=1.0)
    )
    # Renaming onto another connection's name is refused
    with pytest.raises(ValueError):
        prefs.put_connection(
            prefs.Connection("Mac", "a"), replacing="Studio iMac"
        )


@pytest.mark.parametrize(
    "conn",
    [prefs.Connection("", "host"), prefs.Connection("x", "host:abc")],
)
def test_invalid_connection_rejected(conn):
    with pytest.raises(ValueError):
        prefs.put_connection(conn)
    assert prefs.load_connections() == []


def test_delete():
    prefs.put_connection(prefs.Connection("iMac", "a"))
    prefs.delete_connection("imac")
    prefs.delete_connection("missing")
    assert prefs.load_connections() == []


def test_find_by_address():
    conns = [prefs.Connection("iMac", "192.168.4.81")]
    assert prefs.find_connection(conns, address="192.168.4.81") is conns[0]
    assert prefs.find_connection(conns, address="192.168.4.82") is None


def test_bad_entries_are_skipped(plist):
    plist.parent.mkdir()
    plist.write_bytes(
        plistlib.dumps(
            {
                "connections": [
                    "junk",
                    {"name": "no address"},
                    {"name": "ok", "address": "h", "scale": -1},
                ]
            }
        )
    )
    assert prefs.load_connections() == [prefs.Connection("ok", "h")]


@pytest.mark.parametrize(
    "label,scale",
    [("Zoom to fit", None), ("", None), ("50%", 0.5), (" 80 % ", 0.8)],
)
def test_parse_zoom(label, scale):
    assert scaling.parse_zoom(label) == scale


@pytest.mark.parametrize("label", ["big", "0%", "1000%"])
def test_parse_zoom_invalid(label):
    with pytest.raises(ValueError):
        scaling.parse_zoom(label)


def test_zoom_label():
    assert scaling.zoom_label(None) == "Zoom to fit"
    assert scaling.zoom_label(0.5) == "50%"
    assert scaling.zoom_label(0.8) == "80%"
