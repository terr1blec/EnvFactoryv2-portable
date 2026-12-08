"""Match Design goals to a task and executable reference calls."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import TYPE_CHECKING

from src.gen.task_contract import (
    parse_proposal, phase_quality_target, quotes_request, render_design_brief, unique_json_keys, validate_evidence,
)
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import json_error_context, loads_lenient, parse_structured_output
from src.utils.hashing import sha256_json
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory
from src.gen.query_gen.query import Attempt, Task, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary
from src.gen.query_gen.prompts import PROPOSE_CONTEXT_USER_PROMPT, PROPOSE_START_PLAN, PROPOSE_USER_PROMPT

from .execute import run_public_tool_loop
from .review import original_request

if TYPE_CHECKING:
    from .run import QueryGenContext


def render_context(gen, context: QueryGenContext) -> str:
    """Render public lifecycle context; state discovery happens through tools."""
    pending = context.current_scenario.pending_phases
    # The in-progress turn is separate from the committed conversation.
    turn_index = len(getattr(context, "turns", ()))
    return PROPOSE_CONTEXT_USER_PROMPT.format(
        persona=context.persona,
        quality_target=json.dumps(phase_quality_target(getattr(context, "plan", {}), turn_index), ensure_ascii=False),
        clock=context.current_time or "unspecified",
        event=pending[0].event.description,
        boundary=render_materialized_boundary(context, pending[0].id),
        history=render_turns(context.turns),
    ) + ("\n\n# Literal public input for the next request (not persisted world state)\n"
         + pending[0].event.public_input if getattr(pending[0].event, "public_input", "") else "")


def _with_public_input(request: str, public_input: str) -> str:
    """Attach the literal external message without inventing a world edit or rewriting it."""
    if not public_input:
        return request
    if not request.strip():
        return public_input
    appendix = "\n\nPublic input:\n" + public_input
    return request if public_input in request else request + appendix


@retry("propose_agent", max_retries=1)
async def propose(
    gen,
    context: QueryGenContext,
    task: Task,
    *,
    sub_id: str,
    feedback: str = "",
    start_plan: str = "",
    preserved_evidence: dict | None = None,
    binding_only: bool = False,
) -> dict:
    """Realize the task's Design spec after exploring public tools on a disposable world."""
    if binding_only and task.reference is None:
        raise ValueError("Binding repair requires the retained reference execution.")
    agent = gen.propose_agent
    original = original_request(context, task)
    if original:
        task.construction.setdefault("original_request", original)
    prompt = PROPOSE_USER_PROMPT.format(
        context=render_context(gen, context),
        design=render_design_brief(task.spec),
        start_plan=start_plan,
        feedback=(
            ("# Original Request Within This Design (preserve material intent)\n"
             f"{original}\n\n" if original else "")
            + ("# Prior Proposal or Judge Failure\n"
               f"{feedback}\nCorrect the calls, bindings or wording without changing the original request's "
               "scope, preferences, authorization or supported alternatives. Never invent a user choice "
               "to justify a binding; only an explicit Design restart may change intent. "
               "Reject an infeasible Design. The failed proposal's calls already ran against the opening "
               "unless a tool error is named — do NOT re-run exploratory reads for already-established "
               "facts; inspect only missing/disputed records and return the repaired <proposal>.\n\n"
               if feedback else "")
        ),
        max_plan_calls=gen.config.max_plan_calls,
    )
    if binding_only:
        prompt += (
            '\n\n# Evidence-only binding repair\n'
            'Override the normal full-packet output: return <proposal>{"evidence": ...}</proposal> '
            'or the existing rejection object only. Never emit task, request, reference_reply, tool_calls '
            'or Design fields: the host retains them exactly and reuses the captured reference. '
            'Repair only supported evidence bindings; preserve every inherited evidence entry exactly. '
            'No tool exploration is required merely to copy frozen fields. '
            'Executable $from references belong only in tool-call arguments, never assertion expected values; '
            'express generated identities through relationship assertions, not allocation constants. '
            'Keep each partial check faithful to its own Design intent. If a missing global obligation '
            'has no owner in the unchanged Design, reject rather than attach it to an unrelated local check. '
            'Use the actual failing/alternative captures to preserve supported recovery and net outcomes; '
            'never change an observation or comparison merely to agree with a disputed label.'
        )
    reset_note = (
        "The disposable world was reset to the opening state for this retry: earlier writes "
        "no longer exist. Previously observed opening-state facts remain usable. Recheck only "
        "facts dependent on those writes or evidence you still lack. A format correction alone "
        "needs no further exploration; preserve valid calls and evidence bindings."
    )
    for repair_attempt in range(3):
        trajectory, _, reason, loop_output = await run_public_tool_loop(
            gen, context, agent, prompt, sub_id=sub_id,
            use_mailbox=True, raise_on_error=True, budget_hint=True,
            max_steps=gen.config.max_propose_steps,
            reset_note=(
                (("Format/binding fix only: do not re-explore tools; return only corrected evidence or rejection."
                  if binding_only else
                  "Format/binding fix only: do not re-explore tools; reply directly with the corrected "
                  "<proposal> (preserve valid task and tool_calls).")
                 if repair_attempt else reset_note)
                + (f"\n\nOriginal Request Within This Design (preserve material intent):\n{original}"
                   if original else "")
            ),
        )
        # Recorded on the task so a kept-session retry keeps the exploration of its earlier run
        exploration = task.construction.setdefault("exploration", {"tools": []})
        exploration["tools"] += [
            call["name"]
            for step in trajectory if step.get("role") == "assistant"
            for call in step.get("tools", [])
        ]
        exploration["tool_calls"] = len(exploration["tools"])
        if loop_output.get("execution"):
            exploration.setdefault("runs", []).append(loop_output["execution"])
        # Distinct calls with their arguments, so the host can reuse a read that exposed a record id
        seen = exploration.setdefault("calls", [])
        for step in trajectory:
            for call in step.get("tools", []) if step.get("role") == "assistant" else []:
                entry = {"tool": call["name"], "arguments": call.get("arguments") or {}}
                if isinstance(entry["arguments"], dict) and entry not in seen:
                    seen.append(entry)
        # Normal proposals replay calls from the opening; binding repairs reuse the retained reference.
        if reason not in ("assistant_final", "repeated_failure"):
            raise ModelOutputValidationError(f"Propose did not finish a valid final reply ({reason}).")
        final_text = trajectory[-1].get("content", "")
        tool_names = {tool["function"]["name"] for tool in context.assistant_tools}
        try:
            payload = _proposal_payload(final_text)
            if binding_only and "rejection" not in payload:
                if set(payload) != {"evidence"}:
                    raise ModelOutputValidationError("A binding repair contains only evidence, or only rejection.")
                entries = payload["evidence"]
                for check_id, frozen in (preserved_evidence or {}).items():
                    if not isinstance(entries, dict) or entries.get(check_id) != frozen:
                        raise ModelOutputValidationError(f"Binding repair must preserve inherited evidence.{check_id} exactly.")
                proposal = {
                    "task": {"request": task.query, "reference_reply": task.construction["reference_reply"]},
                    "tool_calls": task.construction["tool_calls"],
                    "evidence": validate_evidence(entries, task.spec, task.query,
                                                  require_bindings=True, tools=tool_names),
                }
            else:
                authored = payload.get("task")
                request = authored.get("request") if isinstance(authored, dict) else None
                public_input = ""
                if not binding_only and isinstance(request, str):
                    scenario = getattr(context, "current_scenario", None)
                    pending = scenario.pending_phases if scenario else []
                    public_input = getattr(pending[0].event, "public_input", "") if pending else ""
                    request = authored["request"] = _with_public_input(request, public_input)
                if not original and isinstance(request, str) and request.strip():
                    original = task.construction["original_request"] = request
                if preserved_evidence:
                    _preserve_evidence(payload, preserved_evidence)
                proposal = parse_proposal(
                    payload,
                    design=task.spec,
                    tool_names=tool_names,
                    max_steps=gen.config.max_plan_calls,
                    require_bindings=True,
                )
                if public_input and "rejection" not in proposal:
                    # Parser text validation trims ordinary authoring whitespace, not literal public input.
                    proposal["task"]["request"] = request
            if not binding_only and "rejection" not in proposal and not tool_names.intersection(exploration["tools"]):
                raise ModelOutputValidationError(
                    "A proposal needs at least one exploratory public tool call."
                )
            reference = None
            if "rejection" not in proposal:
                from src.gen.grade_gen.bindings import validate_binding_paths
                validate_binding_paths(proposal["evidence"], context.current_turn.init_state)
                if binding_only:
                    reference = _validate_reference_permissions(gen, context, proposal, sub_id, task, reference=task.reference)
                else:
                    reference = _validate_reference_permissions(gen, context, proposal, sub_id, task)
        except ModelOutputValidationError as exc:
            # Up to two lightweight 1-step in-session repairs per candidate once tools were explored (never multiplied by @retry)
            used = int(task.construction.get("_binding_retries_used") or 0)
            cm = getattr(gen, "context_manager", None)
            if (repair_attempt < 2 and used < 2 and tool_names.intersection(exploration["tools"])
                    and cm is not None and cm.get_prompt_contract(context.id, sub_id)):
                task.construction["_binding_retries_used"] = used + 1
                cm.set_prompt(context.id, sub_id, str(exc))
                continue
            raise
        if reference is not None:
            task.reference = reference
            if reference.termination_reason == "assistant_final":
                task.construction["execution"] = {"termination_reason": reference.termination_reason, "error": ""}
        return {"evidence": proposal["evidence"]} if binding_only and "rejection" not in proposal else proposal
    raise ModelOutputValidationError("Propose failed binding validation.")


