# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Decoders for RFB rectangle encodings (RFC 6143 section 7.7).

Every decoder reads its encoded data from ``reader`` and draws into a
:class:`mado.rfb.framebuffer.Framebuffer`.  Pixels are assumed to be in
:data:`mado.rfb.pixel_format.CLIENT_PIXEL_FORMAT` (32 bpp, little-endian,
depth 24), which the client always requests from the server.  In that
format a compressed pixel (CPIXEL) used by TRLE and ZRLE is the first three
bytes of a pixel.
"""
import io
import struct
import zlib

from mado.rfb import errors
from mado.rfb import framebuffer
from mado.rfb import unsigned32
from mado.rfb import util


BPP = framebuffer.BPP
CPIXEL = 3
PAD = b"\x00"

HEXTILE_RAW = 1
HEXTILE_BACKGROUND_SPECIFIED = 2
HEXTILE_FOREGROUND_SPECIFIED = 4
HEXTILE_ANY_SUBRECTS = 8
HEXTILE_SUBRECTS_COLORED = 16

# Lookup tables that expand one byte of packed palette indices into the
# indices it contains, keyed by bits per index.
_UNPACK = {
    1: [tuple((b >> (7 - i)) & 1 for i in range(8)) for b in range(256)],
    2: [tuple((b >> (6 - 2 * i)) & 3 for i in range(4)) for b in range(256)],
    4: [((b >> 4) & 15, b & 15) for b in range(256)],
}


def cpixels_to_pixels(data, count):
    """Expand ``count`` 3-byte CPIXELs into 4-byte pixels."""
    out = bytearray(count * BPP)
    out[0::4] = data[0::3]
    out[1::4] = data[1::3]
    out[2::4] = data[2::3]
    return out


def _read_cpixels(reader, count):
    data = util.read_exact(reader, count * CPIXEL)
    return [data[i : i + CPIXEL] + PAD for i in range(0, len(data), CPIXEL)]


def _read_u8(reader):
    return util.read_exact(reader, 1)[0]


def _read_run_length(reader):
    length = 1
    while True:
        byte = _read_u8(reader)
        length += byte
        if byte != 255:
            return length


def decode_raw(reader, rect, fb):
    size = rect.width * rect.height * BPP
    pixels = util.read_exact(reader, size)
    fb.put_rect(rect.x, rect.y, rect.width, rect.height, pixels)


def decode_copy_rect(reader, rect, fb):
    src_x, src_y = struct.unpack("!HH", util.read_exact(reader, 4))
    fb.copy_rect(src_x, src_y, rect.x, rect.y, rect.width, rect.height)


def _decode_rre(reader, rect, fb, subrect_format):
    num_subrects = unsigned32.read(reader)
    bg_pixel = util.read_exact(reader, BPP)
    fb.fill_rect(rect.x, rect.y, rect.width, rect.height, bg_pixel)

    coord_size = struct.calcsize(subrect_format)
    subrect_size = BPP + coord_size
    data = util.read_exact(reader, num_subrects * subrect_size)
    for offset in range(0, len(data), subrect_size):
        pixel = data[offset : offset + BPP]
        x, y, w, h = struct.unpack_from(subrect_format, data, offset + BPP)
        fb.fill_rect(rect.x + x, rect.y + y, w, h, pixel)


def decode_rre(reader, rect, fb):
    _decode_rre(reader, rect, fb, "!HHHH")


def decode_corre(reader, rect, fb):
    _decode_rre(reader, rect, fb, "!BBBB")


def decode_hextile(reader, rect, fb):
    bg_pixel = None
    fg_pixel = None
    right = rect.x + rect.width
    bottom = rect.y + rect.height

    for ty in range(rect.y, bottom, 16):
        th = min(16, bottom - ty)
        for tx in range(rect.x, right, 16):
            tw = min(16, right - tx)
            mask = _read_u8(reader)

            if mask & HEXTILE_RAW:
                pixels = util.read_exact(reader, tw * th * BPP)
                fb.put_rect(tx, ty, tw, th, pixels)
                continue

            if mask & HEXTILE_BACKGROUND_SPECIFIED:
                bg_pixel = util.read_exact(reader, BPP)
            if bg_pixel is None:
                raise errors.ProtocolError("Hextile tile without background")
            fb.fill_rect(tx, ty, tw, th, bg_pixel)

            if mask & HEXTILE_FOREGROUND_SPECIFIED:
                fg_pixel = util.read_exact(reader, BPP)

            if not mask & HEXTILE_ANY_SUBRECTS:
                continue

            num_subrects = _read_u8(reader)
            if mask & HEXTILE_SUBRECTS_COLORED:
                size = BPP + 2
                data = util.read_exact(reader, num_subrects * size)
                for offset in range(0, len(data), size):
                    pixel = data[offset : offset + BPP]
                    xy = data[offset + BPP]
                    wh = data[offset + BPP + 1]
                    fb.fill_rect(
                        tx + (xy >> 4),
                        ty + (xy & 15),
                        (wh >> 4) + 1,
                        (wh & 15) + 1,
                        pixel,
                    )
            else:
                if fg_pixel is None:
                    raise errors.ProtocolError(
                        "Hextile subrects without foreground"
                    )
                data = util.read_exact(reader, num_subrects * 2)
                for offset in range(0, len(data), 2):
                    xy = data[offset]
                    wh = data[offset + 1]
                    fb.fill_rect(
                        tx + (xy >> 4),
                        ty + (xy & 15),
                        (wh >> 4) + 1,
                        (wh & 15) + 1,
                        fg_pixel,
                    )


class ZlibDecoder:
    """Zlib encoding.  One zlib stream is used for the whole connection."""

    def __init__(self):
        self.stream = zlib.decompressobj()

    def decode(self, reader, rect, fb):
        length = unsigned32.read(reader)
        pixels = self.stream.decompress(util.read_exact(reader, length))
        expected = rect.width * rect.height * BPP
        if len(pixels) != expected:
            raise errors.ProtocolError(
                f"Zlib rectangle has {len(pixels)} bytes, expected {expected}"
            )
        fb.put_rect(rect.x, rect.y, rect.width, rect.height, pixels)


def _packed_palette(reader, palette, tw, th):
    size = len(palette)
    bits = 1 if size == 2 else 2 if size <= 4 else 4
    row_bytes = (tw * bits + 7) // 8
    data = util.read_exact(reader, row_bytes * th)
    table = _UNPACK[bits]
    rows = []
    for row in range(th):
        indices = []
        for byte in data[row * row_bytes : (row + 1) * row_bytes]:
            indices.extend(table[byte])
        rows.append(b"".join(palette[i] for i in indices[:tw]))
    return b"".join(rows)


def _plain_rle(reader, total):
    parts = []
    count = 0
    while count < total:
        pixel = util.read_exact(reader, CPIXEL) + PAD
        run = _read_run_length(reader)
        parts.append(pixel * run)
        count += run
    if count != total:
        raise errors.ProtocolError("RLE run overflows tile")
    return b"".join(parts)


def _palette_rle(reader, palette, total):
    parts = []
    count = 0
    while count < total:
        index = _read_u8(reader)
        if index & 128:
            run = _read_run_length(reader)
            index &= 127
        else:
            run = 1
        parts.append(palette[index] * run)
        count += run
    if count != total:
        raise errors.ProtocolError("RLE run overflows tile")
    return b"".join(parts)


def _decode_tiles(reader, rect, fb, tile_size, allow_palette_reuse):
    """Shared tile decoder for TRLE and ZRLE (RFC 6143 7.7.5 and 7.7.6)."""
    palette = None
    right = rect.x + rect.width
    bottom = rect.y + rect.height

    for ty in range(rect.y, bottom, tile_size):
        th = min(tile_size, bottom - ty)
        for tx in range(rect.x, right, tile_size):
            tw = min(tile_size, right - tx)
            total = tw * th
            subencoding = _read_u8(reader)

            if subencoding == 0:
                data = util.read_exact(reader, total * CPIXEL)
                fb.put_rect(tx, ty, tw, th, cpixels_to_pixels(data, total))
            elif subencoding == 1:
                pixel = util.read_exact(reader, CPIXEL) + PAD
                fb.fill_rect(tx, ty, tw, th, pixel)
            elif 2 <= subencoding <= 16:
                palette = _read_cpixels(reader, subencoding)
                pixels = _packed_palette(reader, palette, tw, th)
                fb.put_rect(tx, ty, tw, th, pixels)
            elif subencoding == 127 and allow_palette_reuse and palette:
                pixels = _packed_palette(reader, palette, tw, th)
                fb.put_rect(tx, ty, tw, th, pixels)
            elif subencoding == 128:
                fb.put_rect(tx, ty, tw, th, _plain_rle(reader, total))
            elif subencoding == 129 and allow_palette_reuse and palette:
                pixels = _palette_rle(reader, palette, total)
                fb.put_rect(tx, ty, tw, th, pixels)
            elif subencoding >= 130:
                palette = _read_cpixels(reader, subencoding - 128)
                pixels = _palette_rle(reader, palette, total)
                fb.put_rect(tx, ty, tw, th, pixels)
            else:
                raise errors.ProtocolError(
                    f"Invalid tile subencoding: {subencoding}"
                )


def decode_trle(reader, rect, fb):
    _decode_tiles(reader, rect, fb, 16, allow_palette_reuse=True)


class ZRLEDecoder:
    """ZRLE encoding.  One zlib stream is used for the whole connection."""

    def __init__(self):
        self.stream = zlib.decompressobj()

    def decode(self, reader, rect, fb):
        length = unsigned32.read(reader)
        data = self.stream.decompress(util.read_exact(reader, length))
        _decode_tiles(io.BytesIO(data), rect, fb, 64, False)


def decode_cursor(reader, rect):
    """Read a Cursor pseudo-encoding rectangle (RFC 6143 section 7.8.1).

    :returns: the cursor image as RGBA bytes, ``width * height * 4`` long
    """
    count = rect.width * rect.height
    pixels = util.read_exact(reader, count * BPP)
    row_bytes = (rect.width + 7) // 8
    bitmask = util.read_exact(reader, row_bytes * rect.height)

    rgba = bytearray(count * 4)
    rgba[0::4] = pixels[2::4]
    rgba[1::4] = pixels[1::4]
    rgba[2::4] = pixels[0::4]
    alpha = bytearray(count)
    table = _UNPACK[1]
    i = 0
    for row in range(rect.height):
        bits = []
        for byte in bitmask[row * row_bytes : (row + 1) * row_bytes]:
            bits.extend(table[byte])
        for bit in bits[: rect.width]:
            alpha[i] = 255 if bit else 0
            i += 1
    rgba[3::4] = alpha
    return bytes(rgba)
