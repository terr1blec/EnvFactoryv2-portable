"""Structured, key-preserving compaction and cross-candidate read-only dossier for ProposeAgent."""
from __future__ import annotations

import json
import re
from typing import Any

from src.utils.hashing import sha256_json
from src.utils.tool_result import is_tool_error

_KEEP_KEY_EXACT = frozenset({
    "id", "key", "code", "name", "title", "type", "kind", "status", "state", "stage",
    "version", "previous_version", "revision", "is_current", "active", "enabled",
    "date", "created_at", "updated_at", "scheduled_at", "effective_at", "due_date",
    "amount", "total", "total_amount", "subtotal", "price", "unit_price", "quantity",
    "count", "weight", "pounds", "estimated_pounds", "currency", "zone", "window",
    "email", "phone", "ok", "success", "error", "reason", "decision", "outcome",
})

_KEEP_KEY_PATTERN = re.compile(
    r"(^|_)(id|ids|code|codes|number|version|revision|status|state|stage|date|time|window|"
    r"amount|cents|price|cost|qty|quantity|count|pounds|weight|total|name|email|phone|"
    r"type|kind|zone|site|store|donor|vendor|customer|account|order|offer|transport|batch|"
    r"source|target|ref|active|enabled|allowed|blocked|verified|approved|paid|current)$",
    re.IGNORECASE,
)


def _is_key_field(name: str) -> bool:
    if name in _KEEP_KEY_EXACT:
        return True
    if name.startswith(("is_", "has_", "can_")):
        return True
    return bool(_KEEP_KEY_PATTERN.search(name))


def _compact_scalar(value: Any, *, max_str: int = 120) -> Any:
    if isinstance(value, str):
        if len(value) <= max_str:
            return value
        return value[:max_str] + f"...({len(value)} chars)"
    if isinstance(value, list):
        if len(value) <= 6 and all(not isinstance(x, (dict, list)) for x in value):
            return [_compact_scalar(x, max_str=60) for x in value]
        return [_compact_scalar(x, max_str=60) for x in value[:4]] + [f"...(+{len(value) - 4} items)"]
    if isinstance(value, dict):
        kept = {
            k: _compact_scalar(v, max_str=80)
            for k, v in value.items()
            if _is_key_field(str(k))
        }
        return kept if kept else {k: _compact_scalar(v, max_str=60) for k, v in list(value.items())[:5]}
    return value


def _compact_record_row(row: dict, *, depth: int = 0) -> dict:
    kept = {}
    omitted = 0
    for k, v in row.items():
        if isinstance(v, dict) and depth < 2:
            nested = _compact_record_row(v, depth=depth + 1)
            if nested:
                kept[k] = nested
            else:
                omitted += 1
        elif _is_key_field(str(k)):
            kept[k] = _compact_scalar(v)
        else:
            omitted += 1
    if not kept:
        omitted = max(0, len(row) - 6)
        for k, v in list(row.items())[:6]:
            kept[k] = _compact_record_row(v, depth=depth + 1) if isinstance(v, dict) and depth < 2 else _compact_scalar(v)
    if omitted > 0:
        kept["_omitted_fields"] = omitted
    return kept


def _compact_value(value: Any, *, max_rows: int = 20) -> Any:
    if isinstance(value, list):
        if not value:
            return []
        if all(isinstance(item, dict) for item in value):
            rows = [_compact_record_row(item) for item in value[:max_rows]]
            out: dict[str, Any] = {"_row_count": len(value), "rows": rows}
            if len(value) > max_rows:
                out["_omitted_rows"] = len(value) - max_rows
            return out
        return _compact_scalar(value)
    if isinstance(value, dict):
        # Dict keyed by record IDs -> dict records
        if value and len(value) > 2 and all(isinstance(v, dict) for v in value.values()):
            items = list(value.items())
            rows = [{"_key": k, **_compact_record_row(v)} for k, v in items[:max_rows]]
            out = {"_row_count": len(items), "rows": rows}
            if len(items) > max_rows:
                out["_omitted_rows"] = len(items) - max_rows
            return out
        compacted = {}
        for k, v in value.items():
            if isinstance(v, (list, dict)):
                compacted[k] = _compact_value(v, max_rows=max_rows)
            else:
                compacted[k] = _compact_scalar(v)
        return compacted
    return _compact_scalar(value)


