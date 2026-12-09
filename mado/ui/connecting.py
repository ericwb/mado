# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Connecting to a server without blocking the UI, with a way to cancel.

The steps that wait on the network (connecting, logging in and waiting for
the server to start the session) run on a worker thread, so the window
stays responsive and a Cancel button can abandon the attempt at any stage.
Prompts for credentials are shown on the UI thread in between.
"""
import logging
import threading
import tkinter as tk
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk

from mado.rfb import auth_exception
from mado.rfb import client
from mado.rfb import sec_types
from mado.ui import connections
from mado.ui import login

LOG = logging.getLogger(__name__)

# How often to check on the worker thread (ms)
POLL_INTERVAL = 50


class ConnectingWindow(tk.Toplevel):
    """Shows progress while connecting; Cancel calls ``on_cancel``."""

    def __init__(self, parent, message, on_cancel):
        super().__init__(parent)
        self.title("Connecting")
        self.resizable(False, False)
        self.on_cancel = on_cancel

        frame = ttk.Frame(self, padding=16)
        frame.pack(expand=True, fill=tk.BOTH)
        self.message_var = tk.StringVar(value=message)
        ttk.Label(
            frame, textvariable=self.message_var, width=44, wraplength=320
        ).pack(anchor=tk.W)
        self.progress = ttk.Progressbar(
            frame, mode="indeterminate", length=320
        )
        self.progress.pack(fill=tk.X, pady=12)
        self.cancel_button = ttk.Button(
            frame, text="Cancel", command=self.cancel, default="active"
        )
        self.cancel_button.pack(anchor=tk.E)

        self.bind("<Escape>", lambda _e: self.cancel())
        self.bind("<Return>", lambda _e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.transient(parent)
        connections.center_window(self, parent)
        self.progress.start(15)
        self.activate()

    def set_message(self, message):
        self.message_var.set(message)

    def activate(self):
        """Show the window and keep other windows from being used."""
        self.deiconify()
        self.lift()
        self.cancel_button.focus_set()
        try:
            self.grab_set()
        except tk.TclError:
            pass  # not viewable yet

    def suspend(self):
        """Hide the window while another dialog (e.g. a login) is shown."""
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.withdraw()

    def cancel(self):
        self.on_cancel()

    def destroy(self):
        try:
            self.progress.stop()
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()


class ClientEvents:
    """Stands between a client being connected and its ``target``.

    The server can send its first update (with the cursor shape, say)
    before the connection is handed to the app, so callbacks are held
    until :meth:`release`, then passed straight on.  After :meth:`drop`,
    used when the attempt is cancelled, they are discarded.
    """

    def __init__(self, target):
        self._target = target
        self._lock = threading.Lock()
        self._held = []
        self._state = "holding"

    @property
    def active(self):
        return self._state != "dropped"

    def release(self):
        """Deliver the held callbacks, then pass on later ones directly."""
        with self._lock:
            held, self._held = self._held, []
            self._state = "forwarding"
            for name, args in held:
                getattr(self._target, name)(*args)

    def drop(self):
        with self._lock:
            self._held = []
            self._state = "dropped"

    def __getattr__(self, name):
        method = getattr(self._target, name)

        def forward(*args):
            with self._lock:
                if self._state == "holding":
                    self._held.append((name, args))
                    return
                if self._state == "dropped":
                    return
            method(*args)

        return forward


class ConnectionAttempt:
    """Connects to a server in the background.

    ``app`` provides ``window`` (the Tk root), ``shared``, ``username``
    and ``_attempt_finished(attempt, rfb)``, which is
    called once with the connected client, or with None if the attempt
    failed or was cancelled.  Client callbacks go to ``app``.
    """

    def __init__(self, app, address, hostname, port, username):
        self.app = app
        self.address = address
        self.hostname = hostname
        self.port = port
        self.username = username
        self.client = None
        self.events = None
        self.window = None
        self._job = None
        self.cancelled = False
        self.finished = False

    @property
    def target(self):
        return f"{self.hostname}:{self.port}"

    def start(self):
        self.window = ConnectingWindow(
            self.app.window,
            f"Connecting to {self.target}…",
            on_cancel=self.cancel,
        )
        self._connect()

    def cancel(self):
        """Abandon the attempt; safe to call at any time."""
        if self.finished:
            return
        self.cancelled = True
        self._drop_client()
        self._finish(None)

    # ------------------------------------------------------------------

    def _in_background(self, func, on_done):
        """Run ``func`` on a worker thread, then ``on_done(result, error)``
        on the UI thread unless the attempt was cancelled first."""
        outcome = {}

        def work():
            try:
                outcome["result"] = func()
            except Exception as exc:  # pylint: disable=broad-except
                outcome["error"] = exc

        thread = threading.Thread(target=work, name="mado-connect")
        thread.daemon = True
        thread.start()

        def check():
            self._job = None
            if self.cancelled:
                return
            if thread.is_alive():
                self._job = self.app.window.after(POLL_INTERVAL, check)
                return
            on_done(outcome.get("result"), outcome.get("error"))

        self._job = self.app.window.after(POLL_INTERVAL, check)

    def _drop_client(self):
        if self.events is not None:
            self.events.drop()
        if self.client is not None:
            # Makes a connect or login on the worker thread fail promptly
            self.client.close()
            self.client = None

    def _connect(self):
        self.events = ClientEvents(self.app)
        self.client = client.Client(self.events, shared=self.app.shared)
        self.window.set_message(f"Connecting to {self.target}…")
        self.window.activate()
        rfb = self.client
        self._in_background(
            lambda: rfb.connect(self.hostname, self.port),
            self._on_negotiated,
        )

    def _on_negotiated(self, sec_type, error):
        if error is not None:
            self._failed(error)
            return

        self.window.suspend()
        credentials = self._ask_credentials(sec_type)
        if self.cancelled:
            return
        if credentials is None:
            self.cancel()
            return
        username, password = credentials

        self.window.set_message(f"Logging in to {self.target}…")
        self.window.activate()
        rfb = self.client
        self._in_background(
            lambda: rfb.authenticate(username=username, password=password),
            self._on_authenticated,
        )

    def _ask_credentials(self, sec_type):
        """Prompt for what the security type needs.

        :returns: (username, password), or None if the user cancelled
        """
        parent = self.app.window
        if sec_type == sec_types.SecTypes.VNC_AUTH:
            password = simpledialog.askstring(
                "Authentication",
                f"Password for {self.hostname}:",
                show="*",
                parent=parent,
            )
            if password is None:
                return None
            return self.username, password
        if sec_type == sec_types.SecTypes.DIFFIE_HELLMAN_AUTH:
            dialog = login.LoginDialog(
                parent,
                title=f"Log in to {self.hostname}",
                username=self.username,
            )
            if dialog.username is None:
                return None
            self.username = self.app.username = dialog.username
            return dialog.username, dialog.password
        return self.username, None

    def _on_authenticated(self, _result, error):
        if isinstance(error, auth_exception.AuthException):
            self._drop_client()
            self.window.suspend()
            if messagebox.askretrycancel(
                title="Authentication failed", message=str(error)
            ):
                self._connect()
            else:
                self.cancel()
            return
        if error is not None:
            self._failed(error)
            return
        rfb, self.client = self.client, None
        events = self.events
        self._finish(rfb)
        # The app has adopted the connection; let its callbacks through
        events.release()

    def _failed(self, error):
        LOG.debug("Connection failed", exc_info=error)
        self._drop_client()
        self._finish(None)
        messagebox.showerror(
            title="Unable to connect",
            message=f"Unable to connect to {self.target}",
            detail=getattr(error, "strerror", None) or str(error),
        )

    def _finish(self, rfb):
        if self.finished:
            return
        self.finished = True
        if self._job is not None:
            self.app.window.after_cancel(self._job)
            self._job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None
        self.app._attempt_finished(  # pylint: disable=protected-access
            self, rfb
        )
