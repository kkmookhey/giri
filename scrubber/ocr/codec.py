"""Strict still-image boundaries. Never forward an input stream or any metadata."""

import ctypes as c
import struct
import zlib
from dataclasses import dataclass, field
from functools import cache

from ..model import MAX_BYTES, Reject
from ..ner.native import DEPS

PNG = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 16_000_000
Box = tuple[int, int, int, int]


def dimensions(width, height, channels):
    if width <= 0 or height <= 0 or channels not in (1, 3):
        raise Reject("unsupported_type", 2)
    if max(width, height) > 2**14 or width * height > MAX_PIXELS:
        raise Reject("too_large", 2)


@dataclass(frozen=True)
class Page:
    width: int
    height: int
    pixels: bytes = field(repr=False)
    channels: int = 1

    def __post_init__(self):
        dimensions(self.width, self.height, self.channels)
        if len(self.pixels) != self.width * self.height * self.channels:
            raise Reject("convert_failed", 2)

    def rows(self, box):
        x, y, w, h = box
        if min(x, y) < 0 or min(w, h) < 1 or x + w > self.width or y + h > self.height:
            raise Reject("ocr_low_confidence", 2)
        for j in range(y, y + h):
            start = (j * self.width + x) * self.channels
            yield slice(start, start + w * self.channels)

    def crop(self, box):
        return Page(box[2], box[3], b"".join(self.pixels[r] for r in self.rows(box)), self.channels)

    def gray(self):
        if self.channels == 1:
            return self.pixels
        pixels = self.pixels
        return bytes(
            (r * 77 + g * 150 + b * 29) >> 8
            for r, g, b in zip(pixels[::3], pixels[1::3], pixels[2::3], strict=True)
        )


def check_png(data):
    at = 8
    tags = []
    while at + 12 <= len(data) and len(tags) < 2**12:
        size, tag = struct.unpack_from(">I4s", data, at)
        end = at + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[at + 4 : end]) != int.from_bytes(
            data[end : end + 4], "big"
        ):
            raise Reject("convert_failed", 2)
        if (not tags and tag != b"IHDR") or (tag == b"IHDR" and (tags or size != 13)):
            raise Reject("convert_failed", 2)
        if tag in (b"acTL", b"fcTL", b"fdAT", b"tRNS"):
            raise Reject("unsupported_type", 2)
        if tag == b"IHDR" and (data[at + 16] != 8 or data[at + 17] not in (0, 2, 3)):
            raise Reject("unsupported_type", 2)
        if tag == b"IEND":
            if size or end + 4 != len(data) or b"IDAT" not in tags:
                raise Reject("convert_failed", 2)
            return
        tags.append(tag)
        at = end + 4
    raise Reject("convert_failed", 2)


@cache
def library():
    lib = c.CDLL(str(DEPS / "giri_ort.so"))
    ip = c.POINTER(c.c_int)
    fp = c.POINTER(c.c_float)
    lib.stbi_info_from_memory.argtypes = [c.c_char_p, c.c_int, ip, ip, ip]
    lib.giri_decode.argtypes = [
        c.c_char_p,
        c.c_int,
        c.c_void_p,
        c.c_size_t,
        c.c_int,
        c.c_int,
        c.c_int,
    ]
    lib.giri_resize.argtypes = [
        c.c_char_p,
        c.c_size_t,
        c.c_int,
        c.c_int,
        c.c_int,
        fp,
        c.c_size_t,
        c.c_int,
        c.c_int,
        c.c_int,
        fp,
        fp,
    ]
    lib.giri_vision.argtypes = [
        c.c_void_p,
        fp,
        c.c_size_t,
        c.c_int,
        c.c_int,
        fp,
        c.c_size_t,
        c.POINTER(c.c_int64),
        c.c_size_t,
    ]
    return lib


def decode(data):
    if len(data) > MAX_BYTES:
        raise Reject("too_large", 2)
    if data.startswith(PNG):
        check_png(data)
    elif not (data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")):
        raise Reject("convert_failed", 2)
    w, h, ch = c.c_int(), c.c_int(), c.c_int()
    lib = library()
    if not lib.stbi_info_from_memory(data, len(data), c.byref(w), c.byref(h), c.byref(ch)):
        raise Reject("convert_failed", 2)
    w, h, ch = w.value, h.value, ch.value
    dimensions(w, h, ch)
    output = c.create_string_buffer(w * h * ch)
    if not lib.giri_decode(data, len(data), output, len(output), w, h, ch):
        raise Reject("convert_failed", 2)
    return Page(w, h, output.raw, ch)


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(page):
    header = struct.pack(">IIBBBBB", page.width, page.height, 8, page.channels - 1, 0, 0, 0)
    stride = page.width * page.channels
    payload = b"".join(
        b"\0" + page.pixels[i : i + stride] for i in range(0, len(page.pixels), stride)
    )
    return (
        PNG + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(payload)) + chunk(b"IEND", b"")
    )
