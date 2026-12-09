# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check that a built Mado.app starts, connects and draws a screen.

Usage: python tools/smoke_app.py dist/Mado.app

A fake VNC server sends one screen update; a working app decodes it and then
asks for the next update, which is what this waits for.  Exits non-zero, and
prints the app's output, if that does not happen.
"""
import os
import struct
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests.helpers import FakeServer  # noqa: E402
from tests.helpers import rect_header  # noqa: E402

WIDTH, HEIGHT = 320, 200
TIMEOUT = 60


def main(app_path):
    executable = os.path.join(app_path, "Contents", "MacOS", "Mado")
    if not os.access(executable, os.X_OK):
        print(f"No executable at {executable}")
        return 1

    result = {}
    done = threading.Event()

    def script(conn):
        try:
            conn.handshake()
            conn.send(struct.pack("!I", 0))  # security result: OK
            conn.server_init(width=WIDTH, height=HEIGHT, name=b"Smoke Test")
            pixels = bytes([0, 0, 255, 0]) * (WIDTH * HEIGHT)
            conn.send(
                struct.pack("!BxH", 0, 1)
                + rect_header(0, 0, WIDTH, HEIGHT, 0)
                + pixels
            )
            # After decoding the update the client asks for the next one
            message = conn.recv(10)
            result["next_request"] = message[0] == 3 and message[1] == 1
        finally:
            done.set()

    server = FakeServer(script)
    log_path = os.path.join(ROOT, "smoke_app.log")
    with open(log_path, "w", encoding="utf-8") as log:
        app = subprocess.Popen(
            [executable, f"127.0.0.1:{server.port}"],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            done.wait(TIMEOUT)
            exited = app.poll()
        finally:
            app.terminate()
            try:
                app.wait(10)
            except subprocess.TimeoutExpired:
                app.kill()
            server.close()

    if result.get("next_request"):
        print("OK: the app connected and drew the screen")
        return 0
    if exited is not None:
        print(f"FAILED: the app exited with status {exited}")
    else:
        print(f"FAILED: no screen update request within {TIMEOUT}s")
    if server.error:
        print(f"Server: {server.error!r}")
    with open(log_path, encoding="utf-8") as log:
        print("--- app output ---")
        print(log.read()[-5000:])
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
