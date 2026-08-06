"""Rollout logging hook: self-refine batch-echo bookkeeping plus metrics.

Wired via ``--custom-rollout-log-function-path``. It runs in the RolloutManager process after
every rollout step, when both the conversation messages (``save_messages: true``) and the
rewards are known -- which is exactly what the self-refine bookkeeping needs. With
``enable_refine: true`` it requeues pristine "echo" copies of the just-trained groups (reference
embedded in metadata) into the data-source buffer, so the very next step re-serves them as
refine rollouts. It merges its metrics into ``rollout_extra_metrics`` and returns False so
slime's default rollout logging still runs.
"""

from __future__ import annotations

import copy
import logging
import os
from typing import Any

from slime.utils.types import Sample

from src.rollout.slime.refine import (
    DEFAULT_MAX_REFERENCE_CHARS,
    DEFAULT_REFINE_RATIO,
    group_coin,
    sanitize_reference_messages,
)
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

_WARNED_NO_MESSAGES = False
_WARNED_NO_DATA_SOURCE = False


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def _mean(values: list[float]) -> float:
    return float(sum(values) / len(values)) if values else 0.0


def _sanitized_reference(args, sample) -> list[dict] | None:
    """Sanitize a completed plain rollout's turns for use as a refine reference, or None."""
    global _WARNED_NO_MESSAGES
    if sample.status is not Sample.Status.COMPLETED:
        return None
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    stats = metadata.get("refine_stats")
    if isinstance(stats, dict) and stats.get("is_refine"):
        return None
    messages = metadata.get("messages")
    if not isinstance(messages, list) or not messages:
        if not _WARNED_NO_MESSAGES:
            logger.warning("⚠️ enable_refine needs `save_messages: true`; no messages found on samples.")
            _WARNED_NO_MESSAGES = True
        return None

    prompt = to_JSON(sample.prompt)
    prompt_len = len(prompt) if isinstance(prompt, list) else 1
    reference = sanitize_reference_messages(
        messages[prompt_len:],
        max_chars=int(_cfg(args, "refine_max_reference_chars", DEFAULT_MAX_REFERENCE_CHARS)),
    )
    return reference or None


# Rollout artifacts the echo copies must not inherit: outputs of the previous rollout, and the
# refine bookkeeping itself. Everything else in metadata is dataset-origin config and is kept.
_ROLLOUT_METADATA_KEYS = frozenset(
    {
        "messages",
        "rollout_state",
        "rollout_stats",
        "refine_stats",
        "failure_reason",
        "routing_key",
        "pass1",
        "start_rollout_id",
        "refine_reference",
        "refine_origin",
    }
)


def make_echo_sample(sample: Sample, reference: list[dict], score: float | None) -> Sample:
    """A pristine PENDING copy of a served sample, with the reference embedded in metadata.

    The copy must look exactly like a freshly served dataset sample (no response, no reward,
    status PENDING, no session id) or ``generate_and_rm`` would short-circuit it; only the
    ``refine_reference``/``refine_origin`` metadata distinguishes it.
    """
    source = sample.metadata if isinstance(sample.metadata, dict) else {}
    metadata = {k: copy.deepcopy(v) for k, v in source.items() if k not in _ROLLOUT_METADATA_KEYS}
    metadata["refine_reference"] = {"messages": copy.deepcopy(reference), "score": score}
    metadata["refine_origin"] = "echo"
    return Sample(
        prompt=copy.deepcopy(sample.prompt),
        label=copy.deepcopy(sample.label),
        metadata=metadata,
        group_index=sample.group_index,
        index=sample.index,
        multimodal_inputs=copy.deepcopy(sample.multimodal_inputs),
        apply_chat_template_kwargs=copy.deepcopy(sample.apply_chat_template_kwargs),
        generate_function_path=sample.generate_function_path,
        custom_rm_path=sample.custom_rm_path,
        train_metadata=copy.deepcopy(sample.train_metadata),
    )


