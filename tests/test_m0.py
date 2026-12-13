"""Acceptance tests for the measurement instrument, including its negative controls."""

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from scrubber.baseline import PassThrough
from testpack.generator import generate
from testpack.harness import evaluate
from testpack.pack import digest, load
from testpack.raster import cover, coverage, read_text


class SyntheticPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.path = cls.root / "pack"
        generate(cls.path, 41)
        cls.pack = load(cls.path)

    def test_population_and_reasons(self):
        self.assertEqual(len(self.pack.cases), 310)
        self.assertEqual(len(self.pack.configs), 6)
        self.assertEqual(
            Counter(c.kind for c in self.pack.cases),
            dict(
                console=80,
                access=40,
                config=30,
                policy=25,
                ticket=25,
                hr=20,
                report=20,
                email=20,
                quarantine=15,
                slide=10,
                scan=10,
                database=10,
                archive=5,
            ),
        )
        self.assertEqual(
            {c.reason for c in self.pack.cases if c.reason},
            {
                "card_number",
                "unsupported_type",
                "encrypted",
                "convert_failed",
                "ocr_low_confidence",
                "handwriting",
                "person_image",
                "too_large",
                "archive_limit",
                "leak_scan_failed",
                "model_error",
                "timeout",
            },
        )
        self.assertTrue(all(c.values for c in self.pack.cases if not c.reason))
        self.assertEqual({c.listed for c in self.pack.cases}, {True, False})
        rows = [v for c in self.pack.cases for v in c.values]
        self.assertEqual(len(rows), len({v["id"] for v in rows}))
        self.assertTrue(all(v["where"] and v["value"] for v in rows))
        self.assertTrue(
            {
                "PERSON",
                "EMAIL",
                "USER",
                "EMPID",
                "PHONE",
                "ADDR",
                "DOB",
                "GOVID",
                "ACCT",
                "FIELD",
                "SECRET",
                "CARD",
            }
            <= {v["type"] for v in rows}
        )
        self.assertEqual(
            {v["group"] for v in rows if v["type"] == "PERSON"}, {"Indian", "Arabic", "Western"}
        )
        self.assertEqual(
            {c.kind for c in self.pack.cases if c.reason == "card_number"}
            >= {"database", "console", "config"},
            True,
        )

    def test_seed_controls_all_bytes(self):
        other = self.root / "again"
        generate(other, 41)

        def tree(path):
            return {
                str(f.relative_to(path)): digest(f.read_bytes())
                for f in path.rglob("*")
                if f.is_file()
            }

        self.assertEqual(tree(self.path), tree(other))
        changed = self.root / "changed"
        generate(changed, 433)
        self.assertNotEqual(tree(other)["answers.jsonl"], tree(changed)["answers.jsonl"])
        with self.assertRaises(FileExistsError):
            generate(other, 41)
        with (changed / "answers.jsonl").open("ab") as out:
            out.write(b"\n")
        with self.assertRaises(ValueError):
            load(changed)

    def test_ocr_and_pixel_measurement_are_independent(self):
        case = next(c for c in self.pack.cases if c.kind == "console" and not c.reason)
        image = case.input.data
        name = next(r for r in case.values if r["type"] == "PERSON")
        box = name["where"]["bbox"]
        self.assertIn(name["value"], read_text(image))
        self.assertEqual(coverage(image, image, box), 0)
        masked = cover(image, [box])
        self.assertEqual(coverage(image, masked, box), 1)
        self.assertNotIn(name["value"], read_text(masked))

    def test_pass_through_reports_actual_failure(self):
        report = evaluate(self.pack, PassThrough)
        self.assertFalse(report["passed"])
        self.assertGreater(report["leak"]["leaked"], 0)
        self.assertEqual(report["leak"]["cards"]["correct"], 0)
        self.assertGreater(report["utility"]["survival"]["correct"], 0)
        self.assertLess(report["utility"]["outcomes"]["correct"], 310)
        self.assertEqual(report["utility"]["joins"]["total"], 30)
        self.assertEqual(report["leak"]["reviewer_added"], 0)
        self.assertTrue(report["checks"]["deterministic"])
        self.assertTrue(report["checks"]["log_clean"])
        self.assertNotIn(self.pack.cases[0].values[0]["value"], json.dumps(report))

    def test_all_raw_plants_are_present_in_the_unchanged_projection(self):
        from testpack.harness.scoring import View, normalized

        for c in self.pack.cases:
            view = View(c, PassThrough().run(c.input))
            corpus = normalized(view.artifacts)
            for v in c.values:
                self.assertTrue(normalized(v["value"]) in corpus, v["id"])

    def test_monochrome_conversion_does_not_count_as_masking(self):
        from testpack.raster import decode, png

        c = self.pack.cases[0]
        v = c.values[0]
        w, h, pixels = decode(c.input.data)
        binary = png(w, h, pixels.translate(bytes(255 if v > 128 else 0 for v in range(256))))
        self.assertIn(v["value"], read_text(binary))
        self.assertLess(coverage(c.input.data, binary, v["where"]["bbox"]), 0.99)
