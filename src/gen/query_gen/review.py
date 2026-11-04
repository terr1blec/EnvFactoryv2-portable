"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from src.gen.evidence import FINAL_REPLY, last_payload, normalize_trajectory
from src.gen.task_contract import TaskSpec, quotes_request, render_design_brief
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import json_error_context, strip_code_fences, truncate

from .query import Task, render_turns
from .prompts import REVIEW_AGENT_PROMPT, REVIEW_AGENT_USER_PROMPT, REVIEW_TAG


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


def request_sentences(request: str) -> list[str]:
    """The request split into sentences and list items; Review maps each one to its checks."""
    parts = []
    for line in request.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).strip()
        parts.extend(part.strip() for part in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9\"'(])", line) if part.strip())
    return [part for part in parts if len(part.split()) >= 2]


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    return f"""{REVIEW_AGENT_PROMPT}

# Public Tools
{ctx.tools}

# Query
{ctx.query}

# Numbered Request Sentences
{chr(10).join(f"{index}. {sentence}" for index, sentence in enumerate(request_sentences(ctx.query), 1))}

# Previous Review Findings (this candidate repairs them)
{json.dumps(getattr(ctx, "previous", None), ensure_ascii=False) if getattr(ctx, "previous", None) else "None: first review of this Design."}

# Committed Conversation
{ctx.history}

# Design
{render_design_brief(ctx.spec)}

# Goal-to-Task Evidence
{json.dumps(ctx.evidence, ensure_ascii=False, separators=(",", ":"))}

# Resolved Opening Sources (not candidate-written readback)
{json.dumps(ctx.source_facts or {}, ensure_ascii=False, separators=(",", ":"))}

# Executed Reference Calls
{json.dumps(ctx.executed_calls, ensure_ascii=False, separators=(",", ":"))}"""


