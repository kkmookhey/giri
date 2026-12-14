# Local name detection

M3 is the default for `./scrub run`. It adds two independently trained taggers to the [M2 spreadsheet and identity path](structure.md). The command accepts synthetic inputs only. OCR, a reviewer and production deployment are outside this milestone.

## Build once

Use CPython 3.12.13, a C11 compiler named `cc`, Make and pip. The lock supports Apple Silicon on macOS 14 or newer and Linux on x86-64 or arm64 with compatible manylinux wheels. Build on a machine allowed to download public dependencies.

```sh
make setup
make smoke
```

Setup retrieves wheels from PyPI, a pinned ONNX Runtime C header from GitHub and about 1.15 GB of model files from Hugging Face. Allow space for temporary downloads and the installed dependencies. [Model revisions, sizes and SHA-256 hashes](../models.lock) and [wheel hashes](../requirements.lock) are part of the source. The build keeps model files under `build/models` and the isolated runtime under `build/deps`. Do not put evidence or credentials in either location.

To build on an isolated machine, copy the verified model directory including the header and supply the wheels for that platform. The offline build fails if a required asset is absent.

```sh
PIP_NO_INDEX=1 PIP_FIND_LINKS=/absolute/path/to/wheelhouse GIRI_OFFLINE_BUILD=1 make setup
```

There is no runtime downloader. Use a fresh process after changing models, device or dependencies. The command verifies the model files on initial load, and reuses the sessions in that process. Keep those files read-only and protect the lockfiles and executable. A hash check assumes a trusted source revision.

## Trace a detection

Follow the [small synthetic example](text-path.md#process-a-small-sample). Add an unlabelled sentence such as “The audit was performed by Maya Bennett in November.” to a text file and a notes cell. With the same key and engagement, the two releases should contain the same person token and keep the month. Check the `pipeline` field in Markdown and `counts_by_step`, `versions` and `outputs` in the adjacent manifest. `make smoke` verifies this example with the real CLI.

To measure the contribution of the models, compare these commands using new output directories.

```sh
./scrub generate --seed 20261212 --pack build/ner-pack
./scrub eval --milestone m2 --pack build/ner-pack --report build/ner-before
./scrub eval --milestone m3 --pack build/ner-pack --report build/ner-after
```

The original 217 non-raster cases already give the rules and column classifier strong hints. The [additional control](../testpack/harness/names.py) therefore generates 18 fictional people without any roster or explicit name field. Each appears once in prose and once in a free-text table cell. Indian, Arabic and Western name groups each contribute 12 occurrences. The harness checks the M2 baseline, probes each real model on all 18 sentences, then checks all 36 M3 releases, the surrounding words, the encrypted vault and the links across formats. Missing either model, masking a whole sentence or returning different identities for the two files fails the control. Supplemental counts stay separate from the original answer key.

## How the pipeline works

1. Rules check cards and fixed patterns. The engagement registry links structured identifiers and unambiguous roster variants. These steps run before model inference.
2. The [ensemble](../scrubber/ner/__init__.py) keeps earlier spans and hides classified text behind equal-length whitespace for inference. It preserves line breaks and original Unicode offsets. The models process remaining prose and free-text cells. Typed identifiers and audit fields have dedicated handling. The URL host and path and the private-key envelope stay outside the model input after rule processing.
3. [OpenAI Privacy Filter](https://huggingface.co/openai/privacy-filter) runs the publisher’s four-bit ONNX graph. A constrained decoder accepts only valid token sequences for whole or multi-token spans. Windows cover 256 tokens with 32 tokens of overlap. Date predictions are disabled. Explicit dates of birth remain covered by deterministic checks.
4. [Knowledgator GLiNER PII](https://huggingface.co/knowledgator/gliner-pii-base-v1.0) runs the publisher’s quantized ONNX graph. It scores candidate spans up to 12 words wide for names, logins, employee IDs, home addresses and passwords. Windows overlap by up to 11 words. A positive logit means probability above 0.5.
5. Field context and the engagement allowlists validate model labels. For example, a DNS name alone cannot be an email address. The union of accepted spans preserves every earlier detection. Rules take precedence over structure, then the models, for the type assigned to an overlap. Conflicting identities stop the release.
6. The gate reconstructs substitutions using the original document, a new rule pass, the engagement registry and the batch’s cached model offsets. It verifies the resulting artifacts and manifest before publication. This catches an omitted substitution. Both passes share the same model predictions, so a model miss can still escape. Malformed outputs, corrupt weights and missing providers fail closed.

## Run the worker without a network

[The worker image](../Dockerfile) supports CPU and CUDA selection from the same build. Weights are a read-only mount. The build context explicitly excludes local data, caches and private files. The image runs as a non-root user.

```sh
docker build -t giri:worker-m3 .
docker run --rm --network none --read-only --tmpfs /tmp:mode=1777 \
  --cap-drop ALL --security-opt no-new-privileges \
  -v "$PWD/build/models:/opt/giri/build/models:ro" \
  --entrypoint /bin/sh giri:worker-m3 scripts/smoke.sh
```

For a batch, use the default entry point with `run` and the [CLI arguments](text-path.md#process-a-small-sample). Mount synthetic inputs, key and policy read-only. Mount a dedicated writable output directory. The key must be private and owned by the process UID. On remote machines use the same runtime image for the target architecture. The image includes the ONNX Runtime CUDA provider. CUDA requires a compatible host GPU, driver and CUDA libraries exposed to the container. Set `GIRI_DEVICE=cuda` only on such a host. Provider initialization failure blocks publication. The CPU path is the reference for this milestone. GPU correctness, acceleration and cloud deployment still need separate verification.

## Interpret the results

A synthetic pass measures these inputs, including a small set of English sentences with Latin-script names. It does not establish recall for unfamiliar scripts, ambiguous names, long documents, arbitrary PDFs or real audit records. The [proposed name thresholds](benchmark.md#pass-marks) remain subject to the maintainer’s decision. Use the reported group counts to assess them. Run the complete gate before changing either model, its tokenizer, the label policy, the window sizes or a runtime provider.
