# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later


class ClientCallback:
    """Receives events from a :class:`mado.rfb.client.Client`.

    Except where noted, these methods are called from the client's network
    thread, not the thread that created the client.  GUI implementations
    must hand the work over to their own event loop.
    """

    def fb_resize(self, width, height):
        """The remote framebuffer changed size."""

    def fb_update(self, x, y, width, height):
        """A region of ``client.framebuffer`` has been redrawn."""

    def cursor_update(self, hot_x, hot_y, width, height, rgba):
        """The server sent a new cursor shape as RGBA bytes.

        A zero sized cursor means the cursor should be hidden.
        """

    def desktop_name(self, name):
        """The name of the remote desktop changed."""

    def bell(self):
        """The server rang the bell."""

    def server_cut_text(self, text):
        """The server's clipboard changed."""

    def desktop_resize_refused(self, status):
        """The server refused a :meth:`Client.set_desktop_size` request.

        :param status: a :class:`mado.rfb.desktop_size.Status`
        """

    def disconnected(self, error):
        """The connection ended.

        :param error: the exception that ended the connection, or None if
            it was closed by calling ``client.close()``
        """
