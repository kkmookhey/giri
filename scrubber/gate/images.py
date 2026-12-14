"""Check the actual image artifacts, including pixels outside the intended masks."""

from collections import Counter
from dataclasses import replace

from .. import ocr
from ..ocr.redact import lettering, masks
from ..rules import MAIL, check_cards
from ..structure import normalize


def expected_words(scan, trace):
    """Determine the surviving characters directly from offsets, without any boxes."""
    hidden = set()
    for event, _ in trace:
        if event["block"] == scan.block:
            hidden.update(range(event["start"], event["end"]))
    start = 0
    for line in scan.scan.lines:
        for word in line.words:
            offsets = range(word.start, word.end)
            kept = [line.text[i] for i in offsets if start + i not in hidden]
            if scan.scan.engine == "bitmap" or len(kept) == len(offsets):
                yield "".join(kept)
        start += len(line.text) + 1


def verify_image(raw, source, trace, vault):
    before = source.page
    after = ocr.decode(raw)
    if (before.width, before.height, before.channels) != (
        after.width,
        after.height,
        after.channels,
    ):
        raise ValueError()
    if raw != ocr.encode(after):
        raise ValueError()  # Reject metadata, alternate streams or trailing bytes.
    # Repeat recognition on source pixels before trusting the model's word geometry.
    fresh = ocr.read(before)
    if fresh != source.scan:
        raise ValueError()
    text = ocr.validate(before, fresh)
    check_cards(text)
    original = bytearray(before.pixels)
    residual = bytearray(after.pixels)
    bg = Counter(before.pixels[:: before.channels]).most_common(1)[0][0]
    plan = masks(replace(source, scan=fresh), trace)
    for mask in plan:
        # Check all pixels directly instead of comparing with the producer's PNG.
        ink = bytearray(mask.box[2] * mask.box[3])
        for x, y, w, h in lettering(mask):
            for j in range(y, y + h):
                offset = (j - mask.box[1]) * mask.box[2] + x - mask.box[0]
                ink[offset : offset + w] = b"\xff" * w
        for i, row in enumerate(before.rows(mask.box)):
            strip = ink[i * mask.box[2] : (i + 1) * mask.box[2]]
            for channel in range(before.channels):
                if after.pixels[row.start + channel : row.stop : before.channels] != strip:
                    raise ValueError()
            # Verified solid rectangles and labels cannot contain source ink.
            # Remove them for residual OCR so the mask isn't read as handwriting.
            residual[row] = original[row] = bytes([bg]) * (row.stop - row.start)
    if residual != original:
        raise ValueError()
    page = replace(after, pixels=bytes(residual))
    expected = "".join(expected_words(source, trace))
    if max(residual) - min(residual) < 40:
        if expected or not plan:
            raise ValueError()
        return
    remaining = ocr.validate(page, ocr.read(page))
    if "".join(remaining.split()) != expected:
        raise ValueError()
    check_cards(remaining)
    for mail in MAIL.finditer(remaining):
        if normalize(mail[0]) not in vault.config.get("mailbox_allowlist", ()):
            raise ValueError()
    for event, _ in trace:
        if event["block"] == source.block:
            value = text[event["start"] : event["end"]]
            if len(value.strip()) >= 3 and normalize(value) in normalize(remaining):
                raise ValueError()
