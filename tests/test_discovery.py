# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import concurrent.futures
import ipaddress
import socket
import struct
import threading

import pytest

from mado.rfb import discovery

MACOS_IFCONFIG = """\
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet6 fe80::1c2b:3a4d:5e6f:7081%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.168.4.34 netmask 0xfffffc00 broadcast 192.168.7.255
vmnet8: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 172.16.20.1 netmask 0xffffff00 broadcast 172.16.20.255
"""

LINUX_IP = """\
1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever
2: ens33    inet 192.168.5.51/24 brd 192.168.5.255 scope global ens33
"""

OLD_LINUX_IFCONFIG = """\
eth0      Link encap:Ethernet  HWaddr 00:0c:29:aa:bb:cc
          inet addr:10.0.0.7  Bcast:10.0.0.255  Mask:255.255.255.0
"""


def test_parse_macos_ifconfig():
    assert discovery.parse_interfaces(MACOS_IFCONFIG) == [
        ipaddress.IPv4Interface("127.0.0.1/8"),
        ipaddress.IPv4Interface("192.168.4.34/22"),
        ipaddress.IPv4Interface("172.16.20.1/24"),
    ]


def test_parse_linux_ip():
    assert discovery.parse_interfaces(LINUX_IP) == [
        ipaddress.IPv4Interface("127.0.0.1/8"),
        ipaddress.IPv4Interface("192.168.5.51/24"),
    ]


def test_parse_old_linux_ifconfig():
    assert discovery.parse_interfaces(OLD_LINUX_IFCONFIG) == [
        ipaddress.IPv4Interface("10.0.0.7/24")
    ]


def test_scan_networks_filters_and_narrows():
    interfaces = [
        ipaddress.IPv4Interface(i)
        for i in (
            "127.0.0.1/8",  # loopback
            "169.254.3.4/16",  # link-local
            "8.8.8.8/24",  # public
            "192.168.4.34/22",
            "10.1.2.3/8",  # too big: narrowed to a /22
            "192.168.4.99/22",  # same network again
        )
    ]
    assert discovery.scan_networks(interfaces) == [
        ipaddress.IPv4Network("192.168.4.0/22"),
        ipaddress.IPv4Network("10.1.0.0/22"),
    ]


# ----------------------------------------------------------------------
# DNS messages


def _name(name):
    return discovery._encode_name(name)  # pylint: disable=protected-access


def _record(name_bytes, rtype, rdata):
    return name_bytes + struct.pack("!HHIH", rtype, 1, 120, len(rdata)) + rdata


def _response():
    """An mDNS answer for _rfb._tcp using name compression."""
    header = struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 2)
    service = _name("_rfb._tcp.local")
    service_offset = 12
    # PTR rdata: "Eric's iMac" + pointer to the service name
    label = "Eric’s iMac".encode()
    instance = bytes([len(label)]) + label
    pointer = struct.pack("!H", 0xC000 | service_offset)
    ptr = _record(service, discovery.TYPE_PTR, instance + pointer)
    instance_offset = 12 + len(service) + 10
    instance_ptr = struct.pack("!H", 0xC000 | instance_offset)
    srv = _record(
        instance_ptr,
        discovery.TYPE_SRV,
        struct.pack("!HHH", 0, 0, 5900) + _name("imac.local"),
    )
    a_record = _record(
        _name("imac.local"),
        discovery.TYPE_A,
        socket.inet_aton("192.168.4.81"),
    )
    return header + ptr + srv + a_record


def test_build_query():
    query = discovery.build_query([("_rfb._tcp.local", 12)], query_id=7)
    assert query == (
        struct.pack("!HHHHHH", 7, 0, 1, 0, 0, 0)
        + b"\x04_rfb\x04_tcp\x05local\x00"
        + struct.pack("!HH", 12, 1)
    )


def test_parse_response_with_compression():
    records = discovery.parse_response(_response())
    assert [(name, rtype, value) for name, rtype, value, _ in records] == [
        ("_rfb._tcp.local", 12, "Eric’s iMac._rfb._tcp.local"),
        ("eric’s imac._rfb._tcp.local", 33, ("imac.local", 5900)),
        ("imac.local", 1, "192.168.4.81"),
    ]


def test_parse_ignores_queries():
    assert discovery.parse_response(discovery.build_query([("x", 1)])) == []


@pytest.mark.parametrize(
    "data",
    [
        b"\x00" * 5,
        # Answer whose name is a pointer to itself
        struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c",
        # Answer that claims more data than there is
        struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 0)
        + b"\x00"
        + struct.pack("!HHIH", 1, 1, 0, 50),
    ],
)
def test_parse_rejects_malformed(data):
    with pytest.raises((ValueError, struct.error)):
        discovery.parse_response(data)


def test_mdns_browse(monkeypatch):
    def fake_exchange(_sock, questions, _wait, records):
        if questions[0][1] == discovery.TYPE_PTR:
            records.extend(discovery.parse_response(_response()))

    monkeypatch.setattr(discovery, "_mdns_exchange", fake_exchange)
    assert discovery.mdns_browse() == [
        discovery.Server("192.168.4.81", 5900, "Eric’s iMac")
    ]


