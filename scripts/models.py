"""Build step only. Verify immutable model exports before making them available offline."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen


def valid(path, entry):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry["size"]:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == entry["sha256"]


def ensure(path, url, entry):
    if valid(path, entry):
        return
    if os.environ.get("GIRI_OFFLINE_BUILD") == "1":
        raise SystemExit("Missing or corrupt local model cache")
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            dest = Path(tmp) / "download"
            try:
                with urlopen(url, timeout=120) as remote, dest.open("wb") as f:
                    shutil.copyfileobj(remote, f, length=1024 * 1024)
                if valid(dest, entry):
                    dest.replace(path)
                    return
            except OSError:
                pass
        time.sleep(2**attempt)
    raise SystemExit("Model setup failed. Check network and locked hashes.")


def prepare(target):
    lock = json.loads(Path("models.lock").read_bytes())
    root = Path("build/models")
    header = lock.pop("ort_header")
    ensure(root / "onnxruntime_c_api.h", header["url"], header)
    decoder = lock.pop("stb_header")
    ensure(root / "stb_image.h", decoder["url"], decoder)
    # A worker image mounts the independently pinned cache read-only at startup.
    if os.environ.get("GIRI_EXTERNAL_MODELS") == "1":
        lock = {}
    for name, model in lock.items():
        prefix = f"https://huggingface.co/{model['repo']}/resolve/{model['revision']}/"
        for path, entry in model["files"].items():
            ensure(root / name / path, prefix + path, entry)
        print("Verified", name, model["revision"])
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-O2",
            "-fPIC",
            "-shared",
            "-I" + str(root),
            "scrubber/ner/runtime.c",
            "scrubber/ocr/image.c",
            "-lm",
            "-o",
            str(target / "giri_ort.so"),
            "-ldl",
        ],
        check=True,
    )
    # Only the standalone native libraries are used. Retain wheel notices and metadata.
    runtime = target / "onnxruntime"
    for p in runtime.rglob("*"):
        if p.is_file() and not (
            p.name.startswith("libonnxruntime") or "LICENSE" in p.name or "Notice" in p.name
        ):
            p.unlink()
    if os.environ.get("GIRI_CUDA_BUILD") == "1":
        # Additional provider for the Linux worker. CUDA libraries are supplied by the host.
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "--disable-pip-version-check",
                    "install",
                    "--no-deps",
                    "--no-compile",
                    "--require-hashes",
                    "--only-binary=:all:",
                    "--target",
                    tmp,
                    "-r",
                    "requirements-cuda.lock",
                ],
                check=True,
            )
            source = Path(tmp) / "onnxruntime" / "capi"
            if not (source / "libonnxruntime_providers_cuda.so").is_file():
                raise SystemExit("Missing CUDA provider")
            for p in source.glob("libonnxruntime*.so*"):
                shutil.copy2(p, runtime / "capi" / p.name)
            for p in Path(tmp).glob("*.dist-info"):
                shutil.copytree(p, target / p.name)
