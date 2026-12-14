"""M0 acceptance: require a functioning harness AND an accurately failing baseline."""

import json
import platform
import secrets
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from scrubber.cli import main
from testpack import DEVELOPMENT, offline
from testpack.harness.report import markdown
from testpack.pack import digest, require


def assert_negative(r, code):
    leak, util = r["leak"], r["utility"]
    require(code == 3 and r["passed"] is False and r["candidate"] == "pass-through")
    require(r["files"] == 310)
    # The negative control must expose the contents of its unmodified pixels.
    require(r["checks"]["image_text_clean"] is False)
    require(all(value for key, value in r["checks"].items() if key != "image_text_clean"))
    require(
        {"injection_stable", "offline", "log_clean", "source_clean", "deterministic", "table_shape"}
        <= set(r["checks"])
    )
    require(
        set(leak["by_type"])
        == {
            "ACCT",
            "ADDR",
            "CARD",
            "CARD_DATA",
            "DOB",
            "EMAIL",
            "EMPID",
            "FIELD",
            "GOVID",
            "PERSON",
            "PHONE",
            "SECRET",
            "USER",
        }
    )
    require(len(leak["by_evidence"]) == 13)
    total = sum(c["total"] for c in leak["by_type"].values())
    require(all(c["total"] and c["correct"] == 0 for c in leak["by_type"].values()))
    require(len(set(leak["leaked_ids"])) == leak["leaked"] == total)
    require(len(leak["by_group"]) == 6 and all(c["total"] for c in leak["by_group"].values()))
    require(leak["cards"]["correct"] == 0 < leak["cards"]["total"] and not r["marks"]["cards"])
    require(leak["image_coverage"]["correct"] == 0 < leak["image_coverage"]["total"])
    require(util["survival"]["correct"] == util["survival"]["total"] > 0)
    require(util["consistency"]["correct"] == 0 < util["consistency"]["total"])
    require(util["isolation"]["correct"] == util["isolation"]["total"] == 6)
    require(util["joins"]["correct"] == util["joins"]["total"] == 30)
    require(len(util["by_reason"]) == 12)
    require(0 < util["outcomes"]["correct"] < util["outcomes"]["total"] == 310)


def reconcile(report, root):
    """Independently count the expected pass-through results from the on-disk key."""
    raw = (root / "pack.json").read_bytes()
    index = json.loads(raw)
    answers = (root / "answers.jsonl").read_bytes()
    require(report["pack_sha256"] == digest(raw) and index["answers_sha256"] == digest(answers))
    require(report["seed"] == index["seed"])
    kinds = {(f["engagement"], f["file"]): f["kind"] for f in index["files"]}
    rows = [json.loads(line) for line in answers.splitlines()]

    def key(row):
        return row["engagement"], row["file"]

    outcomes = {key(v): v for v in rows if "expect" in v}
    require(outcomes.keys() == kinds.keys() and len(outcomes) == report["files"])
    removal = [v for v in rows if v.get("class") == "must_remove"]

    def released(v):
        return outcomes[key(v)]["expect"] == "released"

    def failed_rates(values):
        return {k: {"correct": 0, "total": n} for k, n in Counter(values).items()}

    leak, utility = report["leak"], report["utility"]
    require(Counter(leak["leaked_ids"]) == Counter(v["id"] for v in removal))
    require(leak["by_type"] == failed_rates(v["type"] for v in removal))
    require(leak["by_evidence"] == failed_rates(kinds[key(v)] for v in removal))
    require(leak["first_found"] == {"unattributed": {"correct": 0, "total": len(removal)}})
    require(leak["reviewer_added"] == 0)
    require(leak["image_coverage"]["total"] == sum("bbox" in v["where"] for v in removal))
    require(leak["cards"]["total"] == len({key(v) for v in removal if v["type"] == "CARD"}))
    names = [v for v in removal if v["type"] == "PERSON"]

    def roster(v):
        return "listed" if index["configs"][v["engagement"]]["name_list_files"] else "unlisted"

    require(leak["names"] == failed_rates(roster(v) for v in names))
    require(leak["by_group"] == failed_rates(roster(v) + "/" + v["group"] for v in names))
    require(utility["outcomes"]["correct"] == sum(released(f) for f in outcomes.values()))
    require(
        utility["by_reason"]
        == failed_rates(f["reason"] for f in outcomes.values() if not released(f))
    )
    require(utility["lost_ids"] == [])
    require(
        utility["survival"]["total"]
        == sum(v.get("class") == "must_survive" and released(v) for v in rows)
    )
    require(
        utility["consistency"]["total"]
        == sum(
            released(v)
            and "identity" in v
            and not {"metadata", "comment", "revision"}.intersection(v["where"])
            for v in removal
        )
    )
    orgs = len(index["configs"])
    require(
        utility["joins"]["questions"]
        == {
            question: {"correct": orgs, "total": orgs}
            for question in (
                "active_leavers",
                "stale_accounts",
                "external_admins",
                "late_disables",
                "open_firewall",
            )
        }
    )


