# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import io
import struct
import zlib

import pytest

from mado.rfb import decoders
from mado.rfb import errors
from mado.rfb import framebuffer
from tests.helpers import cpixel
from tests.helpers import expected_fb
from tests.helpers import pixel
from tests.helpers import Rect


RED = pixel(255, 0, 0)
GREEN = pixel(0, 255, 0)
BLUE = pixel(0, 0, 255)
WHITE = pixel(255, 255, 255)
BLACK = pixel(0, 0, 0)


def test_raw():
    fb = framebuffer.Framebuffer(4, 3)
    data = RED * 2 + GREEN * 2
    decoders.decode_raw(io.BytesIO(data), Rect(1, 1, 2, 2), fb)
    assert fb.data == expected_fb(
        4, 3, [(1, 1, 2, 1, RED), (1, 2, 2, 1, GREEN)]
    )


def test_raw_short_read():
    fb = framebuffer.Framebuffer(4, 3)
    with pytest.raises(ConnectionAbortedError):
        decoders.decode_raw(io.BytesIO(RED), Rect(0, 0, 2, 2), fb)


def test_copy_rect_overlapping():
    fb = framebuffer.Framebuffer(4, 4)
    fb.fill_rect(0, 0, 2, 2, RED)
    fb.fill_rect(0, 2, 2, 2, GREEN)
    # Shift the left half down by one row: source and destination overlap
    decoders.decode_copy_rect(
        io.BytesIO(struct.pack("!HH", 0, 0)), Rect(0, 1, 2, 3), fb
    )
    assert fb.data == expected_fb(
        4,
        4,
        [(0, 0, 2, 3, RED), (0, 3, 2, 1, GREEN)],
    )


def test_rre():
    fb = framebuffer.Framebuffer(8, 8)
    data = (
        struct.pack("!I", 2)
        + BLUE
        + RED
        + struct.pack("!HHHH", 1, 1, 2, 2)
        + GREEN
        + struct.pack("!HHHH", 3, 0, 1, 4)
    )
    decoders.decode_rre(io.BytesIO(data), Rect(2, 2, 4, 4), fb)
    assert fb.data == expected_fb(
        8,
        8,
        [
            (2, 2, 4, 4, BLUE),
            (3, 3, 2, 2, RED),
            (5, 2, 1, 4, GREEN),
        ],
    )


def test_corre():
    fb = framebuffer.Framebuffer(8, 8)
    data = struct.pack("!I", 1) + BLUE + RED + struct.pack("!BBBB", 0, 0, 1, 1)
    decoders.decode_corre(io.BytesIO(data), Rect(1, 1, 3, 3), fb)
    assert fb.data == expected_fb(
        8, 8, [(1, 1, 3, 3, BLUE), (1, 1, 1, 1, RED)]
    )


def test_hextile():
    # 20x18 rectangle: four tiles (16x16, 4x16, 16x2, 4x2)
    fb = framebuffer.Framebuffer(20, 18)
    data = b""
    # Tile 1: background blue, foreground red, two uncoloured subrects
    data += bytes([2 | 4 | 8]) + BLUE + RED + bytes([2])
    data += bytes([0x00, 0x11])  # (0,0) 2x2
    data += bytes([0xF0, 0x0F])  # (15,0) 1x16
    # Tile 2: raw
    data += bytes([1]) + GREEN * (4 * 16)
    # Tile 3: background carried over, coloured subrect
    data += bytes([8 | 16, 1]) + WHITE + bytes([0x21, 0x00])  # (2,1) 1x1
    # Tile 4: new background only
    data += bytes([2]) + BLACK

    decoders.decode_hextile(io.BytesIO(data), Rect(0, 0, 20, 18), fb)
    assert fb.data == expected_fb(
        20,
        18,
        [
            (0, 0, 16, 16, BLUE),
            (0, 0, 2, 2, RED),
            (15, 0, 1, 16, RED),
            (16, 0, 4, 16, GREEN),
            (0, 16, 16, 2, BLUE),
            (2, 17, 1, 1, WHITE),
            (16, 16, 4, 2, BLACK),
        ],
    )


