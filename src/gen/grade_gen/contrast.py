"""Build the bounded contrast case packet that qualifies a grader."""
from __future__ import annotations

import asyncio
import json
import re
import traceback
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Sequence

from src.gen.evidence import current_time_note, last_payload
from src.utils.trajectory import FINAL_REPLY, final_reply_text, normalize_trajectory
from src.gen.grade_gen.prompts import (
    CONTRAST_AGENT_PROMPT,
    CONTRAST_EDIT_PROMPT,
    CONTRAST_EDIT_RETRY,
    CONTRAST_EDIT_USER_PROMPT,
    CONTRAST_USER_PROMPT,
    EDIT_TAG,
)
from src.gen.grade_gen.state import (
    parse_edits, priority_hazards, render_exercised_dimensions, validate_contrast_labels, validate_contrast_unique,
)
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Task, render_turns
from src.gen.task_contract import render_checks
from src.tools.tool_documentation import render_tools
from src.utils.decorator import ModelOutputError, provider_failure_kind, retry
from src.utils.parser import truncate
from src.utils.tool_result import is_tool_error

from . import evidence

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


NO_EDITS = {"near_misses": {}, "variations": [], "rejected": {}}
# Refusals of the edit author's own arguments (unknown or stale id, invalid field value), not of the mistake
AUTHOR_ERROR = re.compile(
    r"not[ _]found|does not exist|no [a-z ]+ with id"
    r"|\"(?:message|detail)\":\s*\"invalid (?!state)[a-z _-]*\.?\""
    r"|invalid or expired|invalid_rate|type_invalid|unselectable|no longer selectable"
    r"|are required|must be (?:a|an)\b|must be greater|invalid [a-z_]+ '",
    re.IGNORECASE,
)


def is_business_refusal(result: object) -> bool:
    """Whether a tool error is the environment refusing the mistaken action, not the author's own arguments."""
    text = str(result)
    return is_tool_error(result) and not text.startswith("Error calling ") and not AUTHOR_ERROR.search(text)


class ContrastCaseError(ValueError):
    """A case that was not admitted, carrying the trial it produced for diagnosis."""

    def __init__(self, message: str, case: dict, env_refused: bool = False, *, pre_judge_plan_error: bool = False):
        super().__init__(message)
        self.case = case
        self.env_refused = env_refused # The edited plan's mistake was refused by the environment itself
        self.pre_judge_plan_error = pre_judge_plan_error


def _case_brief(case: dict) -> dict:
    return {
        "tool_sequence": [event.get("name") for event in _executed_calls(case)],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
    }


def _executed_calls(case: dict) -> List[dict]:
    return [
        event for event in case.get("trajectory", [])
        if isinstance(event, dict) and event.get("name") != FINAL_REPLY
    ]


def _result_brief(event: dict) -> str:
    return truncate(json.dumps(event.get("result"), ensure_ascii=False, default=str), 1500)


def _baseline_brief(case: dict) -> str:
    calls = [
        {"name": event.get("name"), "arguments": event.get("arguments"), "result": _result_brief(event)}
        for event in _executed_calls(case)
    ]
    return json.dumps({"calls": calls}, ensure_ascii=False, indent=2)


def _same_tool_calls(calls: List[dict], plan: List[dict]) -> bool:
    """Compare actions exactly, ignoring call labels only when no result references use them."""
    if [step["id"] for step in calls] != [step["id"] for step in plan]:
        if any('"$from"' in json.dumps(step["arguments"]) for step in [*calls, *plan]):
            return False
    # JSON comparison keeps boolean and numeric arguments distinct.
    def actions(steps):
        return json.dumps(
            [{"tool": step["tool"], "arguments": step["arguments"]} for step in steps],
            sort_keys=True, ensure_ascii=False,
        )
    return actions(calls) == actions(plan)


