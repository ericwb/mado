# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which app opens vnc:// links, via macOS Launch Services.

macOS has no settings screen for this, so Mado offers a menu item.  It
changes the default only when the user asks.
"""
import ctypes.util
import logging
import sys

LOG = logging.getLogger(__name__)

SCHEME = "vnc"
BUNDLE_ID = "com.github.mado"
SCREEN_SHARING = "com.apple.ScreenSharing"

_UTF8 = 0x08000100  # kCFStringEncodingUTF8


class _LaunchServices:
    def __init__(self):
        cf = ctypes.cdll.LoadLibrary(
            ctypes.util.find_library("CoreFoundation")
        )
        ls = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreServices"))
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_long,
            ctypes.c_uint32,
        ]
        cf.CFRelease.restype = None
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        ls.LSCopyDefaultHandlerForURLScheme.restype = ctypes.c_void_p
        ls.LSCopyDefaultHandlerForURLScheme.argtypes = [ctypes.c_void_p]
        ls.LSSetDefaultHandlerForURLScheme.restype = ctypes.c_int32
        ls.LSSetDefaultHandlerForURLScheme.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        self.cf, self.ls = cf, ls

    def _string(self, text):
        ref = self.cf.CFStringCreateWithCString(
            None, text.encode("utf-8"), _UTF8
        )
        if not ref:
            raise OSError(f"Could not create a CFString for {text!r}")
        return ref

    def default_handler(self, scheme):
        scheme_ref = self._string(scheme)
        try:
            ref = self.ls.LSCopyDefaultHandlerForURLScheme(scheme_ref)
        finally:
            self.cf.CFRelease(scheme_ref)
        if not ref:
            return None
        try:
            buf = ctypes.create_string_buffer(1024)
            if not self.cf.CFStringGetCString(ref, buf, len(buf), _UTF8):
                return None
            return buf.value.decode("utf-8")
        finally:
            self.cf.CFRelease(ref)

    def set_default_handler(self, scheme, bundle_id):
        scheme_ref = self._string(scheme)
        bundle_ref = self._string(bundle_id)
        try:
            return self.ls.LSSetDefaultHandlerForURLScheme(
                scheme_ref, bundle_ref
            )
        finally:
            self.cf.CFRelease(bundle_ref)
            self.cf.CFRelease(scheme_ref)


_ls = None


def _services():
    global _ls  # pylint: disable=global-statement
    if _ls is None:
        _ls = _LaunchServices()
    return _ls


def can_choose():
    """Whether this copy of Mado can be made the vnc:// handler.

    Only the app bundle is registered with Launch Services; running from
    source, macOS would have nothing to open.
    """
    return sys.platform == "darwin" and getattr(sys, "frozen", None) == (
        "macosx_app"
    )


def default_handler(scheme=SCHEME):
    """The bundle id of the app that opens the scheme's links, or None."""
    try:
        return _services().default_handler(scheme)
    except (OSError, AttributeError, TypeError):
        LOG.debug("Could not read the %s:// handler", scheme, exc_info=True)
        return None


def is_default(scheme=SCHEME):
    handler = default_handler(scheme)
    return handler is not None and handler.casefold() == BUNDLE_ID.casefold()


def set_default(bundle_id, scheme=SCHEME):
    """Make an app open the scheme's links.

    :returns: True if it worked
    """
    try:
        status = _services().set_default_handler(scheme, bundle_id)
    except (OSError, AttributeError, TypeError):
        LOG.warning("Could not set the %s:// handler", scheme, exc_info=True)
        return False
    if status != 0:
        LOG.warning(
            "Could not make %s open %s:// links (error %d)",
            bundle_id,
            scheme,
            status,
        )
        return False
    LOG.info("%s now opens %s:// links", bundle_id, scheme)
    return True
