#!/usr/bin/env python3
"""Repair ms-swift 4.7 + DeepSpeed ZeRO-3 double-prefixed Qwen3.5 checkpoints.

When saving Qwen3_5ForConditionalGeneration under DeepSpeed ZeRO-3, ms-swift 4.7
prefixes language-model keys twice (`model.language_model.model.language_model.*`
instead of `model.language_model.*`), causing inference engines (e.g. SGLang) to
skip loading the trained weights.

This tool rewrites only the JSON safetensors header (copying raw tensor bytes
verbatim in 16 MiB chunks) and updates `model.safetensors.index.json` atomically.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import sys
from pathlib import Path

DOUBLE_PREFIX = "model.language_model.model.language_model."
FIXED_PREFIX = "model.language_model."
CHUNK_BYTES = 16 * 1024 * 1024


def strip_double_prefix(key: str) -> str:
    if key.startswith(DOUBLE_PREFIX):
        return FIXED_PREFIX + key[len(DOUBLE_PREFIX) :]
    return key


def find_checkpoint_dirs(root: Path) -> list[Path]:
    """Return unique checkpoint directories containing safetensors weights."""
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")
    found: set[Path] = set()
    for pattern in ("model.safetensors.index.json", "model.safetensors"):
        for match in root.rglob(pattern):
            if match.is_file():
                found.add(match.parent)
    if (root / "model.safetensors.index.json").is_file() or (root / "model.safetensors").is_file():
        found.add(root)
    return sorted(found)


def inspect_safetensors_keys(path: Path) -> list[str]:
    with path.open("rb") as fh:
        raw_len = fh.read(8)
        if len(raw_len) != 8:
            raise ValueError(f"Truncated safetensors header length in {path}")
        hdr_len = struct.unpack("<Q", raw_len)[0]
        hdr = json.loads(fh.read(hdr_len).decode("utf-8"))
    return [k for k in hdr.keys() if k != "__metadata__"]


def rewrite_safetensors_header(path: Path, *, check_only: bool = False) -> tuple[int, int]:
    """Rewrite double-prefixed tensor names in one safetensors file.

    Returns `(total_tensor_keys, renamed_keys)`.
    """
    with path.open("rb") as src:
        raw_len = src.read(8)
        if len(raw_len) != 8:
            raise ValueError(f"Truncated safetensors header length in {path}")
        hdr_len = struct.unpack("<Q", raw_len)[0]
        hdr = json.loads(src.read(hdr_len).decode("utf-8"))

        new_hdr: dict[str, object] = {}
        renamed = 0
        total_tensors = 0
        for key, value in hdr.items():
            if key == "__metadata__":
                new_hdr[key] = value
                continue
            total_tensors += 1
            new_key = strip_double_prefix(key)
            if new_key != key:
                renamed += 1
            if new_key in new_hdr:
                raise ValueError(f"Duplicate tensor key after prefix strip: {new_key!r} in {path}")
            new_hdr[new_key] = value

        if renamed == 0 or check_only:
            return total_tensors, renamed

        new_hdr_bytes = json.dumps(new_hdr, separators=(",", ":")).encode("utf-8")
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            with tmp.open("wb") as dst:
                dst.write(struct.pack("<Q", len(new_hdr_bytes)))
                dst.write(new_hdr_bytes)
                shutil.copyfileobj(src, dst, length=CHUNK_BYTES)
            os.replace(tmp, path)
        except Exception:
            if tmp.exists():
                tmp.unlink()
            raise
    return total_tensors, renamed


def load_expected_base_keys(base_model: Path) -> set[str]:
    idx_path = base_model / "model.safetensors.index.json"
    if idx_path.is_file():
        keys = set(json.loads(idx_path.read_text(encoding="utf-8"))["weight_map"].keys())
    elif (base_model / "model.safetensors").is_file():
        keys = set(inspect_safetensors_keys(base_model / "model.safetensors"))
    else:
        raise FileNotFoundError(f"No safetensors weights found in base model dir: {base_model}")
    return {k for k in keys if not k.startswith("mtp.")}


def repair_checkpoint(
    ckpt_dir: Path,
    *,
    check_only: bool = False,
    expected_base_keys: set[str] | None = None,
) -> dict[str, int]:
    idx_path = ckpt_dir / "model.safetensors.index.json"
    shard_files = sorted(ckpt_dir.glob("*.safetensors"))
    if not shard_files:
        raise FileNotFoundError(f"No .safetensors files in {ckpt_dir}")

    total_keys = 0
    renamed_keys = 0
    repaired_keys: set[str] = set()
    for sf in shard_files:
        t_cnt, r_cnt = rewrite_safetensors_header(sf, check_only=check_only)
        total_keys += t_cnt
        renamed_keys += r_cnt
        repaired_keys.update(strip_double_prefix(k) for k in inspect_safetensors_keys(sf))

    index_renamed = 0
    if idx_path.is_file():
        idx_data = json.loads(idx_path.read_text(encoding="utf-8"))
        wmap = idx_data.get("weight_map", {})
        new_wmap: dict[str, str] = {}
        for key, shard in wmap.items():
            new_key = strip_double_prefix(key)
            if new_key != key:
                index_renamed += 1
            if new_key in new_wmap:
                raise ValueError(f"Duplicate key after prefix strip in {idx_path}: {new_key!r}")
            new_wmap[new_key] = shard
        if index_renamed > 0 and not check_only:
            idx_data["weight_map"] = new_wmap
            tmp_idx = idx_path.with_name(f".{idx_path.name}.{os.getpid()}.tmp")
            try:
                tmp_idx.write_text(json.dumps(idx_data, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp_idx, idx_path)
            except Exception:
                if tmp_idx.exists():
                    tmp_idx.unlink()
                raise

    if expected_base_keys is not None and not check_only:
        actual_non_mtp = {k for k in repaired_keys if not k.startswith("mtp.")}
        missing = sorted(expected_base_keys - actual_non_mtp)
        extra = sorted(actual_non_mtp - expected_base_keys)
        if missing or extra:
            raise ValueError(
                f"Repaired key set mismatch in {ckpt_dir}: "
                f"missing={missing[:10]} ({len(missing)}), extra={extra[:10]} ({len(extra)})"
            )

    return {
        "shards": len(shard_files),
        "total_keys": total_keys,
        "renamed_keys": renamed_keys,
        "index_renamed": index_renamed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Checkpoint dir(s) or output root(s).")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Do not modify files; exit 2 if any double-prefixed keys are found.",
    )
    parser.add_argument(
        "--base-model",
        type=Path,
        default=None,
        help="Optional base model directory to validate repaired key sets against (ignoring mtp.*).",
    )
    args = parser.parse_args(argv)

    expected_base_keys = load_expected_base_keys(args.base_model) if args.base_model else None
    ckpt_dirs: list[Path] = []
    seen: set[Path] = set()
    for root in args.paths:
        for ckpt in find_checkpoint_dirs(root):
            resolved = ckpt.resolve()
            if resolved not in seen:
                seen.add(resolved)
                ckpt_dirs.append(ckpt)

    if not ckpt_dirs:
        print("No safetensors checkpoints found.", file=sys.stderr)
        return 0

    any_dirty = False
    for ckpt in ckpt_dirs:
        res = repair_checkpoint(
            ckpt,
            check_only=args.check_only,
            expected_base_keys=expected_base_keys,
        )
        dirty = res["renamed_keys"] > 0 or res["index_renamed"] > 0
        any_dirty = any_dirty or dirty
        mode = "CHECK" if args.check_only else ("FIXED" if dirty else "CLEAN")
        print(
            f"[{mode}] {ckpt}: shards={res['shards']} total_keys={res['total_keys']} "
            f"renamed_keys={res['renamed_keys']} index_renamed={res['index_renamed']}"
        )

    return 2 if (args.check_only and any_dirty) else 0


if __name__ == "__main__":
    raise SystemExit(main())
