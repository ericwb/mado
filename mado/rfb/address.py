# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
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
