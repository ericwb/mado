# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import logging

import pytest

from mado import keychain
from mado import logbuffer
from tests import test_client
from tests.test_keychain import security  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def clean_logging(monkeypatch):
    """Leave logging as it was, and use a fresh shared handler."""
    root = logging.getLogger()
    mado_logger = logging.getLogger(logbuffer.LOGGER)
    handlers, level = list(root.handlers), root.level
    mado_level = mado_logger.level
    monkeypatch.setattr(logbuffer, "_handler", None)
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    mado_logger.setLevel(mado_level)


def test_keeps_only_the_most_recent_lines():
    handler = logbuffer.MemoryHandler(capacity=3)
    logger = logging.getLogger("mado.test.capacity")
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        for i in range(5):
            logger.info("message %d", i)
    finally:
        logger.removeHandler(handler)
    count, lines = handler.snapshot()
    assert count == 5
    assert [line.split(": ", 1)[1] for line in lines] == [
        "message 2",
        "message 3",
        "message 4",
    ]
    assert "INFO" in lines[0] and "mado.test.capacity" in lines[0]
    handler.clear()
    assert handler.snapshot() == (5, [])


def test_formatting_errors_do_not_break_logging(monkeypatch):
    monkeypatch.setattr(logging, "raiseExceptions", False)
    handler = logbuffer.MemoryHandler()
    record = logging.LogRecord("mado", logging.INFO, "", 0, "%d", ("x",), None)
    handler.handle(record)
    assert handler.snapshot() == (0, [])


def test_setup_and_debug_toggle():
    logbuffer.setup(debug=False)
    handler = logbuffer.handler()
    assert handler in logging.getLogger().handlers
    assert not logbuffer.debug_enabled()

    log = logging.getLogger("mado.rfb.client")
    log.debug("hidden detail")
    log.info("connecting")
    logging.getLogger("PIL").info("other libraries stay quiet")
    logbuffer.set_debug(True)
    assert logbuffer.debug_enabled()
    log.debug("protocol detail")

    lines = handler.snapshot()[1]
    assert any("connecting" in line for line in lines)
    assert any("protocol detail" in line for line in lines)
    assert not any("hidden detail" in line for line in lines)
    assert not any("other libraries" in line for line in lines)
    # Setting up again does not add a second buffer
    assert logbuffer.handler() is handler


def test_setup_with_debug():
    logbuffer.setup(debug=True)
    assert logbuffer.debug_enabled()


# ----------------------------------------------------------------------
# Passwords never reach the log, even with debug logging on

SECRETS = ("secret", "wrong", "pässword", "hunter2", "kc-sëcret")


def _logged_text():
    count, lines = logbuffer.handler().snapshot()
    assert count, "nothing was logged, so the test proves nothing"
    return "\n".join(lines)


def _assert_no_secrets(text):
    for secret in SECRETS:
        assert secret not in text
        assert secret.encode().hex() not in text
        assert repr(secret.encode())[2:-1] not in text


@pytest.mark.parametrize(
    "test",
    [
        test_client.test_version_3_3_vnc_auth,
        test_client.test_vnc_auth_failure_has_reason,
        test_client.test_version_3_7_auth_failure_has_no_reason,
        test_client.test_ard_diffie_hellman_auth,
    ],
)
def test_authentication_logs_no_passwords(test):
    logbuffer.setup(debug=True)
    test()
    _assert_no_secrets(_logged_text())


def test_keychain_logs_no_passwords(security):  # noqa: F811
    logbuffer.setup(debug=True)
    assert keychain.set_password("myhost", "kc-sëcret")
    assert keychain.get_password("myhost") == "kc-sëcret"
    # A read-back that does not match is logged as a warning
    security.truncate = 4
    assert not keychain.set_password("myhost", "hunter2")
    # Failures are logged with the tool's error output
    security.items[(keychain.SERVICE, "other:5900")] = "not base64!"
    assert keychain.get_password("other") is None
    assert keychain.delete_password("myhost") is not None
    _assert_no_secrets(_logged_text())
