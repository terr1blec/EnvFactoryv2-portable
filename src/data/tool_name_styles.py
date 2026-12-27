"""Deterministic SFT tool-name style diversity and validation.

Re-renders direct-protocol SFT tool menus and trajectories into diverse naming
conventions (snake_lower, kebab_server, bare_unique, camel_server, mixed_menu)
while keeping tool schemas, tool calls, history, and text mentions strictly
synchronized and verifiable without executing tools.
"""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import random
import re
from typing import Any, Iterable

from src.utils.qwen_tool_serialization import serialize_tool_call

TOOL_NAME_STYLE_POLICIES = ("fixed", "diverse_v1")
CORE_TOOL_NAME_STYLES = ("snake_lower", "kebab_server", "bare_unique", "camel_server")
TOOL_NAME_STYLES = (*CORE_TOOL_NAME_STYLES, "mixed_menu")
TOOL_NAME_STYLE_GRANULARITIES = ("row", "phase")

DEFAULT_DIVERSE_STYLE_WEIGHTS: dict[str, float] = {
    "snake_lower": 0.40,
    "kebab_server": 0.15,
    "bare_unique": 0.15,
    "camel_server": 0.15,
    "mixed_menu": 0.15,
}

VALID_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
RESERVED_CONTROL_TOOL_NAMES = frozenset({
    "final", "answer", "stop", "reply",
    "final_answer", "final_response", "generate_stop",
    "done", "finish", "terminate",
})

_CAMEL_WORD_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")
_PASCAL_SERVER_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")


def _split_server_words(server: str) -> list[str]:
    """Split a PascalCase, acronym, snake_case, or kebab-case server name into words."""
    tokens = [tok for tok in re.split(r"[^A-Za-z0-9]+", server) if tok]
    words: list[str] = []
    for tok in tokens:
        parts = _CAMEL_WORD_RE.findall(tok)
        words.extend(parts or [tok])
    return words or [server]


def _kebab_server_prefix(server: str) -> str:
    return "-".join(word.lower() for word in _split_server_words(server))


def _pascal_server_prefix(server: str) -> str:
    if _PASCAL_SERVER_RE.fullmatch(server):
        return server
    return "".join(word[:1].upper() + word[1:].lower() for word in _split_server_words(server))


def resolve_tool_parts(full_name: str, servers: Iterable[str] = ()) -> tuple[str, str]:
    """Resolve a canonical ``<server_lower>_<method>`` tool name into ``(server, method)``."""
    candidates = sorted(
        {s for s in servers if isinstance(s, str) and s},
        key=len,
        reverse=True,
    )
    lower_name = full_name.lower()
    for server in candidates:
        prefix = f"{server.lower()}_"
        if lower_name.startswith(prefix) and len(full_name) > len(prefix):
            return server, full_name[len(prefix):]
    prefix, sep, rest = full_name.partition("_")
    if sep and prefix and rest:
        return prefix, rest
    return "", full_name