def test_mdns_browse_follows_up_missing_records(monkeypatch):
    asked = []
    response = _response()

    def fake_exchange(_sock, questions, _wait, records):
        asked.append(questions)
        parsed = discovery.parse_response(response)
        if questions[0][1] == discovery.TYPE_PTR:
            records.extend(parsed[:1])  # only the PTR record
        else:
            wanted = {q[1] for q in questions}
            records.extend(r for r in parsed if r[1] in wanted)

    monkeypatch.setattr(discovery, "_mdns_exchange", fake_exchange)
    servers = discovery.mdns_browse()
    assert [q[0][1] for q in asked] == [12, 12, 33, 1]
    assert servers == [discovery.Server("192.168.4.81", 5900, "Eric’s iMac")]


# ----------------------------------------------------------------------
# Probing


class GreetingServer:
    """Accepts connections and sends a fixed greeting."""

    def __init__(self, greeting):
        self.greeting = greeting
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.sendall(self.greeting)
                    conn.recv(1)
                except OSError:
                    pass

    def close(self):
        self.listener.close()


@pytest.fixture
def servers():
    started = []

    def make(greeting):
        server = GreetingServer(greeting)
        started.append(server)
        return server

    yield make
    for server in started:
        server.close()


def _closed_port():
    with socket.create_server(("127.0.0.1", 0)) as sock:
        return sock.getsockname()[1]


def test_probe(servers):
    assert (
        discovery.probe("127.0.0.1", servers(b"RFB 003.008\n").port) == "3.8"
    )
    assert (
        discovery.probe("127.0.0.1", servers(b"RFB 003.889\n").port) == "3.889"
    )
    assert discovery.probe("127.0.0.1", servers(b"SSH-2.0-x\r\n").port) is None
    assert discovery.probe("127.0.0.1", _closed_port()) is None


def test_check(servers):
    online = discovery.Reachability.ONLINE
    assert discovery.check(
        "127.0.0.1", servers(b"RFB 003.889\n").port, timeout=1
    ) == (online, "3.889")
    # Something answered, but it is not VNC.  Each waits out the read
    # timeout, so check them together
    ports = [servers(g).port for g in (b"SSH-2.0-x\r\n", b"", b"RFB 003")]
    with concurrent.futures.ThreadPoolExecutor() as pool:
        results = pool.map(
            lambda port: discovery.check("127.0.0.1", port, timeout=1), ports
        )
        assert list(results) == [(discovery.Reachability.NOT_VNC, None)] * 3
    # Nothing answered
    assert discovery.check("127.0.0.1", _closed_port(), timeout=1) == (
        discovery.Reachability.OFFLINE,
        None,
    )


def test_check_timeout_and_bad_names_are_offline(monkeypatch):
    def fail(error):
        def connect(*_args):
            raise error

        return connect

    for error in (TimeoutError(), socket.gaierror(8, "nodename")):
        monkeypatch.setattr(socket, "create_connection", fail(error))
        assert discovery.check("nowhere.invalid", 5900) == (
            discovery.Reachability.OFFLINE,
            None,
        )


def test_probe_host_skips_ports_after_timeout(monkeypatch):
    calls = []

    def fake_probe(host, port, timeout):
        calls.append(port)
        raise TimeoutError

    monkeypatch.setattr(discovery, "probe", fake_probe)
    assert discovery.probe_host("10.0.0.9", (5900, 5901, 5902)) == []
    assert calls == [5900]


def test_probe_host_tries_other_ports_when_refused(servers):
    vnc = servers(b"RFB 003.008\n")
    ports = (_closed_port(), vnc.port)
    assert discovery.probe_host("127.0.0.1", ports) == [
        discovery.Server("127.0.0.1", vnc.port, version="3.8")
    ]


def test_server_address_and_description():
    assert discovery.Server("10.0.0.2").address == "10.0.0.2"
    assert discovery.Server("10.0.0.2", 5901).address == "10.0.0.2:5901"
    assert (
        discovery.Server("h", version="3.889").description
        == "Apple Screen Sharing"
    )
    assert discovery.Server("h", version="3.8").description == "VNC 3.8"


def test_discovery_end_to_end(servers, monkeypatch):
    vnc = servers(b"RFB 003.008\n")
    found = []
    progress = []
    finished = threading.Event()
    # Pretend Bonjour also knows this server by name
    monkeypatch.setattr(
        discovery,
        "mdns_browse",
        lambda: [discovery.Server("127.0.0.1", vnc.port, "Test Desk")],
    )
    disc = discovery.Discovery(
        on_found=found.append,
        on_progress=lambda done, total: progress.append((done, total)),
        on_finished=finished.set,
        networks=[ipaddress.IPv4Network("127.0.0.1/32")],
        ports=(vnc.port,),
    )
    disc.start()
    assert finished.wait(10)
    assert progress[-1] == (1, 1)
    assert list(disc.servers.values()) == [
        discovery.Server("127.0.0.1", vnc.port, "Test Desk", "3.8")
    ]
    # Reported at least once, the last report having everything
    assert found[-1] == discovery.Server(
        "127.0.0.1", vnc.port, "Test Desk", "3.8"
    )
