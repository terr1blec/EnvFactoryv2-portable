import json
import struct
from pathlib import Path

import pytest

from scripts.sft import fix_qwen35_zero3_ckpt as fixer


def _write_safetensors(path: Path, tensors: dict[str, bytes], metadata: dict[str, str] | None = None) -> None:
    header: dict[str, object] = {}
    if metadata is not None:
        header["__metadata__"] = metadata
    offset = 0
    chunks: list[bytes] = []
    for name, raw in tensors.items():
        header[name] = {
            "dtype": "U8",
            "shape": [len(raw)],
            "data_offsets": [offset, offset + len(raw)],
        }
        offset += len(raw)
        chunks.append(raw)
    hdr_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    with path.open("wb") as fh:
        fh.write(struct.pack("<Q", len(hdr_bytes)))
        fh.write(hdr_bytes)
        for c in chunks:
            fh.write(c)


def _read_safetensors(path: Path) -> tuple[dict[str, object], bytes]:
    with path.open("rb") as fh:
        hdr_len = struct.unpack("<Q", fh.read(8))[0]
        hdr = json.loads(fh.read(hdr_len).decode("utf-8"))
        payload = fh.read()
    return hdr, payload


def test_repair_sharded_checkpoint_preserves_raw_bytes_and_is_idempotent(tmp_path: Path):
    base_dir = tmp_path / "base"
    base_dir.mkdir()
    base_map = {
        "model.language_model.embed_tokens.weight": "model-00001-of-00002.safetensors",
        "model.language_model.layers.0.mlp.down_proj.weight": "model-00002-of-00002.safetensors",
        "lm_head.weight": "model-00002-of-00002.safetensors",
        "mtp.fc.weight": "model-00002-of-00002.safetensors",
    }
    (base_dir / "model.safetensors.index.json").write_text(json.dumps({"weight_map": base_map}))

    ckpt_dir = tmp_path / "exp" / "v0" / "checkpoint-45"
    ckpt_dir.mkdir(parents=True)
    raw1 = b"\x01\x02\x03\x04\x05\x06\x07\x08"
    raw2a = b"layer0-trained-bytes"
    raw2b = b"lmhead-trained-bytes"
    sf1 = ckpt_dir / "model-00001-of-00002.safetensors"
    sf2 = ckpt_dir / "model-00002-of-00002.safetensors"
    _write_safetensors(
        sf1,
        {"model.language_model.model.language_model.embed_tokens.weight": raw1},
        metadata={"format": "pt"},
    )
    _write_safetensors(
        sf2,
        {
            "model.language_model.model.language_model.layers.0.mlp.down_proj.weight": raw2a,
            "lm_head.weight": raw2b,
        },
    )
    (ckpt_dir / "model.safetensors.index.json").write_text(
        json.dumps(
            {
                "metadata": {"total_size": len(raw1) + len(raw2a) + len(raw2b)},
                "weight_map": {
                    "model.language_model.model.language_model.embed_tokens.weight": sf1.name,
                    "model.language_model.model.language_model.layers.0.mlp.down_proj.weight": sf2.name,
                    "lm_head.weight": sf2.name,
                },
            }
        )
    )

    assert fixer.main(["--check-only", str(tmp_path / "exp")]) == 2

    assert fixer.main(["--base-model", str(base_dir), str(tmp_path / "exp")]) == 0

    hdr1, payload1 = _read_safetensors(sf1)
    hdr2, payload2 = _read_safetensors(sf2)
    assert payload1 == raw1
    assert payload2 == raw2a + raw2b
    assert hdr1["__metadata__"] == {"format": "pt"}
    assert "model.language_model.embed_tokens.weight" in hdr1
    assert "model.language_model.layers.0.mlp.down_proj.weight" in hdr2
    assert "lm_head.weight" in hdr2

    idx = json.loads((ckpt_dir / "model.safetensors.index.json").read_text())
    assert set(idx["weight_map"].keys()) == {
        "model.language_model.embed_tokens.weight",
        "model.language_model.layers.0.mlp.down_proj.weight",
        "lm_head.weight",
    }

    # Idempotent second pass & check-only returns 0
    assert fixer.main(["--check-only", str(tmp_path / "exp")]) == 0
    assert fixer.main(["--base-model", str(base_dir), str(tmp_path / "exp")]) == 0


def test_repair_single_file_checkpoint_and_duplicate_collision(tmp_path: Path):
    single_dir = tmp_path / "single"
    single_dir.mkdir()
    sf = single_dir / "model.safetensors"
    _write_safetensors(
        sf,
        {"model.language_model.model.language_model.norm.weight": b"norm-bytes"},
    )
    assert fixer.main([str(single_dir)]) == 0
    hdr, payload = _read_safetensors(sf)
    assert "model.language_model.norm.weight" in hdr
    assert payload == b"norm-bytes"

    dup_dir = tmp_path / "dup"
    dup_dir.mkdir()
    _write_safetensors(
        dup_dir / "model.safetensors",
        {
            "model.language_model.norm.weight": b"aaaa",
            "model.language_model.model.language_model.norm.weight": b"bbbb",
        },
    )
    with pytest.raises(ValueError, match="Duplicate tensor key"):
        fixer.repair_checkpoint(dup_dir)
