"""Serial, local synthetic pipeline. Dependency failures never yield partial releases."""

import json
import os
import re
import signal
import stat
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from email.utils import getaddresses
from pathlib import Path

from . import gate
from .export import Markdown
from .intake import extract, safe_yaml
from .interface import Evidence
from .model import MAX_BYTES, Reject, digest, versions
from .rules import check_cards, detect, fields
from .structure import Finding, Registry
from .tokens import Vault, locked


@contextmanager
def deadline():
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getitimer(signal.ITIMER_REAL)[0]
    ):
        raise RuntimeError("requires dedicated main thread")

    def expired(*_):
        raise TimeoutError()

    old = signal.signal(signal.SIGALRM, expired)
    signal.alarm(15 * 60)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def validate(config):
    if config.get("synthetic") is not True or not re.fullmatch(
        r"eng-[A-Za-z0-9_-]{1,48}", config["engagement_id"]
    ):
        raise ValueError("synthetic config required")
    if any(config.get(k) for k in ("mask_hosts_and_ips", "mask_client_name")):
        raise ValueError("configuration requires later stage")
    for field in (
        "name_list_files",
        "domains_internal",
        "service_accounts",
        "site_addresses",
        "mailbox_allowlist",
        "phone_allowlist",
    ):
        values = config.get(field, [])
        if not isinstance(values, list) or not all(isinstance(x, str) and x for x in values):
            raise ValueError("invalid configuration")


def check_message(doc, config):
    text = "\n".join(b.text for b in doc.blocks)
    senders = re.findall(r"(?im)^From:[ \t]*(.+)$", text)
    if doc.kind != "eml" and not senders and not re.search(r"(?i)\bchat export\b", text):
        return
    domains = config.get("domains_internal", [])
    headers = re.findall(r"(?im)^(?:From|To|Cc|Bcc|Reply-to):[ \t]*(.+)$", text)
    for name, address in getaddresses(headers):
        if "@" not in address or (name and address.rsplit("@", 1)[1].lower() in domains):
            raise Reject("unsupported_type")
    if not senders or any(
        a.rsplit("@", 1)[-1].lower() in domains for _, a in getaddresses(senders)
    ):
        raise Reject("unsupported_type")


class Pipeline:
    def __init__(self, root, config, key, *, exporter=None, config_sha=None):
        validate(config)
        versions()
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=stat.S_IRWXU)
        if self.root.is_symlink() or len(key) != 32:
            raise ValueError("invalid runtime")
        self.key = key
        self.config = config
        self.config_sha = config_sha or digest(json.dumps(config, sort_keys=True).encode())
        if not re.fullmatch(r"[0-9a-f]{64}", self.config_sha):
            raise ValueError("invalid configuration digest")
        self.exporter = exporter or Markdown()
        self.registry = None

    def prepare(self, items, *, milestone="m2"):
        registry = Registry(self.config)
        with locked(self.root, self.config["engagement_id"]) as path:
            registry.restore(Vault(path, self.config, self.key).records)
        registry.prepare(list(items))
        registry.ocr = milestone == "m4"
        if milestone in {"m3", "m4"}:
            from .ner import Ensemble

            registry.ensemble = Ensemble()
        elif milestone != "m2":
            raise ValueError("unsupported batch mode")
        self.registry = registry

    def run(self, item):
        if self.registry is None and self.config.get("name_list_files"):
            raise ValueError("prepare roster first")
        if item.engagement != self.config["engagement_id"]:
            raise ValueError("engagement mismatch")
        start = time.monotonic()
        fid = digest(item.data)[:16]
        kind = Path(item.name).suffix[1:].lower()
        with locked(self.root, item.engagement) as path:
            vault = Vault(path, self.config, self.key)
            try:
                with deadline():
                    check_cards(item.name)
                    doc = extract(kind, item.data)
                    for block in doc.blocks:
                        check_cards(block.text)
                    scans = ()
                    if doc.images:
                        if not self.registry or not self.registry.ocr:
                            raise Reject("ocr_low_confidence", 2)
                        from .ocr import expand

                        doc, scans = expand(doc)
                    if not any(b.text.strip() for b in doc.blocks):
                        raise Reject()
                    check_message(doc, self.config)
                    blocks = []
                    plan = (
                        self.registry.analyze(doc, detect)
                        if self.registry
                        else [
                            [Finding(s, None) for s in detect(b.text, self.config, h)]
                            for b, h in zip(doc.blocks, fields(doc), strict=True)
                        ]
                    )
                    for block, findings in zip(doc.blocks, plan, strict=True):
                        pieces = []
                        cursor = 0
                        for finding in findings:
                            span = finding.span
                            pieces.append(block.text[cursor : span.start])
                            pieces.append(
                                vault.issue(
                                    span.kind,
                                    block.text[span.start : span.end],
                                    fid,
                                    finding.anchor,
                                    span.step,
                                )
                            )
                            cursor = span.end
                        pieces.append(block.text[cursor:])
                        blocks.append(replace(block, text="".join(pieces)))
                    links = tuple(
                        replace(
                            image,
                            source=blocks[scan.block].source,
                            reference=f"image-{index}.png",
                            data=b"",
                        )
                        for index, (image, scan) in enumerate(
                            zip(doc.images, scans, strict=True), 1
                        )
                    )
                    masked = replace(doc, blocks=tuple(blocks), relationships=(), images=links)
                    return gate.release(
                        self.root,
                        item,
                        doc,
                        masked,
                        vault,
                        self.exporter,
                        self.config_sha,
                        start,
                        self.registry,
                        scans,
                    )
            except Reject as exc:
                error = exc
            except TimeoutError:
                error = Reject("timeout")
            except (PermissionError, FileExistsError):
                raise
            except Exception:
                error = Reject()
            return gate.quarantine(self.root, item.engagement, fid, error)


def run_command(args):
    raw = args.config.read_bytes()
    config = safe_yaml(raw.decode())
    if args.engagement != config["engagement_id"]:
        raise ValueError("engagement mismatch")
    key = args.key_file
    source = args.source
    root = args.out.resolve()
    if (
        source.is_symlink()
        or key.is_symlink()
        or not key.is_file()
        or key.stat().st_mode & 0o077
        or key.stat().st_uid != os.getuid()
    ):
        raise PermissionError()
    for p in (source, key, args.config):
        if p.resolve().is_relative_to(root) or root.is_relative_to(p.resolve()):
            raise ValueError("storage overlap")
    pipeline = Pipeline(args.out, config, key.read_bytes(), config_sha=digest(raw))
    paths = sorted(source.rglob("*")) if source.is_dir() else [source]
    unique = {}
    for path in paths:
        if path.is_symlink() or path.resolve() in {key.resolve(), args.config.resolve()}:
            raise ValueError("unsafe input")
        if path.is_dir():
            continue
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError("invalid input")
        data = path.read_bytes()
        sha = digest(data)
        name = path.relative_to(source).as_posix() if source.is_dir() else path.name
        if sha not in unique or name in config.get("name_list_files", []):
            unique[sha] = Evidence(args.engagement, name, data)
        else:
            try:
                check_cards(path.name)
            except Reject:
                unique[sha] = Evidence(args.engagement, name, data)
    if not unique:
        raise ValueError("empty input")
    ordered = sorted(unique.values(), key=lambda e: e.name not in config.get("name_list_files", []))
    pipeline.prepare(ordered, milestone=args.milestone)
    blocked = sum(bool(pipeline.run(e).reason) for e in ordered)
    print(f"Released {len(unique) - blocked} | quarantined {blocked}")
    return 2 if blocked else 0
