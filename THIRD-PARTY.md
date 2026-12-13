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
