# Dependencies

M0 runs on a separately installed CPython 3.12.13 interpreter and its standard library. The interpreter is a host prerequisite and is not redistributed. The M0 demo has zero third-party runtime packages, model weights, fonts or datasets. The 5×7 glyphs and screenshot fixtures are part of this project.

The optional GitHub workflow uses two build tools before the offline gate. The [workflow](.github/workflows/gate.yml) and [lock](requirements.lock) record the immutable revisions.

| CI tool | Revision | License |
|---|---|---|
| actions/checkout | [7.0.1](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) | [MIT](https://github.com/actions/checkout/blob/3d3c42e5aac5ba805825da76410c181273ba90b1/LICENSE) |
| actions/setup-python | [7.1.0](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0) | [MIT](https://github.com/actions/setup-python/blob/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0/LICENSE) |

The encrypted routing fixture contains a synthetic note in an ordinary encrypted ZIP. There is no embedded archiver or decryption code. The image and document readers are purpose-built for the generated fixtures. The architecture's proposed model stack has not been installed or licensed for distribution as part of M0.

## M1 runtime

The build uses pip from the host Python installation. [The lockfile](requirements.lock) pins every runtime wheel and its SHA-256 hashes. [Setup](scripts/setup.py) resolves no extra packages, uses a fresh build directory and retains the installed license files. Our source archive contains no wheels or weights. Manifests record Python, the scrubber, rules and each package version.

| Package | Version | License | Purpose |
|---|---|---|---|
| [Docling Slim](https://pypi.org/project/docling-slim/2.158.0/) | 2.158.0 | MIT | Selected extraction components |
| [pypdf](https://pypi.org/project/pypdf/7.3.1/) | 7.3.1 | BSD-3-Clause | Native text PDF reader |
| [PyYAML](https://pypi.org/project/PyYAML/6.0.4/) | 6.0.4 | MIT | Safe YAML loading |
| [cryptography](https://pypi.org/project/cryptography/51.0.1/) | 51.0.1 | Apache-2.0 or BSD-3-Clause | AES-GCM |
| [cffi](https://pypi.org/project/cffi/2.0.0/) | 2.0.0 | MIT | Native binding support |
| [pycparser](https://pypi.org/project/pycparser/3.12/) | 3.12 | BSD-3-Clause | cffi dependency |

The installed Docling subset keeps the upstream archive limit and table span modules, the standalone functions from the CSV backend, base exceptions and package initializers. Setup removes imports and class definitions for the unused conversion and OCR stacks, preserving upstream headers and the MIT notice. Changes to those source boundaries require review when updating the pin. The full conversion stack pulls in packages outside the approved license set. Giri does not initialize DocumentConverter, download models or use network-enabled backends. The [text adapters](scrubber/intake/__init__.py) also accept local DoclingDocument JSON. Fixed-format recognizers are implemented locally without installing Presidio or an NLP runtime.

## M2 and M3

M2 uses the M1 runtime and the standard library. M3 adds the following pinned artifacts. The [build helper](scripts/models.py) stages and verifies them before processing. Our source bundle contains no pretrained assets or third-party binaries.

| Artifact | Version or revision | License | Use |
|---|---|---|---|
| [OpenAI Privacy Filter](https://huggingface.co/openai/privacy-filter/tree/7ffa9a043d54d1be65afb281eddf0ffbe629385b) | `7ffa9a043d54d1be65afb281eddf0ffbe629385b` | Apache-2.0 | Quantized ONNX graph, data, tokenizer and decoding configuration |
| [Knowledgator GLiNER PII](https://huggingface.co/knowledgator/gliner-pii-base-v1.0/tree/61726e0ad791dcab3e29339bbec3ad42ded65641) | `61726e0ad791dcab3e29339bbec3ad42ded65641` | Apache-2.0 | Quantized ONNX graph, tokenizer and span configuration |
| [Hugging Face Tokenizers](https://github.com/huggingface/tokenizers/blob/main/LICENSE) | 0.23.3 | Apache-2.0 | Local tokenizer bindings |
| [ONNX Runtime](https://pypi.org/project/onnxruntime/1.32.0/) | 1.32.0 | MIT | Native inference runtime |
| [ONNX Runtime GPU](https://pypi.org/project/onnxruntime-gpu/1.32.0/) | 1.32.0 | MIT | Optional Linux native CUDA provider and matching runtime |
| [ONNX Runtime C API](https://github.com/microsoft/onnxruntime/blob/v1.22.1/LICENSE) | 1.22.1 | MIT | Build-time header for the stable v22 ABI |

The [model lock](models.lock) records the exact file set, byte lengths and checksums. The [extra wheel lock](requirements-cuda.lock) is used only for CUDA-capable builds. The [worker recipe](Dockerfile) pins both Python base images by digest. The host supplies the OS, compiler, and any GPU driver and CUDA libraries. Giri does not download driver or CUDA packages. The runtime uses a small C binding and local tokenizer files. It does not install a model hub client, the ONNX Python stack or model-supplied Python code. Model and native package updates require license review, new hashes and both seeded evaluations.

## M4 image processing

[Model and header pins](models.lock) cover all four OCR files and the decoder source. The [build](scripts/models.py) checks their sizes and SHA-256 digests. The two model directories contribute 12,679,808 bytes. Both graphs use the same ONNX Runtime and selected execution provider as the name models.

| Artifact | Pin | License | Use |
|---|---|---|---|
| [PaddlePaddle PP-OCRv5 mobile detection](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/tree/e6f4fa85f00e168c862bc462aebca69eef9b3d3d) | `e6f4fa85f00e168c862bc462aebca69eef9b3d3d` | Apache-2.0 | Detector graph and preprocessing parameters |
| [PaddlePaddle English PP-OCRv5 mobile recognition](https://huggingface.co/PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx/tree/3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b) | `3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b` | Apache-2.0 | Recognition graph, alphabet and dimensions |
| [stb_image](https://github.com/nothings/stb/blob/1da9ade1e66195252114f5da497f244704a6c58d/stb_image.h) | 2.34 at `1da9ade1e66195252114f5da497f244704a6c58d` | MIT option | In-memory PNG and JPEG decoding compiled into the native bridge |

The two [print controls](docs/images.md#what-the-gate-measures) are synthetic screenshots rendered for this project. No font software is distributed. The bitmap reader and mask lettering use project-owned stroke definitions.

### stb_image MIT notice

Copyright (c) 2017 Sean Barrett
Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:
The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
