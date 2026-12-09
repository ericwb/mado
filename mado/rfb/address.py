# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import urllib.parse

RFB_PORT = 5900

# Following the vncviewer convention, a number below this after the colon
# is a display number (port 5900 + N) rather than a port.
MAX_DISPLAY = 100


def parse_address(address, default_port=RFB_PORT):
    """Split a server address into a hostname and port.

    Accepted forms::

        host                -> (host, 5900)
        host:1              -> (host, 5901)   display number
        host:5901           -> (host, 5901)   port
        [2001:db8::1]:5901  -> (2001:db8::1, 5901)
        2001:db8::1         -> (2001:db8::1, 5900)

    :raises ValueError: if the address cannot be parsed
    """
    address = address.strip()
    if not address:
        raise ValueError("No address given")

    if address.startswith("["):
        host, sep, rest = address[1:].partition("]")
        if not sep or not host:
            raise ValueError(f"Invalid address: {address}")
        if not rest:
            return host, default_port
        if not rest.startswith(":"):
            raise ValueError(f"Invalid address: {address}")
        port_str = rest[1:]
    elif address.count(":") == 1:
        host, port_str = address.split(":")
    else:
        # A plain hostname or an unbracketed IPv6 address
        return address, default_port

    if not host or not port_str.isdigit():
        raise ValueError(f"Invalid address: {address}")
    port = int(port_str)
    if port < MAX_DISPLAY:
        port += RFB_PORT
    if not 0 < port < 65536:
        raise ValueError(f"Invalid port: {port}")
    return host, port


def format_address(host, port=RFB_PORT):
    """The address string for a host and TCP port.

    The reverse of :func:`parse_address`.

    :raises ValueError: for ports below 100, which an address would take
        as a display number
    """
    if not 0 < port < 65536:
        raise ValueError(f"Invalid port: {port}")
    if port != RFB_PORT and port < MAX_DISPLAY:
        raise ValueError(f"Port {port} is not supported")
    if ":" in host:
        host = f"[{host}]"
    elif not host:
        raise ValueError("No host given")
    return host if port == RFB_PORT else f"{host}:{port}"


def same_server(address, other):
    """Whether two addresses name the same server and port."""
    try:
        host, port = parse_address(address)
        other_host, other_port = parse_address(other)
    except ValueError:
        return address.strip() == other.strip()
    return port == other_port and host.casefold() == other_host.casefold()


# ----------------------------------------------------------------------
# vnc:// URLs (RFC 7869)

VNC_SCHEME = "vnc"


def is_vnc_url(text):
    return text.strip().casefold().startswith(f"{VNC_SCHEME}:")


def parse_vnc_url(url):
    """Split a ``vnc://[user[:password]@]host[:port]`` URL.

    Unlike in an address, a port in a URL is always a TCP port.  Any
    password in the URL is ignored: it is not returned, so it cannot be
    stored or logged.  Paths and query parameters are ignored too.

    :returns: (address, username), where username may be None
    :raises ValueError: if it is not a usable vnc:// URL
    """
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme.casefold() != VNC_SCHEME:
        raise ValueError("Not a vnc:// URL")
    try:
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Invalid vnc:// URL: {exc}") from None
    if not host:
        raise ValueError("The vnc:// URL has no server name")
    # urlsplit lowercases the host, which is fine for DNS; keep the scope
    # of an IPv6 link-local address as written
    host = urllib.parse.unquote(host)
    username = parts.username
    if username:
        username = urllib.parse.unquote(username)
    return format_address(host, RFB_PORT if port is None else port), (
        username or None
    )
