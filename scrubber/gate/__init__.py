"""The sole clean-zone writer. Verify the complete private staging tree before rename."""

import json
import os
import re
import shutil
import stat
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from ..export import Markdown
from ..interface import Result
from ..model import Reject, digest, versions
from ..rules import MAIL, TOKEN, check_cards, detect, fields
from ..tokens import atomic, private_dir


def now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def inspect_outputs(artifacts, prefix):
    counts = Counter()
    outputs = []
    for a in artifacts:
        counts.update(m[1] for m in TOKEN.finditer(a.data.decode()))
        outputs.append(dict(path=str(prefix / a.name), kind=a.kind, sha256=digest(a.data)))
    return outputs, dict(counts)


def verify(stage, manifest, document, vault, token_log, raw_input, config_sha):
    """Reopen bytes, recompute facts and check token provenance independently of the writer."""
    record = stage / "manifest.json"
    if record.is_symlink() or record.read_bytes() != encode(manifest):
        raise ValueError()
    saved = json.loads(record.read_bytes())
    if manifest != saved or not saved["leak_scan"]["passed"]:
        raise ValueError()
    # Derive the allowed metadata independently, even if the writer and its
    # in-memory manifest were changed together. No free-form fields are accepted.
    sha = digest(raw_input)
    fid = sha[:16]
    checked = saved["leak_scan"]["checked_at"]
    duration = saved["timings_ms"]["total"]
    for stamp in (checked, saved["processed_at"]):
        if datetime.fromisoformat(stamp).astimezone(UTC).isoformat() != stamp:
            raise ValueError()
    if type(duration) is not int or duration < 0:
        raise ValueError()
    required = dict(
        manifest_version=1,
        engagement_id=vault.config["engagement_id"],
        file_id=fid,
        name=fid,
        result="released",
        input=dict(sha256=sha, bytes=len(raw_input), type=document.kind),
        versions=dict(versions()),
        config_sha256=config_sha,
        processed_at=saved["processed_at"],
        timings_ms={"total": duration},
        leak_scan=dict(passed=True, checked_at=checked),
    )
    if {
        k: v for k, v in saved.items() if k not in {"outputs", "counts", "counts_by_step"}
    } != required:
        raise ValueError()
    canonical = Markdown().render(document, fid)
    if set(p.name for p in stage.iterdir()) != {"manifest.json", *(a.name for a in canonical)}:
        raise ValueError()
    prefix = Path("clean") / vault.config["engagement_id"] / fid
    expected = Counter(token_log)
    seen = Counter()
    counts = Counter()
    outputs = []
    for artifact in canonical:
        path = stage / artifact.name
        if path.is_symlink():
            raise ValueError()
        raw = path.read_bytes()
        if raw != artifact.data:
            raise ValueError()
        outputs.append(dict(kind=artifact.kind, path=str(prefix / path.name), sha256=digest(raw)))
        content = raw.decode()
        for match in TOKEN.finditer(content):
            token = match[0]
            if vault.records[match[2]]["tokens"][match[1]] != token or token not in expected:
                raise ValueError()
            counts[match[1]] += 1
            seen[token] += 1
        # Generated front matter contains opaque IDs. Scan the entire evidence body separately.
        body = content.split("---\n", 2)[-1] if artifact.kind == "markdown" else content
        text = TOKEN.sub(" ", body)
        check_cards(text)
        for found in MAIL.finditer(text):
            if found[0].lower() not in vault.config.get("mailbox_allowlist", ()):
                raise ValueError()
        if re.search(
            r"(?im)\b(?:password|api[_-]?key|secret|token)[ \t]*[:=][ \t]*['\"]?[^\s'\"&;\]]", text
        ):
            raise ValueError()
    if (
        expected - seen
        or saved["outputs"] != outputs
        or saved["counts"] != counts
        or saved["counts_by_step"] != {"rules": len(token_log)}
    ):
        raise ValueError()


