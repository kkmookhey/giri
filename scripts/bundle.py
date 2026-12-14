"""Create a reproducible source archive from an explicit, reviewed file list."""

import hashlib
import io
from pathlib import Path
from zipfile import ZipFile, ZipInfo

FILES = (
    ".dockerignore",
    ".github/ISSUE_TEMPLATE/regression.md",
    ".github/pull_request_template.md",
    ".github/workflows/gate.yml",
    ".gitignore",
    ".python-version",
    "CONTRIBUTING.md",
    "Dockerfile",
    "LICENSE",
    "Makefile",
    "README.md",
    "SECURITY.md",
    "THIRD-PARTY.md",
    "docs/benchmark.md",
    "docs/images.md",
    "docs/ner.md",
    "docs/structure.md",
    "docs/text-path.md",
    "models.lock",
    "pyproject.toml",
    "requirements-cuda.lock",
    "requirements.lock",
    "scripts/bundle.py",
    "scripts/models.py",
    "scripts/offline",
    "scripts/setup.py",
    "scripts/smoke.sh",
    "scrub",
    "scrubber/__init__.py",
    "scrubber/baseline.py",
    "scrubber/cli.py",
    "scrubber/export.py",
    "scrubber/gate/__init__.py",
    "scrubber/gate/images.py",
    "scrubber/intake/__init__.py",
    "scrubber/intake/office.py",
    "scrubber/intake/sheets.py",
    "scrubber/interface.py",
    "scrubber/model.py",
    "scrubber/ner/__init__.py",
    "scrubber/ner/models.py",
    "scrubber/ner/native.py",
    "scrubber/ner/runtime.c",
    "scrubber/ocr/__init__.py",
    "scrubber/ocr/bitmap.py",
    "scrubber/ocr/codec.py",
    "scrubber/ocr/image.c",
    "scrubber/ocr/layout.py",
    "scrubber/ocr/paddle.py",
    "scrubber/ocr/redact.py",
    "scrubber/ocr/types.py",
    "scrubber/pipeline.py",
    "scrubber/rules/__init__.py",
    "scrubber/structure/__init__.py",
    "scrubber/tokens/__init__.py",
    "testpack/__init__.py",
    "testpack/demo.py",
    "testpack/formats.py",
    "testpack/gate.py",
    "testpack/generator/__init__.py",
    "testpack/generator/people.py",
    "testpack/harness/__init__.py",
    "testpack/harness/images.py",
    "testpack/harness/joins.py",
    "testpack/harness/names.py",
    "testpack/harness/report.py",
    "testpack/harness/run.py",
    "testpack/harness/scoring.py",
    "testpack/harness/structured.py",
    "testpack/harness/text.py",
    "testpack/offline.py",
    "testpack/pack.py",
    "testpack/raster.py",
    "tests/fixtures/print.jpg",
    "tests/fixtures/print.png",
    "tests/test_bundle.py",
    "tests/test_calibration.py",
    "tests/test_cli.py",
    "tests/test_integrity.py",
    "tests/test_m0.py",
    "tests/test_m1.py",
    "tests/test_m1_gate.py",
    "tests/test_m2.py",
    "tests/test_m3.py",
    "tests/test_m4.py",
    "tests/test_scoring.py",
)


def source_zip(root: Path, *, milestone="m0") -> bytes:
    """Normalize timestamps and modes. Store uncompressed for cross-host repeatability."""
    if milestone not in {"m0", "m1", "m2", "m3", "m4"}:
        raise ValueError("invalid milestone")
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as out:
        for name in FILES:
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("invalid entry")
            path = root
            for part in relative.parts:
                path = path / part
                if path.is_symlink():
                    raise ValueError("links are excluded from releases")
            if not path.is_file():
                raise ValueError("missing release source")
            info = ZipInfo(f"giri-{milestone}/" + name)
            info.create_system = 3
            mode = 0o100755 if name in {"scrub", "scripts/offline"} else 0o100644
            info.external_attr = mode << 16
            out.writestr(info, path.read_bytes())
    return buffer.getvalue()


def save(path: Path, data: bytes):
    try:
        with path.open("xb") as fd:
            fd.write(data)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError("existing artifact differs") from None


def main():
    data = source_zip(Path("."), milestone="m4")
    digest = hashlib.sha256(data).hexdigest()
    out = Path("dist")
    if out.is_symlink():
        raise ValueError("invalid artifact directory")
    out.mkdir(exist_ok=True)
    target = out / f"giri-m4-{digest[:12]}.zip"
    save(target, data)
    save(target.with_suffix(".zip.sha256"), f"{digest}  {target.name}\n".encode())
    print(f"Source bundle | {len(FILES)} files | {target}")


if __name__ == "__main__":
    main()
