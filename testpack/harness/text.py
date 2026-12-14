"""M1 acceptance over the unchanged M0 corpus. The candidate sees bytes and policy only."""

import io
import json
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic, perf_counter
from unittest.mock import patch

from scrubber.interface import Result
from scrubber.model import Reject, versions
from scrubber.pipeline import Pipeline
from scrubber.tokens import Vault
from testpack import offline
from testpack.formats import inspect_fixture
from testpack.pack import digest, require

from .joins import table
from .run import comparable, injection_pair, without_instruction
from .scoring import TOKEN, add, find_leaks, manifest_text, meets, rate, source_clean


def scope(pack):
    """Tables requiring identity resolution and raster pages have separate milestones."""
    return [
        c
        for c in pack.cases
        if c.kind not in {"access", "hr", "database", "ticket", "console"}
        and not c.input.name.endswith(".png")
        and not (c.kind == "report" and inspect_fixture(c.input.name, c.input.data)[1])
    ]


@contextmanager
def miss_secret():
    # Simulate a miss in every producer. The independent gate must still reject.
    with (
        patch("scrubber.pipeline.detect", return_value=[]),
        patch("scrubber.ner.Ensemble.find", return_value=()),
    ):
        yield


def fault(kind):
    if kind == "leave_secret":
        return miss_secret()
    if kind == "malformed_reply":
        return patch("scrubber.pipeline.detect", side_effect=Reject("model_error", 6))
    if kind == "clock_expired":
        return patch("scrubber.pipeline.extract", side_effect=TimeoutError)
    require(kind is None)
    return nullcontext()


class RecordedClock:
    """Record both real monotonic readings without changing their values."""

    def __init__(self):
        self.ticks = []

    def monotonic(self):
        self.ticks.append(monotonic())
        return self.ticks[-1]


@dataclass(frozen=True, repr=False)
class ObservedResult(Result):
    observed_ms: int = 0


def observe(root, item, result, milestone="m1", *, ticks=None):
    """Use on-disk evidence. Verify every path, byte count, digest and token count."""
    sha = digest(item.data)
    base = Path(item.engagement) / sha[:16]
    directory = root / "clean" / base
    record = root / "quarantine" / base / "record.json"
    if result.reason:
        require(not directory.exists())
        saved = json.loads(record.read_bytes())
        require(saved["reason"] == result.reason and saved["file_id"] == sha[:16])
        require(
            not any((result.text, result.paths, result.companions, result.images, result.manifest))
        )
        return result
    require(not record.exists())
    manifest = json.loads((directory / "manifest.json").read_bytes())
    require(
        manifest == result.manifest
        and manifest["versions"] == versions(milestone in ("m3", "m4"), milestone == "m4")
    )
    require(manifest["input"]["sha256"] == sha and manifest["input"]["bytes"] == len(item.data))
    require(manifest["engagement_id"] == item.engagement and manifest["file_id"] == sha[:16])
    require(manifest["leak_scan"]["passed"] and manifest["result"] == "released")
    outputs = manifest["outputs"]
    paths = [root / p["path"] for p in outputs]
    require({*paths, directory / "manifest.json"} == set(directory.iterdir()))
    counts = Counter()
    content = []
    images = []
    for path, entry in zip(paths, outputs, strict=True):
        require(not path.is_symlink() and path.parent == directory)
        raw = path.read_bytes()
        require(digest(raw) == entry["sha256"])
        if entry["kind"] == "image":
            require(milestone == "m4" and path.name == f"image-{len(images) + 1}.png")
            images.append(raw)
            continue
        content.append(raw.decode())
        counts.update(t[0] for t in TOKEN.findall(content[-1]))
    require(tuple(images) == result.images)
    require(counts == manifest["counts"] and content == [result.text, *result.companions])
    require(tuple(p["path"] for p in outputs) == result.paths)
    disk = replace(
        result,
        text=content[0],
        companions=tuple(content[1:]),
        images=tuple(images),
        manifest=manifest,
    )
    if ticks is None:
        return disk
    require(len(ticks) == 2 and ticks[1] >= ticks[0])
    elapsed = round((ticks[1] - ticks[0]) * 1000)
    require(
        type(manifest["timings_ms"]["total"]) is int
        and manifest["timings_ms"] == {"total": elapsed}
    )
    return ObservedResult(**vars(disk), observed_ms=elapsed)