def _preserve_evidence(payload: dict, preserved: dict) -> None:
    """Restore unnamed parent contracts before parsing, execution and judging; only stale request quotes refresh."""
    if "rejection" in payload:
        return
    task = payload.get("task")
    request = task.get("request") if isinstance(task, dict) else None
    entries = payload.get("evidence")
    if not isinstance(request, str) or not isinstance(entries, dict):
        raise ModelOutputValidationError("An evolved proposal needs task.request and evidence.")
    for check_id, parent_entry in preserved.items():
        frozen = deepcopy(parent_entry)
        authored = entries.get(check_id) or {}
        if not isinstance(authored, dict):
            authored = {}
        if "task_description" in frozen and not quotes_request(frozen["task_description"], request):
            quote = authored.get("task_description")
            if not isinstance(quote, str) or not quotes_request(quote, request):
                raise ModelOutputValidationError(f"Inherited {check_id}.task_description must quote the child request.")
            frozen["task_description"] = quote
        authored_binding = authored.get("binding")
        authored_assertions = authored_binding.get("assertions", []) if isinstance(authored_binding, dict) else []
        if not isinstance(authored_assertions, list):
            authored_assertions = []
        by_id = {item["id"]: item for item in authored_assertions
                 if isinstance(item, dict) and isinstance(item.get("id"), str)}
        for assertion in frozen.get("binding", {}).get("assertions", []):
            sources = by_id.get(assertion["id"], {}).get("sources", [])
            if not isinstance(sources, list):
                sources = []
            quotes = [source.get("quote") for source in sources
                      if isinstance(source, dict) and source.get("kind") == "request"]
            index = 0
            for source in assertion["sources"]:
                if source["kind"] != "request":
                    continue
                if not quotes_request(source["quote"], request):
                    quote = quotes[index] if index < len(quotes) else None
                    if not isinstance(quote, str) or not quotes_request(quote, request):
                        raise ModelOutputValidationError(
                            f"Inherited {check_id}/{assertion['id']}.source must quote the child request; "
                            "keep its authority, do not remove or replace the source."
                        )
                    source["quote"] = quote
                index += 1
        entries[check_id] = frozen