def parse_tool_name_style_weights(raw: dict[str, float] | str | None) -> dict[str, float]:
    """Parse and normalize style weights from a dict, JSON string, or ``k=v,...`` string."""
    if raw is None:
        return dict(DEFAULT_DIVERSE_STYLE_WEIGHTS)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError("tool_name_style_weights must not be empty")
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                raise ValueError(f"Invalid JSON for tool_name_style_weights: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("tool_name_style_weights JSON must be an object")
        else:
            parsed = {}
            for item in text.split(","):
                item = item.strip()
                if not item:
                    continue
                if "=" not in item:
                    raise ValueError(f"Expected style=weight entry, got {item!r}")
                key, value = item.split("=", 1)
                key = key.strip()
                if key in parsed:
                    raise ValueError(f"Duplicate style weight for {key!r}")
                try:
                    parsed[key] = float(value.strip())
                except ValueError as exc:
                    raise ValueError(f"Invalid numeric weight for {key!r}: {value!r}") from exc
    elif isinstance(raw, dict):
        parsed = dict(raw)
    else:
        raise ValueError("tool_name_style_weights must be a mapping, string, or None")

    unknown = set(parsed) - set(TOOL_NAME_STYLES)
    if unknown:
        raise ValueError("Unknown tool name style(s): " + ", ".join(sorted(unknown)))
    weights: dict[str, float] = {}
    for style in TOOL_NAME_STYLES:
        value = parsed.get(style, 0.0)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Weight for style {style!r} must be a finite nonnegative number")
        weights[style] = float(value)
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("tool_name_style_weights must have a positive total")
    return {style: weights[style] / total for style in TOOL_NAME_STYLES}


@dataclass(frozen=True)
class ToolNameStyleConfig:
    policy: str = "fixed"
    weights: dict[str, float] | None = None
    granularity: str = "row"
    seed: int = 42

    @property
    def enabled(self) -> bool:
        return self.policy != "fixed"

    def effective_weights(self) -> dict[str, float]:
        if self.policy == "fixed":
            return {style: (1.0 if style == "snake_lower" else 0.0) for style in TOOL_NAME_STYLES}
        return dict(self.weights or DEFAULT_DIVERSE_STYLE_WEIGHTS)

    def to_options(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "tool_name_style_policy": self.policy,
            "tool_name_style_granularity": self.granularity,
            "tool_name_style_seed": self.seed,
        }
        if self.weights is not None:
            opts["tool_name_style_weights"] = dict(self.weights)
        return opts

    def policy_metadata(self) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "weights": self.effective_weights(),
            "granularity": self.granularity,
            "seed": self.seed,
        }


def parse_tool_name_style_config(
    options: dict | None,
    *,
    default_seed: int = 42,
) -> ToolNameStyleConfig:
    opts = options or {}
    policy = opts.get("tool_name_style_policy", "fixed")
    if policy not in TOOL_NAME_STYLE_POLICIES:
        raise ValueError(f"Unknown tool_name_style_policy: {policy!r}")
    granularity = opts.get("tool_name_style_granularity", "row")
    if granularity not in TOOL_NAME_STYLE_GRANULARITIES:
        raise ValueError(f"Unknown tool_name_style_granularity: {granularity!r}")
    seed = opts.get("tool_name_style_seed")
    if seed is None:
        seed = default_seed
    if type(seed) is not int:
        raise ValueError("tool_name_style_seed must be an integer")
    raw_weights = opts.get("tool_name_style_weights")
    if policy == "fixed":
        if raw_weights is not None:
            raise ValueError("tool_name_style_weights requires tool_name_style_policy='diverse_v1'")
        return ToolNameStyleConfig(policy=policy, weights=None, granularity=granularity, seed=seed)
    weights = parse_tool_name_style_weights(raw_weights)
    return ToolNameStyleConfig(policy=policy, weights=weights, granularity=granularity, seed=seed)


def _hash_unit_float(*parts: object) -> float:
    payload = "|".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    value = int.from_bytes(digest[:8], "big")
    return value / float(1 << 64)


def _seeded_rng(*parts: object) -> random.Random:
    payload = "|".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def choose_style(config: ToolNameStyleConfig, *, key: str) -> str:
    """Deterministically sample one style from ``config`` using SHA-256."""
    if not config.enabled:
        return "snake_lower"
    weights = config.effective_weights()
    draw = _hash_unit_float("tool_name_style_v1", config.seed, key)
    cumulative = 0.0
    chosen = TOOL_NAME_STYLES[-1]
    for style in TOOL_NAME_STYLES:
        weight = weights[style]
        if weight <= 0:
            continue
        cumulative += weight
        chosen = style
        if draw < cumulative:
            return style
    return chosen


