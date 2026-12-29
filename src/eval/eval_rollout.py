"""Runtime eval rollout; loads via --eval-function-path src.eval.eval_rollout.eval_rollout."""

from __future__ import annotations

import asyncio
import copy
import logging
import math
import os
from collections import Counter
from typing import Any

from src.eval.automationbench.protocol import release_for

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def _repeat_count(args) -> int:
    count = _cfg(args, "n_samples_per_eval_prompt", 1)
    if type(count) is not int or count < 1:
        raise ValueError("n_samples_per_eval_prompt must be a positive integer")
    return count


def eval_sampling_params(args) -> dict:
    """Bench_Eval thinking defaults, using SGLang /generate parameter names."""
    _repeat_count(args)
    params = {}
    for name, default, low, high in (
        ("temperature", 1.0, 0, math.inf),
        ("top_p", 0.95, 0, 1),
        ("min_p", 0.0, 0, 1),
        ("presence_penalty", 1.5, -2, 2),
        ("repetition_penalty", 1.0, 0, 2),
    ):
        value = _cfg(args, "eval_" + name, default)
        if (type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high
                or (name in {"top_p", "repetition_penalty"} and value == 0)):
            raise ValueError(f"Invalid eval_{name}: {value!r}")
        params[name] = float(value)
    top_k = _cfg(args, "eval_top_k", 20)
    if type(top_k) is not int or (top_k != -1 and top_k < 1):
        raise ValueError("eval_top_k must be -1 or a positive integer")
    return {**params, "top_k": top_k}


def _check_coverage(samples, repeats, expected_ids):
    seen = set()
    domains = {}
    for sample in samples:
        info = sample.metadata
        task_id, repeat = info.get("eval_id"), info.get("eval_repeat")
        if task_id is None or type(repeat) is not int or not 0 <= repeat < repeats:
            raise RuntimeError("Missing task identity or invalid eval_repeat")
        if (task_id, repeat) in seen:
            raise RuntimeError(f"Duplicate eval_repeat {repeat} for {task_id}")
        seen.add((task_id, repeat))
        domain = (info.get("eval_domain"), info.get("eval_scored", True))
        if domains.setdefault(task_id, domain) != domain:
            raise RuntimeError(f"Inconsistent domain across repeats for {task_id}")
    if len(seen) != len(domains) * repeats or (expected_ids is not None and domains.keys() != expected_ids):
        raise RuntimeError("Incomplete task/repeat coverage; no score published")


def _pass_metrics(group, rewards, repeats):
    outcomes = [sample.reward.get("success") for sample in group]
    if not all(value in (0, 1) for value in outcomes):
        outcomes = rewards
        if not all(value in (0, 1) for value in outcomes):
            return {}
    if repeats == 1:
        counts = outcomes
    else:
        successes = Counter()
        for sample, score in zip(group, outcomes, strict=True):
            successes[sample.metadata["eval_id"]] += int(score)
        counts = list(successes.values())
    n = len(counts)
    avg = sum(counts) / (n * repeats)
    metrics = {"avg_at_k": avg, "pass_at_1": avg,
               "pass_at_k": sum(c > 0 for c in counts) / n, "pass_pow_k": sum(c == repeats for c in counts) / n}
    if repeats > 1:
        metrics[f"avg_at_{repeats}"] = avg
        # Uniform k-subsets without replacement: complement of all failures, and all successes.
        for k in range(1, repeats + 1):
            denominator = n * math.comb(repeats, k)
            failures = sum(math.comb(repeats - c, k) for c in counts)
            metrics[f"pass_at_{k}"] = (denominator - failures) / denominator
            metrics[f"pass_pow_{k}"] = sum(math.comb(c, k) for c in counts) / denominator
    return metrics


