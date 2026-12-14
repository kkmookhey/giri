"""All offsets refer to one Unicode OCR line. Boxes use source-pixel x, y, width, height."""

from dataclasses import dataclass, field

from .codec import Box


@dataclass(frozen=True)
class Word:
    start: int
    end: int
    box: Box
    confidence: float


@dataclass(frozen=True)
class Line:
    text: str = field(repr=False)
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Scan:
    engine: str
    lines: tuple[Line, ...]
