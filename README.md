# Giri

[![Synthetic gate](https://github.com/kkmookhey/giri/actions/workflows/gate.yml/badge.svg)](https://github.com/kkmookhey/giri/actions/workflows/gate.yml)

**Can an auditor still spot a leaver with an active account after every name has been removed?**

Giri tests whether a document scrubber can protect personal information and preserve the evidence an auditor needs. It generates six fictional engagements, follows identities across files, and runs the same audit queries before and after processing.

> **M0 · Synthetic benchmark only.** The bundled candidate leaves everything exposed. Never give Giri client material. M0 does not include a production scrubber or a clean-zone writer.

## Try it locally

With CPython **3.12.13** and a POSIX shell, clone the repository and run the demo. No package install, model weights or API keys are needed.

```sh
git clone https://github.com/kkmookhey/giri.git
cd giri
./scrub demo
```

```text
Giri M0 | 310 files | 6 engagements | seed 20261212

Strategy         Exposed    Preserved   Joins   Outcomes  Result
Unchanged           9653    6431/6431   30/30    289/310    FAIL
Quarantine all         0       0/6431    0/30      2/310    FAIL
```

Both failures are intentional. The first strategy leaves every planted secret and personal value visible. The second blocks the auditor from answering any of the 30 questions. Only two files actually call for the unsupported-type reason that the second strategy assigns to every file.

The demo computes both rows on a temporary synthetic pack. To try another pack, pass `--seed 42`.

## Run the full gate

Run the unit tests, calibration checks and two seeded evaluations with Make.

```sh
make gate
```

The command runs the tests and evaluates **310 files twice**, first with the development seed and then with a new seed. Each evaluation should print `FAIL`. The command should finish with **M0 gate PASS**. A crash, missing report, missed leak or unexpected success fails the gate.

If the pinned interpreter is named differently, use `make gate PYTHON=/path/to/python`. On macOS the launcher uses the OS network sandbox. On other systems the Python audit guard still applies. See [isolation limits](docs/benchmark.md#isolation).

## Read a scorecard

| Signal | What it catches |
|---|---|
| Exposure | A value surviving in text, images, paths, hidden Office content, manifests or captured output |
| Preservation | A missing timestamp, changed role, masked host or lost table cell |
| Identity | One person splitting into several tokens, or a token reused across people or engagements |
| Audit queries | Different answers about leavers, late disables, stale logons, external admins or firewall rules |
| Outcomes | A file released in error, a wrong quarantine reason or a candidate that quarantines everything |

The pass-through candidate should preserve every audit answer and expose every planted removal. Tests independently construct expected outputs and check failures in both directions. [See how scoring works](docs/benchmark.md).

## Reproduce one seed

Use new output directories for every run. The generator refuses to overwrite previous work.

```sh
./scrub generate --seed 20261212 --pack build/example
./scrub eval --pack build/example --report build/results
```

An evaluation exit code of **3** means the candidate missed the pass marks. Code **1** means the operation failed. Code **0** is reserved for a passing candidate. Read `build/results/report.md` or inspect `report.json` for machine-readable counts, miss IDs, checks and timings. The pack stays local.

## Where to start

- [Benchmark internals](docs/benchmark.md) covers the synthetic formats, scope and repeatability.
- [Contribution guide](CONTRIBUTING.md) explains how to add a regression test.
- [Security and data handling](SECURITY.md) documents what can be shared.
- [Scoring rules](docs/benchmark.md#pass-marks) describe how the two scorecards are evaluated.
- [Dependency inventory](THIRD-PARTY.md) lists the runtime and CI prerequisites.

## Release status

M0 provides a benchmark. The first text scrubber is planned for M1. Giri is licensed under the [Apache License 2.0](LICENSE).