def parse_review(value: object, spec, request: str) -> dict:
    """Validate the itemized Review and derive acceptance and routed feedback from it."""
    value = last_payload(value)
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        raw = strip_code_fences(raw)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"Review must contain valid JSON: {exc.msg} at {json_error_context(raw, exc)}."
            ) from exc
    assert isinstance(value, dict) and set(value) == {"checks", "levers", "clauses"}, (
        "Review must be a JSON object with exactly checks, levers and clauses."
    )
    checks, levers, clauses = value["checks"], value["levers"], value["clauses"]
    assert isinstance(checks, list) and all(
        isinstance(item, dict) and set(item) == {"check_id", "verdict", "problem"} for item in checks
    ), "Review.checks items need exactly check_id, verdict and problem."
    assert [item["check_id"] for item in checks] == [check.id for check in spec.checks], (
        f"Review.checks must list every check once, in order: {[check.id for check in spec.checks]}."
    )
    assert isinstance(levers, list) and all(
        isinstance(item, dict) and set(item) == {"lever", "leak"} and isinstance(item["leak"], str)
        for item in levers
    ), "Review.levers items need exactly lever and a string leak."
    expected = [lever["lever"] for lever in spec.levers]
    assert [item["lever"] for item in levers] == expected, (
        f"Review.levers must list every Design lever once, in order: {expected}."
    )
    sentences = request_sentences(request)
    check_ids = {check.id for check in spec.checks}
    assert isinstance(clauses, list) and all(
        isinstance(item, dict) and set(item) == {"sentence", "kind", "checks", "why", "problem", "violation"}
        and item["kind"] in {"obligation", "prohibition", "context"}
        and isinstance(item["checks"], list) and set(item["checks"]) <= check_ids
        and all(isinstance(item[key], str) for key in ("why", "problem", "violation"))
        for item in clauses
    ), (f"Review.clauses items need exactly sentence, kind (obligation, prohibition or context), "
        f"checks (ids from {sorted(check_ids)}), why, problem and violation.")
    assert [item["sentence"] for item in clauses] == list(range(1, len(sentences) + 1)), (
        f"Review.clauses must list every numbered request sentence once, in order: 1 to {len(sentences)}."
    )
    feedback, unquoted = [], []
    for item in checks:
        assert isinstance(item["verdict"], str) and item["verdict"] in {"ok", "propose", "design"}, (
            "Review verdict must be ok, propose or design."
        )
        assert isinstance(item["problem"], str) and bool(item["problem"].strip()) == (item["verdict"] != "ok"), (
            f"Review.checks.{item['check_id']}: a defect needs a problem and ok needs an empty one."
        )
        if item["verdict"] != "ok":
            feedback.append({
                "check_id": item["check_id"], "owner": item["verdict"], "problem": item["problem"],
                "suggestion": "Make the request or a cited public basis state this condition."
                if item["verdict"] == "propose" else (
                    "Redesign the unsupported outcome using available evidence while preserving the user's goal. "
                    "Do not weaken a required obligation or substitute a text proxy."
                ),
            })
    for lever, item in zip(spec.levers, levers):
        if not item["leak"].strip():
            continue
        if not quotes_request(item["leak"], request):
            unquoted.append(f"levers.{item['lever']}.leak {item['leak'][:200]!r}")
            continue
        feedback.append({
            "check_id": "task", "owner": "propose", "lever": item["lever"],
            "problem": f"The request undoes the {item['lever']} lever ({lever['realization']}) "
                       f"by stating: {item['leak']!r}",
            "suggestion": "Reword those words so the solver must still discover or derive this; keep the user's goal.",
        })
    advisories = []
    for item in clauses:
        sentence = sentences[item["sentence"] - 1]
        # Review may ground a checkless prohibition in host protection, not another assertion.
        host_covered = (item["kind"] == "prohibition" and bool(item["why"].strip())
                        and not item["problem"].strip() and not item["violation"].strip())
        ungraded = item["kind"] != "context" and not item["checks"] and not host_covered
        if not ungraded and item["problem"].strip() and not item["violation"].strip():
            # A precision note without a concrete passing violation is recorded, not blocking
            advisories.append({"sentence": sentence, "problem": item["problem"].strip()})
            continue
        if not (ungraded or item["violation"].strip()):
            continue
        feedback.append({
            "check_id": ",".join(item["checks"]) or "task", "owner": "propose",
            "problem": f"Request sentence {sentence!r} is "
                       + ("graded by no check" if ungraded else "only partly graded")
                       + (f": {item['problem'].strip()}" if item["problem"].strip() else ".")
                       + (f" A solver could {item['violation'].strip()} and still pass every check."
                          if item["violation"].strip() else ""),
            "suggestion": (
                "Add or widen an assertion of an existing check so a solver who ignores this sentence "
                "fails (rows_equal over the whole scope for 'only'/'no other'). If it is essentially "
                "unobservable, return to Design; do not delete a legitimate obligation merely to pass Review."
            ),
        })
    if unquoted:
        raise ModelOutputValidationError(
            "Each leak quote must be an exact span of the request. These are not: "
            + "; ".join(unquoted) + "."
        )
    return {"accepted": not feedback, "feedback": feedback, "advisories": advisories, "items": value}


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
        if item.spec == task.spec and review_result.get("feedback"):
            return [finding["problem"] for finding in review_result["feedback"]]
        if item.spec != task.spec:
            break
    return []


@retry("review_agent", fresh_session=True)
async def review(gen, context, task: Task, *, sub_id: str) -> dict:
    """Inspect the frozen task contract and route any defect to its owner."""
    active = gen._active_envs(context)
    from src.gen.grade_gen.bindings import resolved_binding_sources
    entries = task.construction["evidence"]
    review_context = ReviewContext(
        id=context.id,
        query=task.query,
        spec=task.spec,
        evidence=entries,
        source_facts=resolved_binding_sources(entries, context.current_turn.init_state) if any(
            "binding" in entry for entry in entries.values()) else {},
        executed_calls=executed_calls(task, gen.config.max_evidence_item_chars),
        history=render_turns(context.turns),
        # Outcomes, state and phase scope belong to the Backward Judge; Review owns coverage, levers and asks
        tools=render_tools(gen.tool_manager.filter_tools(active), mode="md"),
        previous=previous_findings(context, task),
    )
    result = await gen._run_stage(
        gen.review_agent,
        id=context.id,
        sub_id=sub_id,
        context=review_context,
        tags=(REVIEW_TAG,),
        build_prompt=lambda: REVIEW_AGENT_USER_PROMPT,
    )
    return parse_review(result[REVIEW_TAG], task.spec, task.query)
