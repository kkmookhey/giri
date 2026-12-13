"""Release boundaries are part of the offline gate."""

import io
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts.bundle import FILES, source_zip


class SourceBundle(unittest.TestCase):
    def test_reproducible_standalone_tree(self):
        data = source_zip(Path("."))
        self.assertEqual(data, source_zip(Path(".")))
        with ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            files = {entry.removeprefix("giri-m0/") for entry in z.namelist()}
            self.assertEqual(files, set(FILES))
            for package in ("scrubber", "testpack", "tests"):
                self.assertTrue({str(p) for p in Path(package).rglob("*.py")} <= files)
            for command in ("scrub", "scripts/offline"):
                self.assertTrue(z.getinfo("giri-m0/" + command).external_attr >> 16 & 0o111)
            for path in files:
                if path.endswith(".md"):
                    text = z.read("giri-m0/" + path).decode()
                    for url in re.findall(r"\]\(([^)]+)\)", text):
                        if url.startswith(("https://", "#")):
                            continue
                        target = (Path(path).parent / url.partition("#")[0]).resolve()
                        self.assertIn(str(target.relative_to(Path.cwd())), files)
            self.assertFalse(
                any(f.startswith(("docs/blueprint/", "build/", ".git/")) for f in files)
            )

    def test_extra_files_never_ship_and_links_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in FILES:
                target = root / name
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(name, target)
            for extra in ("internal.md", ".env", "tests/generated.jsonl", "docs/notes.md"):
                (root / extra).write_text("unpublished")
            self.assertEqual(source_zip(root), source_zip(Path(".")))
            (root / "README.md").unlink()
            (root / "README.md").symlink_to(root / "internal.md")
            with self.assertRaises(ValueError):
                source_zip(root)
            (root / "README.md").unlink()
            (root / "README.md").write_text("test")
            (root / "tests").rename(root / "other")
            (root / "tests").symlink_to(root / "other")
            with self.assertRaises(ValueError):
                source_zip(root)

    def test_release_has_complete_apache_license(self):
        import hashlib

        with ZipFile(io.BytesIO(source_zip(Path(".")))) as z:
            self.assertIn("giri-m0/LICENSE", z.namelist())
            self.assertEqual(
                hashlib.sha256(z.read("giri-m0/LICENSE")).hexdigest(),
                "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
            )
            self.assertIn(b"[Apache License 2.0](LICENSE)", z.read("giri-m0/README.md"))