def _validate_reference_permissions(
    gen, context: QueryGenContext, proposal: dict, sub_id: str, task: Task, *, reference: Attempt | None = None,
) -> Attempt:
    """Validate declared mutations; return the exact failed capture for construction to reject."""
    from src.gen.grade_gen.bindings import format_unpermitted_changes, unpermitted_reference_changes
    from .execute import execute_calls
    attempt = reference
    if attempt is None:
        attempt, error = execute_calls(
            gen, context, proposal["task"]["request"], proposal["tool_calls"],
            proposal["task"]["reference_reply"], f"{context.id}-{sub_id}:reference",
        )
        if error:
            # Construction consumes this exact failed capture; do not rerun merely for diagnostics.
            task.construction["execution"] = {"termination_reason": attempt.termination_reason, "error": error}
            return attempt
    unpermitted = unpermitted_reference_changes(
        proposal["evidence"], context.current_turn.init_state, attempt.final_state,
    )
    if unpermitted:
        tool_manager = getattr(gen, "tool_manager", None)
        if tool_manager is not None and hasattr(tool_manager, "get_or_create_client"):
            from src.gen.grade_gen.evidence import open_drift
            envs = sorted({item["env"] for item in unpermitted})
            drift = open_drift(tool_manager, context.current_turn.init_state, envs, f"{context.id}-{sub_id}:drift")
            if drift:
                unpermitted = unpermitted_reference_changes(
                    proposal["evidence"], context.current_turn.init_state, attempt.final_state, drift=drift,
                )
    if unpermitted:
        raise ModelOutputValidationError(
            "Your reference execution mutated stored records/fields not covered by any check's binding.mutations: "
            f"{format_unpermitted_changes(unpermitted)}. For each genuinely authorized outcome or automatic "
            "tool side effect (e.g. updated_at, events/audit log, counters, status transitions), add the exact "
            "env, collection, fields/create/delete entry to the owning check's binding.mutations with its "
            "request/public-rule justification; for a version-list record {id: [versions]}, start field paths "
            "with '*' or an integer index. If the write is unauthorized, remove the offending tool call instead."
        )
    return attempt


