"""Cumulative M2+ evidence checks. Only the harness has access to answer keys."""

import json
from collections import Counter, defaultdict
from dataclasses import replace
from time import perf_counter

from scrubber.model import versions
from testpack.formats import inspect_fixture
from testpack.pack import digest

from .images import Pixels
from .joins import compare, table
from .scoring import TARGETS, TOKEN, add, find_leaks, manifest_text, meets, rate, source_clean
from .text import body, execute, policy_for, scope, untrusted_metadata

SHEETS = {"hr", "access", "ticket", "database", "scan"}


def selected(pack):
    base = {id(c) for c in scope(pack)}
    return [c for c in pack.cases if id(c) in base or c.kind in SHEETS]


def hidden(v):
    where = v["where"]
    return (
        bool({"metadata", "revision", "comment", "filename"}.intersection(where))
        or where.get("sheet") == "History"
        or where.get("col") == "Private note"
    )


def pipe_content(result):
    return "\n".join(line for line in body(result.text).splitlines() if line.startswith("|"))


def sheet_rows(item, r):
    source = table(inspect_fixture(item.name, item.data)[0])
    preview = table(pipe_content(r))
    rows = table(r.companions[0]) if r.companions else preview
    shape = len(rows) == len(source) > 0 and all(
        [k for k in a if k != "Private note"] == list(b) for a, b in zip(source, rows, strict=True)
    )
    if len(source) > 200:
        shape &= len(r.companions) == 1 and preview == rows[:20]
    else:
        shape &= not r.companions
    return rows, shape


