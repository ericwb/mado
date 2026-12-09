# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import threading
import time

from mado.ui import server_status
from mado.ui.server_status import Reachability

ONLINE = (Reachability.ONLINE, "3.8")
OFFLINE = (Reachability.OFFLINE, None)


class FakeWidget:
    """Enough of a Tk widget for the monitor, with timers run by hand."""

    def __init__(self):
        self.timers = {}
        self.viewable = True
        self._next = 0

    def after(self, delay, func):
        self._next += 1
        self.timers[self._next] = (delay, func)
        return self._next

    def after_cancel(self, job):
        self.timers.pop(job, None)

    def winfo_viewable(self):
        return self.viewable

    def fire(self, delay):
        """Run the timers set for ``delay`` ms."""
        due = [j for j, (d, _f) in self.timers.items() if d == delay]
        for job in due:
            _delay, func = self.timers.pop(job)
            func()

    def delays(self):
        return sorted(d for d, _f in self.timers.values())


class Checker:
    """Records checks; each can be held until released."""

    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []
        self.release = threading.Event()
        self.release.set()

    def __call__(self, address):
        self.calls.append(address)
        self.release.wait(5)
        result = self.results.get(address, OFFLINE)
        if isinstance(result, Exception):
            raise result
        return result


def settle(widget, monitor, expected):
    """Poll for results until ``expected`` have been delivered."""
    deadline = time.monotonic() + 5
    while len(monitor.on_status.calls) < expected:
        assert time.monotonic() < deadline, monitor.on_status.calls
        time.sleep(0.01)
        widget.fire(server_status.POLL)


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)


def make(results=None):
    widget = FakeWidget()
    checker = Checker(results)
    monitor = server_status.StatusMonitor(widget, Recorder(), checker)
    return widget, checker, monitor


def test_check_address(monkeypatch):
    seen = []

    def check(host, port):
        seen.append((host, port))
        return ONLINE

    assert server_status.check_address("imac:1", check) == ONLINE
    assert seen == [("imac", 5901)]
    # A saved address that cannot be parsed is just offline
    assert server_status.check_address("host:notaport", check) == OFFLINE


def test_checks_now_and_every_interval():
    widget, checker, monitor = make({"a": ONLINE})
    monitor.start({"a", "b"})
    settle(widget, monitor, 2)
    assert sorted(monitor.on_status.calls) == [
        ("a", Reachability.ONLINE, "3.8"),
        ("b", Reachability.OFFLINE, None),
    ]
    # Polling stops once nothing is pending; the next round is scheduled
    assert widget.delays() == [server_status.INTERVAL]

    widget.fire(server_status.INTERVAL)
    settle(widget, monitor, 4)
    assert sorted(checker.calls) == ["a", "a", "b", "b"]
    monitor.stop()
    assert widget.delays() == []


def test_new_addresses_are_checked_straight_away():
    widget, checker, monitor = make()
    monitor.start({"a"})
    settle(widget, monitor, 1)
    monitor.update({"a", "c"})
    settle(widget, monitor, 2)
    assert checker.calls == ["a", "c"]
    # Removed addresses are no longer reported or checked
    monitor.update({"c"})
    widget.fire(server_status.INTERVAL)
    settle(widget, monitor, 3)
    assert checker.calls == ["a", "c", "c"]
    monitor.stop()


def test_nothing_is_checked_while_hidden():
    widget, checker, monitor = make()
    widget.viewable = False
    monitor.start({"a"})
    widget.fire(server_status.INTERVAL)
    assert checker.calls == []
    # Shown again (the <Map> binding calls check_now)
    widget.viewable = True
    monitor.check_now()
    settle(widget, monitor, 1)
    assert checker.calls == ["a"]
    monitor.stop()


def test_slow_checks_are_not_repeated_or_reported_after_stop():
    widget, checker, monitor = make()
    checker.release.clear()
    monitor.start({"a"})
    # A new round while the first check is still running
    monitor.check_now()
    time.sleep(0.1)
    assert checker.calls == ["a"]
    monitor.stop()
    checker.release.set()
    time.sleep(0.1)
    widget.fire(server_status.POLL)
    assert monitor.on_status.calls == []
    assert widget.delays() == []


def test_failing_check_is_reported_offline():
    widget, _checker, monitor = make({"a": RuntimeError("boom")})
    monitor.start({"a"})
    settle(widget, monitor, 1)
    assert monitor.on_status.calls == [("a", Reachability.OFFLINE, None)]
    monitor.stop()


def test_not_running_does_nothing():
    widget, checker, monitor = make()
    monitor.update({"a"})
    monitor.check_now()
    monitor.stop()
    assert checker.calls == [] and widget.delays() == []
