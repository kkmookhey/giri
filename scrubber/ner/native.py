"""Narrow binding for immutable ONNX graphs with integer inputs and a single logits output."""

import ctypes as c
import hashlib
import json
import math
import os
import weakref
from array import array
from pathlib import Path

from ..model import Reject

ROOT = Path(__file__).resolve().parents[2]
DEPS = ROOT / "build" / "deps"
MODELS = ROOT / "build" / "models"


class Tensor(c.Structure):
    _fields_ = [
        ("name", c.c_char_p),
        ("data", c.c_void_p),
        ("bytes", c.c_size_t),
        ("shape", c.c_int64 * 3),
        ("rank", c.c_size_t),
        ("boolean", c.c_int),
    ]


def checked_files(name):
    entry = json.loads((ROOT / "models.lock").read_bytes())[name]
    root = MODELS / name
    for filename, meta in entry["files"].items():
        path = root / filename
        if path.is_symlink() or not path.is_file() or path.stat().st_size != meta["size"]:
            raise Reject("model_error", 5)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != meta["sha256"]:
                raise Reject("model_error", 5)
    return root


class Session:
    def __init__(self, path):
        lib = c.CDLL(str(DEPS / "giri_ort.so"))
        lib.giri_open.argtypes = [c.c_char_p, c.c_char_p, c.c_int]
        lib.giri_open.restype = c.c_void_p
        lib.giri_close.argtypes = [c.c_void_p]
        lib.giri_close.restype = None
        lib.giri_run.argtypes = [
            c.c_void_p,
            c.POINTER(Tensor),
            c.c_size_t,
            c.POINTER(c.c_float),
            c.c_size_t,
        ]
        lib.giri_run.restype = c.c_int
        provider = os.environ.get("GIRI_DEVICE", "cpu")
        if provider not in {"cpu", "cuda"}:
            raise Reject("model_error", 5)
        (runtime,) = (DEPS / "onnxruntime" / "capi").glob("libonnxruntime.*")
        self.handle = lib.giri_open(os.fsencode(runtime), os.fsencode(path), provider == "cuda")
        if not self.handle:
            raise Reject("model_error", 5)
        self._close = weakref.finalize(self, lib.giri_close, self.handle)
        self.run = lib.giri_run

    def logits(self, inputs, length):
        buffers = []
        tensors = []
        for name, (values, shape) in inputs.items():
            if len(values) != math.prod(shape) or not values:
                raise Reject("model_error", 5)
            boolean = name == "span_mask"
            buf = array("B" if boolean else "q", values)
            buffers.append(buf)
            tensors.append(
                Tensor(
                    name.encode(),
                    buf.buffer_info()[0],
                    len(buf) * buf.itemsize,
                    (c.c_int64 * 3)(*shape),
                    len(shape),
                    boolean,
                )
            )
        raw = (c.c_float * length)()
        if not self.run(self.handle, (Tensor * len(tensors))(*tensors), len(tensors), raw, length):
            raise Reject("model_error", 5)
        if not all(map(math.isfinite, raw)):
            raise Reject("model_error", 5)
        return raw
