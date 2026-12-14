# Giri

[![Synthetic gate](https://github.com/kkmookhey/giri/actions/workflows/gate.yml/badge.svg)](https://github.com/kkmookhey/giri/actions/workflows/gate.yml)

**Can an auditor still find a risky firewall rule after credentials and personal details have been removed?**

Giri tests whether a document scrubber can protect personal information and preserve the evidence an auditor needs. It generates six fictional engagements, follows identities across files, and runs the same audit queries before and after processing.

> **M4 · Synthetic evidence only.** Never give Giri client material. Giri links people across documents, spreadsheets and screenshots. It uses local OCR and name detection, keeps sensitive values in an encrypted engagement vault and checks the scrubbed Markdown and redacted pixels before release.

## Run the scrubber

Use CPython **3.12.13**, pip, Make, a C11 compiler and a POSIX shell on Apple Silicon or Linux. See [supported platforms and offline setup](docs/ner.md#build-once).

```sh
git clone https://github.com/kkmookhey/giri.git
cd giri
make setup
make smoke
```

Setup installs pinned wheels and verifies about 1.16 GB of model files. Processing runs offline. The smoke test verifies a safe release, card quarantine, a roster join and unlabelled names in prose and a table. It also processes two synthetic print images through PaddleOCR. [Inspect the image releases](docs/images.md#inspect-a-release) to see which pixels survived. [Walk through a synthetic file](docs/text-path.md) to inspect the Markdown output and manifest.

## Compare the M0 controls

The benchmark demo works with the standard library alone.

```sh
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

After setup, run the unit tests, calibration checks and both seeded evaluations.

```sh
make gate
```

For each of two seeds, the unchanged M0 control must fail on 310 files and the M1 candidate must pass on 122 text and failure cases. M2 adds 95 files, all five audit queries and cross-file identity checks. M3 runs the two-model ensemble on those 217 cases and adds a separate 36-case control with unlabelled names. M4 covers all 310 inputs, checks the released pixels and adds separate PNG and JPEG print controls. Look for **Cumulative M4 gate PASS**. The gate checks the reports independently. No repository popularity metric affects acceptance.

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
./scrub eval --milestone m4 --pack build/example --report build/results
```

An evaluation exit code of **3** means the candidate missed the pass marks. Code **1** means the operation failed. Code **0** is reserved for a passing candidate. Read `build/results/report.md` or inspect `report.json` for machine-readable counts, miss IDs, checks and timings. The pack stays local.

## Where to start

- [Images and scans](docs/images.md) follows an OCR result from source coordinates to verified redaction.
- [Local name detection](docs/ner.md) explains the model controls and the network-disabled worker.
- [Spreadsheet walkthrough](docs/structure.md) covers rosters and audit joins.
- [Benchmark internals](docs/benchmark.md) covers the synthetic formats, scope and repeatability.
- [Contribution guide](CONTRIBUTING.md) explains how to add a regression test.
- [Security and data handling](SECURITY.md) documents what can be shared.
- [Scoring rules](docs/benchmark.md#pass-marks) describe how the two scorecards are evaluated.
- [Dependency inventory](THIRD-PARTY.md) lists the runtime and CI prerequisites.

## Release status

M4 covers synthetic text, spreadsheets, screenshots and simple scans. See [image limitations](docs/images.md#limits) for supported layouts. Name thresholds and face-detection policy remain open. The [model limitations](docs/ner.md#interpret-the-results) apply even to a green gate. Giri is licensed under the [Apache License 2.0](LICENSE).
