# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Dialogs for creating, editing and choosing saved connections."""
import tkinter as tk
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk

from mado.ui import prefs
from mado.ui import scaling


class ConnectionDialog(simpledialog.Dialog):
    """Create or edit a saved connection.

    After the dialog closes ``result`` holds the saved
    :class:`prefs.Connection`, or None if it was cancelled.
    """

    def __init__(self, parent, title, connection=None, replacing=None):
        self.connection = connection or prefs.Connection(name="", address="")
        self.replacing = replacing
        self.result = None
        super().__init__(parent, title)

    def body(self, master):
        conn = self.connection
        rows = [
            ("Name:", "name_entry"),
            ("Address:", "address_entry"),
            ("Username:", "username_entry"),
        ]
        for row, (label, attr) in enumerate(rows):
            tk.Label(master, text=label).grid(
                row=row, column=0, sticky=tk.W, padx=4, pady=2
            )
            entry = tk.Entry(master, width=32)
            entry.grid(row=row, column=1, sticky=tk.EW, padx=4, pady=2)
            setattr(self, attr, entry)
        self.name_entry.insert(0, conn.name)
        self.address_entry.insert(0, conn.address)
        self.username_entry.insert(0, conn.username)
        tk.Label(
            master,
            text="host, host:display or host:port",
            foreground="gray",
        ).grid(row=3, column=1, sticky=tk.W, padx=4)
        tk.Label(
            master,
            text="Optional, for Apple Remote Desktop logins",
            foreground="gray",
        ).grid(row=4, column=1, sticky=tk.W, padx=4)

        tk.Label(master, text="Zoom:").grid(
            row=5, column=0, sticky=tk.W, padx=4, pady=2
        )
        self.zoom_var = tk.StringVar(value=scaling.zoom_label(conn.scale))
        self.zoom_box = ttk.Combobox(
            master,
            textvariable=self.zoom_var,
            values=[label for label, _ in scaling.ZOOM_CHOICES],
            width=14,
        )
        self.zoom_box.grid(row=5, column=1, sticky=tk.W, padx=4, pady=2)

        self.shared_var = tk.BooleanVar(value=conn.shared)
        tk.Checkbutton(
            master,
            text="Share the screen with other viewers",
            variable=self.shared_var,
        ).grid(row=6, column=1, sticky=tk.W, padx=4, pady=2)
        master.columnconfigure(1, weight=1)
        return self.name_entry if not conn.name else self.address_entry

    def _build(self):
        return prefs.Connection(
            name=self.name_entry.get().strip(),
            address=self.address_entry.get().strip(),
            username=self.username_entry.get().strip(),
            scale=scaling.parse_zoom(self.zoom_var.get()),
            shared=self.shared_var.get(),
        )

    def validate(self):
        try:
            connection = self._build()
            prefs.put_connection(connection, replacing=self.replacing)
        except ValueError as exc:
            messagebox.showerror(
                title="Cannot save connection", message=str(exc), parent=self
            )
            return False
        self.result = connection
        return True


