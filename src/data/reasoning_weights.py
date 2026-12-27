"""DRAW (Dynamic ReAsoning Weight) reasoning-only loss scaling policies.

Pure validation/math helpers plus a tokenizer-backed token counter. The SFT
exporter writes one float ``loss_scale`` per supervised reasoning message;
MS-Swift 4.6.2 turns that natively into per-token loss weights and keeps the
normalisation denominator driven by labels != -100 (no trainer changes).
"""
from __future__ import annotations

import functools
import math
import re
from dataclasses import dataclass
from pathlib import Path

from src.data.sft_messages import THINK_CLOSE, THINK_OPEN

REASONING_WEIGHT_POLICIES = ("constant", "dynamic_cap_v2")
REASONING_TOKEN_BASES = ("auto", "hf-content")

# Deliberately conservative high-confidence eval-gaming vocabulary + doubt cues.
_GRADER_RE = re.compile(
    r"\b(?:grader|grading|rubric|benchmark|hidden tests?|hidden evals?|"
    r"evaluation criteria|scenario designer|task author|test harness)\b",
    re.IGNORECASE,
)
_DOUBT_RE = re.compile(r"\b(?:wait|actually|hmm+|reconsider)\b", re.IGNORECASE)


def _finite_number(value, name, *, minimum=None, maximum=None, strictly_positive=False):
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f"{name} must be a finite number")
    value = float(value)
    if strictly_positive and value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return value


@dataclass(frozen=True)
class ReasoningWeightConfig:
    policy: str = "constant"
    weight: float = 1.0
    t0: float = 400.0
    alpha: float = 1.0
    final_scale: float = 0.4
    poison_scale: float = 0.1
    cluster_factor: float = 1.0
    tokenizer: str | None = None
    token_basis: str = "auto"

    def policy_metadata(self) -> dict:
        return {
            "policy": self.policy,
            "config": {
                # ``w0`` is the symbol used by the DRAW formula. Keep the
                # historical ``weight`` key while producers migrate.
                "w0": self.weight,
                "weight": self.weight,
                "t0": self.t0,
                "alpha": self.alpha,
                "final_scale": self.final_scale,
                "poison_scale": self.poison_scale,
                "cluster_factor": self.cluster_factor,
            },
            "tokenizer": self.tokenizer,
            "token_basis": self.token_basis,
        }


def parse_reasoning_weight_config(options: dict | None) -> ReasoningWeightConfig:
    opts = options or {}
    policy = opts.get("reasoning_weight_policy", "constant")
    if policy not in REASONING_WEIGHT_POLICIES:
        raise ValueError(f"Unknown reasoning_weight_policy: {policy!r}")
    weight = opts.get("reasoning_loss_weight", 1.0)
    try:
        valid_weight = type(weight) in (int, float) and math.isfinite(weight) and weight >= 0
    except OverflowError:
        valid_weight = False
    if not valid_weight:
        raise ValueError("reasoning_loss_weight must be finite, nonnegative, and numeric")
    weight = float(weight)
    t0 = _finite_number(opts.get("reasoning_t0", 400.0), "reasoning_t0", strictly_positive=True)
    alpha = _finite_number(opts.get("reasoning_alpha", 1.0), "reasoning_alpha", minimum=1.0)
    final_scale = _finite_number(opts.get("reasoning_final_scale", 0.4), "reasoning_final_scale",
                                 minimum=0.0, maximum=1.0)
    poison_scale = _finite_number(opts.get("reasoning_poison_scale", 0.1), "reasoning_poison_scale",
                                  minimum=0.0, maximum=1.0)
    cluster_factor = _finite_number(opts.get("reasoning_cluster_factor", 1.0), "reasoning_cluster_factor",
                                    minimum=0.0, maximum=1.0)
    token_basis = opts.get("reasoning_token_basis", "auto")
    if token_basis not in REASONING_TOKEN_BASES:
        raise ValueError(f"Unknown reasoning_token_basis: {token_basis!r}")
    tokenizer = opts.get("reasoning_tokenizer")
    if tokenizer is not None and (not isinstance(tokenizer, str) or not tokenizer.strip()):
        raise ValueError("reasoning_tokenizer must be a nonempty path/name or None")
    if policy == "dynamic_cap_v2":
        if weight <= 0:
            raise ValueError("dynamic_cap_v2 requires reasoning_loss_weight > 0")
        if not tokenizer:
            raise ValueError("dynamic_cap_v2 requires reasoning_tokenizer (a local Qwen3.5 tokenizer path)")
    if token_basis == "auto":
        token_basis = "hf-content"
    return ReasoningWeightConfig(
        policy=policy, weight=weight, t0=t0, alpha=alpha, final_scale=final_scale,
        poison_scale=poison_scale, cluster_factor=cluster_factor, tokenizer=tokenizer, token_basis=token_basis,
    )


