# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from mado.rfb import key_event
from mado.ui import keyboard

APPLE = "RFB 003.889\n"
TIGERVNC = "RFB 003.008\n"

META_L, CONTROL_L, C_KEY = 0xFFE7, 0xFFE3, ord("c")


class FakeRfb:
    def __init__(self):
        self.sent = []

    def key_down(self, key):
        self.sent.append(("down", key_event.keysym_for(key)))

    def key_up(self, key):
        self.sent.append(("up", key_event.keysym_for(key)))


@pytest.mark.parametrize(
    "setting,version,expected",
    [
        (keyboard.AUTOMATIC, TIGERVNC, True),
        (keyboard.AUTOMATIC, APPLE, False),
        (keyboard.AUTOMATIC, None, True),
        (keyboard.CONTROL, APPLE, True),
        (keyboard.COMMAND, TIGERVNC, False),
    ],
)
def test_maps_command(setting, version, expected):
    assert keyboard.maps_command(setting, version) is expected


@pytest.mark.parametrize(
    "mapped,version,expected",
    [
        (True, TIGERVNC, keyboard.AUTOMATIC),
        (False, APPLE, keyboard.AUTOMATIC),
        (False, TIGERVNC, keyboard.COMMAND),
        (True, APPLE, keyboard.CONTROL),
    ],
)
def test_setting_for(mapped, version, expected):
    setting = keyboard.setting_for(mapped, version)
    assert setting == expected
    assert keyboard.maps_command(setting, version) is mapped


def test_key_event_helpers():
    assert key_event.is_apple_server(APPLE)
    assert not key_event.is_apple_server(TIGERVNC)
    assert not key_event.is_apple_server(None)
    assert key_event.map_command(0xFFE7) == 0xFFE3
    assert key_event.map_command(0xFFE8) == 0xFFE4
    assert key_event.map_command(C_KEY) == C_KEY
    assert key_event.is_modifier(0xFFE1)  # Shift
    assert key_event.is_modifier(0xFE03)  # AltGr
    assert not key_event.is_modifier(C_KEY)
    # Tk's names for the Command key are all Meta
    for name in ("Command", "Command_L", "Cmd", "Meta_L"):
        assert key_event.is_command(key_event.keysym_for(name))


def test_command_c_as_control_c():
    rfb, keys = FakeRfb(), keyboard.Keyboard()
    keys.map_command = True
    keys.press(rfb, META_L)
    keys.press(rfb, C_KEY)
    keys.press(rfb, C_KEY)  # auto-repeat
    keys.release(rfb, C_KEY)
    keys.release(rfb, META_L)
    assert rfb.sent == [
        ("down", CONTROL_L),
        ("down", C_KEY),
        ("down", C_KEY),
        ("up", C_KEY),
        ("up", CONTROL_L),
    ]
    assert keys.pressed == {}


def test_command_unmapped_for_macs():
    rfb, keys = FakeRfb(), keyboard.Keyboard()
    keys.press(rfb, META_L)
    keys.release(rfb, META_L)
    assert rfb.sent == [("down", META_L), ("up", META_L)]


def test_keys_lost_with_command_are_released():
    # macOS may not report the release of a key pressed with Command
    rfb, keys = FakeRfb(), keyboard.Keyboard()
    keys.map_command = True
    keys.press(rfb, 0xFFE1)  # Shift
    keys.press(rfb, META_L)
    keys.press(rfb, C_KEY)
    keys.release(rfb, META_L)
    assert rfb.sent[-2:] == [("up", CONTROL_L), ("up", C_KEY)]
    # Other modifiers stay held
    assert keys.pressed == {0xFFE1: 0xFFE1}


def test_changing_the_mapping_while_held_leaves_nothing_stuck():
    rfb, keys = FakeRfb(), keyboard.Keyboard()
    keys.map_command = True
    keys.press(rfb, META_L)
    keys.press(rfb, C_KEY)
    keys.set_map_command(rfb, False)
    assert rfb.sent[-2:] == [("up", CONTROL_L), ("up", C_KEY)]
    assert not keys.map_command and keys.pressed == {}
    # A release still to come is harmless
    keys.release(rfb, META_L)
    assert rfb.sent[-1] == ("up", META_L)


def test_release_all():
    rfb, keys = FakeRfb(), keyboard.Keyboard()
    keys.map_command = True
    keys.press(rfb, META_L)
    keys.press(rfb, C_KEY)
    rfb.sent.clear()
    keys.release_all(rfb)
    assert sorted(rfb.sent) == sorted([("up", CONTROL_L), ("up", C_KEY)])
    assert keys.pressed == {}


def test_set_map_command_without_a_connection():
    keys = keyboard.Keyboard()
    keys.set_map_command(None, True)
    assert keys.map_command


@pytest.mark.parametrize(
    "label,keys", keyboard.SHORTCUTS + keyboard.FUNCTION_KEYS
)
def test_shortcuts(label, keys):
    rfb = FakeRfb()
    keyboard.send_shortcut(rfb, keys)
    syms = [key_event.keysym_for(k) for k in keys]
    assert None not in syms
    assert rfb.sent == [("down", s) for s in syms] + [
        ("up", s) for s in reversed(syms)
    ]


def test_shortcut_labels():
    labels = [label for label, _keys in keyboard.SHORTCUTS]
    assert labels[0] == "Ctrl-Alt-Del"
    assert [label for label, _ in keyboard.FUNCTION_KEYS][-1] == (
        "Ctrl-Alt-F12"
    )
    assert key_event.keysym_for("F12") == 0xFFC9
