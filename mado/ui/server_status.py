# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check which saved servers are online, for the connections list.

Each check only connects and reads the server's RFB greeting, as
File > Find Servers on Network… does; it never logs in.  Checks run on
worker threads and results are delivered on the Tk thread.
"""
import concurrent.futures
import logging
import queue

from mado.rfb import address as rfb_address
from mado.rfb import discovery

LOG = logging.getLogger(__name__)

# Check again this often while the list is shown (ms)
INTERVAL = 60_000
# Look for results this often (ms)
POLL = 200
WORKERS = 8

Reachability = discovery.Reachability


def check_address(address, check=discovery.check):
    """:returns: (Reachability, version) for a saved connection's address"""
    try:
        host, port = rfb_address.parse_address(address)
    except ValueError:
        return Reachability.OFFLINE, None
    return check(host, port)


class StatusMonitor:
    """Checks a set of addresses now and then every :data:`INTERVAL`.

    :param widget: a Tk widget, used for timers and to tell whether the
        list can be seen
    :param on_status: called on the Tk thread as ``on_status(address,
        reachability, version)``
    :param check: ``check(address) -> (Reachability, version)``
    """

    def __init__(self, widget, on_status, check=check_address):
        self.widget = widget
        self.on_status = on_status
        self.check = check
        self.addresses = set()
        self.running = False
        self._results = queue.SimpleQueue()
        self._pending = set()
        self._executor = None
        self._timer = None
        self._poll_job = None
        # Results from before stop() are dropped
        self._generation = 0

    def start(self, addresses):
        """Start checking, beginning with every address straight away."""
        self.stop()
        self.running = True
        self.addresses = set(addresses)
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=WORKERS, thread_name_prefix="server-status"
        )
        self.check_now()

    def update(self, addresses):
        """The list changed: check any new addresses straight away."""
        addresses = set(addresses)
        new = addresses - self.addresses
        self.addresses = addresses
        if self.running and new:
            self._submit(new)

    def check_now(self):
        """Check every address now, and again after :data:`INTERVAL`."""
        if not self.running:
            return
        self._cancel_timer()
        if self._visible():
            self._submit(self.addresses)
        self._timer = self.widget.after(INTERVAL, self.check_now)

    def stop(self):
        self.running = False
        self._generation += 1
        self._pending.clear()
        self._cancel_timer()
        if self._poll_job is not None:
            self.widget.after_cancel(self._poll_job)
            self._poll_job = None
        if self._executor is not None:
            # Checks already running finish on their own; their results
            # are ignored
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def _visible(self):
        try:
            return bool(self.widget.winfo_viewable())
        except Exception:  # pylint: disable=broad-except
            return False

    def _submit(self, addresses):
        generation = self._generation
        for address in addresses:
            if address in self._pending:
                continue  # still waiting for the last check
            self._pending.add(address)
            self._executor.submit(self._run, generation, address)
        if self._poll_job is None:
            self._poll_job = self.widget.after(POLL, self._poll)

    def _run(self, generation, address):
        # On a worker thread
        try:
            reachability, version = self.check(address)
        except Exception:  # pylint: disable=broad-except
            LOG.debug("Status check of %s failed", address, exc_info=True)
            reachability, version = Reachability.OFFLINE, None
        self._results.put((generation, address, reachability, version))

    def _poll(self):
        self._poll_job = None
        while True:
            try:
                (
                    generation,
                    address,
                    reachability,
                    version,
                ) = self._results.get_nowait()
            except queue.Empty:
                break
            if generation != self._generation:
                continue
            self._pending.discard(address)
            if address in self.addresses:
                self.on_status(address, reachability, version)
        if self._pending:
            self._poll_job = self.widget.after(POLL, self._poll)

    def _cancel_timer(self):
        if self._timer is not None:
            self.widget.after_cancel(self._timer)
            self._timer = None