def aggregate_eval_results(args, eval_dataset: str, samples: list, *, expected_ids=None) -> tuple[dict, dict]:
    """Keep attempted-task denominators; simple tasks are diagnostic only."""
    if not samples:
        raise ValueError("Cannot aggregate an empty evaluation")

    def metadata(sample):
        return sample.metadata if isinstance(sample.metadata, dict) else {}

    repeats = _repeat_count(args)
    release = release_for(args) if eval_dataset == "automationbench" else None
    dataset = release.dataset_label if release else eval_dataset
    if release:
        for sample in samples:
            info = metadata(sample)
            for protocol in (info.get("automationbench", {}).get("protocol", {}), info.get("eval_protocol", {})):
                if (protocol.get("revision", release.revision) != release.revision
                        or protocol.get("version", release.version) != release.version):
                    raise RuntimeError("AutomationBench evaluation version/revision mismatch")
    # A failed attempt can be scored zero, but an ambiguous task grouping cannot be scored.
    if repeats > 1:
        _check_coverage(samples, repeats, expected_ids)

    def is_graded(sample):
        reward = sample.reward
        info = metadata(sample)
        status = getattr(sample.status, "value", sample.status)
        return (
            isinstance(reward, dict)
            and "score" in reward
            and reward.get("graded", 0.0 if eval_dataset == "automationbench" else 1.0) == 1.0
            and not info.get("eval_error")
            and status not in ("failed", "aborted")
        )

    errors = [sample for sample in samples if not is_graded(sample)]
    if errors and bool(_cfg(args, "eval_fail_on_error", True)):
        details = "; ".join(
            f"sample {sample.index}: {metadata(sample).get('eval_error') or metadata(sample).get('failure_reason') or 'ungraded result'}"
            for sample in errors[:3]
        )
        raise RuntimeError(f"Evaluation {eval_dataset} has {len(errors)}/{len(samples)} evaluator errors; no score published. {details}")

    # Slime logs both raw Sample rewards and score arrays. Zero tolerated
    # evaluator failures in both interfaces without shrinking the denominator.
    for sample in errors:
        sample.reward = {
            **(sample.reward if isinstance(sample.reward, dict) else {}),
            "score": 0.0, "success": 0.0, "graded": 0.0,
        }

    # Domain metrics overlap the public score, but Slime flattens all data
    # blocks into one debug archive. Assign each trajectory exactly one owner.
    def sample_block(group):
        return {
            "samples": group,
            "rewards": [float(s.reward["score"]) for s in group],
            "truncated": [getattr(s.status, "value", s.status) == "truncated" for s in group],
        }

    groups, diagnostics = {}, {}
    for sample in samples:
        info = metadata(sample)
        domain = info.get("eval_domain")
        if info.get("eval_scored", True) and domain != "simple":
            groups.setdefault(dataset, []).append(sample)
        else:
            domain = domain or "diagnostic"
            diagnostics.setdefault(f"{dataset}/{domain}", []).append(sample)
        if domain:
            groups.setdefault(f"{dataset}/{domain}", []).append(sample)

    data, metrics = {}, {
        f"eval/{dataset}/total_samples": len(samples),
        f"eval/{dataset}/total_errors": len(errors),
    }
    for name, group in groups.items():
        graded = [sample for sample in group if is_graded(sample)]
        block = sample_block(group)
        rewards = block["rewards"]
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in rewards):
            raise ValueError(f"Invalid evaluation score in {name}")
        if name == dataset:
            data[name] = block
        elif name in diagnostics:
            data[name] = sample_block(diagnostics[name])
        prefix = f"eval/{name}/"
        metrics.update({prefix + key: value for key, value in _pass_metrics(group, rewards, repeats).items()})
        metrics.update({
            prefix + "avg_score": sum(rewards) / len(group),
            prefix + "num_tasks": len(group) // repeats, prefix + "samples_per_task": repeats,
            prefix + "num_samples": len(group), prefix + "num_graded": len(graded),
            prefix + "num_errors": len(group) - len(graded),
            prefix + "graded_rate": len(graded) / len(group),
            prefix + "error_rate": (len(group) - len(graded)) / len(group),
            prefix + "num_truncated": sum(block["truncated"]),
        })
        partial = [float(sample.reward["partial_credit"]) for sample in graded if "partial_credit" in sample.reward]
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in partial):
            raise ValueError(f"Invalid partial credit in {name}")
        if partial or release:
            metrics[prefix + "partial_credit"] = sum(partial) / len(group)
            metrics[prefix + "num_partial_graded"] = len(partial)
    return data, metrics


