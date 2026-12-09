# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opening vnc:// links, and choosing whether Mado opens them."""
import dataclasses
import logging
from tkinter import messagebox

from mado import url_handler
from mado.rfb import address as rfb_address
from mado.ui import prefs

LOG = logging.getLogger(__name__)


def open_url(app, url):
    """Connect to the server in a vnc:// URL.

    Called for ``open vnc://…``, clicked links and Finder's Connect to
    Server (through ``::tk::mac::LaunchURL``) and for URLs given on the
    command line.  A saved connection for the same server supplies its
    settings; a username in the URL takes precedence over the saved one.
    """
    try:
        address, username = rfb_address.parse_vnc_url(url)
    except ValueError as exc:
        messagebox.showerror(title="Unable to open the link", message=str(exc))
        return
    # Never log the URL itself: it may hold a password
    LOG.info("Opening a vnc:// link to %s", address)
    app.window.deiconify()
    app.window.lift()
    app.window.focus_force()

    if app.rfb is not None:
        current = app.address
    elif app.attempt is not None:
        current = app.attempt.address
    else:
        current = None
    if current is not None:
        if app.rfb is not None and rfb_address.same_server(current, address):
            return  # already connected there
        if not messagebox.askyesno(
            title="Open link",
            message=f"Disconnect from {current} and connect to {address}?",
        ):
            return

    connection = prefs.find_connection(
        prefs.load_connections(), address=address
    )
    if connection is not None and username:
        connection = dataclasses.replace(connection, username=username)
    app.connect_to(address, connection, username=username)


def set_vnc_links(app, use_mado):
    """Make Mado, or Screen Sharing, open vnc:// links."""
    target = url_handler.BUNDLE_ID if use_mado else url_handler.SCREEN_SHARING
    if url_handler.set_default(target):
        # Launch Services records the change in the background, so reading
        # it back straight away can still give the old handler
        app.vnc_links_var.set(use_mado)
        return
    messagebox.showerror(
        title="Unable to change which app opens vnc:// links",
        message="macOS did not accept the change.",
        detail="See Help > Show Log for details.",
    )
    app.vnc_links_var.set(url_handler.is_default())
