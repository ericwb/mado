# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""The menu bar of the main window."""
import tkinter

from mado import logbuffer
from mado import url_handler
from mado.ui import import_export
from mado.ui import keyboard
from mado.ui import links


def build_menu_bar(app, app_name):
    """Create the menus of an :class:`mado.ui.app.App` and attach them.

    Sets ``app.file_menu``, ``recent_menu``, ``saved_menu``, ``conn_menu``,
    ``view_menu``, ``fit_var``, ``resize_var``, ``debug_var``,
    ``vnc_links_var`` and ``map_command_var``.
    """
    app.window.option_add("*tearOff", False)
    app.window.createcommand("tk::mac::ShowPreferences", app._show_preferences)

    menubar = tkinter.Menu(app.window)
    app_menu = tkinter.Menu(menubar, name="apple")
    menubar.add_cascade(menu=app_menu)
    app_menu.add_command(label=f"About {app_name}", command=app._about)
    app_menu.add_separator()
    app.vnc_links_var = tkinter.BooleanVar(value=False)
    if url_handler.can_choose():
        # Only the app bundle can open links; macOS has no setting for it
        app_menu.add_checkbutton(
            label="Open vnc:// Links in Mado",
            variable=app.vnc_links_var,
            command=lambda: links.set_vnc_links(app, app.vnc_links_var.get()),
        )
        app_menu.configure(
            postcommand=lambda: app.vnc_links_var.set(url_handler.is_default())
        )
        app.vnc_links_var.set(url_handler.is_default())
        app_menu.add_separator()

    # Create the file menu and its menu items
    app.file_menu = tkinter.Menu(menubar)
    menubar.add_cascade(label="File", menu=app.file_menu)
    app.file_menu.add_command(label="Open...", command=app._open_connection)
    app.recent_menu = tkinter.Menu(app.file_menu)
    app.file_menu.add_cascade(menu=app.recent_menu, label="Open Recent")
    app._rebuild_recent_menu()
    app.file_menu.add_separator()
    app.file_menu.add_command(
        label="Find Servers on Network…", command=app._show_finder
    )
    app.saved_menu = tkinter.Menu(app.file_menu)
    app.file_menu.add_cascade(menu=app.saved_menu, label="Saved Connections")
    app._rebuild_saved_menu()
    app.file_menu.add_command(
        label="Save Connection…", command=app._save_connection
    )
    app.file_menu.add_command(
        label="Import Connections…", command=lambda: _import(app)
    )
    app.file_menu.add_command(
        label="Export Connections…",
        command=lambda: import_export.export_connections(app.window),
    )
    app.file_menu.add_separator()
    app.file_menu.add_command(label="Close", command=app._close_connection)

    # Connection menu
    app.conn_menu = tkinter.Menu(menubar)
    menubar.add_cascade(label="Connection", menu=app.conn_menu)
    send_menu = tkinter.Menu(app.conn_menu)
    app.conn_menu.add_cascade(menu=send_menu, label="Send Keys")
    for label, keys in keyboard.SHORTCUTS:
        send_menu.add_command(
            label=label, command=lambda k=keys: app._send_keys(k)
        )
    function_menu = tkinter.Menu(send_menu)
    send_menu.add_cascade(menu=function_menu, label="Ctrl-Alt-F1…F12")
    for label, keys in keyboard.FUNCTION_KEYS:
        function_menu.add_command(
            label=label, command=lambda k=keys: app._send_keys(k)
        )
    app.map_command_var = tkinter.BooleanVar(value=False)
    app.conn_menu.add_checkbutton(
        label="Map Command to Control",
        variable=app.map_command_var,
        command=lambda: app._set_map_command(app.map_command_var.get()),
    )
    app.conn_menu.add_separator()
    app.conn_menu.add_command(
        label="Send Clipboard", command=app._send_clipboard
    )
    app.conn_menu.add_command(label="Refresh Screen", command=app._refresh)

    # View menu
    app.fit_var = tkinter.BooleanVar(value=app.fit)
    app.view_menu = tkinter.Menu(menubar)
    menubar.add_cascade(label="View", menu=app.view_menu)
    accel = "Command-Control-" if app.aqua else "Ctrl+Alt+"
    app.view_menu.add_checkbutton(
        label="Zoom to Fit",
        variable=app.fit_var,
        command=app._toggle_fit,
        accelerator=f"{accel}9",
    )
    app.view_menu.add_command(
        label="Zoom In", command=app._zoom_in, accelerator=f"{accel}="
    )
    app.view_menu.add_command(
        label="Zoom Out", command=app._zoom_out, accelerator=f"{accel}-"
    )
    app.view_menu.add_command(
        label="Actual Size",
        command=app._zoom_actual,
        accelerator=f"{accel}0",
    )
    app.view_menu.add_separator()
    app.resize_var = tkinter.BooleanVar(value=False)
    app.view_menu.add_checkbutton(
        label="Resize Remote to Fit Window",
        variable=app.resize_var,
        command=app._toggle_resize_remote,
    )

    # Create the window menu and its menu items
    window_menu = tkinter.Menu(menubar, name="window")
    menubar.add_cascade(label="Window", menu=window_menu)

    # Create the help menu and its menu items
    help_menu = tkinter.Menu(menubar, name="help")
    menubar.add_cascade(label="Help", menu=help_menu)
    app.window.createcommand("tk::mac::ShowHelp", app._about)
    help_menu.add_command(label="Show Log", command=app._show_log)
    app.debug_var = tkinter.BooleanVar(value=logbuffer.debug_enabled())
    help_menu.add_checkbutton(
        label="Debug Logging",
        variable=app.debug_var,
        command=lambda: logbuffer.set_debug(app.debug_var.get()),
    )

    app.window.config(menu=menubar)
    app._update_menu_state()


def _import(app):
    if import_export.import_connections(app.window):
        app.panel.refresh(app.panel.selected_name())
        app._rebuild_saved_menu()
