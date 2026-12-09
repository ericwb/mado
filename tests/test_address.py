# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from mado.rfb import address


@pytest.mark.parametrize(
    "text,expected",
    [
        ("host", ("host", 5900)),
        (" host.example.com ", ("host.example.com", 5900)),
        ("host:1", ("host", 5901)),
        ("host:5902", ("host", 5902)),
        ("10.0.0.1:0", ("10.0.0.1", 5900)),
        ("[::1]", ("::1", 5900)),
        ("[2001:db8::1]:5901", ("2001:db8::1", 5901)),
        ("2001:db8::1", ("2001:db8::1", 5900)),
    ],
)
def test_parse_address(text, expected):
    assert address.parse_address(text) == expected


@pytest.mark.parametrize(
    "text", ["", "host:", ":5900", "host:abc", "[::1", "[::1]x", "h:70000"]
)
def test_parse_address_invalid(text):
    with pytest.raises(ValueError):
        address.parse_address(text)


# ----------------------------------------------------------------------
# format_address, same_server and vnc:// URLs


@pytest.mark.parametrize(
    "host,port,expected",
    [
        ("imac.local", 5900, "imac.local"),
        ("imac.local", 5901, "imac.local:5901"),
        ("10.0.0.2", 443, "10.0.0.2:443"),
        ("fe80::1", 5900, "[fe80::1]"),
        ("2001:db8::1", 5902, "[2001:db8::1]:5902"),
    ],
)
def test_format_address_round_trips(host, port, expected):
    assert address.format_address(host, port) == expected
    assert address.parse_address(expected) == (host, port)


@pytest.mark.parametrize(
    "host,port", [("h", 22), ("h", 0), ("h", 65536), ("", 5900)]
)
def test_format_address_rejects(host, port):
    with pytest.raises(ValueError):
        address.format_address(host, port)


@pytest.mark.parametrize(
    "first,second,same",
    [
        ("imac.local", "iMac.local:0", True),
        ("imac.local:5901", "imac.local:1", True),
        ("imac.local", "imac.local:1", False),
        ("[::1]", "::1", True),
        ("other", "imac.local", False),
        ("host:bad", "host:bad", True),  # unparsable: compared as text
        ("host:bad", "host", False),
    ],
)
def test_same_server(first, second, same):
    assert address.same_server(first, second) is same


@pytest.mark.parametrize(
    "url,expected",
    [
        ("vnc://imac.local", ("imac.local", None)),
        ("VNC://iMac.local/", ("imac.local", None)),
        ("vnc://imac.local:5901", ("imac.local:5901", None)),
        # A URL port is a TCP port, never a display number
        ("vnc://imac.local:5900", ("imac.local", None)),
        ("vnc://eric@imac.local", ("imac.local", "eric")),
        ("vnc://e%20b@10.0.0.2:5902", ("10.0.0.2:5902", "e b")),
        # The password is dropped
        ("vnc://eric:s3cret@imac.local", ("imac.local", "eric")),
        ("vnc://:s3cret@imac.local", ("imac.local", None)),
        ("vnc://[fe80::1]:5901", ("[fe80::1]:5901", None)),
        ("vnc://[2001:db8::1]", ("[2001:db8::1]", None)),
        ("vnc://host?VncPassword=x", ("host", None)),
        ("  vnc://host  ", ("host", None)),
    ],
)
def test_parse_vnc_url(url, expected):
    assert address.is_vnc_url(url)
    assert address.parse_vnc_url(url) == expected
    assert "s3cret" not in repr(address.parse_vnc_url(url))


@pytest.mark.parametrize(
    "url",
    [
        "http://imac.local",
        "vnc://",
        "vnc:///path",
        "vnc://host:notaport",
        "vnc://host:70000",
        "vnc://host:22",
    ],
)
def test_parse_vnc_url_rejects(url):
    with pytest.raises(ValueError):
        address.parse_vnc_url(url)


def test_is_vnc_url():
    assert not address.is_vnc_url("imac.local")
    assert not address.is_vnc_url("Office iMac")
    assert not address.is_vnc_url("vnchost:1")
