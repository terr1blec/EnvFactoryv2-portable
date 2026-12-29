import json
import math
import re
from pathlib import Path

from lib.paths import P

BENCHMARKS = ("automationbench", "bfcl_v3", "bfcl_v4_memory", "claw_eval", "mcp_atlas",
              "tau3_banking", "vitabench", "toolathlon", "vibelife")
AB15 = "automationbench_v1_5"
AB15_REVISION = "e1d85becb7390225abee492e154712c9a2566098"
LIMITED_TOOLSETS = ("limited_zapier", "limited_zapier_drive")
ALL_BENCHMARKS = BENCHMARKS + (AB15,)
GPU_DEFAULTS = (AB15, "automationbench", "bfcl_v4_memory", "tau3_banking", "claw_eval")
SMOKE_BENCHMARKS = {"automationbench", AB15, "tau3_banking", "vitabench", "claw_eval", "bfcl_v3", "vibelife"}
SECRET_NAMES = {"judge.env", "vllm_api_key", "mcp_atlas.env", "vita_models.yaml"}


def read(path):
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"Expected an object in {path}")
    return data


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][\w.-]*", value):
        raise ValueError("Expected a single path-safe identifier")
    return value


def positive(value, upper=None):
    if type(value) is not int or value < 1 or (upper and value > upper):
        raise ValueError("Expected a positive integer within range")
    return value


def chips(value):
    if not re.fullmatch(r"\d+(,\d+)+", value):
        raise ValueError("Expected comma-separated logical NPU ordinals")
    ids = list(map(int, value.split(",")))
    if len(ids) not in (2, 4) or len(set(ids)) != len(ids):
        raise ValueError("A lane requires two or four distinct chips")
    return ids


def gpu_chips(value):
    if not re.fullmatch(r"(0|[1-9][0-9]*)(,(0|[1-9][0-9]*))*", value):
        raise ValueError("Expected comma-separated CUDA ordinals")
    ids = list(map(int, value.split(",")))
    if len(ids) not in (1, 2, 4, 8) or len(set(ids)) != len(ids):
        raise ValueError("A CUDA lane requires 1, 2, 4 or 8 distinct GPUs")
    return ids


def weights(path):
    files = {p.name: p.stat().st_size for p in path.glob("*.safetensors") if p.is_file()}
    index = path / "model.safetensors.index.json"
    if index.exists() and set(read(index)["weight_map"].values()) != files.keys():
        raise ValueError("Checkpoint shards do not match the safetensors index")
    if not files or not all(files.values()):
        raise ValueError("Missing or empty safetensors weights")
    return dict(shards=len(files), weight_bytes=sum(files.values()))


def model(path, gpu=False):
    m = read(path)
    for key in ("variant", "model", "size"):
        name(m[key])
    if not Path(m["checkpoint"]).is_absolute():
        raise ValueError("Use an absolute checkpoint path")
    (gpu_chips if gpu else chips)(m["chips"])
    positive(m["port"], 65535)
    for key in ("shards", "weight_bytes"):
        positive(m[key])
    return m


def manifest(path=None):
    repos = read(path or P.bench / "manifest.json")["repositories"]
    for repo, entry in repos.items():
        if name(repo) != entry["subpath"] or not re.fullmatch("[0-9a-f]{40}", entry["commit"]):
            raise ValueError(f"Invalid upstream pin for {repo}")
        if not entry["url"].startswith("https://") or not Path(entry["mirror"]).is_absolute():
            raise ValueError(f"Missing upstream or mirror for {repo}")
    return repos


def benchmark(key, path=None):
    b = read(path or P.configs / "benchmarks" / (key + ".json"))
    repos = manifest()
    expected_repo = {AB15: "automationbench-1.5", "bfcl_v3": "bfcl", "bfcl_v4_memory": "bfcl", "tau3_banking": "tau2-bench",
                     "vibelife": "vibelife-bench", "toolathlon": "toolathlon-client"}.get(key, key.replace("_", "-"))
    if key not in ALL_BENCHMARKS or key != b["name"] or b["repository"] != expected_repo or expected_repo not in repos:
        raise ValueError(f"Unknown benchmark or mismatched configuration: {key}")
    name(b["environment"])
    if b["context"] not in (262144, 122880, 65536):
        raise ValueError("Unsupported serving context")
    positive(b["concurrency"])
    for asset in b["assets"] + b.get("live_assets", []):
        if not asset or Path(asset).is_absolute() or ".." in Path(asset).parts:
            raise ValueError("Invalid runtime asset")
    if not set(b["secrets"]) <= SECRET_NAMES:
        raise ValueError("Unknown credential file")
    if "vllm_api_key" not in b["secrets"]:
        raise ValueError("Missing service credential declaration")
    if key.startswith("bfcl_"):
        protocol = b["protocol"]
        if protocol["source_commit"] != repos["bfcl"]["commit"] or protocol["total_context"] != b["context"]:
            raise ValueError("BFCL protocol differs from source or serving pin")
        positive(protocol["completion_tokens"], b["context"])
        positive(protocol["request_timeout_seconds"])
    elif key == AB15:
        positive(b["repeats"])
        if b["toolset"] not in LIMITED_TOOLSETS or b["environment"] != AB15:
            raise ValueError("Invalid AutomationBench 1.5 profile")
    elif key == "tau3_banking":
        positive(b["num_trials"])
    elif key == "vitabench":
        ids = b["task_ids"]
        if len(ids) != 100 or len(set(ids)) != 100:
            raise ValueError("Expected the 100 unique Vita task IDs")
        positive(b["student"]["max_tokens"], b["context"])
    elif key == "claw_eval":
        if b["trials"] != 3:
            raise ValueError("The Claw scorer requires three trials")
        positive(b["task_count"])
    elif key == "mcp_atlas":
        for field in ("max_turns", "max_tool_calls", "timeout_seconds"):
            positive(b[field])
    elif key == "toolathlon":
        for field in ("server_port", "ws_proxy_port"):
            positive(b[field], 65535)
        if not b["server_host"]:
            raise ValueError("Missing hosted evaluator")
    return b


def sampling(path=None):
    s = read(path or P.configs / "sampling_default.json")
    for k in ("temperature", "top_p", "top_k", "min_p", "presence_penalty", "repetition_penalty"):
        if type(s[k]) not in (int, float) or not math.isfinite(s[k]):
            raise ValueError(f"Invalid sampling parameter {k}")
    if not 0 < s["top_p"] <= 1 or not 0 <= s["min_p"] <= 1 or s["temperature"] < 0:
        raise ValueError("Invalid sampling range")
    if type(s["chat_template_kwargs"]["enable_thinking"]) is not bool:
        raise ValueError("Missing thinking setting")
    return s
