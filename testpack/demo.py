"""A small demonstration of why leak counts alone cannot score a scrubber."""

import tempfile
from pathlib import Path

from scrubber.baseline import PassThrough
from scrubber.interface import Result
from testpack.generator import generate
from testpack.harness import evaluate
from testpack.harness.report import fraction
from testpack.pack import load, require


class QuarantineAll:
    def run(self, item):
        return Result(reason="unsupported_type")


def _row(label, report):
    utility = report["utility"]
    return (
        label,
        str(report["leak"]["leaked"]),
        fraction(utility["survival"]),
        fraction(utility["joins"]),
        fraction(utility["outcomes"]),
        "PASS" if report["passed"] else "FAIL",
    )


def demonstrate(seed):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "synthetic"
        generate(path, seed)
        pack = load(path)
    original = evaluate(pack, PassThrough)
    blocked = evaluate(pack, QuarantineAll)
    for r in (original, blocked):
        require(not r["passed"])
        require(r["checks"]["log_clean"] and r["checks"]["source_clean"] and r["checks"]["offline"])
    require(original["leak"]["leaked"] > 0 and original["marks"]["joins"])
    require(blocked["leak"]["leaked"] == 0 and blocked["utility"]["joins"]["correct"] == 0)
    require(blocked["utility"]["survival"]["correct"] == 0 and not blocked["marks"]["outcomes"])

    rows = [
        ("Strategy", "Exposed", "Preserved", "Joins", "Outcomes", "Result"),
        _row("Unchanged", original),
        _row("Quarantine all", blocked),
    ]
    print(f"Giri M0 | {len(pack.cases)} files | {len(pack.configs)} engagements | seed {seed}")
    print()
    for label, *fields in rows:
        print(
            f"{label:<15} {fields[0]:>8} {fields[1]:>12} {fields[2]:>7} {fields[3]:>10} {fields[4]:>7}"
        )
    print()
    print(
        "Unchanged files expose sensitive values. Quarantining every file loses every audit answer."
    )
    print("Demo complete. Both controls failed as expected. Run make gate for full verification.")
