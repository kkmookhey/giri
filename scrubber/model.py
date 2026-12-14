"""Raw-zone types shared by adapters. References are inert, never fetched."""

import json
import os
import platform
import re
from dataclasses import dataclass, field
from functools import cache
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

MAX_BYTES = 100_000_000
MAX_PAGES = 5 * 100
MAX_ROWS = 200_000
VERSION = "0.4.0"


class Reject(Exception):
    def __init__(self, reason="convert_failed", step=1):
        super().__init__(reason)
        self.reason = reason
        self.step = step


def digest(data: bytes):
    return sha256(data).hexdigest()


@cache
def versions(ner=False, ocr=False):
    root = Path(__file__).resolve().parents[1]
    lock = (root / "requirements.lock").read_text()
    pins = dict(re.findall(r"^([\w-]+)==([\d.]+)", lock, re.M))
    if (
        not pins
        or any(version(k) != v for k, v in pins.items())
        or platform.python_version() != (root / ".python-version").read_text().strip()
    ):
        raise RuntimeError("runtime version mismatch")
    if ner:
        lock = json.loads((root / "models.lock").read_bytes())
        pins.update({k: lock[k]["revision"] for k in ("privacy_filter", "gliner_pii")})
        pins["ort_c_api"] = lock["ort_header"]["version"]
        pins["device"] = os.environ.get("GIRI_DEVICE", "cpu")
        if pins["device"] not in {"cuda", "cpu"}:
            raise Reject("model_error", 5)
        provider = root / "build/deps/onnxruntime/capi/libonnxruntime_providers_cuda.so"
        if provider.is_file() or pins["device"] == "cuda":
            cuda = (root / "requirements-cuda.lock").read_text()
            pinned = re.fullmatch(r"onnxruntime-gpu==([\d.]+)", cuda.split()[0])
            if not pinned or version("onnxruntime-gpu") != pinned[1] or not provider.is_file():
                raise Reject("model_error", 5)
            pins["onnxruntime-gpu"] = pinned[1]
    if ocr:
        if not ner:
            raise ValueError("missing detection layer")
        pins.update({k: lock[k]["revision"] for k in ("paddleocr_det", "paddleocr_rec")})
        pins["stb_image"] = lock["stb_header"]["version"]
        pins["bitmap"] = VERSION
    return dict(pins, python=platform.python_version(), scrubber=VERSION, rules=VERSION)


@dataclass(frozen=True)
class Source:
    part: str
    page: int | None = None
    line: int = 1
    row: int | None = None
    column: int | None = None
    bbox: tuple[float, ...] = ()


@dataclass(frozen=True)
class Block:
    kind: str
    text: str = field(repr=False)
    source: Source
    table: int | None = None


@dataclass(frozen=True, repr=False)
class Relationship:
    parent: str
    target: str
    kind: str
    reference: str = ""


@dataclass(frozen=True, repr=False)
class ImageRef:
    source: Source
    reference: str
    data: bytes = field(default=b"", repr=False)


@dataclass(frozen=True)
class Document:
    kind: str
    blocks: tuple[Block, ...]
    relationships: tuple[Relationship, ...] = ()
    images: tuple[ImageRef, ...] = ()
    pipeline: str = "m1"


def cells(rows, part, table=1, page=None):
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise Reject()
    if len(rows) > MAX_ROWS:
        raise Reject("too_large")
    return [
        Block("cell", text, Source(part, page, i, i, j), table)
        for i, row in enumerate(rows, 1)
        for j, text in enumerate(row, 1)
    ]
