"""In-memory evaluation boundary. No output writer or access to the answer key."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Evidence:
    engagement: str
    name: str
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class Result:
    """Empty reason denotes release. A quarantine must have no release artifacts."""

    text: str = field(default="", repr=False)
    images: tuple[bytes, ...] = field(default=(), repr=False)
    paths: tuple[str, ...] = field(default=(), repr=False)
    manifest: dict = field(default_factory=dict, repr=False)
    reason: str | None = None
    # Ordered (source location, step) events, never value strings.
    detections: tuple[tuple[dict, str], ...] = ()
    # Optional additional rendered output, e.g. a companion CSV.
    companions: tuple[str, ...] = field(default=(), repr=False)
    metadata: tuple[str, ...] = field(default=(), repr=False)


class Candidate(Protocol):
    def run(self, item: Evidence) -> Result: ...
