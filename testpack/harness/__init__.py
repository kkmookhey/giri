"""Scoring API. Only the evaluator sees the answer key."""

from time import perf_counter

from .joins import compare
from .run import execute
from .scoring import score


def evaluate(pack, factory):
    start = perf_counter()
    try:
        results, logs, checks, isolated, times = execute(pack, factory)
    except Exception:
        # Never relay a candidate's diagnostics, exception arguments or traceback.
        raise RuntimeError("candidate execution failed") from None
    joins = compare(pack, results)
    report = score(pack, results, logs, checks, isolated, joins)
    report["timings_ms"] = {
        "candidate_including_replays": times,
        "total": round(1000 * (perf_counter() - start), 3),
    }
    return report
