# Copyright © 2024 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import tkinter as tk
from tkinter import simpledialog


class LoginDialog(simpledialog.Dialog):
    """Ask for a username and password.

    After the dialog closes ``username`` and ``password`` are set, or are
    None if the dialog was cancelled.
    """

    def __init__(self, parent, title=None, username=""):
        self.username = None
        self.password = None
        self._initial_username = username or ""
        super().__init__(parent, title)

    def body(self, master):
        tk.Label(master, text="Username:").grid(row=0, sticky=tk.W)
        tk.Label(master, text="Password:").grid(row=1, sticky=tk.W)

        self.username_entry = tk.Entry(master)
        self.password_entry = tk.Entry(master, show="*")
        self.username_entry.insert(0, self._initial_username)

        self.username_entry.grid(row=0, column=1)
        self.password_entry.grid(row=1, column=1)
        if self._initial_username:
            return self.password_entry
        return self.username_entry

    def apply(self):
        self.username = self.username_entry.get()
        self.password = self.password_entry.get()
