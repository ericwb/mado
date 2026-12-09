# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import struct

from mado.rfb import msg_types


# X11 keysym values for keys that are not printable characters, keyed by
# the keysym name Tk reports.  Printable characters are mapped from the
# character itself (see keysym_for).
KEY_MAP = {
    # TTY function keys
    "BackSpace": 0xFF08,
    "Tab": 0xFF09,
    "ISO_Left_Tab": 0xFF09,
    "Linefeed": 0xFF0A,
    "Clear": 0xFF0B,
    "Return": 0xFF0D,
    "Pause": 0xFF13,
    "Scroll_Lock": 0xFF14,
    "Sys_Req": 0xFF15,
    "Escape": 0xFF1B,
    "Delete": 0xFFFF,
    # Cursor control
    "Home": 0xFF50,
    "Left": 0xFF51,
    "Up": 0xFF52,
    "Right": 0xFF53,
    "Down": 0xFF54,
    "Prior": 0xFF55,
    "Page_Up": 0xFF55,
    "Next": 0xFF56,
    "Page_Down": 0xFF56,
    "End": 0xFF57,
    "Begin": 0xFF58,
    # Misc functions
    "Select": 0xFF60,
    "Print": 0xFF61,
    "Execute": 0xFF62,
    "Insert": 0xFF63,
    "Undo": 0xFF65,
    "Redo": 0xFF66,
    "Menu": 0xFF67,
    "App": 0xFF67,
    "Find": 0xFF68,
    "Cancel": 0xFF69,
    "Help": 0xFF6A,
    "Break": 0xFF6B,
    "Num_Lock": 0xFF7F,
    # Keypad
    "KP_Space": 0xFF80,
    "KP_Tab": 0xFF89,
    "KP_Enter": 0xFF8D,
    "KP_Home": 0xFF95,
    "KP_Left": 0xFF96,
    "KP_Up": 0xFF97,
    "KP_Right": 0xFF98,
    "KP_Down": 0xFF99,
    "KP_Prior": 0xFF9A,
    "KP_Next": 0xFF9B,
    "KP_End": 0xFF9C,
    "KP_Begin": 0xFF9D,
    "KP_Insert": 0xFF9E,
    "KP_Delete": 0xFF9F,
    "KP_Equal": 0xFFBD,
    "KP_Multiply": 0xFFAA,
    "KP_Add": 0xFFAB,
    "KP_Separator": 0xFFAC,
    "KP_Subtract": 0xFFAD,
    "KP_Decimal": 0xFFAE,
    "KP_Divide": 0xFFAF,
    **{f"KP_{n}": 0xFFB0 + n for n in range(10)},
    # Function keys
    **{f"F{n}": 0xFFBE + n - 1 for n in range(1, 36)},
    # Modifiers
    "Shift_L": 0xFFE1,
    "Shift_R": 0xFFE2,
    "Control_L": 0xFFE3,
    "Control_R": 0xFFE4,
    "Caps_Lock": 0xFFE5,
    "Shift_Lock": 0xFFE6,
    "Meta_L": 0xFFE7,
    "Meta_R": 0xFFE8,
    "Alt_L": 0xFFE9,
    "Alt_R": 0xFFEA,
    "Super_L": 0xFFEB,
    "Super_R": 0xFFEC,
    "Hyper_L": 0xFFED,
    "Hyper_R": 0xFFEE,
    "ISO_Level3_Shift": 0xFE03,
    "Mode_switch": 0xFF7E,
    # macOS specific names used by Tk.  The Option key behaves like Alt and
    # the Command key like Meta, which is what Apple's own VNC server and
    # most other VNC servers expect.
    "Option_L": 0xFFE9,
    "Option_R": 0xFFEA,
    "Command": 0xFFE7,
    "Command_L": 0xFFE7,
    "Command_R": 0xFFE8,
    "Cmd": 0xFFE7,
    # Names older versions of mado used
    "Page Up": 0xFF55,
    "Page Down": 0xFF56,
}

# Printable keysyms that Tk names rather than reporting as a character
NAMED_CHARS = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "apostrophe": "'",
    "quoteright": "'",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "minus": "-",
    "period": ".",
    "slash": "/",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "quoteleft": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
}


# Control characters Tk may report as the character of a key
CONTROL_CHARS = {
    "\r": 0xFF0D,
    "\n": 0xFF0D,
    "\t": 0xFF09,
    "\b": 0xFF08,
    "\x1b": 0xFF1B,
    "\x7f": 0xFFFF,
}


def char_to_keysym(char):
    """Map a single unicode character to its X11 keysym."""
    code = ord(char)
    if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
        # Latin-1 keysyms equal their code points
        return code
    if char in CONTROL_CHARS:
        return CONTROL_CHARS[char]
    # Unicode keysyms
    return 0x01000000 | code


def keysym_for(keysym, keysym_num=0, char=""):
    # pylint: disable=too-many-return-statements
    """Translate a Tk key event into an X11 keysym for the RFB protocol.

    :param str keysym: the keysym name Tk reported (``event.keysym``)
    :param int keysym_num: Tk's keysym number (``event.keysym_num``)
    :param str char: the character produced, if any (``event.char``)
    :returns: the X11 keysym or None if the key cannot be mapped
    """
    if isinstance(keysym, int):
        return keysym
    if keysym in KEY_MAP:
        return KEY_MAP[keysym]
    if keysym in NAMED_CHARS:
        return ord(NAMED_CHARS[keysym])
    if len(keysym) == 1:
        return char_to_keysym(keysym)
    # Tk uses X11 keysym numbers on every platform.  Accept the legacy
    # (< 0x10000) and Unicode (0x01000100 - 0x0110FFFF) keysym ranges.
    if 0 < keysym_num < 0x10000 or 0x01000100 <= keysym_num <= 0x0110FFFF:
        return keysym_num
    if char and len(char) == 1:
        return char_to_keysym(char)
    return None


def pack(down, key):
    """Build a KeyEvent message (RFC 6143 section 7.5.4).

    :param bool down: True for key press, False for release
    :param key: an X11 keysym number or a Tk keysym name
    """
    keysym = keysym_for(key)
    if keysym is None:
        raise ValueError(f"Unknown key: {key!r}")
    return struct.pack(
        "!BBxxI",
        msg_types.ClientMessageTypes.KEY_EVENT,
        1 if down else 0,
        keysym,
    )


def write(writer, down, key):
    writer.write(pack(down, key))
    writer.flush()


# ----------------------------------------------------------------------
# The Command key

META_L, META_R = 0xFFE7, 0xFFE8
CONTROL_L, CONTROL_R = 0xFFE3, 0xFFE4
# The Command key is sent as Meta; for other servers it can be Control
COMMAND_TO_CONTROL = {META_L: CONTROL_L, META_R: CONTROL_R}
# Shift, Control, Caps Lock, Shift Lock, Meta, Alt, Super, Hyper and
# AltGr keys
MODIFIERS = frozenset(range(0xFFE1, 0xFFEF)) | {0xFE03, 0xFF7E}


def is_modifier(keysym):
    return keysym in MODIFIERS


def is_command(keysym):
    return keysym in COMMAND_TO_CONTROL


def map_command(keysym):
    """The keysym to send for a key when Command is mapped to Control."""
    return COMMAND_TO_CONTROL.get(keysym, keysym)


def is_apple_server(server_version):
    """Whether the RFB greeting (e.g. "RFB 003.889\\n") is Apple's."""
    return "003.889" in (server_version or "")
