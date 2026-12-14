"""Real two-model inference, span provenance and fail-closed model contracts."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scrubber.interface import Evidence
from scrubber.model import Reject
from scrubber.ner import Ensemble, load_models
from scrubber.pipeline import Pipeline
from scrubber.rules import Span
from scrubber.structure import combine


class NER(unittest.TestCase):
    def test_union_order_and_non_shrinkage(self):
        rule = Span(3, 11, "EMAIL")
        structured = Span(1, 7, "USER", "structure")
        model = Span(9, 13, "PERSON", "ner")
        self.assertEqual(combine([structured, model, rule]), [Span(1, 13, "EMAIL")])
        self.assertEqual(combine([rule, Span(4, 6, "PERSON", "ner")]), [rule])
        self.assertEqual(combine([rule]), [rule])

    def test_both_real_models_detect_unseen_prose(self):
        sentence = "The audit was performed by Maya Bennett in November."
        models = load_models()
        self.assertEqual(len(models), 2)
        for model in models:
            with self.subTest(model=model.name):
                hits = model.predict(sentence)
                self.assertTrue(
                    any(
                        s.kind == "PERSON" and "Maya Bennett" in sentence[s.start : s.end]
                        for s in hits
                    )
                )
                self.assertFalse(any(s.kind == "DOB" for s in hits))

    def test_invalid_response_blocks_publication(self):
        class Malformed:
            name = "fault"

            def predict(self, text):
                return [Span(-1, 4000, "PERSON", "ner")]

        with self.assertRaises(Reject):
            Ensemble((Malformed(), Malformed())).find("Audit evidence for review")
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(engagement_id="eng-ner", synthetic=True)
            p = Pipeline(Path(tmp), cfg, bytes(range(32)))
            item = Evidence("eng-ner", "memo.txt", b"The audit was approved by Alex Osborne.")
            p.prepare([item], milestone="m3")
            with patch.object(Ensemble, "find", side_effect=RuntimeError("synthetic failure")):
                r = p.run(item)
            self.assertEqual(r.reason, "model_error")
            self.assertFalse(list(Path(tmp).rglob("*.md")))

    def test_actual_release_on_text_and_free_text_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(engagement_id="eng-ner", synthetic=True)
            p = Pipeline(Path(tmp), cfg, bytes(range(32)))
            sentence = "The audit was performed by Maya Bennett in November."
            items = [
                Evidence(
                    "eng-ner",
                    "memo.txt",
                    (sentence + "\nReview date: 2025-07-16\nSystem: Kerberos").encode(),
                ),
                Evidence(
                    "eng-ner", "audit.csv", ("Ticket,Notes\nTKT-921," + sentence + "\n").encode()
                ),
            ]
            p.prepare(items, milestone="m3")
            for item in items:
                r = p.run(item)
                self.assertIsNone(r.reason)
                self.assertNotIn("Maya", r.text)
                self.assertNotIn("Bennett", r.text)
                self.assertIn("[PERSON_", r.text)
                self.assertIn("November", r.text)
                self.assertGreater(r.manifest["counts_by_step"]["ner"], 0)
                self.assertIn("privacy_filter", r.manifest["versions"])
                self.assertIn("gliner_pii", r.manifest["versions"])
                if item.name.endswith("txt"):
                    self.assertIn("2025-07-16", r.text)
                    self.assertIn("Kerberos", r.text)
                else:
                    self.assertIn("TKT-921", r.text)

    def test_audit_values_survive_model_misclassifications(self):
        from scrubber.ner import accepted

        config = dict(site_addresses=["Campus Four"], service_accounts=["svc_database"])
        for label, value, kind in [
            ("Host", "edge.invalid", "EMAIL"),
            ("Reference", "CHG-3278855", "ACCT"),
            ("Version", "1.2.1", "SECRET"),
            ("Payment", "555555******8210", "ACCT"),
            ("Service", "svc_database", "USER"),
            ("System", "Jenkins", "PERSON"),
            ("Site", "Campus Four", "ADDR"),
            ("Login date", "2026-10-03", "PHONE"),
        ]:
            line = f"{label}: {value}"
            self.assertFalse(accepted(line, Span(len(label) + 2, len(line), kind, "ner"), config))
        for label, value, kind in [
            ("Approved by", "Anil Desai", "PERSON"),
            ("Account number", "734682", "ACCT"),
            ("Employee ID", "CHG-3278855", "EMPID"),
            ("Username", "pscott", "USER"),
        ]:
            line = f"{label}: {value}"
            self.assertTrue(accepted(line, Span(len(label) + 2, len(line), kind, "ner"), config))

    def test_ensemble_keeps_disjoint_and_overlapping_findings(self):
        class Model:
            def __init__(self, *hits):
                self.hits = hits

            def predict(self, text):
                return self.hits

        a = Span(0, 4, "PERSON", "ner")
        b = Span(2, 7, "USER", "ner")
        c = Span(8, 12, "PERSON", "ner")
        self.assertEqual(
            combine(Ensemble((Model(a), Model(b, c))).find("abcdefghijkl")),
            [Span(0, 7, "PERSON", "ner"), c],
        )

    def test_real_models_cover_late_utf8_text(self):
        text = (
            "Résumé ✅. "
            + "Review pending. " * 145
            + "The audit was performed by Maya Bennett in November."
        )
        for model in load_models():
            hits = model.predict(text)
            self.assertTrue(any(text[s.start : s.end] == "Maya Bennett" for s in hits), model.name)

    def test_unavailable_model_files_fail_closed(self):
        from scrubber.ner import native

        with tempfile.TemporaryDirectory() as tmp, patch.object(native, "MODELS", Path(tmp)):
            with self.assertRaises(Reject):
                native.checked_files("privacy_filter")
            root = Path(tmp) / "gliner_pii"
            root.mkdir()
            (root / "gliner_config.json").write_text("{}")
            with self.assertRaises(Reject):
                native.checked_files("gliner_pii")

    def test_unlabelled_name_control_requires_genuine_inference(self):
        from testpack.harness.names import controls

        result = controls(20261212)
        self.assertTrue(result["passed"])
        self.assertEqual(result["baseline"]["correct"], 0)
        self.assertEqual(result["released"], dict(total=36, correct=36))
        with patch.object(Ensemble, "find", return_value=()):
            self.assertFalse(controls(20261212)["passed"])

    def test_release_identifies_which_detectors_were_enabled(self):
        for mode in ("m2", "m3"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                p = Pipeline(
                    Path(tmp), dict(engagement_id="eng-test", synthetic=True), bytes(range(32))
                )
                item = Evidence("eng-test", "row.csv", b"Email\nsample@office.invalid\n")
                p.prepare([item], milestone=mode)
                result = p.run(item)
                self.assertIn("synthetic: true", result.text)
                self.assertIn(f"pipeline: {mode}", result.text)
                self.assertEqual("privacy_filter" in result.manifest["versions"], mode == "m3")

    def test_model_load_failure_rejects_even_typed_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Pipeline(
                Path(tmp), dict(engagement_id="eng-test", synthetic=True), bytes(range(32))
            )
            item = Evidence("eng-test", "row.csv", b"Email\nsample@office.invalid\n")
            p.prepare([item], milestone="m3")
            with patch("scrubber.ner.load_models", side_effect=RuntimeError):
                self.assertEqual(p.run(item).reason, "model_error")
            self.assertFalse(list(Path(tmp).rglob("*.md")))

    def test_site_permissions_are_local_to_the_actual_address(self):
        from scrubber.ner import accepted

        cfg = dict(site_addresses=["Rose House"])
        sentence = "Rose signed the review at Rose House."
        self.assertTrue(accepted(sentence, Span(0, 4, "PERSON", "ner"), cfg))
        offset = sentence.index("Rose House")
        self.assertFalse(accepted(sentence, Span(offset, offset + 4, "PERSON", "ner"), cfg))

    def test_reject_unsupported_device_before_model_execution(self):
        from scrubber.model import versions

        versions.cache_clear()
        try:
            with patch.dict("os.environ", GIRI_DEVICE="remote"):
                with self.assertRaises(Reject):
                    versions(True)
        finally:
            versions.cache_clear()

    def test_model_contract_rejects_fractional_indices(self):
        class Broken:
            def predict(self, text):
                return [Span(1, 2.5, "PERSON", "ner")]

        with self.assertRaises(Reject):
            Ensemble((Broken(), Broken())).find("untrusted input")


class MetadataProvenance(unittest.TestCase):
    def test_independently_timed_short_code_collision(self):
        from testpack.harness.text import observe, untrusted_metadata

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipe = Pipeline(root, dict(engagement_id="eng-test", synthetic=True), bytes(range(32)))
            item = Evidence("eng-test", "notes.txt", b"Monthly review")
            with patch("scrubber.pipeline.time") as source, patch("scrubber.gate.time") as gate:
                source.monotonic.return_value = 20
                gate.monotonic.return_value = 20.573
                result = pipe.run(item)
            self.assertIsNone(result.reason)
            self.assertIn("573", untrusted_metadata(item, result, pipe.config_sha))
            with self.assertRaises(ValueError):
                observe(root, item, result, ticks=[20, 20.574])
            checked = observe(root, item, result, ticks=[20, 20.573])
            self.assertNotIn("573", untrusted_metadata(item, checked, pipe.config_sha))
            checked.manifest["timings_ms"]["total"] = 574
            self.assertIn("574", untrusted_metadata(item, checked, pipe.config_sha))
            checked.manifest["timings_ms"]["other"] = 573
            self.assertIn("573", untrusted_metadata(item, checked, pipe.config_sha))
            checked.manifest["timings_ms"] = {"total": 573}
            checked.manifest["versions"]["model"] = "573"
            self.assertIn("573", untrusted_metadata(item, checked, pipe.config_sha))
            checked.manifest["versions"].pop("model")
            from dataclasses import replace

            for field in ("text", "companions"):
                forged = replace(checked, **{field: "573" if field == "text" else ("573",)})
                if field == "companions":
                    with self.assertRaises(ValueError):
                        untrusted_metadata(item, forged, pipe.config_sha)
                    forged.manifest["outputs"].append(dict(path="extra.csv", kind="csv"))
                self.assertIn("573", untrusted_metadata(item, forged, pipe.config_sha))
