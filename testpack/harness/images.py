"""Independent pixel inspection for the original synthetic answer key."""

from testpack.formats import inspect_fixture
from testpack.raster import area, coverage, decode, read_text


class Pixels:
    def __init__(self, item, result):
        self.original = inspect_fixture(item.name, item.data)[1]
        self.pages = result.images
        self.markdown = result.text
        self.valid = len(self.pages) == len(self.original) > 0
        self.transcript = ""
        if self.valid:
            try:
                self.transcript = "\n".join(read_text(page) for page in self.pages)
                for number, (before, after) in enumerate(
                    zip(self.original, self.pages, strict=True), 1
                ):
                    self.valid &= (
                        decode(before)[:2] == decode(after)[:2]
                        and self.markdown.count(f"](image-{number}.png)") == 1
                    )
            except ValueError:
                self.valid = False

    def covered(self, plant):
        if not self.valid:
            return False
        p = plant["where"]["page"] - 1
        return (
            coverage(self.original[p], self.pages[p], plant["where"]["bbox"]) >= 0.99
            and plant["value"].casefold() not in self.transcript.casefold()
        )

    def preserved(self, plant):
        if not self.valid:
            return False
        p = plant["where"]["page"] - 1
        box = plant["where"]["bbox"]
        w, h, original = decode(self.original[p])
        after = decode(self.pages[p])[2]
        return (
            coverage(self.original[p], self.pages[p], box, preservation=True) <= 0.05
            and plant["value"] in self.markdown
            and plant["value"] in self.transcript
            and all(original[r] == after[r] for r in area(w, h, box))
        )


def print_pixels(before, after):
    """Independent source-coordinate checks for the two proportional print controls."""
    if (before.width, before.height, before.channels) != (740, 205, 3) or (
        after.width,
        after.height,
        after.channels,
    ) != (740, 205, 3):
        return False
    # Hand-measured rectangles around the owner and email. Test the original
    # ink, then require an opaque field spanning each entire sensitive region.
    for left, top, right, bottom in ((147, 35, 321, 61), (164, 95, 447, 127)):
        rows = list(before.rows((left, top, right - left, bottom - top)))
        if not any(min(before.pixels[r]) < 100 for r in rows):
            return False
        if any(any(after.pixels[r]) for r in rows):
            return False
    for rect in ((0, 0, 140, 80), (0, 80, 157, 60), (0, 140, 740, 65)):
        if any(before.pixels[r] != after.pixels[r] for r in before.rows(rect)):
            return False
    return True


def print_controls(seed):
    """Exercise both native graphs separately from the bitmap pack, with disk checks."""
    import tempfile
    from pathlib import Path

    from scrubber import ocr
    from scrubber.interface import Evidence
    from scrubber.pipeline import Pipeline
    from testpack.pack import digest

    from .run import comparable
    from .scoring import TOKEN, add, rate
    from .text import observe

    fixtures = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
    org = "eng-print"
    samples = [
        Evidence(org, "print." + ext, (fixtures / ("print." + ext)).read_bytes())
        for ext in ("png", "jpg")
    ]
    checked = rate()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pipe = Pipeline(
            root,
            dict(engagement_id=org, synthetic=True),
            bytes.fromhex(digest(f"{seed}:print".encode())),
        )
        pipe.prepare(samples, milestone="m4")
        first = None
        for item in samples:
            page = ocr.decode(item.data)
            result = observe(root, item, pipe.run(item), "m4")
            replay = observe(root, item, pipe.run(item), "m4")
            hits = [m[0] for m in TOKEN.finditer(result.text)]
            if first is None:
                first = hits
            add(
                checked,
                not result.reason
                and ocr.read(page).engine == "paddleocr"
                and comparable(result) == comparable(replay)
                and len(result.images) == 1
                and print_pixels(page, ocr.decode(result.images[0]))
                and len(hits) == 2
                and hits == first
                and "Owner: [PERSON_" in result.text
                and "Contact: [EMAIL_" in result.text
                and "Review date: 2026-10-12" in result.text
                and not any(
                    value in result.text.lower() for value in ("mira", "collins", "example.org")
                ),
            )
    return checked
