# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find VNC servers on the local network.

Two methods are combined:

* Bonjour / multicast DNS (RFC 6762, 6763): many servers, including macOS
  Screen Sharing, advertise themselves as ``_rfb._tcp`` services.
* A scan of the local private networks: each address is tried on the usual
  VNC ports and counts as a server only if it sends an RFB version greeting.
  The connection is closed straight after; no login is attempted.
"""
import concurrent.futures
import dataclasses
import enum
import ipaddress
import random
import re
import select
import socket
import struct
import subprocess
import threading
import time

MDNS_GROUP = ("224.0.0.251", 5353)
RFB_SERVICE = "_rfb._tcp.local"
DEFAULT_PORTS = (5900, 5901, 5902, 5903)
# Larger networks are narrowed to the block of this size around our address
MAX_SCAN_PREFIX = 22
PROBE_TIMEOUT = 0.6
# Saved servers may be further away than the local network
CHECK_TIMEOUT = 3.0
SCAN_WORKERS = 128

TYPE_A = 1
TYPE_PTR = 12
TYPE_TXT = 16
TYPE_SRV = 33
CLASS_IN = 1

_GREETING_RE = re.compile(rb"RFB (\d{3})\.(\d{3})\n")


@dataclasses.dataclass
class Server:
    """A VNC server found on the network."""

    host: str
    port: int = 5900
    name: str = ""
    version: str = ""  # e.g. "3.8", empty if not probed

    @property
    def address(self):
        return self.host if self.port == 5900 else f"{self.host}:{self.port}"

    @property
    def description(self):
        if self.version == "3.889":
            return "Apple Screen Sharing"
        if self.version:
            return f"VNC {self.version}"
        return "VNC"


# ----------------------------------------------------------------------
# Probing


class Reachability(enum.Enum):
    """What answered at a server's address."""

    ONLINE = "online"  # an RFB (VNC) server
    NOT_VNC = "not_vnc"  # something answered, but not with an RFB greeting
    OFFLINE = "offline"  # nothing answered


def _read_greeting(host, port, timeout):
    """Connect and read up to the 12 byte RFB greeting.

    :returns: whatever was read, perhaps nothing
    :raises OSError: if the connection could not be made; TimeoutError if
        the host did not answer at all
    """
    sock = socket.create_connection((host, port), timeout)
    data = b""
    try:
        sock.settimeout(max(timeout, 1.0))
        while len(data) < 12:
            chunk = sock.recv(12 - len(data))
            if not chunk:
                break
            data += chunk
    except OSError:
        pass
    finally:
        sock.close()
    return data


def _parse_greeting(data):
    match = _GREETING_RE.fullmatch(data)
    if not match:
        return None
    return f"{int(match.group(1))}.{int(match.group(2))}"


def probe(host, port, timeout=PROBE_TIMEOUT):
    """Check whether an RFB server is listening.

    :returns: the protocol version such as "3.8" or "3.889", or None if no
        RFB server answered
    :raises TimeoutError: if the host did not answer at all, which usually
        means there is no machine at that address
    """
    try:
        data = _read_greeting(host, port, timeout)
    except (TimeoutError, socket.timeout):
        raise
    except OSError:
        return None
    return _parse_greeting(data)


def check(host, port, timeout=CHECK_TIMEOUT):
    """See what is listening at a server's address, without logging in.

    :returns: (Reachability, version), where version is like "3.8" when
        ONLINE and None otherwise
    """
    try:
        data = _read_greeting(host, port, timeout)
    except OSError:
        # Refused, unreachable, timed out or the name did not resolve
        return Reachability.OFFLINE, None
    version = _parse_greeting(data)
    if version is None:
        return Reachability.NOT_VNC, None
    return Reachability.ONLINE, version


def probe_host(host, ports=DEFAULT_PORTS, timeout=PROBE_TIMEOUT):
    """Probe one host on several ports.

    If the first port times out the host is assumed absent and the other
    ports are skipped, which keeps a subnet scan fast.

    :returns: list of :class:`Server`
    """
    found = []
    for index, port in enumerate(ports):
        try:
            version = probe(host, port, timeout)
        except (TimeoutError, socket.timeout):
            if index == 0:
                return found
            continue
        if version is not None:
            found.append(Server(host=host, port=port, version=version))
    return found


# ----------------------------------------------------------------------
# Local networks


