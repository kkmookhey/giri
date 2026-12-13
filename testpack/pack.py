"""Load only complete, bounded synthetic packs. Reject changed files and links."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from scrubber.interface import Evidence


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False) + "\n").encode()


@dataclass
class Case:
    input: Evidence = field(repr=False)
    kind: str
    listed: bool
    reason: str | None
    values: list[dict] = field(repr=False)
    fault: str | None = None


@dataclass
class Pack:
    seed: int
    configs: dict = field(repr=False)
    cases: list[Case] = field(repr=False)


def require(condition):
    if not condition:
        raise ValueError("invalid pack")


def load(root: Path) -> Pack:
    def get(path: Path, limit=4_000_000) -> bytes:
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= limit)
        return path.read_bytes()

    from .generator import build

    index_raw = get(root / "pack.json")
    index = json.loads(index_raw)
    require(type(index["seed"]) is int)
    # Never trust checksums supplied next to an editable answer key.
    expected_index, expected_key, _ = build(index["seed"])
    require(index_raw == encode(expected_index))
    require(index["schema"] == 1 and index["synthetic"] is True)
    require(not root.is_symlink() and not (root / "inputs").is_symlink())
    answers = get(root / "answers.jsonl", 32_000_000)
    require(answers == expected_key and digest(answers) == index["answers_sha256"])
    wanted = {root / "inputs" / e["engagement"] / e["file"] for e in index["files"]}
    require({p for p in (root / "inputs").rglob("*") if p.is_symlink() or not p.is_dir()} == wanted)
    configs = index["configs"]
    require(len(configs) == 6 and len(index["files"]) == 310)
    entries, plants, ids = {}, {}, set()
    for line in answers.splitlines():
        row = json.loads(line)
        key = (row["engagement"], row["file"])
        if "expect" in row:
            require(key not in entries and row["expect"] in {"released", "quarantined"})
            require(bool(row.get("reason")) == (row["expect"] == "quarantined"))
            entries[key] = row
        else:
            require(row["id"] not in ids and row["value"] and row["where"])
            require(row["class"] in {"must_remove", "must_survive"})
            ids.add(row["id"])
            plants.setdefault(key, []).append(row)
    cases = []
    for entry in index["files"]:
        eng, name = entry["engagement"], entry["file"]
        for part in (eng, name):
            require(
                part and part not in {".", ".."} and Path(part).name == part and "\\" not in part
            )
        base = root / "inputs" / eng
        require(not base.is_symlink() and eng in configs)
        data = get(base / name)
        require(digest(data) == entry["sha256"])
        key = (eng, name)
        expected = entries.pop(key)
        values = plants.pop(key, [])
        require(values or expected.get("reason"))
        cases.append(
            Case(
                Evidence(eng, name, data),
                entry["kind"],
                bool(configs[eng]["name_list_files"]),
                expected.get("reason"),
                values,
                expected.get("inject"),
            )
        )
    require(not entries and not plants)
    return Pack(index["seed"], configs, cases)
