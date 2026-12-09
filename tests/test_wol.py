# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import ipaddress
import socket
import subprocess

import pytest

from mado import wol

MAC = bytes.fromhex("3c22fb123456")

MACOS_ARP = "? (192.168.4.81) at 3c:22:fb:2:4:a on en0 ifscope [ethernet]\n"
MACOS_ARP_INCOMPLETE = (
    "? (192.168.4.99) at (incomplete) on en0 ifscope [ethernet]\n"
)
MACOS_ARP_NONE = "192.168.4.98 (192.168.4.98) -- no entry\n"
LINUX_ARP = (
    "Address                  HWtype  HWaddress           Flags Mask  Iface\n"
    "192.168.1.5              ether   00:11:22:33:44:55   C           eth0\n"
)


@pytest.mark.parametrize(
    "text",
    [
        "3c:22:fb:12:34:56",
        "3C-22-FB-12-34-56",
        " 3c22.fb12.3456 ",
        "3c22fb123456",
    ],
)
def test_parse_mac(text):
    assert wol.parse_mac(text) == MAC
    assert wol.format_mac(text) == "3c:22:fb:12:34:56"


def test_parse_mac_with_dropped_zeros():
    assert wol.format_mac("3c:22:fb:2:4:a") == "3c:22:fb:02:04:0a"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "3c:22:fb:12:34",
        "3c:22-fb:12:34:56",
        "3c22fb12345",
        "zz:22:fb:12:34:56",
        "3c22.fb123456",
        "3c:22:fb:12:34:56:78",
    ],
)
def test_parse_mac_rejects(text):
    with pytest.raises(ValueError):
        wol.parse_mac(text)


@pytest.mark.parametrize(
    "text,usable",
    [
        ("3c:22:fb:12:34:56", True),
        ("02:00:00:00:00:01", True),  # locally administered
        ("00:00:00:00:00:00", False),
        ("ff:ff:ff:ff:ff:ff", False),
        ("01:00:5e:00:00:fb", False),  # multicast
        ("nonsense", False),
    ],
)
def test_is_usable(text, usable):
    assert wol.is_usable(text) is usable


def test_magic_packet():
    packet = wol.magic_packet("3c:22:fb:12:34:56")
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == MAC * 16


@pytest.mark.parametrize(
    "output,expected",
    [
        (MACOS_ARP, "3c:22:fb:02:04:0a"),
        (LINUX_ARP, "00:11:22:33:44:55"),
        (MACOS_ARP_INCOMPLETE, None),
        (MACOS_ARP_NONE, None),
        ("? (10.0.0.1) at ff:ff:ff:ff:ff:ff on en0\n", None),
        ("", None),
    ],
)
def test_parse_arp(output, expected):
    assert wol.parse_arp(output) == expected


def test_lookup_mac(monkeypatch):
    calls = []

    def fake_run(args, **_kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, MACOS_ARP, "")

    monkeypatch.setattr(wol.subprocess, "run", fake_run)
    monkeypatch.setattr(
        wol.socket,
        "getaddrinfo",
        lambda *_a: [(0, 0, 0, "", ("192.168.4.81", 0))],
    )
    assert wol.lookup_mac("imac.local") == "3c:22:fb:02:04:0a"
    assert wol.lookup_mac("192.168.4.81") == "3c:22:fb:02:04:0a"
    assert calls == [["/usr/sbin/arp", "-n", "192.168.4.81"]] * 2
    # Loopback and IPv6 have no ARP entries
    assert wol.lookup_mac("127.0.0.1") is None
    assert wol.lookup_mac("fe80::1") is None
    assert len(calls) == 2


def test_lookup_mac_failures(monkeypatch):
    def unresolvable(*_args):
        raise socket.gaierror(8, "nodename nor servname provided")

    monkeypatch.setattr(wol.socket, "getaddrinfo", unresolvable)
    assert wol.lookup_mac("nowhere.invalid") is None

    def no_arp(*_args, **_kwargs):
        raise FileNotFoundError("arp")

    monkeypatch.setattr(wol.subprocess, "run", no_arp)
    assert wol.lookup_mac("10.0.0.2") is None


def test_broadcast_addresses(monkeypatch):
    monkeypatch.setattr(
        wol.discovery,
        "read_interfaces",
        lambda: [
            ipaddress.IPv4Interface(i)
            for i in (
                "127.0.0.1/8",
                "192.168.4.34/22",
                "10.1.2.3/24",
                "10.9.9.9/32",
            )
        ],
    )
    assert wol._broadcast_addresses() == [
        "255.255.255.255",
        "192.168.7.255",
        "10.1.2.255",
    ]


def test_wake_sends_a_real_packet(monkeypatch):
    # Sent to a socket on this machine rather than broadcast
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(5)
        port = receiver.getsockname()[1]
        monkeypatch.setattr(wol, "_broadcast_addresses", lambda: ["127.0.0.1"])
        monkeypatch.setattr(wol, "PORTS", (port,))
        assert wol.wake("3c:22:fb:12:34:56") == 1
        data, _sender = receiver.recvfrom(1024)
    assert data == wol.magic_packet(MAC)


class FakeSocket:
    def __init__(self, fail=()):
        self.fail = fail
        self.sent = []

    def __call__(self, *_args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def setsockopt(self, *_args):
        pass

    def sendto(self, packet, target):
        if target[0] in self.fail:
            raise OSError(65, "No route to host")
        self.sent.append(target)


def test_wake_targets_and_failures(monkeypatch):
    fake = FakeSocket(fail=("10.1.2.255",))
    monkeypatch.setattr(wol.socket, "socket", fake)
    monkeypatch.setattr(
        wol, "_broadcast_addresses", lambda: ["255.255.255.255", "10.1.2.255"]
    )
    monkeypatch.setattr(
        wol.socket,
        "getaddrinfo",
        lambda *_a: [(0, 0, 0, "", ("10.5.0.9", 0))],
    )
    # Some targets failing is fine; the server is sent it directly too
    assert wol.wake(MAC, host="imac.vpn") == 4
    assert fake.sent == [
        ("255.255.255.255", 9),
        ("255.255.255.255", 7),
        ("10.5.0.9", 9),
        ("10.5.0.9", 7),
    ]
    # All of them failing is an error
    monkeypatch.setattr(
        wol.socket, "socket", FakeSocket(fail=("255.255.255.255",))
    )
    monkeypatch.setattr(
        wol, "_broadcast_addresses", lambda: ["255.255.255.255"]
    )
    with pytest.raises(OSError):
        wol.wake(MAC)
