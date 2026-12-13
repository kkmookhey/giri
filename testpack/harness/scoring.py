"""Score declared outcomes and observed artifacts. Candidate self-ratings are ignored."""

import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from testpack.formats import inspect_fixture
from testpack.raster import coverage, read_text

from .joins import table

TOKEN = re.compile(r"\[([A-Z]+)_(\d{3,})(?::(internal|external))?\]")
STEPS = ("rules", "structure", "ner", "reviewer")
TARGETS = {"listed": 99, "unlisted": 95}


def rate(correct=0, total=0):
    return {"correct": correct, "total": total}


def add(count, success):
    count["total"] += 1
    count["correct"] += int(bool(success))


def meets(count, percent=100):
    return count["total"] > 0 and count["correct"] * 100 >= percent * count["total"]


def normalized(value):
    return " ".join(value.casefold().split())


def name_parts(cases):
    # Count ownership independently of the candidate. Repeated appearances do
    # not make a part less identifying for the same synthetic person.
    owners = defaultdict(set)
    for case in cases:
        for v in case.values:
            if v["type"] == "PERSON":
                for part in re.findall(r"[^\W\d_]{3,}", v["value"].casefold()):
                    owners[part].add((case.input.engagement, v["identity"]))
    return {part for part, ids in owners.items() if len(ids) == 1}


def find_leaks(cases, corpus):
    text = normalized(corpus)
    words = set(re.findall(r"[^\W\d_]{3,}", text))
    exposed = name_parts(cases) & words

    @lru_cache(None)
    def leaked(typ, value):
        if typ == "PERSON" and exposed.intersection(re.findall(r"[^\W\d_]{3,}", value)):
            return True
        if value.isdecimal():
            return bool(re.search(r"(?<!\d)" + value + r"(?!\d)", text))
        return value in text

    return lambda v: leaked(v["type"], normalized(v["value"]))


def source_clean(pack, root=None):
    root = root or Path(__file__).resolve().parents[2] / "scrubber"
    source = "\n".join(
        p.read_text()
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}
    )
    return not any(v["value"] in source for case in pack.cases for v in case.values)