@dataclass(frozen=True)
class ToolNameStylePlan:
    policy: str
    style: str
    name_map: dict[str, str]
    tool_styles: dict[str, str]
    tool_style_counts: dict[str, int]
    total_tools: int
    renamed_tools: int
    bare_fallbacks: int

    def to_metadata(
        self,
        *,
        text_rewrites: int,
        granularity: str,
        seed: int,
        weights: dict[str, float],
    ) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "style": self.style,
            "granularity": granularity,
            "seed": seed,
            "weights": dict(weights),
            "total_tools": self.total_tools,
            "renamed_tools": self.renamed_tools,
            "bare_fallbacks": self.bare_fallbacks,
            "tool_style_counts": dict(self.tool_style_counts),
            "text_rewrites": int(text_rewrites),
            "name_map": dict(self.name_map),
        }


def _render_non_bare(canonical: str, server: str, method: str, style: str) -> str:
    if not server:
        return canonical
    if style == "snake_lower":
        return canonical
    if style == "kebab_server":
        max_len = max(64, len(canonical))
        kebab = f"{_kebab_server_prefix(server)}-{method}"
        if len(kebab) <= max_len and VALID_TOOL_NAME_RE.fullmatch(kebab):
            return kebab
        compact = f"{server.lower()}-{method}"
        if len(compact) <= max_len and VALID_TOOL_NAME_RE.fullmatch(compact):
            return compact
        return canonical
    if style == "camel_server":
        camel = f"{_pascal_server_prefix(server)}_{method}"
        if VALID_TOOL_NAME_RE.fullmatch(camel):
            return camel
        return canonical
    raise ValueError(f"Unexpected non-bare style: {style!r}")


