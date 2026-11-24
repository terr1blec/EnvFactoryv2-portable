"""Compact publication evidence. Live replay objects never pass through this boundary."""
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from pathlib import Path

from src.utils.hashing import sha256_json, sha256_text

HISTORY_VERSION = 1
MAX_HISTORY_BYTES = 96 * 1024
MAX_DIAGNOSTIC_BYTES = 64 * 1024
MAX_EVENT_BYTES = 8 * 1024
REDACTED = "[REDACTED]"
TRUNCATED = "[TRUNCATED]"
_SENSITIVE = re.compile(r"^(?:(?:[a-z0-9]+[_-]?)?(?:password|passwd|secret|token)|(?:[a-z0-9]+[_-])?api[_-]?key|authorization|credentials?|cookie|private[_-]?key)$", re.I)
_BEARER = re.compile(r"(?i)\bBearer\s+([A-Za-z0-9._~+/=-]+)")
_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key|authorization|credential|cookie)\b[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}]+)"
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def sanitize(value):
    """Find secrets before shortening anything, including JSON-encoded arguments and echoes."""
    secrets = set()

    def collect(node):
        if isinstance(node, dict):
            for key, child in node.items():
                if _SENSITIVE.search(str(key)):
                    def leaves(item):
                        if isinstance(item, dict):
                            for v in item.values():
                                leaves(v)
                        elif isinstance(item, (list, tuple)):
                            for v in item:
                                leaves(v)
                        elif item is not None and str(item):
                            secrets.add(str(item))
                    leaves(child)
                collect(child)
        elif isinstance(node, (list, tuple)):
            for child in node:
                collect(child)
        elif isinstance(node, str):
            try:
                decoded = json.loads(node)
            except (ValueError, TypeError):
                decoded = None
            if isinstance(decoded, (dict, list)):
                collect(decoded)
            secrets.update(match.group(1) for match in _BEARER.finditer(node))
            for match in _ASSIGNMENT.finditer(node):
                secrets.add(match.group(0)[len(match.group(1)):].strip("\"'"))

    collect(value)
    ordered = sorted(secrets, key=len, reverse=True)

    def clean(node):
        if isinstance(node, dict):
            return {clean(str(key)): REDACTED if _SENSITIVE.search(str(key)) else clean(child)
                    for key, child in node.items()}
        if isinstance(node, (list, tuple)):
            return [clean(child) for child in node]
        if isinstance(node, str):
            try:
                decoded = json.loads(node)
            except (ValueError, TypeError):
                decoded = None
            if isinstance(decoded, (dict, list)):
                cleaned = clean(decoded)
                return node if cleaned == decoded else _json(cleaned)
            node = _BEARER.sub("Bearer " + REDACTED, node)
            for secret in ordered:
                node = re.sub(r"(?<!\w)" + re.escape(secret) + r"(?!\w)", REDACTED, node) if len(secret) < 5 else node.replace(secret, REDACTED)
            node = _ASSIGNMENT.sub(lambda match: match.group(1) + REDACTED, node)
            return re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer " + REDACTED, node)
        return node

    return clean(value)


