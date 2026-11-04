"""CPU-only, non-destructive export of the explicitly scoped old 4B experiment.

Use the HPC slime_v2 Python. Default mode inventories only. Conversion requires
--convert and a fresh output root; failed exports remain visibly .partial.
Only trusted, user-owned PyTorch checkpoint metadata is unpickled.
"""
import argparse
import collections
import datetime
import gc
import hashlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import pickle
import pickletools
import re
import shutil
import struct
import sys
import time
import types
import uuid
import zipfile

os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["MKL_NUM_THREADS"] = "2"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True

RUN = (
    "ToolAgent3.5-4B-grpo-8gpu-128k-32k-40turn-N8-GB256-50steps-eval600-"
    "256k-50turn-limitedzapier-20261101T191543Z"
)
PROJECT = Path("/data/user/mxubh/ToolAgent")
SOURCE = PROJECT / "slime_checkpoints" / RUN
BASE = Path("/data/user/mxubh/models/Qwen3.5/Qwen3.5-4B")
SLIME = PROJECT / "slime"
ITERATIONS = (9, 19, 29, 39, 49)
ASSETS = (
    "config.json", "tokenizer.json", "tokenizer_config.json", "vocab.json",
    "merges.txt", "chat_template.jinja", "preprocessor_config.json",
    "video_preprocessor_config.json",
)
GIB = 1024**3
DTYPE_BYTES = {"BF16": 2, "F16": 2, "F32": 4, "I64": 8, "I32": 4, "U8": 1}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_json(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(Path(path).read_text(), object_pairs_hook=unique_json)


def json_default(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return str(value)


def write_json(path, data):
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w") as stream:
        json.dump(data, stream, indent=2, default=json_default)
        stream.write("\n")
    temporary.replace(path)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(16 * 1024**2):
            digest.update(block)
    return digest.hexdigest()


def snapshot(root):
    require(root.is_dir() and not root.is_symlink(), f"Invalid source: {root}")
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), f"Symlink not allowed: {path}")
        if path.is_file():
            stat = path.stat()
            result[str(path.relative_to(root))] = [stat.st_size, stat.st_mtime_ns]
    return result


def safe_relative(root, relative):
    relative = Path(relative)
    require(not relative.is_absolute() and ".." not in relative.parts,
            f"Path outside checkpoint: {relative}")
    path = root / relative
    require(path.resolve().is_relative_to(root.resolve()), f"Path escape: {path}")
    require(path.is_file() and not path.is_symlink(), f"Missing regular file: {path}")
    return path


def common_archives(directory, metadata):
    common = directory / "common.pt"
    if common.is_file():
        require(0 < common.stat().st_size <= 16 * 1024**2, "Unexpected common.pt size")
        yield {"file": common.name}, common.read_bytes()
    for index, storage in metadata.storage_data.items():
        if index.fqn != "common_state" and not index.fqn.startswith("common_state/"):
            continue
        path = safe_relative(directory, storage.relative_path)
        require(storage.offset >= 0 and 0 < storage.length <= 16 * 1024**2,
                "Invalid common-state extent")
        with path.open("rb") as stream:
            stream.seek(storage.offset)
            payload = stream.read(storage.length)
        require(len(payload) == storage.length, "Truncated common state")
        yield {"file": str(storage.relative_path), "offset": storage.offset,
               "bytes": storage.length, "fqn": index.fqn}, payload


def inspect_common(payload, iteration):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        require(archive.testzip() is None, "Common-state ZIP CRC failure")
        members = [name for name in archive.namelist() if name.endswith("/data.pkl")]
        require(len(members) == 1, "Ambiguous common-state pickle")
        operations = list(pickletools.genops(archive.read(members[0])))
    iterations = []
    for position, (_, literal, _) in enumerate(operations):
        if literal == "iteration":
            for operation, value, _ in operations[position + 1:]:
                if operation.name in {"BINPUT", "LONG_BINPUT", "MEMOIZE"}:
                    continue
                if operation.name in {"BININT", "BININT1", "BININT2", "INT",
                                      "LONG1", "LONG4"}:
                    iterations.append(value)
                break
    markers = {v for _, v, _ in operations if isinstance(v, str)}
    require(iterations == [iteration], f"Common-state iteration mismatch: {iterations}")
    require("opt_param_scheduler" in markers, "Scheduler missing from common state")
    return {"crc_valid": True, "iteration": iteration, "scheduler_present": True}