def body(text):
    return text.split("---\n", 2)[-1]


def policy_for(pack, org):
    cfg = pack.configs[org]
    return dict(
        {
            k: cfg[k]
            for k in (
                "engagement_id",
                "domains_internal",
                "mailbox_allowlist",
                "service_accounts",
                "site_addresses",
            )
        },
        synthetic=True,
    )


def untrusted_metadata(item, result, config_sha):
    """Explain numeric collisions only at exact, independently reproduced locations.

    A three-digit plant can be a file size or decimal run in SHA-256. Keep
    unexplained metadata, paths and every evidence byte in the residual scan.
    """
    if result.reason:
        return ""
    metadata = deepcopy(result.manifest)
    sha = digest(item.data)
    fid = sha[:16]

    def account(data, key, value):
        if data.get(key) == value:
            data.pop(key)

    # Only a measurement witnessed by the harness can explain a coincident
    # numeric timing. A candidate's own timing claim is insufficient.
    if isinstance(result, ObservedResult):
        account(metadata["timings_ms"], "total", result.observed_ms)
    account(metadata, "name", fid)
    account(metadata, "file_id", fid)
    account(metadata, "config_sha256", config_sha)
    account(metadata["input"], "sha256", sha)
    account(metadata["input"], "bytes", len(item.data))
    contents = [result.text, *result.companions]
    blobs = [s.encode() for s in contents] + list(result.images)
    for i, (entry, blob) in enumerate(zip(metadata["outputs"], blobs, strict=True)):
        account(entry, "sha256", digest(blob))
        name = (
            f"image-{i - len(contents) + 1}.png"
            if i >= len(contents)
            else f"table-{i}.csv"
            if i
            else fid + ".md"
        )
        account(entry, "path", f"clean/{item.engagement}/{fid}/{name}")
    if contents[0].startswith(f'---\nfile_id: "{fid}"\n'):
        contents[0] = contents[0].replace(fid, "", 1)
    return "\n".join([*contents, *manifest_text(metadata)])


def run_cases(pack, cases, times, milestone="m1"):
    results = {}
    vaults = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pipelines = {}
        for case in cases:
            org = case.input.engagement
            if org not in pipelines:
                policy = policy_for(pack, org)
                # Public synthetic keys for repeatable evaluations only.
                key = bytes.fromhex(digest(f"{pack.seed}:{org}".encode()))
                if milestone != "m1":
                    policy["name_list_files"] = list(pack.configs[org]["name_list_files"])
                pipelines[org] = Pipeline(root, policy, key)
                if milestone != "m1":
                    start = perf_counter()
                    pipelines[org].prepare(
                        (c.input for c in cases if c.input.engagement == org), milestone=milestone
                    )
                    times["preparation"] += 1000 * (perf_counter() - start)
            clock = RecordedClock()
            with (
                fault(case.fault),
                patch("scrubber.pipeline.time", clock),
                patch("scrubber.gate.time", clock),
            ):
                start = perf_counter()
                r = pipelines[org].run(case.input)
                times[case.kind] += 1000 * (perf_counter() - start)
            results[id(case)] = observe(root, case.input, r, milestone, ticks=clock.ticks)
        for org, p in pipelines.items():
            vaults[org] = Vault(root / "vault" / org / "vault.db", p.config, p.key).records
        require(not any(p.is_file() for p in (root / "work").rglob("*")))
    return results, vaults


