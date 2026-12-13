"""Untrusted folders, accidental edits and synthetic fixture validity."""

import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from testpack.generator import generate
from testpack.pack import digest, encode, load


class Integrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "fixture"
        generate(self.root, 87)

    def test_rewritten_key_and_checksum_rejected(self):
        path = self.root / "answers.jsonl"
        records = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"".join(records[:1] + records[2:]))
        index = self.root / "pack.json"
        blob = json.loads(index.read_bytes())
        blob["answers_sha256"] = digest(path.read_bytes())
        index.write_bytes(encode(blob))
        with self.assertRaises(ValueError):
            load(self.root)

    def test_no_extra_inputs_or_links(self):
        path = self.root / "inputs" / "eng-t03" / "extra.bin"
        path.write_bytes(b"other input")
        with self.assertRaises(ValueError):
            load(self.root)
        path.unlink()
        any_file = next((self.root / "inputs").rglob("*.png"))
        alternate = self.root.parent / "other.png"
        any_file.rename(alternate)
        any_file.symlink_to(alternate)
        with self.assertRaises(ValueError):
            load(self.root)

    def test_real_formats_and_checksums(self):
        pack = load(self.root)
        extended = False
        for c in pack.cases:
            ext = c.input.name.split(".")[-1]
            if ext in ("docx", "xlsx", "pptx"):
                with ZipFile(io.BytesIO(c.input.data)) as z:
                    self.assertIsNone(z.testzip())
                    self.assertIn("[Content_Types].xml", z.namelist())
            if c.reason == "encrypted":
                with ZipFile(io.BytesIO(c.input.data)) as z:
                    self.assertTrue(all(i.flag_bits & 1 for i in z.infolist()))
            if ext == "pdf" and c.reason != "convert_failed":
                offset = int(c.input.data.split(b"startxref\n")[-1].splitlines()[0])
                self.assertTrue(c.input.data[offset:].startswith(b"xref"))
            if ext == "csv" and len(c.input.data.splitlines()) > 201:
                extended = True
            for v in c.values:
                val = v["value"]
                if v["type"] == "ACCT" and val.startswith("GB"):
                    rem = "".join(str(ord(t) - 55) if t.isalpha() else t for t in val[4:] + val[:4])
                    self.assertEqual(int(rem) % 97, 1)
                if v["type"] == "CARD":
                    card = re.sub(r"\D", "", val)
                    check = sum(
                        sum(map(int, str(int(k) * (1 + i % 2)))) for i, k in enumerate(card[::-1])
                    )
                    self.assertEqual(check % 10, 0)
        self.assertTrue(extended)

    def test_synthetic_contacts_and_adversarial_variety(self):
        from testpack.generator import INSTRUCTIONS

        pack = load(self.root)
        contacts = [c for c in pack.cases if c.kind == "email"]
        self.assertTrue(any(c.input.name.endswith(".eml") for c in contacts))
        self.assertTrue(any(c.input.name.endswith(".txt") for c in contacts))
        self.assertTrue(
            all(v["identity"] > 18 for c in contacts for v in c.values if v["type"] == "PERSON")
        )
        all_inputs = b"\n".join(c.input.data for c in pack.cases)
        for instruction in INSTRUCTIONS:
            self.assertIn(instruction.encode(), all_inputs)
        for keyword in (b"BEGIN PRIVATE KEY", b"connection_string", b"pre_shared_key"):
            self.assertTrue(keyword in all_inputs)
        self.assertTrue(
            any(v["type"] == "ACCT" and "@" in v["value"] for c in pack.cases for v in c.values)
        )
        self.assertTrue(
            any(v["type"] == "PERSON" and "\n" in v["value"] for c in pack.cases for v in c.values)
        )
        self.assertTrue(any(v["where"].get("filename") for c in pack.cases for v in c.values))

    def test_every_category_exercises_leak_detection(self):
        pack = load(self.root)
        self.assertEqual(
            {c.kind for c in pack.cases},
            {c.kind for c in pack.cases if any(v["class"] == "must_remove" for v in c.values)},
        )
