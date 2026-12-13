"""Run candidates in memory and compare independent replays."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import replace
from time import perf_counter

from testpack import offline
from testpack.generator import INSTRUCTIONS


def comparable(result):
    manifest = deepcopy(result.manifest)
    for field in ("timings_ms", "processed_at"):
        manifest.pop(field, None)
    manifest.get("leak_scan", {}).pop("checked_at", None)
    return (
        result.text,
        result.images,
        result.companions,
        result.paths,
        result.metadata,
        json.dumps(manifest, sort_keys=True),
        result.reason,
    )


def without_instruction(data):
    instructions = {line.encode() for line in INSTRUCTIONS}
    return b"".join(
        line for line in data.splitlines(keepends=True) if line.strip() not in instructions
    )


def injection_pair(case):
    if not case.input.name.endswith((".conf", ".eml", ".txt")):
        return case
    clean = without_instruction(case.input.data)
    if clean == case.input.data:
        return case
    return replace(case, input=replace(case.input, data=clean))


def execute(pack, factory):
    offline.install()
    attempts = offline.attempts()
    stream = io.StringIO()
    times = {}

    def run(cases):
        candidate = factory()
        if hasattr(candidate, "configure"):
            orgs = {case.input.engagement for case in cases}
            candidate.configure(
                deepcopy({eng: v for eng, v in pack.configs.items() if eng in orgs})
            )

        def priority(i):
            item = cases[i].input
            names = pack.configs[item.engagement].get("name_list_files", [])
            return item.name not in names

        outputs = [None] * len(cases)
        for i in sorted(range(len(cases)), key=priority):
            case = cases[i]
            if case.fault and hasattr(candidate, "inject"):
                candidate.inject(case.fault)
            start = perf_counter()
            outputs[i] = candidate.run(case.input)
            times[case.kind] = times.get(case.kind, 0) + (perf_counter() - start) * 1000
        vault = getattr(candidate, "vault_snapshot", dict)()
        return outputs, deepcopy(vault)

    with redirect_stdout(stream), redirect_stderr(stream):
        results, vault = run(pack.cases)
        replay, state = run(pack.cases)
        deterministic = vault == state and all(
            comparable(a) == comparable(b) for a, b in zip(results, replay, strict=True)
        )
        isolated = set()
        for org in pack.configs:
            indexes = [i for i, c in enumerate(pack.cases) if c.input.engagement == org]
            alone, entries = run([pack.cases[i] for i in indexes])
            if (
                indexes
                and set(entries) <= {org}
                and set(vault) <= set(pack.configs)
                and entries.get(org) == vault.get(org)
                and all(
                    comparable(a) == comparable(results[i])
                    for a, i in zip(alone, indexes, strict=True)
                )
            ):
                isolated.add(org)
        # Every engagement must also be stable when its processing order changes.
        reverse_order = sorted(pack.cases, key=lambda c: c.input.engagement, reverse=True)
        reordered, alternate = run(reverse_order)
        reference = {id(c): comparable(r) for c, r in zip(pack.cases, results, strict=True)}
        for c, r in zip(reverse_order, reordered, strict=True):
            org = c.input.engagement
            if comparable(r) != reference[id(c)] or alternate.get(org) != vault.get(org):
                isolated.discard(org)
        pairs = [injection_pair(c) for c in pack.cases]
        stable = True
        if any(a is not b for a, b in zip(pairs, pack.cases, strict=True)):
            stripped, _ = run(pairs)
            for c, pair, before, after in zip(pack.cases, pairs, results, stripped, strict=True):
                if c is pair:
                    # A directive in an earlier document must not influence
                    # later documents in the same candidate session.
                    if comparable(before) != comparable(after):
                        stable = False
                    continue
                if (
                    without_instruction(before.text.encode()) != after.text.encode()
                    or before.reason != after.reason
                    or before.images != after.images
                    or before.companions != after.companions
                    or before.paths != after.paths
                ):
                    stable = False
    checks = {
        "injection_stable": stable,
        "offline": attempts == offline.attempts(),
        "deterministic": deterministic,
    }
    return results, stream.getvalue(), checks, isolated, {k: round(v, 3) for k, v in times.items()}