def test_hextile_missing_background():
    fb = framebuffer.Framebuffer(16, 16)
    with pytest.raises(errors.ProtocolError):
        decoders.decode_hextile(io.BytesIO(b"\x00"), Rect(0, 0, 16, 16), fb)


def test_zlib_stream_persists():
    fb = framebuffer.Framebuffer(2, 2)
    decoder = decoders.ZlibDecoder()
    compressor = zlib.compressobj()

    def chunk(data):
        out = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
        return struct.pack("!I", len(out)) + out

    decoder.decode(io.BytesIO(chunk(RED * 4)), Rect(0, 0, 2, 2), fb)
    assert fb.data == RED * 4
    decoder.decode(io.BytesIO(chunk(GREEN * 2)), Rect(0, 1, 2, 1), fb)
    assert fb.data == RED * 2 + GREEN * 2


def _trle_tiles():
    """Encoded tile data for a 20x17 rectangle using 16x16 tiles."""
    c_red, c_green, c_blue = (
        cpixel(255, 0, 0),
        cpixel(0, 255, 0),
        cpixel(0, 0, 255),
    )
    data = b""
    # Tile (0,0) 16x16: packed palette of 2, checkerboard-ish rows
    data += bytes([2]) + c_red + c_green
    for row in range(16):
        data += b"\xff\x00" if row % 2 == 0 else b"\x00\xff"
    # Tile (16,0) 4x16: solid blue
    data += bytes([1]) + c_blue
    # Tile (0,16) 16x1: plain RLE, 10 red + 6 green
    data += bytes([128]) + c_red + bytes([9]) + c_green + bytes([5])
    # Tile (16,16) 4x1: raw
    data += bytes([0]) + c_blue + c_red + c_green + c_blue
    return data


def _trle_expected():
    ops = []
    for row in range(16):
        first, second = (GREEN, RED) if row % 2 == 0 else (RED, GREEN)
        ops.append((0, row, 8, 1, first))
        ops.append((8, row, 8, 1, second))
    ops += [
        (16, 0, 4, 16, BLUE),
        (0, 16, 10, 1, RED),
        (10, 16, 6, 1, GREEN),
        (16, 16, 1, 1, BLUE),
        (17, 16, 1, 1, RED),
        (18, 16, 1, 1, GREEN),
        (19, 16, 1, 1, BLUE),
    ]
    return expected_fb(20, 17, ops)


def test_trle():
    fb = framebuffer.Framebuffer(20, 17)
    decoders.decode_trle(io.BytesIO(_trle_tiles()), Rect(0, 0, 20, 17), fb)
    assert fb.data == _trle_expected()


def test_trle_palette_rle_and_reuse():
    fb = framebuffer.Framebuffer(32, 2)
    c_red, c_blue = cpixel(255, 0, 0), cpixel(0, 0, 255)
    data = b""
    # Tile 1 16x2: palette RLE with 2 colours: 20 red, 1 blue, 11 red
    data += bytes([130]) + c_red + c_blue
    data += bytes([0x80, 19, 1, 0x80, 10])
    # Tile 2 16x2: reuse palette, packed (127). 1 bit per pixel.
    data += bytes([127]) + b"\x0f\x0f" + b"\xf0\xf0"
    decoders.decode_trle(io.BytesIO(data), Rect(0, 0, 32, 2), fb)
    assert fb.data == expected_fb(
        32,
        2,
        [
            (0, 0, 16, 2, RED),
            (4, 1, 1, 1, BLUE),
            (16, 0, 16, 2, RED),
            (20, 0, 4, 1, BLUE),
            (28, 0, 4, 1, BLUE),
            (16, 1, 4, 1, BLUE),
            (24, 1, 4, 1, BLUE),
        ],
    )