def inspect_checkpoint(directory, iteration, tracker, torch):
    result = {"iteration": iteration, "source": str(directory), "status": "incomplete"}
    if not directory.is_dir():
        result["status"] = "absent"
        return result
    try:
        require(tracker is not None and tracker >= iteration,
                "Tracker has not committed this checkpoint")
        initial = snapshot(directory)
        require(read_json(directory / "metadata.json").get("sharded_backend") == "torch_dist",
                "Not a torch_dist checkpoint")
        metadata = pickle.loads((directory / ".metadata").read_bytes())
        require(metadata.state_dict_metadata and metadata.storage_data, "Empty metadata")
        extents = {}
        for storage in metadata.storage_data.values():
            path = safe_relative(directory, storage.relative_path)
            require(storage.offset >= 0 and storage.length > 0, "Invalid storage extent")
            name = str(storage.relative_path)
            extents[name] = max(extents.get(name, 0), storage.offset + storage.length)
            require(path.stat().st_size >= extents[name], f"Truncated shard: {name}")
        common = []
        for entry, payload in common_archives(directory, metadata):
            common.append({**entry, **inspect_common(payload, iteration)})
        require(common, "No valid common state")
        keys = set(metadata.state_dict_metadata)
        require(any(k.startswith(("decoder.", "language_model.decoder.")) for k in keys),
                "Missing decoder tensors")
        for prefix in ("optimizer.state.param.", "optimizer.state.exp_avg.",
                       "optimizer.state.exp_avg_sq.", "rng_state/"):
            require(any(k.startswith(prefix) for k in keys), f"Missing {prefix}")
        tensors = {
            k: v for k, v in metadata.state_dict_metadata.items()
            if isinstance(v, torch.distributed.checkpoint.metadata.TensorStorageMetadata)
            and not k.startswith(("optimizer.", "rng_state", "common_state"))
            and not k.endswith("_extra_state")
        }
        require(tensors, "No model tensors")
        result.update(
            status="candidate", source_snapshot=initial,
            metadata_sha256=sha256(directory / ".metadata"),
            model_tensor_count=len(tensors),
            model_bytes=sum(math.prod(v.size) * torch.empty(
                (), dtype=v.properties.dtype).element_size() for v in tensors.values()),
            largest_model_tensor_bytes=max(math.prod(v.size) * torch.empty(
                (), dtype=v.properties.dtype).element_size() for v in tensors.values()),
            referenced_shards=[{"file": k, "bytes": (directory / k).stat().st_size,
                                "required_bytes": v} for k, v in sorted(extents.items())],
            common_state=common,
        )
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
    return result


def inventory(torch, stable_seconds):
    require(SOURCE.is_dir(), f"Checkpoint root unavailable: {SOURCE}")
    tracker_path = SOURCE / "latest_checkpointed_iteration.txt"
    try:
        tracker = int(tracker_path.read_text().strip())
    except (OSError, ValueError):
        tracker = None
    entries = [inspect_checkpoint(SOURCE / f"iter_{i:07d}", i, tracker, torch)
               for i in ITERATIONS]
    time.sleep(stable_seconds)
    for entry in entries:
        if entry["status"] != "candidate":
            continue
        directory = Path(entry["source"])
        if (snapshot(directory) != entry["source_snapshot"]
                or sha256(directory / ".metadata") != entry["metadata_sha256"]):
            entry.update(status="incomplete", error="Checkpoint changed during stability window")
        else:
            entry["status"] = "complete"
            entry["stable_seconds"] = stable_seconds
    return {"tracker_observed": tracker, "source_root": str(SOURCE), "entries": entries,
            "observed_directories": sorted(p.name for p in SOURCE.glob("iter_*"))}


def safe_headers(path):
    with path.open("rb") as stream:
        prefix = stream.read(8)
        require(len(prefix) == 8, f"Truncated safetensors header: {path}")
        size = struct.unpack("<Q", prefix)[0]
        require(0 < size < 100 * 1024**2, f"Invalid header length: {path}")
        header = json.loads(stream.read(size), object_pairs_hook=unique_json)
    entries = {k: v for k, v in header.items() if k != "__metadata__"}
    extents = []
    for name, entry in entries.items():
        begin, end = entry["data_offsets"]
        require(entry["dtype"] in DTYPE_BYTES, f"Unsupported dtype: {name}")
        require(all(isinstance(d, int) and d >= 0 for d in entry["shape"]),
                f"Invalid shape: {name}")
        require(end - begin == math.prod(entry["shape"]) * DTYPE_BYTES[entry["dtype"]],
                f"Invalid tensor extent: {name}")
        extents.append((begin, end, name))
    cursor = 0
    for begin, end, name in sorted(extents):
        require(begin == cursor and end >= begin, f"Gap/overlap/negative offset: {name}")
        cursor = end
    require(8 + size + cursor == path.stat().st_size, f"Safetensors size mismatch: {path}")
    return entries, cursor


def hf_inventory(root):
    index = read_json(root / "model.safetensors.index.json")
    mapping = index["weight_map"]
    headers, total = {}, 0
    require(set(mapping.values()) == {p.name for p in root.glob("*.safetensors")},
            "HF shard set differs from index")
    for name in sorted(set(mapping.values())):
        entries, count = safe_headers(safe_relative(root, name))
        require(not set(headers) & set(entries), "Duplicate tensor across shards")
        require(all(mapping.get(k) == name for k in entries), "Incorrect shard mapping")
        headers.update(entries)
        total += count
    require(set(headers) == set(mapping), "Index and tensors differ")
    require(index["metadata"]["total_size"] == total, "HF total_size mismatch")
    return headers, mapping, total