def build_echo_groups(args, samples) -> tuple[list[list[Sample]], int]:
    """Group the step's flat samples and build echo copies for the fresh (non-echo) groups.

    A group is echoed when the per-group coin (``refine_ratio``) says refine and at least one
    sibling completed with saved messages. The **lowest-reward** such sibling donates the shared
    reference (its reward is the never-revealed pass-1 score): it has the most headroom, and
    copying it is punished by the group baseline instead of tolerated -- a near-perfect
    reference would invite copies whose zero-variance group the dynamic-sampling filter drops.
    Echo-origin groups are never re-echoed, so the plain/refine alternation cannot loop.

    Returns the echo groups and the number of groups skipped as saturated (every sibling at or
    above ``refine_saturation_reward`` -- already solved, nothing left to refine).
    """
    ratio = float(_cfg(args, "refine_ratio", DEFAULT_REFINE_RATIO))
    saturation = _cfg(args, "refine_saturation_reward", None)
    groups: dict[Any, list[Sample]] = {}
    for sample in samples:
        groups.setdefault(sample.group_index, []).append(sample)

    echo_groups, skipped_saturated = [], 0
    for group_index, group in groups.items():
        if any(
            isinstance(s.metadata, dict) and s.metadata.get("refine_origin") == "echo" for s in group
        ):
            continue
        if not group_coin(group_index, ratio):
            continue
        rewards = [float(s.get_reward_value(args) or 0.0) for s in group]
        if saturation is not None and min(rewards) >= float(saturation):
            skipped_saturated += 1
            continue
        reference, score = None, None
        for reward, sample in sorted(zip(rewards, group), key=lambda pair: pair[0]):
            reference = _sanitized_reference(args, sample)
            if reference is not None:
                score = reward
                break
        if reference is None:
            continue
        echo_groups.append([make_echo_sample(s, reference, score) for s in group])
    return echo_groups, skipped_saturated


def requeue_echo_groups(args, samples) -> dict[str, float]:
    """Requeue echo copies of the just-trained batch into the data-source buffer.

    The buffer is drained before fresh dataset draws, so the next rollout step re-serves these
    groups with the one-step-stale reference. Requires ``--data-source-path`` to point at
    ``src.rollout.slime.data_source.RefineDataSource``; warns and no-ops otherwise (training
    then degrades to plain rollouts).
    """
    global _WARNED_NO_DATA_SOURCE
    from src.rollout.slime.data_source import get_data_source

    data_source = get_data_source()
    if data_source is None:
        if not _WARNED_NO_DATA_SOURCE:
            logger.warning(
                "⚠️ enable_refine needs `--data-source-path src.rollout.slime.data_source.RefineDataSource`; "
                "no data source registered, so no groups are echoed and training stays plain."
            )
            _WARNED_NO_DATA_SOURCE = True
        return {}
    echo_groups, skipped_saturated = build_echo_groups(args, samples)
    if echo_groups:
        data_source.add_samples(echo_groups)
    return {
        "rollout/refine/echo_groups": float(len(echo_groups)),
        "rollout/refine/skipped_saturated": float(skipped_saturated),
    }


def compute_refine_metrics(args, samples) -> dict:
    """Aggregate the per-sample refine stats stamped by the rollout into step-level metrics."""
    marked = refine = improved = degraded = 0
    score1s, score2s, deltas, copies, ref_turns = [], [], [], [], []

    for sample in samples:
        metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
        stats = metadata.get("refine_stats")
        if not isinstance(stats, dict):
            continue
        marked += 1
        if not stats.get("is_refine"):
            continue
        refine += 1
        score2 = float(sample.get_reward_value(args) or 0.0)
        score2s.append(score2)
        if "copy_similarity" in stats:
            copies.append(float(stats["copy_similarity"]))
        ref_turns.append(float(stats.get("reference_turns", 0)))

        score1 = (metadata.get("pass1") or {}).get("score")
        if isinstance(score1, (int, float)):
            score1s.append(float(score1))
            deltas.append(score2 - float(score1))
            improved += int(score2 > score1)
            degraded += int(score2 < score1)

    if marked == 0:
        return {}

    metrics = {"rollout/refine/frac_refine_samples": refine / marked}
    if score2s:
        metrics["rollout/refine/score2_mean"] = _mean(score2s)
        metrics["rollout/refine/copy_similarity_mean"] = _mean(copies)
        metrics["rollout/refine/reference_turns_mean"] = _mean(ref_turns)
    if deltas:
        metrics["rollout/refine/score1_mean"] = _mean(score1s)
        metrics["rollout/refine/delta"] = _mean(deltas)
        metrics["rollout/refine/frac_improved"] = improved / len(deltas)
        metrics["rollout/refine/frac_degraded"] = degraded / len(deltas)
    return metrics


def log_rollout_data(rollout_id, args, samples, rollout_extra_metrics, rollout_time) -> bool:
    """Custom rollout log hook: echo-requeue bookkeeping plus refine metrics."""
    metrics = {}
    try:
        if _cfg(args, "enable_refine", False):
            echo_metrics = requeue_echo_groups(args, samples)
            metrics = compute_refine_metrics(args, samples)
            metrics.update(echo_metrics)
    except Exception as e:
        logger.warning(f"⚠️ Refine bookkeeping failed for rollout {rollout_id}: {e}")

    if metrics:
        if isinstance(rollout_extra_metrics, dict):
            rollout_extra_metrics.update(metrics)
        else:
            # No extra-metrics dict to merge into; emit the refine metrics directly.
            from slime.utils import logging_utils
            from slime.utils.metric_utils import compute_rollout_step

            metrics["rollout/step"] = compute_rollout_step(args, rollout_id)
            logging_utils.log(args, metrics, step_key="rollout/step")
    return False
