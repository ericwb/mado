# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wake and Connect: wake a sleeping server, then connect to it.

Offered when a saved connection with a MAC address does not answer.
Mado sends Wake-on-LAN packets, then watches for the server's greeting
(without logging in) for up to a minute, resending the packets every few
seconds, and connects as soon as the server answers.
"""
import dataclasses
import errno
import logging
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk

from mado import wol
from mado.rfb import discovery
from mado.ui import prefs
from mado.ui import progress

LOG = logging.getLogger(__name__)

# Give up after this long (s)
WAKE_TIMEOUT = 60
# Send the packets again this often (s)
RESEND_INTERVAL = 10
# Wait this long between checks of the server (s)
CHECK_INTERVAL = 2
CHECK_TIMEOUT = 2
# How often the UI looks at the worker's progress (ms)
POLL_INTERVAL = 200

# Errors that mean nothing answered, as when the server is asleep
_ASLEEP_ERRNOS = {
    errno.EHOSTDOWN,
    errno.EHOSTUNREACH,
    errno.ETIMEDOUT,
}


def looks_asleep(error):
    """Whether a connection error is what a sleeping server gives."""
    if isinstance(error, TimeoutError):
        return True
    return isinstance(error, OSError) and error.errno in _ASLEEP_ERRNOS


def can_wake(connection, error):
    return (
        connection is not None
        and bool(connection.mac)
        and wol.is_usable(connection.mac)
        and looks_asleep(error)
    )


class WakeDialog(simpledialog.Dialog):
    """Asks whether to wake the server: Wake and Connect, or Cancel."""

    def __init__(self, parent, target, error):
        self.target = target
        self.error = error
        super().__init__(parent, "Unable to connect")

    def body(self, master):
        ttk.Label(
            master,
            text=f"{self.target} is not answering.",
            font="TkHeadingFont",
        ).pack(anchor=tk.W)
        ttk.Label(
            master,
            text="It may be asleep.  Mado can send it a Wake-on-LAN "
            "signal and connect when it wakes up.",
            wraplength=340,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(6, 0))
        reason = getattr(self.error, "strerror", None) or str(self.error)
        if reason:
            ttk.Label(master, text=reason, foreground="gray").pack(
                anchor=tk.W, pady=(6, 0)
            )

    def buttonbox(self):
        box = ttk.Frame(self, padding=(8, 0, 8, 8))
        ttk.Button(
            box, text="Wake and Connect", command=self.ok, default="active"
        ).pack(side=tk.RIGHT, padx=2)
        ttk.Button(box, text="Cancel", command=self.cancel).pack(
            side=tk.RIGHT, padx=2
        )
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack(fill=tk.X)

    def apply(self):
        self.result = True


class WakeAttempt:
    """Wakes a server, then calls ``on_awake()`` once it answers.

    :param check: ``check(host, port, timeout) -> (Reachability, version)``
    :param send: ``send(mac, host)``, which sends the packets
    """

    def __init__(
        self,
        parent,
        hostname,
        port,
        mac,
        on_awake,
        check=discovery.check,
        send=wol.wake,
    ):
        self.parent = parent
        self.hostname = hostname
        self.port = port
        self.mac = mac
        self.on_awake = on_awake
        self.check = check
        self.send = send
        self.window = None
        self.finished = False
        self._stop = threading.Event()
        self._events = queue.SimpleQueue()
        self._job = None
        self._thread = None

    def start(self):
        LOG.info("Waking %s (%s)", self.hostname, self.mac)
        self.window = progress.ProgressWindow(
            self.parent,
            f"Waking {self.hostname}…",
            on_cancel=self.cancel,
            title="Waking",
        )
        self._thread = threading.Thread(
            target=self._run, name="mado-wake", daemon=True
        )
        self._thread.start()
        self._job = self.parent.after(POLL_INTERVAL, self._poll)

    def cancel(self):
        if not self.finished:
            LOG.info("Stopped waking %s", self.hostname)
        self._finish()

    # Worker thread ------------------------------------------------------

    def _run(self):
        start = time.monotonic()
        next_send = start
        while not self._stop.is_set():
            now = time.monotonic()
            if now - start >= WAKE_TIMEOUT:
                self._events.put(("timeout",))
                return
            if now >= next_send:
                try:
                    self.send(self.mac, self.hostname)
                except OSError as exc:
                    self._events.put(("error", exc))
                    return
                next_send = now + RESEND_INTERVAL
            reachability, _version = self.check(
                self.hostname, self.port, CHECK_TIMEOUT
            )
            if reachability is discovery.Reachability.ONLINE:
                self._events.put(("awake",))
                return
            self._events.put(("waiting", int(time.monotonic() - start)))
            self._stop.wait(CHECK_INTERVAL)

    # UI thread ------------------------------------------------------------

    def _poll(self):
        self._job = None
        if self.finished:
            return
        try:
            while True:
                event = self._events.get_nowait()
                if self._handle(*event):
                    return
        except queue.Empty:
            pass
        self._job = self.parent.after(POLL_INTERVAL, self._poll)

    def _handle(self, kind, *args):
        """:returns: True when the attempt is over"""
        if kind == "waiting":
            self.window.set_message(
                f"Waking {self.hostname}… ({args[0]} s)\n"
                "Waiting for it to answer."
            )
            return False
        self._finish()
        if kind == "awake":
            LOG.info("%s is awake", self.hostname)
            self.on_awake()
        elif kind == "timeout":
            messagebox.showerror(
                title="Unable to wake the server",
                message=f"{self.hostname} did not wake up within "
                f"{WAKE_TIMEOUT} seconds.",
                detail="Wake-on-LAN only works on the server's own "
                "network, and the server must allow it.  On a Mac, turn "
                "on Wake for network access in System Settings > Energy "
                "(or Battery > Options).",
            )
        else:
            error = args[0]
            messagebox.showerror(
                title="Unable to wake the server",
                message="Mado could not send the Wake-on-LAN signal.",
                detail=getattr(error, "strerror", None) or str(error),
            )
        return True

    def _finish(self):
        if self.finished:
            return
        self.finished = True
        self._stop.set()
        if self._job is not None:
            self.parent.after_cancel(self._job)
            self._job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


def learn_mac(parent, connection, hostname):
    """Remember a saved server's MAC address after connecting to it.

    Looks the address up in the ARP table on a worker thread; only
    servers on our own network are found.  Nothing happens if the
    connection already has one or is not saved.
    """
    if connection is None or connection.mac:
        return
    found = {}

    def work():
        found["mac"] = wol.lookup_mac(hostname)

    thread = threading.Thread(target=work, name="mado-arp", daemon=True)
    thread.start()

    def check():
        if thread.is_alive():
            parent.after(POLL_INTERVAL, check)
            return
        mac = found.get("mac")
        if mac:
            _save_mac(connection, mac)

    parent.after(POLL_INTERVAL, check)


def _save_mac(connection, mac):
    saved = prefs.find_connection(
        prefs.load_connections(), name=connection.name
    )
    # Only if it is still the same connection and nobody set one since
    if saved is None or saved.mac or saved.address != connection.address:
        return
    try:
        prefs.put_connection(
            dataclasses.replace(saved, mac=mac), replacing=saved.name
        )
    except (OSError, ValueError):
        LOG.debug("Could not save the MAC address", exc_info=True)
        return
    LOG.info("Remembered the MAC address of %s for Wake-on-LAN", saved.name)
