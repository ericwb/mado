# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep recent log messages in memory, for Help > Show Log.

mado's own messages are logged at INFO and above all the time, and at
DEBUG (protocol details) while debug logging is on.  The terminal shows
only warnings and errors, unless mado was started with ``--debug``.

Passwords and Keychain contents must never be logged; tests check this.
"""
import collections
import logging

MAX_RECORDS = 1000
FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
DATE_FORMAT = "%H:%M:%S"
# The logger whose level the Debug logging toggle changes
LOGGER = "mado"


class MemoryHandler(logging.Handler):
    """Keeps the last ``capacity`` formatted log lines."""

    def __init__(self, capacity=MAX_RECORDS):
        super().__init__()
        self.lines = collections.deque(maxlen=capacity)
        # Lines emitted so far, so viewers can tell which are new
        self.count = 0
        self.setFormatter(logging.Formatter(FORMAT, DATE_FORMAT))

    def emit(self, record):
        # logging.Handler.handle holds self.lock while this runs
        try:
            line = self.format(record)
        except Exception:  # pylint: disable=broad-except
            self.handleError(record)
            return
        self.lines.append(line)
        self.count += 1

    def snapshot(self):
        """:returns: (count, list of lines), consistently"""
        with self.lock:
            return self.count, list(self.lines)

    def clear(self):
        with self.lock:
            self.lines.clear()


_handler = None


def handler():
    """The shared handler, installing it if need be."""
    global _handler  # pylint: disable=global-statement
    if _handler is None:
        _handler = MemoryHandler()
        logging.getLogger().addHandler(_handler)
        if logging.getLogger(LOGGER).level == logging.NOTSET:
            set_debug(False)
    return _handler


def setup(debug=False):
    """Configure logging for the app.

    :param debug: log protocol details, and show them in the terminal too
    """
    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if debug else logging.WARNING)
    console.setFormatter(logging.Formatter(FORMAT))
    root = logging.getLogger()
    root.addHandler(console)
    # Other libraries stay quiet unless they have something to warn about
    root.setLevel(logging.WARNING)
    handler()
    set_debug(debug)


def set_debug(enabled):
    """Turn protocol-level debug logging on or off."""
    logging.getLogger(LOGGER).setLevel(
        logging.DEBUG if enabled else logging.INFO
    )


def debug_enabled():
    return logging.getLogger(LOGGER).getEffectiveLevel() <= logging.DEBUG
