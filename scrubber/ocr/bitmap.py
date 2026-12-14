"""Lossless fixed-pitch terminal OCR and token lettering at source resolution.

Supported font styles are represented by their seven scanlines. Accept a line
only if all ink can be reconstructed exactly at one pitch, scale and origin.
"""

from .types import Line, Word

# Uppercase dot-matrix strokes, five pixels wide. No words or layout information.
STROKES = {
    "A": (14, 17, 17, 31, 17, 17, 17),
    "B": (30, 17, 17, 30, 17, 17, 30),
    "C": (15, 16, 16, 16, 16, 16, 15),
    "D": (30, 17, 17, 17, 17, 17, 30),
    "E": (31, 16, 16, 30, 16, 16, 31),
    "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (15, 16, 16, 23, 17, 17, 15),
    "H": (17, 17, 17, 31, 17, 17, 17),
    "I": (31, 4, 4, 4, 4, 4, 31),
    "J": (7, 2, 2, 2, 18, 18, 12),
    "K": (17, 18, 20, 24, 20, 18, 17),
    "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17),
    "N": (17, 25, 21, 19, 17, 17, 17),
    "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (30, 17, 17, 30, 16, 16, 16),
    "Q": (14, 17, 17, 17, 21, 18, 13),
    "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30),
    "T": (31, 4, 4, 4, 4, 4, 4),
    "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4),
    "W": (17, 17, 17, 21, 21, 21, 10),
    "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4),
    "Z": (31, 1, 2, 4, 8, 16, 31),
    "0": (14, 17, 19, 21, 25, 17, 14),
    "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 2, 4, 8, 31),
    "3": (30, 1, 1, 14, 1, 1, 30),
    "4": (2, 6, 10, 18, 31, 2, 2),
    "5": (31, 16, 16, 30, 1, 1, 30),
    "6": (14, 16, 16, 30, 17, 17, 14),
    "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14),
    "9": (14, 17, 17, 15, 1, 1, 14),
    " ": (0,) * 7,
    ".": (0, 0, 0, 0, 0, 12, 12),
    "@": (14, 17, 23, 23, 22, 16, 14),
    "_": (0, 0, 0, 0, 0, 0, 31),
    ":": (0, 4, 0, 0, 4, 0, 0),
    "-": (0, 0, 0, 31, 0, 0, 0),
    "/": (1, 1, 2, 4, 8, 16, 16),
    "+": (0, 4, 4, 31, 4, 4, 0),
    "[": (14, 8, 8, 8, 8, 8, 14),
    "]": (14, 2, 2, 2, 2, 2, 14),
    "(": (2, 4, 8, 8, 8, 4, 2),
    ")": (8, 4, 2, 2, 2, 4, 8),
    "=": (0, 0, 31, 0, 31, 0, 0),
    "#": (10, 10, 31, 10, 31, 10, 10),
}


def pattern(rows):
    return tuple(bytes(int(bool(row & (16 >> i))) for i in range(5)) for row in rows)


GLYPHS = {pattern(v): k for k, v in STROKES.items()}


GLYPHS[pattern((0, 4, 0, 0, 0, 4, 0))] = ":"


def recognize(width, binary, bands):
    import re

    lines = []
    for top, bottom, cols in bands:
        scale, extra = divmod(bottom - top, 7)
        if extra or not scale:
            return None
        rows = [binary[j * width : (j + 1) * width] for j in range(top, bottom)]
        if any(r != rows[i // scale * scale] for i, r in enumerate(rows)):
            return None
        left, right = cols[0][0], cols[-1][1]
        options = set()
        for inset in range(5):
            x = left - scale * inset
            if x < 0:
                continue
            strips = [r[x : right + 5 * scale] for r in rows[::scale]]
            if any(r != b"".join(bytes([v]) * scale for v in r[::scale])[: len(r)] for r in strips):
                continue
            compact = [r[::scale] + bytes(8) for r in strips]
            for pitch in (6, 7, 8):
                decoded = []
                for pos in range(0, (right - x + scale - 1) // scale, pitch):
                    glyph = GLYPHS.get(tuple(r[pos : pos + 5] for r in compact))
                    if glyph is None or any(1 in r[pos + 5 : pos + pitch] for r in compact):
                        break
                    decoded.append(glyph)
                else:
                    text = "".join(decoded)
                    if not text.strip() or x + ((len(text) - 1) * pitch + 5) * scale > width:
                        continue
                    words = tuple(
                        Word(
                            m.start(),
                            m.end(),
                            (
                                x + pitch * scale * m.start(),
                                top,
                                ((len(m[0]) - 1) * pitch + 5) * scale,
                                7 * scale,
                            ),
                            1.0,
                        )
                        for m in re.finditer(r"\S+", text)
                    )
                    options.add(Line(text, words))
        if len(options) != 1:
            return None
        lines.append(options.pop())
    return tuple(lines)
