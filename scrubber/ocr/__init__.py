"""Word-level OCR on source pixels. Uncertain imagery stops the whole file."""

import math
from dataclasses import dataclass, replace

from ..model import Block, Reject, Source
from ..rules import check_cards
from . import bitmap, paddle
from .codec import Page
from .codec import decode as decode
from .codec import encode as encode
from .layout import layout
from .types import Scan

FLOOR = 0.80


def read(page):
    bg, binary, bands = layout(page)
    lines = bitmap.recognize(page.width, binary, bands)
    if lines:
        return Scan("bitmap", lines)
    try:
        return Scan("paddleocr", paddle.recognize(page, bg, bands))
    except Reject as error:
        raise Reject(error.reason, 2) from None
    except TimeoutError:
        raise
    except Exception:
        raise Reject("model_error", 2) from None


def validate(page, scan):
    if not scan.lines:
        raise Reject("ocr_low_confidence", 2)
    for line in scan.lines:
        at = 0
        if not line.words or not line.text.strip() or "\n" in line.text:
            raise Reject("ocr_low_confidence", 2)
        for word in line.words:
            x, y, w, h = word.box
            if (
                not math.isfinite(word.confidence)
                or not FLOOR <= word.confidence <= 1
                or any(type(v) is not int for v in (x, y, w, h, word.start, word.end))
                or not at <= word.start < word.end <= len(line.text)
                or line.text[at : word.start].strip()
                or not line.text[word.start : word.end].strip()
                or min(x, y) < 0
                or min(w, h) < 1
                or x + w > page.width
                or y + h > page.height
            ):
                raise Reject("ocr_low_confidence", 2)
            at = word.end
        if line.text[at:].strip():
            raise Reject("ocr_low_confidence", 2)
    return "\n".join(line.text for line in scan.lines)


@dataclass(frozen=True, repr=False)
class Scanned:
    page: Page
    scan: Scan
    block: int


def expand(document):
    blocks = list(document.blocks)
    scans = []
    total = 0
    for i, ref in enumerate(document.images, 1):
        if not ref.data:
            raise Reject("ocr_low_confidence", 2)
        page = decode(ref.data)
        total += len(page.pixels)
        if total > 100_000_000:
            raise Reject("too_large", 2)
        scan = read(page)
        text = validate(page, scan)
        check_cards(text)
        scans.append(Scanned(page, scan, len(blocks)))
        blocks.append(Block("ocr", text, Source(f"image-{i}", ref.source.page or i)))
    return replace(document, blocks=tuple(blocks)), tuple(scans)
