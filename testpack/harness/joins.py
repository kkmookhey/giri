"""Run the same audit questions against the original and the proposed release."""

import csv
import io
import re
from collections import defaultdict
from datetime import date, timedelta

from testpack.formats import inspect_fixture

QUESTIONS = (
    "active_leavers",
    "stale_accounts",
    "external_admins",
    "late_disables",
    "open_firewall",
)


def table(text):
    if text.lstrip().startswith("|"):
        rows = [
            [c.strip() for c in line.strip().strip("|").split("|")]
            for line in text.splitlines()
            if line.strip().startswith("|")
        ]
        if len(rows) < 2:
            return []
        return [dict(zip(rows[0], row, strict=True)) for row in rows[2:]]
    return list(csv.DictReader(io.StringIO(text), strict=True))


def accounts(master):
    result = {}
    for rows in master:
        for row in rows:
            row = {
                k: v
                for k, v in row.items()
                if k in {"Login", "Left", "Disabled at", "Role", "Email", "Last logon", "Status"}
            }
            account = row["Login"]
            if not account or (account in result and row != result[account]):
                raise ValueError("ambiguous account")
            result[account] = row
    return result


def run_queries(hr, access, rules, config):
    cutoff = date.fromisoformat(config["as_of"]) - timedelta(days=90)
    left = {k for k, v in hr.items() if v["Left"] != "Current"}
    active = {k for k in left if k in access and access[k]["Status"] == "Active"}
    stale = {k for k, v in access.items() if date.fromisoformat(v["Last logon"]) < cutoff}

    def external(email):
        if "@" in email:
            return email.rsplit("@", 1)[1] not in config["domains_internal"]
        if not re.fullmatch(r"\[EMAIL_\d{3,}:(internal|external)\]", email):
            raise ValueError("invalid email class")
        return email.endswith(":external]")

    admins = {k for k, v in access.items() if v["Role"] == "Administrator" and external(v["Email"])}
    late = {
        k
        for k in left
        if date.fromisoformat(hr[k]["Disabled at"]) - date.fromisoformat(hr[k]["Left"])
        > timedelta(days=1)
    }
    opens = {
        line
        for text in rules
        for line in text.splitlines()
        if line.startswith("rule=allow any any ")
    }
    return active, stale, admins, late, opens


def compare(pack, results):
    by_org = defaultdict(list)
    for case, result in zip(pack.cases, results, strict=True):
        if not case.reason and case.kind in ("access", "hr", "config"):
            by_org[case.input.engagement].append((case, result))
    checks = {q: {"correct": 0, "total": 0} for q in QUESTIONS}
    for org, entries in by_org.items():
        for check in checks.values():
            check["total"] += 1
        before, after = defaultdict(list), defaultdict(list)
        for case, result in entries:
            before[case.kind].append(inspect_fixture(case.input.name, case.input.data)[0])
            after[case.kind].append(
                ""
                if result.reason
                else (
                    result.companions[0]
                    if case.kind == "access" and result.companions
                    else result.text
                )
            )

        def select(side, config=pack.configs[org]):
            if not all(side[k] and all(side[k]) for k in ("access", "hr", "config")):
                raise ValueError("missing input")
            master = {k: [table(text) for text in side[k]] for k in ("hr", "access")}
            if any(not rows for tables in master.values() for rows in tables):
                raise ValueError("missing rows")
            return master, run_queries(
                accounts(master["hr"]),
                accounts(master["access"]),
                side["config"],
                config,
            )

        original, reference = select(before)
        try:
            released, proposed = select(after)
            # Compare actual account sets through row provenance, never just their counts.
            reverse, forward = {}, {}
            for kind in ("access", "hr"):
                for old, new in zip(original[kind], released[kind], strict=True):
                    for left, right in zip(old, new, strict=True):
                        a, b = left["Login"], right["Login"]
                        if reverse.setdefault(b, a) != a or forward.setdefault(a, b) != b:
                            raise ValueError("split or merged identity")
            mapped = [{reverse[k] for k in users} for users in proposed[:4]] + [proposed[4]]
        except (ValueError, KeyError, TypeError, csv.Error):
            continue
        for name, a, b in zip(QUESTIONS, reference, mapped, strict=True):
            checks[name]["correct"] += int(a == b)
    return dict(
        correct=sum(c["correct"] for c in checks.values()),
        total=sum(c["total"] for c in checks.values()),
        questions=checks,
    )
