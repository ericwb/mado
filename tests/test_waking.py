# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import errno
import socket
import time

import pytest

from mado.rfb.discovery import Reachability
from mado.ui import prefs
from mado.ui import waking
from mado.ui.prefs import Connection

MAC = "3c:22:fb:12:34:56"


@pytest.mark.parametrize(
    "error,asleep",
    [
        (TimeoutError("timed out"), True),
        (socket.timeout("timed out"), True),
        (OSError(errno.EHOSTDOWN, "Host is down"), True),
        (OSError(errno.EHOSTUNREACH, "No route to host"), True),
        (ConnectionRefusedError(errno.ECONNREFUSED, "refused"), False),
        (socket.gaierror(8, "unknown host"), False),
        (ValueError("bad"), False),
    ],
)
def test_looks_asleep(error, asleep):
    assert waking.looks_asleep(error) is asleep


def test_can_wake():
    timeout = TimeoutError()
    assert waking.can_wake(Connection("iMac", "imac", mac=MAC), timeout)
    assert not waking.can_wake(Connection("iMac", "imac"), timeout)
    assert not waking.can_wake(None, timeout)
    assert not waking.can_wake(
        Connection("iMac", "imac", mac=MAC), ConnectionRefusedError()
    )


class FakeParent:
    """Runs ``after`` callbacks when asked, like a Tk widget."""

    def __init__(self):
        self.jobs = {}
        self._next = 0

    def after(self, _delay, func):
        self._next += 1
        self.jobs[self._next] = func
        return self._next

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def run_until(self, done, timeout=5):
        deadline = time.monotonic() + timeout
        while not done():
            assert time.monotonic() < deadline, "timed out"
            for job in list(self.jobs):
                func = self.jobs.pop(job, None)
                if func:
                    func()
            time.sleep(0.01)


class FakeWindow:
    instances = []

    def __init__(self, parent, message, on_cancel, title=""):
        self.messages = [message]
        self.on_cancel = on_cancel
        self.title = title
        self.destroyed = False
        FakeWindow.instances.append(self)

    def set_message(self, message):
        self.messages.append(message)

    def destroy(self):
        self.destroyed = True


class Server:
    """Asleep until it has been checked ``wakes_after`` times."""

    def __init__(self, wakes_after=3):
        self.wakes_after = wakes_after
        self.checks = 0
        self.sends = []

    def check(self, host, port, timeout):
        self.checks += 1
        if self.wakes_after is not None and self.checks >= self.wakes_after:
            return Reachability.ONLINE, "3.889"
        return Reachability.OFFLINE, None

    def send(self, mac, host):
        self.sends.append((mac, host, time.monotonic()))


@pytest.fixture
def fast(monkeypatch):
    FakeWindow.instances.clear()
    monkeypatch.setattr(waking.progress, "ProgressWindow", FakeWindow)
    monkeypatch.setattr(waking, "CHECK_INTERVAL", 0.01)
    monkeypatch.setattr(waking, "RESEND_INTERVAL", 0.05)
    monkeypatch.setattr(waking, "WAKE_TIMEOUT", 0.5)
    shown = []
    monkeypatch.setattr(
        waking.messagebox,
        "showerror",
        lambda **kw: shown.append((kw["message"], kw.get("detail"))),
    )
    return shown


def wake(server, on_awake):
    parent = FakeParent()
    attempt = waking.WakeAttempt(
        parent,
        "imac.local",
        5900,
        MAC,
        on_awake,
        check=server.check,
        send=server.send,
    )
    attempt.start()
    return parent, attempt


def test_wakes_then_connects(fast):
    server = Server(wakes_after=4)
    awake = []
    parent, attempt = wake(server, lambda: awake.append(True))
    parent.run_until(lambda: attempt.finished)
    assert awake == [True]
    assert server.checks == 4
    assert server.sends[0][:2] == (MAC, "imac.local")
    window = FakeWindow.instances[0]
    assert window.title == "Waking" and window.destroyed
    assert window.messages[0] == "Waking imac.local…"
    assert fast == []


def test_resends_and_gives_up(fast):
    server = Server(wakes_after=None)
    awake = []
    parent, attempt = wake(server, lambda: awake.append(True))
    parent.run_until(lambda: attempt.finished)
    assert awake == []
    # Resent every RESEND_INTERVAL during WAKE_TIMEOUT
    assert 3 <= len(server.sends) <= 12
    assert fast and "did not wake up" in fast[0][0]
    assert "Wake for network access" in fast[0][1]


def test_send_failure(fast):
    server = Server()

    def fail(mac, host):
        raise OSError(errno.ENETUNREACH, "Network is unreachable")

    server.send = fail
    parent, attempt = wake(server, pytest.fail)
    parent.run_until(lambda: attempt.finished)
    assert fast == [
        (
            "Mado could not send the Wake-on-LAN signal.",
            "Network is unreachable",
        )
    ]
    assert server.checks == 0


def test_cancel(fast):
    server = Server(wakes_after=None)
    parent, attempt = wake(server, pytest.fail)
    time.sleep(0.05)
    FakeWindow.instances[0].on_cancel()
    assert attempt.finished and FakeWindow.instances[0].destroyed
    checks = server.checks
    time.sleep(0.1)
    parent.run_until(lambda: True)
    assert server.checks <= checks + 1
    assert fast == []


# ----------------------------------------------------------------------
# Remembering MAC addresses


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(prefs, "PLIST_FILE", str(tmp_path / "mado.plist"))
    connection = Connection("iMac", "imac.local", "eric")
    prefs.put_connection(connection)
    return connection


def test_learn_mac(saved, monkeypatch):
    monkeypatch.setattr(waking.wol, "lookup_mac", lambda host: MAC)
    parent = FakeParent()
    waking.learn_mac(parent, saved, "imac.local")
    parent.run_until(lambda: prefs.load_connections()[0].mac == MAC)
    assert prefs.load_connections()[0] == Connection(
        "iMac", "imac.local", "eric", mac=MAC
    )


def test_learn_mac_leaves_others_alone(saved, monkeypatch):
    lookups = []
    monkeypatch.setattr(
        waking.wol, "lookup_mac", lambda host: lookups.append(host)
    )
    parent = FakeParent()
    # Not saved, or already known: no lookup at all
    waking.learn_mac(parent, None, "imac.local")
    waking.learn_mac(
        parent, Connection("iMac", "imac.local", mac=MAC), "imac.local"
    )
    assert lookups == [] and parent.jobs == {}
    # Not found on the network
    waking.learn_mac(parent, saved, "imac.local")
    parent.run_until(lambda: not parent.jobs)
    assert lookups == ["imac.local"]
    assert prefs.load_connections()[0].mac == ""


def test_save_mac_checks_the_connection_is_unchanged(saved):
    # Moved to another address since connecting
    prefs.put_connection(Connection("iMac", "other.local"), replacing="iMac")
    waking._save_mac(saved, MAC)
    assert prefs.load_connections()[0].mac == ""
    # Deleted
    prefs.delete_connection("iMac")
    waking._save_mac(saved, MAC)
    assert prefs.load_connections() == []
