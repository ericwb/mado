# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import sys
import time
import uuid

import pytest

from mado import url_handler
from mado.ui import links
from mado.ui import prefs


# ----------------------------------------------------------------------
# Launch Services


class FakeServices:
    def __init__(self, handler=None, status=0):
        self.handler = handler
        self.status = status
        self.set_calls = []

    def default_handler(self, scheme):
        return self.handler

    def set_default_handler(self, scheme, bundle_id):
        self.set_calls.append((scheme, bundle_id))
        if self.status == 0:
            self.handler = bundle_id
        return self.status


@pytest.fixture
def services(monkeypatch):
    fake = FakeServices(url_handler.SCREEN_SHARING)
    monkeypatch.setattr(url_handler, "_ls", fake)
    return fake


def test_only_the_app_bundle_can_be_chosen(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert not url_handler.can_choose()
    monkeypatch.setattr(sys, "frozen", "macosx_app", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert url_handler.can_choose()


def test_set_and_check_default(services):
    assert not url_handler.is_default()
    assert url_handler.set_default(url_handler.BUNDLE_ID)
    assert services.set_calls == [("vnc", url_handler.BUNDLE_ID)]
    assert url_handler.is_default()


def test_refused_change(services):
    services.status = -54  # permErr
    assert not url_handler.set_default(url_handler.BUNDLE_ID)
    assert not url_handler.is_default()


def test_unavailable_launch_services(monkeypatch):
    class Broken:
        def default_handler(self, scheme):
            raise OSError("no CoreServices")

        set_default_handler = default_handler

    monkeypatch.setattr(url_handler, "_ls", Broken())
    assert url_handler.default_handler() is None
    assert not url_handler.set_default(url_handler.BUNDLE_ID)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_reading_the_real_handler():
    # Read only: the vnc:// handler on this Mac is never changed by tests
    handler = url_handler.default_handler("vnc")
    assert handler is None or isinstance(handler, str)


@pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("GITHUB_ACTIONS") != "true",
    reason="changes Launch Services; only run on throwaway CI machines",
)
def test_setting_a_real_handler():
    scheme = f"x-mado-test-{uuid.uuid4().hex[:8]}"
    assert url_handler.set_default(url_handler.SCREEN_SHARING, scheme)
    # Launch Services records it in the background
    deadline = time.monotonic() + 10
    while True:
        handler = url_handler.default_handler(scheme)
        if handler is not None or time.monotonic() > deadline:
            break
        time.sleep(0.2)
    assert handler is not None, "Launch Services never recorded it"
    assert handler.casefold() == url_handler.SCREEN_SHARING.casefold()


# ----------------------------------------------------------------------
# Opening links


class FakeWindow:
    def deiconify(self):
        pass

    lift = focus_force = deiconify


class FakeApp:
    def __init__(self):
        self.window = FakeWindow()
        self.rfb = None
        self.attempt = None
        self.address = None
        self.connects = []

    def connect_to(self, address, connection=None, username=None):
        self.connects.append((address, connection, username))


class FakeAttempt:
    def __init__(self, address):
        self.address = address


@pytest.fixture
def dialogs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PLIST_FILE", str(tmp_path / "mado.plist"))
    shown = {"errors": [], "questions": [], "answer": True}

    def showerror(**kw):
        shown["errors"].append(kw["message"])

    def askyesno(**kw):
        shown["questions"].append(kw["message"])
        return shown["answer"]

    monkeypatch.setattr(links.messagebox, "showerror", showerror)
    monkeypatch.setattr(links.messagebox, "askyesno", askyesno)
    return shown


def test_open_url_connects(dialogs):
    app = FakeApp()
    links.open_url(app, "vnc://eric:s3cret@iMac.local:5901")
    assert app.connects == [("imac.local:5901", None, "eric")]
    assert dialogs["errors"] == dialogs["questions"] == []


def test_open_url_uses_saved_connection(dialogs):
    saved = prefs.Connection("iMac", "imac.local:0", "eric", scale=0.5)
    prefs.put_connection(saved)
    app = FakeApp()
    links.open_url(app, "vnc://imac.local")
    assert app.connects == [("imac.local", saved, None)]
    # A username in the link wins, without changing what is saved
    links.open_url(app, "vnc://admin@imac.local")
    assert app.connects[1][1].username == "admin"
    assert app.connects[1][1].scale == 0.5
    assert prefs.load_connections()[0].username == "eric"


def test_open_bad_url(dialogs):
    app = FakeApp()
    links.open_url(app, "vnc://")
    assert app.connects == []
    assert dialogs["errors"]


def test_open_url_while_connected(dialogs):
    app = FakeApp()
    app.rfb, app.address = object(), "imac.local:0"
    # Already connected to that server: nothing to do
    links.open_url(app, "vnc://iMac.local")
    assert app.connects == [] and dialogs["questions"] == []
    # Another server: ask first
    dialogs["answer"] = False
    links.open_url(app, "vnc://other")
    assert app.connects == []
    assert dialogs["questions"] == [
        "Disconnect from imac.local:0 and connect to other?"
    ]
    dialogs["answer"] = True
    links.open_url(app, "vnc://other")
    assert app.connects == [("other", None, None)]


def test_open_url_while_connecting(dialogs):
    app = FakeApp()
    app.attempt = FakeAttempt("slow.example")
    dialogs["answer"] = False
    links.open_url(app, "vnc://slow.example")
    assert dialogs["questions"] and app.connects == []


def test_toggle_vnc_links(services, monkeypatch):
    class Var:
        value = None

        def set(self, value):
            self.value = value

    app = FakeApp()
    app.vnc_links_var = Var()
    links.set_vnc_links(app, True)
    assert app.vnc_links_var.value is True
    links.set_vnc_links(app, False)
    assert services.handler == url_handler.SCREEN_SHARING
    assert app.vnc_links_var.value is False
    errors = []
    monkeypatch.setattr(
        links.messagebox, "showerror", lambda **kw: errors.append(kw)
    )
    services.status = -54
    links.set_vnc_links(app, True)
    assert errors and app.vnc_links_var.value is False


def test_toggle_trusts_a_change_launch_services_has_not_recorded(services):
    class Var:
        value = None

        def set(self, value):
            self.value = value

    class Lagging(FakeServices):
        def default_handler(self, scheme):
            return url_handler.SCREEN_SHARING  # not updated yet

    app = FakeApp()
    app.vnc_links_var = Var()
    url_handler._ls = Lagging(url_handler.SCREEN_SHARING)
    links.set_vnc_links(app, True)
    assert app.vnc_links_var.value is True
