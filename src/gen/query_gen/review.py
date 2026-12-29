"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from src.gen.evidence import FINAL_REPLY, last_payload, normalize_trajectory
from src.gen.task_contract import TaskSpec, quotes_request, render_design_brief, unique_json_keys
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import json_error_context, strip_code_fences, truncate

from .prompts import REVIEW_AGENT_PROMPT, REVIEW_AGENT_USER_PROMPT, REVIEW_TAG
from .query import Task, render_turns


@dataclass
class ReviewContext:
    id: str
    query: str
    spec: TaskSpec
    evidence: dict
    executed_calls: list
    history: str
    tools: str
    source_facts: dict | None = None
    previous: list | None = None # Blocking findings on the candidate this one repairs
    grade_feedback: list | None = None # Compact current Grade contract findings
    preserved_check_ids: list[str] | None = None


def request_sentences(request: str) -> list[str]:
    """Split prose/list items without breaking common abbreviations (legacy diagnostics)."""
    parts = []
    for line in request.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).strip()
        protected = re.sub(r"\b(?:Dr|Mr|Mrs|Ms|No|vs|Inc|Co|[A-Z]|v)\.",
                           lambda match: match.group().replace(".", "\ufff0"), line)
        parts.extend(part.strip().replace("\ufff0", ".") for part in re.split(
            r"(?<=[。！？；])\s*|(?<=[.!?;])\s+(?=[A-Z0-9\"'(])", protected) if part.strip())
    return [part for part in parts if any(char.isalnum() for char in part)]


def _per_check_unbound_summary(evidence: dict) -> dict[str, list[str]]:
    return {check_id: sorted((entry.get("binding") or {}).get("unbound_fields") or {})
            for check_id, entry in evidence.items()}


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    return f"""{REVIEW_AGENT_PROMPT}

# Public Tools
{ctx.tools}

# Query
{ctx.query}

# Previous Review Findings (quotes refer to the prior request; verify against the current one)
{json.dumps(getattr(ctx, "previous", None), ensure_ascii=False) if getattr(ctx, "previous", None) else "None: first review of this Design."}

# Current Grade Contract Findings (diagnostic only, verify against the frozen evidence)
{json.dumps(getattr(ctx, "grade_feedback", None), ensure_ascii=False) if getattr(ctx, "grade_feedback", None) else "None"}

# Committed Conversation
{ctx.history}

# Design
{render_design_brief(ctx.spec)}

# Inherited Checks With Host-Preserved Bindings
{json.dumps(ctx.preserved_check_ids or [])}

# Per-Check Unbound Fields Summary
{json.dumps(_per_check_unbound_summary(ctx.evidence), ensure_ascii=False, indent=2)}

# Goal-to-Task Evidence
{json.dumps(ctx.evidence, ensure_ascii=False, separators=(",", ":"))}

# Resolved Opening Sources (not candidate-written readback)
{json.dumps(ctx.source_facts or {}, ensure_ascii=False, separators=(",", ":"))}

# Executed Reference Calls
{json.dumps(ctx.executed_calls, ensure_ascii=False, separators=(",", ":"))}"""


def _unbound_citation_errors(check_id: str, problem: str, summary: dict[str, list[str]]) -> list[str]:
    from src.gen.grade_gen.bindings import _waived_matches

    # Match direct affirmative statements, not proposed additions, negations or
    # incidental paths elsewhere in the finding. An explicit owner must be this check.
    owner = rf"(?-i:{re.escape(check_id)})"
    verb = r"(?:declares|lists|waives|marks|sets|includes|contains)"
    field = r"([A-Za-z_]\w*(?:\.(?:\w+|\*)){1,})"
    subject = rf"(?:{owner}\.(?:binding\.)?)?unbound_fields"
    start = r"(?:^|(?<=[.;:!?,])\s+|\b(?:but|yet|and|because)\s+)(?:(?:the|its)\s+)?"
    finding = problem.strip().translate(str.maketrans("", "", "`'\""))
    claimed = re.findall(start + rf"{subject}\s+{verb}\s+{field}", finding, re.I)
    claimed.extend(re.findall(start + rf"{owner}\s+{verb}\s+{field}\s+in\s+unbound_fields\b", finding, re.I))
    errors = []
    for path in dict.fromkeys(claimed):
        owners = [key for key, fields in summary.items() if any(_waived_matches(path, f) for f in fields)]
        if check_id not in owners:
            errors.append(f"{check_id}.unbound_fields does not declare {path}; actually contains "
                          f"{summary.get(check_id, [])}."
                          + (f" Declared by: {', '.join(sorted(owners))}." if owners else ""))
    return errors