_FENCED_JSON = re.compile(r"```(?:json)?[^\S\n]*\n(.*?)\n?```", re.DOTALL)


def _proposal_payload(final_text: str) -> dict:
    """The <proposal> packet; a tag quoted in prose or a fenced block after prose still yields the last object."""
    tagged = parse_structured_output(final_text, object_pairs_hook=unique_json_keys).get("proposal")
    candidates = tagged if isinstance(tagged, list) else [tagged] if tagged is not None else []
    candidates += _FENCED_JSON.findall(final_text) if not candidates else []
    if not candidates and final_text.lstrip().startswith("{"):
        candidates = [final_text.strip()] # The object returned directly, without the tag
    failure = ""
    for item in reversed(candidates):
        try:
            value = loads_lenient(item, object_pairs_hook=unique_json_keys) if isinstance(item, str) else item
        except json.JSONDecodeError as exc:
            failure = failure or (
                f"<proposal> must contain one valid JSON object: {exc.msg} at {json_error_context(item, exc)}. "
                "Check brackets there, and escape or avoid double quotes inside strings."
            )
            continue
        if isinstance(value, dict):
            return value
        failure = failure or f"<proposal> must contain one JSON object, not a {type(value).__name__}."
    raise ModelOutputValidationError(failure or (
        "Your final reply contains no <proposal> block. Reply with the <proposal> object itself, "
        "never an announcement of it."
    ))


def start_plan(parent: Task, operator: dict) -> str:
    """The parent packet and explicitly frozen checks for child construction."""
    return PROPOSE_START_PLAN.format(parent=json.dumps(
        {"request": parent.query, "tool_calls": parent.construction.get("tool_calls", []),
         "evidence": parent.construction.get("evidence", {}),
         "host_preserved_check_ids": sorted(set(parent.construction.get("evidence", {})) - set(operator["check_ids"]))},
        ensure_ascii=False, separators=(",", ":"),
    ))


def _repair_facts(task: Task, *, max_chars: int = 8000, capture: Attempt | None = None) -> dict:
    """Copy bounded complete results from one immutable capture; never invent a reset-world fact."""
    reference = capture if capture is not None else task.reference
    if reference is None:
        return {}
    trajectory = reference.trajectory
    events = [event for event in normalize_trajectory(trajectory) if event["name"] != FINAL_REPLY]
    if not events:
        return {}
    raw_calls = ([event for event in trajectory if event.get("name") != FINAL_REPLY]
                 if all("role" not in event for event in trajectory) else
                 [call for step in trajectory if step.get("role") == "assistant"
                  for call in step.get("tools", [])])
    effects = ([call.get("state_changed") for call in raw_calls] if len(raw_calls) == len(events)
               else [None] * len(events))
    candidates, changed = [], False
    for position, (event, effect) in enumerate(zip(events, effects)):
        opening_read = not changed and effect is False and event["ok"]
        changed |= effect is not False
        candidates.append({"event_index": position, "scope": "opening_read" if opening_read else "captured_execution",
                           **event})
    if capture is not None and task.reference is not None:
        def event_identity(event):
            return sha256_json({key: event[key] for key in ("name", "arguments", "result", "ok")})
        reference_events = {event_identity(event) for event in normalize_trajectory(task.reference.trajectory)
                            if event["name"] != FINAL_REPLY}
        # Shared opening reads must not crowd the actual failed/alternative public calls out.
        candidates.sort(key=lambda event: event_identity(event) in reference_events)
    facts, omitted = [], []
    remaining = max_chars
    for fact in candidates:
        size = len(json.dumps(fact, ensure_ascii=False, separators=(",", ":")))
        if size <= remaining:
            facts.append(fact)
            remaining -= size
        else:
            omitted.append({key: fact[key] for key in ("event_index", "call_id", "name")})
    facts.sort(key=lambda fact: fact["event_index"])
    omitted.sort(key=lambda fact: fact["event_index"])
    return {
        "capture_sha256": sha256_json({"trajectory": trajectory, "final_state": reference.final_state}),
        "input_sha256": (task.construction.get("input_identity") or {}).get("digest"),
        "facts": facts, "omitted": omitted,
        "reuse": "These are prior captured results, not grading expectations. Reuse opening_read only on the "
                 "same frozen opening; captured_execution may depend on writes or unknown effects and is not "
                 "evidence for a reset world. Refresh missing, disputed or write-dependent facts as needed.",
    }