def manifest_text(value):
    """Visit strings before JSON escaping can conceal whitespace or quotes."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from manifest_text(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from manifest_text(child)
    else:
        yield str(value)


@dataclass
class View:
    case: object
    result: object

    def __post_init__(self):
        r = self.result
        self.original = inspect_fixture(self.case.input.name, self.case.input.data)[1]
        self.content = "\n".join((r.text, *r.companions))
        self.lines = r.text.splitlines()
        self.rows = []
        self.has_table = any("col" in v["where"] for v in self.case.values)
        self.shape = True
        if self.has_table and not r.reason:
            try:
                source = table(inspect_fixture(self.case.input.name, self.case.input.data)[0])
                self.rows = table(r.companions[0] if r.companions else r.text)
                headings = [c for c in source[0] if c != "Private note"]
                self.shape = len(self.rows) == len(source) and all(
                    [c for c in row if c != "Private note"] == headings for row in self.rows
                )
            except (csv.Error, ValueError, IndexError):
                self.shape = False
        self.ocr = [read_text(image) for image in r.images]
        self.artifacts = "\n".join(
            (
                self.content,
                *r.paths,
                *r.metadata,
                *manifest_text(r.manifest),
                *self.ocr,
            )
        )
        self.outcome = self.case.reason == r.reason and (
            not any([r.text, r.paths, r.images, r.companions, r.metadata, r.manifest])
            if r.reason
            else bool(r.text.strip()) and len(r.images) == len(self.original)
        )
        self.events = {}
        for where, step in r.detections:
            if step not in STEPS:
                raise ValueError("unknown step")
            self.events.setdefault(json.dumps(where, sort_keys=True), step)

    def context(self, where):
        if "filename" in where:
            return "\n".join(self.result.paths)
        if "col" in where:
            row = where["row"] - 2
            if where.get("sheet") == "Records" and 0 <= row < len(self.rows):
                return self.rows[row].get(where["col"]) or ""
            return ""
        if "line" in where:
            i = where["line"] - 1
            return self.lines[i] if i < len(self.lines) else ""
        return self.content

    def fraction(self, where, *, preservation=False):
        page = where["page"] - 1
        if page >= len(self.result.images):
            return None
        return coverage(
            self.original[page], self.result.images[page], where["bbox"], preservation=preservation
        )

    def kept(self, v):
        if self.result.reason:
            return False
        where = v["where"]
        if "bbox" in where:
            fraction = self.fraction(where, preservation=True)
            return (
                fraction is not None
                and fraction <= 0.05
                and v["value"] in self.ocr[where["page"] - 1]
                and v["value"] in self.content
            )
        actual = self.context(where)
        if "line" in where and "column" in where:
            # In the synthetic text dialect, preserved fields run to the end
            # of their line. A longer version or timestamp changes the value.
            return actual[where["column"] - 1 :] == v["value"]
        return actual == v["value"] if "col" in where else v["value"] in actual


def track_token(view, v):
    """Return a candidate identity number only when token type and class match."""
    matches = {
        (typ, number, cls)
        for typ, number, cls in TOKEN.findall(view.context(v["where"]))
        if typ == v["type"] and cls == v.get("email_class", "")
    }
    return next(iter(matches))[1] if len(matches) == 1 else None


def score(pack, results, logs, checks, isolated, joins):
    views = [View(c, r) for c, r in zip(pack.cases, results, strict=True)]
    leaked = find_leaks(pack.cases, "\n".join([logs, *(v.artifacts for v in views)]))
    in_pixels = find_leaks(pack.cases, "\n".join(text for view in views for text in view.ocr))
    checks["image_text_clean"] = not any(
        in_pixels(v) for c in pack.cases for v in c.values if v["class"] == "must_remove"
    )
    in_logs = find_leaks(pack.cases, logs)
    checks["log_clean"] = not any(in_logs(v) for c in pack.cases for v in c.values)
    checks["source_clean"] = source_clean(pack)
    checks["table_shape"] = all(v.shape for v in views if not v.case.reason)
    types, kinds, names, groups, first = (defaultdict(rate) for _ in range(5))
    leaked_ids, lost_ids = [], []
    outcomes, kept, cards, consistent, images = rate(), rate(), rate(), rate(), rate()
    reasons = defaultdict(rate)
    numbers, owners = defaultdict(set), defaultdict(set)
    links = []
    for view in views:
        c = view.case
        add(outcomes, view.outcome)
        if c.reason:
            add(reasons[c.reason], view.outcome)
        if any(v["type"] == "CARD" for v in c.values):
            add(cards, view.outcome and c.reason == "card_number")
        for v in c.values:
            typ, where = v["type"], v["where"]
            if v["class"] == "must_survive":
                if not c.reason:
                    ok = view.kept(v)
                    add(kept, ok)
                    if not ok:
                        lost_ids.append(v["id"])
                continue
            # Only a correctly quarantined file with no exposed value can be
            # excluded from recall. It earns no credit as a successful detection.
            hit = leaked(v)
            if c.reason and view.outcome and not hit:
                continue
            ok = not hit and not view.result.reason
            if "bbox" in where:
                fraction = view.fraction(where)
                covered = fraction is not None and fraction >= 0.99
                add(images, covered)
                ok = ok and covered
            if hit or (not ok and not view.result.reason):
                leaked_ids.append(v["id"])
            add(types[typ], ok)
            add(kinds[c.kind], ok)
            step = view.events.get(json.dumps(where, sort_keys=True), "unattributed")
            add(first[step], ok)
            if typ == "PERSON":
                mode = "listed" if c.listed else "unlisted"
                add(names[mode], ok)
                add(groups[mode + "/" + v["group"]], ok)
            if (
                "identity" in v
                and not c.reason
                and not any(k in where for k in ("comment", "metadata", "revision"))
            ):
                person = (c.input.engagement, v["identity"])
                token = track_token(view, v)
                if token is not None:
                    numbers[person].add(token)
                    # Compare the rendered number within a person, while also
                    # rejecting numeric reuse hidden by padding across people.
                    owners[int(token)].add(person)
                links.append((person, token))
    for person, token in links:
        add(
            consistent,
            token is not None and len(numbers[person]) == 1 and len(owners[int(token)]) == 1,
        )
    for people in owners.values():
        orgs = {org for org, _ in people}
        if len(orgs) > 1:
            isolated.difference_update(orgs)
    isolation = rate(len(isolated), len(pack.configs))
    leak = dict(
        leaked=len(leaked_ids),
        by_type=dict(types),
        by_evidence=dict(kinds),
        names=dict(names),
        by_group=dict(groups),
        first_found=dict(first),
        reviewer_added=first.get("reviewer", rate())["total"],
        cards=cards,
        image_coverage=images,
        leaked_ids=leaked_ids,
    )
    utility = dict(
        survival=kept,
        consistency=consistent,
        isolation=isolation,
        joins=joins,
        outcomes=outcomes,
        by_reason=dict(reasons),
        lost_ids=lost_ids,
    )
    marks = {
        "cards": meets(cards),
        "card_exposure": "CARD" not in types or meets(types["CARD"]),
        "fixed": all(
            meets(types.get(t, rate()))
            for t in ("GOVID", "ACCT", "SECRET", "EMAIL", "PHONE", "USER", "EMPID")
        ),
        "names": all(meets(names.get(k, rate()), p) for k, p in TARGETS.items()),
        "groups": all(
            meets(groups.get(mode + "/" + group, rate()), p - 2)
            for mode, p in TARGETS.items()
            for group in ("Indian", "Arabic", "Western")
        ),
        "survival": meets(kept, 99),
        "consistency": meets(consistent),
        "isolation": meets(isolation),
        "joins": meets(joins),
        "outcomes": meets(outcomes),
        "images": meets(images),
    }
    # ABSTAIN from a global pass if required removals lack a numeric pass
    # mark and have residual leaks. Do not silently invent a lower threshold.
    unscored = {
        t: r
        for t, r in types.items()
        if t in ("ADDR", "DOB", "FIELD", "CARD_DATA") and not meets(r)
    }
    marks["unresolved_removals"] = not unscored
    return dict(
        seed=pack.seed,
        files=len(pack.cases),
        leak=leak,
        utility=utility,
        checks=checks,
        marks=marks,
        passed=all(checks.values()) and all(marks.values()),
    )
