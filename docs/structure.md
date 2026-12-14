# Spreadsheet evidence and identity joins

Only use fictional data. Run `make setup` and `make smoke` first. The second half of the smoke test adds an employee roster, then verifies that a name in prose and the corresponding login, email and staff ID in a table share one number.

## Process a batch

Use the setup in the [text walkthrough](text-path.md#process-a-small-sample). Place all files for the engagement inside the input directory. Include relative roster paths in the policy.

```yaml
synthetic: true
engagement_id: eng-demo
domains_internal: [office.invalid]
name_list_files: [people.csv]
service_accounts: [svc_sync]
mailbox_allowlist: [helpdesk@office.invalid]
site_addresses: [Main Campus]
```

For example, save this fictional table as `people.csv`.

```csv
Full name,Login,Work email,Employee ID,Last logon
Rowan Example,rexample,rowan@office.invalid,E-912,2026-10-12
```

Add a text file with the sentence “R. Example confirmed the permit.” Run `./scrub run` as in the walkthrough. Review the two outputs. The name, login, email and employee ID should share a numeric identity. The logon date should remain intact. Keys must stay outside the input and output trees.

## Data flow

- The CLI prepares one engagement at a time. A missing, invalid or unsafe roster aborts preparation. Roster files take priority over the rest of the batch. The candidate never receives evaluation labels.
- The XLSX reader uses the bounded Docling archive utilities. It resolves local worksheet relationships and shared strings. It preserves visible cells in order, handles gaps in the grid and omits hidden sheets, rows, columns and comments. Card preflight includes hidden data. Formula cells, merged grids and external worksheet targets fail closed. Only common built-in Excel date styles are converted. Other numeric cells retain their underlying value.
- Column labels identify human names, accounts, addresses, employment attributes, identifiers and secrets. Service identities and explicitly permitted sites, mailboxes and phones are checked separately. The renderer produces a full CSV and a 20-row preview for large tables.
- Explicit row relationships connect email, login and employee ID. A birth date or salary never establishes a link on its own. The authenticated vault supplies earlier links for later batches. Conflicting staff IDs stop preparation. Submit the most complete roster first. Already published identities cannot be silently renumbered by a later merge.
- A named roster enables case- and punctuation-insensitive matching in prose. An initial plus surname must have one owner. Ambiguous references stop the release. With no named roster, structured fields still establish links. The system does not turn every table into a free-text name list.
- The release gate independently reconstructs the expected substitutions, including the identity number, and checks all artifacts. The manifest records the source step of each substitution. Large-table counts include repeated tokens in the preview.

## Verification

```sh
./scrub generate --seed 20261212 --pack build/m2-pack
./scrub eval --milestone m2 --pack build/m2-pack --report build/m2-report
```

M2 evaluates 217 cases across six engagements. The 93 raster cases remain in the original M0 controls until the image milestone. The [evaluator](../testpack/harness/structured.py) checks visible cell locations, table shape, companion previews, all planted removals including hidden data, and consistency across file types. It compares the actual account sets returned by all five [audit queries](../testpack/harness/joins.py). Correct quarantines earn no recall credit. Identity consistency counts visible linked occurrences. Original filenames and hidden data are covered by the leakage scan and have no visible token requirement.
