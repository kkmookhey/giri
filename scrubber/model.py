"""Raw-zone types shared by adapters. References are inert, never fetched."""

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
VERSION = "0.1.0"


class Reject(Exception):
    def __init__(self, reason="convert_failed", step=1):
        super().__init__(reason)
        self.reason = reason
        self.step = step


def digest(data: bytes):
    return sha256(data).hexdigest()


@cache
def versions():
    root = Path(__file__).resolve().parents[1]
    lock = (root / "requirements.lock").read_text()
    pins = dict(re.findall(r"^([\w-]+)==([\d.]+)", lock, re.M))
    if (
        not pins
        or any(version(k) != v for k, v in pins.items())
        or platform.python_version() != (root / ".python-version").read_text().strip()
    ):
        raise RuntimeError("runtime version mismatch")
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


@dataclass(frozen=True)
class Document:
    kind: str
    blocks: tuple[Block, ...]
    relationships: tuple[Relationship, ...] = ()
    images: tuple[ImageRef, ...] = ()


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