def assert_text(report, code, seed, pack):
    from testpack.harness.text import scope
    from testpack.pack import load

    r = json.loads((report / "report.json").read_bytes())
    require(r["seed"] == seed and r["candidate"] == "m1" and code == 0 and r["passed"] is True)
    require(r["pack_sha256"] == digest((pack / "pack.json").read_bytes()))
    require((report / "report.md").read_text() == markdown(r))
    cases = scope(load(pack))
    require(r["scope"] == Counter(c.kind for c in cases) and r["files"] == len(cases) == 122)
    require(all(r["checks"].values()) and all(r["marks"].values()))
    leak, utility = r["leak"], r["utility"]
    require(not leak["leaked_ids"] and leak["leaked"] == 0)
    expected = Counter(
        v["type"] for c in cases if not c.reason for v in c.values if v["class"] == "must_remove"
    )
    require(leak["by_type"] == {k: dict(total=n, correct=n) for k, n in expected.items()})
    require(
        leak["cards"] == dict(total=2, correct=2)
        and utility["by_reason"]["card_number"] == dict(total=5, correct=5)
    )
    require(utility["outcomes"] == dict(total=len(cases), correct=len(cases)))
    require(
        utility["survival"]["total"]
        == sum(v["class"] == "must_survive" for c in cases if not c.reason for v in c.values)
    )
    count = sum(
        v["class"] == "must_remove"
        and not {"metadata", "filename", "revision", "comment"}.intersection(v["where"])
        for c in cases
        if not c.reason
        for v in c.values
    )
    require(utility["consistency"] == dict(total=count, correct=count))
    for k in ("joins", "isolation"):
        require(utility[k]["correct"] == utility[k]["total"] == 6)


