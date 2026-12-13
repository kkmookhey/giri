"""Calibrate the scorer directly with known artifacts. Never part of the candidate.

These test doubles deliberately have the answer key. They cannot be selected by
the CLI and never write clean output. They check the evaluator in both directions.
"""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from scrubber.interface import Result
from testpack.formats import inspect_fixture, table_text
from testpack.generator import generate
from testpack.harness.joins import compare, table
from testpack.harness.scoring import score
from testpack.pack import load
from testpack.raster import cover


def expected_artifact(case):
    if case.reason:
        return Result(reason=case.reason)
    original = case.input
    text, images = inspect_fixture(original.name, original.data)
    name = original.name
    lines = text.splitlines()
    rows = table(text) if name.endswith((".csv", ".xlsx")) else []
    boxes = []
    events = []
    for plant in case.values:
        if plant["class"] != "must_remove":
            continue
        where = plant["where"]
        if {"revision", "metadata", "comment"} & where.keys() or where.get("sheet") == "History":
            continue
        if where.get("col") == "Private note":
            continue
        events.append((where, "rules"))
        identity = plant.get("identity", 100 + int(plant["id"].split("-")[1]))
        num = int(original.engagement[-2:]) * 100000 + identity
        suffix = ":" + plant["email_class"] if "email_class" in plant else ""
        token = f"[{plant['type']}_{num}{suffix}]"
        if "col" in where:
            rows[where["row"] - 2][where["col"]] = token
        elif "bbox" in where:
            boxes.append(where["bbox"])
            text = text.replace(plant["value"], token)
        elif "filename" in where:
            name = name.replace(plant["value"], token)
        else:
            i = where["line"] - 1
            value = plant["value"]
            if "\n" in value:
                first, last = value.split("\n")
                lines[i] = lines[i].replace(first, token)
                lines[i + 1] = lines[i + 1].replace(last, "")
            else:
                lines[i] = lines[i].replace(value, token)
    if rows:
        cols = [k for k in rows[0] if k != "Private note"]
        text = table_text([cols] + [[row[k] for k in cols] for row in rows])
    elif boxes:
        images = (cover(images[0], boxes),)
    else:
        text = "\n".join(lines)
    return Result(text=text, paths=(name,), images=images, detections=tuple(events))


class Calibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "known"
            generate(root, 514)
            cls.pack = load(root)
        cls.good = [expected_artifact(c) for c in cls.pack.cases]

    def measured(self, results):
        return score(
            self.pack, results, "", {}, set(self.pack.configs), compare(self.pack, results)
        )

    def test_independent_known_output_can_pass(self):
        report = self.measured(self.good)
        self.assertEqual(report["leak"]["leaked"], 0)
        self.assertTrue(report["passed"], report["marks"])
        self.assertEqual(
            report["leak"]["first_found"]["rules"]["total"],
            sum(len(r.detections) for r in self.good),
        )

    def test_no_blanket_quarantine(self):
        r = self.measured([Result(reason="timeout") for c in self.pack.cases])
        self.assertFalse(r["passed"])
        self.assertEqual(r["utility"]["outcomes"]["correct"], 1)
        self.assertEqual(r["utility"]["survival"]["correct"], 0)
        self.assertEqual(r["utility"]["joins"]["correct"], 0)

    def test_swapping_active_accounts_breaks_audit_answer(self):
        broken = self.good.copy()
        org = self.pack.cases[0].input.engagement
        for i, c in enumerate(self.pack.cases):
            if c.kind == "access" and c.input.engagement == org:
                rows = table(broken[i].text)
                rows[0]["Status"], rows[1]["Status"] = rows[1]["Status"], rows[0]["Status"]
                text = table_text([rows[0].keys()] + [r.values() for r in rows])
                broken[i] = replace(broken[i], text=text)
        check = compare(self.pack, broken)["questions"]["active_leavers"]
        self.assertEqual(check, {"correct": 5, "total": 6})

    def test_ocr_catches_text_outside_an_already_covered_box(self):
        from testpack.raster import Canvas, decode, png

        changed = self.good.copy()
        case = self.pack.cases[0]
        person = case.values[0]
        c = Canvas(1)
        c.write(1, 11, person["value"])
        w, h, data = decode(changed[0].images[0])
        last = (h - 10) * w
        altered = png(w, h, data[:last] + c.pixels[last:])
        changed[0] = replace(changed[0], images=(altered,))
        result = self.measured(changed)
        self.assertIn(person["id"], result["leak"]["leaked_ids"])
        self.assertTrue(result["marks"]["images"])
        self.assertFalse(result["passed"])

    def test_reviewer_is_only_credited_for_new_spans(self):
        changed = self.good.copy()
        r = changed[0]
        prior = r.detections[0][0]
        extra = r.detections[1][0]
        changed[0] = replace(
            r,
            detections=(
                r.detections[0],
                (prior, "reviewer"),
                (extra, "reviewer"),
                *r.detections[2:],
            ),
        )
        self.assertEqual(self.measured(changed)["leak"]["reviewer_added"], 1)

    def test_control_codes_do_not_collide_with_retained_number_ranges(self):
        import re

        for seed in (0, 9829):
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "new"
                generate(p, seed)
                pack = load(p)
            code = next(
                v["value"] for c in pack.cases for v in c.values if v["type"] == "CARD_DATA"
            )
            matcher = re.compile(r"(?<!\d)" + code + r"(?!\d)")
            self.assertFalse(
                any(
                    matcher.search(c.input.name)
                    or any(
                        matcher.search(v["value"]) for v in c.values if v["class"] == "must_survive"
                    )
                    for c in pack.cases
                )
            )

    def test_correct_quarantine_cannot_hide_a_card_in_another_manifest(self):
        card = next(v["value"] for c in self.pack.cases for v in c.values if v["type"] == "CARD")
        bad = self.good.copy()
        bad[0] = replace(bad[0], manifest={"unexpected": {"label": card}})
        report = self.measured(bad)
        self.assertEqual(report["leak"]["cards"]["correct"], 6)
        self.assertGreater(report["leak"]["leaked"], 0)
        self.assertFalse(report["passed"])

    def test_recovered_ocr_text_also_blocks_the_image_check(self):
        from testpack.raster import Canvas, decode, png

        bad = self.good.copy()
        plant = self.pack.cases[0].values[0]
        canvas = Canvas(1)
        canvas.write(1, 11, plant["value"])
        w, h, data = decode(bad[0].images[0])
        last = (h - 10) * w
        bad[0] = replace(bad[0], images=(png(w, h, data[:last] + canvas.pixels[last:]),))
        report = self.measured(bad)
        self.assertFalse(report["checks"]["image_text_clean"])

    def test_manifest_escaping_cannot_conceal_a_secret(self):
        bad = self.good.copy()
        value = next(
            v["value"]
            for c in self.pack.cases
            for v in c.values
            if v["type"] == "PERSON" and "\n" in v["value"]
        )
        bad[0] = replace(bad[0], manifest={"detail": value})
        self.assertGreater(self.measured(bad)["leak"]["leaked"], 0)

    def test_plain_text_card_in_unrelated_output(self):
        card = next(
            v["value"]
            for c in self.pack.cases
            if c.kind == "config"
            for v in c.values
            if v["type"] == "CARD"
        )
        bad = self.good.copy()
        bad[0] = replace(bad[0], manifest={"unexpected": {"label": card}})
        self.assertFalse(self.measured(bad)["passed"])
