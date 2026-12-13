# Dependencies

M0 runs on a separately installed CPython 3.12.13 interpreter and its standard library. The interpreter is a host prerequisite and is not redistributed. The benchmark has zero third-party runtime packages, model weights, fonts or datasets. The 5×7 glyphs and screenshot fixtures are part of this project.

The optional GitHub workflow uses two build tools before the offline gate. The [workflow](.github/workflows/gate.yml) and [lock](requirements.lock) record the immutable revisions.

| CI tool | Revision | License |
|---|---|---|
| actions/checkout | [7.0.1](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) | [MIT](https://github.com/actions/checkout/blob/3d3c42e5aac5ba805825da76410c181273ba90b1/LICENSE) |
| actions/setup-python | [7.1.0](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0) | [MIT](https://github.com/actions/setup-python/blob/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0/LICENSE) |

The encrypted routing fixture contains a synthetic note in an ordinary encrypted ZIP. There is no embedded archiver or decryption code. The image and document readers are purpose-built for the generated fixtures. The architecture's proposed model stack has not been installed or licensed for distribution as part of M0.
