"""Digests recorded in task folders; the canonical JSON form must never change."""
import hashlib
import json
from pathlib import Path


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_json(value: object, *, strict: bool = False) -> str:
    """`strict` raises on NaN or a non-JSON value instead of hashing it; valid JSON hashes identically."""
    return sha256_text(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=not strict, default=None if strict else str,
    ))
