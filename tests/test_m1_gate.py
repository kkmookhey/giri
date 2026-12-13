"""Failure calibration of the M1 gate and independent checks on the final output."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from scrubber import gate
from scrubber.export import Markdown
from scrubber.interface import Evidence
from scrubber.pipeline import Pipeline
from scrubber.rules import Span, merge
from testpack.generator import generate
from testpack.harness.text import evaluate_text, scope
from testpack.pack import load


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pipe = Pipeline(
            self.root, dict(synthetic=True, engagement_id="eng-one"), bytes(range(32))
        )

    def run_item(self, name, data):
        return self.pipe.run(Evidence("eng-one", name, data))

    def test_last_companion_tamper_revokes_existing_release(self):
        data = b"Host,Contact\n" + b"edge,person@site.invalid\n" * 210
        self.assertIsNone(self.run_item("table.csv", data).reason)
        real = gate.verify

        def corrupt(stage, *args):
            next(stage.glob("*.csv")).write_bytes(b"escaped")
            real(stage, *args)

        with patch("scrubber.gate.verify", side_effect=corrupt):
            self.assertEqual(self.run_item("table.csv", data).reason, "leak_scan_failed")
        self.assertEqual(list((self.root / "clean").rglob("*.*")), [])
        self.assertEqual(list((self.root / "work").rglob("*.*")), [])

    def test_manifest_and_export_tamper(self):
        real = gate.verify

        def corrupt(stage, *args):
            path = stage / "manifest.json"
            manifest = json.loads(path.read_bytes())
            manifest["name"] = "person@site.invalid"
            path.write_text(json.dumps(manifest))
            real(stage, *args)

        with patch("scrubber.gate.verify", side_effect=corrupt):
            self.assertEqual(self.run_item("item.txt", b"safe text").reason, "leak_scan_failed")

        class Bad(Markdown):
            def render(self, *args):
                (a,) = super().render(*args)
                return (replace(a, data=a.data + b"leak"),)

        self.pipe.exporter = Bad()
        self.assertEqual(self.run_item("item.txt", b"safe text").reason, "leak_scan_failed")
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_additive_and_storage_boundaries(self):
        source = Span(1, 10, "SECRET")
        self.assertEqual(merge([source]), [source])
        self.assertEqual(
            merge([source, Span(2, 6, "PERSON"), Span(9, 14, "USER")]), [Span(1, 14, "SECRET")]
        )
        (self.root / "clean").symlink_to(self.root)
        with self.assertRaises(PermissionError):
            self.run_item("item.txt", b"safe text")
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_structured_and_pending_formats(self):
        for name, payload in [
            ("a.json", b'{"nested":{"password":"not-public"}}'),
            ("a.yaml", b"api_key: not-public"),
            ("a.xml", b"<config><password>not-public</password></config>"),
        ]:
            r = self.run_item(name, payload)
            self.assertIsNone(r.reason)
            self.assertNotIn("not-public", r.text)
            self.assertIn("[SECRET_", r.text)
        for name, payload in [
            ("a.yaml", b"key: &a [*a]"),
            ("a.xml", b"<!DOCTYPE text><text>x</text>"),
            ("a.json", b'{"a":1,"a":2}'),
            ("a.txt", b"Emirates ID: 784-1234-1234567-1"),
            ("a.txt", b"Iqama: 1234567890"),
        ]:
            self.assertIsNotNone(self.run_item(name, payload).reason)


class Scoring(unittest.TestCase):
    def test_reject_blanket_quarantine_and_check_population(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pack"
            generate(path, 77)
            pack = load(path)
            self.assertEqual(len(scope(pack)), 122)
            with patch("scrubber.pipeline.extract", side_effect=ValueError):
                r = evaluate_text(pack)
            self.assertFalse(r["passed"])
            self.assertEqual(r["utility"]["survival"]["correct"], 0)
            self.assertFalse(r["marks"]["outcomes"])
            self.assertFalse(r["marks"]["fixed"])


class ShortCodes(unittest.TestCase):
    def test_only_recomputed_fields_explain_numeric_collisions(self):
        from testpack.harness.text import untrusted_metadata

        with tempfile.TemporaryDirectory() as tmp:
            config = dict(engagement_id="eng-one", synthetic=True)
            p = Pipeline(Path(tmp), config, bytes(range(32)))
            item = Evidence("eng-one", "a.txt", b"z" * 573)
            r = p.run(item)
            self.assertNotIn("573", untrusted_metadata(item, r, p.config_sha))
            r.manifest["name"] = "573"
            self.assertIn("573", untrusted_metadata(item, r, p.config_sha))
            r.manifest["name"] = r.manifest["file_id"]
            r.manifest["input"]["bytes"] = 574
            self.assertIn("574", untrusted_metadata(item, r, p.config_sha))
            item = Evidence("eng-one", "b.txt", b"plain synthetic number 573")
            self.assertIn("573", untrusted_metadata(item, p.run(item), p.config_sha))

    def test_cross_paragraph_and_hex_digest(self):
        from testpack.formats import document

        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(engagement_id="eng-one", synthetic=True)
            p = Pipeline(Path(tmp), cfg, bytes(range(32)))
            item = Evidence(
                "eng-one",
                "a.docx",
                document(
                    ["Owner: Fictional", "Surname", "Policy: review monthly"],
                    "hidden",
                    "removed",
                    "comment",
                ),
            )
            r = p.run(item)
            self.assertIsNone(r.reason)
            self.assertNotIn("Surname", r.text)
            self.assertIn("review monthly", r.text)
            pan = b"4111111111111111"
            self.assertEqual(
                p.run(Evidence("eng-one", "a.txt", b"password_hash=" + pan)).reason, "card_number"
            )
            r = p.run(Evidence("eng-one", "b.txt", b"password_hash=" + b"a" * 24 + pan + b"d" * 24))
            self.assertIsNone(r.reason)
            self.assertIn("[SECRET_", r.text)


class FieldBoundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pipe = Pipeline(
            self.root,
            dict(engagement_id="eng-one", domains_internal=["team.invalid"], synthetic=True),
            bytes(range(32)),
        )

    def process(self, text, name="a.txt"):
        return self.pipe.run(Evidence("eng-one", name, text.encode()))

    def test_mail_display_names_and_internal_policy(self):
        r = self.process(
            "From: Fictional Example <sender@external.invalid>\nTo: a@team.invalid\n\nSchedule review",
            "a.eml",
        )
        self.assertIsNone(r.reason)
        self.assertNotIn("Fictional", r.text)
        self.assertIn("[PERSON_", r.text)
        self.assertIn(":internal]", r.text)
        self.assertIn(":external]", r.text)
        self.assertEqual(
            self.process("From: Employee <a@team.invalid>\n\nHello", "a.eml").reason,
            "unsupported_type",
        )

    def test_table_fields_and_unsupported_rosters(self):
        self.assertEqual(self.process("Status,CVV\nOK,801\n", "x.csv").reason, "card_number")
        r = self.process("Host,API key,DOB\nedge,sample-secret,1991-01-01\n", "x.csv")
        self.assertIsNone(r.reason)
        self.assertNotIn("sample-secret", r.text)
        self.assertIn("[SECRET_", r.text)
        self.assertIn("[DOB_", r.text)
        self.assertIn("edge", r.text)
        self.assertEqual(
            self.process("Name,Salary\nExample,41000\n", "x.csv").reason, "unsupported_type"
        )

    def test_card_boundaries_and_known_secret_repetition(self):
        for value in ["4111 1111 1111 1111 42", "42 4111 1111 1111 1111", "4111-1111-1111-1111"]:
            self.assertEqual(self.process(value).reason, "card_number")
        r = self.process("password=secret-canary\nNotes repeat secret-canary")
        self.assertFalse("secret-canary" in r.text)
        self.assertTrue(r.reason == "leak_scan_failed" or r.text.count("[SECRET_") == 2)

    def test_labels_url_and_checksum(self):
        from scrubber.rules import verhoeff

        base = "24681357901"
        number = next(base + str(i) for i in range(10) if verhoeff(base + str(i)))
        r = self.process(
            f"ID: {number}\nURL https://edge.invalid/a?q=person%40outside.invalid&token=special\nAuthorization: Bearer demo-only"
        )
        self.assertIsNone(r.reason)
        self.assertIn("[GOVID_", r.text)
        self.assertIn("[EMAIL_", r.text)
        self.assertIn("edge.invalid/a", r.text)
        for value in [number, "person", "special", "demo-only"]:
            self.assertNotIn(value, r.text)


class Boundaries(unittest.TestCase):
    def test_only_gate_knows_the_clean_directory(self):
        import ast

        writers = set()
        for path in Path("scrubber").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Constant) and node.value == "clean":
                    writers.add(path.parent)
        self.assertEqual(writers, {Path("scrubber/gate")})

    def test_untrusted_manifest_metadata_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(engagement_id="eng-meta", synthetic=True)
            with self.assertRaises(ValueError):
                Pipeline(Path(tmp), cfg, bytes(range(32)), config_sha="sensitive@example.invalid")
            original = gate.verify

            def altered(stage, manifest, *args):
                manifest["name"] = "sensitive@example.invalid"
                (stage / "manifest.json").write_bytes(gate.encode(manifest))
                original(stage, manifest, *args)

            p = Pipeline(Path(tmp), cfg, bytes(range(32)))
            with patch("scrubber.gate.verify", side_effect=altered):
                result = p.run(Evidence("eng-meta", "input.txt", b"review"))
            self.assertEqual(result.reason, "leak_scan_failed")

    def test_scanned_pdf_and_labelled_identifiers(self):
        from testpack import formats
        from testpack.raster import Canvas

        with tempfile.TemporaryDirectory() as tmp:
            p = Pipeline(Path(tmp), dict(engagement_id="eng-x", synthetic=True), bytes(range(32)))
            scan = formats.pdf(image=Canvas(1, False, False).render())
            self.assertEqual(p.run(Evidence("eng-x", "a.pdf", scan)).reason, "ocr_low_confidence")
            r = p.run(
                Evidence(
                    "eng-x",
                    "a.txt",
                    b"Account number: 12345678\nDOB: 2000-03-02\nReviewed: 2024-02-01",
                )
            )
            self.assertIn("[ACCT_", r.text)
            self.assertIn("[DOB_", r.text)
            self.assertIn("2024-02-01", r.text)
