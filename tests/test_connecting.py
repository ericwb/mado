# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
from mado.ui import connecting
from tests.helpers import RecordingCallback


def _events(callback):
    names = []
    while not callback.events.empty():
        names.append(callback.events.get_nowait())
    return names


def test_callbacks_are_held_until_released():
    target = RecordingCallback()
    events = connecting.ClientEvents(target)
    events.cursor_update(0, 0, 1, 1, b"\0\0\0\0")
    events.desktop_name("desk")
    assert _events(target) == []
    events.release()
    events.bell()
    assert [name for name, _ in _events(target)] == [
        "cursor_update",
        "desktop_name",
        "bell",
    ]


def test_dropped_callbacks_are_discarded():
    target = RecordingCallback()
    events = connecting.ClientEvents(target)
    events.desktop_name("held")
    events.drop()
    events.bell()
    events.disconnected(None)
    assert not events.active
    assert _events(target) == []
