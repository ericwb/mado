# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import subprocess

import pytest

from mado import keychain


class FakeSecurity:
    """Mimics the parts of macOS's ``security`` tool that mado uses."""

    def __init__(self, truncate=keychain.MAX_ENCODED):
        self.items = {}
        self.calls = []
        self.truncate = truncate

    def __call__(self, args, stdin=None):
        self.calls.append((list(args), stdin))
        command, options = args[0], args[1:]
        values = dict(zip(options[:-1], options[1:]))
        key = (values.get("-s"), values.get("-a"))
        if command == "add-generic-password":
            first, second = (stdin or "\n\n").split("\n")[:2]
            if first != second:
                return self._result(1, stderr="passwords don't match")
            self.items[key] = first[: self.truncate]
            return self._result(0)
        if command == "find-generic-password":
            if key not in self.items:
                return self._result(44, stderr="could not be found")
            return self._result(0, stdout=self.items[key] + "\n")
        if command == "delete-generic-password":
            if self.items.pop(key, None) is None:
                return self._result(44)
            return self._result(0)
        raise AssertionError(f"unexpected command {command}")

    @staticmethod
    def _result(code, stdout="", stderr=""):
        return subprocess.CompletedProcess([], code, stdout, stderr)


@pytest.fixture
def security(monkeypatch):
    fake = FakeSecurity()
    monkeypatch.setattr(keychain, "_run", fake)
    monkeypatch.setattr(keychain, "available", lambda: True)
    return fake


@pytest.mark.parametrize(
    "address,username,expected",
    [
        ("myhost", None, "myhost:5900"),
        ("myhost:0", None, "myhost:5900"),
        ("myhost:1", None, "myhost:5901"),
        ("myhost:5900", "eric", "eric@myhost:5900"),
        ("[fe80::1]:1", None, "[fe80::1]:5901"),
    ],
)
def test_account(address, username, expected):
    assert keychain.account(address, username) == expected


@pytest.mark.parametrize(
    "password", ["secret", "deadbeef", "tab\tx", 'pä ss wörd!$"\\', ""]
)
def test_round_trip(security, password):
    assert keychain.set_password("myhost", password)
    assert keychain.get_password("myhost:5900") == password
    assert keychain.delete_password("myhost")
    assert keychain.get_password("myhost") is None
    assert not keychain.delete_password("myhost")


def test_password_is_never_on_the_command_line(security):
    password = "hunter2"
    encoded = base64.b64encode(password.encode()).decode()
    keychain.set_password("myhost", password)
    for args, _stdin in security.calls:
        assert not any(password in a or encoded in a for a in args)
    add_args, stdin = security.calls[0]
    assert add_args[-1] == "-w"  # read from stdin, asked for twice
    assert stdin == f"{encoded}\n{encoded}\n"


def test_vnc_and_apple_passwords_are_separate(security):
    keychain.set_password("myhost", "vnc-pw")
    keychain.set_password("myhost", "login-pw", username="eric")
    assert keychain.get_password("myhost") == "vnc-pw"
    assert keychain.get_password("myhost", "eric") == "login-pw"
    assert keychain.get_password("myhost", "someone") is None


def test_too_long_is_refused_up_front(security):
    longest = "a" * keychain.MAX_PASSWORD_BYTES
    assert keychain.can_store(longest)
    assert keychain.set_password("myhost", longest)
    assert not keychain.can_store(longest + "a")
    calls = len(security.calls)
    assert not keychain.set_password("myhost", longest + "a")
    assert len(security.calls) == calls
    # Counted in bytes, not characters
    assert not keychain.can_store("ü" * (keychain.MAX_PASSWORD_BYTES // 2 + 1))


def test_bad_read_back_is_removed(security):
    security.truncate = 4  # as if security kept only part of it
    assert not keychain.set_password("myhost", "secret")
    assert security.items == {}


def test_items_not_written_by_mado_are_ignored(security):
    security.items[(keychain.SERVICE, "myhost:5900")] = "not base64!"
    assert keychain.get_password("myhost") is None


def test_invalid_address(security):
    assert keychain.get_password("host:notaport") is None
    assert not keychain.set_password("host:notaport", "pw")
    assert security.calls == []


def test_unavailable_does_nothing(monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("security should not be run")

    monkeypatch.setattr(keychain, "_run", fail)
    monkeypatch.setattr(keychain, "available", lambda: False)
    assert keychain.get_password("myhost") is None
    assert not keychain.set_password("myhost", "pw")
    assert not keychain.delete_password("myhost")
    assert not keychain.has_server_password("myhost")


def test_server_passwords_default_to_local_user(security, monkeypatch):
    monkeypatch.setattr(keychain.getpass, "getuser", lambda: "local")
    assert not keychain.has_server_password("myhost")
    keychain.set_password("myhost", "pw", username="local")
    assert keychain.has_server_password("myhost")
    assert not keychain.has_server_password("myhost", "other")
    keychain.set_password("myhost", "vnc")
    assert keychain.forget_server("myhost")
    assert security.items == {}


def test_security_runs_without_the_terminal(monkeypatch):
    # With a controlling terminal, security prompts on it for the password
    # instead of reading stdin, and mado hangs until the timeout
    calls = []

    def fake_run(args, **kwargs):
        calls.append(kwargs)
        return subprocess.CompletedProcess(args, 44, "", "")

    monkeypatch.setattr(keychain.subprocess, "run", fake_run)
    keychain._run(["find-generic-password"])
    assert calls[0]["start_new_session"] is True
