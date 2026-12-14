"""Map verified Unicode offsets to pixels. Only fresh opaque PNGs leave this module."""

from dataclasses import dataclass, replace

from ..model import Reject
from .bitmap import STROKES
from .codec import Box, encode


@dataclass(frozen=True)
class Mask:
    box: Box
    token: str


def masks(scan, trace):
    """Cover all words touched by each span, including inter-word whitespace."""
    plan = []
    for event, _ in trace:
        if event["block"] != scan.block:
            continue
        start, end = event["start"], event["end"]
        covered = 0
        offset = 0
        expected = 0
        for line in scan.scan.lines:
            a, b = max(0, start - offset), min(len(line.text), end - offset)
            offset += len(line.text) + 1
            if b <= a:
                continue
            expected += sum(not c.isspace() for c in line.text[a:b])
            boxes = []
            for word in line.words:
                left, right = max(word.start, a), min(word.end, b)
                if right <= left:
                    continue
                covered += sum(not c.isspace() for c in line.text[left:right])
                x, y, w, h = word.box
                length = word.end - word.start
                if scan.scan.engine == "bitmap" and length > 1:
                    # Verified fixed-pitch glyphs permit exact intra-word masks.
                    scale = h // 7
                    pitch = (w - 5 * scale) // (length - 1)
                    x += (left - word.start) * pitch
                    w = (right - left - 1) * pitch + 5 * scale
                boxes.append((x, y, x + w, y + h))
            if boxes:
                x = min(v[0] for v in boxes)
                y = min(v[1] for v in boxes)
                plan.append(
                    Mask(
                        (x, y, max(v[2] for v in boxes) - x, max(v[3] for v in boxes) - y),
                        event["token"],
                    )
                )
        if not expected or covered != expected or start < 0 or end > offset - 1:
            raise Reject("ocr_low_confidence", 2)
    return tuple(plan)


def lettering(mask):
    """An opaque black field, with the token at source text size only if it fits."""
    x, y, w, h = mask.box
    label = mask.token
    scale = max(1, h // 7)
    if any(c not in STROKES for c in label) or (6 * len(label) - 1) * scale > w or 7 * scale > h:
        return
    for i, char in enumerate(label):
        for row, bits in enumerate(STROKES[char]):
            for col in range(5):
                if bits & (16 >> col):
                    yield x + (6 * i + col) * scale, y + row * scale, scale, scale


def render(scan, trace):
    page = scan.page
    result = bytearray(page.pixels)
    for mask in masks(scan, trace):
        for row in page.rows(mask.box):
            result[row] = bytes(row.stop - row.start)
        for region in lettering(mask):
            for row in page.rows(region):
                result[row] = b"\xff" * (row.stop - row.start)
    return encode(replace(page, pixels=bytes(result)))
