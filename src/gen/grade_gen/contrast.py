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
    CONTRAST_VARIATION_RETRY,
    EDIT_TAG,
)
from src.gen.grade_gen.bindings import MAX_VARIATIONS, answer_fact_checks, supported_variations
from src.gen.grade_gen.state import (
    diagnose_uncovered_variation_targets,
    parse_edits, priority_hazards, validate_contrast_labels, validate_contrast_unique,
)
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
                     failures: Optional[dict] = None, variation_failures: Optional[dict] = None,
                     optional_repairs: Optional[dict] = None) -> dict:
    """Request all initial edits, or only missing near-misses and declared routes on retry."""
    plan = task.construction["tool_calls"]
    declared = supported_variations(task.construction.get("evidence", {}))
    # An edit packet is one long response, not one tool step; syntax retries drop thinking under tiered routing
    is_syntax_retry = gen.context_manager.get_prompt(id=context.id, sub_id=sub_id) is not None
    if is_syntax_retry and getattr(gen.config, "enable_tiered_routing", False):
        edit_settings = gen._load_model_setting(
            effort="none",
            max_tokens=gen.config.agent_settings.get("contrast_edit", {}).get("max_tokens", gen.config.max_tokens),
            provider=gen.config.model_alias("contrast_edit"),
        )
    else:
        edit_settings = gen.agent_model_settings("contrast_edit")
    agent = gen.contrast_agent.clone(
        instructions=CONTRAST_EDIT_PROMPT, model_settings=edit_settings,
    )
    setting = gen.config.agent_settings.get("contrast_edit", {})
    if "model" in setting:
        agent = agent.clone(model=gen._load_model(setting["model"]))

    def build_prompt() -> str:
        retry_prompt = ""
        if failures:
            retry_prompt += CONTRAST_EDIT_RETRY.format(
                failures=json.dumps(failures, ensure_ascii=False, indent=2),
                restriction="" if variation_failures or optional_repairs else ", and no variations",
            )
        if variation_failures:
            retry_prompt += CONTRAST_VARIATION_RETRY.format(
                variation_failures=json.dumps(variation_failures, ensure_ascii=False, indent=2),
            )
        if optional_repairs:
            retry_prompt += ("\n# Failed positive edits\n" + json.dumps(optional_repairs)
                             + "\nReplace only these failed edits where supported. Do not repeat admitted edits. "
                             "Return empty near_misses unless explicitly requested above.")
        executed = [
            {**step, "result": _result_brief(event)}
            for step, event in zip(plan, _executed_calls(reference_case))
        ]
        return CONTRAST_EDIT_USER_PROMPT.format(
            tools=render_tools(context.assistant_tools, mode="md"),
            history=render_turns(context.turns), query=task.query,
            spec=render_checks(task.spec) + "\n# Frozen bindings\n"
                 + json.dumps(task.construction.get("evidence", {}), ensure_ascii=False),
            variation_enum=(json.dumps(sorted(declared)) if declared else
                            'EMPTY: every variation MUST use "covers": [] or omit covers. '
                            'Still generate valid positive variations where supported.'),
            hazards=priority_hazards(task.spec, task.construction.get("evidence", {}),
                                     reference_case.get("trajectory")),
            plan=json.dumps(executed, ensure_ascii=False, indent=2),
            reply=task.construction["reference_reply"],
            retry=retry_prompt,
        )

    try:
        output_json = await gen._run_stage(
            agent, id=context.id, sub_id=sub_id, context=context, tags=(EDIT_TAG,), build_prompt=build_prompt,
            bare_json_tag=EDIT_TAG,
        )
    except AssertionError as exc:
        # Bare packets are decoded in _run_stage, before our per-edit validator sees them.
        if not isinstance(exc.__cause__, json.JSONDecodeError) or not str(exc).startswith(f"Your {EDIT_TAG} packet"):
            raise
        payload = exc.__cause__.doc
    else:
        payload = last_payload(output_json[EDIT_TAG])
    if isinstance(payload, dict) and set(payload) == {EDIT_TAG}:
        payload = payload[EDIT_TAG]
    edits = parse_edits(
        payload, plan=plan,
        check_ids=(list(failures or {}) if failures or variation_failures or optional_repairs
                   else [check.id for check in task.spec.checks]),
        tools={tool["function"]["name"] for tool in context.assistant_tools},
        variations=bool(variation_failures or optional_repairs) or not failures,
        supported_variations=declared,
        reply_graded_checks=answer_fact_checks(task.construction.get("evidence", {})),
    )
    if edits["rejected"]:
        task.construction.setdefault("edit_rejections", {}).update(edits["rejected"])
        gen.logger.logger.info("✂️ Contrast edits not used: %s", edits["rejected"])
    return edits


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       contrast_against=(), baseline=None) -> Attempt:
    """Run one Audit case on disposable public-tool clients."""
    agent = gen.contrast_agent.clone(instructions=(
        gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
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
    blind = edit.get("blind_sample") if edit is not None else None
    graded_checks = answer_fact_checks(task.construction.get("evidence", {}))
    reply_graded = any(check_id in graded_checks for check_id in target_check_ids)
    if edit is not None and not blind:
        if (expected is False and not reply_graded
                and _same_tool_calls(edit["tool_calls"], task.construction["tool_calls"])):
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
        if blind:
            # Replay the real attempt, including failed calls followed by successful recovery.
            attempt = execute.make_attempt((blind["executed_trajectory"], blind["final_state"],
                                            blind["termination_reason"]), context.current_turn.init_state)
        else:
            attempt = await rollout_case(
                gen, context, task, case_id=case_id, provenance=provenance,
                instruction=instruction, contrast_against=contrast_against, baseline=baseline,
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
        raise ContrastCaseError(
            message, {**unverified, "judge_decision": None}, env_refused=refused,
            pre_judge_plan_error=bool(failure) and edit is not None and attempt.termination_reason == "plan_error",
        ) from exc
    case = evidence.trial(
        attempt, case_id, provenance,
        target_check_ids=target_check_ids,
    )
    if reply_graded:
        case["reply_graded"] = True
    if (blind or case["request_satisfied"] is True) and case["judge_decision"] is False:
        # A valid route rejected by frozen checks is contract evidence, not a realized mistake.
        # Keep its actual failures as targets so case-local validation cannot hide the conflict.
        case["target_check_ids"] = sorted(
            check_id for check_id, passed in case["check_results"].items() if passed is False
        )
    validate_contrast_labels(case, {check.id for check in task.spec.checks})
    case["executor"] = "blind_rollout" if blind else "edit" if edit is not None else "rollout"
    if edit is not None:
        case["tool_calls"] = deepcopy(edit["tool_calls"])
    return case


async def build_contrast_cases(gen, context: QueryGenContext, task: Task, *, external_witnesses=None,
                               external_negatives=None) -> None:
    """Build the contrast packet from one edit response: a near-miss per check and allowed variations.

    Reference edits and replayed blind attempts are labelled only by the Judge. A failed or
    missing near-miss and any uncovered declared variations share one retry round. Audit must
    cover remaining negative gaps. A complete route rejected by frozen checks remains contract evidence.
    """
    identity = evidence.input_identity(gen, context, task)
    stored = task.construction.get("input_identity")
    if stored is not None and identity != stored:
        raise ValueError("Candidate input identity changed before Contrast")
    task.construction.setdefault("input_identity", identity)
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
        # Retain the latest refusal; only all-host unchanged checks may waive coverage.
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

    async def variation(case_id: str, edit: dict) -> Optional[dict]:
        case = None
        try:
            case = await execute_contrast_case(
                gen, context, task, case_id=case_id, provenance="alternative", instruction="",
                target_check_ids=sorted(check_ids), expected=True, edit=edit,
            )
            case["variation_claim"] = edit["claim"]
            if "covers" in edit:
                case["covers"] = list(edit["covers"])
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
                {**record_failure(case_id, exc, case), "executor": "edit", "variation_claim": edit["claim"],
                 "covers": list(edit.get("covers", []))})
            return None

    async def edit_round(sub_id: str, redo: Optional[dict], redo_variations=None, optional_repairs=None) -> list:
        initial = redo is None
        try:
            edits = await plan_edits(gen, context, task, reference_case, sub_id=sub_id, failures=redo,
                                     **({"variation_failures": redo_variations} if redo_variations else {}),
                                     **({"optional_repairs": optional_repairs} if optional_repairs else {}))
        except ModelOutputError as exc:
            gen.logger.logger.warning("⚠️ Contrast plan edits unusable: %s", exc)
            task.construction.setdefault("edit_rejections", {})["packet"] = str(exc)
            edits = NO_EDITS
        targets = list(checks) if initial else list(redo or {})
        for check_id in targets:
            if check_id not in edits["near_misses"]:
                failures[check_id] = edits["rejected"].get(check_id, "no edit was written for this check")
        jobs = [asyncio.ensure_future(near_miss(check_id, edits["near_misses"][check_id]))
                for check_id in targets if check_id in edits["near_misses"]]
        variations = list(edits["variations"])
        if initial:
            variations.extend(external_witnesses or [])
        if optional_repairs:
            variations = variations[:optional_repairs["slots"]]
        if redo_variations:
            variations = [edit for edit in variations if set(edit.get("covers", [])) & redo_variations.keys()]
        prefix = "variation" if initial else "variation_retry"
        jobs += [asyncio.ensure_future(variation(f"{prefix}_{index}", edit))
                 for index, edit in enumerate(variations, 1)]
        try:
            return [case for case in await asyncio.gather(*jobs) if case]
        except BaseException:
            # One failed case must not leave its siblings running after the task moved on
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            raise

    async def blind_negative(index: int, edit: dict) -> Optional[dict]:
        case_id, case = f"blind_hard_negative_{index}", None
        targets = [cid for cid in (edit.get("target_check_ids") or []) if cid in check_ids] or sorted(check_ids)
        try:
            case = await execute_contrast_case(
                gen, context, task, case_id=case_id, provenance="near_miss", instruction="",
                target_check_ids=targets, expected=False, edit=edit,
            )
            if case.get("judge_decision") is True and case.get("request_satisfied") is True:
                # BackwardJudge is authoritative: a real blind rollout that satisfied the whole
                # request and every check is a valid positive witness, not a discarded failure.
                case["provenance"] = "alternative"
                case["target_check_ids"] = sorted(check_ids)
                case["variation_claim"] = edit.get("claim") or "Blind rollout"
                case["blind_adjudicator_disagreed"] = True
                used_tools = {step.get("tool") for step in (edit.get("tool_calls") or []) if isinstance(step, dict)}
                routes = supported_variations(task.construction.get("evidence", {}))
                promoted_covers = [
                    target for target, route in routes.items()
                    if (req := {s["tool"] for s in route["sources"] if s["kind"] == "tool"}) and req <= used_tools
                ]
                if promoted_covers:
                    case["covers"] = promoted_covers
                admitted = admit(case, expected=True, contrast_against=[reference_case])
            else:
                admitted = admit(case, expected=False, contrast_against=[reference_case])
            admitted["executor"] = "blind_rollout"
            return admitted
        except Exception as exc:
            if provider_failure_kind(exc):
                raise
            task.construction.setdefault("contrast_repairs", []).append(
                {**record_failure(case_id, exc, case), "executor": "blind_rollout"}
            )
            return None

    failures: dict = {}
    cases: list = []
    try:
        sub_id = f"{gen.contrast_agent.name}:{len(context.turns)}:{task.candidate_index}:edits"
        cases = await edit_round(sub_id, None)
        if external_negatives:
            neg_jobs = [asyncio.ensure_future(blind_negative(i, ext)) for i, ext in enumerate(external_negatives, 1)]
            existing_negs = [c for c in cases if c.get("provenance") == "near_miss"]
            try:
                neg_results = await asyncio.gather(*neg_jobs)
            except BaseException:
                for job in neg_jobs:
                    job.cancel()
                await asyncio.gather(*neg_jobs, return_exceptions=True)
                raise
            for neg_case in neg_results:
                if not neg_case:
                    continue
                if neg_case.get("provenance") == "alternative":
                    cases.append(neg_case)
                else:
                    try:
                        validate_contrast_unique(neg_case, existing_negs)
                    except ValueError:
                        continue
                    cases.append(neg_case)
                    existing_negs.append(neg_case)
        bindings = task.construction.get("evidence", {})
        declared = supported_variations(bindings)
        redo_variations = {}
        if declared:
            uncovered_diag = diagnose_uncovered_variation_targets(task.spec, bindings, [reference_case], cases)
            for target, diag_reasons in uncovered_diag.items():
                errors = [item["error"] for item in task.construction.get("variation_rejections", [])
                          if target in item.get("covers", [])]
                all_reasons = [*errors, *diag_reasons]
                redo_variations[target] = {
                    "claim": declared[target]["description"], "sources": declared[target]["sources"],
                    "error": "; ".join(all_reasons) or "No admitted alternative covered this declared supported variation.",
                }
        optional_repairs = {}
        if not declared:
            errors = {key: error for key, error in task.construction.get("edit_rejections", {}).items()
                      if key.startswith("variation_") or key in {"packet", "packet_tail", "variations"}}
            slots = MAX_VARIATIONS - sum(case["provenance"] == "alternative" for case in cases)
            if errors and slots > 0:
                if not errors.keys() & {"packet_tail", "packet", "variations"}:
                    slots = min(slots, len(errors))
                optional_repairs = {"errors": errors, "slots": slots, "already_admitted": [
                    case["variation_claim"] for case in cases if case["provenance"] == "alternative"]}
        if failures or redo_variations or optional_repairs:
            redo, failures = dict(failures), {}
            cases += await edit_round(sub_id + ":retry", redo, redo_variations, optional_repairs)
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
        task.construction["contrast_complete"] = True
    except BaseException:
        task.construction["contrast_complete"] = False
        raise
    finally:
        # Admitted cases stay visible for diagnosis even when the packet is incomplete
        task.construction["cases"] = cases