def available_memory():
    info = Path("/proc/meminfo").read_text()
    available = int(re.search(r"^MemAvailable:\s+(\d+)", info, re.M)[1]) * 1024
    cgroup_file = Path("/proc/self/cgroup")
    if cgroup_file.is_file():
        for line in cgroup_file.read_text().splitlines():
            if line.startswith("0::"):
                root = Path("/sys/fs/cgroup") / line.split("::", 1)[1].lstrip("/")
                while root.is_relative_to(Path("/sys/fs/cgroup")):
                    maximum = root / "memory.max"
                    current = root / "memory.current"
                    if maximum.is_file() and current.is_file():
                        limit = maximum.read_text().strip()
                        if limit != "max":
                            available = min(available, int(limit) - int(current.read_text()))
                    if root == Path("/sys/fs/cgroup"):
                        break
                    root = root.parent
    return available


class Placeholder:
    def __init__(self, *args, **kwargs):
        pass


class CommonUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if module.startswith(("megatron", "glm", "transformer_engine")):
            return Placeholder
        return super().find_class(module, name)


def load_common_args(directory, metadata, iteration, torch):
    pickle_module = types.ModuleType("cpu_common_pickle")
    pickle_module.Unpickler = CommonUnpickler
    pickle_module.load = pickle.load
    pickle_module.loads = pickle.loads
    for _, payload in common_archives(directory, metadata):
        inspect_common(payload, iteration)
        common = torch.load(io.BytesIO(payload), map_location="cpu",
                            weights_only=False, pickle_module=pickle_module)
        if isinstance(common, list):
            require(len(common) == 1 and isinstance(common[0], dict),
                    "Ambiguous common-state list")
            common = common[0]
        require(isinstance(common, dict), "Common state is not a dictionary")
        require(common["iteration"] == iteration, "Loaded common iteration differs")
        saved_args = common.get("args")
        require(saved_args is not None, "No saved Megatron args")
        return saved_args
    raise ValueError("No common archive")


def load_mapping():
    path = SLIME / "slime/backends/megatron_utils/megatron_to_hf/qwen3_5.py"
    require(path.is_file(), f"Qwen3.5 Slime mapping unavailable: {path}")
    spec = importlib.util.spec_from_file_location("old4b_slime_qwen35_mapping", path)
    module = importlib.util.module_from_spec(spec)
    source = path.read_bytes()
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module.convert_qwen3_5_to_hf, {
        "path": str(path), "sha256": hashlib.sha256(source).hexdigest(),
        "source_snapshot_utf8": source.decode("utf-8"),
    }


def tensor_digest(tensor, torch):
    tensor = tensor.detach().cpu().contiguous()
    return hashlib.sha256(memoryview(tensor.reshape(-1).view(torch.uint8).numpy())).hexdigest()


def check_finite(tensor, torch):
    for chunk in tensor.reshape(-1).split(4 * 1024**2):
        require(torch.isfinite(chunk).all().item(), "Non-finite tensor")


def named_layers(name, tensor, num_layers):
    if ".layers." in name and not re.search(r"\.layers\.\d+\.", name):
        require(tensor.shape[0] == num_layers, f"Invalid stacked-layer tensor: {name}")
        for layer in range(num_layers):
            yield name.replace(".layers.", f".layers.{layer}."), tensor[layer]
    else:
        yield name, tensor


class ShardWriter:
    def __init__(self, root, torch):
        self.root, self.torch = root, torch
        self.pending, self.weight_map, self.proofs, self.shards = {}, {}, {}, []
        self.pending_bytes = self.total_bytes = 0

    def add(self, name, tensor, proof, expected):
        require(name not in self.proofs, f"Duplicate converted tensor: {name}")
        require(name in expected, f"Unexpected converted tensor: {name}")
        reference = expected[name]
        require(list(tensor.shape) == reference["shape"], f"Wrong shape: {name}")
        dtype_name = {"torch.bfloat16": "BF16", "torch.float16": "F16",
                      "torch.float32": "F32"}.get(str(tensor.dtype))
        require(dtype_name == reference["dtype"], f"Wrong dtype: {name}")
        size = tensor.numel() * tensor.element_size()
        if self.pending and self.pending_bytes + size > GIB:
            self.flush()
        # Conversion often returns shared views (QKV/MLP). Store independent CPU
        # tensors so safetensors cannot alias or silently retain a larger buffer.
        stored = tensor.detach().cpu().contiguous().clone()
        check_finite(stored, self.torch)
        self.proofs[name] = {**proof, "sha256": tensor_digest(stored, self.torch)}
        self.pending[name] = stored
        self.pending_bytes += size
        self.total_bytes += size

    def flush(self):
        if not self.pending:
            return
        from safetensors.torch import save_file
        filename = f"model-{len(self.shards) + 1:05d}.safetensors"
        path = self.root / filename
        require(not path.exists(), f"Refusing overwrite: {path}")
        save_file(self.pending, path, metadata={"format": "pt"})
        self.shards.append({"file": filename, "bytes": path.stat().st_size,
                            "sha256": sha256(path)})
        self.weight_map.update({k: filename for k in self.pending})
        self.pending.clear()
        self.pending_bytes = 0
        gc.collect()

    def finish(self):
        self.flush()
        write_json(self.root / "model.safetensors.index.json",
                   {"metadata": {"total_size": self.total_bytes},
                    "weight_map": self.weight_map})


