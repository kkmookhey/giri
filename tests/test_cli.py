import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scrubber.cli import main
from testpack.gate import assert_negative
from testpack.harness.report import summary


class CommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = io.StringIO()

    def call(self, *args):
        with redirect_stderr(self.output), redirect_stdout(self.output):
            return main(list(map(str, args)))

    def test_real_commands(self):
        root = self.root / "pack"
        self.assertEqual(self.call("generate", "--seed", 13, "--pack", root), 0)
        self.assertEqual(self.call("generate", "--seed", 13, "--pack", root), 1)
        target = self.root / "results"
        self.assertEqual(self.call("eval", "--pack", root, "--report", target), 3)
        report = json.loads((target / "report.json").read_bytes())
        self.assertIn(summary(report), self.output.getvalue())
        self.assertIn(summary(report), (target / "report.md").read_text())
        self.assertFalse(report["passed"])
        assert_negative(report, 3)
        for code in (0, 1, 2):
            with self.assertRaises(ValueError):
                assert_negative(report, code)
        report["checks"]["source_clean"] = False
        with self.assertRaises(ValueError):
            assert_negative(report, 3)

    def test_errors_never_echo_paths_or_content(self):
        path = self.root / "private_canary"
        self.assertEqual(self.call("eval", "--pack", path, "--report", self.root / "reports"), 1)
        self.assertNotIn("private_canary", self.output.getvalue())
        self.assertFalse((self.root / "reports").exists())

    def test_demo_runs_both_real_controls_without_leaving_artifacts(self):
        from contextlib import chdir

        with chdir(self.root):
            self.assertEqual(self.call("demo", "--seed", "305"), 0)
        lines = self.output.getvalue().splitlines()
        self.assertTrue(any("305" in line and "310 files" in line for line in lines))
        unmodified = next(line for line in lines if line.startswith("Unchanged"))
        blocked = next(line for line in lines if line.startswith("Quarantine all"))
        self.assertIn("30/30", unmodified)
        self.assertIn("0/30", blocked)
        self.assertTrue(all("FAIL" in line for line in (unmodified, blocked)))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_default_demo_reproduces_the_readme(self):
        self.assertEqual(self.call("demo"), 0)
        expected = Path("README.md").read_text().split("```text\n", 1)[1].split("\n```", 1)[0]
        self.assertTrue(self.output.getvalue().startswith(expected))

    def test_gate_requires_exact_pack_counts_and_miss_ids(self):
        from copy import deepcopy

        from testpack.gate import reconcile

        root = self.root / "fixture"
        target = self.root / "report"
        self.assertEqual(self.call("generate", "--seed", 138, "--pack", root), 0)
        self.assertEqual(self.call("eval", "--pack", root, "--report", target), 3)
        report = json.loads((target / "report.json").read_bytes())
        reconcile(report, root)
        for path, replacement in (
            (("leak", "leaked_ids", 0), "v-invented"),
            (("leak", "by_evidence", "console", "total"), 1),
            (("leak", "by_group", "listed/Arabic", "total"), 1),
            (("leak", "reviewer_added"), 1),
            (("utility", "by_reason", "timeout", "correct"), 1),
            (("utility", "outcomes", "correct"), 1),
            (("utility", "joins", "questions", "active_leavers", "correct"), 1),
            (("pack_sha256",), "unrelated"),
        ):
            with self.subTest(metric=path):
                wrong = deepcopy(report)
                obj = wrong
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = replacement
                # Headline scores still describe a failed candidate.
                self.assertFalse(wrong["passed"])
                with self.assertRaises(ValueError):
                    reconcile(wrong, root)
