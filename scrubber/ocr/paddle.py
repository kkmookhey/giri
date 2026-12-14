"""Offline PP-OCRv5 inference with publisher preprocessing and CTC decoding."""

import ctypes as c
import math
from functools import cache

import yaml

from ..model import Reject
from ..ner.native import Session, checked_files
from .codec import library


class Network:
    def __init__(self, model):
        root = checked_files(model)
        meta = yaml.safe_load((root / "inference.yml").read_bytes())
        self.session = Session(root / "inference.onnx")
        self.post = meta["PostProcess"]
        self.detector = self.post["name"] == "DBPostProcess"
        transforms = {k: v for step in meta["PreProcess"]["transform_ops"] for k, v in step.items()}
        norm = transforms.get("NormalizeImage", dict(mean=[0.5] * 3, std=[0.5] * 3))
        self.mean = (c.c_float * 3)(*norm["mean"])
        self.std = (c.c_float * 3)(*norm["std"])
        if self.detector:
            self.size = transforms["DetResizeForTest"]["resize_long"]
        else:
            self.alphabet = ["", *self.post["character_dict"], " "]
            _, self.height, self.width = transforms["RecResizeImg"]["image_shape"]

    def run(self, page, width, height, stride):
        lib = library()
        tensor = (c.c_float * (3 * height * stride))()
        if not lib.giri_resize(
            page.pixels,
            len(page.pixels),
            page.width,
            page.height,
            page.channels,
            tensor,
            len(tensor),
            width,
            height,
            stride,
            self.mean,
            self.std,
        ):
            raise Reject("model_error", 2)
        rank = 4 if self.detector else 3
        capacity = height * stride if self.detector else (stride // 2 + 1) * len(self.alphabet)
        prediction = (c.c_float * capacity)()
        shape = (c.c_int64 * rank)()
        if not lib.giri_vision(
            self.session.handle,
            tensor,
            len(tensor),
            height,
            stride,
            prediction,
            capacity,
            shape,
            rank,
        ):
            raise Reject("model_error", 2)
        if shape[0] != 1 or min(shape) < 1 or math.prod(shape) > capacity:
            raise Reject("model_error", 2)
        return prediction, tuple(shape)


@cache
def models():
    return Network("paddleocr_det"), Network("paddleocr_rec")


def transcribe(network, roi):
    height = network.height
    width = max(1, round(height * roi.width / roi.height))
    if width > 3_200:
        raise Reject("ocr_low_confidence", 2)
    prediction, shape = network.run(roi, width, height, max(network.width, width))
    _, steps, classes = shape
    if classes != len(network.alphabet):
        raise Reject("model_error", 2)
    chars = []
    prev = 0
    for j in range(steps):
        row = prediction[j * classes : (j + 1) * classes]
        if not all(map(math.isfinite, row)) or min(row) < 0 or max(row) > 1:
            raise Reject("model_error", 2)
        label = row.index(max(row))
        if label and label != prev:
            chars.append((network.alphabet[label], row[label]))
        prev = label
    return chars


def recognize(page, background, groups):
    """Verify every projected text region with DB and each word with CTC.

    Projection supplies conservative bounds on plain, horizontal documents. A
    region of ink that cannot be assigned to text is never silently discarded.
    """
    import re

    from .codec import Page
    from .types import Line, Word

    detector, recognizer = models()
    w, h = page.width, page.height
    if background < 128:
        page = Page(w, h, page.pixels.translate(bytes(reversed(range(256)))), page.channels)
    ratio = detector.size / max(w, h)
    width, height = (max(32, 32 * round(side * ratio / 32)) for side in (w, h))
    score, shape = detector.run(page, width, height, width)
    if shape != (1, 1, height, width):
        raise Reject("model_error", 2)
    if not all(map(math.isfinite, score)) or min(score) < 0 or max(score) > 1:
        raise Reject("model_error", 2)
    lines = []
    for top, bottom, cols in groups:
        left, right = cols[0][0], cols[-1][1]
        line_height = bottom - top
        if line_height < 8 or len(lines) >= detector.post["max_candidates"]:
            raise Reject("ocr_low_confidence", 2)
        margin = max(2, round(line_height / 6))
        x0, y0 = max(0, left - margin), max(0, top - margin)
        roi = page.crop((x0, y0, min(w, right + margin) - x0, min(h, bottom + margin) - y0))
        chars = transcribe(recognizer, roi)
        text = "".join(c for c, _ in chars)
        tokens = list(re.finditer(r"\S+", text))
        if not tokens or len(text) != len(chars) or len(tokens) > len(cols):
            raise Reject("ocr_low_confidence", 2)
        # Only split where there is a real whitespace gap between ink runs.
        gaps = sorted(((x - cols[i][1], i + 1) for i, (x, _) in enumerate(cols[1:])), reverse=True)
        cuts = [0, *sorted(i for _, i in gaps[: len(tokens) - 1]), len(cols)]
        if any(gap > line_height * 0.4 for gap, _ in gaps[len(tokens) - 1 :]):
            raise Reject("ocr_low_confidence", 2)
        words = []
        for i, token in enumerate(tokens):
            a, b = cols[cuts[i]][0], cols[cuts[i + 1] - 1][1]
            xa, xb = int(a * width / w), math.ceil(b * width / w)
            ya, yb = int(top * height / h), math.ceil(bottom * height / h)
            probabilities = [
                v
                for j in range(ya, yb)
                for v in score[j * width + xa : j * width + xb]
                if v >= detector.post["thresh"]
            ]
            if (
                not probabilities
                or sum(probabilities) / len(probabilities) < detector.post["box_thresh"]
            ):
                raise Reject("ocr_low_confidence", 2)
            confidence = min(v for _, v in chars[token.start() : token.end()])
            # Expand into whitespace for antialiasing and JPEG edge noise.
            x, y = max(a - 2, 0), max(top - 2, 0)
            box = (x, y, min(w, b + 2) - x, min(h, bottom + 2) - y)
            words.append(Word(token.start(), token.end(), box, confidence))
        lines.append(Line(text, tuple(words)))
    return tuple(lines)