async def _eval_rollout(args, rollout_id: int, data_source: Any, evaluation: bool):
    from slime.rollout.base_types import RolloutFnEvalOutput
    from slime.rollout.sglang_rollout import generate_and_rm
    from slime.utils.types import Sample
    from tqdm import tqdm

    from src.eval.backend import build_eval_rows

    if args.group_rm and _cfg(args, "custom_rm_path", None) != "src.rollout.slime.reward.reward":
        raise ValueError("Runtime eval requires a single-sample reward hook")
    repeats = _repeat_count(args)
    sampling = eval_sampling_params(args)
    max_concurrent = int(_cfg(args, "eval_max_concurrent", 32))
    if max_concurrent < 1:
        raise ValueError("eval_max_concurrent must be positive")

    eval_dataset = _cfg(args, "eval_dataset", None)
    if not eval_dataset:
        raise ValueError("eval_dataset is not configured")
    eval_dataset, rows = await asyncio.to_thread(build_eval_rows, args)
    if not rows:
        raise RuntimeError(f"Eval backend {eval_dataset} built 0 samples")

    samples = []
    expected_ids = set()
    for i, (messages, label, metadata) in enumerate(rows):
        task_id = metadata.get("eval_id", i)
        if task_id is None or task_id in expected_ids:
            raise ValueError(f"Missing or duplicate eval task identity: {task_id}")
        expected_ids.add(task_id)
        for j in range(repeats):
            sample = Sample(prompt=copy.deepcopy(messages), label=copy.deepcopy(label), metadata=copy.deepcopy(metadata))
            sample.index = i * repeats + j
            sample.group_index = i
            sample.metadata.update(eval_id=task_id, eval_repeat=j)
            samples.append(sample)

    logger.info("Runtime eval: %d samples for %s", len(samples), eval_dataset)

    sampling_params = {
        **sampling,
        "max_new_tokens": int(
            _cfg(args, "eval_max_response_len", None)
            or _cfg(args, "rollout_max_response_len", None)
            or _cfg(args, "eval_max_context_len", None)
            or _cfg(args, "rollout_max_context_len", None)
            or 4096
        ),
        "stop": _cfg(args, "rollout_stop", None),
        "stop_token_ids": _cfg(args, "rollout_stop_token_ids", None),
        "skip_special_tokens": bool(_cfg(args, "rollout_skip_special_tokens", True)),
        "no_stop_trim": True,
        "spaces_between_special_tokens": False,
    }
    release = release_for(args) if eval_dataset == "automationbench" else None
    for sample in samples:
        sample.metadata["eval_protocol"] = {
            **sample.metadata.get("automationbench", {}).get("protocol", {}),
            **sampling, "max_new_tokens": sampling_params["max_new_tokens"],
            "max_context_len": _cfg(args, "eval_max_context_len"),
            "max_interaction_turns": _cfg(args, "eval_max_interaction_turns", _cfg(args, "max_interaction_turns")),
            "max_tool_response_length": _cfg(args, "eval_max_tool_response_length", _cfg(args, "max_tool_response_length")),
            "tool_format": _cfg(args, "tool_format"), "samples_per_task": repeats,
            "response_budget": "per_call", "enable_thinking": True,
        }
        if release:
            sample.metadata["eval_protocol"].setdefault("version", release.version)
            sample.metadata["eval_protocol"].setdefault("revision", release.revision)

    semaphore = asyncio.Semaphore(max_concurrent)

    async def run_sample(sample):
        async with semaphore:
            params = copy.deepcopy(sampling_params)
            if getattr(args, "sglang_enable_deterministic_inference", False):
                params["sampling_seed"] = _cfg(args, "rollout_seed", 0) + sample.index
                sample.metadata["eval_protocol"]["sampling_seed"] = params["sampling_seed"]
            result = await generate_and_rm(args, sample, params, evaluation=True)
            if args.group_rm and result.status != Sample.Status.ABORTED and result.reward is None:
                # Slime skips its scalar hook in group mode. Keep eval single-sample
                # without changing the shared GenerateState's training arguments.
                from slime.rollout.rm_hub import async_rm
                result.reward = await async_rm(args, result)
            return result

    tasks = [
        asyncio.create_task(run_sample(sample))
        for sample in samples
    ]
    data = []
    do_print = True
    pbar = tqdm(total=len(tasks), desc=f"Eval {eval_dataset}")
    try:
        for coro in asyncio.as_completed(tasks):
            sample = await coro
            if do_print:
                logger.info("eval example: prompt=%s response=%s reward=%s",
                            str(sample.prompt)[:200], str(sample.response)[:200], sample.reward)
                do_print = False
            data.append(sample)
            pbar.update(1)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        pbar.close()

    data.sort(key=lambda s: s.index)
    result, metrics = aggregate_eval_results(args, eval_dataset, data, expected_ids=expected_ids)
    return RolloutFnEvalOutput(data=result, metrics=metrics)


def eval_rollout(args, rollout_id: int, data_source: Any = None, evaluation: bool = True):
    from slime.utils.async_utils import run

    return run(_eval_rollout(args, rollout_id, data_source, evaluation))