def build_style_plan(
    tool_schemas: list[dict],
    servers: Iterable[str],
    *,
    config: ToolNameStyleConfig,
    key: str,
) -> ToolNameStylePlan:
    """Build a collision-free, case-fold-unique naming plan for one tool menu."""
    canonical_names = [tool["function"]["name"] for tool in tool_schemas]
    validate_tool_name_menu(canonical_names)
    style = choose_style(config, key=key)
    parts = [(name, *resolve_tool_parts(name, servers)) for name in canonical_names]

    if style == "snake_lower" or not canonical_names:
        name_map = {name: name for name in canonical_names}
        tool_styles = {name: "snake_lower" for name in canonical_names}
        return ToolNameStylePlan(
            policy=config.policy,
            style=style,
            name_map=name_map,
            tool_styles=tool_styles,
            tool_style_counts={"snake_lower": len(canonical_names)} if canonical_names else {},
            total_tools=len(canonical_names),
            renamed_tools=0,
            bare_fallbacks=0,
        )

    # Determine per-tool target style.
    target_styles: dict[str, str] = {}
    if style == "mixed_menu":
        rng = _seeded_rng("mixed_menu_v1", config.seed, key)
        unique_servers = list(dict.fromkeys(server for _, server, _ in parts if server))
        per_server = len(unique_servers) >= 2 and rng.random() < 0.5
        if per_server:
            server_style = {srv: rng.choice(CORE_TOOL_NAME_STYLES) for srv in unique_servers}
            if len(set(server_style.values())) < 2:
                pick = unique_servers[-1]
                alts = [s for s in CORE_TOOL_NAME_STYLES if s != server_style[pick]]
                server_style[pick] = rng.choice(alts)
            for name, server, _ in parts:
                target_styles[name] = server_style.get(server, "snake_lower")
        else:
            for name, server, _ in parts:
                target_styles[name] = rng.choice(CORE_TOOL_NAME_STYLES) if server else "snake_lower"
            namespaced = [name for name, server, _ in parts if server]
            if len(namespaced) >= 2 and len({target_styles[n] for n in namespaced}) < 2:
                pick = namespaced[-1]
                alts = [s for s in CORE_TOOL_NAME_STYLES if s != target_styles[pick]]
                target_styles[pick] = rng.choice(alts)
    else:
        for name, _, _ in parts:
            target_styles[name] = style

    method_counts = Counter(method.lower() for _, _, method in parts)
    canonical_lower_set = {name.lower() for name in canonical_names}

    # Two-pass collision-safe rendering: reserve every tool's canonical lowercase name
    # against other tools so fallback to canonical can never fail.
    name_map: dict[str, str] = {}
    effective_styles: dict[str, str] = {}
    used_lower: set[str] = set()
    bare_fallbacks = 0

    def _can_use(candidate: str, own_canonical: str) -> bool:
        low = candidate.lower()
        if not candidate or not VALID_TOOL_NAME_RE.fullmatch(candidate):
            return False
        if low in used_lower:
            return False
        if low != own_canonical.lower() and low in canonical_lower_set:
            return False
        return True

    # Pass 1: non-bare tools.
    for canonical, server, method in parts:
        target = target_styles[canonical]
        if target == "bare_unique":
            continue
        candidate = _render_non_bare(canonical, server, method, target)
        if _can_use(candidate, canonical):
            name_map[canonical] = candidate
            effective_styles[canonical] = target if (server and (candidate != canonical or target == "snake_lower")) else "snake_lower"
            used_lower.add(candidate.lower())
        else:
            name_map[canonical] = canonical
            effective_styles[canonical] = "snake_lower"
            used_lower.add(canonical.lower())

    # Pass 2: bare_unique tools (with collision & control-word fallback).
    for canonical, server, method in parts:
        target = target_styles[canonical]
        if target != "bare_unique":
            continue
        if not server:
            name_map[canonical] = canonical
            effective_styles[canonical] = "bare_unique"
            used_lower.add(canonical.lower())
            continue
        low_method = method.lower()
        can_bare = (
            method_counts[low_method] == 1
            and low_method not in RESERVED_CONTROL_TOOL_NAMES
            and _can_use(method, canonical)
        )
        if can_bare:
            name_map[canonical] = method
            effective_styles[canonical] = "bare_unique"
            used_lower.add(low_method)
        else:
            bare_fallbacks += 1
            name_map[canonical] = canonical
            effective_styles[canonical] = "snake_lower"
            used_lower.add(canonical.lower())

    # Guarantee mixed_menu actually exposes >=2 distinct effective styles when >=2 namespaced tools exist.
    if style == "mixed_menu":
        namespaced = [(c, s, m) for c, s, m in parts if s]
        if len(namespaced) >= 2 and len(set(effective_styles.values())) < 2:
            sole = next(iter(effective_styles.values()))
            fallback_style = "camel_server" if sole == "kebab_server" else "kebab_server"
            for canonical, server, method in reversed(namespaced):
                candidate = _render_non_bare(canonical, server, method, fallback_style)
                old_low = name_map[canonical].lower()
                used_lower.discard(old_low)
                if candidate != canonical and _can_use(candidate, canonical):
                    name_map[canonical] = candidate
                    effective_styles[canonical] = fallback_style
                    used_lower.add(candidate.lower())
                    break
                used_lower.add(old_low)

    rendered = [name_map[name] for name in canonical_names]
    validate_tool_name_menu(rendered)
    renamed_tools = sum(1 for old, new in name_map.items() if old != new)
    counts = dict(sorted(Counter(effective_styles.values()).items()))
    return ToolNameStylePlan(
        policy=config.policy,
        style=style,
        name_map=name_map,
        tool_styles=effective_styles,
        tool_style_counts=counts,
        total_tools=len(canonical_names),
        renamed_tools=renamed_tools,
        bare_fallbacks=bare_fallbacks,
    )


def _compile_mention_pattern(name_map: dict[str, str]) -> tuple[re.Pattern | None, dict[str, str]]:
    changed = {old: new for old, new in name_map.items() if old != new}
    if not changed:
        return None, {}
    ordered = sorted(changed, key=len, reverse=True)
    joined = "|".join(re.escape(name) for name in ordered)
    return re.compile(rf"(?<![A-Za-z0-9_-])(?:{joined})(?![A-Za-z0-9_-])"), changed


def _rewrite_value(value: Any, pattern: re.Pattern | None, changed: dict[str, str]) -> tuple[Any, int]:
    if pattern is None:
        return value, 0
    if isinstance(value, str):
        return pattern.subn(lambda match: changed[match.group(0)], value)
    if isinstance(value, list):
        total = 0
        out = []
        for item in value:
            new_item, count = _rewrite_value(item, pattern, changed)
            total += count
            out.append(new_item)
        return out, total
    if isinstance(value, dict):
        total = 0
        out_dict = {}
        for key, item in value.items():
            new_item, count = _rewrite_value(item, pattern, changed)
            total += count
            out_dict[key] = new_item
        return out_dict, total
    return value, 0