def assert_source_unchanged(entry):
    directory = Path(entry["source"])
    require(snapshot(directory) == entry["source_snapshot"], "Source files changed")
    require(sha256(directory / ".metadata") == entry["metadata_sha256"],
            "Source metadata changed")


def validate_loaded_hf_state(loaded_state, expected, proofs, torch):
    unexpected = set(loaded_state) - set(expected)
    missing = set(expected) - set(loaded_state)
    inactive_mtp = {
        name for name in missing
        if name.startswith("mtp.") and proofs[name]["kind"] == "preserved_base"
    }
    require(not unexpected and missing == inactive_mtp,
            f"Loaded HF state key set differs: unexpected={sorted(unexpected)}, "
            f"missing={sorted(missing - inactive_mtp)}")
    for name, tensor in loaded_state.items():
        require(tensor.device.type == "cpu", f"Loaded tensor not on CPU: {name}")
        require(list(tensor.shape) == expected[name]["shape"],
                f"Loaded HF shape differs: {name}")
        expected_dtype = {"BF16": torch.bfloat16, "F32": torch.float32,
                          "F16": torch.float16}[expected[name]["dtype"]]
        require(tensor.dtype == expected_dtype, f"Loaded HF dtype differs: {name}")
        require(tensor_digest(tensor, torch) == proofs[name]["sha256"],
                f"Loaded HF value differs: {name}")
    return sorted(inactive_mtp)


def validate_output(root, expected, writer, torch, skip_cpu_load):
    import safetensors
    headers, mapping, total = hf_inventory(root)
    require(set(headers) == set(expected), "HF model key set is incomplete")
    require(total == writer.total_bytes, "Tensor-byte accounting differs")
    for name, entry in headers.items():
        require(entry["shape"] == expected[name]["shape"], f"Shape mismatch: {name}")
        require(entry["dtype"] == expected[name]["dtype"], f"Dtype mismatch: {name}")
    # Re-read every exported value, not just headers or sampled elements.
    for filename in sorted(set(mapping.values())):
        with safetensors.safe_open(root / filename, framework="pt", device="cpu") as stream:
            for name in stream.keys():
                tensor = stream.get_tensor(name)
                require(tensor_digest(tensor, torch) == writer.proofs[name]["sha256"],
                        f"Converted value differs after serialization: {name}")
                check_finite(tensor, torch)
                del tensor
    assets = {}
    for name in ASSETS:
        require((root / name).is_file(), f"Missing HF asset: {name}")
        require(sha256(root / name) == sha256(BASE / name), f"Asset changed: {name}")
        assets[name] = sha256(root / name)
    from transformers import AutoConfig, AutoTokenizer
    config = AutoConfig.from_pretrained(root, local_files_only=True)
    require(config.model_type == "qwen3_5" and config.text_config.num_hidden_layers == 32,
            "Wrong HF model configuration")
    tokenizer = AutoTokenizer.from_pretrained(root, local_files_only=True)
    tokens = tokenizer("Hello world", return_tensors="pt")
    require(tokens["input_ids"].numel() > 0
            and int(tokens["input_ids"].max()) < config.text_config.vocab_size,
            "Tokenizer vocabulary mismatch")
    validation = {
        "shard_mapping_shapes_dtypes_offsets_total_size_exact": True,
        "all_serialized_tensor_values_exact_to_conversion_or_base": True,
        "all_weights_finite": True, "config_tokenizer_loaded": True,
        "asset_sha256": assets,
        "dtype_counts": dict(collections.Counter(v["dtype"] for v in headers.values())),
        "tensor_count": len(headers), "tensor_bytes": total,
        "cpu_load": {"status": "not_run"},
    }
    if not skip_cpu_load:
        from transformers import AutoModelForImageTextToText
        model, loading = AutoModelForImageTextToText.from_pretrained(
            root, local_files_only=True, dtype="auto", device_map={"": "cpu"},
            attn_implementation="eager", output_loading_info=True,
        )
        for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs"):
            require(not loading.get(key), f"HF loading error: {key}={loading.get(key)}")
        require(next(model.parameters()).device.type == "cpu", "Model not on CPU")
        loaded_state = model.state_dict()
        inactive_mtp = validate_loaded_hf_state(loaded_state, expected, writer.proofs, torch)
        loaded_tensor_count = len(loaded_state)
        del loaded_state
        model.eval()
        with torch.inference_mode():
            output = model(**tokens, use_cache=False)
        require(torch.isfinite(output.logits).all().item(), "Non-finite CPU logits")
        tied = model.get_input_embeddings().weight.data_ptr() == (
            model.get_output_embeddings().weight.data_ptr())
        require(tied, "Expected tied embedding and LM head")
        validation["cpu_load"] = {
            "status": "passed", "class": type(model).__name__, "device": "cpu",
            "dtype": str(model.dtype), "loading_info": loading,
            "logits_shape": list(output.logits.shape), "logits_finite": True,
            "tied_embeddings": tied,
            "all_loaded_keys_shapes_dtypes_values_exact": True,
            "loaded_tensor_count": loaded_tensor_count,
            "inactive_preserved_base_mtp_keys": inactive_mtp,
        }
        del model, output
        gc.collect()
    return validation


