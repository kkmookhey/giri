"""M4 tests use synthetic pixels. No candidate receives character labels or boxes."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scrubber import gate
from scrubber.interface import Evidence
from scrubber.model import Reject, digest
from scrubber.pipeline import Pipeline
from testpack.formats import pdf
from testpack.raster import Canvas, coverage, decode, png, read_text


class Images(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.org = "eng-screen"
        self.cfg = dict(engagement_id=self.org, synthetic=True, domains_internal=["test.invalid"])
        self.pipe = Pipeline(self.root, self.cfg, bytes(range(32)))

    def run_file(self, data, ext="png"):
        item = Evidence(self.org, "case." + ext, data)
        self.pipe.prepare([item], milestone="m4")
        return self.pipe.run(item)

    def assert_stopped(self, data, reason):
        result = self.run_file(data)
        self.assertEqual(result.reason, reason)
        self.assertFalse(result.images or result.text or result.manifest or result.paths)
        self.assertFalse(list((self.root / "clean").rglob("*.*")))

    def test_dark_light_small_zoom_and_relocated_fields(self):
        for scale in (1, 2, 3, 4):
            for dark in (True, False):
                with self.subTest(scale=scale, dark=dark):
                    sheet = Canvas(scale, dark)
                    sheet.write(2, 1, "CONTACT")
                    sensitive = sheet.write(14, 1, "TEAM.O0@TEST.INVALID")
                    safe = sheet.write(6, 4, "2026-11-14")
                    secret = sheet.write(2, 7, "PASSWORD=AB0CXYZ")
                    raw = sheet.render()
                    result = self.run_file(raw)
                    self.assertIsNone(result.reason)
                    self.assertEqual(len(result.images), 1)
                    image = result.images[0]
                    self.assertIn("[SECRET_", result.text)
                    self.assertIn(":internal]", result.text)
                    self.assertIn("2026-11-14", result.text)
                    self.assertNotIn("TEAM.O0", result.text)
                    self.assertNotIn("AB0CXYZ", result.text)
                    self.assertIn("](image-1.png)", result.text)
                    self.assertGreaterEqual(coverage(raw, image, sensitive), 0.99)
                    self.assertEqual(coverage(raw, image, safe, preservation=True), 0)
                    self.assertGreater(coverage(raw, image, secret), 0.3)
                    if scale <= 3:
                        self.assertNotIn("TEAM.O0", read_text(image))
                        self.assertIn("2026-11-14", read_text(image))
                    self.assertIn("paddleocr_rec", result.manifest["versions"])
                    record = result.manifest["outputs"][-1]
                    self.assertEqual(record["kind"], "image")
                    self.assertEqual((self.root / record["path"]).read_bytes(), image)
                    self.assertEqual(record["sha256"], digest(image))

    def test_scan_and_screenshot_share_identity_with_table(self):
        sheet = Canvas(2)
        person = sheet.write(39, 3, "AMINA SHAH")
        sheet.write(5, 7, "AMINA@TEST.INVALID")
        data = sheet.render()
        items = [
            Evidence(
                self.org, "list.csv", b"Full Name,Work Email\nAmina Shah,amina@test.invalid\n"
            ),
            Evidence(self.org, "scan.pdf", pdf(image=data, pages=2)),
            Evidence(self.org, "photo.png", data),
        ]
        self.pipe.prepare(items, milestone="m4")
        numbers = set()
        for i, item in enumerate(items):
            result = self.pipe.run(item)
            self.assertIsNone(result.reason)
            self.assertEqual(len(result.images), (0, 2, 1)[i])
            for output in result.images:
                self.assertGreaterEqual(coverage(data, output, person), 0.99)
            self.assertNotIn("amina", result.text.casefold())
            self.assertIn("[PERSON_", result.text)
            numbers.update(re.findall(r"\[(?:EMAIL|PERSON)_(\d+)", result.text))
        self.assertEqual(len(numbers), 1)

    def test_whole_file_stops(self):
        for reason in ("handwriting", "person_image"):
            img = Canvas(3, True)
            img.write(4, 1, "REVIEW")
            img.ink(face=reason == "person_image")
            self.assert_stopped(img.render(), reason)
        faint = Canvas(2, False, True)
        faint.write(7, 2, "REVIEW")
        self.assert_stopped(faint.render(), "ocr_low_confidence")
        self.assert_stopped(Canvas().render(), "ocr_low_confidence")
        card = Canvas(1, True)
        card.write(31, 7, "4111 1111 1111 1111")
        self.assert_stopped(card.render(), "card_number")
        self.assertEqual(self.run_file(pdf(image=card.render()), "pdf").reason, "card_number")

    def test_low_word_confidence_or_bad_geometry_blocks_release(self):
        from dataclasses import replace

        from scrubber import ocr

        sample = Canvas()
        sample.write(6, 3, "LINK TEST")
        data = sample.render()
        scan = ocr.read(ocr.decode(data))
        line = scan.lines[0]
        for fault in (
            dict(confidence=0.79),
            dict(confidence=float("nan")),
            dict(box=(-1, 0, 10, 10)),
        ):
            bad = replace(line.words[0], **fault)
            with patch(
                "scrubber.ocr.read",
                return_value=replace(scan, lines=(replace(line, words=(bad, *line.words[1:])),)),
            ):
                self.assert_stopped(data, "ocr_low_confidence")

    def test_image_tampering_rejected_even_with_updated_hash(self):
        sheet = Canvas()
        sheet.write(4, 1, "OWNER: AMINA SHAH")
        sheet.write(4, 3, "MAIL@TEST.INVALID")
        raw = sheet.render()
        verify = gate.verify

        def replace_image(stage, manifest, *args):
            entry = next(o for o in manifest["outputs"] if o["kind"] == "image")
            (stage / Path(entry["path"]).name).write_bytes(raw)
            entry["sha256"] = digest(raw)
            (stage / "manifest.json").write_bytes(gate.encode(manifest))
            verify(stage, manifest, *args)

        with patch("scrubber.gate.verify", side_effect=replace_image):
            self.assert_stopped(raw, "leak_scan_failed")

    def test_pixel_reader_is_independent_of_geometry_and_ignores_metadata(self):
        from scrubber import ocr
        from testpack.raster import chunk

        sample = Canvas(2, True)
        sample.write(3, 4, "QA-0O-219")
        w, h, pix = decode(sample.render())
        left, top = 17, 3
        body = b"".join(bytes([pix[0]]) * left + pix[i : i + w] for i in range(0, len(pix), w))
        raw = png(w + left, h + top, bytes([pix[0]]) * (w + left) * top + body)
        raw = raw[:33] + chunk(b"tEXt", b"Comment\0PRIVATE-SYNTHETIC") + raw[33:]
        line = ocr.read(ocr.decode(raw)).lines[0]
        self.assertEqual(line.text, "QA-0O-219")
        self.assertEqual(line.words[0].box, (53, 83, 106, 14))
        result = self.run_file(raw)
        self.assertIsNone(result.reason)
        self.assertNotIn(b"PRIVATE-SYNTHETIC", result.images[0])
        self.assertNotIn("PRIVATE-SYNTHETIC", json.dumps(result.manifest))
        with self.assertRaises(Reject):
            ocr.decode(raw[:-10])

    def test_paddle_on_proportional_print_and_jpeg(self):
        from scrubber import ocr

        for ext in ("png", "jpg"):
            with self.subTest(ext=ext):
                data = (Path(__file__).parent / "fixtures" / ("print." + ext)).read_bytes()
                scan = ocr.read(ocr.decode(data))
                self.assertEqual(scan.engine, "paddleocr")
                self.assertTrue(all(w.confidence >= 0.8 for line in scan.lines for w in line.words))
                result = self.run_file(data, ext)
                self.assertIsNone(result.reason)
                self.assertIn("[EMAIL_", result.text)
                self.assertIn("[PERSON_", result.text)
                self.assertIn("2026-10-12", result.text)
                self.assertNotIn("mira", result.text.casefold())
                self.assertNotIn("collins", result.text.casefold())
                self.assertEqual(len(result.images), 1)
                self.assertEqual(ocr.decode(result.images[0]).channels, 3)

    def test_faint_text_beside_legible_words_cannot_disappear(self):
        for row in (1, 6):
            sheet = Canvas(2)
            sheet.write(1, 1, "SAFETY REVIEW")
            sheet.fg = sheet.bg - 6
            sheet.write(24, row, "HIDDEN@TEST.INVALID")
            self.assert_stopped(sheet.render(), "ocr_low_confidence")

    def test_opaque_token_lettering_and_pixel_preservation(self):
        sheet = Canvas(2)
        box = sheet.write(4, 1, "PASSWORD=" + "A" * 55)
        sheet.write(3, 5, "ACCESS REVIEW")
        raw = sheet.render()
        result = self.run_file(raw)
        self.assertIsNone(result.reason)
        token = re.search(r"\[SECRET_\d+\]", result.text)[0]
        from scrubber.ocr.bitmap import STROKES
        from testpack.raster import area

        width, height, pixels = decode(result.images[0])
        x, y, w, h = box
        start = x + 9 * 12
        patch_pixels = [pixels[sl] for sl in area(width, height, (start, y, w - 9 * 12, h))]
        for i, char in enumerate(token):
            for j, bits in enumerate(STROKES[char]):
                pattern = bytes(255 if bits & (16 >> k) else 0 for k in range(5))
                self.assertTrue(patch_pixels[j * 2][12 * i : 12 * i + 10 : 2] == pattern)
        self.assertIn("ACCESS REVIEW", read_text(result.images[0]))
        self.assertNotIn("A" * 10, read_text(result.images[0]))

    def test_cannot_mask_whole_page_even_with_a_faulty_shared_plan(self):
        from scrubber.ocr.redact import Mask

        sheet = Canvas(2)
        sheet.write(2, 1, "TEAM@TEST.INVALID")
        sheet.write(2, 3, "2026-12-12")
        data = sheet.render()
        w, h, _ = decode(data)
        wrong = (Mask((0, 0, w, h), "[EMAIL_2345]"),)
        with (
            patch("scrubber.gate.images.masks", return_value=wrong),
            patch("scrubber.ocr.redact.masks", return_value=wrong),
        ):
            self.assert_stopped(data, "leak_scan_failed")

    def test_print_controls_detect_a_missing_mask_or_covered_date(self):
        from dataclasses import replace

        from scrubber.ocr import decode as load
        from testpack.harness.images import print_pixels

        data = (Path(__file__).parent / "fixtures" / "print.png").read_bytes()
        before = load(data)
        after = load(self.run_file(data).images[0])
        self.assertTrue(print_pixels(before, after))
        self.assertFalse(print_pixels(before, before))
        self.assertFalse(print_pixels(before, replace(after, pixels=bytes(len(before.pixels)))))

    def test_mixed_pdf_and_office_media_are_checked_as_one_file(self):
        from io import BytesIO
        from zipfile import ZipFile

        import pypdf

        from testpack.formats import archive, document, relations, slides

        sheet = Canvas(2)
        box = sheet.write(4, 2, "CONTACT@TEST.INVALID")
        raw = sheet.render()
        line = "Review date 2026-09-20"
        doc = pypdf.PdfWriter()
        doc.append(BytesIO(pdf(lines=[line])))
        doc.append(BytesIO(pdf(image=raw)))
        out = BytesIO()
        doc.write(out)
        documents = {"pdf": out.getvalue()}
        for kind, base, content, part, target in (
            (
                "docx",
                "word",
                document([line], "", "", ""),
                "word/_rels/document.xml.rels",
                "media/p.png",
            ),
            ("pptx", "ppt", slides([line]), "ppt/slides/_rels/slide1.xml.rels", "../media/p.png"),
        ):
            with ZipFile(BytesIO(content)) as z:
                parts = {p: z.read(p) for p in z.namelist()}
            parts[base + "/media/p.png"] = raw
            parts[part] = relations([("comments", "comments.xml"), ("image", target)])
            documents[kind] = archive(parts)
            parts[part] = relations([("image", "https://remote.invalid/image")]).replace(
                'Id="rId1"', 'Id="rId1" TargetMode="External"'
            )
            self.assertEqual(self.run_file(archive(parts), kind).reason, "unsupported_type")
            parts[part] = relations([("image", target)])
            parts[base + "/media/p.png"] = Canvas().render()
            self.assertEqual(self.run_file(archive(parts), kind).reason, "ocr_low_confidence")

        for kind, source in documents.items():
            with self.subTest(kind=kind):
                result = self.run_file(source, kind)
                self.assertIsNone(result.reason)
                self.assertIn(line, result.text)
                self.assertIn("[EMAIL_", result.text)
                self.assertEqual(len(result.images), 1)
                self.assertGreaterEqual(coverage(raw, result.images[0], box), 0.99)

    def test_model_pin_failure_quarantines_print(self):
        from scrubber.ocr import paddle

        data = (Path(__file__).parent / "fixtures" / "print.png").read_bytes()
        paddle.models.cache_clear()
        with patch("scrubber.ocr.paddle.checked_files", side_effect=Reject("model_error", 5)):
            self.assert_stopped(data, "model_error")
        record = json.loads(next(self.root.rglob("record.json")).read_bytes())
        self.assertEqual(record["step"], 2)

    def test_normalizer_failure_and_model_error(self):
        from scrubber.ocr import paddle

        data = (Path(__file__).parent / "fixtures" / "print.jpg").read_bytes()
        with patch.object(paddle.Network, "run", side_effect=RuntimeError("synthetic fault")):
            self.assertEqual(self.run_file(data, "jpg").reason, "model_error")
        self.assertFalse(list(self.root.rglob("*.png")))


class ImageFields(unittest.TestCase):
    def test_reference_with_passport_shaped_tail_and_masked_card(self):
        from scrubber.ner import accepted
        from scrubber.rules import Span, detect

        value = "TKT-A7654321"
        self.assertFalse(detect("Ticket    " + value, {}, structured=True))
        self.assertTrue(detect("Passport    A7654321", {}, structured=True))
        self.assertTrue(detect("ID    TKT-A7654321", {}, structured=True))
        self.assertTrue(detect("Ticket    A7654321", {}, structured=True))
        line = "401122-XXXXXX-3333"
        self.assertFalse(accepted(line, Span(0, len(line), "SECRET", "ner"), {}))

    def test_image_score_rejects_passthrough_blanket_and_empty(self):
        from scrubber.interface import Result
        from testpack.harness.images import Pixels
        from testpack.raster import cover

        c = Canvas(1)
        box = c.write(7, 5, "MIRA SHAH")
        keep = c.write(22, 4, "2026-10-12")
        raw = c.render()
        private = dict(value="MIRA SHAH", where=dict(page=1, bbox=box))
        visible = dict(value="2026-10-12", where=dict(page=1, bbox=keep))

        def check(images):
            return Pixels(
                Evidence("eng-a", "memo.png", raw),
                Result(text="2026-10-12\n![Page](image-1.png)", images=images),
            )

        self.assertFalse(check((raw,)).covered(private))
        self.assertFalse(check(()).covered(private))
        self.assertFalse(check((cover(raw, [box, keep]),)).preserved(visible))
        self.assertTrue(check((cover(raw, [box]),)).covered(private))
        self.assertTrue(check((cover(raw, [box]),)).preserved(visible))
