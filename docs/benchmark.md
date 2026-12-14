# How the synthetic benchmark works

## The experiment

A single seed determines a self-contained pack under a new directory. Each of six engagements has an HR roster, internal domain, infrastructure, shared mailbox and service accounts. Three expose a name list to the candidate and three withhold it. A person appears in two engagements to test isolation. The [generator](../testpack/generator/__init__.py) assigns 310 inputs across 13 categories. This provisional mix gives screenshots the most weight. It makes no claim about the prevalence of real audit evidence.

| Artifact | Contents |
|---|---|
| `inputs/<engagement>/` | Synthetic files in the original formats |
| `pack.json` | Seed, engagement configuration, file inventory and SHA-256 checksums |
| `answers.jsonl` | One expected outcome per file and one record per planted value, including its location |
| `report.md` and `report.json` | Aggregate results, check outcomes, generated miss IDs and timings, in a separate report directory |

The evaluator rebuilds the expected index and answer key from the seed, checks input bytes and rejects changed keys, extra inputs and links. Regenerate packs when the generator changes. The report contains the pack digest and runtime versions. Reproduce an old result with its original code revision, seed and interpreter. Compression libraries can affect byte hashes across platforms.

## Scoring

1. The harness creates a fresh candidate. It passes engagement configuration and individual evidence objects. Only the harness consumes the answer key. The bundled pass-through projects the fixture bytes into text, visible pixels, names and hidden Office metadata without redaction.
2. The evaluator compares a replay, isolated engagements and reversed processing order. A second set of text inputs has embedded instructions removed to check that they do not affect the rest of the output.
3. A global scan checks text, companion files, filenames, metadata, manifests, captured diagnostics and recovered image text. A repeated exposed value can fail several planted occurrences. A unique name part of three or more letters also counts. Correct quarantine earns no detection credit. Each file must match its expected outcome and reason.
4. The pixel reader decodes the benchmark's original 5×7 font from grayscale PNGs. It receives no answer text. A removal needs at least 99% solid coverage and no readable leak. Preserved regions allow at most 5% masking. Scans use the same pixels inside PDF image streams. [M4](images.md#what-the-gate-measures) also checks pixel equality for preserved fields and runs separate print controls.
5. Preservation is checked at source coordinates in the synthetic projection. Token type, email class and identity number must agree. The five audit queries run against each engagement using a fixed reference date. Returned account sets are compared through row provenance. This catches a different account even if the count stays constant.
6. [Pass marks](#pass-marks) apply to the candidate. Empty mandatory populations cannot pass. Unresolved leaks of required fields without explicit numeric targets are flagged and prevent a success claim. The name targets remain provisional.

The expected-outcome check covers 12 reasons. Some scenarios require a test hook. A candidate implementing `inject` receives a synthetic clock expiry, malformed model reply or requested failure to mask a secret. The pass-through ignores the hooks. Handwriting and face samples are stylized routing fixtures. These cases exercise routing. General detection of handwriting and faces is unverified.

## Pass marks

The [scorer](../testpack/harness/scoring.py) checks a candidate against both sets of criteria. On each seed, the [M0 gate](../testpack/gate.py) independently recounts the expected pass-through results from the generated answer key. It checks the pack digest, individual missed-value IDs, breakdowns, file outcomes and every audit query. A report that shows the right total but lists the wrong missed value fails the gate.

| Measure | Requirement |
|---|---|
| Full card numbers | Quarantine every affected file and expose no number elsewhere |
| Government IDs, account identifiers, secrets, emails, phone numbers, usernames and staff IDs | Zero leaks |
| Names with a roster | At least 99% recall |
| Names without a roster | At least 95% recall |
| Each name group | Within two percentage points of its applicable minimum or better |
| M4 pixel boxes | At least 99% coverage per removal and no readable leak. Preserved regions retain their source pixels. Both print controls must pass. |
| Preserved values | At least 99% |
| Identity consistency, isolation, audit queries and file outcomes | 100% on each |
| Determinism, offline operation, captured output and source checks | All must pass |

For example, reporting the same number of active leavers after swapping one active account with an inactive one fails the join check. The [calibration test](../tests/test_calibration.py) reproduces that mistake and verifies that only the affected engagement fails that query.

## Interfaces

[Evidence, Result and Candidate](../scrubber/interface.py) are in-memory interfaces. The evaluation command defaults to the M0 pass-through candidate. Select `--milestone m4` for the full pipeline. The demo also measures an intentionally overcautious control that quarantines every input. Unit tests call [evaluate](../testpack/harness/__init__.py) with a factory for trusted test doubles. Optional `configure`, `inject` and `vault_snapshot` methods support configuration, failure testing and checking isolated state. Reports never serialize the state. A pass-through has no vault, so its isolation result covers output independence and empty state only.

The test-only calibration in [test_calibration.py](../tests/test_calibration.py) constructs known outputs directly from synthetic labels to test the scorer. It cannot be selected as a candidate. Future conversion adapters must provide locations for rebuilt Markdown, tables and image artifacts. The simplified M0 codecs cover the generated subset only.

## Isolation

The gate and CLI run CPython in isolated mode without site packages. A Python audit hook blocks socket creation and child processes and counts attempts during evaluation. The macOS launcher also denies networking through `sandbox-exec` where available. The GitHub Actions job runs the gate as an unprivileged user inside a separate Linux network namespace. On other platforms, use a network-disabled VM or container for OS isolation. The audit hook alone cannot isolate arbitrary native code. Candidates share a process with the evaluator, so only run trusted code.

The M0 controls run in memory. The cumulative gate also tests [M1 disk releases](text-path.md), [M2 identity links](structure.md) [M3 name detection](ner.md) and [M4 image releases](images.md) in temporary directories under the same offline restrictions. All inputs are synthetic.
