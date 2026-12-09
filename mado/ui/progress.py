# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small window showing progress, with a Cancel button."""
import tkinter as tk
from tkinter import ttk

from mado.ui import connections


class ProgressWindow(tk.Toplevel):
    """Shows progress with a Cancel button, which calls ``on_cancel``."""

    def __init__(self, parent, message, on_cancel, title="Connecting"):
        super().__init__(parent)
        self.title(title)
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
