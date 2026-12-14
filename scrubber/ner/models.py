"""Local character offsets for BIOES token classification and GLiNER span classification."""

import json
import math
import os
import re

os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

from tokenizers import Tokenizer

from ..model import Reject
from ..rules import Span
from .native import Session, checked_files


def decode(logits, classes):
    """Highest scoring valid BIOES path, with the publisher's zero transition biases."""

    def allowed(a, b):
        if a[0] in "BI":
            return b[0] in "IE" and a[2:] == b[2:]
        return b[0] in "OBS"

    size = len(classes)
    prev = [[i for i, a in enumerate(classes) if allowed(a, b)] for b in classes]
    scores = [0] + [-math.inf] * (size - 1)
    history = []
    for offset in range(0, len(logits), size):
        best = [max(options, key=scores.__getitem__) for options in prev]
        history.append(best)
        scores = [scores[i] + logits[offset + j] for j, i in enumerate(best)]
    final = max(prev[0], key=scores.__getitem__)
    labels = []
    for best in reversed(history):
        labels.append(classes[final])
        final = best[final]
    return list(reversed(labels))


class PrivacyFilter:
    name = "privacy_filter"
    labels = {
        "private_person": "PERSON",
        "private_address": "ADDR",
        "secret": "SECRET",
        "private_email": "EMAIL",
        "private_phone": "PHONE",
        "account_number": "ACCT",
    }

    def __init__(self):
        root = checked_files(self.name)
        config = json.loads((root / "config.json").read_bytes())
        self.classes = [config["id2label"][str(i)] for i in range(len(config["id2label"]))]
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.session = Session(root / "onnx/model_q4.onnx")

    def predict(self, text):
        encoded = self.tokenizer.encode(text, add_special_tokens=False)
        ids, offsets = encoded.ids, encoded.offsets
        hits = []
        for base in range(0, len(ids), 224):
            window = ids[base : base + 256]
            length = len(window)
            raw = self.session.logits(
                {"input_ids": (window, (1, length)), "attention_mask": ([1] * length, (1, length))},
                length * len(self.classes),
            )
            for i, label in enumerate(decode(raw, self.classes), base):
                if label[0] in "BS":
                    start = offsets[i][0]
                if label[0] in "ES" and label[2:] in self.labels:
                    end = offsets[i][1]
                    while start < end and text[start].isspace():
                        start += 1
                    while end > start and text[end - 1].isspace():
                        end -= 1
                    if start < end:
                        hits.append(Span(start, end, self.labels[label[2:]], "ner"))
            if base + length == len(ids):
                break
        return hits


class GLiNER:
    name = "gliner_pii"
    labels = {
        "name": "PERSON",
        "username": "USER",
        "employee id": "EMPID",
        "home address": "ADDR",
        "password": "SECRET",
    }

    def __init__(self):
        root = checked_files(self.name)
        config = json.loads((root / "gliner_config.json").read_bytes())
        self.width = config["max_width"]
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.session = Session(root / "onnx/model_quint8.onnx")
        self.prompt = [self.tokenizer.token_to_id("[CLS]")]
        for label in self.labels:
            self.prompt.extend(self.tokens(config["ent_token"]))
            self.prompt.extend(self.tokens(label))
        self.prompt.extend(self.tokens(config["sep_token"]))

    def tokens(self, word):
        return self.tokenizer.encode(word, add_special_tokens=False).ids

    def predict(self, text):
        words = list(re.finditer(r"\w+(?:[-']\w+)*|[^\w\s]", text))
        hits = []
        base = 0
        while base < len(words):
            ids = self.prompt.copy()
            mask = [0] * len(ids)
            count = 0
            for word in words[base : base + 128]:
                pieces = self.tokens(word[0])
                if not pieces or len(ids) + len(pieces) >= 2**9:
                    break
                count += 1
                ids.extend(pieces)
                mask.extend([count] + [0] * (len(pieces) - 1))
            if not count:
                raise Reject("model_error", 5)
            ids.append(self.tokenizer.token_to_id("[SEP]"))
            mask.append(0)
            size = len(ids)
            total = count * self.width
            indices = []
            valid = []
            for i in range(count):
                for j in range(i, i + self.width):
                    indices.extend([i, j] if j < count else [0, 0])
                    valid.append(j < count)
            inputs = {
                "input_ids": (ids, (1, size)),
                "attention_mask": ([1] * size, (1, size)),
                "words_mask": (mask, (1, size)),
                "text_lengths": ([count], (1, 1)),
                "span_idx": (indices, (1, total, 2)),
                "span_mask": (valid, (1, total)),
            }
            logits = self.session.logits(inputs, total * len(self.labels))
            for n, good in enumerate(valid):
                if not good:
                    continue
                start, width = divmod(n, self.width)
                for j, kind in enumerate(self.labels.values()):
                    # A zero logit corresponds to the model's 0.5 probability threshold.
                    if logits[n * len(self.labels) + j] > 0:
                        hits.append(
                            Span(
                                words[base + start].start(),
                                words[base + start + width].end(),
                                kind,
                                "ner",
                            )
                        )
            if base + count == len(words):
                break
            base += max(1, count - self.width + 1)
        return hits