class ConnectionManager(tk.Toplevel):
    """A window listing saved connections."""

    def __init__(self, parent, on_connect, on_change=None):
        super().__init__(parent)
        self.title("Connections")
        self.on_connect = on_connect
        self.on_change = on_change
        self.minsize(420, 240)

        frame = ttk.Frame(self, padding=8)
        frame.pack(expand=True, fill=tk.BOTH)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            frame,
            columns=("address", "username", "zoom"),
            selectmode="browse",
            height=10,
        )
        self.tree.heading("#0", text="Name")
        self.tree.heading("address", text="Address")
        self.tree.heading("username", text="Username")
        self.tree.heading("zoom", text="Zoom")
        self.tree.column("#0", width=180)
        self.tree.column("address", width=160)
        self.tree.column("username", width=100)
        self.tree.column("zoom", width=90)
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scrollbar = ttk.Scrollbar(
            frame, orient=tk.VERTICAL, command=self.tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky=tk.NS)
        self.tree.configure(yscrollcommand=scrollbar.set)

        buttons = ttk.Frame(frame, padding=(0, 8, 0, 0))
        buttons.grid(row=1, column=0, columnspan=2, sticky=tk.EW)
        self.new_button = ttk.Button(buttons, text="New…", command=self.new)
        self.edit_button = ttk.Button(buttons, text="Edit…", command=self.edit)
        self.delete_button = ttk.Button(
            buttons, text="Delete", command=self.delete
        )
        self.connect_button = ttk.Button(
            buttons, text="Connect", command=self.connect, default="active"
        )
        self.new_button.pack(side=tk.LEFT)
        self.edit_button.pack(side=tk.LEFT, padx=4)
        self.delete_button.pack(side=tk.LEFT)
        self.connect_button.pack(side=tk.RIGHT)

        self.tree.bind("<Double-1>", lambda _e: self.connect())
        self.tree.bind("<Return>", lambda _e: self.connect())
        self.tree.bind("<Delete>", lambda _e: self.delete())
        self.tree.bind("<BackSpace>", lambda _e: self.delete())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update())
        self.bind("<Escape>", lambda _e: self.destroy())

        self.refresh()
        self.transient(parent)
        self.center_on(parent)
        self.tree.focus_set()

    def center_on(self, parent):
        """Place this window in the middle of ``parent``."""
        self.withdraw()
        parent.update_idletasks()
        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 420)
        height = max(self.winfo_reqheight(), 240)
        # Window positions are of the outer frame, including the title
        # bar, so line the frames up rather than the content areas.
        if parent.winfo_ismapped() and parent.winfo_width() > 1:
            x = parent.winfo_x() + (parent.winfo_width() - width) // 2
            y = parent.winfo_y() + (parent.winfo_height() - height) // 2
        else:
            # Parent not shown yet: centre where it will be from its geometry
            size, _, pos = parent.geometry().partition("+")
            pw, ph = (int(v) for v in size.split("x"))
            px, py = (int(v) for v in pos.split("+"))
            x = px + (pw - width) // 2
            y = py + (ph - height) // 2
        x = max(0, min(x, self.winfo_screenwidth() - width))
        y = max(0, min(y, self.winfo_screenheight() - height))
        self.geometry(f"+{x}+{y}")
        self.deiconify()

    def refresh(self, select=None):
        self.connections = {c.name: c for c in prefs.load_connections()}
        self.tree.delete(*self.tree.get_children())
        for name, conn in self.connections.items():
            self.tree.insert(
                "",
                tk.END,
                iid=name,
                text=name,
                values=(
                    conn.address,
                    conn.username,
                    scaling.zoom_label(conn.scale),
                ),
            )
        children = self.tree.get_children()
        if select in self.connections:
            target = select
        else:
            target = children[0] if children else None
        if target is not None:
            self.tree.selection_set(target)
            self.tree.focus(target)
            self.tree.see(target)
        self._update()

    def selected(self):
        selection = self.tree.selection()
        return self.connections.get(selection[0]) if selection else None

    def _update(self):
        state = ["!disabled"] if self.selected() else ["disabled"]
        for button in (
            self.edit_button,
            self.delete_button,
            self.connect_button,
        ):
            button.state(state)

    def _changed(self, select=None):
        self.refresh(select)
        if self.on_change:
            self.on_change()

    def new(self):
        dialog = ConnectionDialog(self, "New Connection")
        if dialog.result:
            self._changed(dialog.result.name)

    def edit(self):
        conn = self.selected()
        if conn is None:
            return
        dialog = ConnectionDialog(
            self, "Edit Connection", connection=conn, replacing=conn.name
        )
        if dialog.result:
            self._changed(dialog.result.name)

    def delete(self):
        conn = self.selected()
        if conn is None:
            return
        if messagebox.askyesno(
            title="Delete connection",
            message=f"Delete the connection “{conn.name}”?",
            parent=self,
        ):
            prefs.delete_connection(conn.name)
            self._changed()

    def connect(self):
        conn = self.selected()
        if conn is None:
            return
        self.destroy()
        self.on_connect(conn)