def convert_one(entry, output_root, expected, base_map, config, convert_mapping,
                mapping_info, torch, skip_cpu_load):
    import safetensors
    import torch.distributed.checkpoint as dcp
    directory = Path(entry["source"])
    assert_source_unchanged(entry)
    final = output_root / directory.name
    stage = output_root / (directory.name + ".partial")
    require(not final.exists() and not stage.exists(), "Output already exists")
    stage.mkdir()
    metadata = pickle.loads((directory / ".metadata").read_bytes())
    saved_args = load_common_args(directory, metadata, entry["iteration"], torch)
    text = config["text_config"]
    for field, target in (
        ("num_layers", "num_hidden_layers"), ("hidden_size", "hidden_size"),
        ("num_attention_heads", "num_attention_heads"), ("num_query_groups", "num_key_value_heads"),
    ):
        require(getattr(saved_args, field) == text[target], f"Megatron/HF mismatch: {field}")
    vocab = text["vocab_size"]
    writer = ShardWriter(stage, torch)
    state_metadata = metadata.state_dict_metadata
    model_keys = [
        k for k, v in state_metadata.items()
        if isinstance(v, dcp.metadata.TensorStorageMetadata)
        and not k.startswith(("optimizer.", "rng_state", "common_state"))
        and not k.endswith("_extra_state")
    ]
    for tensor_index, key in enumerate(sorted(model_keys), 1):
        info = state_metadata[key]
        state = {key: torch.empty(info.size, dtype=info.properties.dtype, device="cpu")}
        dcp.state_dict_loader._load_state_dict(
            state, storage_reader=dcp.FileSystemReader(directory),
            planner=dcp.DefaultLoadPlanner(flatten_state_dict=False),
            no_dist=True,
        )
        tensor = state[key]
        source_sha256 = tensor_digest(tensor, torch)
        for name, param in named_layers("module.module." + key, tensor, saved_args.num_layers):
            if name.endswith(("embedding.word_embeddings.weight", "output_layer.weight")):
                require(param.shape[0] >= vocab, "Embedding has fewer rows than vocabulary")
                param = param[:vocab]
            if name.endswith("self_attention.in_proj.weight"):
                # DCP saves tensor data but not Python attributes. Restore native
                # GDN partition sizes from the exact origin HF config.
                kdim = text["linear_num_key_heads"] * text["linear_key_head_dim"]
                vdim = text["linear_num_value_heads"] * text["linear_value_head_dim"]
                sections = [kdim, kdim, vdim, vdim,
                            text["linear_num_value_heads"], text["linear_num_value_heads"]]
                require(param.shape[0] == sum(sections), "Native GDN section mismatch")
                param.partition_sections = sections
            plain_name = name.removeprefix("module.module.")
            converted = ([(plain_name, param)] if plain_name.startswith("model.visual.")
                         else convert_mapping(saved_args, name, param))
            require(converted, f"Mapping emitted no tensors: {name}")
            for hf_name, hf_tensor in converted:
                writer.add(hf_name, hf_tensor,
                           {"kind": "checkpoint", "source_fqn": key,
                            "expanded_name": name,
                            "source_tensor_sha256": source_sha256}, expected)
            del converted, param
        del state, tensor
        gc.collect()
        if tensor_index % 32 == 0 or tensor_index == len(model_keys):
            print(json.dumps({"event": "model_tensor_progress",
                              "iteration": entry["iteration"],
                              "loaded": tensor_index, "total": len(model_keys)}),
                  flush=True)
    trained = set(writer.proofs)
    changed = 0
    for name in sorted(trained & set(base_map)):
        with safetensors.safe_open(BASE / base_map[name], framework="pt", device="cpu") as base:
            tensor = base.get_tensor(name)
            changed += writer.proofs[name]["sha256"] != tensor_digest(
                tensor.to(torch.bfloat16), torch)
            del tensor
    require(changed > 0, "Export is unexpectedly identical to the base model")
    for name in sorted(set(expected) - trained):
        if name == "lm_head.weight" and text.get(
                "tie_word_embeddings", config.get("tie_word_embeddings", False)):
            embedding = "model.language_model.embed_tokens.weight"
            require(embedding in trained, "Cannot synthesize trained tied LM head")
            writer.flush()
            with safetensors.safe_open(stage / writer.weight_map[embedding],
                                       framework="pt", device="cpu") as stream:
                tensor = stream.get_tensor(embedding)
                writer.add(name, tensor, {"kind": "tied_checkpoint_embedding",
                                         "source_hf_key": embedding}, expected)
                del tensor
        else:
            require(name.startswith(("model.visual.", "mtp.")),
                    f"Refusing base fallback for missing trained tensor: {name}")
            require(name in base_map, f"Missing base tensor: {name}")
            with safetensors.safe_open(BASE / base_map[name], framework="pt", device="cpu") as stream:
                tensor = stream.get_tensor(name)
                writer.add(name, tensor, {"kind": "preserved_base"}, expected)
                del tensor
    writer.finish()
    for name in ASSETS:
        require((BASE / name).is_file(), f"Required base asset unavailable: {name}")
        shutil.copy2(BASE / name, stage / name)
    generation = BASE / "generation_config.json"
    if generation.is_file():
        shutil.copy2(generation, stage / generation.name)
    embedding = "model.language_model.embed_tokens.weight"
    require(writer.proofs["lm_head.weight"]["sha256"] == writer.proofs[embedding]["sha256"],
            "LM head differs from tied embedding")
    print(json.dumps({"event": "validation_start", "iteration": entry["iteration"],
                      "tensor_count": len(writer.proofs)}), flush=True)
    validation = validate_output(stage, expected, writer, torch, skip_cpu_load)
    assert_source_unchanged(entry)
    manifest = {
        "status": "verified" if not skip_cpu_load else "structural_and_values_only",
        "source": str(directory), "output": str(final if not skip_cpu_load else stage),
        "iteration": entry["iteration"], "rollout_id": entry["iteration"],
        "source_unchanged": True, "source_metadata_sha256": entry["metadata_sha256"],
        "source_snapshot": entry["source_snapshot"], "mapping": mapping_info,
        "tensor_count": len(writer.proofs), "tensor_bytes": writer.total_bytes,
        "shards": writer.shards, "tensor_value_proofs": writer.proofs,
        "trained_hf_tensors": sorted(name for name, proof in writer.proofs.items()
                                    if proof["kind"] != "preserved_base"),
        "preserved_base_tensors": sorted(name for name, proof in writer.proofs.items()
                                        if proof["kind"] == "preserved_base"),
        "changed_trained_tensor_count": changed, "validation": validation,
    }
    write_json(stage / "export_manifest.json", manifest)
    if not skip_cpu_load:
        require(not final.exists(), "Refusing to replace an existing final output")
        stage.rename(final)
    return {"iteration": entry["iteration"], "status": manifest["status"],
            "output": manifest["output"], "manifest": manifest["output"] + "/export_manifest.json",
            "validation": validation}


