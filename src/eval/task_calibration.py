"""Local student probes via the actual Slime rollout. Based on EnvFactoryv2 60036c4."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import ipaddress
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

from src.rewards.step_credit import STEP_CREDIT_VERSION
from src.rollout.slime.step_feedback import step_health, step_settings
from src.utils.hashing import sha256_file, sha256_json
from src.utils.run_metadata import atomic_write


def identity(value: Any) -> str:
    return sha256_json(value, strict=True)


PROTOCOL = f"schema-v2/{STEP_CREDIT_VERSION}/report-v1/positive-v1"


def calibration_sources():
    """Resume only with the same local rendering, execution and grading code."""
    root = Path(__file__).resolve().parents[1]
    modules = {
        "eval": ("task_calibration",),
        "rollout/slime": ("generate", "reward", "reward_post_process", "advantage", "step_feedback",
                           "local_feedback", "repetition", "format_mask"),
        "tools": ("argument_schema", "frozen_menu", "tool_manager", "tool_parser", "tool_schema"),
        "rewards": ("grade_runtime", "grade_worker", "penalty", "tool_reward_fcn", "step_credit",
                    "answer_delivery", "prefix_copy"),
        "utils": ("hashing", "qwen_tool_serialization", "tool_result", "trajectory"),
    }
    return {f"{folder}/{name}.py": sha256_file(root / folder / f"{name}.py")
            for folder, names in modules.items() for name in names}


def load_training_settings(path=None):
    import yaml
    path = Path(path) if path is not None else Path(__file__).resolve().parents[2] / "configs/slime/slime_config.yaml"
    settings = yaml.safe_load(path.read_text())
    return tuple(sorted((key, value) for key, value in settings.items()
                        if not key.startswith("eval_") and key != "n_samples_per_eval_prompt"))


@dataclass(frozen=True)
class CalibrationConfig:
    dataset: str
    model: str
    endpoint: str
    k: int = 8
    backend: str = "sglang"
    temperature: float = 1.0
    top_p: float = 1.0
    top_k: int = -1
    max_context_len: int = 131072
    max_response_len: int = 32768
    concurrency: int = 4
    request_timeout: float = 300.0
    training_settings: tuple[tuple[str, Any], ...] = field(default_factory=load_training_settings)
    model_identity: str = ""
    dataset_sha256: str = ""
    server_info: tuple[tuple[str, Any], ...] = ()
    limit: int | None = None
    protocol: str = PROTOCOL

    def __post_init__(self):
        validate_endpoint(self.endpoint)
        if self.backend not in {"sglang", "vllm"}:
            raise ValueError("backend must be sglang or vllm")
        if any(type(v) is not int or v < 1 for v in
               (self.k, self.concurrency, self.max_context_len, self.max_response_len)):
            raise ValueError("k, concurrency and token budgets must be positive")
        if not math.isfinite(self.request_timeout) or self.request_timeout <= 0:
            raise ValueError("request_timeout must be finite and positive")
        if not math.isfinite(self.temperature) or self.temperature < 0 or not 0 < self.top_p <= 1:
            raise ValueError("Invalid sampling settings")
        if self.limit is not None and (type(self.limit) is not int or self.limit < 1):
            raise ValueError("Invalid probe limit")
        if step_settings(self.args())[0] not in {"off", "shadow"}:
            raise ValueError("Calibration is measurement only")

    def args(self):
        return SimpleNamespace(**{
            **dict(self.training_settings),
            "partial_rollout": False, "use_rollout_routing_replay": False,
            "rollout_max_context_len": self.max_context_len,
            "rollout_max_response_len": self.max_response_len,
            "context_parallel_size": 1, "max_tokens_per_gpu": self.max_context_len,
            "rollout_top_p": self.top_p,
        })

    def sampling(self):
        return {"temperature": self.temperature, "top_p": self.top_p,
                "top_k": self.top_k, "max_new_tokens": self.max_response_len,
                "repetition_penalty": 1.0, "skip_special_tokens": False,
                "no_stop_trim": True, "spaces_between_special_tokens": False}


@dataclass(frozen=True)
class AttemptRecord:
    run_identity: str
    row_index: int
    row_id: str
    row_identity: str
    repetition: int
    outcome: str
    failure: str | None
    reward: dict
    sample: dict

    @property
    def key(self):
        return self.row_index, self.repetition

    def validate(self, run_identity, rows, k):
        if (self.run_identity != run_identity or type(self.row_index) is not int
                or not 0 <= self.row_index < len(rows) or type(self.repetition) is not int
                or not 0 <= self.repetition < k or self.row_identity != identity(rows[self.row_index])
                or self.row_id != row_id(rows[self.row_index], self.row_index)
                or self.outcome not in {"policy", "infrastructure_error", "grader_error"}):
            raise ValueError("Attempt identity does not match calibration")
        if self.outcome == "policy" and not valid_policy_reward(self.reward):
            raise ValueError("Invalid policy reward in calibration")


def valid_policy_reward(reward):
    return (isinstance(reward, dict)
            and type(reward.get("score")) in (int, float) and math.isfinite(reward["score"])
            and type(reward.get("success")) in (int, float, bool) and reward["success"] in (0, 1)
            and not reward.get("grader_error") and reward.get("graded", True) in (1, True))


def validate_endpoint(endpoint: str):
    parsed = urlsplit(endpoint)
    host = parsed.hostname
    try:
        loopback = bool(host and ipaddress.ip_address(host).is_loopback)
    except ValueError:
        loopback = host == "localhost"
    if (parsed.scheme != "http" or not loopback or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or parsed.path not in {"", "/", "/generate", "/v1/completions"}):
        raise ValueError("Only unauthenticated loopback HTTP model endpoints are accepted")


def vllm_request(payload: dict, model: str) -> dict:
    params = payload["sampling_params"]
    supported = {"temperature", "top_p", "top_k", "max_new_tokens", "stop_token_ids", "stop", "no_stop_trim", "repetition_penalty", "skip_special_tokens", "spaces_between_special_tokens"}
    unknown = set(params) - supported
    if unknown:
        raise ValueError(f"Unsupported vLLM sampling parameters: {sorted(unknown)}")
    return {"model": model, "prompt": payload["input_ids"],
            "temperature": params.get("temperature", 1.0), "top_p": params.get("top_p", 1.0),
            "top_k": params.get("top_k", -1), "max_tokens": params["max_new_tokens"],
            "stop_token_ids": params.get("stop_token_ids", []), "stop": params.get("stop"),
            "include_stop_str_in_output": bool(params.get("no_stop_trim", False)),
            "repetition_penalty": params.get("repetition_penalty", 1.0),
            "skip_special_tokens": params.get("skip_special_tokens", False),
            "spaces_between_special_tokens": params.get("spaces_between_special_tokens", False),
            "logprobs": 1, "return_tokens_as_token_ids": True}


def vllm_response(output: dict) -> dict:
    choices = output.get("choices") or []
    if len(choices) != 1:
        raise ValueError("vLLM must return exactly one completion")
    choice = choices[0]
    reason = choice.get("finish_reason")
    if reason not in {"stop", "length", "abort"}:
        raise ValueError(f"Unsupported vLLM finish reason: {reason!r}")
    if reason == "abort":
        return {"text": choice.get("text", ""), "meta_info": {"finish_reason": {"type": "abort"}}}
    logs = choice.get("logprobs") or {}
    tokens, probs = logs.get("tokens"), logs.get("token_logprobs")
    if not isinstance(tokens, list) or not tokens or not isinstance(probs, list) or len(tokens) != len(probs):
        raise ValueError("vLLM requires actual token IDs and aligned logprobs")
    tuples = []
    for token, prob in zip(tokens, probs, strict=True):
        if not isinstance(token, str) or not re.fullmatch(r"token_id:\d+", token):
            raise ValueError("vLLM lacks return_tokens_as_token_ids capability; text retokenization is forbidden")
        if not isinstance(prob, (float, int)) or not math.isfinite(prob):
            raise ValueError("vLLM returned missing/nonfinite token logprobs")
        tuples.append([float(prob), int(token.split(":")[1]), None])
    return {"text": choice["text"], "meta_info": {
        "finish_reason": {"type": reason}, "output_token_logprobs": tuples,
        "completion_tokens": len(tuples)}}


async def verify_served_model(config: CalibrationConfig, client):
    root = urlsplit(config.endpoint)
    path = "/model_info" if config.backend == "sglang" else "/v1/models"
    response = await client.get(f"{root.scheme}://{root.netloc}{path}")
    response.raise_for_status()
    info = response.json()
    expected = str(Path(config.model).resolve())
    if config.backend == "sglang":
        actual = info.get("model_path")
        matches = isinstance(actual, str) and str(Path(actual).resolve()) == expected
    else:
        actual = [item.get("id") for item in info.get("data", [])]
        matches = config.model in actual
    if not matches:
        raise ValueError(f"Served model identity mismatch: expected {config.model!r}, got {actual!r}")
    return info


class LocalRuntime:
    def __init__(self, config: CalibrationConfig, tokenizer, client):
        self.config, self.tokenizer, self.client = config, tokenizer, client
        self.aborted = False

    async def post(self, url, payload, headers=None):
        root = urlsplit(self.config.endpoint)
        path = "/generate" if self.config.backend == "sglang" else "/v1/completions"
        endpoint = f"{root.scheme}://{root.netloc}{path}"
        body = payload if self.config.backend == "sglang" else vllm_request(payload, self.config.model)
        response = await self.client.post(endpoint, json=body, headers=headers)
        response.raise_for_status()
        output = response.json()
        return output if self.config.backend == "sglang" else vllm_response(output)


def json_value(value):
    if hasattr(value, "tolist"):
        return value.tolist()
    if hasattr(value, "value"):
        return value.value
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def row_id(row, index):
    return str(row.get("id", (row.get("metadata") or {}).get("id", index)))


async def run_attempt(config, runtime, row, index, repetition, run_identity):
    from slime.utils.types import Sample
    from src.rollout.slime.generate import generate
    from src.rollout.slime.reward import reward

    sample = Sample(index=index, group_index=index, prompt=copy.deepcopy(row["prompt"]),
                    label=copy.deepcopy(row.get("label")), metadata=copy.deepcopy(row.get("metadata") or {}))
    outcome, failure, result = "infrastructure_error", None, {}
    try:
        sample = await generate(config.args(), sample, config.sampling(), evaluation=False, runtime=runtime)
        prompt_tokens = len(sample.tokens) - sample.response_length
        if sample.remove_sample and sample.tokens == [0, 0]:
            match = re.search(r"Length of prompt \((\d+) tokens\)", sample.metadata.get("failure_reason", ""))
            prompt_tokens = int(match[1]) if match else None
        sample.metadata["calibration_admission"] = {
            "training_max_prompt_tokens": 98304, "prompt_tokens": prompt_tokens,
            "exceeds_training_admission": prompt_tokens > 98304 if prompt_tokens is not None else None,
        }
        if sample.remove_sample or sample.status in {Sample.Status.FAILED, Sample.Status.ABORTED, Sample.Status.PENDING}:
            failure = sample.metadata.get("failure_reason", sample.status.value)
        else:
            outcome = "grader_error"
            result = await reward(config.args(), sample)
            sample.reward = result
            if sample.remove_sample or result.get("grader_error") or sample.metadata.get("reward_error"):
                failure = sample.metadata.get("reward_error", "grader did not produce a valid policy outcome")
            elif not valid_policy_reward(result):
                failure = "grader returned invalid score/success"
            else:
                outcome = "policy"
                if not result["success"]:
                    stats = sample.metadata.get("rollout_stats") or {}
                    if stats.get("num_parse_failures") or (sample.train_metadata or {}).get("malformed_tool_call_spans"):
                        failure = "format_failure"
                    elif sample.metadata.get("termination_reason") in {"response_budget", "context_budget", "turn_budget", "step_budget", "generation_limit"}:
                        failure = "budget_termination"
                    else:
                        failure = "business_rule_failure"
    except Exception as error:
        failure = f"{type(error).__name__}: {error}"
    snapshot = json.loads(json.dumps(sample.to_dict(), default=json_value))
    return AttemptRecord(run_identity, index, row_id(row, index), identity(row), repetition,
                         outcome, failure, result, snapshot)


def probe_metrics(groups, k):
    """Pre-filter student diagnostics. Only compare complete, valid K groups."""
    groups = list(groups)
    complete = [g for g in groups if len(g) == k and {r.repetition for r in g} == set(range(k))
                and all(r.outcome == "policy" for r in g)]
    stats = Counter()
    lengths, shifts, latency = [], [], []
    statuses = Counter()
    for group in complete:
        scores = [r.reward["score"] for r in group]
        mean = statistics.fmean(scores)
        active = statistics.pstdev(scores) > 1e-6
        stats["nonflat"] += active
        stats["all_zero"] += max(scores) == min(scores) == 0
        stats["all_pass"] += all(r.reward["success"] == 1 for r in group)
        stats["all_miss_nonflat"] += active and all(not r.reward["success"] for r in group)
        supported = linked = prerequisite = False
        for r in group:
            stats["strict_pass"] += r.reward["success"] == 1
            meta = r.sample.get("metadata", {})
            generated = meta.get("rollout_stats", {}).get("num_generated_tokens")
            if type(generated) is int and generated >= 0:
                lengths.append(generated)
            stats["truncated"] += r.sample.get("status") == "truncated"
            if not (step := meta.get("step_credit")):
                continue
            statuses[step["status"]] += 1
            latency.append(step["seconds"])
            # A supported action on a sample at the group mean cannot move GRPO.
            if active and abs(r.reward["score"] - mean) > 1e-8 and step.get("active"):
                shifts.append(step["relative_l1"])
                supported = True
                linked |= step.get("link_gain", 0) > 0
                prerequisite |= step.get("prerequisite_gain", 0) > 0
        stats["supported_nonflat"] += supported
        stats["linked_nonflat"] += linked
        stats["prerequisite_nonflat"] += prerequisite
    n = len(complete) * k
    result = dict(planned_groups=len(groups), complete_groups=len(complete), attempts=n, **stats)
    if n and len(lengths) == n:
        result.update(generated_tokens=sum(lengths), tokens_p95=sorted(lengths)[math.ceil(.95 * n) - 1],
                      tokens_per_pass=sum(lengths) / stats["strict_pass"] if stats["strict_pass"] else None)
        if result["generated_tokens"]:
            result["nonflat_per_million"] = stats["nonflat"] * 1e6 / result["generated_tokens"]
    if latency:
        result.update(**step_health(statuses), step_statuses=dict(statuses), step_missing=n - len(latency),
                      step_seconds_p95=sorted(latency)[math.ceil(.95 * len(latency)) - 1],
                      median_supported_relative_l1=statistics.median(shifts) if shifts else None)
        if len(latency) == n and result.get("generated_tokens"):
            result["supported_per_million"] = stats["supported_nonflat"] * 1e6 / result["generated_tokens"]
    return result


def aggregate(rows, records, k):
    grouped = defaultdict(list)
    for record in records:
        grouped[record.row_index].append(record)
    stages = []
    for index, row in enumerate(rows):
        attempts = grouped[index]
        valid = [r for r in attempts if r.outcome == "policy"]
        successes = sum(r.reward.get("success", 0) == 1 for r in valid)
        complete = len(attempts) == k and len(valid) == k
        metadata = row.get("metadata") or {}
        sidecar = metadata.get("calibration_stage") or {}
        label = row.get("label") or {}
        if isinstance(label, str):
            label = json.loads(label)
        reference = label.get("ground_truth", []) if isinstance(label, dict) else label
        if isinstance(reference, str):
            reference = json.loads(reference)
        stages.append({"row_index": index, "row_id": row_id(row, index), "planned": k,
                       "completed": len(attempts), "valid": len(valid), "successes": successes,
                       "success_rate": successes / k if complete else None,
                       "valid_success_rate_diagnostic": successes / len(valid) if valid else None,
                       "reward_mean": sum(r.reward["score"] for r in valid) / len(valid) if valid else None,
                       "failure_histogram": dict(Counter(r.failure for r in attempts if r.failure)),
                       "eco": sidecar.get("eco", sidecar.get("ecosystem", metadata.get("eco", metadata.get("ecosystem", "unknown")))),
                       "phase": metadata.get("phase_id", "unknown"),
                       "reference_calls": (metadata.get("difficulty") or {}).get("reference_calls", len(reference) if isinstance(reference, list) else "unknown")})
    groups = {}
    for field in ("eco", "phase", "reference_calls"):
        buckets = defaultdict(list)
        for stage in stages:
            buckets[str(stage[field])].append(stage)
        groups[field] = {name: {"stages": len(items), "complete_valid_stages": sum(s["success_rate"] is not None for s in items),
                               "success_rate": (sum(s["successes"] for s in items) / sum(s["planned"] for s in items)
                                                if all(s["success_rate"] is not None for s in items) else None)}
                         for name, items in buckets.items()}
    complete_rates = [stage["success_rate"] for stage in stages if stage["success_rate"] is not None]
    counts = {"all_correct": sum(rate == 1 for rate in complete_rates),
              "all_wrong": sum(rate == 0 for rate in complete_rates),
              "intermediate": sum(0 < rate < 1 for rate in complete_rates),
              "intermediate_10_to_90": sum(.1 <= rate <= .9 for rate in complete_rates)}
    distribution = {"complete_valid_stages": len(complete_rates), "unknown_stages": len(stages) - len(complete_rates),
                    **{name: {"count": count, "percent": 100 * count / len(complete_rates) if complete_rates else None}
                       for name, count in counts.items()}}
    return {"planned": len(rows) * k, "completed": len(records), "student_diagnostic": probe_metrics(grouped.values(), k),
            "valid": sum(r.outcome == "policy" for r in records), "distribution": distribution,
            "unresolved": sum(r.outcome != "policy" for r in records), "stages": stages, "groups": groups}


async def calibrate(config: CalibrationConfig, rows: list[dict], output_dir, runtime, *, resume=False,
                    retry_unresolved=False):
    output_dir = Path(output_dir)
    if config.protocol != PROTOCOL:
        raise ValueError("Unsupported calibration protocol; use a fresh output directory")
    if not rows or len({row_id(row, i) for i, row in enumerate(rows)}) != len(rows):
        raise ValueError("Need a nonempty dataset with unique task IDs")
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = {"config": asdict(config), "dataset_identity": identity(rows), "sources": calibration_sources()}
    run_identity = identity(manifest)
    manifest["run_identity"] = run_identity
    manifest_path, attempts_path = output_dir / "manifest.json", output_dir / "attempts.jsonl"
    if retry_unresolved and (not resume or not attempts_path.is_file()):
        raise ValueError("Retry needs --resume and an existing attempt log")
    records = []
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text())
        if not resume or previous.pop("run_identity") != run_identity or identity(previous) != run_identity:
            raise ValueError("Existing calibration requires --resume and identical dataset/config/model identity and code")
        if attempts_path.exists():
            for line in attempts_path.read_text().splitlines():
                record = AttemptRecord(**json.loads(line))
                record.validate(run_identity, rows, config.k)
                records.append(record)
    elif attempts_path.exists():
        raise ValueError("Attempt log has no identity manifest")
    else:
        atomic_write(manifest_path, manifest, durable=True)
    keys = {r.key for r in records}
    if len(keys) != len(records):
        raise ValueError("Duplicate attempt keys in calibration log")
    if retry_unresolved and any(r.outcome != "policy" for r in records):
        # Never retry a valid miss, and preserve the full evidence before
        # replacing the working log with only the completed policy attempts.
        original = attempts_path.read_bytes()
        backup = output_dir / ("before-retry-" + hashlib.sha256(original).hexdigest() + ".jsonl")
        atomic_write(backup, original, durable=True)
        del original
        records = [r for r in records if r.outcome == "policy"]
        atomic_write(attempts_path, "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n"
                                            for r in records), durable=True)
        keys = {r.key for r in records}
    queue = asyncio.Queue()
    for index, row in enumerate(rows):
        for repetition in range(config.k):
            if (index, repetition) not in keys:
                queue.put_nowait((index, row, repetition))
    with attempts_path.open("a") as stream:
        async def worker():
            while not queue.empty():
                index, row, repetition = queue.get_nowait()
                record = await run_attempt(config, runtime, row, index, repetition, run_identity)
                stream.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
                stream.flush()
                records.append(record)
        await asyncio.gather(*(worker() for _ in range(min(config.concurrency, queue.qsize()))))
    summary = {"run_identity": run_identity, **aggregate(rows, records, config.k)}
    atomic_write(output_dir / "summary.json", summary, durable=True)
    return summary