def _repair_witnesses(task: Task, *, limit: int = 4) -> dict:
    """Show actual failing and alternative executions to binding repair, not just their labels."""
    from src.gen.evidence import render_state_diff
    from src.gen.grade_gen.evidence import attempt_identity, validate_case_provenance

    bank = task.construction.get("repair_bank") or {}
    findings = (task.construction.get("grade_feedback") or {}).get("feedback", [])
    diagnostics = bank.get("diagnostics") or []
    named_ids = {item.get("trial_id") for item in [*findings, *diagnostics]} - {None}
    named_hashes = {item.get("attempt_sha256") for item in [*findings, *diagnostics]} - {None}
    reports = task.construction.get("grade_reports") or {}

    def priority(case):
        aliases = {case.get("id"), *(origin.get("id") for origin in case.get("origins") or [])}
        if named_ids & aliases or case.get("attempt_sha256") in named_hashes:
            return 0
        report = reports.get(case.get("id")) or {}
        checks = [*report.get("subgoals", []), *report.get("constraints", [])]
        if any(case.get("check_results", {}).get(check["id"]) is not check.get("passed") for check in checks):
            return 1
        return 2 if case.get("request_satisfied") is True else 3

    cases = [case for case in bank.get("cases") or []
             if case.get("replay_verified") is True and case.get("provenance") != "reference"]
    cases.sort(key=priority)
    witnesses = []
    for case in cases[:limit]:
        validate_case_provenance(case, task.construction.get("input_identity") or {}, bank.get("scope"))
        final = case.get("full_final_state", case["final_state"])
        capture = Attempt(trajectory=case["trajectory"], final_state=final,
                          termination_reason=case.get("termination_reason", "assistant_final"))
        diff = render_state_diff(task.reference.final_state if task.reference else {}, final)
        witnesses.append({
            "id": case["id"], "attempt_sha256": attempt_identity(case),
            "input_sha256": case.get("check_label_identity"), "evidence_scope": case.get("evidence_scope"),
            "provenance": case.get("provenance"),
            "prior_opinion": {"request_satisfied": case.get("request_satisfied"),
                              "check_results": case.get("check_results", {}),
                              "evidence": (case.get("judge_evidence") or "")[:1600],
                              "evidence_omitted_chars": max(0, len(case.get("judge_evidence") or "") - 1600)},
            "captured_facts": _repair_facts(task, max_chars=3500, capture=capture),
            "reference_to_witness_diff": diff[:3000], "diff_omitted_chars": max(0, len(diff) - 3000),
        })
    return {"witnesses": witnesses, "omitted": max(0, len(cases) - limit),
            "use": "Captured executions and attributed opinions, not target labels. Repair against public "
                   "authority; never fit a false label or copy a reference route. Every retained witness "
                   "is re-evaluated on final source even when omitted from this bounded display."}


def proposal_feedback(task: Task, failure: str) -> str:
    """Give Propose its failed task/call/evidence packet for repair."""
    if not task.query or task.spec is None:
        return failure
    proposal = {
        "task": {
            "request": task.query,
            "reference_reply": task.construction.get("reference_reply"),
        },
        "tool_calls": task.construction.get("tool_calls", []),
        "evidence": task.construction.get("evidence", {}),
    }
    facts = _repair_facts(task)
    witnesses = _repair_witnesses(task)
    return (
        f"{failure}\n"
        "# Failed proposal\n"
        f"{json.dumps(proposal, ensure_ascii=False, separators=(',', ':'))}"
        + ("\n# Captured reference facts\n" + json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
           if facts else "")
        + ("\n# Captured diagnostic and alternative witnesses\n"
           + json.dumps(witnesses, ensure_ascii=False, separators=(",", ":")) if witnesses["witnesses"] else "")
    )
