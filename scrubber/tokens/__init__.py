"""Engagement-bound, authenticated local vault. The key is never placed in the workspace."""

import fcntl
import hmac
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..rules import digits

MAGIC = b"GIRI\x01"


def private_dir(root: Path, *parts):
    for name in parts:
        root = root / name
        root.mkdir(exist_ok=True, mode=stat.S_IRWXU)
        if (
            root.is_symlink()
            or not root.is_dir()
            or root.stat().st_uid != os.getuid()
            or root.stat().st_mode & 0o077
        ):
            raise PermissionError("unsafe storage")
    return root


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def locked(root, engagement):
    directory = private_dir(root, "vault", engagement)
    fd = os.open(
        directory / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, stat.S_IRUSR | stat.S_IWUSR
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield directory / "vault.db"
    finally:
        os.close(fd)


class Vault:
    def __init__(self, path, config, key):
        if len(key) != 32:
            raise ValueError("key length")
        self.config = config
        self.path = path
        self.aad = MAGIC + config["engagement_id"].encode()
        self.crypto = AESGCM(hmac.digest(key, b"encryption" + self.aad, "sha256"))
        self.identity_key = hmac.digest(key, b"identity" + self.aad, "sha256")
        self.records = {}
        self.dirty = False
        if path.is_symlink():
            raise PermissionError()
        if path.exists():
            data = path.read_bytes()
            if not data.startswith(MAGIC) or len(data) < len(MAGIC) + 28:
                raise ValueError("vault envelope")
            pos = len(MAGIC)
            try:
                raw = self.crypto.decrypt(data[pos : pos + 12], data[pos + 12 :], self.aad)
            except InvalidTag:
                raise ValueError("vault authentication") from None
            self.records = json.loads(raw)

    def issue(self, kind, value, file_id):
        canonical = value
        suffix = ""
        if kind == "EMAIL":
            canonical = unquote(value).casefold()
            domain = canonical.rsplit("@", 1)[-1]
            suffix = (
                ":internal" if domain in self.config.get("domains_internal", ()) else ":external"
            )
        elif kind == "PHONE":
            canonical = digits(value)
        elif kind in {"PERSON", "USER"}:
            canonical = " ".join(value.casefold().split())
        material = (kind + "\0" + canonical).encode()
        number = str(
            int.from_bytes(hmac.digest(self.identity_key, material, "sha256")[:12], "big")
        ).zfill(29)
        token = f"[{kind}_{number}{suffix}]"
        entry = self.records.setdefault(
            number,
            dict(
                identity=int(number),
                source="rules",
                tokens={kind: token},
                values={kind: []},
                first_seen_file=file_id,
                canonical=canonical,
            ),
        )
        if entry["canonical"] != canonical or entry["tokens"].get(kind) != token:
            raise ValueError("identity conflict")
        if value not in entry["values"][kind]:
            entry["values"][kind].append(value)
            self.dirty = True
        return token

    def save(self):
        if self.dirty:
            raw = json.dumps(self.records, sort_keys=True).encode()
            nonce = os.urandom(12)
            atomic(self.path, MAGIC + nonce + self.crypto.encrypt(nonce, raw, self.aad))
            self.dirty = False
