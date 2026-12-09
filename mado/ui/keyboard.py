# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sending the keyboard to the server.

On a Mac the Command key is sent as Meta, which is what Apple's server
expects.  Linux and Windows desktops use Control for the same shortcuts
(copy, paste, close…), so for them Command can be sent as Control instead.

Some shortcuts never reach Mado because macOS keeps them (Command-Tab,
Control-Alt-F1…); Connection > Send Keys sends them.
"""
from mado.rfb import key_event

# The per-connection setting
AUTOMATIC, CONTROL, COMMAND = "auto", "control", "command"
COMMAND_KEY_CHOICES = (
    (AUTOMATIC, "Automatic"),
    (CONTROL, "Control"),
    (COMMAND, "Command"),
)

# Connection > Send Keys: (label, keys pressed in order)
SHORTCUTS = (
    ("Ctrl-Alt-Del", ("Control_L", "Alt_L", "Delete")),
    ("Ctrl-Alt-Backspace", ("Control_L", "Alt_L", "BackSpace")),
    ("Alt-Tab", ("Alt_L", "Tab")),
    ("Command-Tab", ("Meta_L", "Tab")),
    ("Command-Space", ("Meta_L", "space")),
)
FUNCTION_KEYS = tuple(
    (f"Ctrl-Alt-F{n}", ("Control_L", "Alt_L", f"F{n}")) for n in range(1, 13)
)


def maps_command(setting, server_version):
    """Whether to send Command as Control for this connection.

    :param setting: AUTOMATIC, CONTROL or COMMAND
    :param server_version: the server's RFB greeting
    """
    if setting == CONTROL:
        return True
    if setting == COMMAND:
        return False
    return not key_event.is_apple_server(server_version)


def setting_for(map_command, server_version):
    """The setting to save for a session's Command key mapping."""
    if map_command == maps_command(AUTOMATIC, server_version):
        return AUTOMATIC
    return CONTROL if map_command else COMMAND


def send_shortcut(rfb, keys):
    """Press keys in order, then release them in reverse."""
    for key in keys:
        rfb.key_down(key)
    for key in reversed(keys):
        rfb.key_up(key)


class Keyboard:
    """Tracks held keys and what each was sent to the server as."""

    def __init__(self):
        self.map_command = False
        # keysym pressed -> keysym sent
        self.pressed = {}

    def press(self, rfb, keysym):
        if keysym in self.pressed:
            sent = self.pressed[keysym]  # auto-repeat
        else:
            sent = (
                key_event.map_command(keysym) if self.map_command else keysym
            )
            self.pressed[keysym] = sent
        rfb.key_down(sent)

    def release(self, rfb, keysym):
        sent = self.pressed.pop(keysym, None)
        if sent is None:
            sent = (
                key_event.map_command(keysym) if self.map_command else keysym
            )
        rfb.key_up(sent)
        if key_event.is_command(keysym):
            # macOS often reports no key release for keys pressed with
            # Command; release them rather than leave them held
            for other in [
                k for k in self.pressed if not key_event.is_modifier(k)
            ]:
                rfb.key_up(self.pressed.pop(other))

    def release_all(self, rfb):
        """Release every held key so none stays down on the server."""
        for sent in self.pressed.values():
            rfb.key_up(sent)
        self.pressed.clear()

    def set_map_command(self, rfb, enabled):
        if rfb is not None:
            self.release_all(rfb)
        self.map_command = enabled