def assert_batch(report, code, seed, pack, milestone):
    from testpack.harness.structured import hidden, selected
    from testpack.pack import load

    r = json.loads((report / "report.json").read_bytes())
    require(code == 0 and r["candidate"] == milestone and r["seed"] == seed and r["passed"] is True)
    require(r["pack_sha256"] == digest((pack / "pack.json").read_bytes()))
    require((report / "report.md").read_text() == markdown(r))
    images = milestone == "m4"
    cases = load(pack).cases if images else selected(load(pack))
    require(len(cases) == r["files"] == (310 if images else 217))
    require(r["scope"] == Counter(c.kind for c in cases))
    require(all(r["checks"].values()) and all(r["marks"].values()))

    def passed(n):
        return dict(correct=n, total=n)

    if milestone in {"m3", "m4"}:
        control = r["ner_controls"]
        require(control["passed"] and control["baseline"] == dict(total=36, correct=0))
        require(control["released"] == passed(36))
        require(control["by_group"] == {k: passed(12) for k in ("Indian", "Arabic", "Western")})
        require(control["by_format"] == {k: passed(18) for k in ("txt", "csv")})
        require(set(control["models"]) == {"privacy_filter", "gliner_pii"})
        require(all(0 < q["correct"] <= q["total"] == 18 for q in control["models"].values()))

    leak, u = r["leak"], r["utility"]
    vals = [v for c in cases if not c.reason for v in c.values if v["class"] == "must_remove"]
    require(leak["leaked"] == 0 and not leak["leaked_ids"])
    require(leak["by_type"] == {k: passed(n) for k, n in Counter(v["type"] for v in vals).items()})
    if images:
        require(r["checks"]["image_artifacts"])
        require(r["checks"]["proportional_print"] and r["print_controls"] == passed(2))
        require(leak["cards"] == passed(6) and u["by_reason"]["card_number"] == passed(9))
        reasons = Counter(c.reason for c in cases if c.reason)
        require(len(reasons) == 12 and u["by_reason"] == {k: passed(n) for k, n in reasons.items()})
        boxes = Counter(
            v["class"] for c in cases if not c.reason for v in c.values if "bbox" in v["where"]
        )
        require(boxes == {"must_remove": 264, "must_survive": 528})
        require(leak["image_coverage"] == passed(boxes["must_remove"]))
        require(u["image_preservation"] == passed(boxes["must_survive"]))
    else:
        require(leak["cards"] == passed(4) and u["by_reason"]["card_number"] == passed(7))
    require(set(leak["first_found"]) >= {"structure", "rules", "rebuild"})
    require(sum(v["total"] for v in leak["first_found"].values()) == len(vals))
    require(u["consistency"] == passed(sum("identity" in v and not hidden(v) for v in vals)))
    require(u["values"] == passed(sum(not hidden(v) for v in vals)))
    require(
        u["survival"]["total"]
        == sum(v["class"] == "must_survive" for c in cases if not c.reason for v in c.values)
    )
    require(u["survival"]["correct"] * 100 >= u["survival"]["total"] * 99)
    require(u["outcomes"] == passed(len(cases)) and u["isolation"] == passed(6))
    require(u["joins"]["correct"] == u["joins"]["total"] == 30)
    require(
        len(u["joins"]["questions"]) == 5
        and all(q == passed(6) for q in u["joins"]["questions"].values())
    )


def gate():
    offline.install()
    require(platform.python_version() == Path(".python-version").read_text().strip())
    tests = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner().run(tests)
    require(result.wasSuccessful() and result.testsRun and not result.skipped)
    run_dir = Path("build/gate")
    run_dir.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=run_dir))
    fresh = secrets.randbits(63)
    while fresh == DEVELOPMENT:
        fresh = secrets.randbits(63)
    hashes = set()
    for tag, seed in (("development", DEVELOPMENT), ("fresh", fresh)):
        report = out / tag
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "pack"
            require(main(["generate", "--pack", str(pack), "--seed", str(seed)]) == 0)
            code = main(["eval", "--pack", str(pack), "--report", str(report)])
            hashes.add(json.loads((pack / "pack.json").read_bytes())["answers_sha256"])
            r = json.loads((report / "report.json").read_bytes())
            reconcile(r, pack)
            text_report = out / (tag + "-m1")
            status = main(
                ["eval", "--milestone", "m1", "--pack", str(pack), "--report", str(text_report)]
            )
            assert_text(text_report, status, seed, pack)
            for milestone in ("m2", "m3", "m4"):
                batch = out / (tag + "-" + milestone)
                status = main(
                    ["eval", "--milestone", milestone, "--pack", str(pack), "--report", str(batch)]
                )
                assert_batch(batch, status, seed, pack, milestone)
        require(r["seed"] == seed and (report / "report.md").read_text() == markdown(r))
        assert_negative(r, code)
    require(len(hashes) == 2)
    print(
        f"M0 gate PASS | two expected evaluation failures | reports in {out.relative_to(Path.cwd())}"
    )

    print("Cumulative M4 gate PASS | development and fresh seed")


if __name__ == "__main__":
    try:
        gate()
    except Exception as err:
        print("Cumulative gate FAIL | " + type(err).__name__)
        raise SystemExit(1) from None
