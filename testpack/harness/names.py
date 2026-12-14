"""Supplemental synthetic prose. M0 keys and scoring stay independent of these controls."""

import random
import tempfile
from collections import defaultdict
from pathlib import Path

from scrubber.interface import Evidence
from scrubber.ner import load_models
from scrubber.pipeline import Pipeline
from scrubber.tokens import Vault
from testpack.pack import digest

from .scoring import TOKEN, add, meets, rate
from .text import observe


def examples(seed):
    """Generate unfamiliar people in three contexts without column or roster hints."""
    rng = random.Random(f"prose-{seed}")
    for group, given, family in [
        ("Indian", "Rohan Nisha Arjun Meera Sunil Priya", "Shah Iyer Desai Sharma Kapoor Singh"),
        (
            "Arabic",
            "Omar Nadia Karim Salma Tariq Leila",
            "Farouk Abbas Rahman Hamdan Saidi Mansour",
        ),
        (
            "Western",
            "Martin Amy Alice Oliver James Lydia",
            "Carter Clarke Reid Mercer Foster Olsen",
        ),
    ]:
        surnames = family.split()
        rng.shuffle(surnames)
        for i, (first, last) in enumerate(zip(given.split(), surnames, strict=True)):
            name = f"{first} {last}"
            template = (
                "The audit was performed by {} in November.",
                "The security team asked {} to review the logs.",
                "{} approved the exception on Monday.",
            )[i % 3]
            yield group, name, template.format(name)


def controls(seed):
    """Require correct disk artifacts, offsets and cross-format identities, with no roster."""
    org = "eng-prose"
    cfg = dict(engagement_id=org, synthetic=True)
    key = bytes.fromhex(digest(f"{seed}:prose".encode()))
    samples = []
    individual = defaultdict(rate)
    for i, (group, name, sentence) in enumerate(examples(seed)):
        for model in load_models():
            add(
                individual[model.name],
                any(
                    s.kind == "PERSON" and sentence[s.start : s.end] == name
                    for s in model.predict(sentence)
                ),
            )
        for ext, raw in [("txt", sentence), ("csv", f"Ticket,Notes\nCR-{i},{sentence}\n")]:
            samples.append(
                (Evidence(org, f"memo-{i}.{ext}", raw.encode()), group, name, sentence, ext)
            )
    baseline = rate()
    released = rate()
    groups = defaultdict(rate)
    formats = defaultdict(rate)
    numbers = {}
    for milestone in ("m2", "m3"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipe = Pipeline(root, cfg, key)
            pipe.prepare((f for f, *_ in samples), milestone=milestone)
            for item, group, name, sentence, ext in samples:
                result = observe(root, item, pipe.run(item), milestone)
                if milestone == "m2":
                    add(baseline, name not in result.text)
                    continue
                hits = list(TOKEN.finditer(result.text))
                ok = not result.reason and len(hits) == 1
                if ok:
                    token = hits[0]
                    saved = Vault(root / "vault" / org / "vault.db", cfg, key).records.get(
                        token[2], {}
                    )
                    ok = (
                        token[1] == "PERSON"
                        and name not in result.text
                        and sentence.replace(name, token[0]) in result.text
                        and result.manifest["counts_by_step"].get("ner") == 1
                        and saved.get("values", {}).get("PERSON") == [name]
                        and numbers.setdefault(name, token[2]) == token[2]
                    )
                add(released, ok)
                add(groups[group], ok)
                add(formats[ext], ok)
    passed = (
        baseline == rate(0, 36)
        and released == rate(36, 36)
        and len(set(numbers.values())) == 18
        and set(individual) == {"privacy_filter", "gliner_pii"}
        and all(r["correct"] for r in individual.values())
        and all(meets(r) for r in (*groups.values(), *formats.values()))
    )
    return dict(
        baseline=baseline,
        released=released,
        models=dict(individual),
        by_group=dict(groups),
        by_format=dict(formats),
        passed=passed,
    )