def execute(pack, cases, milestone="m1"):
    offline.install()
    attempts = offline.attempts()
    stream = io.StringIO()
    times = Counter()
    with redirect_stdout(stream), redirect_stderr(stream):
        results, vaults = run_cases(pack, cases, times, milestone)
        first = sum(times.values())

        def same(c, other):
            return comparable(results[id(c)]) == comparable(other[id(c)])

        replay, state = run_cases(pack, cases, times, milestone)
        deterministic = state == vaults and all(same(c, replay) for c in cases)
        isolated = set()
        reordered, alternate = run_cases(
            pack, sorted(cases, key=lambda c: c.input.engagement, reverse=True), times, milestone
        )
        for org in pack.configs:
            subset = [c for c in cases if c.input.engagement == org]
            alone, entries = run_cases(pack, subset, times, milestone)
            if (
                entries == {org: vaults[org]}
                and alternate[org] == vaults[org]
                and all(same(c, alone) and same(c, reordered) for c in subset)
            ):
                isolated.add(org)
        pairs = [injection_pair(c) for c in cases]
        stripped, _ = run_cases(pack, pairs, times, milestone)
        stable = True
        for c, pair in zip(cases, pairs, strict=True):
            before = results[id(c)]
            after = stripped[id(pair)]
            if c is pair:
                stable &= same(c, stripped)
            else:
                # The raw-byte identifier and resulting path must change for a changed file.
                stable &= (
                    without_instruction(body(before.text).encode()) == body(after.text).encode()
                    and before.reason == after.reason
                    and before.companions == after.companions
                    and before.images == after.images
                )
    return (
        results,
        vaults,
        isolated,
        stream.getvalue(),
        dict(
            offline=attempts == offline.attempts(),
            deterministic=deterministic,
            injection_stable=stable,
        ),
        times,
        first,
    )


def check_joins(pack, cases, results):
    firewall = rate()
    for org in pack.configs:
        rules = [
            c for c in cases if c.kind == "config" and not c.reason and c.input.engagement == org
        ]

        def open_rules(texts):
            return sorted(
                line
                for t in texts
                for line in t.splitlines()
                if line.startswith("rule=allow any any ")
            )

        original = open_rules(c.input.data.decode() for c in rules)
        released = open_rules(results[id(c)].text for c in rules)
        add(
            firewall,
            rules and all(not results[id(c)].reason for c in rules) and released == original,
        )
    return dict(firewall, questions={"open_firewall": firewall})


