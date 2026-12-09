# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""A window that finds VNC servers on the local network."""
import dataclasses
import queue
import tkinter as tk
from tkinter import ttk

from mado import wol
from mado.rfb import discovery
from mado.ui import connections
from mado.ui import prefs

POLL_INTERVAL = 100  # ms


def _sort_key(server):
    try:
        return (0, tuple(int(p) for p in server.host.split(".")), server.port)
    except ValueError:
        return (1, server.host, server.port)


class FindServersWindow(tk.Toplevel):
    """Lists VNC servers found with Bonjour and a subnet scan."""

    def __init__(self, parent, on_connect, on_saved=None, networks=None):
        super().__init__(parent)
        self.title("Find Servers on Network")
        self.on_connect = on_connect
        self.on_saved = on_saved
        self.networks = networks
        self.minsize(460, 260)
        self._events = queue.SimpleQueue()
        self._discovery = None
        self._poll_job = None

        frame = ttk.Frame(self, padding=8)
        frame.pack(expand=True, fill=tk.BOTH)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            frame,
            columns=("address", "server"),
            selectmode="browse",
            height=10,
        )
        self.tree.heading("#0", text="Name")
        self.tree.heading("address", text="Address")
        self.tree.heading("server", text="Server")
        self.tree.column("#0", width=180)
        self.tree.column("address", width=150)
        self.tree.column("server", width=150)
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scrollbar = ttk.Scrollbar(
            frame, orient=tk.VERTICAL, command=self.tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky=tk.NS)
        self.tree.configure(yscrollcommand=scrollbar.set)

        status = ttk.Frame(frame, padding=(0, 6, 0, 0))
        status.grid(row=1, column=0, columnspan=2, sticky=tk.EW)
        status.columnconfigure(0, weight=1)
        self.status_var = tk.StringVar()
        ttk.Label(status, textvariable=self.status_var).grid(
            row=0, column=0, sticky=tk.W
        )
        self.progress = ttk.Progressbar(status, length=140, maximum=1)
        self.progress.grid(row=0, column=1, sticky=tk.E)

        buttons = ttk.Frame(frame, padding=(0, 8, 0, 0))
        buttons.grid(row=2, column=0, columnspan=2, sticky=tk.EW)
        self.rescan_button = ttk.Button(
            buttons, text="Rescan", command=self.start
        )
        self.save_button = ttk.Button(buttons, text="Save…", command=self.save)
        self.connect_button = ttk.Button(
            buttons, text="Connect", command=self.connect, default="active"
        )
        self.rescan_button.pack(side=tk.LEFT)
        self.save_button.pack(side=tk.LEFT, padx=4)
        self.connect_button.pack(side=tk.RIGHT)

        self.tree.bind("<Double-1>", lambda _e: self.connect())
        self.tree.bind("<Return>", lambda _e: self.connect())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        self.servers = {}
        self.transient(parent)
        connections.center_window(self, parent, 460, 260)
        self.tree.focus_set()
        self.start()

    # ------------------------------------------------------------------
    # Discovery (callbacks arrive on worker threads)

    def start(self):
        if self._discovery is not None:
            self._discovery.stop()
        self.servers.clear()
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("Searching…")
        self.progress.configure(value=0, maximum=1)
        self.rescan_button.state(["disabled"])
        self._update()
        self._discovery = disc = discovery.Discovery(
            on_found=lambda s: self._events.put((disc, "found", s)),
            on_progress=lambda d, t: self._events.put(
                (disc, "progress", d, t)
            ),
            on_finished=lambda: self._events.put((disc, "finished")),
            networks=self.networks,
        )
        disc.start()
        if self._poll_job is None:
            self._poll_job = self.after(POLL_INTERVAL, self._poll)

    def _poll(self):
        self._poll_job = None
        try:
            while True:
                event = self._events.get_nowait()
                if event[0] is not self._discovery:
                    continue  # from a scan that was replaced
                self._handle(*event[1:])
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_job = self.after(POLL_INTERVAL, self._poll)

    def _handle(self, kind, *args):
        if kind == "found":
            self._add(args[0])
        elif kind == "progress":
            done, total = args
            self.progress.configure(maximum=max(total, 1), value=done)
            if done < total:
                self.status_var.set(
                    f"Scanning {total} addresses… {self._count_text()}"
                )
        elif kind == "finished":
            self.progress.configure(value=self.progress.cget("maximum"))
            self.rescan_button.state(["!disabled"])
            if self.servers:
                self.status_var.set(f"Done. {self._count_text()}")
            else:
                self.status_var.set("No VNC servers found.")

    def _count_text(self):
        count = len(self.servers)
        return f"{count} server{'s' if count != 1 else ''} found"

    def _add(self, server):
        iid = f"{server.host}:{server.port}"
        self.servers[iid] = server
        values = (server.address, server.description)
        name = server.name or server.host
        if self.tree.exists(iid):
            self.tree.item(iid, text=name, values=values)
        else:
            ordered = sorted(self.servers.values(), key=_sort_key)
            index = ordered.index(server)
            self.tree.insert("", index, iid=iid, text=name, values=values)
        if not self.tree.selection():
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        self._update()

    # ------------------------------------------------------------------
    # Actions

    def selected(self):
        selection = self.tree.selection()
        return self.servers.get(selection[0]) if selection else None

    def _update(self):
        state = ["!disabled"] if self.selected() else ["disabled"]
        self.connect_button.state(state)
        self.save_button.state(state)

    def connect(self):
        server = self.selected()
        if server is None:
            return
        self.destroy()
        self.on_connect(server.address)

    def save(self):
        server = self.selected()
        if server is None:
            return
        existing = prefs.find_connection(
            prefs.load_connections(), address=server.address
        )
        # The scan has just been in touch with the server, so a server on
        # this network is in the ARP table, for Wake-on-LAN
        mac = wol.lookup_mac(server.host) or ""
        if existing is not None:
            conn, replacing = existing, existing.name
            if not conn.mac and mac:
                conn = dataclasses.replace(conn, mac=mac)
        else:
            conn = prefs.Connection(
                name=server.name or server.host,
                address=server.address,
                mac=mac,
            )
            replacing = None
        dialog = connections.ConnectionDialog(
            self, "Save Connection", connection=conn, replacing=replacing
        )
        if dialog.result and self.on_saved:
            self.on_saved(dialog.result)

    def destroy(self):
        if self._discovery is not None:
            self._discovery.stop()
        if self._poll_job is not None:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        super().destroy()
