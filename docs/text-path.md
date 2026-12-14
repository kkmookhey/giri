# M1 text path

This page describes the M1 baseline. The current CLI also supports [structured batches and rosters](structure.md) and uses [local name detection](ner.md) and [image processing](images.md) by default.

Giri rebuilds synthetic documents for audit review. Markdown is the first output format. The input stays unchanged. Nothing in this milestone establishes safety for client evidence.

## Process a small sample

Run `make setup` at the repository root with CPython 3.12.13, pip and a C11 compiler. This is the only command that needs package downloads. For offline installation, prepare the [wheelhouse and pinned model cache](ner.md#build-once). The installer requires exact hashes in [requirements.lock](../requirements.lock). The launcher uses the repository's isolated package directory and ignores user site packages.

The following POSIX example creates disposable synthetic input, a policy and a private 32-byte key. Keep the key outside the input and output trees.

```sh
umask 077
demo=$(mktemp -d)
mkdir "$demo/input"
printf '%s\n' 'synthetic: true' 'engagement_id: eng-demo' \
  'domains_internal: [office.invalid]' > "$demo/config.yaml"
python3.12 -IS -c 'import os,sys; sys.stdout.buffer.write(os.urandom(32))' > "$demo/key"
printf '%s\n' 'Contact: sample@office.invalid' 'Host: edge.invalid' \
  'password=fictional-value' > "$demo/input/review.conf"
./scrub run --engagement eng-demo --config "$demo/config.yaml" \
  --key-file "$demo/key" --in "$demo/input" --out "$demo/result"
cat "$demo"/result/clean/eng-demo/*/*.md
cat "$demo"/result/clean/eng-demo/*/manifest.json
```

Look for an internal email token, the original host and a secret token. The numbers depend on your key. Add a second file with `printf 'CVV=321\n' > "$demo/input/card.txt"` and rerun the same command. Expect exit 2, one release and one quarantine record. `make smoke` automates these checks and removes its own temporary files. Remove the example directory and its key after review.

| Command | Exit status |
|---|---|
| `scrub run` | 0 all released, 2 at least one quarantine, 1 operational failure |
| `scrub eval --milestone m1` | 0 pass, 3 score failure, 1 operational failure |
| `scrub eval` without a milestone | Original M0 pass-through control, expected 3 |

Only set `synthetic: true` for generated evidence. This flag records the operator's assertion. It cannot determine a document's origin. Use opaque engagement IDs starting with `eng-`. Use a different random key for each engagement and keep it for any replays. A wrong key or modified vault stops processing. Avoid sharing the output tree with other accounts.

Optional policy lists include `domains_internal`, `service_accounts`, `mailbox_allowlist`, `phone_allowlist` and `site_addresses`. Use lowercase domains, email addresses and account names. Hosts, IPs and organization names remain visible. Requests for host masking, client-name masking or a roster are rejected. Staff-name policy in correspondence and the two unconfirmed regional checksums remain open.

## How a release works

1. **Read and identify.** The CLI accepts one file or a folder. Raw bytes determine the SHA-256 identifier. A batch deduplicates identical bytes within one engagement. Original names undergo a card check and stay out of all published paths. Only opaque IDs are used.
2. **Extract.** [Adapters](../scrubber/intake/__init__.py) build [immutable blocks](../scrubber/model.py) with source parts, lines, page or cell coordinates, relationships and image references where available. The format-independent representation stays in memory. PDF text order follows the source stream. Docling JSON references are local. No external link is resolved.
3. **Find spans.** [Deterministic rules](../scrubber/rules/__init__.py) check card data before tokenisation. Recognizers use structure, patterns, Luhn, Verhoeff and IBAN mod 97. A labelled hexadecimal digest can contain decimal runs. The rule distinguishes complete digests from standalone card fields and masks the digest. Overlapping observations expand the covered region. No reviewer or language model runs in M1.
4. **Issue tokens.** A keyed digest of type and canonical value gives an engagement-specific 96-bit number, displayed as 29 decimal digits. The email domain determines its class. M1 links repeated values of the same type. Cross-type identity resolution and spelling variants require the M2 roster. The [vault](../scrubber/tokens/__init__.py) derives separate encryption and identity keys. AES-256-GCM authenticates the engagement and format version. Writes use a new nonce, an engagement lock, private permissions, fsync and atomic replacement. The vault is a local encrypted envelope, despite its `.db` suffix.
5. **Rebuild.** The [exporter](../scrubber/export.py) receives masked blocks. Literal content uses code blocks. Small tables render as pipe tables. More than 200 data rows produce a CSV and a 20-row preview. The renderer rejects formula-like CSV values. Metadata, comments, revisions, original paths and relationships stay outside the published payload.
6. **Verify and publish.** Only [the gate](../scrubber/gate/__init__.py) writes under `clean/`. It reconstructs substitutions from mandatory spans and vault entries, scans final text, checks the exporter against the approved Markdown rendering and reopens staged files to verify paths, token counts and SHA-256 digests. A new exporter needs its own verification policy. After the vault is saved, a directory rename exposes the complete set. A failed check withdraws an older release for the same ID and records a reason. Work, vault and quarantine directories remain private. No answer key participates in release.

The manifest records input and output digests, byte count, type, step and token counts, config hash, versions, timing and check time. The evaluation compares content byte for byte and ignores only the two timestamps and timing measurements in manifests. A manifest proves local consistency at release. It is unsigned and cannot authenticate later changes by someone with write access.

## Coverage and limits

| Input | M1 behaviour |
|---|---|
| UTF-8 text, logs, INI, configuration, Markdown | Literal blocks. Recognizes labelled values and common fixed formats. |
| JSON, YAML, XML | Flattened scalar paths for review. Rejects duplicate JSON/YAML keys, YAML aliases, XML DTDs and unsupported multiline structures. |
| Text PDFs | Strict native text extraction with pypdf. Embedded images, forms, attachments and empty text fail closed. No layout inference or OCR. |
| DOCX and PPTX | Docling's bounded archive reader and table utilities plus specialized XML traversal. Handles body text and simple tables. No promise of visual fidelity, complex drawings or nested table support. |
| DoclingDocument JSON | Traverses the body, text groups, tables, page provenance and picture references. |
| CSV | Docling dialect detection, cell-by-cell fixed rules and explicit labels. Recognized roster and HR columns stop pending M2. XLSX is outside M1. |
| Plain text mail and chat | Parses plain EML headers and body. External display names are masked. Recognized internal senders or staff display names, ambiguous chat, MIME attachments and multipart content stop. |
| ZIP | A single member can recurse through intake with depth and expansion bounds. Multi-member fan-out is deferred. |
| Raster content | References remain in the intermediate document. M1 stops release. M4 processes [supported local images](images.md#limits). |

A successful run means the configured checks passed. It cannot rule out unknown secret formats, unlabeled names or addresses, embedded identifiers, multilingual ambiguity or inference from surviving evidence. Do not use this build to decide whether a real file may leave a protected environment. The local writer has no distributed transaction, key service, retention worker or process-level separation of duties. Process one engagement at a time on a trusted local POSIX filesystem. Workloads that require hostile-input isolation, automatic deletion or rehydration are out of scope.

## Reproduce the M1 evaluation

```sh
./scrub generate --seed 20261212 --pack build/pack
./scrub eval --milestone m1 --pack build/pack --report build/m1
```

Use fresh directories. The unchanged [M0 generator and answer key](../testpack/generator/__init__.py) supply 310 cases. [M1 evaluation](../testpack/harness/text.py) scores 122 per seed. These are 30 configurations, 25 policies, 10 native reports, 20 mail or chat exports, 10 presentations, 10 scan-tool CSVs, 5 archives and 12 failure cases. The other 188 need spreadsheet identity handling or raster processing. They remain in the M0 controls.

- The leak score scans all selected releases, companions, paths, metadata and captured diagnostics. A three-digit security code can coincide with a verified byte count, digest or elapsed time. The harness records both actual monotonic clock readings and requires an exact match with the on-disk duration for each release. The evaluator accounts for those matches only at independently reproduced positions. A matching number in evidence or unexplained metadata still fails.
- Correct quarantines earn no detection credit. All five card-related cases must stop. The harness injects missed detection, timeout and model error at the component boundary. The latter tests failure routing only. No reviewer has been built.
- The utility score checks preserved fields, table shape, repeated typed values, email class, vault isolation, per-file outcomes and one firewall query per engagement. Roster labels in the report identify pack groups. M1 never loads an HR roster.
- Each seed includes fresh-state replay, engagement reordering, isolated runs and paired injection controls. The test runner measures first-pass candidate time and total evaluation time separately. A new seed changes synthetic values. It does not measure real-world accuracy.

Read the [M0 benchmark](benchmark.md) for the original full-corpus controls. [M2](structure.md) adds identity joins across spreadsheets and the four remaining audit questions.
