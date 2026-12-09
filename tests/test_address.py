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