@retry("contrast_agent", max_retries=2)
async def plan_edits(gen, context, task: Task, reference_case: dict, *, sub_id: str,
                     failures: Optional[dict] = None) -> dict:
    """One response: near-misses and allowed variations as edits of the reference plan; `failures` redoes only those checks."""
    plan = task.construction["tool_calls"]
    # An edit packet is one long response, not one tool step
    agent = gen.contrast_agent.clone(
        instructions=CONTRAST_EDIT_PROMPT, model_settings=gen.agent_model_settings("contrast_edit"),
    )
    setting = gen.config.agent_settings.get("contrast_edit", {})
    if "model" in setting:
        agent = agent.clone(model=gen._load_model(setting["model"]))

    def build_prompt() -> str:
        executed = [
            {**step, "result": _result_brief(event)}
            for step, event in zip(plan, _executed_calls(reference_case))
        ]
        return CONTRAST_EDIT_USER_PROMPT.format(
            tools=render_tools(context.assistant_tools, mode="md"),
            history=render_turns(context.turns), query=task.query,
            spec=render_checks(task.spec) + "\n# Frozen bindings\n"
                 + json.dumps(task.construction.get("evidence", {}), ensure_ascii=False),
            hazards=priority_hazards(task.spec, task.construction.get("evidence", {}),
                                     reference_case.get("trajectory")),
            exercised=render_exercised_dimensions(reference_case, [
                *task.construction.get("cases", []), *task.construction.get("contrast_repairs", []),
                *task.construction.get("variation_rejections", []),
            ]),
            plan=json.dumps(executed, ensure_ascii=False, indent=2),
            reply=task.construction["reference_reply"],
            retry=CONTRAST_EDIT_RETRY.format(failures=json.dumps(failures, ensure_ascii=False, indent=2))
            if failures else "",
        )

    output_json = await gen._run_stage(
        agent, id=context.id, sub_id=sub_id, context=context, tags=(EDIT_TAG,), build_prompt=build_prompt,
        bare_json_tag=EDIT_TAG,
    )
    payload = last_payload(output_json[EDIT_TAG])
    if isinstance(payload, dict) and set(payload) == {EDIT_TAG}:
        payload = payload[EDIT_TAG]
    edits = parse_edits(
        payload, plan=plan,
        check_ids=list(failures) if failures else [check.id for check in task.spec.checks],
        tools={tool["function"]["name"] for tool in context.assistant_tools}, variations=not failures,
    )
    if edits["rejected"]:
        task.construction.setdefault("edit_rejections", {}).update(edits["rejected"])
        gen.logger.logger.info("✂️ Contrast edits not used: %s", edits["rejected"])
    return edits


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       contrast_against=(), baseline=None) -> Attempt:
    """Run one Audit case on disposable public-tool clients."""
    agent = gen.contrast_agent.clone(instructions=(
        CONTRAST_AGENT_PROMPT
        + current_time_note(context.current_time)
    ))
    spec = render_checks(task.spec) + "\n# Frozen bindings\n" + json.dumps(
        task.construction.get("evidence", {}), ensure_ascii=False)
    prompt = (
        "# Committed Conversation\n" + render_turns(context.turns) + "\n\n"
        + CONTRAST_USER_PROMPT.format(
            query=task.query, case_kind=provenance, instruction=instruction,
            spec=spec,
        )
    )
    if baseline:
        prompt += (
            "\n# Correct baseline execution\nA verified correct execution from the same opening "
            "world. Follow it and differ only where the assigned error requires. Its read results "
            "describe this same world, so reuse their ids and values instead of re-discovering "
            "them; take anything else from your own results.\n" + _baseline_brief(baseline)
        )
    if contrast_against:
        prompt += "\n# Development comparison behaviors\n" + json.dumps(
            [_case_brief(case) for case in contrast_against], ensure_ascii=False, indent=2,
        )
    sub_id = f"{agent.name}:{len(context.turns)}:{task.candidate_index}:case:{case_id}"
    trajectory, final_state, reason, _ = await execute.run_public_tool_loop(
        gen, context, agent, prompt, sub_id=sub_id, shown=task.query,
    )
    return execute.make_attempt((trajectory, final_state, reason), context.current_turn.init_state)