def bounded(value, budget, *, chars=1000, items=24):
    """Preserve container types, mark omissions, and enforce a UTF-8 byte budget."""
    def shorten(node, width, count, depth=0):
        if isinstance(node, str):
            return node if len(node) <= width else node[:width] + TRUNCATED
        if isinstance(node, list):
            if depth >= 8:
                return [TRUNCATED]
            result = [shorten(child, width, count, depth + 1) for child in node[:count]]
            if len(node) > count:
                result.append({"truncated_items": len(node) - count})
            return result
        if isinstance(node, dict):
            if depth >= 8:
                return {"truncated": True}
            result = {str(key)[:width]: shorten(child, width, count, depth + 1)
                      for key, child in list(node.items())[:count]}
            if len(node) > count:
                result["truncated_fields"] = len(node) - count
            return result
        return node

    while True:
        result = shorten(value, chars, items)
        if len(_json(result).encode("utf-8")) <= budget:
            return result
        if chars <= 32 and items <= 1:
            raise ValueError("Evidence diagnostic budget is too small")
        chars, items = max(32, chars // 2), max(1, items // 2)


@dataclass(frozen=True)
class HistoryEvent:
    """JSON storage makes even nested snapshot contents immutable."""
    metadata_json: str
    detail_json: str

    def payload(self, budget=MAX_EVENT_BYTES):
        metadata = json.loads(self.metadata_json)
        detail = json.loads(self.detail_json)
        compact = bounded(detail, budget)
        return {**metadata, "detail": compact,
                "truncated": detail.get("truncated", False) or compact != detail}


def source_hashes(context, *, default_state=None):
    return {"code_sha256": sha256_text(context.code),
            "sketch_sha256": sha256_json({"sketch": context.sketch, "guidelines": getattr(context, "guidelines", [])}),
            "default_state_sha256": sha256_json(context.default_state if default_state is None else default_state)}


def record(context, kind, detail, *, default_state=None, **metadata):
    if not hasattr(context, "history"):
        context.history = []
    summaries = [{"finding_sha256": sha256_text(finding), "finding": finding,
                  "status": resolution["status"], "reason": resolution.get("reason", "")}
                 for finding, resolution in detail.get("check_resolutions", {}).items()]
    safe = sanitize({**detail, "_resolution_summary": summaries})
    safe_summaries = safe.pop("_resolution_summary")
    for original, summary in zip(summaries, safe_summaries):
        summary["finding_sha256"] = original["finding_sha256"]
    metadata["reason"] = bounded(str(safe.get("reason", safe.get("feedback", ""))), 2048, chars=500)
    if kind != "judge":
        metadata["parent_sequence"] = next((json.loads(event.metadata_json)["sequence"]
            for event in reversed(context.history) if json.loads(event.metadata_json)["kind"] == "judge"), None)
    if kind == "judge":
        metadata["decision"] = detail.get("decision")
        metadata["checklist"] = [
            {key: item[key] for key in ("id", "decision", "target") if key in item}
            for item in detail.get("checklist_items", [])
        ]
        metadata["resolutions"] = [
            {**summary, "finding": bounded(summary["finding"], 2048, chars=500),
             "reason": bounded(summary["reason"], 1024, chars=250)}
            for summary in safe_summaries
        ]
    compact = bounded(safe, MAX_EVENT_BYTES)
    context.history.append(HistoryEvent(
        _json({"sequence": len(context.history) + 1, "kind": kind, "judge_round": context.judge_round,
               "iteration": getattr(context, "iterations", 0), **source_hashes(context, default_state=default_state), **metadata}),
        _json({**compact, "truncated": compact != safe}),
    ))


def history_payload(events):
    budget = MAX_EVENT_BYTES
    while True:
        result = {"version": HISTORY_VERSION, "events": [event.payload(budget) for event in events]}
        if len(_json(result).encode("utf-8")) <= MAX_HISTORY_BYTES:
            return result
        if budget <= 256:
            raise ValueError("Evidence history metadata exceeds publication budget")
        budget //= 2


def publication_copy(payload):
    """Keep legacy final verdict structure while bounding its diagnostic fields."""
    safe = deepcopy(payload)
    scenario_fields = {"feedback", "checklist_items", "tool_ledger", "trajectory", "attempts", "check_findings"}
    diagnostics = sanitize({
        "reason": payload.get("reason", ""),
        "draft_revisions": [{key: revision[key] for key in ("feedback", "diff") if key in revision}
                            for revision in payload.get("draft_revisions", [])],
        "scenarios": [{key: value for key, value in scenario.items() if key in scenario_fields}
                      for scenario in payload.get("scenarios", [])],
    })
    if "reason" in payload:
        safe["reason"] = diagnostics["reason"]
    for revision, diagnostic in zip(safe.get("draft_revisions", []), diagnostics["draft_revisions"]):
        revision.update(diagnostic)
    for scenario, diagnostic in zip(safe.get("scenarios", []), diagnostics["scenarios"]):
        scenario.update(diagnostic)
    truncated = False
    for key in ("reason", "draft_revisions"):
        if key in safe:
            budget = 2 * 1024 if key == "reason" else 6 * 1024
            compact = safe[key] if len(_json(safe[key]).encode("utf-8")) <= budget else bounded(safe[key], budget)
            truncated |= compact != safe[key]
            safe[key] = compact
    for original, scenario in zip(payload.get("scenarios", []), safe.get("scenarios", [])):
        ledger = []
        for raw, entry in zip(original.get("tool_ledger", []), scenario.get("tool_ledger", [])):
            if raw == entry and len(_json([*ledger, entry]).encode("utf-8")) <= 20 * 1024:
                ledger.append(entry)
        omitted = len(scenario.get("tool_ledger", [])) - len(ledger)
        scenario["tool_ledger"] = ledger
        scenario["tool_ledger_omitted"] = omitted
        truncated |= bool(omitted)
        trajectory = scenario.get("trajectory", [])
        if trajectory != original.get("trajectory", []) or len(_json(trajectory).encode("utf-8")) > 8 * 1024:
            scenario["trajectory"] = []
            scenario["trajectory_omitted"] = True
            truncated = True
        checklist = scenario.get("checklist_items", [])
        if len(_json(checklist).encode("utf-8")) > 6 * 1024:
            core = [{key: item[key] for key in ("id", "decision", "target") if key in item}
                    for item in checklist if isinstance(item, dict) and "id" in item and "decision" in item]
            scenario["checklist_items"] = core if len(_json(core).encode("utf-8")) <= 6 * 1024 else []
            scenario["checklist_diagnostics_omitted"] = True
            truncated = True
        for key in ("attempts", "feedback", "check_findings"):
            if key in scenario:
                compact = bounded(scenario[key], 6 * 1024)
                truncated |= compact != scenario[key]
                scenario[key] = compact
    safe["diagnostics_truncated"] = truncated
    return safe


def publish_path(path):
    path = Path(path)
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()
