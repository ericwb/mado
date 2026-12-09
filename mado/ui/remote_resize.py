# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the remote desktop the same size as the window.

Servers with the ExtendedDesktopSize extension (TigerVNC, Xvnc, QEMU and
others) can change their desktop size when asked.  With this turned on
the remote screen is shown 1:1 and, once the user stops resizing the
window, the server is asked to match it.

The window is never resized in response to the remote size changing and
the same size is never requested twice, so the two cannot chase each
other.
"""
import logging

LOG = logging.getLogger(__name__)

# Wait for window resizing to settle before asking the server (ms)
DELAY = 400
# Ignore windows smaller than this
MIN_SIZE = 32


class RemoteResize:
    """Decides when to ask the server to resize, for an :class:`App`.

    ``app`` provides ``rfb``, ``window``, ``canvas`` and ``fb_size``.
    """

    def __init__(self, app):
        self.app = app
        # Whether the user wants it for this connection
        self.wanted = False
        self._job = None
        self._requested = None

    def reset(self, wanted):
        """Start over, e.g. for a new connection or a menu toggle."""
        self._cancel()
        self.wanted = wanted
        self._requested = None

    @property
    def available(self):
        """Whether the server can resize its desktop for us."""
        rfb = self.app.rfb
        return (
            rfb is not None
            and rfb.can_resize_desktop
            # A single screen would replace a multi-screen layout
            and len(rfb.screens) <= 1
        )

    @property
    def active(self):
        return self.wanted and self.available

    def window_resized(self):
        """The window or remote size changed; compare once it settles."""
        if not self.active:
            return
        self._cancel()
        self._job = self.app.window.after(DELAY, self.request)

    def request(self):
        """Ask the server for the window's size, if it differs."""
        self._job = None
        if not self.active:
            return
        canvas = self.app.canvas
        size = (canvas.winfo_width(), canvas.winfo_height())
        if min(size) < MIN_SIZE:
            return
        if size in (self.app.fb_size, self._requested):
            return
        self._requested = size
        LOG.debug("Asking the server for a %dx%d desktop", *size)
        try:
            self.app.rfb.set_desktop_size(*size)
        except ValueError as exc:
            LOG.debug("Not resizing the remote desktop: %s", exc)

    def refused(self, status):
        """The server refused; stop asking.

        :returns: a message for the user, or None if this was not ours
        """
        if not self.wanted:
            return None
        self.reset(False)
        return status.message

    def _cancel(self):
        if self._job is not None:
            self.app.window.after_cancel(self._job)
            self._job = None
