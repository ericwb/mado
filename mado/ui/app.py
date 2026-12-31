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
from mado import logbuffer
from mado.rfb import address as rfb_address
from mado.rfb import callback
from mado.rfb import key_event
from mado.rfb import pointer_event
from mado.ui import app_icon
from mado.ui import connecting
from mado.ui import connections
from mado.ui import finder
from mado.ui import keyboard
from mado.ui import links
from mado.ui import log_window
from mado.ui import menus
from mado.ui import prefs
from mado.ui import remote_resize
from mado.ui import scaling
from mado.ui import waking


LOG = logging.getLogger(__name__)

APP_NAME = "Mado"
APP_VERSION = mado.__version__
DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
# Size of the main window while it shows the list of connections
PANEL_SIZE = (780, 380)
PANEL_MIN_SIZE = (440, 260)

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
        self.panel = None
        self.finder = None
        # The connection being made, if any
        self.attempt = None
        self.fb_size = (0, 0)
        self.cursor_shape = None
        self._fit_job = None
        self.address = None
        self.remote_resize = remote_resize.RemoteResize(self)
        self.log_window = None

        # Work handed over from the network thread
        self._events = queue.SimpleQueue()
        self._dirty_lock = threading.Lock()
        self._dirty_box = None

        self.photo = None
        self.image_item = None
        self.cursor_photo = None
        self.cursor_item = None
        self.cursor_hotspot = (0, 0)
        self.keyboard = keyboard.Keyboard()
        # The saved connection's Command key setting
        self.command_key = keyboard.AUTOMATIC
        self.last_clipboard = None
        self.touchpad_scroll = [0, 0]

        # Create the main window
        self.window = tkinter.Tk()
        self.window.title(APP_NAME)
        self.icon = app_icon.set_app_icon(self.window)
        self.window.protocol("WM_DELETE_WINDOW", self._quit)
        self.window.createcommand("tk::mac::Quit", self._quit)
        # vnc:// links opened by macOS
        self.window.createcommand(
            "::tk::mac::LaunchURL", lambda url: links.open_url(self, url)
        )

        aqua = self.window.tk.call("tk", "windowingsystem") == "aqua"
        self.aqua = aqua
        # Tk before 8.7 on macOS reports the right button as button 2 and
        # the middle button as 3.  RFB uses 2 for middle and 3 for right.
        self.swap_buttons = aqua and tkinter.TkVersion < 8.7

        # The remote screen, shown while connected
        self.frame = tkinter.Frame(self.window)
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

        # The saved connections, shown whenever not connected
        self.panel = connections.ConnectionsPanel(
            self.window,
            on_connect=self._connect_saved,
            on_change=self._rebuild_saved_menu,
            on_find=self._show_finder,
        )

        self.add_menu_bar()
        self._show_panel()

        self._poll_job = self.window.after(POLL_INTERVAL, self._poll)
        if address and rfb_address.is_vnc_url(address):
            self.window.after_idle(lambda: links.open_url(self, address))
        elif address:
            saved = prefs.find_connection(
                prefs.load_connections(), name=address
            )
            if saved is not None:
                self.window.after_idle(lambda: self._connect_saved(saved))
            else:
                self.window.after_idle(lambda: self._connect(address))

    def run(self):
        self.window.mainloop()

    # ------------------------------------------------------------------
    # Menus

    def add_menu_bar(self):
        menus.build_menu_bar(self, APP_NAME)

    def _update_menu_state(self):
        state = tkinter.NORMAL if self.rfb else tkinter.DISABLED
        self.file_menu.entryconfigure("Close", state=state)
        self.file_menu.entryconfigure("Save Connection…", state=state)
        for menu in (self.conn_menu, self.view_menu):
            for index in range(menu.index(tkinter.END) + 1):
                if menu.type(index) != "separator":
                    menu.entryconfigure(index, state=state)
        # Only offered when the server can resize its desktop
        resize = self.remote_resize
        self.resize_var.set(resize.active)
        self.view_menu.entryconfigure(
            "Resize Remote to Fit Window",
            state=tkinter.NORMAL if resize.available else tkinter.DISABLED,
        )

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
        if not saved:
            self.saved_menu.add_command(label="None", state=tkinter.DISABLED)

    def _show_finder(self):
        if self.finder is not None and self.finder.winfo_exists():
            self.finder.deiconify()
            self.finder.lift()
            self.finder.focus_force()
            return
        self.finder = finder.FindServersWindow(
            self.window,
            on_connect=self._connect,
            on_saved=self._on_found_saved,
        )

    def _on_found_saved(self, connection):
        self._rebuild_saved_menu()
        self.panel.refresh(connection.name)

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
                resize_remote=self.remote_resize.wanted,
                command_key=keyboard.setting_for(
                    self.keyboard.map_command, self.rfb.server_version
                ),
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
            self.panel.refresh(dialog.result.name)

    def _add_to_recent(self, display_name, address):
        data = prefs.load_prefs()
        recent = {display_name or address: address}
        recent.update(
            (name, addr)
            for name, addr in data["recent"].items()
            if name != display_name and addr != address
        )
        data["recent"] = dict(list(recent.items())[:10])
        self._save_recent(data)

    def _clear_recent(self):
        data = prefs.load_prefs()
        data["recent"] = {}
        self._save_recent(data)

    def _save_recent(self, data):
        try:
            prefs.save_prefs(data)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                parent=self.window,
                title="Cannot save recent connections",
                message=str(exc),
            )
            return
        self._rebuild_recent_menu()

    def _about(self):
        messagebox.showinfo(
            title=f"About {APP_NAME}",
            message=f"{APP_NAME} {APP_VERSION}",
            detail="A window view into your systems.\n\n"
            "A pure Python RFB (VNC) client.",
        )

    def _show_log(self):
        if self.log_window is None or self.log_window.closed:
            self.log_window = log_window.LogWindow(
                self.window, self.debug_var, APP_NAME
            )
        self.log_window.show()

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

    def connect_to(self, address, connection=None, username=None):
        """Connect, with a saved connection's settings if given.

        :param username: overrides the connection's username
        """
        self._connect(address, connection, username)

    def _connect(self, address, connection=None, username=None):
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
            self.remote_resize.reset(connection.resize_remote)
            self.command_key = connection.command_key
            username = username or connection.username or getpass.getuser()
        else:
            self.shared = self.default_shared
            scale = self.default_scale
            self.remote_resize.reset(False)
            self.command_key = keyboard.AUTOMATIC
            username = username or getpass.getuser()
        self.fit = scale is None
        self.scale = 1.0 if scale is None else scaling.clamp_scale(scale)
        self.fit_var.set(self.fit)

        self._cancel_attempt()
        self.attempt = connecting.ConnectionAttempt(
            self, address, hostname, port, username, connection
        )
        self.attempt.start()

    def _cancel_attempt(self):
        """Abandon the connection being made, if any."""
        if self.attempt is not None:
            self.attempt.cancel()

    def _attempt_finished(self, attempt, rfb):
        """Called by the attempt once it has connected, failed or stopped.

        :param rfb: the connected client, or None
        """
        if self.attempt is attempt:
            self.attempt = None
        if rfb is not None:
            self.rfb = rfb
            self.address = attempt.address
            self._on_connected()
            waking.learn_mac(self.window, attempt.connection, attempt.hostname)

    def _show_panel(self):
        """Show the list of connections in the main window."""
        self.frame.pack_forget()
        self.window.title(APP_NAME)
        self.panel.refresh(self.panel.selected_name())
        self.panel.pack(expand=True, fill=tkinter.BOTH)
        self.panel.start_monitoring()
        self.window.minsize(*PANEL_MIN_SIZE)
        self.window.maxsize(
            self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        )
        width, height = PANEL_SIZE
        x = max(0, self.window.winfo_screenwidth() // 2 - width // 2)
        y = max(0, self.window.winfo_screenheight() // 2 - height // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.panel.tree.focus_set()

    def _show_screen(self):
        """Show the remote screen in the main window."""
        self.panel.stop_monitoring()
        self.panel.pack_forget()
        self.frame.pack(expand=True, fill=tkinter.BOTH)

    def _on_connected(self):
        rfb = self.rfb
        self._set_map_command(
            keyboard.maps_command(self.command_key, rfb.server_version)
        )
        self._show_screen()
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
        self.remote_resize.reset(False)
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

        self._show_scrollbars(False)
        self._update_menu_state()
        self._show_panel()

    def _quit(self):
        self._cancel_attempt()
        if self.rfb:
            self._close_connection()
        self.window.after_cancel(self._poll_job)
        self.panel.stop_monitoring()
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

    def desktop_resize_refused(self, status):
        self._events.put((self._on_resize_refused, (status,)))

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
        self._update_menu_state()
        if self.remote_resize.active:
            # Shown 1:1 in a freely resizable window that the remote
            # desktop follows; the window is left as it is
            self.fit = False
            self.fit_var.set(False)
            self.scale = 1.0
            # A new session starts with the window sized to the remote
            # desktop (as far as the screen allows); after that the
            # remote follows the window
            self._apply_scale(resize_window=self.photo is None)
            self._show_scrollbars(False)
            self.window.minsize(160, 120)
            self.window.maxsize(*self._available_size())
            # Wait for the window to settle before comparing sizes
            self.remote_resize.window_resized()
            return
        if self.fit:
            self.scale = scaling.fit_scale(
                width, height, *self._available_size()
            )
        self._apply_scale(resize_window=True)

    def _toggle_resize_remote(self):
        self.remote_resize.reset(self.resize_var.get())
        if self.remote_resize.wanted:
            self._setup_display(*self.fb_size)
        else:
            self._set_scale(self.scale, fit=True)

    def _on_resize_refused(self, status):
        message = self.remote_resize.refused(status)
        if message is None or self.rfb is None:
            return
        self._set_scale(self.scale, fit=True)
        messagebox.showinfo(
            title="Cannot resize the remote desktop",
            message=message,
            detail="Mado will scale the remote screen to fit the window.",
        )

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
        # Choosing a zoom means scaling rather than resizing the remote
        self.remote_resize.reset(False)
        self._update_menu_state()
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
        if self.remote_resize.active:
            self.remote_resize.window_resized()
            return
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
        self.keyboard.press(self.rfb, keysym)
        return "break"

    def _on_key_up(self, event):
        keysym = key_event.keysym_for(
            event.keysym, event.keysym_num, event.char
        )
        if keysym is None:
            return "break"
        self.keyboard.release(self.rfb, keysym)
        return "break"

    def _release_keys(self, rfb):
        """Release held keys so they do not stick on the server."""
        self.keyboard.release_all(rfb)

    def _set_map_command(self, enabled):
        """Send the Command key as Control (True) or as Command."""
        self.keyboard.set_map_command(self.rfb, enabled)
        self.map_command_var.set(enabled)

    def _send_keys(self, keys):
        if self.rfb is not None:
            keyboard.send_shortcut(self.rfb, keys)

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
        help="server to connect to: host, host:display, host:port, "
        "a vnc:// URL or the name of a saved connection",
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
    logbuffer.setup(debug=args.debug)
    App(args.address, shared=args.shared, scale=args.scale).run()