def apply_style_to_tool_schemas(tool_schemas: list[dict], name_map: dict[str, str]) -> list[dict]:
    """Return a deep-copied tool menu with synchronized renamed identifiers."""
    pattern, changed = _compile_mention_pattern(name_map)
    styled = []
    for tool in tool_schemas:
        copied = copy.deepcopy(tool)
        if pattern is not None:
            copied, _ = _rewrite_value(copied, pattern, changed)
        fn = copied.get("function")
        if isinstance(fn, dict) and isinstance(fn.get("name"), str):
            fn["name"] = name_map.get(fn["name"], fn["name"])
        styled.append(copied)
    return styled


def apply_style_to_trajectory(
    trajectory: list[dict],
    name_map: dict[str, str],
) -> tuple[list[dict], int]:
    """Return a styled copy of a raw attempt trajectory and total text mention rewrites."""
    pattern, changed = _compile_mention_pattern(name_map)
    if not changed:
        return trajectory, 0
    styled = []
    rewrites = 0
    for step in trajectory:
        new_step = dict(step)
        role = new_step.get("role")
        for field in ("content", "reasoning_content"):
            value = new_step.get(field)
            if isinstance(value, str) and value:
                updated, count = pattern.subn(lambda match: changed[match.group(0)], value)
                new_step[field] = updated
                rewrites += count
        if role == "assistant" and isinstance(new_step.get("tools"), list):
            new_calls = []
            for call in new_step["tools"]:
                if isinstance(call, dict):
                    new_call = dict(call)
                    if isinstance(new_call.get("name"), str):
                        new_call["name"] = name_map.get(new_call["name"], new_call["name"])
                    new_calls.append(new_call)
                else:
                    new_calls.append(call)
            new_step["tools"] = new_calls
        elif role == "tool" and isinstance(new_step.get("tools"), list):
            new_responses = []
            for tr in new_step["tools"]:
                if isinstance(tr, dict):
                    new_tr = dict(tr)
                    if isinstance(new_tr.get("name"), str):
                        new_tr["name"] = name_map.get(new_tr["name"], new_tr["name"])
                    if "result" in new_tr:
                        updated, count = _rewrite_value(new_tr["result"], pattern, changed)
                        new_tr["result"] = updated
                        rewrites += count
                    new_responses.append(new_tr)
                else:
                    new_responses.append(tr)
            new_step["tools"] = new_responses
        styled.append(new_step)
    return styled, rewrites


def apply_style_to_swift_messages(
    messages: list[dict],
    name_map: dict[str, str],
) -> tuple[list[dict], int]:
    """Return a styled copy of already-flattened Swift messages (e.g. system/history)."""
    pattern, changed = _compile_mention_pattern(name_map)
    if not changed:
        return [dict(m) for m in messages], 0
    styled = []
    rewrites = 0
    for message in messages:
        new_msg = dict(message)
        role = new_msg.get("role")
        content = new_msg.get("content")
        if role == "tool_call" and isinstance(content, str):
            try:
                call = json.loads(content)
            except ValueError:
                call = None
            if isinstance(call, dict) and isinstance(call.get("name"), str) and isinstance(call.get("arguments"), dict):
                mapped = name_map.get(call["name"], call["name"])
                new_msg["content"] = serialize_tool_call(mapped, call["arguments"])
        elif isinstance(content, str) and content:
            updated, count = pattern.subn(lambda match: changed[match.group(0)], content)
            new_msg["content"] = updated
            rewrites += count
        styled.append(new_msg)
    return styled, rewrites


