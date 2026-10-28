"""Build the bounded contrast case packet that qualifies a grader."""
from __future__ import annotations

import asyncio
import json
import re
import traceback
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Sequence

from src.gen.evidence import FINAL_REPLY, current_time_note, final_reply_text, last_payload, normalize_trajectory
from src.gen.grade_gen.prompts import (
    CONTRAST_AGENT_PROMPT,
    CONTRAST_EDIT_PROMPT,
    CONTRAST_EDIT_RETRY,
    CONTRAST_EDIT_USER_PROMPT,
    CONTRAST_USER_PROMPT,
    EDIT_TAG,
    ALTERNATIVE_INSTRUCTION,
)
from src.gen.grade_gen.state import parse_edits, validate_contrast_labels, validate_contrast_unique
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Task, render_turns
from src.gen.task_contract import render_checks
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputError, provider_failure_kind, retry
from src.utils.parser import truncate
from src.utils.tool_result import is_tool_error

from . import evidence

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


MAX_CASE_REPAIRS = 1 # A rollout case that misses its label or never finishes is re-run once with that outcome
NO_EDITS = {"near_misses": {}, "rejected": {}}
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

    def __init__(self, message: str, case: dict, repairable: bool = False, env_refused: bool = False):
        super().__init__(message)
        self.case = case
        self.repairable = repairable
        self.env_refused = env_refused # The edited plan's mistake was refused by the environment itself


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
    """One response: each near-miss as an edit of the reference plan; `failures` redoes only those checks."""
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
        tools={tool["function"]["name"] for tool in context.assistant_tools},
    )
    if edits["rejected"]:
        task.construction.setdefault("edit_rejections", {}).update(edits["rejected"])
        gen.logger.logger.info("✂️ Contrast edits not used: %s", edits["rejected"])
    return edits


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       contrast_against=(), baseline=None, repair_feedback="") -> Attempt:
    """Run one case on disposable public-tool clients; a repair continues the case's session."""
    agent = gen.contrast_agent.clone(instructions=(
        gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
        + current_time_note(context.current_time)
    ))
    if repair_feedback:
        # The session already holds the brief and the failed attempt; only the world restarts
        correction = (
            "Complete every obligation correctly, including the unmet checks in the feedback, without "
            "undoing obligations that were already met. Verify requested outcomes before claiming "
            "completion."
        )
        prompt = (
            f"{execute.WORLD_RESET_NOTE}\n\n# Previous qualification failure\n{repair_feedback}\n"
            + correction
        )
    else:
        spec = render_checks(task.spec)
        # The first correct alternative should discover valid routes independently.
        if not (case_id == "alternative" and provenance == "alternative"):
            spec += "\n# Frozen bindings\n" + json.dumps(task.construction.get("evidence", {}), ensure_ascii=False)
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
    repair_attempt: int = 0,
    repair_feedback: str = "",
    edit: Optional[dict] = None,
) -> dict:
    """Execute (an edited reference plan, or a rollout), replay, and independently judge one case."""
    prefix = f"{len(context.turns)}:{task.candidate_index}:case:{case_id}"
    if edit is not None:
        if expected is False and _same_tool_calls(edit["tool_calls"], task.construction["tool_calls"]):
            raise ValueError("A reply-only edit cannot violate a check: graders read tool use and state only.")
        parser = gen.template.tool_parser
        if parser.extract_tool_calls(edit["reply"]) or parser.is_tool_call_attempt(edit["reply"]):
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
        if repair_attempt:
            prefix += f":repair{repair_attempt}"
        attempt = await rollout_case(
            gen, context, task, case_id=case_id, provenance=provenance,
            instruction=instruction, contrast_against=contrast_against,
            baseline=baseline, repair_feedback=repair_feedback,
        )
        reply = final_reply_text(normalize_trajectory(attempt.trajectory)) or ""
        parser = gen.template.tool_parser
        if attempt.termination_reason != "assistant_final":
            failure = f"{case_id} produced no final reply ({attempt.termination_reason})."
        elif parser.extract_tool_calls(reply) or parser.is_tool_call_attempt(reply):
            # A malformed call left in the reply executed nothing; labeling that state is noise
            attempt.termination_reason = "malformed_tool_call"
            failure = f"{case_id} ended with tool-call syntax in its reply instead of executing it."
        else:
            divergence = execute.replay_attempt(gen, context, attempt, prefix)
            failure = f"{case_id} replay diverged: {divergence}" if divergence else ""
    unfinished = edit is None and attempt.termination_reason != "assistant_final"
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
        message = f"{type(exc).__name__}: {exc}"
        if not isinstance(exc, (ValueError, AssertionError, ModelOutputError)):
            # An unexpected error is a host bug: say where it was raised
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            message += f" (at {Path(frame.filename).name}:{frame.lineno} in {frame.name})"
        # An exhausted Judge contract is a labeling failure, not a case defect: the case gets its repair
        raise ContrastCaseError(
            message, {**unverified, "judge_decision": None},
            repairable=unfinished or isinstance(exc, ModelOutputError), env_refused=refused,
        ) from exc
    case = evidence.trial(
        attempt, case_id, provenance,
        target_check_ids=target_check_ids,
    )
    case["executor"] = "edit" if edit is not None else "rollout"
    return case


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the contrast packet: one near-miss edit per check and one independent correct alternative.

    Near-misses are edits of the verified reference plan, so only the Judge labels them. A failed or
    missing edit is redone once with its failure; a check still without a negative is left to Audit,
    which must cover it before the grader qualifies. The alternative executes independently on its
    own session and world, concurrently with the edits.
    """
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    for key in ("cases", "failed_case", "contrast_repairs", "edit_rejections", "env_refused_checks"):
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

    async def alternative() -> dict:
        case_id, repair_feedback = "alternative", ""
        for repair_attempt in range(MAX_CASE_REPAIRS + 1):
            case = None
            try:
                case = await execute_contrast_case(
                    gen, context, task, case_id=case_id, provenance="alternative",
                    instruction=ALTERNATIVE_INSTRUCTION, target_check_ids=list(check_ids),
                    expected=True, contrast_against=[reference_case],
                    repair_attempt=repair_attempt, repair_feedback=repair_feedback,
                )
                return admit(case, expected=True, contrast_against=[reference_case])
            except Exception as exc:
                if provider_failure_kind(exc):
                    raise
                failed = record_failure(case_id, exc, case)
                labels = failed.get("check_results") or {}
                repairable = repair_attempt < MAX_CASE_REPAIRS and (
                    not isinstance(exc, ContrastCaseError) or exc.repairable or bool(labels)
                )
                if not repairable:
                    task.construction.setdefault("failed_case", failed)
                    raise
                task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                repair_feedback = json.dumps({
                    "required_overall_decision": True,
                    "actual_check_results": labels,
                    "judge_evidence": failed.get("judge_evidence", ""),
                    "state_diff": truncate(str(failed.get("state_diff") or ""), 3000),
                    "failure": failed["error"],
                }, ensure_ascii=False, indent=2)

    def set_refused(check_id: str, refused: bool) -> None:
        # Retain the latest refusal as diagnostics; it never waives negative coverage.
        listed = task.construction.setdefault("env_refused_checks", [])
        if refused and check_id not in listed:
            listed.append(check_id)
        elif not refused and check_id in listed:
            listed.remove(check_id)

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
            failures[check_id] = failed["error"]
            set_refused(check_id, getattr(exc, "env_refused", False))
            task.construction.setdefault("contrast_repairs", []).append(failed)
            return None

    async def edit_round(sub_id: str, redo: Optional[dict]) -> list:
        try:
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
        try:
            return [case for case in await asyncio.gather(*jobs) if case]
        except BaseException:
            # One failed near-miss must not leave its siblings running after the task moved on
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            raise

    rollout = asyncio.ensure_future(alternative())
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
        cases.append(await rollout)
    except BaseException:
        rollout.cancel()
        await asyncio.gather(rollout, return_exceptions=True)
        raise
    finally:
        # Admitted cases stay visible for diagnosis even when the packet is incomplete
        task.construction["cases"] = cases