def evaluate_text(pack):
    start = perf_counter()
    cases = scope(pack)
    results, vaults, isolated, logs, checks, times, first = execute(pack, cases)
    released = "\n".join(
        "\n".join((r.text, *r.companions, *r.paths, *manifest_text(r.manifest)))
        for r in results.values()
    )
    leaks = find_leaks(cases, released + "\n" + logs)
    residual = find_leaks(
        cases,
        "\n".join(
            [
                logs,
                *(
                    untrusted_metadata(
                        c.input,
                        results[id(c)],
                        digest(
                            json.dumps(
                                policy_for(pack, c.input.engagement), sort_keys=True
                            ).encode()
                        ),
                    )
                    for c in cases
                ),
            ]
        ),
    )
    log_hits = find_leaks(pack.cases, logs)
    checks.update(
        source_clean=source_clean(pack),
        log_clean=not any(log_hits(v) for c in pack.cases for v in c.values),
        table_shape=True,
        token_coverage=True,
    )
    types, kinds, groups, names, steps, reasons = (defaultdict(rate) for _ in range(6))
    cards, kept, outcomes, consistency = (rate() for _ in range(4))
    leaked, lost = [], []
    owners = defaultdict(set)
    tokens = defaultdict(set)
    links = []
    for c in cases:
        r = results[id(c)]
        org = c.input.engagement
        ok = r.reason == c.reason and (bool(c.reason) or bool(r.text.strip()))
        add(outcomes, ok)
        if c.reason:
            add(reasons[c.reason], ok)
        if any(v["type"] == "CARD" for v in c.values):
            add(cards, ok and r.reason == "card_number")
        lines = [line.strip() for line in body(r.text).splitlines()]
        rows = []
        if c.kind == "scan" and not r.reason:
            source = table(inspect_fixture(c.input.name, c.input.data)[0])
            rows = table("\n".join(line for line in lines if line.startswith("|")))
            checks["table_shape"] &= len(rows) == len(source) and all(
                list(a) == list(b) for a, b in zip(source, rows, strict=True)
            )
        actual = Counter(m[0] for m in TOKEN.finditer(r.text))
        expected = Counter()
        for v in c.values:
            where, typ, val = v["where"], v["type"], v["value"]
            if v["class"] == "must_survive":
                if not c.reason:
                    if "col" in where:
                        survived = bool(rows) and rows[where["row"] - 2].get(where["col"]) == val
                    else:
                        survived = any(line[where["column"] - 1 :] == val for line in lines)
                    add(kept, survived)
                    if not survived:
                        lost.append(v["id"])
                continue
            hit = leaks(v)
            if hit and typ == "CARD_DATA" and val.isdecimal() and len(val) <= 4:
                hit = residual(v)
            if c.reason and ok and not hit:
                continue
            safe = not hit and not r.reason
            if hit:
                leaked.append(v["id"])
            add(types[typ], safe)
            add(kinds[c.kind], safe)
            hidden = bool({"metadata", "filename", "revision", "comment"}.intersection(where))
            if typ == "PERSON":
                mode = "listed" if c.listed else "unlisted"
                add(names[mode], safe)
                add(groups[mode + "/" + v["group"]], safe)
            if hidden or c.reason:
                add(steps["rebuild" if hidden else "unattributed"], safe)
                continue
            matches = []
            for token in actual:
                t, n, cls = TOKEN.fullmatch(token).groups()
                if t != typ or (cls or "") != v.get("email_class", ""):
                    continue
                entry = vaults[org].get(n, {})
                if val in entry.get("values", {}).get(t, []) and entry["tokens"][t] == token:
                    matches.append(token)
            assigned = matches[0] if len(matches) == 1 else None
            if assigned:
                expected[assigned] += 1
                key = (
                    org,
                    typ,
                    " ".join(val.casefold().split()) if typ in {"EMAIL", "USER", "PERSON"} else val,
                )
                tokens[key].add(assigned)
                number = int(TOKEN.fullmatch(assigned)[2])
                owners[number].add(key)
                links.append((key, number))
            else:
                links.append((None, None))
            add(steps["rules" if assigned else "unattributed"], safe and assigned)
        if not c.reason:
            checks["token_coverage"] &= expected == actual and sum(expected.values()) == sum(
                not {"filename", "comment", "metadata", "revision"}.intersection(v["where"])
                for v in c.values
                if v["class"] == "must_remove"
            )
    for key, number in links:
        add(consistency, key is not None and len(tokens[key]) == 1 and len(owners[number]) == 1)
    for identities in owners.values():
        orgs = {k[0] for k in identities}
        if len(orgs) > 1:
            isolated.difference_update(orgs)
    isolation = rate(len(isolated), len(pack.configs))
    joins = check_joins(pack, cases, results)
    marks = dict(
        cards=meets(cards),
        fixed=all(
            meets(types[k]) for k in ("GOVID", "ACCT", "SECRET", "EMAIL", "PHONE", "DOB", "USER")
        ),
        zero_leaks=not leaked and all(meets(t) for t in types.values()),
        survival=meets(kept, 99),
        consistency=meets(consistency),
        isolation=meets(isolation),
        joins=meets(joins),
        outcomes=meets(outcomes),
    )
    return dict(
        candidate="m1",
        seed=pack.seed,
        files=len(cases),
        versions=versions(),
        scope=dict(Counter(c.kind for c in cases)),
        checks=checks,
        marks=marks,
        passed=all(marks.values()) and all(checks.values()),
        leak=dict(
            leaked=len(leaked),
            leaked_ids=leaked,
            by_type=dict(types),
            by_evidence=dict(kinds),
            by_group=dict(groups),
            names=dict(names),
            first_found=dict(steps),
            reviewer_added=0,
            cards=cards,
            image_coverage=rate(),
        ),
        utility=dict(
            survival=kept,
            lost_ids=lost,
            consistency=consistency,
            isolation=isolation,
            joins=joins,
            outcomes=outcomes,
            by_reason=dict(reasons),
        ),
        timings_ms=dict(
            total=round(1000 * (perf_counter() - start), 3),
            first_pass=round(first, 3),
            candidate_including_replays={k: round(t, 3) for k, t in times.items()},
        ),
    )
