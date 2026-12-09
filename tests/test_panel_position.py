# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import sys

import pytest

from mado.ui import panel_position

SCREEN = (0, 0, 1800, 1130)  # x, y, width, height, origin bottom left


@pytest.mark.parametrize(
    "target,size,expected",
    [
        # The connections window and the export panel, measured on a Mac
        ((510, 394, 780, 412), (370, 257), (715, 472)),
        ((510, 394, 780, 412), (880, 448), (460, 376)),
        # Near the screen edges it is kept on the screen
        ((-100, -50, 300, 200), (370, 257), (0, 0)),
        ((1700, 1000, 300, 200), (370, 257), (1430, 873)),
        # Bigger than the screen: the title bar and left edge stay visible
        ((0, 0, 100, 100), (2000, 1300), (0, -170)),
    ],
)
def test_centered_origin(target, size, expected):
    assert panel_position.centered_origin(target, size, SCREEN) == expected


class FakeTk:
    def __init__(self, system):
        self.system = system

    def call(self, *_args):
        return self.system


class FakeWidget:
    def __init__(self, system="aqua"):
        self.tk = FakeTk(system)


def test_does_nothing_off_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(panel_position, "_get_appkit", pytest.fail)
    with panel_position.centered(FakeWidget()):
        pass


def test_does_nothing_on_x11(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(panel_position, "_get_appkit", pytest.fail)
    with panel_position.centered(FakeWidget("x11")):
        pass


def test_failures_never_stop_the_dialog(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    def broken():
        raise OSError("no AppKit")

    monkeypatch.setattr(panel_position, "_get_appkit", broken)
    ran = []
    with panel_position.centered(FakeWidget()):
        ran.append(True)
    assert ran

    class NoWindow:
        def start(self):
            return False

        def stop(self):
            pytest.fail("stopped without starting")

    monkeypatch.setattr(panel_position, "_get_appkit", NoWindow)
    with panel_position.centered(FakeWidget()):
        pass


def test_starts_and_stops(monkeypatch):
    calls = []

    class Fake:
        def start(self):
            calls.append("start")
            return True

        def stop(self):
            calls.append("stop")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(panel_position, "_get_appkit", Fake)
    with pytest.raises(RuntimeError):
        with panel_position.centered(FakeWidget()):
            raise RuntimeError("dialog failed")
    assert calls == ["start", "stop"]