def compact_tool_payload(raw_text: str, *, max_chars: int = 1200, max_rows: int = 20) -> str:
    """Compact a large tool output while preserving counts, record IDs, statuses, versions, and key numbers."""
    if not isinstance(raw_text, str) or len(raw_text) <= max_chars:
        return raw_text
    if '"_compacted":true' in raw_text or '"_compacted": true' in raw_text:
        return raw_text
    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError):
        half = max(200, (max_chars - 80) // 2)
        return (
            raw_text[:half]
            + f"\n... [compacted {len(raw_text) - 2 * half} chars; re-read specific record if full text needed] ...\n"
            + raw_text[-half:]
        )

    hint = ("Host history summary (not a tool limit): the live tool returned the full payload; "
            "re-call the read/getter tool if you need omitted fields or sections.")
    for rows_limit in (max_rows, 10, 5):
        body = _compact_value(parsed, max_rows=rows_limit)
        envelope = {
            "_compacted": True,
            "_original_chars": len(raw_text),
            "_hint": hint,
            "summary": body,
        }
        rendered = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
        if len(rendered) <= max_chars:
            return rendered

    del envelope["summary"]
    envelope["truncated_preview"] = ""

    def encode():
        return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))

    if isinstance(parsed, dict):
        keys = envelope["_top_level_keys"] = list(parsed)[:30]
        while keys and len(encode()) > max_chars:
            keys.pop()
    preview_budget = max_chars - len(encode())
    if preview_budget < 0:
        # Too small for the explanatory envelope: keep a valid summary marker when possible.
        marker = '{"_compacted":true}'
        return marker if len(marker) <= max_chars else "{}" if max_chars >= 2 else "0"
    preview = json.dumps(body, ensure_ascii=False, separators=(",", ":"))[:preview_budget]
    # Quotes and backslashes in the preview expand when serialized again.
    envelope["truncated_preview"] = preview
    excess = len(encode()) - max_chars
    if excess > 0:
        envelope["truncated_preview"] = preview[:-excess]
    return encode()


class ReadOnlyWorldDossier:
    """Per-opening-state cache of verified read-only tool observations shared across candidates."""

    def __init__(self, state_sha256: str):
        self.state_sha256 = state_sha256
        self.entries: dict[tuple[str, str], dict[str, str]] = {}

    @staticmethod
    def _canonical_args(arguments: Any) -> str:
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                return arguments.strip()
        try:
            return json.dumps(arguments if arguments is not None else {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        except TypeError:
            return str(arguments)

    def record_if_readonly(self, tool_name: str, arguments: Any, result_text: str, *, state_changed: bool) -> bool:
        if state_changed or not tool_name or not isinstance(result_text, str):
            return False
        if is_tool_error(result_text):
            return False
        canon = self._canonical_args(arguments)
        key = (tool_name, canon)
        self.entries[key] = {
            "tool": tool_name,
            "arguments": canon,
            "result": compact_tool_payload(result_text, max_chars=2400, max_rows=20),
        }
        return True

    def render_for_prompt(self, *, max_chars: int = 10000) -> str:
        if not self.entries:
            return ""
        header = (
            "\n# Verified Opening-State Read-Only Dossier\n"
            "Earlier exploration on this exact opening world already observed these read-only tool results. "
            "Reuse these facts during exploration without repeating identical list/get reads unless you need a field omitted from a compacted summary.\n"
            "IMPORTANT RULES FOR USING THIS DOSSIER:\n"
            "1. You MUST still make at least one live exploratory public tool call before returning <proposal> (especially to test your writes).\n"
            "2. A solver will NOT see this dossier: inside your final `tool_calls` plan, NEVER use record IDs from this dossier as bare literals — always include the `list`/`get` calls that return them and reference them with `$from`.\n"
            "3. Summaries marked _compacted are HOST PROMPT ABBREVIATIONS only — live tools return the complete untruncated payload; NEVER reject a Design as inaccessible_evidence solely from a compacted dossier summary without making a live read.\n"
        )
        lines = []
        budget = max_chars - len(header)
        for entry in self.entries.values():
            line = f"- {entry['tool']}({entry['arguments']}) -> {entry['result']}"
            if len(line) + 1 > budget:
                break
            lines.append(line)
            budget -= len(line) + 1
        if not lines:
            return ""
        return header + "\n".join(lines) + "\n"


def get_turn_readonly_dossier(turn, init_state: dict) -> ReadOnlyWorldDossier:
    """Return or initialize a ReadOnlyWorldDossier bound to `turn` and exact `init_state` hash."""
    digest = sha256_json(init_state)
    existing = getattr(turn, "_readonly_dossier", None)
    if isinstance(existing, ReadOnlyWorldDossier) and existing.state_sha256 == digest:
        return existing
    dossier = ReadOnlyWorldDossier(digest)
    setattr(turn, "_readonly_dossier", dossier)
    return dossier


async def compact_session_tool_outputs(
    session,
    *,
    keep_recent_outputs: int = 4,
    min_chars: int = 1200,
    trigger_total_chars: int = 0,
) -> int:
    """Compact older verbose tool outputs in the model's session without altering the raw replay trajectory."""
    items = await session.get_items()
    if trigger_total_chars > 0 and sum(
        len(json.dumps(item, ensure_ascii=False, default=str)) for item in items
    ) < trigger_total_chars:
        return 0
    output_indices = [
        idx for idx, item in enumerate(items)
        if isinstance(item, dict) and (
            item.get("type") == "function_call_output"
            or item.get("role") == "tool"
        )
    ]
    if len(output_indices) <= keep_recent_outputs:
        return 0
    older_indices = output_indices[: len(output_indices) - keep_recent_outputs]
    compacted_count = 0
    for idx in older_indices:
        item = items[idx]
        field = "output" if "output" in item else ("content" if "content" in item else None)
        if field is None:
            continue
        raw = item.get(field)
        if not isinstance(raw, str) or len(raw) <= min_chars:
            continue
        if '"_compacted":true' in raw or '"_compacted": true' in raw:
            continue
        shrunk = compact_tool_payload(raw, max_chars=min_chars)
        if len(shrunk) < len(raw):
            item[field] = shrunk
            compacted_count += 1
    if compacted_count:
        await session.clear_session()
        await session.add_items(items)
    return compacted_count
