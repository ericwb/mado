# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mado's icon in the Dock and window title bars when run from source.

The built app gets its icon from its bundle (icons/mado.icns).  Run as
``python main.py``, macOS would show Python's icon instead, so the window
is given icons/mado.png, which Tk on macOS also uses for the Dock.
"""
import logging
import os
import sys
import tkinter

LOG = logging.getLogger(__name__)

ICON = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "icons",
    "mado.png",
)


def set_app_icon(window, path=ICON):
    """Give the app Mado's icon, unless the app bundle already does.

    :returns: the image, which must be kept, or None
    """
    if getattr(sys, "frozen", None) == "macosx_app":
        return None
    if not os.path.exists(path):
        return None  # e.g. installed without the source tree
    try:
        image = tkinter.PhotoImage(master=window, file=path)
        window.iconphoto(True, image)
    except tkinter.TclError:
        LOG.debug("Could not set the app icon", exc_info=True)
        return None
    return image