def validate_tool_name_menu(names: Iterable[str]) -> None:
    """Require nonempty, identifier-safe, case-fold-unique tool names."""
    seen: set[str] = set()
    seen_lower: dict[str, str] = {}
    for name in names:
        if not isinstance(name, str) or not name:
            raise ValueError("SFT tool name must be a nonempty string")
        if not VALID_TOOL_NAME_RE.fullmatch(name):
            raise ValueError(f"SFT tool name contains invalid characters: {name!r}")
        if name in seen:
            raise ValueError(f"Duplicate SFT tool name: {name!r}")
        low = name.lower()
        if low in seen_lower:
            raise ValueError(
                f"Case-fold duplicate SFT tool names: {seen_lower[low]!r} and {name!r}"
            )
        seen.add(name)
        seen_lower[low] = name


def validate_style_metadata(
    style_meta: Any,
    *,
    menu_names: set[str],
    messages: list[dict],
) -> None:
    """Validate ``metadata.sft_tool_name_style`` consistency and zero stale name leaks."""
    if not isinstance(style_meta, dict):
        raise ValueError("sft_tool_name_style metadata must be an object")
    policy = style_meta.get("policy")
    if policy not in TOOL_NAME_STYLE_POLICIES:
        raise ValueError(f"Invalid sft_tool_name_style policy: {policy!r}")
    style = style_meta.get("style")
    if style not in TOOL_NAME_STYLES:
        raise ValueError(f"Invalid sft_tool_name_style style: {style!r}")
    granularity = style_meta.get("granularity")
    if granularity is not None and granularity not in TOOL_NAME_STYLE_GRANULARITIES:
        raise ValueError(f"Invalid sft_tool_name_style granularity: {granularity!r}")
    name_map = style_meta.get("name_map")
    if not isinstance(name_map, dict) or not name_map:
        raise ValueError("sft_tool_name_style requires a nonempty name_map")
    for canonical, rendered in name_map.items():
        if not isinstance(canonical, str) or not canonical or not isinstance(rendered, str) or not rendered:
            raise ValueError("sft_tool_name_style name_map entries must be nonempty strings")
    validate_tool_name_menu(name_map.values())
    if set(name_map.values()) != set(menu_names):
        raise ValueError("sft_tool_name_style name_map values do not match row tools")
    expected_total = len(menu_names)
    expected_renamed = sum(1 for old, new in name_map.items() if old != new)
    if style_meta.get("total_tools") != expected_total:
        raise ValueError("sft_tool_name_style total_tools mismatch")
    if style_meta.get("renamed_tools") != expected_renamed:
        raise ValueError("sft_tool_name_style renamed_tools mismatch")
    if style == "snake_lower" and expected_renamed != 0:
        raise ValueError("snake_lower style must not rename tools")
    tool_style_counts = style_meta.get("tool_style_counts")
    if not isinstance(tool_style_counts, dict) or sum(tool_style_counts.values()) != expected_total:
        raise ValueError("sft_tool_name_style tool_style_counts mismatch")
    if any(k not in CORE_TOOL_NAME_STYLES or type(v) is not int or v < 0 for k, v in tool_style_counts.items()):
        raise ValueError("sft_tool_name_style has invalid tool_style_counts entry")
    if style == "mixed_menu" and expected_total >= 2 and expected_renamed > 0:
        active_styles = [k for k, v in tool_style_counts.items() if v > 0]
        if len(active_styles) < 2:
            raise ValueError("mixed_menu style requires at least two active tool styles")

    # Verify no stale canonical names leaked into supervised assistant text/reasoning.
    stale = [old for old, new in name_map.items() if old != new and old not in menu_names]
    if stale:
        stale_sorted = sorted(stale, key=len, reverse=True)
        stale_pattern = "|".join(re.escape(s) for s in stale_sorted)
        stale_re = re.compile(rf"(?<![A-Za-z0-9_-])(?:{stale_pattern})(?![A-Za-z0-9_-])")
        for idx, message in enumerate(messages, 1):
            if message.get("role") == "assistant" and message.get("loss") is True:
                match = stale_re.search(message.get("content", ""))
                if match is not None:
                    raise ValueError(
                        f"message {idx}: supervised assistant text references stale canonical tool {match.group(0)!r}"
                    )