def convert_all(args, result, report_path, torch):
    require(os.environ.get("SLURM_JOB_ID"), "Conversion requires an independent CPU Slurm allocation")
    require(os.environ["SLURM_JOB_ID"] != "781708", "Refusing training allocation 781708")
    require(available_memory() >= 32 * GIB, "Less than 32 GiB available CPU/cgroup memory")
    output_root = args.output_root.resolve()
    source_root, base_root = SOURCE.resolve(), BASE.resolve()
    require(not output_root.is_relative_to(source_root)
            and not source_root.is_relative_to(output_root)
            and not output_root.is_relative_to(base_root)
            and not base_root.is_relative_to(output_root), "Output overlaps source or base")
    require(not output_root.exists(), "Output root exists; choose a new unique path")
    complete = [e for e in result["inventory"]["entries"] if e["status"] == "complete"]
    require(complete, "No complete, committed, stable checkpoints available")
    headers, base_map, base_bytes = hf_inventory(BASE)
    config = read_json(BASE / "config.json")
    require(config["model_type"] == "qwen3_5"
            and config["text_config"]["num_hidden_layers"] == 32, "Unexpected base model")
    require(all(e["dtype"] in {"BF16", "F32"} for e in headers.values()),
            "Unexpected base precision")
    for entry in complete:
        metadata = pickle.loads((Path(entry["source"]) / ".metadata").read_bytes())
        model_dtypes = {
            v.properties.dtype for k, v in metadata.state_dict_metadata.items()
            if isinstance(v, torch.distributed.checkpoint.metadata.TensorStorageMetadata)
            and not k.startswith(("optimizer.", "rng_state", "common_state"))
            and not k.endswith("_extra_state")
        }
        require(model_dtypes == {torch.bfloat16},
                f"Unexpected checkpoint precision: {model_dtypes}")
    # The old training stored all language weights in BF16, even the 48
    # linear-attention weights stored in FP32 by the origin HF model.
    expected = {
        name: {**entry, "dtype": "BF16"} if name.startswith(
            ("model.language_model.", "lm_head.")) else dict(entry)
        for name, entry in headers.items()
    }
    expected.setdefault("lm_head.weight", headers["model.language_model.embed_tokens.weight"])
    base_snapshot = snapshot(BASE)
    convert_mapping, mapping_info = load_mapping()
    require(not torch.cuda.is_initialized(), "Mapping initialized CUDA")
    ancestor = output_root.parent
    while not ancestor.exists():
        ancestor = ancestor.parent
    required_disk = (base_bytes + math.prod(expected["lm_head.weight"]["shape"]) * 2) * len(complete)
    require(shutil.disk_usage(ancestor).free >= required_disk + 2 * GIB,
            "Insufficient disk for independent HF exports")
    output_root.mkdir(parents=True, exist_ok=False)
    mapper_snapshot = output_root / "qwen3_5_mapper_snapshot.py"
    mapper_snapshot.write_text(mapping_info.pop("source_snapshot_utf8"))
    require(sha256(mapper_snapshot) == mapping_info["sha256"], "Mapper snapshot differs")
    mapping_info["snapshot"] = str(mapper_snapshot)
    result["output_root"] = str(output_root)
    result["resources"] = {"cpu_only": True, "slurm_job": os.environ["SLURM_JOB_ID"],
                           "minimum_free_memory_bytes": 32 * GIB,
                           "initial_available_memory_bytes": available_memory(),
                           "estimated_disk_bytes": required_disk, "chunk_target_bytes": GIB}
    result["dtype_policy"] = {
        "trained_weights": "exact checkpoint BF16, no dtype conversion",
        "preserved_base_weights": "exact base dtype",
        "base_fp32_language_keys_exported_as_checkpoint_bf16": [
            name for name in headers if headers[name]["dtype"] != expected[name]["dtype"]],
    }
    import transformers
    import safetensors
    result["versions"] = {"torch": torch.__version__,
                          "transformers": transformers.__version__,
                          "safetensors": safetensors.__version__}
    write_json(report_path, result)
    for entry in complete:
        require(available_memory() >= 32 * GIB, "Available memory dropped below 32 GiB")
        print(json.dumps({"event": "convert_start", "iteration": entry["iteration"]}), flush=True)
        exported = convert_one(entry, output_root, expected, base_map, config,
                               convert_mapping, mapping_info, torch, args.skip_cpu_load)
        result["converted"].append(exported)
        write_json(report_path, result)
        print(json.dumps({"event": "export_finished", "iteration": entry["iteration"],
                          "status": exported["status"], "output": exported["output"]}), flush=True)
    require(snapshot(BASE) == base_snapshot, "Base model changed during export")
    for entry in complete:
        assert_source_unchanged(entry)
    result["status"] = (
        "complete" if len(complete) == len(ITERATIONS) and not args.skip_cpu_load else "partial"
    )
    result["skipped"] = [e for e in result["inventory"]["entries"] if e["status"] != "complete"]