def parse_review(value: object, spec: TaskSpec, request: str, evidence: dict) -> dict:
    """Validate two concise ledgers; Review owns their semantic completeness judgments."""
    value = last_payload(value)
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        raw = strip_code_fences(raw)
        try:
            value = json.loads(raw, object_pairs_hook=unique_json_keys)
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"Review must contain valid JSON: {exc.msg} at {json_error_context(raw, exc)}. "
                "Keep one concise finding per defect and close the complete <review> JSON."
            ) from exc
    if not isinstance(value, dict) or set(value) != {"checks", "request_gaps"}:
        raise ModelOutputValidationError("Review needs exactly checks and request_gaps.")
    checks, gaps = value["checks"], value["request_gaps"]
    if not isinstance(checks, list) or not all(
        isinstance(item, dict) and set(item) == {"check_id", "verdict", "problem"} for item in checks
    ):
        raise ModelOutputValidationError("Review.checks items need exactly check_id, verdict and problem.")
    expected = [check.id for check in spec.checks]
    if [item["check_id"] for item in checks] != expected:
        raise ModelOutputValidationError(f"Review.checks must list every check once, in order: {expected}.")
    feedback = []
    summary = _per_check_unbound_summary(evidence)
    for item in checks:
        if item["verdict"] not in ("ok", "propose", "design"):
            raise ModelOutputValidationError("Review verdict must be ok, propose or design.")
        if not isinstance(item["problem"], str) or bool(item["problem"].strip()) != (item["verdict"] != "ok"):
            raise ModelOutputValidationError(
                f"Review.checks.{item['check_id']}: a defect needs a problem and ok needs an empty one.")
        if item["verdict"] == "ok":
            continue
        errors = _unbound_citation_errors(item["check_id"], item["problem"], summary)
        if errors:
            raise ModelOutputValidationError("Fix these Review citation errors: " + " ".join(errors))
        feedback.append({
            "check_id": item["check_id"], "owner": item["verdict"], "problem": item["problem"],
            "suggestion": (
                "Repair the request authorization or binding using cited public facts; cover every material "
                "field and relationship without pinning a supported alternative."
                if item["verdict"] == "propose" else
                "Redesign the unsupported outcome while preserving the user's goal; do not substitute a text proxy."
            ),
        })
    if not isinstance(gaps, list):
        raise ModelOutputValidationError("Review.request_gaps must be a list; use [] when there is no defect.")
    for item in gaps:
        if (not isinstance(item, dict) or set(item) != {"quote", "kind", "owner", "problem"}
                or not all(isinstance(v, str) and v.strip() for v in item.values())):
            raise ModelOutputValidationError("Review.request_gaps items need nonempty quote, kind, owner and problem.")
        if item["kind"] not in {"ungraded_ask", "premature_solution", "unsupported_reply"}:
            raise ModelOutputValidationError("Review.request_gaps.kind must be ungraded_ask, premature_solution or unsupported_reply.")
        if item["owner"] not in {"propose", "design"}:
            raise ModelOutputValidationError("Review.request_gaps.owner must be propose or design.")
        if not quotes_request(item["quote"], request):
            raise ModelOutputValidationError("Review.request_gaps.quote must quote the request.")
        # The reviewer distinguishes casual Propose-added duties from essential
        # Design/public-input requirements; the host must not erase that ownership.
        owner = item["owner"]
        feedback.append({
            "check_id": "task", "owner": owner, "category": item["kind"],
            "quote": item["quote"], "problem": item["problem"],
            "suggestion": (
                "Remove a casual Propose-added reply duty not required by Design or literal public input. "
                "If it is an essential user/Design deliverable, preserve it and report the unsupported check to Design; "
                "never replace explanation with a status/reason regex."
                if item["kind"] == "unsupported_reply" and owner == "propose" else
                "Preserve the essential user/Design deliverable and redesign its unsupported evidence; "
                "do not replace it with a stored status or text proxy."
                if item["kind"] == "unsupported_reply" else
                "Repair the quoted defect without dropping a legitimate obligation or supplying the solver's answer."
            ),
        })
    return {"accepted": not feedback, "feedback": feedback, "items": value}


