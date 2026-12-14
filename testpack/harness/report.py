"""Count-only human and machine reports. Only generated IDs may identify misses."""

import json
from pathlib import Path


def fraction(count):
    return f"{count['correct']}/{count['total']}"


def summary(r):
    leak, util = r["leak"], r["utility"]
    total = sum(c["total"] for c in leak["by_type"].values())
    if r.get("candidate") in {"m2", "m3", "m4"}:
        supplemental = []
        if "ner_controls" in r:
            ner = r["ner_controls"]
            supplemental = [
                f"Unlabelled names | M2 {fraction(ner['baseline'])} | M3 {fraction(ner['released'])} | text {fraction(ner['by_format']['txt'])} | cells {fraction(ner['by_format']['csv'])}",
                f"Model probes | Privacy Filter {fraction(ner['models']['privacy_filter'])} | GLiNER {fraction(ner['models']['gliner_pii'])}",
            ]
        if r["candidate"] == "m4":
            supplemental.append(
                f"Images | boxes covered {fraction(leak['image_coverage'])} | audit fields preserved {fraction(util['image_preservation'])} | print controls {fraction(r['print_controls'])}"
            )
        return "\n".join(
            [
                f"{r['candidate'].upper()} | seed {r['seed']} | {r['files']} files | {'PASS' if r['passed'] else 'FAIL'}",
                f"Leak | exposed {leak['leaked']}/{total} | full cards quarantined {fraction(leak['cards'])} | all card stops {fraction(util['by_reason']['card_number'])}",
                f"     | names with roster {fraction(leak['names']['listed'])} | without roster {fraction(leak['names']['unlisted'])} | reviewer added {leak['reviewer_added']}",
                f"Utility | preserved {fraction(util['survival'])} | consistent identities {fraction(util['consistency'])} | consistent values {fraction(util['values'])}",
                f"        | isolated {fraction(util['isolation'])} | audit joins {fraction(util['joins'])} | outcomes {fraction(util['outcomes'])}",
                *supplemental,
            ]
        )
    if r.get("candidate") == "m1":
        return "\n".join(
            [
                f"M1 | seed {r['seed']} | {r['files']} files | {'PASS' if r['passed'] else 'FAIL'}",
                f"Leak | exposed {leak['leaked']}/{total} | full cards quarantined {fraction(leak['cards'])} | all card stops {fraction(util['by_reason']['card_number'])}",
                f"     | names in listed group {fraction(leak['names']['listed'])} | unlisted {fraction(leak['names']['unlisted'])} | reviewer added {leak['reviewer_added']}",
                f"Utility | preserved {fraction(util['survival'])} | consistent values {fraction(util['consistency'])} | isolated {fraction(util['isolation'])}",
                f"        | firewall queries {fraction(util['joins'])} | outcomes {fraction(util['outcomes'])}",
            ]
        )
    return "\n".join(
        [
            f"Seed {r['seed']} | {r['files']} files | {'PASS' if r['passed'] else 'FAIL'}",
            f"Leak | exposed {leak['leaked']}/{total} | full cards quarantined {fraction(leak['cards'])} | image boxes covered {fraction(leak['image_coverage'])}",
            f"     | names with roster {fraction(leak['names'].get('listed', {'correct': 0, 'total': 0}))} | without roster {fraction(leak['names'].get('unlisted', {'correct': 0, 'total': 0}))} | reviewer added {leak['reviewer_added']}",
            f"Utility | preserved {fraction(util['survival'])} | consistent {fraction(util['consistency'])} | isolated {fraction(util['isolation'])}",
            f"        | audit joins {fraction(util['joins'])} | outcomes {fraction(util['outcomes'])}",
        ]
    )


def markdown(r):
    leak, utility = r["leak"], r["utility"]
    lines = [
        "# Giri · synthetic evaluation",
        "",
        "```text",
        summary(r),
        "```",
        "",
        (
            "Full synthetic pack including screenshots and scanned pages. The harness reads the released pixels independently."
            if r.get("candidate") == "m4"
            else "Text and spreadsheet evaluation. Identity links cover visible tokenized values. Raster content is deferred to M4."
            if r.get("candidate") in {"m2", "m3", "m4"}
            else "M1 measures fixed-format text only. Consistency checks repeated values. Roster labels identify the original pack groups. Images and roster joins are deferred."
            if r.get("candidate") == "m1"
            else "The M0 pass-through candidate makes no redactions. Exposed counts include repeated plants."
        ),
        "Correct quarantines earn no detection credit. Ratios below show successes over eligible checks.",
        "",
    ]
    for title, entries in [
        ("Removal by type", leak["by_type"]),
        ("Removal by evidence", leak["by_evidence"]),
        ("Removal by group", leak["by_group"]),
        ("First detection", leak["first_found"]),
        ("Audit queries", utility["joins"]["questions"]),
        ("Quarantine reasons", utility["by_reason"]),
    ]:
        lines.extend([f"## {title}", "", "| Category | Correct | Percent |", "|---|---:|---:|"])
        for key, value in sorted(entries.items()):
            pct = f"{100 * value['correct'] / value['total']:.2f}%" if value["total"] else "n/a"
            lines.append(f"| {key} | {fraction(value)} | {pct} |")
        lines.append("")
    lines.extend(["## Checks", ""])
    for key, passed in sorted({**r["marks"], **r["checks"]}.items()):
        lines.append(f"- {key} {'PASS' if passed else 'FAIL'}")
    lines.extend(
        [
            "",
            "## Preserved-value misses",
            "",
            ", ".join(utility["lost_ids"]) or "None",
            "",
            "## Timing",
            "",
            f"Total {r['timings_ms']['total']} ms",
            "",
            "Candidate time including replays",
            "",
        ]
    )
    for kind, ms in sorted(r["timings_ms"]["candidate_including_replays"].items()):
        lines.append(f"- {kind} {ms} ms")
    return "\n".join(lines) + "\n"


def write(report, root: Path):
    root.mkdir(parents=True, exist_ok=False)
    (root / "report.md").write_text(markdown(report), encoding="utf-8")
    (root / "report.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