def is_grader_aware(text: str) -> bool:
    """High-confidence eval-gaming detector used for the m_poison multiplier.

    One ordinary mention (e.g. a legitimate rubric reference) is not enough:
    require >=2 high-confidence hits, or >=1 hit plus doubt density > 2 per 1k chars.
    """
    if not isinstance(text, str):
        raise TypeError("reasoning text must be a string")
    hits = len(_GRADER_RE.findall(text))
    if hits >= 2:
        return True
    if hits == 0:
        return False
    doubt_density = len(_DOUBT_RE.findall(text)) / max(len(text) / 1000.0, 1.0)
    return doubt_density > 2.0


def compute_reasoning_loss_scale_v2(
    *,
    tokens: int,
    text: str,
    is_post_error: bool = False,
    is_final_think: bool = False,
    w0: float = 1.0,
    t0: float = 400.0,
    alpha: float = 1.0,
    final_scale: float = 0.4,
    poison_scale: float = 0.1,
    cluster_factor: float = 1.0,
) -> float:
    """Return the DRAW v2 per-block reasoning loss scale.

    u_i = w0 * min(1, (t0 / T_i) ** alpha) * m_role * m_poison * cluster_factor
    w_i = min(w0, max(0, u_i))

    With alpha == 1 and T_i > t0, the weighted token budget is strictly capped:
    w_i * T_i == w0 * m_role * m_poison * cluster_factor * t0 (requires floor 0).
    """
    if type(tokens) is not int or tokens < 0:
        raise ValueError("tokens must be a nonnegative integer")
    if type(is_post_error) is not bool or type(is_final_think) is not bool:
        raise ValueError("is_post_error and is_final_think must be booleans")
    if type(w0) not in (int, float) or not math.isfinite(w0) or w0 <= 0:
        raise ValueError("w0 must be a finite number greater than zero")
    if type(t0) not in (int, float) or not math.isfinite(t0) or t0 <= 0:
        raise ValueError("t0 must be a finite number greater than zero")
    if type(alpha) not in (int, float) or not math.isfinite(alpha) or alpha < 1:
        raise ValueError("alpha must be a finite number >= 1")
    for name, value in (("final_scale", final_scale), ("poison_scale", poison_scale),
                        ("cluster_factor", cluster_factor)):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a finite number in [0, 1]")
    if tokens == 0:
        return 0.0
    ratio = 1.0 if tokens <= t0 else min(1.0, (float(t0) / tokens) ** float(alpha))
    role_multiplier = 1.0
    if is_final_think and not is_post_error and tokens > t0:
        role_multiplier = float(final_scale)
    poison_multiplier = float(poison_scale) if is_grader_aware(text) else 1.0
    value = float(w0) * ratio * role_multiplier * poison_multiplier * float(cluster_factor)
    return float(min(float(w0), max(0.0, value)))


def _render_reasoning_content(text: str) -> str:
    return THINK_OPEN + "\n" + text + "\n" + THINK_CLOSE + "\n"


class ReasoningTokenCounter:
    """Count tokens of one rendered reasoning message (think markers included).

    token_basis=hf-content uses the Qwen tokenizer on the rendered reasoning
    message content without full chat-template boundary tokens; metadata records
    this basis. A strict Swift-template label-span counter can be swapped in
    later without changing the weighting math.
    """

    def __init__(self, tokenizer_path: str, *, basis: str = "auto"):
        if basis not in REASONING_TOKEN_BASES:
            raise ValueError(f"Unknown reasoning_token_basis: {basis!r}")
        if basis == "auto":
            basis = "hf-content"
        if basis != "hf-content":
            raise ValueError(f"Unsupported reasoning_token_basis: {basis!r}")
        try:
            from transformers import AutoTokenizer
        except ImportError as exc:
            raise RuntimeError("dynamic reasoning weights require the transformers package") from exc
        local = Path(tokenizer_path).expanduser().resolve()
        if not local.is_dir():
            raise ValueError(f"reasoning_tokenizer must be an existing local directory: {local}")
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(local), trust_remote_code=False, local_files_only=True,
        )
        self.tokenizer_path = str(local)
        self.basis = basis

    def count(self, text: str) -> int:
        if not isinstance(text, str):
            raise TypeError("reasoning text must be a string")
        encoded = self.tokenizer.encode(_render_reasoning_content(text), add_special_tokens=False)
        return len(encoded)


@functools.lru_cache(maxsize=4)
def _cached_token_counter(tokenizer_path: str, basis: str) -> ReasoningTokenCounter:
    return ReasoningTokenCounter(tokenizer_path, basis=basis)


def get_reasoning_token_counter(tokenizer_path: str, basis: str = "auto") -> ReasoningTokenCounter:
    if not isinstance(tokenizer_path, str) or not tokenizer_path:
        raise ValueError("tokenizer_path must be nonempty")
    return _cached_token_counter(tokenizer_path, basis)
