# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Dialogs for creating, editing and choosing saved connections."""
import tkinter as tk
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk

from mado import keychain
from mado import wol
from mado.rfb import address as rfb_address
from mado.rfb import discovery
from mado.ui import keyboard
from mado.ui import prefs
from mado.ui import scaling
from mado.ui import server_status


def _same_server(first, second):
    """Whether two connections are to the same server.

    The server's VNC password is shared by every connection to it, so its
    passwords are kept while any connection to it remains.
    """
    try:
        return keychain.account(first.address) == keychain.account(
            second.address
        )
    except ValueError:
        return False


def center_window(window, parent, min_width=0, min_height=0):
    """Place ``window`` in the middle of ``parent``."""
    window.withdraw()
    parent.update_idletasks()
    window.update_idletasks()
    width = max(window.winfo_reqwidth(), min_width)
    height = max(window.winfo_reqheight(), min_height)
    # Window positions are of the outer frame, including the title bar, so
    # line the frames up rather than the content areas.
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
    x = max(0, min(x, window.winfo_screenwidth() - width))
    y = max(0, min(y, window.winfo_screenheight() - height))
    window.geometry(f"+{x}+{y}")
    window.deiconify()


def _standard_mac(text):
    """A typed MAC address in standard form; left as typed if it is not
    one, so that saving explains the problem."""
    text = text.strip()
    try:
        return wol.format_mac(text) if text else ""
    except ValueError:
        return text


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

        self.resize_var = tk.BooleanVar(value=conn.resize_remote)
        tk.Checkbutton(
            master,
            text="Resize the remote desktop to fit the window\n"
            "(if the server allows it)",
            justify=tk.LEFT,
            variable=self.resize_var,
        ).grid(row=7, column=1, sticky=tk.W, padx=4, pady=2)

        self._command_key_row(master, 8)
        self._mac_row(master, 10)
        if keychain.available() and conn.address:
            self._password_row(master, 12)
        master.columnconfigure(1, weight=1)
        return self.name_entry if not conn.name else self.address_entry

    def _command_key_row(self, master, row):
        tk.Label(master, text="Command key:").grid(
            row=row, column=0, sticky=tk.W, padx=4, pady=2
        )
        labels = dict(keyboard.COMMAND_KEY_CHOICES)
        self.command_key_var = tk.StringVar(
            value=labels.get(self.connection.command_key, "Automatic")
        )
        ttk.Combobox(
            master,
            textvariable=self.command_key_var,
            values=list(labels.values()),
            state="readonly",
            width=14,
        ).grid(row=row, column=1, sticky=tk.W, padx=4, pady=2)
        tk.Label(
            master,
            text="Automatic sends it as Control to servers that are not "
            "Macs",
            foreground="gray",
        ).grid(row=row + 1, column=1, sticky=tk.W, padx=4)

    def _mac_row(self, master, row):
        """The MAC address for Wake-on-LAN, with a Look Up button."""
        tk.Label(master, text="MAC address:").grid(
            row=row, column=0, sticky=tk.W, padx=4, pady=2
        )
        frame = tk.Frame(master)
        frame.grid(row=row, column=1, sticky=tk.EW, padx=4, pady=2)
        self.mac_entry = tk.Entry(frame, width=20)
        self.mac_entry.insert(0, self.connection.mac)
        self.mac_entry.pack(side=tk.LEFT)
        ttk.Button(frame, text="Look Up", command=self._look_up_mac).pack(
            side=tk.LEFT, padx=(4, 0)
        )
        self.mac_hint = tk.Label(
            master,
            text="Optional, to wake the server when it is asleep",
            foreground="gray",
        )
        self.mac_hint.grid(row=row + 1, column=1, sticky=tk.W, padx=4)

    def _look_up_mac(self):
        address = self.address_entry.get().strip()
        try:
            host, _port = rfb_address.parse_address(address)
        except ValueError as exc:
            self.mac_hint.config(text=str(exc))
            return
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            mac = wol.lookup_mac(host)
        finally:
            self.config(cursor="")
        if mac is None:
            self.mac_hint.config(
                text="Not found.  The server must be on this network and "
                "recently in touch; connect to it first, then try again."
            )
            return
        self.mac_entry.delete(0, tk.END)
        self.mac_entry.insert(0, mac)
        self.mac_hint.config(text="Found on the local network")

    def _password_row(self, master, row):
        """Show whether a password is remembered, with a Forget button."""
        conn = self.connection
        tk.Label(master, text="Password:").grid(
            row=row, column=0, sticky=tk.W, padx=4, pady=2
        )
        frame = tk.Frame(master)
        frame.grid(row=row, column=1, sticky=tk.W, padx=4, pady=2)
        self.password_status = tk.Label(frame)
        self.password_status.pack(side=tk.LEFT)
        self.forget_button = ttk.Button(
            frame, text="Forget", command=self._forget_password
        )
        if keychain.has_server_password(conn.address, conn.username):
            self.password_status.config(text="Saved in Keychain")
            self.forget_button.pack(side=tk.LEFT, padx=(8, 0))
        else:
            self.password_status.config(
                text="Not saved (tick “Remember password” when you log in)",
                foreground="gray",
            )

    def _forget_password(self):
        conn = self.connection
        keychain.forget_server(conn.address, conn.username)
        self.password_status.config(text="Forgotten", foreground="gray")
        self.forget_button.pack_forget()

    def _build(self):
        return prefs.Connection(
            name=self.name_entry.get().strip(),
            address=self.address_entry.get().strip(),
            username=self.username_entry.get().strip(),
            scale=scaling.parse_zoom(self.zoom_var.get()),
            shared=self.shared_var.get(),
            resize_remote=self.resize_var.get(),
            mac=_standard_mac(self.mac_entry.get()),
            command_key={
                label: key for key, label in keyboard.COMMAND_KEY_CHOICES
            }.get(self.command_key_var.get(), keyboard.AUTOMATIC),
        )

    def validate(self):
        try:
            connection = self._build()
            prefs.put_connection(connection, replacing=self.replacing)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                title="Cannot save connection", message=str(exc), parent=self
            )
            return False
        self.result = connection
        return True