def finalize_verified_report(args, result, torch):
    require(os.environ.get("SLURM_JOB_ID")
            and os.environ["SLURM_JOB_ID"] != "781708",
            "Finalization requires an independent CPU Slurm allocation")
    original = read_json(args.finalize_verified_report)
    require(original["status"] == "failed"
            and original.get("error") == "TypeError: Object of type set is not JSON serializable"
            and original.get("finished"),
            "Not a post-validation stdout-serialization failure")
    require([e["iteration"] for e in original["converted"]] == list(ITERATIONS)
            and all(e["status"] == "verified" for e in original["converted"]),
            "Not all five checkpoints were verified")
    output_root = Path(original["output_root"])
    require(output_root.is_relative_to(
        Path("/data/user/mxubh/models/ToolAgent3.5-4B-RL-HF") / RUN),
        "Unexpected output root")
    require(not list(output_root.glob("*.partial")), "Unfinished partial output")
    expected, _, _ = hf_inventory(BASE)
    expected = {name: {**entry, "dtype": "BF16"} if name.startswith(
        "model.language_model.") else dict(entry) for name, entry in expected.items()}
    expected.setdefault("lm_head.weight", expected["model.language_model.embed_tokens.weight"])
    inventory_entries = {e["iteration"]: e for e in original["inventory"]["entries"]}
    for exported in original["converted"]:
        iteration = exported["iteration"]
        source = inventory_entries[iteration]
        require(source["status"] == "complete", "Original inventory was incomplete")
        require(Path(source["source"]) == SOURCE / f"iter_{iteration:07d}", "Source differs")
        assert_source_unchanged(source)
        output = output_root / f"iter_{iteration:07d}"
        require(not output.is_symlink() and exported["output"] == str(output),
                "Output differs")
        manifest = read_json(output / "export_manifest.json")
        require(manifest["iteration"] == iteration and manifest["status"] == "verified"
                and manifest["source"] == source["source"] and manifest["output"] == str(output)
                and manifest["source_unchanged"]
                and manifest["source_metadata_sha256"] == source["metadata_sha256"],
                "Verified manifest identity differs")
        validation = manifest["validation"]
        require(validation == exported["validation"], "Manifest/report validation differs")
        for key in ("shard_mapping_shapes_dtypes_offsets_total_size_exact",
                    "all_serialized_tensor_values_exact_to_conversion_or_base",
                    "all_weights_finite", "config_tokenizer_loaded"):
            require(validation[key] is True, f"Original validation failed: {key}")
        cpu = validation["cpu_load"]
        require(cpu["status"] == "passed" and cpu["device"] == "cpu"
                and cpu["logits_finite"] and cpu["tied_embeddings"]
                and cpu["all_loaded_keys_shapes_dtypes_values_exact"],
                "Original real CPU validation failed")
        for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs"):
            require(cpu["loading_info"][key] in ([], "set()"),
                    f"Original loading error: {key}")
            exported["validation"]["cpu_load"]["loading_info"][key] = []
        headers, _, total = hf_inventory(output)
        proofs = manifest["tensor_value_proofs"]
        require(set(headers) == set(expected) == set(proofs)
                and total == manifest["tensor_bytes"] == validation["tensor_bytes"]
                and len(headers) == manifest["tensor_count"] == validation["tensor_count"],
                "HF header/proof accounting differs")
        for name, header in headers.items():
            require(header["shape"] == expected[name]["shape"]
                    and header["dtype"] == expected[name]["dtype"], f"HF schema differs: {name}")
            if proofs[name]["kind"] == "preserved_base":
                require(name.startswith(("model.visual.", "mtp.")), "Language base fallback")
        for shard in manifest["shards"]:
            require((output / shard["file"]).stat().st_size == shard["bytes"],
                    "Output shard size changed")
        for asset, digest in validation["asset_sha256"].items():
            require(sha256(output / asset) == sha256(BASE / asset) == digest, "Asset changed")
        require(sha256(Path(manifest["mapping"]["snapshot"])) == manifest["mapping"]["sha256"],
                "Frozen mapper changed")
        print(json.dumps({"event": "verified_manifest_finalized", "iteration": iteration,
                          "real_cpu_validation_previously_passed": True,
                          "tensor_values_not_rescanned": True}), flush=True)
    finalization = {
        "slurm_job": os.environ["SLURM_JOB_ID"],
        "started": result["started"], "script_sha256": result["script_sha256"],
        "original_report": str(args.finalize_verified_report),
        "original_job": original["resources"]["slurm_job"],
        "original_job_error": original["error"],
        "all_five_manifests_source_snapshots_headers_assets_mapper_checked": True,
        "reuses_completed_real_cpu_load_forward_and_full_tensor_value_checks": True,
        "no_conversion_or_tensor_value_rescan": True,
        "empty_loading_sets_normalized_to_arrays": True,
    }
    original.pop("error")
    original["status"] = "complete"
    original["finalization"] = finalization
    result.update(original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--convert", action="store_true")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--stable-seconds", type=int, default=30)
    parser.add_argument("--skip-cpu-load", action="store_true",
                        help="Structural/value checks only; outputs remain not fully verified")
    parser.add_argument("--finalize-verified-report", type=Path,
                        help="Repair only a final stdout-serialization failure after all five verified")
    args = parser.parse_args()
    require(args.stable_seconds >= 5, "Stability window must be at least 5 seconds")
    require(not args.convert or args.output_root, "--convert requires --output-root")
    require(not args.finalize_verified_report or (
        not args.convert and not args.skip_cpu_load and args.report),
        "Finalization requires --report and cannot convert or skip CPU verification")
    tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = args.report or Path(f"/tmp/toolagent_old4b_hf_{tag}_{uuid.uuid4().hex[:8]}.json")
    with report_path.open("x") as stream:
        stream.write("{}\n")
    result = {"status": "running", "experiment": RUN, "converted": [], "deleted": [],
              "gpu_used": False, "script_sha256": sha256(Path(__file__)),
              "started": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    write_json(report_path, result)
    try:
        import torch
        import torch.distributed.checkpoint
        torch.set_num_threads(2)
        torch.set_num_interop_threads(1)
        if args.finalize_verified_report:
            finalize_verified_report(args, result, torch)
        else:
            result["inventory"] = inventory(torch, args.stable_seconds)
            write_json(report_path, result)
            print(json.dumps(result["inventory"], indent=2), flush=True)
            if args.convert:
                convert_all(args, result, report_path, torch)
            else:
                result["status"] = "inventory_only"
        result["finished"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        require(not torch.cuda.is_initialized(), "Unexpected CUDA initialization")
        write_json(report_path, result)
        print(json.dumps({"status": result["status"], "report": str(report_path),
                          "converted": result["converted"]}, default=json_default), flush=True)
        return 0 if result["status"] in {"complete", "inventory_only"} else 2
    except Exception as error:
        result.update(status="failed", error=f"{type(error).__name__}: {error}")
        write_json(report_path, result)
        print(json.dumps({"status": "failed", "report": str(report_path),
                          "error": result["error"]}), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