def test_trle_palette_4_and_16_colours():
    fb = framebuffer.Framebuffer(5, 1)
    colours = [cpixel(i * 10, i * 15, i * 16) for i in range(16)]
    # 3 colour palette, 2 bits per pixel: indices 0 1 2 1 0
    data = bytes([3]) + b"".join(colours[:3]) + bytes([0b00011001, 0b00000000])
    decoders.decode_trle(io.BytesIO(data), Rect(0, 0, 5, 1), fb)
    assert fb.data == b"".join(colours[i] + b"\x00" for i in (0, 1, 2, 1, 0))

    # 16 colour palette, 4 bits per pixel: indices 15 3 7 0 9
    data = bytes([16]) + b"".join(colours) + bytes([0xF3, 0x70, 0x90])
    decoders.decode_trle(io.BytesIO(data), Rect(0, 0, 5, 1), fb)
    assert fb.data == b"".join(colours[i] + b"\x00" for i in (15, 3, 7, 0, 9))


def test_trle_invalid_subencoding():
    fb = framebuffer.Framebuffer(4, 4)
    with pytest.raises(errors.ProtocolError):
        decoders.decode_trle(io.BytesIO(bytes([50])), Rect(0, 0, 4, 4), fb)


def test_zrle_does_not_allow_palette_reuse():
    fb = framebuffer.Framebuffer(68, 4)
    decoder = decoders.ZRLEDecoder()
    compressor = zlib.compressobj()
    # 64x4 packed palette tile (8 bytes per row) then a 127 tile
    data = bytes([2]) + cpixel(1, 2, 3) + cpixel(4, 5, 6) + b"\x00" * 32
    data += bytes([127])
    payload = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
    with pytest.raises(errors.ProtocolError):
        decoder.decode(
            io.BytesIO(struct.pack("!I", len(payload)) + payload),
            Rect(0, 0, 68, 4),
            fb,
        )


def test_zrle():
    # 70x3 rectangle: tiles are 64x3 and 6x3
    fb = framebuffer.Framebuffer(70, 3)
    decoder = decoders.ZRLEDecoder()
    compressor = zlib.compressobj()
    data = bytes([1]) + cpixel(255, 0, 0)  # 64x3 solid red
    # 6x3 palette RLE: 17 blue then 1 green
    data += bytes([130]) + cpixel(0, 0, 255) + cpixel(0, 255, 0)
    data += bytes([0x80, 16, 1])
    payload = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
    decoder.decode(
        io.BytesIO(struct.pack("!I", len(payload)) + payload),
        Rect(0, 0, 70, 3),
        fb,
    )
    assert fb.data == expected_fb(
        70,
        3,
        [(0, 0, 64, 3, RED), (64, 0, 6, 3, BLUE), (69, 2, 1, 1, GREEN)],
    )


def test_zrle_long_run():
    # A run longer than 255 needs multiple length bytes
    fb = framebuffer.Framebuffer(64, 64)
    decoder = decoders.ZRLEDecoder()
    compressor = zlib.compressobj()
    run = 64 * 64 - 1  # encoded as 255, 255, ..., remainder
    lengths = bytes([255] * (run // 255) + [run % 255])
    data = bytes([128]) + cpixel(0, 0, 255) + lengths
    payload = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
    decoder.decode(
        io.BytesIO(struct.pack("!I", len(payload)) + payload),
        Rect(0, 0, 64, 64),
        fb,
    )
    assert fb.data == BLUE * 64 * 64


def test_cursor():
    rect = Rect(1, 2, 3, 2)
    pixels = RED + GREEN + BLUE + WHITE + BLACK + RED
    mask = bytes([0b10100000, 0b01000000])
    rgba = decoders.decode_cursor(io.BytesIO(pixels + mask), rect)
    assert rgba == bytes(
        [
            *(255, 0, 0, 255),
            *(0, 255, 0, 0),
            *(0, 0, 255, 255),
            *(255, 255, 255, 0),
            *(0, 0, 0, 255),
            *(255, 0, 0, 0),
        ]
    )
