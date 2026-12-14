"""Build an isolated offline runtime from reviewed wheels, before handling inputs."""

import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def docling_subset(package):
    """Keep the two utility modules and standalone CSV helpers, excluding OCR and HTTP."""
    keep = {
        "__init__.py",
        "exceptions.py",
        "backend/__init__.py",
        "backend/csv_backend.py",
        "backend/utils/__init__.py",
        "backend/utils/archive_limits.py",
        "backend/utils/table_spans.py",
    }
    for path in package.rglob("*"):
        if path.is_file() and path.relative_to(package).as_posix() not in keep:
            path.unlink()
    # Preserve upstream copyright/SPDX, exception inheritance and function bodies.
    for name, start, end, stop in [
        (
            "exceptions.py",
            "from docling.utils.ocr_language",
            "class BaseError",
            "class OperationNotAllowed",
        ),
        ("backend/csv_backend.py", "from docling_core.types", "_log =", "class CsvDocumentBackend"),
    ]:
        path = package / name
        text = path.read_text()
        text = text[: text.index(start)] + text[text.index(end) : text.index(stop)]
        path.write_text(text.rstrip() + "\n")


def main():
    if platform.python_version() != Path(".python-version").read_text().strip():
        raise SystemExit("Use the Python version in .python-version")
    build = Path("build")
    build.mkdir(exist_ok=True)
    target = build / "deps"
    with tempfile.TemporaryDirectory(dir=build) as directory:
        staged = Path(directory) / "deps"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "--disable-pip-version-check",
                "install",
                "--only-binary=:all:",
                "--require-hashes",
                "--no-deps",
                "--no-compile",
                "--target",
                str(staged),
                "-r",
                "requirements.lock",
            ],
            check=True,
        )
        docling_subset(staged / "docling")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from models import prepare

        prepare(staged)
        shutil.rmtree(staged / "bin", ignore_errors=True)
        if target.exists():
            target.rename(Path(directory) / "previous")
        staged.rename(target)


if __name__ == "__main__":
    main()