Reachability = server_status.Reachability

# Dot colour and Status column text for each state
STATUS_STYLE = {
    None: ("#d0d0d0", "Checking…"),
    Reachability.ONLINE: ("#34c759", "Online"),
    Reachability.NOT_VNC: ("#ffcc00", "Not VNC"),
    Reachability.OFFLINE: ("#8e8e93", "Offline"),
}


def _dot(master, colour, size=12):
    """A filled circle, for the status of a connection."""
    image = tk.PhotoImage(master=master, width=size, height=size)
    centre = (size - 1) / 2
    radius = size / 2 - 1.5
    for y in range(size):
        for x in range(size):
            if (x - centre) ** 2 + (y - centre) ** 2 <= radius**2:
                image.put(colour, (x, y))
    return image


def status_text(reachability, version):
    """e.g. "Online – Apple Screen Sharing" or "Offline"."""
    text = STATUS_STYLE[reachability][1]
    if reachability is Reachability.ONLINE and version:
        server = discovery.Server("", version=version)
        return f"{text} – {server.description}"
    return text


class ConnectionsPanel(ttk.Frame):  # pylint: disable=too-many-ancestors
    """The list of saved connections, shown in the main window whenever
    mado is not connected."""

    def __init__(self, parent, on_connect, on_change=None, on_find=None):
        super().__init__(parent, padding=8)
        self.on_connect = on_connect
        self.on_change = on_change
        self.on_find = on_find

        frame = self
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        # Whether each address answers, from the status monitor
        self.statuses = {}
        self.dots = {
            state: _dot(self, colour)
            for state, (colour, _text) in STATUS_STYLE.items()
        }
        self.monitor = server_status.StatusMonitor(self, self._set_status)

        self.tree = ttk.Treeview(
            frame,
            columns=("address", "username", "zoom", "status"),
            selectmode="browse",
            height=10,
        )
        self.tree.heading("#0", text="Name")
        self.tree.heading("address", text="Address")
        self.tree.heading("username", text="Username")
        self.tree.heading("zoom", text="Zoom")
        self.tree.heading("status", text="Status")
        self.tree.column("#0", width=180)
        self.tree.column("address", width=160)
        self.tree.column("username", width=100)
        self.tree.column("zoom", width=90)
        self.tree.column("status", width=170)
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scrollbar = ttk.Scrollbar(
            frame, orient=tk.VERTICAL, command=self.tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky=tk.NS)
        self.tree.configure(yscrollcommand=scrollbar.set)

        self.hint = ttk.Label(
            frame,
            text="No saved connections yet.  Click New… to add one, or "
            "Find on Network… to look for servers.",
            wraplength=480,
            padding=(0, 8, 0, 0),
        )
        self.hint.grid(row=1, column=0, columnspan=2, sticky=tk.W)

        buttons = ttk.Frame(frame, padding=(0, 8, 0, 0))
        buttons.grid(row=2, column=0, columnspan=2, sticky=tk.EW)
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
        if on_find is not None:
            ttk.Button(buttons, text="Find on Network…", command=on_find).pack(
                side=tk.LEFT, padx=(12, 0)
            )
        self.connect_button.pack(side=tk.RIGHT)

        self.tree.bind("<Double-1>", lambda _e: self.connect())
        self.tree.bind("<Return>", lambda _e: self.connect())
        self.tree.bind("<Delete>", lambda _e: self.delete())
        self.tree.bind("<BackSpace>", lambda _e: self.delete())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update())
        # Check straight away when the window comes back from the Dock
        self.bind("<Map>", lambda _e: self.monitor.check_now())

        self.refresh()

    def refresh(self, select=None):
        self.connections = {c.name: c for c in prefs.load_connections()}
        self.tree.delete(*self.tree.get_children())
        for name, conn in self.connections.items():
            reachability, version = self.statuses.get(
                conn.address, (None, None)
            )
            self.tree.insert(
                "",
                tk.END,
                iid=name,
                text=name,
                image=self.dots[reachability],
                values=(
                    conn.address,
                    conn.username,
                    scaling.zoom_label(conn.scale),
                    status_text(reachability, version),
                ),
            )
        self.monitor.update(self._addresses())
        children = self.tree.get_children()
        if select in self.connections:
            target = select
        else:
            target = children[0] if children else None
        if target is not None:
            self.tree.selection_set(target)
            self.tree.focus(target)
            self.tree.see(target)
        if children:
            self.hint.grid_remove()
        else:
            self.hint.grid()
        self._update()

    # ------------------------------------------------------------------
    # Which servers are online

    def start_monitoring(self):
        """Check the servers now and every minute while shown."""
        self.monitor.start(self._addresses())

    def stop_monitoring(self):
        self.monitor.stop()

    def _addresses(self):
        return {conn.address for conn in self.connections.values()}

    def _set_status(self, address, reachability, version):
        self.statuses[address] = (reachability, version)
        for name, conn in self.connections.items():
            if conn.address != address or not self.tree.exists(name):
                continue
            self.tree.item(name, image=self.dots[reachability])
            self.tree.set(name, "status", status_text(reachability, version))

    def destroy(self):
        self.monitor.stop()
        super().destroy()

    def selected(self):
        selection = self.tree.selection()
        return self.connections.get(selection[0]) if selection else None

    def selected_name(self):
        conn = self.selected()
        return conn.name if conn is not None else None

    def _update(self):
        selected = self.selected() is not None
        state = ["!disabled"] if selected else ["disabled"]
        for button in (
            self.edit_button,
            self.delete_button,
            self.connect_button,
        ):
            button.state(state)
        # A disabled default button still looks clickable on macOS
        self.connect_button.configure(
            default="active" if selected else "normal"
        )

    def _changed(self, select=None):
        self.refresh(select)
        if self.on_change:
            self.on_change()

    def new(self):
        dialog = ConnectionDialog(self.winfo_toplevel(), "New Connection")
        if dialog.result:
            self._changed(dialog.result.name)

    def edit(self):
        conn = self.selected()
        if conn is None:
            return
        dialog = ConnectionDialog(
            self.winfo_toplevel(),
            "Edit Connection",
            connection=conn,
            replacing=conn.name,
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
            parent=self.winfo_toplevel(),
        ):
            try:
                prefs.delete_connection(conn.name)
            except (OSError, ValueError) as exc:
                messagebox.showerror(
                    title="Cannot delete connection",
                    message=str(exc),
                    parent=self.winfo_toplevel(),
                )
                return
            # Forget its passwords unless another connection uses them
            others = prefs.load_connections()
            if not any(_same_server(conn, other) for other in others):
                keychain.forget_server(conn.address, conn.username)
            self._changed()

    def connect(self):
        conn = self.selected()
        if conn is None:
            return
        self.on_connect(conn)
