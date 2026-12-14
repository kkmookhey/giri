"""Measure visible ink independently of any model detections."""

from collections import Counter

from ..model import Reject


def runs(active):
    start = None
    for i, on in enumerate(active):
        if on and start is None:
            start = i
        if not on and start is not None:
            yield start, i
            start = None
    if start is not None:
        yield start, i + 1


def unexplained(page, gray, background, groups):
    """Look for low-contrast text outside antialiased edges of strong strokes."""

    # JPEG chroma noise can reach several levels outside letter boundaries.
    planes = [(gray, 4)]
    if page.channels == 3:
        planes.extend((page.pixels[k::3], 6) for k in range(3))
    for values, limit in planes:
        if values is not gray:
            background = Counter(values[:: max(1, len(values) // 100_000)]).most_common(1)[0][0]
        faint = bytes(
            int(limit <= abs(i - background) and (values is not gray or abs(i - background) < 40))
            for i in range(256)
        )
        weak = bytearray(values.translate(faint))
        if 1 not in weak:
            continue
        for top, bottom, cols in groups:
            for a, b in cols:
                left, right = max(0, a - 3), min(page.width, b + 3)
                for j in range(max(0, top - 3), min(page.height, bottom + 3)):
                    offset = j * page.width
                    weak[offset + left : offset + right] = bytes(right - left)
        if weak.count(1) > 16:
            return True
    return False


def layout(page):
    w = page.width
    gray = page.gray()
    # Sample the whole surface, not a particular corner or a fixed palette.
    background = Counter(gray[:: max(1, len(gray) // 100_000)]).most_common(1)[0][0]
    if max(abs(max(gray) - background), abs(min(gray) - background)) < 48:
        raise Reject("ocr_low_confidence", 2)
    binary = gray.translate(bytes(int(abs(i - background) >= 40) for i in range(256)))
    bands = list(runs(1 in binary[i : i + w] for i in range(0, len(binary), w)))
    if not bands or len(bands) > 2048:
        raise Reject("ocr_low_confidence", 2)
    groups = []
    for a, b in bands:
        if b - a > 2**10:
            raise Reject("ocr_low_confidence", 2)
        rows = [binary[i : i + w] for i in range(a * w, b * w, w)]
        cols = list(runs(any(col) for col in zip(*rows, strict=True)))
        height = b - a
        for x, end in cols:
            width = end - x
            # Uninterrupted wide strokes and substantial non-text regions require
            # manual review. This classifies document layout, not face identity.
            if height >= 28 and width > height * 2:
                raise Reject("handwriting", 2)
            if height >= 40 and width >= height * 0.85:
                raise Reject("person_image", 2)
        groups.append((a, b, cols))
    if unexplained(page, gray, background, groups):
        raise Reject("ocr_low_confidence", 2)
    return background, binary, groups
