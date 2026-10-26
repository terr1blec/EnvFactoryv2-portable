"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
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


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    return f"""{REVIEW_AGENT_PROMPT}

# Public Tools
{ctx.tools}

# Query
{ctx.query}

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
    assert isinstance(value, dict) and set(value) == {"checks", "levers", "unchecked_asks"}, (
        "Review must be a JSON object with exactly checks, levers and unchecked_asks."
    )
    checks, levers, asks = value["checks"], value["levers"], value["unchecked_asks"]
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
    assert isinstance(asks, list) and all(
        isinstance(item, dict) and set(item) == {"quote", "problem"}
        and all(isinstance(item[key], str) and item[key].strip() for key in ("quote", "problem"))
        for item in asks
    ), "Review.unchecked_asks items need a nonempty quote and problem."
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
    for item in asks:
        if not quotes_request(item["quote"], request):
            unquoted.append(f"unchecked_asks.quote {item['quote'][:200]!r}")
            continue
        feedback.append({
            "check_id": "task", "owner": "propose",
            "problem": f"{item['quote']!r} asks for a deliverable no check grades: {item['problem']}",
            "suggestion": (
                "Bind the required outcome to supported evidence. If it is essentially unobservable, "
                "return to Design; do not delete a legitimate obligation merely to pass Review."
            ),
        })
    if unquoted:
        raise ModelOutputValidationError(
            "Each leak and unchecked-ask quote must be an exact span of the request. These are not: "
            + "; ".join(unquoted) + "."
        )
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
        executed_calls=executed_calls(task, gen.config.max_tool_response_len),
        history=render_turns(context.turns),
        # Outcomes, state and phase scope belong to the Backward Judge; Review owns coverage, levers and asks
        tools=render_tools(gen.tool_manager.filter_tools(active), mode="md"),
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