def _local_address():
    """The address used to reach other networks (no packets are sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
        except OSError:
            return None


_IFCONFIG_RE = re.compile(
    r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)(?:/(\d+))?"
    r"(?:\s+(?:netmask|Mask:)\s*(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+))?"
)


def parse_interfaces(text):
    """Parse ``ifconfig`` or ``ip -o -4 addr`` output into interfaces.

    :returns: list of :class:`ipaddress.IPv4Interface`
    """
    interfaces = []
    for match in _IFCONFIG_RE.finditer(text):
        addr, prefix, mask = match.groups()
        if prefix is not None:
            net = prefix
        elif mask is not None and mask.startswith("0x"):
            net = str(ipaddress.IPv4Address(int(mask, 16)))
        elif mask is not None:
            net = mask
        else:
            net = "24"
        try:
            interfaces.append(ipaddress.IPv4Interface(f"{addr}/{net}"))
        except ValueError:
            continue
    return interfaces


def _read_interfaces():
    for command in (["ifconfig"], ["ip", "-o", "-4", "addr", "show"]):
        try:
            output = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        interfaces = parse_interfaces(output)
        if interfaces:
            return interfaces
    return []


def scan_networks(interfaces=None):
    """The private IPv4 networks of this machine worth scanning.

    Loopback and link-local networks are skipped, and networks larger than
    ``MAX_SCAN_PREFIX`` are narrowed to the block around our own address.
    """
    if interfaces is None:
        interfaces = _read_interfaces()
        if not interfaces:
            local = _local_address()
            if local:
                interfaces = [ipaddress.IPv4Interface(f"{local}/24")]
    networks = []
    for iface in interfaces:
        ip = iface.ip
        if ip.is_loopback or ip.is_link_local or not ip.is_private:
            continue
        network = iface.network
        if network.prefixlen < MAX_SCAN_PREFIX:
            network = ipaddress.IPv4Interface(
                f"{ip}/{MAX_SCAN_PREFIX}"
            ).network
        if network not in networks:
            networks.append(network)
    return networks


def _hosts(network):
    if network.prefixlen >= 31:
        return list(network)
    return list(network.hosts())


# ----------------------------------------------------------------------
# Multicast DNS


def _encode_name(name):
    out = b""
    for label in name.rstrip(".").split("."):
        data = label.encode("utf-8")
        out += bytes([len(data)]) + data
    return out + b"\x00"


def build_query(questions, query_id=None):
    """Build a DNS query message.

    :param questions: list of (name, type) tuples
    """
    if query_id is None:
        query_id = random.randint(1, 0xFFFF)
    message = struct.pack("!HHHHHH", query_id, 0, len(questions), 0, 0, 0)
    for name, qtype in questions:
        message += _encode_name(name) + struct.pack("!HH", qtype, CLASS_IN)
    return message


def _read_name(data, offset):
    labels = []
    jumped = False
    end = offset
    hops = 0
    while True:
        if offset >= len(data):
            raise ValueError("Truncated name")
        length = data[offset]
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                raise ValueError("Truncated pointer")
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                end = offset + 2
            jumped = True
            offset = pointer
            hops += 1
            if hops > 64:
                raise ValueError("Name compression loop")
            continue
        if length == 0:
            if not jumped:
                end = offset + 1
            break
        offset += 1
        labels.append(
            data[offset : offset + length].decode("utf-8", errors="replace")
        )
        offset += length
    return ".".join(labels), end


def parse_response(data):
    """Parse a DNS message into a list of resource records.

    :returns: list of (lowercase name, type, value, name) where value is
        the target name for PTR, (target, port) for SRV, the address for A
        and None for anything else
    """
    if len(data) < 12:
        raise ValueError("Short DNS message")
    _, flags, qdcount, ancount, nscount, arcount = struct.unpack_from(
        "!HHHHHH", data
    )
    if not flags & 0x8000:
        return []  # a query, not a response
    offset = 12
    for _ in range(qdcount):
        _, offset = _read_name(data, offset)
        offset += 4
    records = []
    for _ in range(ancount + nscount + arcount):
        name, offset = _read_name(data, offset)
        rtype, _, _, rdlength = struct.unpack_from("!HHIH", data, offset)
        offset += 10
        rdata_start = offset
        offset += rdlength
        if offset > len(data):
            raise ValueError("Truncated record")
        value = None
        if rtype == TYPE_PTR:
            value, _ = _read_name(data, rdata_start)
        elif rtype == TYPE_SRV:
            port = struct.unpack_from("!H", data, rdata_start + 4)[0]
            target, _ = _read_name(data, rdata_start + 6)
            value = (target, port)
        elif rtype == TYPE_A and rdlength == 4:
            value = socket.inet_ntoa(data[rdata_start:offset])
        records.append((name.lower(), rtype, value, name))
    return records


def _instance_label(instance):
    """The human readable part of a service instance name."""
    suffix = "." + RFB_SERVICE
    if instance.lower().endswith(suffix):
        return instance[: -len(suffix)]
    return instance


def _mdns_exchange(sock, questions, wait, records):
    sock.sendto(build_query(questions), MDNS_GROUP)
    deadline = time.monotonic() + wait
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        ready, _, _ = select.select([sock], [], [], remaining)
        if not ready:
            return
        try:
            data, _ = sock.recvfrom(9000)
            records.extend(parse_response(data))
        except (OSError, ValueError, struct.error):
            continue


def mdns_browse(timeout=2.0, service=RFB_SERVICE):
    """Find servers advertising ``service`` with multicast DNS.

    Queries are sent from an ordinary UDP port, so responders reply with
    unicast "legacy" answers and port 5353 is not needed.

    :returns: list of :class:`Server` (not probed)
    """
    records = []
    instances, srv, addresses = set(), {}, {}
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return []
    with sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sock.bind(("", 0))
        try:
            # Ask twice in case a packet is lost
            _mdns_exchange(sock, [(service, TYPE_PTR)], timeout / 2, records)
            _mdns_exchange(sock, [(service, TYPE_PTR)], timeout / 2, records)

            instances = {
                value
                for name, rtype, value, _ in records
                if rtype == TYPE_PTR and name == service.lower() and value
            }
            srv = _collect(records, TYPE_SRV)
            missing = [i for i in instances if i.lower() not in srv]
            if missing:
                _mdns_exchange(
                    sock, [(i, TYPE_SRV) for i in missing], 1.0, records
                )
                srv = _collect(records, TYPE_SRV)

            addresses = _collect(records, TYPE_A)
            targets = {
                srv[i.lower()][0]
                for i in instances
                if i.lower() in srv and srv[i.lower()][0]
            }
            missing = [t for t in targets if t.lower() not in addresses]
            if missing:
                _mdns_exchange(
                    sock, [(t, TYPE_A) for t in missing], 1.0, records
                )
                addresses = _collect(records, TYPE_A)
        except OSError:
            pass

    servers = []
    for instance in sorted(instances):
        entry = srv.get(instance.lower())
        if not entry:
            continue
        target, port = entry
        host = addresses.get(target.lower())
        if host is None:
            continue
        servers.append(
            Server(host=host, port=port, name=_instance_label(instance))
        )
    return servers


def _collect(records, rtype):
    result = {}
    for name, rec_type, value, _ in records:
        if rec_type == rtype and value is not None:
            result.setdefault(name, value)
    return result


# ----------------------------------------------------------------------
# Combined discovery


class Discovery:
    """Run Bonjour discovery and a subnet scan in the background.

    ``on_found(server)`` is called (from worker threads) for each server,
    and again if more becomes known about it, such as its Bonjour name.
    ``on_progress(done, total)`` reports scan progress and
    ``on_finished()`` is called once everything has completed or
    :meth:`stop` was called.
    """

    def __init__(
        self,
        on_found,
        on_progress=None,
        on_finished=None,
        networks=None,
        ports=DEFAULT_PORTS,
        timeout=PROBE_TIMEOUT,
        use_mdns=True,
        workers=SCAN_WORKERS,
    ):
        self.on_found = on_found
        self.on_progress = on_progress or (lambda done, total: None)
        self.on_finished = on_finished or (lambda: None)
        self.networks = networks
        self.ports = tuple(ports)
        self.timeout = timeout
        self.use_mdns = use_mdns
        self.workers = workers
        self.servers = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(
            target=self._run, name="vnc-discovery", daemon=True
        )
        self._thread.start()

    def stop(self):
        self._stop.set()

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def stopped(self):
        return self._stop.is_set()

    def _report(self, server):
        key = (server.host, server.port)
        with self._lock:
            known = self.servers.get(key)
            if known is not None:
                changed = False
                if server.name and not known.name:
                    known.name = server.name
                    changed = True
                if server.version and not known.version:
                    known.version = server.version
                    changed = True
                if not changed:
                    return
                server = known
            else:
                self.servers[key] = server
            snapshot = dataclasses.replace(server)
        if not self.stopped:
            self.on_found(snapshot)

    def _run(self):
        try:
            mdns_thread = None
            if self.use_mdns:
                mdns_thread = threading.Thread(
                    target=self._run_mdns, daemon=True
                )
                mdns_thread.start()
            self._run_scan()
            if mdns_thread is not None:
                mdns_thread.join()
        finally:
            self.on_finished()

    def _run_mdns(self):
        for server in mdns_browse():
            if self.stopped:
                return
            # Fill in the version unless the scan already found it
            if (server.host, server.port) not in self.servers:
                try:
                    version = probe(server.host, server.port, 2.0)
                except OSError:
                    version = None
                if version:
                    server.version = version
            self._report(server)

    def _run_scan(self):
        networks = self.networks
        if networks is None:
            networks = scan_networks()
        hosts = []
        for network in networks:
            hosts.extend(str(h) for h in _hosts(network))
        total = len(hosts)
        done = 0
        self.on_progress(0, total)
        if not total:
            return
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(self.workers, total)
        ) as pool:
            futures = {
                pool.submit(self._scan_host, host): host for host in hosts
            }
            for _ in concurrent.futures.as_completed(futures):
                done += 1
                self.on_progress(done, total)
                if self.stopped:
                    for pending in futures:
                        pending.cancel()
                    break

    def _scan_host(self, host):
        if self.stopped:
            return
        for server in probe_host(host, self.ports, self.timeout):
            self._report(server)
