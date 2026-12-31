# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""File > Import Connections… and Export Connections…"""
import os
import tkinter as tk
from tkinter import filedialog
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk

from mado.ui import connection_files as files
from mado.ui import panel_position
from mado.ui import prefs

NO_PASSWORDS = "Passwords are not included; they stay in this Mac's Keychain."


def export_connections(parent):
    connections = prefs.load_connections()
    if not connections:
        messagebox.showinfo(
            parent=parent,
            title="Export Connections",
            message="There are no saved connections to export.",
        )
        return
    # No parent: with one, macOS shows the panel as a sheet that opens
    # truncated and grows a moment later.  It is centred instead.
    with panel_position.centered(parent):
        path = filedialog.asksaveasfilename(
            title="Export Connections",
            initialfile="Mado Connections.json",
            defaultextension=".json",
            filetypes=[("Mado connections", "*.json")],
        )
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(files.export_json(connections))
    except OSError as exc:
        messagebox.showerror(
            parent=parent,
            title="Unable to export connections",
            message=f"Could not save {os.path.basename(path)}.",
            detail=exc.strerror or str(exc),
        )
        return
    count = len(connections)
    messagebox.showinfo(
        parent=parent,
        title="Export Connections",
        message=f"Exported {count} connection{'s' * (count != 1)} to "
        f"{os.path.basename(path)}.",
        detail=NO_PASSWORDS,
    )


def import_connections(parent):
    """Import connections from files the user picks.

    :returns: True if the saved connections changed
    """
    patterns = " ".join(
        f"*{ext}" for ext in (".json",) + files.VIEWER_EXTENSIONS
    )
    with panel_position.centered(parent):
        paths = filedialog.askopenfilenames(  # no parent, as above
            title="Import Connections",
            filetypes=[("Connection files", patterns), ("All files", "*")],
        )
    if not paths:
        return False

    incoming, problems = [], []
    for path in paths:
        name = os.path.basename(path)
        try:
            found, issues = files.read_file(path)
        except (files.FileFormatError, OSError) as exc:
            reason = getattr(exc, "strerror", None) or str(exc)
            problems.append(f"{name}: {reason}")
            continue
        incoming.extend(found)
        problems.extend(f"{name}: {issue}" for issue in issues)

    if not incoming:
        messagebox.showerror(
            parent=parent,
            title="Nothing to import",
            message="No connections were found.",
            detail="\n".join(problems),
        )
        return False

    resolver = ClashResolver(parent)
    result = files.merge(prefs.load_connections(), incoming, resolver)
    changed = result.added or result.replaced or result.renamed
    if changed:
        try:
            prefs.save_connections(result.connections)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                parent=parent, title="Cannot save imports", message=str(exc)
            )
            return False

    detail = [NO_PASSWORDS] if changed else []
    if problems:
        detail.append("Not imported:\n" + "\n".join(problems))
    messagebox.showinfo(
        parent=parent,
        title="Import Connections",
        message=f"Import finished: {result.summary()}.",
        detail="\n\n".join(detail),
    )
    return bool(changed)


class ClashResolver:
    """Asks what to do when an imported connection's name is taken.

    The answer can apply to every later clash in the same import.
    """

    def __init__(self, parent):
        self.parent = parent
        self.always = None

    def __call__(self, incoming, saved):
        if self.always is not None:
            return self.always
        dialog = ClashDialog(self.parent, incoming, saved)
        choice = dialog.result or files.SKIP
        if dialog.apply_to_all:
            self.always = choice
        return choice


class ClashDialog(simpledialog.Dialog):
    """Skip, Replace or Keep Both for one name clash."""

    def __init__(self, parent, incoming, saved):
        self.incoming = incoming
        self.saved = saved
        self.apply_to_all = False
        self.all_var = None
        super().__init__(parent, "Connection Already Exists")

    def body(self, master):
        ttk.Label(
            master,
            text=f"A connection named “{self.saved.name}” already exists.",
            font="TkHeadingFont",
        ).grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 8))
        for row, (label, conn) in enumerate(
            (("Saved:", self.saved), ("Imported:", self.incoming)), 1
        ):
            ttk.Label(master, text=label).grid(
                row=row, column=0, sticky=tk.NW, padx=(0, 8)
            )
            ttk.Label(master, text=_describe(conn)).grid(
                row=row, column=1, sticky=tk.W
            )
        self.all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            master, text="Do this for all name clashes", variable=self.all_var
        ).grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(8, 0))

    def buttonbox(self):
        box = ttk.Frame(self, padding=(8, 0, 8, 8))
        for text, choice in (
            ("Keep Both", files.RENAME),
            ("Replace", files.REPLACE),
            ("Skip", files.SKIP),
        ):
            ttk.Button(
                box, text=text, command=lambda c=choice: self._choose(c)
            ).pack(side=tk.RIGHT, padx=2)
        self.bind("<Escape>", lambda _e: self._choose(files.SKIP))
        box.pack(fill=tk.X)

    def _choose(self, choice):
        self.result = choice
        self.apply_to_all = self.all_var.get()
        self.cancel()


def _describe(connection):
    text = connection.address
    if connection.username:
        text = f"{connection.username} @ {text}"
    return text
