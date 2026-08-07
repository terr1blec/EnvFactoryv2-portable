"""Rollout logging hook: self-refine batch-echo bookkeeping.

Wired via ``--custom-rollout-log-function-path``. It runs in the RolloutManager process after
every rollout step, when both the conversation messages (``save_messages: true``) and the
rewards are known -- which is exactly what the self-refine bookkeeping needs. With
``enable_refine: true`` it requeues pristine "echo" copies of the just-trained groups (reference
embedded in metadata) into the data-source buffer, so the very next step re-serves them as
refine rollouts. It returns False so slime's default rollout logging still runs.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import os
from typing import Any

from slime.utils.types import Sample

from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_REFINE_RATIO = 0.5
DEFAULT_MAX_REFERENCE_CHARS = 16000

_WARNED_NO_MESSAGES = False
_WARNED_NO_DATA_SOURCE = False


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def group_coin(group_index, ratio: float) -> bool:
    """Deterministic per-group refine/plain coin every sibling agrees on, stable across processes."""
    if group_index is None or ratio <= 0.0:
        return False
    if ratio >= 1.0:
        return True
    digest = hashlib.md5(f"refine-{group_index}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < ratio


def _truncate(text: str, max_length: int) -> str:
    """Middle-truncate text, mirroring the rollout's observation trim."""
    if not text or len(text) <= max_length:
        return text
    half = max_length // 2
    return text[:half] + "...(truncated)..." + text[-half:]


def _strip_reasoning(content: str) -> str:
    """Drop the reasoning block; the reference should carry actions, not deliberation."""
    return content.split("</think>")[-1].strip() if "</think>" in content else content


def sanitize_reference_messages(
    messages: list[dict],
    *,
    max_chars: int = DEFAULT_MAX_REFERENCE_CHARS,
) -> list[dict]:
    """Compress a rollout's turns for use as a reference: no reasoning, capped total size.

    Observations need no per-message trim here: the rollout already truncated them to
    ``max_tool_response_length`` before saving the messages.
    """
    sanitized = []
    remaining = max_chars
    for message in messages:
        role = message.get("role", "")
        content = message.get("content") or ""
        if role == "assistant":
            content = _strip_reasoning(content)
        content = _truncate(content, max(0, remaining))
        remaining -= len(content)
        sanitized.append({"role": role, "content": content})
        if remaining <= 0:
            break
    return sanitized


def _sanitized_reference(args, sample) -> list[dict] | None:
    """Sanitize a completed rollout's turns for use as a refine reference, or None."""
    global _WARNED_NO_MESSAGES
    if sample.status is not Sample.Status.COMPLETED:
        return None
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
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
        "failure_reason",
        "routing_key",
        "start_rollout_id",
        "refine_reference",
        "refine_origin",
    }
)


def make_echo_sample(sample: Sample, reference: list[dict]) -> Sample:
    """A pristine PENDING copy of a served sample, with the reference embedded in metadata.

    The copy must look exactly like a freshly served dataset sample (no response, no reward,
    status PENDING, no session id) or ``generate_and_rm`` would short-circuit it; only the
    ``refine_reference``/``refine_origin`` metadata distinguishes it.
    """
    source = sample.metadata if isinstance(sample.metadata, dict) else {}
    metadata = {k: copy.deepcopy(v) for k, v in source.items() if k not in _ROLLOUT_METADATA_KEYS}
    metadata["refine_reference"] = copy.deepcopy(reference)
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


def build_echo_groups(args, samples) -> list[list[Sample]]:
    """Group the step's flat samples and build echo copies for the fresh (non-echo) groups.

    A group is echoed when the per-group coin (``refine_ratio``) says refine and at least one
    sibling completed with saved messages. The **lowest-reward** such sibling donates the shared
    reference: it has the most headroom, and copying it is punished by the group baseline
    instead of tolerated -- a near-perfect reference would invite copies whose zero-variance
    group the dynamic-sampling filter drops. Groups where every sibling already scores at or
    above ``refine_saturation_reward`` are skipped (already solved, nothing left to refine).
    Echo-origin groups are never re-echoed, so the plain/refine alternation cannot loop.
    """
    ratio = float(_cfg(args, "refine_ratio", DEFAULT_REFINE_RATIO))
    saturation = _cfg(args, "refine_saturation_reward", None)
    groups: dict[Any, list[Sample]] = {}
    for sample in samples:
        groups.setdefault(sample.group_index, []).append(sample)

    echo_groups = []
    for group_index, group in groups.items():
        if any(
            isinstance(s.metadata, dict) and s.metadata.get("refine_origin") == "echo" for s in group
        ):
            continue
        if not group_coin(group_index, ratio):
            continue
        rewards = [float(s.get_reward_value(args) or 0.0) for s in group]
        if saturation is not None and min(rewards) >= float(saturation):
            continue
        reference = None
        for _, sample in sorted(zip(rewards, group), key=lambda pair: pair[0]):
            reference = _sanitized_reference(args, sample)
            if reference is not None:
                break
        if reference is None:
            continue
        echo_groups.append([make_echo_sample(s, reference) for s in group])
    return echo_groups


def requeue_echo_groups(args, samples) -> None:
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
        return
    echo_groups = build_echo_groups(args, samples)
    if echo_groups:
        data_source.add_samples(echo_groups)


def log_rollout_data(rollout_id, args, samples, rollout_extra_metrics, rollout_time) -> bool:
    """Custom rollout log hook: requeue the just-trained groups as refine echoes."""
    try:
        if _cfg(args, "enable_refine", False):
            requeue_echo_groups(args, samples)
    except Exception as e:
        logger.warning(f"⚠️ Refine bookkeeping failed for rollout {rollout_id}: {e}")
    return False
