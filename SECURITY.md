# Security and data handling

Giri handles synthetic examples only. Read the [text extraction limits](docs/text-path.md#coverage-and-limits), [model limitations](docs/ner.md#interpret-the-results) and [image limitations](docs/images.md#limits) before running it. The pass-through candidate exposes the original contents. Keep real evidence out of the repository, command line, reports, issues and pull requests.

Report security concerns privately through [GitHub security advisories](https://github.com/kkmookhey/giri/security/advisories/new). Include the code revision, synthetic seed, affected component, expected outcome and observed counts. Never attach raw evidence, credentials, vault entries or client identifiers.

Protect the entire working directory, including the local vault and staging area. Keep each 32-byte key in a separate owner-only file. Never include a key in an issue, log, commit or release. Use temporary directories for smoke tests. Local cleanup and retention are the operator’s responsibility.

The fixture readers implement a narrow generated subset of each file format. They are unsuitable for arbitrary or untrusted documents. Consult the [isolation limits](docs/benchmark.md#isolation) before running a candidate.
