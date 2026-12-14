# Contributing to Giri

Start with [the experiment and its limits](docs/benchmark.md). Use synthetic data only. A reproducible seed and failing assertion make a useful bug report.

1. Write a focused test first. Good controls include an isolated leak, a missing preserved value, a changed audit answer and a wrong quarantine reason.
2. Run `make setup` once, then `make test`. Verify that the new test fails for the intended reason before changing the implementation.
3. Keep changes scoped to the current milestone. Use the standard library where practical. Record license and exact version before introducing any dependency.
4. Run `make gate` and include both seeds and both scorecard summaries in the review. Both M0 pass-through evaluations must fail and both seeds must pass each of M1 through M4, including the [model-only controls](docs/ner.md#trace-a-detection) and [pixel checks](docs/images.md#what-the-gate-measures). Run `make smoke` for the command-line checks.

Do not commit packs, reports, credentials or client data. Never edit generated labels, remove a case, special-case a synthetic value or loosen a pass mark. Discuss changes to scoring rules with the maintainer first. Include the reason and an independent synthetic example.

Useful starting points include adding a synthetic spelling variant, exercising another table layout or building a focused scorer regression test. Keep the candidate independent of answer keys and seed-specific values.

## Check the source bundle

Run `make bundle` to write a ZIP and SHA-256 checksum under `dist/`. Packaging uses an explicit list in [scripts/bundle.py](scripts/bundle.py). Add new source and test modules there. The gate checks that source modules, tests, contributor documentation and their relative links travel together. Unpack the archive in an empty directory, run `make setup` or copy the verified, platform-matched `build/deps` and `build/models` directories, then run `make gate` there before a release.