def executed_calls(task: Task, max_len: int) -> list[dict]:
    """Pair each reference call ID with its resolved arguments and recorded result."""
    events = [
        event for event in normalize_trajectory(task.reference.trajectory)
        if event["name"] != FINAL_REPLY
    ]
    return [
        {
            "id": step["id"], "tool": step["tool"], "arguments": event["arguments"],
            "result": truncate(str(event["result"]), max_len),
        }
        for step, event in zip(task.construction["tool_calls"], events)
    ]


def previous_findings(context, task: Task) -> list:
    """Blocking Review findings on the latest earlier candidate of the same Design, which this one repairs."""
    earlier = getattr(getattr(context, "current_turn", None), "tasks", None) or []
    for item in reversed([candidate for candidate in earlier if candidate is not task]):
        review_result = (item.construction.get("judges") or {}).get("review") or {}
        if item.spec == task.spec and review_result.get("accepted") is True:
            # An accepted same-Design candidate establishes a new review boundary.
            # Findings before it belong to a superseded contract and must not be
            # resurrected on a later mechanical or binding repair.
            break
        if item.spec == task.spec and review_result.get("feedback"):
            return [
                {key: finding[key] for key in ("check_id", "owner", "category", "quote", "problem") if key in finding}
                for finding in review_result["feedback"]
            ]
        if item.spec != task.spec:
            break
    return []


@retry("review_agent", fresh_session=True)
async def review(gen, context, task: Task, *, sub_id: str) -> dict:
    """Inspect the frozen task contract and route any defect to its owner."""
    from src.tools.schema_version import task_schema_exporter_version
    exporter_version = task_schema_exporter_version(task)
    active = gen._active_envs(context)
    from src.gen.grade_gen.bindings import resolved_binding_sources
    entries = task.construction["evidence"]
    diagnosis = task.construction.get("contract_repair") or task.construction.get("grade_feedback") or {}
    grade_feedback = [
        {key: item[key] for key in ("check_id", "quote", "problem", "kind") if key in item}
        for item in diagnosis.get("feedback") or []
        if isinstance(item, dict)
    ][:12]
    review_context = ReviewContext(
        id=context.id,
        query=task.query,
        spec=task.spec,
        evidence=entries,
        source_facts=resolved_binding_sources(entries, context.current_turn.init_state) if any(
            "binding" in entry for entry in entries.values()) else {},
        executed_calls=executed_calls(task, gen.config.max_evidence_item_chars),
        history=render_turns(context.turns),
        # Backward checks completion; Review owns contract authority, scope and completeness.
        tools=render_tools(gen.tool_manager.filter_tools(active, exporter_version=exporter_version),
                           mode="md", exporter_version=exporter_version),
        previous=previous_findings(context, task),
        grade_feedback=grade_feedback,
        preserved_check_ids=task.construction.get("evolution", {}).get("preserved_check_ids", []),
    )
    result = await gen._run_stage(
        gen.review_agent,
        id=context.id,
        sub_id=sub_id,
        context=review_context,
        tags=(REVIEW_TAG,),
        bare_json_tag=REVIEW_TAG,
        build_prompt=lambda: REVIEW_AGENT_USER_PROMPT,
    )
    return parse_review(result[REVIEW_TAG], task.spec, task.query, entries)