def score(pack, cases, observed, milestone):
    results, vaults, isolated, logs, checks, times, first = observed
    corpus = [logs]
    residual = [logs]
    joins = []
    images = {}
    image_coverage = rate()
    image_preservation = rate()
    raster = milestone == "m4"
    if raster:
        checks["image_artifacts"] = True
    for case in cases:
        r = results[id(case)]
        org = case.input.engagement
        if raster:
            if any("bbox" in v["where"] for v in case.values) and not case.reason:
                view = images[id(case)] = Pixels(case.input, r)
                checks["image_artifacts"] &= view.valid
                corpus.append(view.transcript)
                residual.append(view.transcript)
            else:
                checks["image_artifacts"] &= not r.images
        corpus.extend([r.text, *r.companions, *r.paths, *manifest_text(r.manifest)])
        policy = dict(policy_for(pack, org), name_list_files=pack.configs[org]["name_list_files"])
        residual.append(
            untrusted_metadata(case.input, r, digest(json.dumps(policy, sort_keys=True).encode()))
        )
        joins.append(replace(r, text=pipe_content(r)) if case.kind in SHEETS else r)
    leaked = find_leaks(cases, "\n".join(corpus))
    residual_hit = find_leaks(cases, "\n".join(residual))
    log_hit = find_leaks(pack.cases, logs)
    checks.update(
        source_clean=source_clean(pack),
        log_clean=not any(log_hit(v) for c in pack.cases for v in c.values),
        table_shape=True,
        token_coverage=True,
        step_counts=True,
    )
    types, kinds, names, groups, steps, reasons = (defaultdict(rate) for _ in range(6))
    cards, kept, outcomes, consistent, values = (rate() for _ in range(5))
    links = []
    owners = defaultdict(set)
    people = defaultdict(set)
    tokens = defaultdict(set)
    missing = []
    exposed = []
    for c in cases:
        org = c.input.engagement
        r = results[id(c)]
        ok = c.reason == r.reason and (bool(c.reason) or bool(r.text.strip()))
        add(outcomes, ok)
        if c.reason:
            add(reasons[c.reason], ok)
        if any(v["type"] == "CARD" for v in c.values):
            add(cards, ok and r.reason == "card_number")
        rows = []
        if c.kind in SHEETS and not c.reason:
            rows, shape = sheet_rows(c.input, r)
            checks["table_shape"] &= shape
        lines = [line.strip() for line in body(r.text).splitlines()]
        primary = r.companions[0] if r.companions else r.text
        actual = Counter(m[0] for m in TOKEN.finditer(primary))
        mapping = defaultdict(set)
        for token in actual:
            typ, number, cls = TOKEN.fullmatch(token).groups()
            record = vaults[org].get(number, {})
            if record.get("tokens", {}).get(typ) == token:
                for value in record["values"][typ]:
                    mapping[typ, value, cls or ""].add(token)
        event = defaultdict(list)
        for location, step in r.detections:
            event[location["token"]].append(step)
        if not r.reason:
            checks["step_counts"] &= (
                Counter(s for _, s in r.detections) == r.manifest["counts_by_step"]
            )
        expected = Counter()
        for v in c.values:
            where, typ, val = v["where"], v["type"], v["value"]
            col = where.get("col")
            index = where.get("row", 0) - 2
            field = rows[index].get(col) if col and 0 <= index < len(rows) else None
            if v["class"] == "must_survive":
                if not c.reason:
                    if raster and "bbox" in where:
                        present = images[id(c)].preserved(v)
                        add(image_preservation, present)
                    elif col:
                        present = field == val
                    else:
                        present = any(line[where["column"] - 1 :] == val for line in lines)
                    add(kept, present)
                    if not present:
                        missing.append(v["id"])
                continue
            hit = leaked(v)
            if hit and typ == "CARD_DATA" and val.isdecimal() and len(val) <= 4:
                hit = residual_hit(v)
            if c.reason and ok and not hit:
                continue
            safe = not hit and not r.reason
            if raster and "bbox" in where and not c.reason:
                covered = images[id(c)].covered(v)
                add(image_coverage, covered)
                safe &= covered
                hit |= not covered
            if hit:
                exposed.append(v["id"])
            add(types[typ], safe)
            add(kinds[c.kind], safe)
            if typ == "PERSON":
                mode = "listed" if c.listed else "unlisted"
                add(names[mode], safe)
                add(groups[mode + "/" + v["group"]], safe)
            if hidden(v) or c.reason:
                add(steps["rebuild" if hidden(v) else "unattributed"], safe)
                continue
            matches = mapping[typ, val, v.get("email_class", "")]
            token = next(iter(matches)) if len(matches) == 1 else None
            if col and token != field:
                token = None
            step = event[token].pop() if token and event[token] else "unattributed"
            add(steps[step], safe and token)
            identity = (org, v["identity"]) if "identity" in v else None
            key = (org, typ, val)
            number = None
            if token:
                expected[token] += 1
                number = int(TOKEN.fullmatch(token)[2])
                tokens[key].add(token)
                if identity:
                    people[identity].add(number)
                    owners[number].add(identity)
            links.append((identity, key, number))
        if not c.reason:
            checks["token_coverage"] &= (
                actual == expected
                and not any(event.values())
                and sum(expected.values())
                == sum(v["class"] == "must_remove" and not hidden(v) for v in c.values)
            )
    for identity, key, n in links:
        add(values, n is not None and len(tokens[key]) == 1)
        if identity:
            add(consistent, n is not None and len(people[identity]) == 1 and len(owners[n]) == 1)
    for ids in owners.values():
        orgs = {o for o, _ in ids}
        if len(orgs) > 1:
            isolated.difference_update(orgs)
    isolation = rate(len(isolated), len(pack.configs))
    queries = compare(replace(pack, cases=cases), joins)
    marks = dict(
        cards=meets(cards),
        fixed=all(
            meets(types[t])
            for t in (
                "GOVID",
                "ACCT",
                "SECRET",
                "EMAIL",
                "PHONE",
                "DOB",
                "USER",
                "EMPID",
                "ADDR",
                "FIELD",
            )
        ),
        zero_leaks=not exposed and all(meets(v) for v in types.values()),
        names=all(meets(names[m], p) for m, p in TARGETS.items()),
        groups=all(
            meets(groups[m + "/" + g], p - 2)
            for m, p in TARGETS.items()
            for g in ("Indian", "Arabic", "Western")
        ),
        survival=meets(kept, 99),
        consistency=meets(consistent),
        values=meets(values),
        isolation=meets(isolation),
        joins=meets(queries),
        outcomes=meets(outcomes),
    )
    if raster:
        marks["image_coverage"] = meets(image_coverage)
        marks["image_preservation"] = meets(image_preservation, 99)
    return dict(
        candidate=milestone,
        seed=pack.seed,
        files=len(cases),
        versions=versions(milestone in {"m3", "m4"}, raster),
        scope=dict(Counter(c.kind for c in cases)),
        checks=checks,
        marks=marks,
        passed=all(marks.values()) and all(checks.values()),
        leak=dict(
            leaked=len(exposed),
            leaked_ids=exposed,
            by_type=dict(types),
            by_evidence=dict(kinds),
            by_group=dict(groups),
            names=dict(names),
            first_found=dict(steps),
            reviewer_added=0,
            cards=cards,
            image_coverage=image_coverage,
        ),
        utility=dict(
            survival=kept,
            image_preservation=image_preservation,
            lost_ids=missing,
            consistency=consistent,
            values=values,
            isolation=isolation,
            joins=queries,
            outcomes=outcomes,
            by_reason=dict(reasons),
        ),
        timings_ms=dict(
            first_pass=round(first, 3),
            candidate_including_replays={k: round(t, 3) for k, t in times.items()},
        ),
    )


def evaluate_batch(pack, milestone="m2"):
    start = perf_counter()
    cases = pack.cases if milestone == "m4" else selected(pack)
    r = score(pack, cases, execute(pack, cases, milestone), milestone)
    if milestone in {"m3", "m4"}:
        from .names import controls

        r["ner_controls"] = controls(pack.seed)
        r["checks"]["unlabelled_names"] = r["ner_controls"]["passed"]
        r["passed"] &= r["checks"]["unlabelled_names"]
    if milestone == "m4":
        from .images import print_controls

        r["print_controls"] = print_controls(pack.seed)
        r["checks"]["proportional_print"] = meets(r["print_controls"])
        r["passed"] &= r["checks"]["proportional_print"]
    r["timings_ms"]["total"] = round(1000 * (perf_counter() - start), 3)
    return r
