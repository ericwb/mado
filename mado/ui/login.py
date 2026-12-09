# Copyright © 2024 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import tkinter as tk
from tkinter import messagebox
from tkinter import simpledialog

from mado import keychain


class LoginDialog(simpledialog.Dialog):
    """Ask for a username (optionally) and password.

    After the dialog closes ``username`` and ``password`` are set, or are
    None if the dialog was cancelled.  ``remember`` is True if the user
    asked for the password to be kept in the Keychain.
    """

    def __init__(
        self,
        parent,
        title=None,
        username="",
        ask_username=True,
        message=None,
        can_remember=False,
    ):
        self.username = None
        self.password = None
        self.remember = False
        self._initial_username = username or ""
        self._ask_username = ask_username
        self._message = message
        self._can_remember = can_remember
        super().__init__(parent, title)

    def body(self, master):
        row = 0
        if self._message:
            tk.Label(
                master, text=self._message, wraplength=300, justify=tk.LEFT
            ).grid(row=row, columnspan=2, sticky=tk.W, pady=(0, 6))
            row += 1

        self.username_entry = None
        if self._ask_username:
            tk.Label(master, text="Username:").grid(row=row, sticky=tk.W)
            self.username_entry = tk.Entry(master)
            self.username_entry.insert(0, self._initial_username)
            self.username_entry.grid(row=row, column=1)
            row += 1

        tk.Label(master, text="Password:").grid(row=row, sticky=tk.W)
        self.password_entry = tk.Entry(master, show="*")
        self.password_entry.grid(row=row, column=1)
        row += 1

        self.remember_var = tk.BooleanVar(value=False)
        if self._can_remember:
            tk.Checkbutton(
                master,
                text="Remember password in Keychain",
                variable=self.remember_var,
            ).grid(row=row, column=1, sticky=tk.W, pady=(4, 0))

        if self.username_entry is not None and not self._initial_username:
            return self.username_entry
        return self.password_entry

    def validate(self):
        if self.remember_var.get() and not keychain.can_store(
            self.password_entry.get()
        ):
            messagebox.showerror(
                title="Password too long",
                message="This password is too long to keep in the "
                "Keychain.  Untick “Remember password” to log in without "
                "saving it.",
                parent=self,
            )
            return False
        return True

    def apply(self):
        if self.username_entry is not None:
            self.username = self.username_entry.get()
        else:
            self.username = self._initial_username
        self.password = self.password_entry.get()
        self.remember = self._can_remember and self.remember_var.get()


class PasswordDialog(LoginDialog):
    """Ask for a password only, as VNC authentication needs."""

    def __init__(self, parent, title=None, message=None, can_remember=False):
        super().__init__(
            parent,
            title,
            ask_username=False,
            message=message,
            can_remember=can_remember,
        )
