"""Small, reproducible 5x7 console renderer and pixel reader for synthetic PNGs.

The reader operates on pixels only. It accepts the benchmark's grayscale grid,
not arbitrary screenshots. No text, boxes or font files travel inside a PNG.
"""

import struct
import zlib
from functools import lru_cache

# Original glyphs. Each pair of hex digits encodes one row.
FONT = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .@_:-/+[]()=#",
        """0e11111f111111 1e11111e11111e 0f10101010100f 1e11111111111e
    1f10101e10101f 1f10101e101010 0f10101711110f 1111111f111111
    1f04040404041f 0702020212120c 11121418141211 1010101010101f
    111b1515111111 11191513111111 0e11111111110e 1e11111e101010
    0e11111115120d 1e11111e141211 0f10100e01011e 1f040404040404
    1111111111110e 11111111110a04 1111111515150a 11110a040a1111
    11110a04040404 1f01020408101f 0e11131519110e 040c040404040e
    0e11010204081f 1e01010e01011e 02060a121f0202 1f10101e01011e
    0e10101e11110e 1f010204080808 0e11110e11110e 0e11110f01010e
    00000000000000 00000000000c0c 0e11171716100e 0000000000001f
    00040000000400 0000001f000000 01010204081010 0004041f040400
    0e08080808080e 0e02020202020e 02040808080402 08040202020408
    00001f001f0000 0a0a1f0a1f0a0a""".split(),
        strict=True,
    )
)
BITS = {char: bytes.fromhex(code) for char, code in FONT.items()}
REVERSE = {v: k for k, v in BITS.items()}
SIGNATURE = b"\x89PNG\r\n\x1a\n"
COLS, ROWS = 86, 12


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def png(w, h, pixels):
    raw = b"".join(b"\0" + pixels[i : i + w] for i in range(0, w * h, w))
    return (
        SIGNATURE
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


@lru_cache(maxsize=192)
def decode(data):
    if not data.startswith(SIGNATURE) or len(data) < 57:
        raise ValueError("invalid benchmark image")
    pos, payloads = 8, []
    for tag in (b"IHDR", b"IDAT", b"IEND"):
        size = int.from_bytes(data[pos : pos + 4], "big")
        raw = data[pos + 8 : pos + 8 + size]
        if data[pos : pos + size + 12] != chunk(tag, raw):
            raise ValueError("corrupt benchmark image")
        payloads.append(raw)
        pos += size + 12
    w, h, depth, color, comp, filtering, interlace = struct.unpack(">IIBBBBB", payloads[0])
    if (
        pos != len(data)
        or payloads[2]
        or w * h > 2_000_000
        or not w * h
        or (depth, color, comp, filtering, interlace) != (8, 0, 0, 0, 0)
    ):
        raise ValueError("unsupported benchmark image")
    stream = zlib.decompressobj()
    raw = stream.decompress(payloads[1], (w + 1) * h + 1)
    if not stream.eof or stream.unused_data or len(raw) != (w + 1) * h or any(raw[:: w + 1]):
        raise ValueError("unexpected raster size")
    return w, h, b"".join(raw[i + 1 : i + 1 + w] for i in range(0, len(raw), w + 1))


class Canvas:
    def __init__(self, scale=2, dark=False, faint=False):
        self.scale = scale
        self.width, self.height = COLS * 6 * scale, ROWS * 10 * scale
        self.bg, self.fg = (28, 228) if dark else (244, 32)
        if faint:
            self.fg = self.bg + (6 if dark else -6)
        self.pixels = bytearray([self.bg]) * (self.width * self.height)

    def write(self, col, row, text):
        s = self.scale
        if len(text) + col > COLS or row >= ROWS:
            raise ValueError("outside canvas")
        for n, char in enumerate(text):
            for y, bits in enumerate(BITS[char]):
                line = bytes(self.fg if bits & (16 >> x) else self.bg for x in range(5))
                line = b"".join(bytes([v]) * s for v in line)
                for dy in range(s):
                    i = ((row * 10 + y) * s + dy) * self.width + (col + n) * 6 * s
                    self.pixels[i : i + 5 * s] = line
        return [col * 6 * s, row * 10 * s, (len(text) * 6 - 1) * s, 7 * s]

    def ink(self, face=False):
        # Simple original line art for synthetic routing fixtures.
        def dot(x, y):
            j = y * self.width + x
            self.pixels[j : j + 3] = bytes([self.fg]) * 3

        if face:
            for y in range(-44, 45):
                for x in range(-44, 45):
                    r = x * x + y * y
                    if (
                        1700 < r < 1900
                        or (abs(abs(x) - 16) < 4 and abs(y + 10) < 5)
                        or (450 < r < 570 and y > 9)
                    ):
                        dot(126 + x, 126 + y)
        else:
            import math

            for x in range(240):
                dot(74 + x, int(135 + 14 * math.sin(x / 8) + 6 * math.sin(x / 3) - x / 14))

    def render(self):
        return png(self.width, self.height, self.pixels)


@lru_cache(maxsize=256)
def read_text(data):
    w, h, pixels = decode(data)
    s = w // (6 * COLS)
    if s not in (1, 2, 3) or w != s * 6 * COLS or h != ROWS * 10 * s:
        raise ValueError("unsupported grid")
    bg = pixels[-1]
    foreground = bytes(int(abs(v - bg) > 3) for v in range(256))
    lines = []
    for row in range(ROWS):
        start = row * 10 * s * w
        cells = [
            pixels[start + y * s * w : start + (y * s + 1) * w : s].translate(foreground)
            for y in range(7)
        ]
        if not any(b"\1" in line for line in cells):
            continue
        chars = []
        for x in range(0, 6 * COLS, 6):
            bits = bytes(
                16 * a[x] + 8 * a[x + 1] + 4 * a[x + 2] + 2 * a[x + 3] + a[x + 4] for a in cells
            )
            chars.append(REVERSE.get(bits, "?"))
        lines.append("".join(chars).strip())
    return "\n".join(lines)


def area(w, h, box):
    x, y, dx, dy = box
    if min(x, y) < 0 or min(dx, dy) < 1 or x + dx > w or y + dy > h:
        raise ValueError("invalid box")
    for j in range(y, y + dy):
        yield slice(j * w + x, j * w + x + dx)


def cover(image, boxes):
    w, h, raw = decode(image)
    out = bytearray(raw)
    for box in boxes:
        for line in area(w, h, box):
            out[line] = bytes(box[2])
    return png(w, h, out)


def coverage(original, result, box, *, preservation=False):
    w, h, before = decode(original)
    a, b, after = decode(result)
    if (w, h) != (a, b):
        raise ValueError("resized image")
    if before == after:
        return 0.0
    # Solid black or white mask; synthetic originals reserve both colors.
    counts = [sum(after[line].count(color) for line in area(w, h, box)) for color in (0, 255)]
    # Removal requires a single solid color. For utility, charge every masked pixel.
    masked = sum(counts) if preservation else max(counts)
    return masked / (box[2] * box[3])
