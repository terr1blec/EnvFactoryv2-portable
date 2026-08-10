"""Pure-python metrics over a finished QueryGen trajectory.

``dependency_density`` measures how long-horizon a chain actually is: a genuine long-horizon
task keeps consuming what earlier turns produced, while a sequence of independent errands never
looks back. For each committed turn after the first, we harvest the identifier-like tokens that
EARLIER turns added to the environment state (from their rendered state diffs) and check whether
any of them shows up in this turn's gold tool-call arguments. Tokens are filtered toward ids and
values (digits, separators, internal capitals) so ordinary prose words do not count as a
dependency. Works on both the live dataclasses and a saved sample's plain dicts.
"""

import json
import re
from typing import Any, List, Optional, Set

# Identifier-ish candidates: at least 4 chars of id/value alphabet
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_@.:/-]{4,}")

# Calendar dates and timestamps are ambient world-clock data, not identifiers a tool call created
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?.*)?$")

# Pydantic-ish field/class declarations in a rendered config schema
_SCHEMA_FIELD_PATTERN = re.compile(r"^\s*(?:class\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*[(:]", re.MULTILINE)


def schema_field_names(schema: str) -> Set[str]:
    """Field and class names declared in a rendered config schema, lowercased for exclusion.

    These are structural keys that recur in every state diff regardless of what the agent did, so
    counting them as reused identifiers makes any chain look dependent.
    """
    return {name.lower() for name in _SCHEMA_FIELD_PATTERN.findall(schema or "")}


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from either a dataclass instance or a plain dict."""
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _is_candidate(token: str, exclude: Set[str]) -> bool:
    """Whether a token looks like an id or value rather than an ordinary word or structural key."""
    if len(token) < 4:
        return False
    if token.lower() in exclude:
        return False
    if _DATE_PATTERN.match(token):
        return False
    if any(c.isdigit() for c in token) or any(c in "_@.:/-" for c in token):
        return True
    return any(c.isupper() for c in token[1:])


def _added_tokens(state_diff: str, exclude: Set[str]) -> Set[str]:
    """Harvest candidate tokens from the added/updated side of a rendered state diff."""
    tokens: Set[str] = set()
    for line in (state_diff or "").splitlines():
        line = line.strip()
        if line.startswith("+"):
            payload = line.split(":", 1)[-1]
        elif line.startswith("~"):
            payload = line.split("->", 1)[-1]
        else:
            continue
        tokens.update(t for t in _TOKEN_PATTERN.findall(payload) if _is_candidate(t, exclude))
    return tokens


def _tool_call_arguments(trajectory: List[dict]) -> str:
    """Concatenate every tool-call argument payload of an attempt's trajectory."""
    payloads = []
    for step in trajectory or []:
        if _get(step, "role") != "assistant":
            continue
        for call in _get(step, "tools") or []:
            arguments = _get(call, "arguments")
            payloads.append(arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False))
    return "\n".join(payloads)


def _gold_attempt(turn: Any) -> Optional[Any]:
    """The gold attempt of a committed turn, or None when the turn has none."""
    task = _get(turn, "best_task")
    return _get(task, "best_attempt") if task is not None else None


def dependency_density(turns: List[Any], exclude_tokens: Optional[Set[str]] = None) -> float:
    """Fraction of later turns whose gold tool calls reuse an identifier an earlier turn created.

    ``exclude_tokens`` should carry the envs' schema field names (see ``schema_field_names``) so
    structural keys present in every diff do not count as dependencies.
    """
    if len(turns or []) < 2:
        return 0.0

    exclude = exclude_tokens or set()
    earlier: Set[str] = set()
    dependent = 0
    for i, turn in enumerate(turns):
        attempt = _gold_attempt(turn)
        if i > 0 and attempt is not None and earlier:
            arguments = _tool_call_arguments(_get(attempt, "trajectory") or [])
            if any(token in arguments for token in earlier):
                dependent += 1
        if attempt is not None:
            earlier |= _added_tokens(_get(attempt, "state_diff") or "", exclude)

    return dependent / (len(turns) - 1)
