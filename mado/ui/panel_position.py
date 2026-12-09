# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Centre macOS open and save panels over the window that opened them.

Tk shows its file dialogs either as a sheet, which on macOS opens
truncated and then grows, or as a free-standing panel that AppKit places
near the top of the screen.  Tk cannot position the panel, and nothing in
Tk runs while it is open, so this listens for AppKit's
NSWindowDidBecomeKeyNotification, which arrives as the panel opens, and
moves the panel there.

Everything here is best effort: if it fails the dialog still works.
"""
import contextlib
import ctypes.util
import logging
import sys

LOG = logging.getLogger(__name__)

_NOTIFICATION = b"NSWindowDidBecomeKeyNotification"


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _Rect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("width", ctypes.c_double),
        ("height", ctypes.c_double),
    ]


def centered_origin(target, size, visible):
    """Where to put a panel to centre it over a window.

    All in AppKit screen coordinates (origin at the bottom left).

    :param target: (x, y, width, height) of the window to centre over
    :param size: (width, height) of the panel
    :param visible: (x, y, width, height) of the usable screen area
    :returns: the panel's (x, y), kept on the screen where possible
    """
    x = target[0] + (target[2] - size[0]) / 2
    y = target[1] + (target[3] - size[1]) / 2
    # Keep it on the screen.  If it is too big for the screen, the second
    # step keeps its top (the title bar) and left edge visible.
    x = max(min(x, visible[0] + visible[2] - size[0]), visible[0])
    y = min(max(y, visible[1]), visible[1] + visible[3] - size[1])
    return round(x), round(y)


class _AppKit:
    """The few Objective-C calls needed, through ctypes."""

    def __init__(self):
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
        void_p, char_p = ctypes.c_void_p, ctypes.c_char_p
        for name, restype, argtypes in (
            ("objc_getClass", void_p, [char_p]),
            ("sel_registerName", void_p, [char_p]),
            (
                "objc_allocateClassPair",
                void_p,
                [void_p, char_p, ctypes.c_size_t],
            ),
            (
                "class_addMethod",
                ctypes.c_bool,
                [void_p, void_p, void_p, char_p],
            ),
            ("objc_registerClassPair", None, [void_p]),
        ):
            function = getattr(objc, name)
            function.restype, function.argtypes = restype, argtypes
        self.objc = objc
        self._senders = {}
        # The observer and the callback it calls must outlive every dialog
        self._callback = ctypes.CFUNCTYPE(None, void_p, void_p, void_p)(
            self._did_become_key
        )
        self._observer = self._make_observer()
        self._notification = self.send(
            "NSString", "stringWithUTF8String:", _NOTIFICATION, args=[char_p]
        )
        self.target = None
        self._placed = set()

    # Messaging ---------------------------------------------------------

    def cls(self, name):
        return self.objc.objc_getClass(name.encode())

    def sel(self, name):
        return self.objc.sel_registerName(name.encode())

    def send(
        self, receiver, selector, *values, restype=ctypes.c_void_p, args=()
    ):
        key = (restype, tuple(args))
        if key not in self._senders:
            self._senders[key] = ctypes.CFUNCTYPE(
                restype, ctypes.c_void_p, ctypes.c_void_p, *args
            )(("objc_msgSend", self.objc))
        if isinstance(receiver, str):
            receiver = self.cls(receiver)
        return self._senders[key](receiver, self.sel(selector), *values)

    def frame(self, window):
        return self.send(window, "frame", restype=_Rect)

    # The observer ------------------------------------------------------

    def _make_observer(self):
        name = b"MadoPanelPositioner"
        cls = self.objc.objc_getClass(name)
        if not cls:
            cls = self.objc.objc_allocateClassPair(
                self.cls("NSObject"), name, 0
            )
            self.objc.class_addMethod(
                cls,
                self.sel("windowDidBecomeKey:"),
                ctypes.cast(self._callback, ctypes.c_void_p),
                b"v@:@",
            )
            self.objc.objc_registerClassPair(cls)
        return self.send(self.send(cls, "alloc"), "init")

    def _center(self):
        return self.send("NSNotificationCenter", "defaultCenter")

    def start(self):
        """Centre the next panels over the current key window."""
        app = self.send("NSApplication", "sharedApplication")
        window = self.send(app, "keyWindow") or self.send(app, "mainWindow")
        if not window:
            return False
        screen = self.send(window, "screen") or self.send(
            "NSScreen", "mainScreen"
        )
        frame = self.frame(window)
        visible = self.send(screen, "visibleFrame", restype=_Rect)
        self.target = (
            (frame.x, frame.y, frame.width, frame.height),
            (visible.x, visible.y, visible.width, visible.height),
        )
        self._placed.clear()
        void_p = ctypes.c_void_p
        self.send(
            self._center(),
            "addObserver:selector:name:object:",
            self._observer,
            self.sel("windowDidBecomeKey:"),
            self._notification,
            None,
            restype=None,
            args=[void_p, void_p, void_p, void_p],
        )
        return True

    def stop(self):
        self.send(
            self._center(),
            "removeObserver:",
            self._observer,
            restype=None,
            args=[ctypes.c_void_p],
        )
        self.target = None

    def _did_become_key(self, _self, _cmd, notification):
        # Called by AppKit, while the panel is open
        try:
            window = self.send(notification, "object")
            if self.target is None or window in self._placed:
                return
            is_panel = self.send(
                window,
                "isKindOfClass:",
                self.cls("NSSavePanel"),  # NSOpenPanel is a subclass
                restype=ctypes.c_bool,
                args=[ctypes.c_void_p],
            )
            if not is_panel:
                return
            self._placed.add(window)
            frame = self.frame(window)
            target, visible = self.target
            x, y = centered_origin(
                target, (frame.width, frame.height), visible
            )
            self.send(
                window,
                "setFrameOrigin:",
                _Point(x, y),
                restype=None,
                args=[_Point],
            )
        except Exception:  # pylint: disable=broad-except
            # Never let an error escape into AppKit
            LOG.debug("Could not position the panel", exc_info=True)


_appkit = None


def _get_appkit():
    global _appkit  # pylint: disable=global-statement
    if _appkit is None:
        _appkit = _AppKit()
    return _appkit


@contextlib.contextmanager
def centered(widget):
    """Centre file panels opened in this block over the active window.

    :param widget: any Tk widget, to check the windowing system
    """
    appkit = None
    if sys.platform == "darwin":
        try:
            if widget.tk.call("tk", "windowingsystem") == "aqua":
                appkit = _get_appkit()
                if not appkit.start():
                    appkit = None
        except Exception:  # pylint: disable=broad-except
            LOG.debug("Cannot position file panels", exc_info=True)
            appkit = None
    try:
        yield
    finally:
        if appkit is not None:
            try:
                appkit.stop()
            except Exception:  # pylint: disable=broad-except
                LOG.debug("Could not stop positioning panels", exc_info=True)
