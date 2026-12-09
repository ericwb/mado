# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wake-on-LAN: wake a sleeping server with a "magic packet".

The packet is six 0xFF bytes followed by the server's MAC (Ethernet)
address sixteen times, sent as a UDP broadcast.  A sleeping machine with
Wake-on-LAN enabled (on a Mac: System Settings > Energy > Wake for network
access) wakes when its network card sees it.  It only works on the
server's local network, as routers do not forward broadcasts.
"""
import ipaddress
import logging
import re
import socket
import subprocess

from mado.rfb import discovery

LOG = logging.getLogger(__name__)

PORTS = (9, 7)  # discard and echo, the usual Wake-on-LAN ports
LIMITED_BROADCAST = "255.255.255.255"
ARP = "/usr/sbin/arp"

# 3c:22:fb:12:34:56 or 3C-22-FB-12-34-56; arp on macOS drops leading
# zeros, as in 3c:22:fb:2:4:a
_SEPARATED = re.compile(
    r"[0-9a-f]{1,2}([:-])[0-9a-f]{1,2}(\1[0-9a-f]{1,2}){4}", re.I
)
_DOTTED = re.compile(r"[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}", re.I)
_PLAIN = re.compile(r"[0-9a-f]{12}", re.I)
_IN_ARP = re.compile(
    r"(?<![0-9a-f:])((?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2})(?![0-9a-f:])", re.I
)


def parse_mac(text):
    """The six bytes of a MAC address.

    Accepts ``3c:22:fb:12:34:56``, ``3C-22-FB-12-34-56``,
    ``3c22.fb12.3456``, ``3c22fb123456`` and arp's ``3c:22:fb:2:4:a``.

    :raises ValueError: if it is not a MAC address
    """
    text = text.strip()
    if _SEPARATED.fullmatch(text):
        return bytes(int(part, 16) for part in re.split("[:-]", text))
    if _DOTTED.fullmatch(text) or _PLAIN.fullmatch(text):
        return bytes.fromhex(text.replace(".", ""))
    raise ValueError(
        f"“{text}” is not a MAC address, such as 3c:22:fb:12:34:56."
    )


def format_mac(mac):
    """``3c:22:fb:12:34:56`` from bytes or any form parse_mac accepts."""
    if isinstance(mac, str):
        mac = parse_mac(mac)
    return ":".join(f"{byte:02x}" for byte in mac)


def is_usable(mac):
    """Whether a MAC address could belong to a server.

    All zeros, broadcast and multicast addresses are not.
    """
    if isinstance(mac, str):
        try:
            mac = parse_mac(mac)
        except ValueError:
            return False
    return mac not in (bytes(6), b"\xff" * 6) and not mac[0] & 1


def magic_packet(mac):
    if isinstance(mac, str):
        mac = parse_mac(mac)
    return b"\xff" * 6 + mac * 16


def _broadcast_addresses():
    """The limited broadcast address and each local network's own."""
    addresses = [LIMITED_BROADCAST]
    for interface in discovery.read_interfaces():
        network = interface.network
        if interface.ip.is_loopback or network.prefixlen >= 31:
            continue
        address = str(network.broadcast_address)
        if address not in addresses:
            addresses.append(address)
    return addresses


def wake(mac, host=None):
    """Send magic packets for a MAC address.

    :param host: the server's address, also sent the packet directly in
        case its network is not one of ours
    :returns: how many packets were sent
    :raises OSError: if none could be sent
    """
    packet = magic_packet(mac)
    targets = _broadcast_addresses()
    if host:
        try:
            address = socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
        except (OSError, IndexError):
            address = None
        if address and address not in targets:
            targets.append(address)

    sent, last_error = 0, None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets:
            for port in PORTS:
                try:
                    sock.sendto(packet, (target, port))
                    sent += 1
                except OSError as exc:
                    last_error = exc
    if not sent:
        raise last_error or OSError("No network to send the packet on")
    LOG.info("Sent Wake-on-LAN packets for %s to %s", format_mac(mac), targets)
    return sent


# ----------------------------------------------------------------------
# Finding a server's MAC address


def parse_arp(output):
    """The MAC address in ``arp -n`` output, or None."""
    match = _IN_ARP.search(output)
    if not match:
        return None
    mac = parse_mac(match.group(1))
    return format_mac(mac) if is_usable(mac) else None


def lookup_mac(host, timeout=3):
    """The MAC address of a host on the local network, from the ARP table.

    Only machines on one of our networks that we have talked to recently
    are in the table.

    :returns: like ``3c:22:fb:12:34:56``, or None
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(
                socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
            )
        except (OSError, IndexError, ValueError):
            return None
    if address.version != 4 or address.is_loopback:
        return None
    try:
        result = subprocess.run(
            [ARP, "-n", str(address)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        LOG.debug("arp failed", exc_info=True)
        return None
    return parse_arp(result.stdout)
