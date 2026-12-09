# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import getpass
import logging
import queue
import threading
import tkinter
from tkinter import messagebox
from tkinter import simpledialog

from PIL import Image
from PIL import ImageTk

import mado
from mado.rfb import address as rfb_address
from mado.rfb import auth_exception
from mado.rfb import callback
from mado.rfb import client
from mado.rfb import errors
from mado.rfb import key_event
from mado.rfb import pointer_event
from mado.rfb import sec_types
from mado.ui import connections
from mado.ui import login
from mado.ui import prefs
from mado.ui import scaling


LOG = logging.getLogger(__name__)

APP_NAME = "Mado"
APP_VERSION = mado.__version__
DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480

# How often the UI thread picks up events from the network thread (ms)
POLL_INTERVAL = 15

# Pixels of precise (touchpad) scrolling per wheel click
TOUCHPAD_SCROLL_STEP = 20


class App(callback.ClientCallback):
    def __init__(self, address=None, shared=None, scale=None):
        self.rfb = None
        # Defaults for connections that are not saved, from the command line
        self.default_shared = shared
        self.default_scale = scale
        # None means zoom to fit, otherwise a fixed zoom factor
        self.fit = scale is None
        self.scale = 1.0 if scale is None else scaling.clamp_scale(scale)
        # Settings of the current connection
        self.shared = shared
        self.username = None
        self.manager = None
        self.fb_size = (0, 0)
        self.cursor_shape = None
        self._fit_job = None
        self.address = None

        # Work handed over from the network thread
        self._events = queue.SimpleQueue()
        self._dirty_lock = threading.Lock()
        self._dirty_box = None

        self.photo = None
        self.image_item = None
        self.cursor_photo = None
        self.cursor_item = None
        self.cursor_hotspot = (0, 0)
        self.pressed_keys = set()
        self.last_clipboard = None
        self.touchpad_scroll = [0, 0]

        # Create the main window
        self.window = tkinter.Tk()
        self.window.title(APP_NAME)
        self.window.protocol("WM_DELETE_WINDOW", self._quit)
        self.window.createcommand("tk::mac::Quit", self._quit)

        aqua = self.window.tk.call("tk", "windowingsystem") == "aqua"
        self.aqua = aqua
        # Tk before 8.7 on macOS reports the right button as button 2 and
        # the middle button as 3.  RFB uses 2 for middle and 3 for right.
        self.swap_buttons = aqua and tkinter.TkVersion < 8.7

        self.frame = tkinter.Frame(self.window)
        self.frame.pack(expand=True, fill=tkinter.BOTH)
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)
        self.canvas = tkinter.Canvas(
            self.frame,
            width=DEFAULT_WIDTH,
            height=DEFAULT_HEIGHT,
            highlightthickness=0,
            takefocus=True,
            background="black",
        )
        self.canvas.grid(row=0, column=0, sticky=tkinter.NSEW)
        self.hbar = tkinter.Scrollbar(
            self.frame,
            orient=tkinter.HORIZONTAL,
            command=self.canvas.xview,
        )
        self.vbar = tkinter.Scrollbar(
            self.frame, orient=tkinter.VERTICAL, command=self.canvas.yview
        )
        self.canvas.config(
            xscrollcommand=self.hbar.set, yscrollcommand=self.vbar.set
        )
        self._show_scrollbars(False)
        self._set_window_size(DEFAULT_WIDTH, DEFAULT_HEIGHT)

        self.add_menu_bar()

        self._poll_job = self.window.after(POLL_INTERVAL, self._poll)
        if address:
            saved = prefs.find_connection(
                prefs.load_connections(), name=address
            )
            if saved is not None:
                self.window.after_idle(lambda: self._connect_saved(saved))
            else:
                self.window.after_idle(lambda: self._connect(address))
        else:
            # No address given: start by choosing or creating a connection
            self.window.after_idle(self._show_connections)

    def run(self):
        self.window.mainloop()

    # ------------------------------------------------------------------
    # Menus

    def add_menu_bar(self):
        self.window.option_add("*tearOff", False)
        self.window.createcommand(
            "tk::mac::ShowPreferences", self._show_preferences
        )

        menubar = tkinter.Menu(self.window)
        app_menu = tkinter.Menu(menubar, name="apple")
        menubar.add_cascade(menu=app_menu)
        app_menu.add_command(label=f"About {APP_NAME}", command=self._about)
        app_menu.add_separator()

        # Create the file menu and its menu items
        self.file_menu = tkinter.Menu(menubar)
        menubar.add_cascade(label="File", menu=self.file_menu)
        self.file_menu.add_command(
            label="Open...", command=self._open_connection
        )
        self.recent_menu = tkinter.Menu(self.file_menu)
        self.file_menu.add_cascade(menu=self.recent_menu, label="Open Recent")
        self._rebuild_recent_menu()
        self.file_menu.add_separator()
        self.file_menu.add_command(
            label="Connections…", command=self._show_connections
        )
        self.saved_menu = tkinter.Menu(self.file_menu)
        self.file_menu.add_cascade(
            menu=self.saved_menu, label="Saved Connections"
        )
        self._rebuild_saved_menu()
        self.file_menu.add_command(
            label="Save Connection…", command=self._save_connection
        )
        self.file_menu.add_separator()
        self.file_menu.add_command(
            label="Close", command=self._close_connection
        )

        # Connection menu
        self.conn_menu = tkinter.Menu(menubar)
        menubar.add_cascade(label="Connection", menu=self.conn_menu)
        self.conn_menu.add_command(
            label="Send Ctrl-Alt-Del", command=self._send_ctrl_alt_del
        )
        self.conn_menu.add_command(
            label="Send Clipboard", command=self._send_clipboard
        )
        self.conn_menu.add_command(
            label="Refresh Screen", command=self._refresh
        )

        # View menu
        self.fit_var = tkinter.BooleanVar(value=self.fit)
        self.view_menu = tkinter.Menu(menubar)
        menubar.add_cascade(label="View", menu=self.view_menu)
        accel = "Command-Control-" if self.aqua else "Ctrl+Alt+"
        self.view_menu.add_checkbutton(
            label="Zoom to Fit",
            variable=self.fit_var,
            command=self._toggle_fit,
            accelerator=f"{accel}9",
        )
        self.view_menu.add_command(
            label="Zoom In", command=self._zoom_in, accelerator=f"{accel}="
        )
        self.view_menu.add_command(
            label="Zoom Out", command=self._zoom_out, accelerator=f"{accel}-"
        )
        self.view_menu.add_command(
            label="Actual Size",
            command=self._zoom_actual,
            accelerator=f"{accel}0",
        )

        # Create the window menu and its menu items
        window_menu = tkinter.Menu(menubar, name="window")
        menubar.add_cascade(label="Window", menu=window_menu)

        # Create the help menu and its menu items
        help_menu = tkinter.Menu(menubar, name="help")
        menubar.add_cascade(label="Help", menu=help_menu)
        self.window.createcommand("tk::mac::ShowHelp", self._about)

        self.window.config(menu=menubar)
        self._update_menu_state()

    def _update_menu_state(self):
        state = tkinter.NORMAL if self.rfb else tkinter.DISABLED
        self.file_menu.entryconfigure("Close", state=state)
        self.file_menu.entryconfigure("Save Connection…", state=state)
        for menu in (self.conn_menu, self.view_menu):
            for index in range(menu.index(tkinter.END) + 1):
                menu.entryconfigure(index, state=state)

    def _rebuild_recent_menu(self):
        self.recent_menu.delete(0, tkinter.END)
        for name, address in prefs.load_prefs()["recent"].items():
            self.recent_menu.add_command(
                label=name, command=lambda x=address: self._connect(x)
            )
        if self.recent_menu.index(tkinter.END) is not None:
            self.recent_menu.add_separator()
        self.recent_menu.add_command(
            label="Clear Items", command=self._clear_recent
        )

    def _rebuild_saved_menu(self):
        self.saved_menu.delete(0, tkinter.END)
        saved = prefs.load_connections()
        for conn in saved:
            self.saved_menu.add_command(
                label=conn.name, command=lambda c=conn: self._connect_saved(c)
            )
        if saved:
            self.saved_menu.add_separator()
        self.saved_menu.add_command(
            label="Manage Connections…", command=self._show_connections
        )

    def _show_connections(self):
        if self.manager is not None and self.manager.winfo_exists():
            self.manager.deiconify()
            self.manager.lift()
            self.manager.focus_force()
            return
        self.manager = connections.ConnectionManager(
            self.window,
            on_connect=self._connect_saved,
            on_change=self._rebuild_saved_menu,
        )

    def _save_connection(self):
        if self.rfb is None:
            return
        current = prefs.find_connection(
            prefs.load_connections(), address=self.address
        )
        if current is None:
            current = prefs.Connection(
                name=self.rfb.display_name or self.address,
                address=self.address,
                username=self.username or "",
                scale=None if self.fit else self.scale,
                shared=self.shared is not False,
            )
            replacing = None
        else:
            replacing = current.name
        dialog = connections.ConnectionDialog(
            self.window,
            "Save Connection",
            connection=current,
            replacing=replacing,
        )
        if dialog.result:
            self._rebuild_saved_menu()
            if self.manager is not None and self.manager.winfo_exists():
                self.manager.refresh(dialog.result.name)

    def _add_to_recent(self, display_name, address):
        data = prefs.load_prefs()
        recent = {display_name or address: address}
        recent.update(
            (name, addr)
            for name, addr in data["recent"].items()
            if name != display_name and addr != address
        )
        data["recent"] = dict(list(recent.items())[:10])
        prefs.save_prefs(data)
        self._rebuild_recent_menu()

    def _clear_recent(self):
        data = prefs.load_prefs()
        data["recent"] = {}
        prefs.save_prefs(data)
        self._rebuild_recent_menu()

    def _about(self):
        messagebox.showinfo(
            title=f"About {APP_NAME}",
            message=f"{APP_NAME} {APP_VERSION}",
            detail="A window view into your systems.\n\n"
            "A pure Python RFB (VNC) client.",
        )

    def _show_preferences(self):
        pass

    # ------------------------------------------------------------------
    # Connecting

    def _open_connection(self):
        address = simpledialog.askstring(
            "Open", "Address (host, host:display or host:port):"
        )
        if address:
            self._connect(address)

    def _connect_saved(self, connection):
        self._connect(connection.address, connection)

    def _connect(self, address, connection=None):
        if connection is None:
            # Use saved settings when the address belongs to a connection
            connection = prefs.find_connection(
                prefs.load_connections(), address=address
            )
        if self.rfb:
            self._close_connection()

        try:
            hostname, port = rfb_address.parse_address(address)
        except ValueError as exc:
            messagebox.showerror(title="Invalid address", message=str(exc))
            return

        self.username = None
        if connection is not None:
            self.shared = connection.shared
            scale = connection.scale
            username = connection.username or getpass.getuser()
        else:
            self.shared = self.default_shared
            scale = self.default_scale
            username = getpass.getuser()
        self.fit = scale is None
        self.scale = 1.0 if scale is None else scaling.clamp_scale(scale)
        self.fit_var.set(self.fit)

        self.window.config(cursor="watch")
        try:
            rfb = self._authenticate(hostname, port, username)
        finally:
            self.window.config(cursor="")
        if rfb is None:
            return

        self.rfb = rfb
        self.address = address
        self._on_connected()

    def _authenticate(self, hostname, port, username):
        """Connect and authenticate, prompting for credentials.

        :returns: the connected client or None
        """
        while True:
            rfb = client.Client(self, shared=self.shared)
            try:
                sec_type = rfb.connect(hostname, port)
                password = None
                if sec_type == sec_types.SecTypes.VNC_AUTH:
                    password = simpledialog.askstring(
                        "Authentication",
                        f"Password for {hostname}:",
                        show="*",
                        parent=self.window,
                    )
                    if password is None:
                        rfb.close()
                        return None
                elif sec_type == sec_types.SecTypes.DIFFIE_HELLMAN_AUTH:
                    dialog = login.LoginDialog(
                        self.window,
                        title=f"Log in to {hostname}",
                        username=username,
                    )
                    if dialog.username is None:
                        rfb.close()
                        return None
                    username, password = dialog.username, dialog.password
                    self.username = username
                rfb.authenticate(username=username, password=password)
                return rfb
            except auth_exception.AuthException as exc:
                rfb.close()
                if not messagebox.askretrycancel(
                    title="Authentication failed", message=str(exc)
                ):
                    return None
            except (OSError, errors.RFBError) as exc:
                LOG.debug("Connection failed", exc_info=True)
                rfb.close()
                message = getattr(exc, "strerror", None) or str(exc)
                messagebox.showerror(
                    title="Unable to connect",
                    message=f"Unable to connect to {hostname}:{port}",
                    detail=message,
                )
                return None

    def _on_connected(self):
        rfb = self.rfb
        self.window.title(rfb.display_name or self.address)
        self._setup_display(rfb.fb_width, rfb.fb_height)

        # Bind key and mouse events
        canvas = self.canvas
        canvas.bind("<KeyPress>", self._on_key_down)
        canvas.bind("<KeyRelease>", self._on_key_up)
        canvas.bind("<Motion>", self._on_mouse_move)
        canvas.bind("<ButtonPress>", self._on_mouse_down)
        canvas.bind("<ButtonRelease>", self._on_mouse_up)
        canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        canvas.bind("<Shift-MouseWheel>", self._on_mouse_wheel)
        canvas.bind("<Leave>", self._on_leave)
        canvas.bind("<Configure>", self._on_canvas_configure)
        for sequence, func in self._zoom_bindings():
            canvas.bind(sequence, func)
        try:
            canvas.bind("<TouchpadScroll>", self._on_touchpad_scroll)
        except tkinter.TclError:
            pass  # Tk before 8.7
        self.window.bind("<FocusIn>", self._on_focus_in)
        self.window.bind("<FocusOut>", self._on_focus_out)
        canvas.focus_set()

        self._update_menu_state()
        self._add_to_recent(rfb.display_name, self.address)

    def _close_connection(self):
        rfb, self.rfb = self.rfb, None
        if rfb is not None:
            self._release_keys(rfb)
            rfb.close()

        for sequence in (
            "<KeyPress>",
            "<KeyRelease>",
            "<Motion>",
            "<ButtonPress>",
            "<ButtonRelease>",
            "<MouseWheel>",
            "<Shift-MouseWheel>",
            "<Leave>",
            "<Configure>",
        ):
            self.canvas.unbind(sequence)
        for sequence, _ in self._zoom_bindings():
            self.canvas.unbind(sequence)
        try:
            self.canvas.unbind("<TouchpadScroll>")
        except tkinter.TclError:
            pass
        self.window.unbind("<FocusIn>")
        self.window.unbind("<FocusOut>")

        self.canvas.delete(tkinter.ALL)
        self.canvas.config(cursor="")
        self.image_item = self.cursor_item = None
        self.photo = self.cursor_photo = None
        self.cursor_shape = None
        with self._dirty_lock:
            self._dirty_box = None

        self.window.title(APP_NAME)
        self._show_scrollbars(False)
        self._set_window_size(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self._update_menu_state()

    def _quit(self):
        if self.rfb:
            self._close_connection()
        self.window.after_cancel(self._poll_job)
        self.window.destroy()

    # ------------------------------------------------------------------
    # Client callbacks.  These run on the network thread so they only
    # queue work for the UI thread.

    def fb_update(self, x, y, width, height):
        with self._dirty_lock:
            box = self._dirty_box
            if box is None:
                self._dirty_box = (x, y, x + width, y + height)
            else:
                self._dirty_box = (
                    min(box[0], x),
                    min(box[1], y),
                    max(box[2], x + width),
                    max(box[3], y + height),
                )

    def fb_resize(self, width, height):
        self._events.put((self._setup_display, (width, height)))

    def cursor_update(self, hot_x, hot_y, width, height, rgba):
        self._events.put(
            (self._set_cursor, (hot_x, hot_y, width, height, rgba))
        )

    def desktop_name(self, name):
        self._events.put((self.window.title, (name,)))

    def bell(self):
        self._events.put((self.window.bell, ()))

    def server_cut_text(self, text):
        self._events.put((self._set_clipboard, (text,)))

    def disconnected(self, error):
        self._events.put((self._on_disconnected, (error,)))

    # ------------------------------------------------------------------
    # UI thread

    def _poll(self):
        try:
            while True:
                func, args = self._events.get_nowait()
                func(*args)
        except queue.Empty:
            pass
        except Exception:  # pylint: disable=broad-except
            LOG.exception("Error handling client event")
        self._render()
        self._poll_job = self.window.after(POLL_INTERVAL, self._poll)

    def _on_disconnected(self, error):
        if self.rfb is None or not self.rfb.closed:
            # Stale event from a connection that was already replaced
            return
        address = self.address
        self._close_connection()
        if error is not None:
            messagebox.showwarning(
                title="Disconnected",
                message=f"The connection to {address} was lost.",
                detail=getattr(error, "strerror", None) or str(error),
            )

    def _show_scrollbars(self, show):
        if show:
            self.hbar.grid(row=1, column=0, sticky=tkinter.EW)
            self.vbar.grid(row=0, column=1, sticky=tkinter.NS)
        else:
            self.hbar.grid_remove()
            self.vbar.grid_remove()

    def _set_window_size(self, width, height, resizable=False):
        """Size and centre the window.

        Unless ``resizable``, the window cannot grow beyond this size.
        """
        if resizable:
            self.window.minsize(160, 120)
            self.window.maxsize(
                self.window.winfo_screenwidth(),
                self.window.winfo_screenheight(),
            )
        else:
            self.window.minsize(
                min(width, DEFAULT_WIDTH), min(height, DEFAULT_HEIGHT)
            )
            self.window.maxsize(width, height)
        x = max(0, self.window.winfo_screenwidth() // 2 - width // 2)
        y = max(0, self.window.winfo_screenheight() // 2 - height // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")

    def _available_size(self):
        """Screen space for the window, leaving room for menus and dock."""
        return (
            self.window.winfo_screenwidth() - 40,
            self.window.winfo_screenheight() - 120,
        )

    def _setup_display(self, width, height):
        """The remote framebuffer size is known or has changed."""
        if self.rfb is None:
            return
        self.fb_size = (width, height)
        if self.fit:
            self.scale = scaling.fit_scale(
                width, height, *self._available_size()
            )
        self._apply_scale(resize_window=True)

    def _apply_scale(self, resize_window):
        """Rebuild the display at ``self.scale``."""
        width, height = self.fb_size
        out_w, out_h = scaling.scaled_size(width, height, self.scale)

        self.photo = tkinter.PhotoImage(width=out_w, height=out_h)
        if self.image_item is None:
            self.image_item = self.canvas.create_image(
                0, 0, anchor=tkinter.NW, image=self.photo
            )
            self.canvas.tag_lower(self.image_item)
        else:
            self.canvas.itemconfigure(self.image_item, image=self.photo)
        self.canvas.config(scrollregion=(0, 0, out_w, out_h))

        if resize_window:
            max_w, max_h = self._available_size()
            fits = out_w <= max_w and out_h <= max_h
            self._show_scrollbars(not fits)
            if self.fit:
                self._set_window_size(
                    min(out_w, max_w), min(out_h, max_h), resizable=True
                )
            elif fits:
                self._set_window_size(out_w, out_h)
            else:
                bar_size = int(self.vbar.cget("width")) + 4
                self._set_window_size(min(out_w, max_w), min(out_h, max_h))
                self.window.maxsize(out_w + bar_size, out_h + bar_size)

        if self.cursor_shape is not None:
            self._set_cursor(*self.cursor_shape)
        with self._dirty_lock:
            self._dirty_box = (0, 0, width, height)

    def _set_scale(self, scale, fit=False):
        if self.rfb is None:
            return
        self.fit = fit
        self.fit_var.set(fit)
        if fit:
            scale = scaling.fit_scale(*self.fb_size, *self._available_size())
        self.scale = scaling.clamp_scale(scale)
        self._apply_scale(resize_window=True)

    def _zoom_in(self, _event=None):
        self._set_scale(scaling.zoom_in(self.scale))
        return "break"

    def _zoom_out(self, _event=None):
        self._set_scale(scaling.zoom_out(self.scale))
        return "break"

    def _zoom_actual(self, _event=None):
        self._set_scale(1.0)
        return "break"

    def _zoom_fit(self, _event=None):
        self._set_scale(self.scale, fit=True)
        return "break"

    def _toggle_fit(self):
        if self.fit_var.get():
            self._zoom_fit()
        else:
            self._set_scale(self.scale)

    def _zoom_bindings(self):
        """Local zoom shortcuts.  These are not sent to the server."""
        mods = "Command-Control" if self.aqua else "Control-Alt"
        return [
            (f"<{mods}-Key-equal>", self._zoom_in),
            (f"<{mods}-Key-plus>", self._zoom_in),
            (f"<{mods}-Key-KP_Add>", self._zoom_in),
            (f"<{mods}-Key-minus>", self._zoom_out),
            (f"<{mods}-Key-KP_Subtract>", self._zoom_out),
            (f"<{mods}-Key-0>", self._zoom_actual),
            (f"<{mods}-Key-9>", self._zoom_fit),
        ]

    def _on_canvas_configure(self, _event):
        # In fit mode follow the window size, once resizing settles
        if not self.fit or self.rfb is None:
            return
        if self._fit_job is not None:
            self.window.after_cancel(self._fit_job)
        self._fit_job = self.window.after(150, self._refit_to_window)

    def _refit_to_window(self):
        self._fit_job = None
        if not self.fit or self.rfb is None:
            return
        scale = scaling.fit_scale(
            *self.fb_size,
            self.canvas.winfo_width(),
            self.canvas.winfo_height(),
            upscale=True,
        )
        if abs(scale - self.scale) > 0.002:
            self.scale = scale
            self._apply_scale(resize_window=False)

    def _render(self):
        with self._dirty_lock:
            box, self._dirty_box = self._dirty_box, None
        if box is None or self.rfb is None or self.photo is None:
            return

        fb = self.rfb.framebuffer
        # Never block the UI waiting for the network thread to finish
        # decoding a rectangle; try again on the next poll instead.
        if not fb.lock.acquire(blocking=False):
            self.fb_update(box[0], box[1], box[2] - box[0], box[3] - box[1])
            return
        try:
            if (fb.width, fb.height) != self.fb_size:
                # A resize is pending; _setup_display redraws everything
                return
            region = scaling.map_region(box, fb.width, fb.height, self.scale)
            if region is None:
                return
            src, resize_box, dest = region
            data = fb.get_rect(*src)
        finally:
            fb.lock.release()

        image = Image.frombuffer(
            "RGB", (src[2], src[3]), data, "raw", "BGRX", 0, 1
        )
        if resize_box != (0, 0, src[2], src[3]) or src[2:] != dest[2:]:
            image = image.resize(
                (dest[2], dest[3]),
                Image.Resampling.BILINEAR,
                box=resize_box,
            )
        tile = ImageTk.PhotoImage(image)
        self.photo.tk.call(self.photo, "copy", tile, "-to", dest[0], dest[1])

    def _set_cursor(self, hot_x, hot_y, width, height, rgba):
        if self.rfb is None:
            return
        self.cursor_shape = (hot_x, hot_y, width, height, rgba)
        try:
            self.canvas.config(cursor="none")
        except tkinter.TclError:
            self.canvas.config(cursor="dot")
        if width == 0 or height == 0:
            self.cursor_photo = None
            if self.cursor_item is not None:
                self.canvas.itemconfigure(self.cursor_item, state="hidden")
            return
        image = Image.frombytes("RGBA", (width, height), rgba)
        if self.scale != 1.0:
            image = image.resize(
                scaling.scaled_size(width, height, self.scale),
                Image.Resampling.LANCZOS,
            )
        self.cursor_hotspot = (hot_x * self.scale, hot_y * self.scale)
        self.cursor_photo = ImageTk.PhotoImage(image)
        if self.cursor_item is None:
            self.cursor_item = self.canvas.create_image(
                0, 0, anchor=tkinter.NW, image=self.cursor_photo
            )
        else:
            self.canvas.itemconfigure(
                self.cursor_item, image=self.cursor_photo
            )

    def _move_cursor(self, x, y):
        """Move the local cursor image to canvas coordinates x, y."""
        if self.cursor_item is None:
            return
        if self.cursor_photo is None:
            self.canvas.itemconfigure(self.cursor_item, state="hidden")
            return
        self.canvas.coords(
            self.cursor_item,
            x - self.cursor_hotspot[0],
            y - self.cursor_hotspot[1],
        )
        self.canvas.itemconfigure(self.cursor_item, state="normal")
        self.canvas.tag_raise(self.cursor_item)

    # ------------------------------------------------------------------
    # Clipboard

    def _set_clipboard(self, text):
        self.last_clipboard = text
        self.window.clipboard_clear()
        self.window.clipboard_append(text)

    def _send_clipboard(self, force=True):
        if self.rfb is None:
            return
        try:
            text = self.window.clipboard_get()
        except tkinter.TclError:
            return
        if force or text != self.last_clipboard:
            self.last_clipboard = text
            self.rfb.client_cut_text(text)

    def _on_focus_in(self, _event):
        self._send_clipboard(force=False)

    def _on_focus_out(self, _event):
        if self.rfb:
            self._release_keys(self.rfb)

    # ------------------------------------------------------------------
    # Keyboard

    def _on_key_down(self, event):
        keysym = key_event.keysym_for(
            event.keysym, event.keysym_num, event.char
        )
        if keysym is None:
            LOG.debug("Unmapped key: %s", event)
            return "break"
        self.pressed_keys.add(keysym)
        self.rfb.key_down(keysym)
        return "break"

    def _on_key_up(self, event):
        keysym = key_event.keysym_for(
            event.keysym, event.keysym_num, event.char
        )
        if keysym is None:
            return "break"
        self.pressed_keys.discard(keysym)
        self.rfb.key_up(keysym)
        return "break"

    def _release_keys(self, rfb):
        """Release held keys so they do not stick on the server."""
        for keysym in self.pressed_keys:
            rfb.key_up(keysym)
        self.pressed_keys.clear()

    def _send_ctrl_alt_del(self):
        if self.rfb is None:
            return
        keys = ("Control_L", "Alt_L", "Delete")
        for key in keys:
            self.rfb.key_down(key)
        for key in reversed(keys):
            self.rfb.key_up(key)

    def _refresh(self):
        if self.rfb:
            self.rfb.request_update(incremental=False)

    # ------------------------------------------------------------------
    # Mouse

    def _fb_coords(self, event):
        """Map an event position to framebuffer coordinates."""
        width, height = self.fb_size
        out_w, out_h = scaling.scaled_size(width, height, self.scale)
        x = int(self.canvas.canvasx(event.x) * width / out_w)
        y = int(self.canvas.canvasy(event.y) * height / out_h)
        x = max(0, min(x, width - 1))
        y = max(0, min(y, height - 1))
        return x, y

    def _button(self, num):
        if self.swap_buttons and num in (2, 3):
            return 5 - num
        return num

    def _on_mouse_move(self, event):
        self._move_cursor(
            self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        )
        x, y = self._fb_coords(event)
        self.rfb.mouse_move(x, y)

    def _on_mouse_down(self, event):
        self.canvas.focus_set()
        x, y = self._fb_coords(event)
        self.rfb.mouse_down(self._button(event.num), x, y)

    def _on_mouse_up(self, event):
        x, y = self._fb_coords(event)
        self.rfb.mouse_up(self._button(event.num), x, y)

    def _on_leave(self, _event):
        if self.cursor_item is not None:
            self.canvas.itemconfigure(self.cursor_item, state="hidden")

    def _on_mouse_wheel(self, event):
        if not event.delta:
            return
        # Windows and Tk 8.7+ report multiples of 120 per click, older
        # macOS Tk reports small integers.
        delta = abs(event.delta)
        clicks = delta // 120 if delta >= 120 else min(delta, 10)
        horizontal = event.state & 0x1  # Shift
        if horizontal:
            button = (
                pointer_event.WHEEL_LEFT
                if event.delta > 0
                else pointer_event.WHEEL_RIGHT
            )
        else:
            button = (
                pointer_event.WHEEL_UP
                if event.delta > 0
                else pointer_event.WHEEL_DOWN
            )
        x, y = self._fb_coords(event)
        self.rfb.scroll(button, x, y, max(1, clicks))

    def _on_touchpad_scroll(self, event):
        try:
            dx, dy = (
                int(v)
                for v in self.window.tk.splitlist(
                    self.window.tk.call("tk::PreciseScrollDeltas", event.delta)
                )
            )
        except (tkinter.TclError, ValueError):
            return
        x, y = self._fb_coords(event)
        acc = self.touchpad_scroll
        acc[0] += dx
        acc[1] += dy
        for axis, positive, negative in (
            (1, pointer_event.WHEEL_UP, pointer_event.WHEEL_DOWN),
            (0, pointer_event.WHEEL_LEFT, pointer_event.WHEEL_RIGHT),
        ):
            clicks = int(acc[axis] / TOUCHPAD_SCROLL_STEP)
            if clicks:
                acc[axis] -= clicks * TOUCHPAD_SCROLL_STEP
                button = positive if clicks > 0 else negative
                self.rfb.scroll(button, x, y, abs(clicks))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="mado", description="A pure Python RFB (VNC) client"
    )
    parser.add_argument(
        "address",
        nargs="?",
        help="server to connect to (host, host:display or host:port)",
    )
    parser.add_argument(
        "--debug", action="store_true", help="enable debug logging"
    )
    share = parser.add_mutually_exclusive_group()
    share.add_argument(
        "--shared",
        dest="shared",
        action="store_const",
        const=True,
        help="ask to share the desktop with other viewers",
    )
    share.add_argument(
        "--exclusive",
        dest="shared",
        action="store_const",
        const=False,
        help="ask the server to disconnect other viewers",
    )
    parser.add_argument(
        "--scale",
        type=float,
        metavar="FACTOR",
        help="fixed zoom factor such as 0.5 (default: zoom to fit)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.WARNING,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    App(args.address, shared=args.shared, scale=args.scale).run()
