"""Build the bounded contrast case packet that qualifies a grader."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from typing import TYPE_CHECKING, List, Optional, Sequence

from src.gen.evidence import FINAL_REPLY, final_reply_text, last_payload, normalize_trajectory
from src.gen.grade_gen.prompts import (
    CONTRAST_AGENT_PROMPT,
    CONTRAST_EDIT_PROMPT,
    CONTRAST_EDIT_USER_PROMPT,
    CONTRAST_USER_PROMPT,
    EDIT_TAG,
    HELDOUT_ALTERNATIVE_INSTRUCTION,
    HELDOUT_NEGATIVE_INSTRUCTION,
)
from src.gen.grade_gen.state import parse_edits, validate_contrast_labels, validate_contrast_unique
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Task, render_turns
from src.gen.task_contract import render_task_spec
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputError, provider_failure_kind, retry
from src.utils.parser import truncate

from . import evidence

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


MAX_CASE_REPAIRS = 1 # A case that misses its target or never finishes is re-run once with that outcome
NO_EDITS = {"near_misses": {}, "rejected": {}, "paraphrase": None}


class ContrastCaseError(ValueError):
    """A case that was not admitted, carrying the trial it produced for diagnosis."""

    def __init__(self, message: str, case: dict, repairable: bool = False):
        super().__init__(message)
        self.case = case
        self.repairable = repairable


def _case_brief(case: dict) -> dict:
    trajectory = case.get("trajectory", [])
    return {
        "tool_sequence": [event.get("name") for event in trajectory if isinstance(event, dict)],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
        "final_reply": truncate(str(final_reply_text(trajectory)), 1200),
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
    return json.dumps(
        {"calls": calls, "final_reply": truncate(str(final_reply_text(case.get("trajectory", []))), 1200)},
        ensure_ascii=False, indent=2,
    )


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
async def plan_edits(gen, context, task: Task, reference_case: dict, *, sub_id: str) -> dict:
    """One response: each near-miss as an edit of the reference plan, plus an optional paraphrase."""
    plan = task.construction["tool_calls"]
    # An edit packet is one long response, not one tool step
    agent = gen.contrast_agent.clone(
        instructions=CONTRAST_EDIT_PROMPT, model_settings=gen.agent_model_settings("contrast_edit"),
    )

    def build_prompt() -> str:
        executed = [
            {**step, "result": _result_brief(event)}
            for step, event in zip(plan, _executed_calls(reference_case))
        ]
        return CONTRAST_EDIT_USER_PROMPT.format(
            tools=render_tools(context.assistant_tools, mode="md"),
            history=render_turns(context.turns), query=task.query,
            spec=render_task_spec(task.spec),
            plan=json.dumps(executed, ensure_ascii=False, indent=2),
            reply=task.construction["reference_reply"],
        )

    output_json = await gen._run_stage(
        agent, id=context.id, sub_id=sub_id, context=context, tags=(EDIT_TAG,), build_prompt=build_prompt,
        bare_json_tag=EDIT_TAG,
    )
    payload = last_payload(output_json[EDIT_TAG])
    if isinstance(payload, dict) and set(payload) == {EDIT_TAG}:
        payload = payload[EDIT_TAG]
    edits = parse_edits(
        payload, plan=plan, reference_reply=task.construction["reference_reply"],
        check_ids=[check.id for check in task.spec.checks],
        tools={tool["function"]["name"] for tool in context.assistant_tools},
    )
    if edits["rejected"]:
        task.construction["edit_rejections"] = edits["rejected"]
        gen.logger.logger.info("✂️ Contrast edits not used: %s", edits["rejected"])
    return edits


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       expected=None, contrast_against=(), baseline=None, repair_feedback="") -> Attempt:
    """Run one case on disposable public-tool clients; a repair continues the case's session."""
    agent = gen.contrast_agent.clone(instructions=(
        gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
        + f"\n\nCurrent time: {context.current_time or 'unspecified'}"
    ))
    if repair_feedback:
        # The session already holds the brief and the failed attempt; only the world restarts
        correction = (
            "Complete every obligation correctly, including the unmet checks in the feedback, without "
            "undoing obligations that were already met. Verify requested outcomes and reported values "
            "before claiming completion."
            if expected is True else
            "Choose a different reachable execution that preserves the assigned target violation "
            "and satisfies the exact target labels. Keep other obligations correct where possible; "
            "do not repair the intended failure."
        )
        prompt = (
            f"{execute.WORLD_RESET_NOTE}\n\n# Previous qualification failure\n{repair_feedback}\n"
            + correction
        )
    else:
        prompt = (
            "# Committed Conversation\n" + render_turns(context.turns) + "\n\n"
            + CONTRAST_USER_PROMPT.format(
                query=task.query, case_kind=provenance, instruction=instruction,
                spec=render_task_spec(task.spec),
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
            non_report = [
                check.id for check in task.spec.checks
                if check.id in target_check_ids and check.evidence_kind != "report"
            ]
            if non_report:
                raise ValueError(f"A reply-only edit cannot violate non-report checks: {non_report}.")
        parser = gen.template.tool_parser
        if parser.extract_tool_calls(edit["reply"]) or parser.is_tool_call_attempt(edit["reply"]):
            raise ValueError("An edited reply must be a user-facing answer, not tool-call syntax.")
        prefix += ":edit"
        attempt, error = execute.execute_calls(
            gen, context, task.query, edit["tool_calls"], edit["reply"], f"{context.id}-{prefix}",
        )
        failure = f"{case_id} edited plan failed: {error}" if error else ""
    else:
        if repair_attempt:
            prefix += f":repair{repair_attempt}"
        attempt = await rollout_case(
            gen, context, task, case_id=case_id, provenance=provenance,
            instruction=instruction, contrast_against=contrast_against,
            expected=expected, baseline=baseline, repair_feedback=repair_feedback,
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
            attempt, case_id, provenance, label_source="unverified",
            target_check_ids=target_check_ids,
        )
        # An exhausted Judge contract is a labeling failure, not a case defect: the case gets its repair
        raise ContrastCaseError(
            f"{type(exc).__name__}: {exc}", {**unverified, "judge_decision": None},
            repairable=unfinished or isinstance(exc, ModelOutputError),
        ) from exc
    case = evidence.trial(
        attempt, case_id, provenance, label_source="contract_audit",
        target_check_ids=target_check_ids,
    )
    case["executor"] = "edit" if edit is not None else "rollout"
    return case


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the contrast packet: one targeted near-miss per check and two heldout cases.

    A negative counts as coverage only for the check it targets, so every check is calibrated by a
    case aimed at it. Development near-misses are edits of the reference plan, falling back to a
    rollout that follows the reference. A paraphrase keeps the reference actions but rewords its
    free text and reply, so text checks see a second correct wording. The
    heldout cases execute independently. Cases run concurrently on their own sessions and worlds.
    """
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    for key in ("cases", "failed_case", "contrast_repairs", "edit_rejections"):
        task.construction.pop(key, None)
    checks = {check.id: check for check in task.spec.checks}
    check_ids = set(checks)
    heldout_target = next(check.id for check in task.spec.checks if check.kind == "subgoal")
    (reference_case,) = evidence.positive_trials(task)
    validate_contrast_labels(reference_case, check_ids)
    if reference_case["judge_decision"] is not True:
        raise ValueError("reference must be a verified positive.")

    def phrase(check_id: str) -> str:
        return task.construction["evidence"][check_id]["task_description"]

    def record_failure(case_id: str, split: str, exc: Exception, case: Optional[dict]) -> dict:
        produced = exc.case if isinstance(exc, ContrastCaseError) else case or {}
        return {**produced, "id": case_id, "split": split, "error": f"{type(exc).__name__}: {exc}"}

    def admit(case: dict, *, expected: Optional[bool], split: str, contrast_against=()) -> dict:
        case["split"] = split
        # The polarity is the realization failure worth reporting, before the per-target label rule
        if expected is not None and case.get("judge_decision") is not expected:
            raise ValueError(
                f"{case['id']} has judge_decision={case.get('judge_decision')}; "
                f"Contrast qualification requires {expected}."
            )
        validate_contrast_labels(case, check_ids)
        validate_contrast_unique(case, contrast_against)
        return case

    async def add_case(*, expected: bool, split: str, case_id: str, target_check_ids: List[str],
                       edit: Optional[dict] = None, **kwargs) -> dict:
        if edit is not None:
            case = None
            try:
                case = await execute_contrast_case(
                    gen, context, task, case_id=case_id, target_check_ids=target_check_ids,
                    expected=expected, edit=edit, **kwargs,
                )
                return admit(case, expected=expected, split=split,
                             contrast_against=kwargs.get("contrast_against", ()))
            except Exception as exc:
                failed = {**record_failure(case_id, split, exc, case), "executor": "edit"}
                if provider_failure_kind(exc):
                    raise
                task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                kwargs["instruction"] += (
                    f"\nA minimal edit of the baseline plan was not admitted ({failed['error']}); "
                    "realize the assigned error in a way that avoids this."
                )
        repair_feedback = ""
        for repair_attempt in range(MAX_CASE_REPAIRS + 1):
            case = None
            try:
                case = await execute_contrast_case(
                    gen, context, task, case_id=case_id, target_check_ids=target_check_ids,
                    expected=expected, repair_attempt=repair_attempt, repair_feedback=repair_feedback, **kwargs,
                )
                return admit(case, expected=expected, split=split,
                             contrast_against=kwargs.get("contrast_against", ()))
            except Exception as exc:
                failed = record_failure(case_id, split, exc, case)
                if provider_failure_kind(exc):
                    raise
                labels = failed.get("check_results")
                judged = (
                    isinstance(failed.get("judge_decision"), bool)
                    and isinstance(labels, dict) and set(labels) == check_ids
                )
                repairable = judged or (isinstance(exc, ContrastCaseError) and exc.repairable)
                retryable = repair_attempt < MAX_CASE_REPAIRS and repairable
                if not retryable:
                    task.construction.setdefault("failed_case", failed)
                    raise
                task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                repair_feedback = json.dumps({
                    "required_overall_decision": expected,
                    "target_check_ids": target_check_ids,
                    "actual_check_results": labels,
                    "judge_evidence": failed.get("judge_evidence", ""),
                    "state_diff": truncate(str(failed.get("state_diff") or ""), 3000),
                    "failure": failed["error"],
                }, ensure_ascii=False, indent=2)

    async def edits_or_none() -> dict:
        try:
            return await plan_edits(
                gen, context, task, reference_case,
                sub_id=f"{gen.contrast_agent.name}:{len(context.turns)}:{task.candidate_index}:edits",
            )
        except ModelOutputError as exc:
            gen.logger.logger.warning("⚠️ Contrast plan edits unusable; every near-miss rolls out: %s", exc)
            task.construction["edit_rejections"] = {"packet": str(exc)}
            return NO_EDITS

    edits = asyncio.ensure_future(edits_or_none())

    async def near_miss(check_id: str):
        instruction = (
            f"Complete every goal except {check_id}, and make this substantive error for it: "
            f"{checks[check_id].mistake}. Goals that depend on {check_id} may fail as a consequence; "
            f"keep every other goal correct. The task phrase is: {phrase(check_id)}"
        )
        return await add_case(
            expected=False, split="development", case_id=f"near_miss_{check_id}",
            provenance="near_miss", instruction=instruction, target_check_ids=[check_id],
            baseline=reference_case, edit=(await edits)["near_misses"].get(check_id),
        )

    async def paraphrase() -> Optional[dict]:
        edit = (await edits)["paraphrase"]
        if edit is None:
            return None
        case = None
        try:
            # Optional wording evidence: its Judge labels decide its role, and failure drops it
            case = await execute_contrast_case(
                gen, context, task, case_id="paraphrase", provenance="alternative", instruction="",
                target_check_ids=list(check_ids), edit=edit,
            )
            failed = sorted(check_id for check_id, passed in case["check_results"].items() if not passed)
            if failed:
                raise ValueError(f"paraphrase judged incorrect on {failed}; dropped")
            return admit(case, expected=None, split="development", contrast_against=[reference_case])
        except Exception as exc:
            if provider_failure_kind(exc):
                raise
            task.construction.setdefault("contrast_repairs", []).append(
                record_failure("paraphrase", "development", exc, case)
            )
            return None

    async def heldout_negative(counterpart: asyncio.Task) -> dict:
        return await add_case(
            expected=False, split="heldout", case_id="heldout_negative", provenance="near_miss",
            instruction=HELDOUT_NEGATIVE_INSTRUCTION.format(check=heldout_target, phrase=phrase(heldout_target)),
            target_check_ids=[heldout_target],
            contrast_against=[await counterpart],
        )

    async def heldout_alternative() -> dict:
        positive = dict(expected=True, split="heldout", provenance="alternative",
                        target_check_ids=list(check_ids), contrast_against=[reference_case])
        return await add_case(case_id="heldout_alternative", instruction=HELDOUT_ALTERNATIVE_INSTRUCTION, **positive)

    near_misses = {check_id: asyncio.ensure_future(near_miss(check_id)) for check_id in checks}
    alternative = asyncio.ensure_future(heldout_alternative())
    negative = asyncio.ensure_future(heldout_negative(near_misses[heldout_target]))
    jobs = [*near_misses.values(), asyncio.ensure_future(paraphrase()), alternative, negative]
    try:
        await asyncio.gather(*jobs)
    except BaseException:
        # The first failure decides the packet; stop the rest before surfacing it
        for job in [*jobs, edits]:
            job.cancel()
        await asyncio.gather(*jobs, edits, return_exceptions=True)
        raise
    finally:
        # Admitted cases stay visible for diagnosis even when the packet is incomplete
        task.construction["cases"] = [
            job.result() for job in jobs
            if job.done() and not job.cancelled() and job.exception() is None and job.result()
        ]
    # A heldout case that repeats development evidence would not test generalization
    development = [reference_case, *(case for case in task.construction["cases"] if case["split"] == "development")]
    for case in task.construction["cases"]:
        if case["split"] == "heldout":
            validate_contrast_unique(case, development)