async def execute_contrast_case(
    gen,
    context: QueryGenContext,
    task: Task,
    *,
    case_id: str,
    provenance: str,
    instruction: str,
    target_check_ids: List[str],
    expected: Optional[bool] = None,
    contrast_against: Sequence[dict] = (),
    baseline: dict | None = None,
    edit: Optional[dict] = None,
) -> dict:
    """Execute (an edited reference plan, or a rollout), replay, and independently judge one case."""
    prefix = f"{len(context.turns)}:{task.candidate_index}:case:{case_id}"
    if edit is not None:
        if expected is False and _same_tool_calls(edit["tool_calls"], task.construction["tool_calls"]):
            raise ValueError("A reply-only edit cannot violate a check: graders read tool use and state only.")
        parser = gen.tool_parser
        if parser.is_tool_call_attempt(edit["reply"]):
            raise ValueError("An edited reply must be a user-facing answer, not tool-call syntax.")
        prefix += ":edit"
        attempt, error = execute.execute_calls(
            gen, context, task.query, edit["tool_calls"], edit["reply"], f"{context.id}-{prefix}",
        )
        failure = f"{case_id} edited plan failed: {error}" if error else ""
        last = next((step["tools"][-1].get("result") for step in reversed(attempt.trajectory)
                     if step.get("role") == "tool" and step.get("tools")), None)
        refused = bool(error) and is_business_refusal(last)
    else:
        refused = False
        attempt = await rollout_case(
            gen, context, task, case_id=case_id, provenance=provenance,
            instruction=instruction, contrast_against=contrast_against, baseline=baseline,
        )
        reply = final_reply_text(normalize_trajectory(attempt.trajectory)) or ""
        parser = gen.tool_parser
        if attempt.termination_reason != "assistant_final":
            failure = f"{case_id} produced no final reply ({attempt.termination_reason})."
        elif parser.is_tool_call_attempt(reply):
            # A malformed call left in the reply executed nothing; labeling that state is noise
            attempt.termination_reason = "malformed_tool_call"
            failure = f"{case_id} ended with tool-call syntax in its reply instead of executing it."
        else:
            divergence = execute.replay_attempt(gen, context, attempt, prefix)
            failure = f"{case_id} replay diverged: {divergence}" if divergence else ""
    try:
        if failure:
            raise ValueError(failure)
        await execute.judge_backward(
            gen, context, sub_id=f"{gen.backward_judge_agent.name}:{prefix}",
            task=task, attempt=attempt,
        )
        if attempt.judge.termination_reason in {"error", "missing_verdict"}:
            raise ValueError(f"{case_id} has no valid Judge verdict.")
    except Exception as exc:
        # Without a verdict the labels are unverified
        unverified = evidence.trial(
            attempt, case_id, provenance,
            target_check_ids=target_check_ids,
        )
        unverified.update(judge_decision=None, request_satisfied=None)
        message = f"{type(exc).__name__}: {exc}"
        evidence.stamp_case(task, unverified, replay_verified=not bool(failure))
        if not isinstance(exc, (ValueError, AssertionError, ModelOutputError)):
            # An unexpected error is a host bug: say where it was raised
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            message += f" (at {Path(frame.filename).name}:{frame.lineno} in {frame.name})"
        raise ContrastCaseError(
            message, {**unverified, "judge_decision": None}, env_refused=refused,
            pre_judge_plan_error=bool(failure) and edit is not None and attempt.termination_reason == "plan_error",
        ) from exc
    case = evidence.trial(
        attempt, case_id, provenance,
        target_check_ids=target_check_ids,
    )
    evidence.stamp_case(task, case, replay_verified=True)
    if case["request_satisfied"] is True and case["judge_decision"] is False:
        # A valid route rejected by frozen checks is contract evidence, not a realized mistake.
        # Keep its actual failures as targets so case-local validation cannot hide the conflict.
        case["target_check_ids"] = sorted(
            check_id for check_id, passed in case["check_results"].items() if passed is False
        )
    try:
        validate_contrast_labels(case, {check.id for check in task.spec.checks})
    except ValueError as exc:
        raise ContrastCaseError(str(exc), case) from exc
    case["executor"] = "edit" if edit is not None else "rollout"
    return case


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the contrast packet from one edit response: a near-miss per check and allowed variations.

    Every case is an edit of the verified reference plan, labelled only by the Judge. A failed or
    missing near-miss is redone once with its failure; a check still without a negative is left to
    Audit, which must cover it before the grader qualifies. An incomplete or unverified variation
    is recorded, never repaired; a complete route rejected by frozen checks remains contract evidence.
    """
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    inherited = deepcopy(task.construction.get("cases") or [])
    evidence.retain_repair_bank(task)
    for key in ("cases", "failed_case", "contrast_repairs", "edit_rejections", "env_refused_checks",
                "variation_rejections"):
        task.construction.pop(key, None)
    checks = {check.id: check for check in task.spec.checks}
    check_ids = set(checks)
    reference_case = evidence.reference_trial(task)
    validate_contrast_labels(reference_case, check_ids)
    if reference_case["judge_decision"] is not True:
        raise ValueError("reference must be a verified positive.")

    def record_failure(case_id: str, exc: Exception, case: Optional[dict]) -> dict:
        produced = exc.case if isinstance(exc, ContrastCaseError) else case or {}
        return {**produced, "id": case_id, "error": f"{type(exc).__name__}: {exc}"}

    def admit(case: dict, *, expected: bool, contrast_against=()) -> dict:
        # The polarity is the realization failure worth reporting, before the per-target label rule
        if case.get("judge_decision") is not expected:
            raise ValueError(
                f"{case['id']} has judge_decision={case.get('judge_decision')}; "
                f"Contrast qualification requires {expected}."
            )
        validate_contrast_labels(case, check_ids)
        validate_contrast_unique(case, contrast_against)
        return case

    def set_refused(check_id: str, refused: bool) -> None:
        # Retain the latest refusal as diagnostics; it never waives negative coverage.
        listed = task.construction.setdefault("env_refused_checks", [])
        if refused and check_id not in listed:
            listed.append(check_id)
        elif not refused and check_id in listed:
            listed.remove(check_id)

    def _retry_hint(error_text: str, edit: dict) -> str:
        """Append compact tool parameter names when an edited call hits a pre-judge schema/argument error."""
        tool_params = {
            t["function"]["name"]: sorted((t["function"].get("parameters", {}).get("properties") or {}).keys())
            for t in (getattr(context, "assistant_tools", None) or [])
            if isinstance(t, dict) and isinstance(t.get("function"), dict) and t["function"].get("name")
        }
        hints = []
        for step in (edit or {}).get("tool_calls") or []:
            if isinstance(step, dict) and step.get("tool") in tool_params and step["tool"] in error_text:
                hints.append(f"{step['tool']} params={tool_params[step['tool']]}")
        return f"{error_text} | Schema hint: {'; '.join(hints[:3])}" if hints else error_text

    async def near_miss(check_id: str, edit: dict) -> Optional[dict]:
        case_id, case = f"near_miss_{check_id}", None
        try:
            case = await execute_contrast_case(
                gen, context, task, case_id=case_id, provenance="near_miss", instruction="",
                target_check_ids=[check_id], expected=False, edit=edit,
            )
            return admit(case, expected=False, contrast_against=[reference_case])
        except Exception as exc:
            if provider_failure_kind(exc):
                raise
            failed = {**record_failure(case_id, exc, case), "executor": "edit"}
            failures[check_id] = _retry_hint(failed["error"], edit)
            set_refused(check_id, getattr(exc, "env_refused", False))
            task.construction.setdefault("contrast_repairs", []).append(failed)
            return None

    async def variation(index: int, edit: dict) -> Optional[dict]:
        case_id, case = f"variation_{index}", None
        try:
            case = await execute_contrast_case(
                gen, context, task, case_id=case_id, provenance="alternative", instruction="",
                target_check_ids=sorted(check_ids), expected=True, edit=edit,
            )
            case["variation_claim"] = edit["claim"]
            if case.get("request_satisfied") is not True:
                raise ValueError(
                    f"{case_id} has request_satisfied={case.get('request_satisfied')}; "
                    "an alternative requires verified whole-request completion: "
                    f"{case.get('request_gap') or case.get('judge_evidence', '')[:300]}"
                )
            # Preserve a check-negative valid route with its true labels for QueryGen contract repair.
            return admit(case, expected=case["judge_decision"], contrast_against=[reference_case])
        except Exception as exc:
            if provider_failure_kind(exc):
                raise
            task.construction.setdefault("variation_rejections", []).append(
                {**record_failure(case_id, exc, case), "executor": "edit", "variation_claim": edit["claim"]})
            return None

    async def edit_round(sub_id: str, redo: Optional[dict]) -> list:
        try:
            # Publish already captured cases for planning; final retention below is unchanged.
            task.construction["cases"] = evidence.merge_repair_cases([*inherited, *cases])
            edits = await plan_edits(gen, context, task, reference_case, sub_id=sub_id, failures=redo)
        except ModelOutputError as exc:
            gen.logger.logger.warning("⚠️ Contrast plan edits unusable: %s", exc)
            task.construction.setdefault("edit_rejections", {})["packet"] = str(exc)
            edits = NO_EDITS
        targets = list(redo) if redo else list(checks)
        for check_id in targets:
            if check_id not in edits["near_misses"]:
                failures[check_id] = edits["rejected"].get(check_id, "no edit was written for this check")
        jobs = [asyncio.ensure_future(near_miss(check_id, edits["near_misses"][check_id]))
                for check_id in targets if check_id in edits["near_misses"]]
        jobs += [asyncio.ensure_future(variation(index, edit))
                 for index, edit in enumerate(edits["variations"], 1)]
        try:
            return [case for case in await asyncio.gather(*jobs) if case]
        except BaseException:
            # One failed case must not leave its siblings running after the task moved on
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            raise

    failures: dict = {}
    cases: list = []
    try:
        sub_id = f"{gen.contrast_agent.name}:{len(context.turns)}:{task.candidate_index}:edits"
        cases = await edit_round(sub_id, None)
        if failures:
            redo, failures = dict(failures), {}
            cases += await edit_round(sub_id + ":retry", redo)
        if failures:
            # Audit must cover these before the grader qualifies
            gen.logger.logger.info("⚠️ Near-misses left to Audit: %s", sorted(failures))
        # Two edits realizing the same route are one case, including contract-gap evidence.
        alternatives = [case for case in cases if case["provenance"] == "alternative"]
        for index, case in enumerate(alternatives):
            try:
                validate_contrast_unique(case, alternatives[:index])
            except ValueError:
                cases.remove(case)
    finally:
        # Admitted cases stay visible for diagnosis even when the packet is incomplete
        task.construction["cases"] = evidence.merge_repair_cases([*inherited, *cases])
        evidence.retain_repair_bank(task)
