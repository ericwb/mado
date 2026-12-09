# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import sys
import tkinter

from mado.ui import app_icon


class FakeWindow:
    def __init__(self):
        self.icons = []

    def iconphoto(self, default, image):
        self.icons.append((default, image))


class FakeImage:
    def __init__(self, master=None, file=None):
        self.file = file


def test_icon_is_in_the_source_tree():
    assert os.path.exists(app_icon.ICON)


def test_sets_the_icon_when_run_from_source(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(app_icon.tkinter, "PhotoImage", FakeImage)
    window = FakeWindow()
    image = app_icon.set_app_icon(window)
    assert image.file == app_icon.ICON
    # The default for every window, which Tk on macOS uses for the Dock
    assert window.icons == [(True, image)]


def test_left_to_the_app_bundle(monkeypatch):
    monkeypatch.setattr(sys, "frozen", "macosx_app", raising=False)
    window = FakeWindow()
    assert app_icon.set_app_icon(window) is None
    assert window.icons == []


def test_missing_or_unreadable_icon(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, "frozen", raising=False)
    window = FakeWindow()
    assert app_icon.set_app_icon(window, str(tmp_path / "none.png")) is None

    def broken(**_kwargs):
        raise tkinter.TclError("couldn't recognize data in image file")

    monkeypatch.setattr(app_icon.tkinter, "PhotoImage", broken)
    assert app_icon.set_app_icon(window) is None
    assert window.icons == []