def check_masking(original, masked, config, vault):
    """Recompute compulsory spans and reconstruct every substitution using authenticated values."""
    log = []
    for block, clean, label in zip(original.blocks, masked.blocks, fields(original), strict=True):
        raw = block.text
        offset = 0
        value = clean.text
        for span in detect(raw, config, label):
            prefix = raw[offset : span.start]
            if not value.startswith(prefix):
                raise ValueError()
            match = TOKEN.match(value, len(prefix))
            if not match or match[1] != span.kind:
                raise ValueError()
            entry = vault.records[match[2]]
            if raw[span.start : span.end] not in entry["values"][span.kind]:
                raise ValueError()
            log.append(match[0])
            value = value[match.end() :]
            offset = span.end
        if raw[offset:] != value:
            raise ValueError()
    # Fail closed if a labelled secret was also echoed in an unlabelled paragraph.
    remaining = "\n".join(TOKEN.sub(" ", b.text) for b in masked.blocks)
    for token in set(log):
        kind, number, _ = TOKEN.fullmatch(token).groups()
        if kind == "SECRET":
            for value in vault.records[number]["values"][kind]:
                if re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", remaining):
                    raise ValueError()
    return log


def quarantine(root, engagement, fid, error):
    directory = private_dir(root, "quarantine", engagement, fid)
    record = dict(
        engagement_id=engagement,
        file_id=fid,
        name=fid,
        reason=error.reason,
        step=error.step,
        detail="processing stopped",
        created_at=now(),
    )
    atomic(directory / "record.json", encode(record))
    withdraw(root, engagement, fid)
    return Result(reason=error.reason)


def withdraw(root, engagement, fid):
    destination = private_dir(root, "clean", engagement) / fid
    if destination.is_symlink():
        raise PermissionError()
    if destination.exists():
        with tempfile.TemporaryDirectory(dir=private_dir(root, "work", engagement)) as tmp:
            destination.rename(Path(tmp) / "old")


def release(root, item, original, document, vault, exporter, config_sha, start):
    sha = digest(item.data)
    fid = sha[:16]
    prefix = Path("clean") / item.engagement / fid
    private = private_dir(root, "work", item.engagement)
    with tempfile.TemporaryDirectory(dir=private) as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir(mode=stat.S_IRWXU)
        try:
            token_log = check_masking(original, document, vault.config, vault)
            artifacts = exporter.render(document, fid)
            for a in artifacts:
                if not re.fullmatch(r"(?:[0-9a-f]{16}\.md|table-\d+\.csv)", a.name):
                    raise ValueError()
                with (stage / a.name).open("xb") as f:
                    f.write(a.data)
                    f.flush()
                    os.fsync(f.fileno())
            outputs, counts = inspect_outputs(artifacts, prefix)
            manifest = dict(
                manifest_version=1,
                engagement_id=item.engagement,
                file_id=fid,
                name=fid,
                result="released",
                input=dict(sha256=sha, bytes=len(item.data), type=document.kind),
                outputs=outputs,
                counts=counts,
                counts_by_step={"rules": len(token_log)},
                versions=dict(versions()),
                config_sha256=config_sha,
                processed_at=now(),
                timings_ms={"total": round((time.monotonic() - start) * 1000)},
                leak_scan=dict(passed=True, checked_at=now()),
            )
            atomic(stage / "manifest.json", encode(manifest))
            verify(stage, manifest, document, vault, token_log, item.data, config_sha)
        except (ValueError, KeyError, IndexError, TypeError, Reject):
            raise Reject("leak_scan_failed", 8) from None
        vault.save()
        withdraw(root, item.engagement, fid)
        old = private_dir(root, "quarantine", item.engagement) / fid
        if old.is_symlink():
            raise PermissionError()
        if old.exists():
            shutil.rmtree(old)
        stage.rename(root / prefix)
    return Result(
        text=artifacts[0].data.decode(),
        paths=tuple(x["path"] for x in outputs),
        manifest=manifest,
        companions=tuple(a.data.decode() for a in artifacts[1:]),
    )
