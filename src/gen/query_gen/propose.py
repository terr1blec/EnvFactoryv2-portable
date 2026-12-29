"""Match Design goals to a task and executable reference calls."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import TYPE_CHECKING

from agents.exceptions import MaxTurnsExceeded

from src.gen.task_contract import parse_proposal, quotes_request, render_design_brief, unique_json_keys
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.parser import json_error_context, loads_lenient, parse_structured_output
from src.gen.query_gen.query import Attempt, Task, phase_public_input, render_ladder, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary
from src.gen.query_gen.prompts import (
    PROPOSE_CONTEXT_USER_PROMPT, PROPOSE_HARD_MODE_ADDENDUM, PROPOSE_PATCH_HINT, PROPOSE_RETRY_CONTEXT,
    PROPOSE_START_PLAN, PROPOSE_USER_PROMPT,
)

from .execute import is_readonly_variant, run_public_tool_loop
from .writing import phase_writing_style

if TYPE_CHECKING:
    from .run import QueryGenContext


class ProposalValidationError(ModelOutputValidationError):
    """Carry a parsed draft to the next same-Design repair without publishing it as a task."""

    def __init__(self, error: ModelOutputValidationError, draft: dict):
        super().__init__(str(error))
        self.draft = draft


def build_evidence_scaffold(spec) -> dict:
    """Required check slots only: the host never supplies business answers."""
    return {check.id: {} for check in spec.checks}


def draft_binding_from_execution(spec, initial_state, final_state, trajectory):
    """Build a read-only inventory from the executed reference."""
    from .binding_draft import build_binding_draft
    return build_binding_draft(spec, initial_state, final_state, trajectory)


def _contract_base(task, context, parent_evidence, preserved_evidence):
    entries = parent_evidence
    if entries is None:
        entries = task.construction.get("parent_evidence", task.construction.get("evidence"))
    if entries is None:
        repair = task.construction["contract_repair"]
        parent_id = repair.get("parent") if isinstance(repair, dict) else None
        siblings = getattr(getattr(context, "current_turn", None), "tasks", ())
        parent = next((item for item in siblings if item is not task and item.candidate_index == parent_id), None)
        entries = parent.construction.get("evidence") if parent is not None else None
    if entries is None:
        entries = preserved_evidence
    if isinstance(entries, dict) and entries:
        return {"task": {"request": task.query, "reference_reply": task.construction["reference_reply"]},
                "tool_calls": deepcopy(task.construction["tool_calls"]), "evidence": deepcopy(entries)}
    return None


def render_context(gen, context: QueryGenContext, task: Task | None = None) -> str:
    """Render public lifecycle context; state discovery happens through tools."""
    scenario = context.current_scenario
    public_input = phase_public_input(scenario, task)
    phase = next((item for item in scenario.phases if task is not None and task.covered == [item.id]), None)
    phase = phase or scenario.pending_phases[0] # No-input legacy callers may lack covered identity.
    return PROPOSE_CONTEXT_USER_PROMPT.format(
        scenario=context.current_scenario.narrative,
        persona=context.persona,
        ladder=render_ladder(context.current_scenario),
        clock=context.current_time or "unspecified",
        event=phase.event.description,
        boundary=render_materialized_boundary(context, phase.id),
        history=render_turns(context.turns),
    ) + ("\n\n# Literal public input (immutable request text, not completed world effects)\n"
         + public_input if public_input else "")


def _with_public_input(request: str, public_input: str) -> str:
    """Keep literal text exact and never append a second host copy."""
    if not public_input or public_input in request:
        return request
    return request + "\n\nPublic input:\n" + public_input if request.strip() else public_input


async def propose(
    gen,
    context: QueryGenContext,
    task: Task,
    *,
    sub_id: str,
    feedback: str = "",
    blocked_routes: str = "",
    start_plan: str = "",
    preserved_evidence: dict | None = None,
    parent_evidence: dict | None = None,
) -> dict:
    """Realize the task's Design spec after exploring public tools on a disposable world."""
    public_input = phase_public_input(getattr(context, "current_scenario", None), task)
    style = phase_writing_style(context, task)
    if style is not None:
        task.construction["writing_style"] = deepcopy(style)
    context._propose_writing_style = deepcopy(style)
    agent = gen.propose_agent
    prompt = PROPOSE_USER_PROMPT.format(
        context=render_context(gen, context, task),
        design=render_design_brief(task.spec),
        start_plan=start_plan,
        feedback=(
            "# Prior Proposal or Judge Failure\n"
            f"{feedback}\nCorrect the task, tool_calls or evidence while preserving Design. "
            "Reject it if the Design spec itself is infeasible.\n\n"
            if feedback else ""
        ),
        max_plan_calls=gen.config.max_plan_calls,
    )
    if getattr(task, "spec", None) is not None and getattr(task.spec, "checks", None):
        prompt += "\n# Required Evidence Check IDs (fill every slot from public evidence)\n" + json.dumps(build_evidence_scaffold(task.spec))
    if blocked_routes:
        prompt += PROPOSE_RETRY_CONTEXT.format(blocked_routes=blocked_routes)
    if getattr(gen.config, "difficulty_tier", "standard") == "hard":
        prompt += PROPOSE_HARD_MODE_ADDENDUM
    if is_readonly_variant(context):
        prompt += (
            "\n# Read-Only Variant Constraint (ZERO WRITES)\n"
            "This variant has expected_action_mode='readonly_reply'. Do NOT call any mutating/write tool "
            "(even an idempotent write that leaves state unchanged) or alter any environment state; deliver "
            "all requested reconciled facts in reference_reply and bind them via rows_equal + answer_facts. "
            "Every answer_facts field typed 'id' must be a genuine public record/entity identifier from the "
            "tools — never invent a multi-word prose label just to key a summary (use key: null for a "
            "singleton summary with distinct units/currencies). "
            "On preservation constraint(s), bind BOTH unchanged state assertions AND a trajectory: true "
            "rows_equal (expected=[]) assertion prohibiting any write/mutating tool call so even idempotent "
            "writes fail grading. Reject if the Design spec requires writes.\n"
        )
    reset_note = (
        "The disposable world was reset to the opening state for this retry: earlier writes "
        "no longer exist. Previously observed opening-state facts remain usable. Recheck only "
        "facts dependent on those writes or evidence you still lack. A format correction alone "
        "needs no further exploration; preserve valid calls and evidence bindings."
    )
    compact_enabled = bool(getattr(gen.config, "enable_propose_compaction", False))
    dossier = None
    if compact_enabled and getattr(context, "current_turn", None) is not None:
        from .compaction import get_turn_readonly_dossier
        dossier = get_turn_readonly_dossier(context.current_turn, context.current_turn.init_state)
        dossier_block = dossier.render_for_prompt()
        if dossier_block:
            prompt += dossier_block
    contract_repair = bool(task.construction.get("contract_repair")) and getattr(task, "reference", None) is not None
    # One invocation owns the linear packet history; no outer retry can desynchronize it.
    base_payload = None
    existing_evidence = preserved_evidence
    if contract_repair:
        prompt += (
            "\n# Binding-Only Contract Repair (Tools Disabled)\n"
            "Tools are disabled because task.request, task.reference_reply, and tool_calls are frozen "
            "from the verified parent proposal. Reply directly with <proposal>, preserving those "
            "fields byte-for-byte and repairing only evidence bindings."
        )
        base_payload = _contract_base(task, context, parent_evidence, preserved_evidence)
        if base_payload is not None:
            existing_evidence = deepcopy(base_payload["evidence"])
            prompt += PROPOSE_PATCH_HINT
        if getattr(task, "spec", None) is not None and getattr(context, "current_turn", None) is not None:
            from .binding_draft import render_binding_draft_for_prompt
            try:
                draft = draft_binding_from_execution(
                    task.spec, context.current_turn.init_state, task.reference.final_state, task.reference.trajectory,
                )
                summary = render_binding_draft_for_prompt(draft)[:4000]
            except Exception:
                pass  # Optional prompt context; binding validation below is still mandatory.
            else:
                prompt += "\nRead-only host-computed state diff:\n" + summary
    max_binding_repairs = int(getattr(gen.config, "max_binding_repairs", 3))
    retry_with_tools = False
    for repair_attempt in range(max_binding_repairs + 1):
        loop_kwargs = {}
        binding_only = contract_repair or (repair_attempt > 0 and not retry_with_tools)
        if binding_only:
            loop_kwargs["allow_tools"] = False
        if compact_enabled:
            loop_kwargs["compact_session"] = True
            loop_kwargs["readonly_dossier"] = dossier
        try:
            trajectory, _, reason, _ = await run_public_tool_loop(
                gen, context, agent, prompt, sub_id=sub_id,
                use_mailbox=True, raise_on_error=True, budget_hint=True,
                reset_note=(
                    "Format/binding fix only: do not re-explore tools; reply directly with the corrected "
                    "packet (full proposal or permitted patch; preserve valid task and tool_calls)."
                    if binding_only else reset_note
                ),
                **loop_kwargs,
            )
        except MaxTurnsExceeded as exc:
            # Removing the outer retry must not turn an SDK turn limit into a
            # lifecycle crash. The normal construction budget owns the next try.
            cm = getattr(gen, "context_manager", None)
            if cm is None or not cm.get_prompt_contract(context.id, sub_id):
                raise
            raise ModelOutputError(f"Propose exhausted SDK turns before a valid packet: {exc}") from exc
        # Recorded on the task so a kept-session retry keeps the exploration of its earlier run
        exploration = task.construction.setdefault("exploration", {"tools": []})
        exploration["tools"] += [
            call["name"]
            for step in trajectory if step.get("role") == "assistant"
            for call in step.get("tools", [])
        ]
        exploration["tool_calls"] = len(exploration["tools"])
        # Distinct calls with their arguments, so the host can reuse a read that exposed a record id
        seen = exploration.setdefault("calls", [])
        for step in trajectory:
            for call in step.get("tools", []) if step.get("role") == "assistant" else []:
                entry = {"tool": call["name"], "arguments": call.get("arguments") or {}}
                if isinstance(entry["arguments"], dict) and entry not in seen:
                    seen.append(entry)
        # The host re-executes tool_calls from the opening, so a packet forced by the futility fuse loses nothing
        if reason not in ("assistant_final", "repeated_failure"):
            raise ModelOutputValidationError(f"Propose did not finish a valid final reply ({reason}).")
        final_text = trajectory[-1].get("content", "")
        tool_names = {tool["function"]["name"] for tool in context.assistant_tools}
        proposal = None
        retry_with_tools = False
        try:
            payload = _proposal_payload(final_text, base_payload, freeze_plan=contract_repair)
            raw_request = None
            if "rejection" not in payload:
                if contract_repair:
                    # The model owns only bindings. Ignore incidental rewrites before validation,
                    # and retain literal whitespace/public input from the verified parent.
                    payload["task"] = {"request": task.query, "reference_reply": task.construction["reference_reply"]}
                    payload["tool_calls"] = deepcopy(task.construction["tool_calls"])
                authored = payload.get("task")
                raw_request = authored.get("request") if isinstance(authored, dict) else None
                if not contract_repair and isinstance(raw_request, str):
                    raw_request = authored["request"] = _with_public_input(raw_request, public_input)
                base_payload = deepcopy(payload)  # Validation may normalize evidence in place.
            if preserved_evidence:
                _preserve_evidence(payload, preserved_evidence)
            proposal = parse_proposal(
                payload,
                design=task.spec,
                tool_names=tool_names,
                max_steps=gen.config.max_plan_calls,
                require_bindings=True,
                existing_evidence=existing_evidence,
            )
            if "rejection" not in proposal and (public_input or contract_repair):
                # Parser normalization applies to authoring, never the literal/frozen request.
                proposal["task"]["request"] = raw_request
                if contract_repair:
                    proposal["task"]["reference_reply"] = task.construction["reference_reply"]
            if "rejection" not in proposal and not contract_repair and not tool_names.intersection(exploration["tools"]):
                raise ModelOutputValidationError(
                    "A proposal needs at least one exploratory public tool call."
                )
            reference = None
            if "rejection" not in proposal:
                from src.gen.grade_gen.bindings import validate_binding_paths
                validate_binding_paths(proposal["evidence"], context.current_turn.init_state)
                if contract_repair:
                    reference = _require_disposed_choices(gen, context, proposal, sub_id, task, reference=task.reference)
                else:
                    reference = _require_disposed_choices(gen, context, proposal, sub_id, task)
                scenario = context.current_scenario
                phases = [phase for phase in scenario.phases if phase.id in task.covered] or scenario.pending_phases[:1]
                if reference is not None and any(phase.goal_dependencies for phase in phases):
                    from .goal_dependencies import require_goal_dependencies
                    # Missing systems may require fresh discovery and a different reference plan.
                    retry_with_tools = not contract_repair
                    task.construction["goal_dependency_use"] = require_goal_dependencies(
                        gen.tool_manager, phases, reference,
                    )
        except ModelOutputValidationError as exc:
            cm = getattr(gen, "context_manager", None)
            if (repair_attempt < max_binding_repairs
                    and (contract_repair or tool_names.intersection(exploration["tools"]))
                    and cm is not None and cm.get_prompt_contract(context.id, sub_id)):
                task.construction["_binding_retries_used"] = repair_attempt + 1
                hint = PROPOSE_PATCH_HINT if base_payload is not None else ""
                if retry_with_tools:
                    hint = "\nInspect the missing evidence as needed and send a full <proposal> with the corrected plan."
                cm.set_prompt(context.id, sub_id, str(exc) + hint)
                continue
            if proposal is not None and not contract_repair:
                raise ProposalValidationError(exc, proposal) from exc
            raise
        if reference is not None:
            task.reference = reference
            prev_exec = task.construction.get("execution") or {}
            task.construction["execution"] = {
                **prev_exec,
                "termination_reason": reference.termination_reason,
                "error": "",
            }
        return proposal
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


def _is_id_field_name(leaf: str) -> bool:
    return leaf in {"id", "record_id", "key"} or leaf.endswith("_id")


def _iter_row_leaf_pairs(obj, prefix: str = ""):
    if isinstance(obj, dict):
        for key, val in obj.items():
            full = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(val, dict):
                yield from _iter_row_leaf_pairs(val, full)
            else:
                yield full, key, val


def _pinned_generated_id_problems(evidence: dict, draft) -> list[str]:
    """Flag literal expected values that freeze a freshly tool-generated record ID (add or update, top-level or nested)."""
    generated = {
        (m.field.rsplit(".", 1)[-1], json.dumps(m.after, sort_keys=True, default=str)): m
        for m in draft.mutations
        if m.value_origin == "tool_generated" and m.op in {"add", "update"}
        and _is_id_field_name(m.field.rsplit(".", 1)[-1])
    }
    if not generated:
        return []
    problems = []
    for check_id, entry in evidence.items():
        binding = entry.get("binding") or {}
        for branch in [binding.get("assertions", []), *binding.get("any_of", [])]:
            for assertion in branch:
                if assertion.get("op") not in {"rows_equal", "rows_include"}:
                    continue
                predicates = assertion.get("predicates") or {}
                for row in assertion.get("expected") or []:
                    if not isinstance(row, dict):
                        continue
                    for full_path, leaf, value in _iter_row_leaf_pairs(row):
                        top = full_path.split(".", 1)[0]
                        if top in predicates:
                            continue
                        key = (leaf, json.dumps(value, sort_keys=True, default=str))
                        if key in generated:
                            m = generated[key]
                            problems.append(
                                f"{check_id}/{assertion['id']} pins freshly tool-generated ID "
                                f"{m.source_handle['path']}={value!r}; select by business keys/version instead of freezing the allocated ID."
                            )
    return problems


def _auto_unpin_generated_ids(evidence: dict, draft) -> list[str]:
    """Deterministically unpin freshly tool-generated IDs and monotonic revision counters when business fields remain."""
    generated = {
        (m.field.rsplit(".", 1)[-1], json.dumps(m.after, sort_keys=True, default=str)): m
        for m in draft.mutations
        if m.value_origin == "tool_generated" and m.op in {"add", "update"}
        and (
            _is_id_field_name(m.field.rsplit(".", 1)[-1])
            or m.field.rsplit(".", 1)[-1] in {"version", "prior_version", "previous_version", "revision"}
        )
    }
    if not generated:
        return []
    unpinned = []
    for check_id, entry in evidence.items():
        binding = entry.get("binding") or {}
        delivery_fields = {
            (item.get("assertion"), fname)
            for item in (binding.get("answer_facts") or [])
            if isinstance(item, dict)
            for fname in (item.get("fields") or {})
        }
        for assertion in binding.get("assertions", []):
            if assertion.get("op") not in {"rows_equal", "rows_include"}:
                continue
            fields = list(assertion.get("fields") or [])
            rows = assertion.get("expected") or []
            if len(fields) < 2 or not rows:
                continue
            drop_fields = []
            identity_fields = [f for f in fields if _is_id_field_name(f.rsplit(".", 1)[-1])]
            for field in fields:
                if (assertion.get("id"), field) in delivery_fields:
                    continue
                leaf = field.rsplit(".", 1)[-1]
                matched = [
                    generated[(leaf, json.dumps(row[field], sort_keys=True, default=str))]
                    for row in rows
                    if isinstance(row, dict) and field in row
                    and (leaf, json.dumps(row[field], sort_keys=True, default=str)) in generated
                ]
                if matched and len(matched) == len(rows):
                    drop_fields.append((field, matched[0]))
                elif matched:
                    # Only attach non_empty predicate when it does not unpin a bare primary key or the sole identity field.
                    predicates = assertion.get("predicates") or {}
                    other_unpredicated_ids = [
                        f for f in identity_fields if f != field and f not in predicates
                    ]
                    if leaf not in {"id", "record_id", "key"} and (field not in identity_fields or other_unpredicated_ids):
                        assertion.setdefault("predicates", {}).setdefault(field, {"op": "non_empty"})
                        unpinned.append(f"{check_id}/{assertion['id']}:{matched[0].source_handle['path']}(predicate:non_empty)")
            if not drop_fields or len(drop_fields) >= len(fields):
                continue
            drop_names = {f for f, _ in drop_fields}
            assertion["fields"] = [f for f in fields if f not in drop_names]
            for row in rows:
                if isinstance(row, dict):
                    for f in drop_names:
                        row.pop(f, None)
            unbound = binding.setdefault("unbound_fields", {})
            for field, m in drop_fields:
                unbound.setdefault(
                    m.source_handle["path"],
                    "Tool-allocated record identifier; record is selected by business keys.",
                )
                unpinned.append(f"{check_id}/{assertion['id']}:{m.source_handle['path']}")
    return unpinned


def _resolve_state_record(col_records: dict, record_key: str) -> dict | None:
    """Resolve a flat or versioned (`ID#vN` / `ID@vN`) record from `_gg_records`."""
    direct = col_records.get(record_key)
    if isinstance(direct, dict):
        return direct
    if isinstance(direct, list) and direct and isinstance(direct[-1], dict):
        return direct[-1]
    for sep in ("#v", "@v"):
        if sep in record_key:
            base, ver_str = record_key.rsplit(sep, 1)
            versions = col_records.get(base)
            if isinstance(versions, list) and ver_str.isdigit():
                ver_num = int(ver_str)
                for item in versions:
                    if isinstance(item, dict) and item.get("version") == ver_num:
                        return item
                if 1 <= ver_num <= len(versions) and isinstance(versions[ver_num - 1], dict):
                    return versions[ver_num - 1]
    return None


def _all_state_record_dicts(col_records: dict) -> list[dict]:
    """Flatten flat and versioned (`{id: [v1, v2]}`) collection records into individual dicts."""
    out = []
    for val in col_records.values():
        if isinstance(val, dict):
            out.append(val)
        elif isinstance(val, list):
            out.extend(item for item in val if isinstance(item, dict))
    return out


def _match_rows_to_records(rows: list[dict], predicates: dict, candidate_recs: list[dict]) -> list[dict] | None:
    """Match every expected row 1-to-1 unambiguously against `candidate_recs` on existing non-predicate fields."""
    from src.gen.grade_gen.helpers import _gg_same

    if not rows or not all(isinstance(r, dict) for r in rows):
        return None
    matched: list[dict] = []
    used_indices: set[int] = set()
    for row in rows:
        compare_keys = [k for k in row if k not in (predicates or {})]
        if not compare_keys:
            return None
        hits = [
            idx for idx, rec in enumerate(candidate_recs)
            if idx not in used_indices
            and all(k in rec and _gg_same(rec[k], row[k]) for k in compare_keys)
        ]
        if len(hits) != 1:
            return None
        used_indices.add(hits[0])
        matched.append(candidate_recs[hits[0]])
    return matched


def _auto_sync_uncovered_choices(evidence: dict, choices: list[dict], final_state: dict, draft) -> list[str]:
    """Deterministically sync omitted top-level call-arg fields into matching single-row or multi-row assertions."""
    from src.gen.grade_gen.bindings import _scope_mentions_collection
    from src.gen.grade_gen.helpers import _gg_records

    # Track per-record tool_generated vs call_arg mutations so mixed collections never cross-unbind user-specified IDs.
    mutations = getattr(draft, "mutations", None) or []
    gen_record_fields = {
        (m.env, m.collection, m.record_id, m.field.rsplit(".", 1)[-1])
        for m in mutations
        if m.value_origin == "tool_generated"
    }
    call_arg_col_fields = {
        (m.env, m.collection, m.field.rsplit(".", 1)[-1])
        for m in mutations
        if m.value_origin == "call_arg"
    }
    gen_paths = set(draft.generated_id_fields)
    added_keys = {(r["env"], r["collection"], r["record_id"]) for r in (draft.added_records or [])}
    synced = []
    processed_multi: set[tuple[str, str, str, str, str]] = set()
    for item in choices:
        qualified = item["field"]
        parts = qualified.split(".", 2)
        if len(parts) != 3:
            continue
        env, col, attr = parts
        # Never collapse nested leaf paths (e.g. terms.rate or lines.0.qty) into pinning the entire parent object/list.
        if "." in attr:
            continue
        top_field = attr
        col_records = _gg_records(final_state.get(env)).get(col) or {}
        rec = _resolve_state_record(col_records, item["record"])
        if not isinstance(rec, dict) or top_field not in rec:
            continue
        # Only target assertions explicitly scoped to `(env, col)`; never silently widen cross-env mirror scopes.
        target = None
        for check_id, entry in evidence.items():
            binding = entry.get("binding") or {}
            for assertion in binding.get("assertions", []):
                if assertion.get("op") not in {"rows_equal", "rows_include"}:
                    continue
                scope_text = assertion.get("scope") or ""
                rows = assertion.get("expected") or []
                if not rows or not all(isinstance(r, dict) for r in rows):
                    continue
                has_source = any(
                    isinstance(s, dict) and s.get("env") == env and (s.get("path") or [None])[0] == col
                    for s in (assertion.get("sources") or [])
                )
                has_col = _scope_mentions_collection(scope_text, env, col)
                if has_source or (has_col and env in scope_text):
                    # Verify this assertion actually matches the specific record before claiming it.
                    if len(rows) == 1:
                        if _match_rows_to_records(rows, assertion.get("predicates") or {}, [rec]) is not None:
                            target = (check_id, assertion)
                            break
                    else:
                        target = (check_id, assertion)
                        break
            if target is not None:
                break
        is_record_generated = (
            (env, col, item["record"], top_field) in gen_record_fields
            or (
                qualified in gen_paths
                and (env, col, top_field) not in call_arg_col_fields
            )
        )
        if is_record_generated and (env, col, top_field) not in call_arg_col_fields:
            owner_check = target[0] if target is not None else next(
                (cid for cid, entry in evidence.items() if isinstance(entry.get("binding"), dict)),
                None,
            )
            if owner_check is None:
                continue
            binding = evidence[owner_check].setdefault("binding", {})
            binding.setdefault("unbound_fields", {}).setdefault(
                f"{env}.{col}.{top_field}",
                "Tool-allocated record identifier or monotonic revision counter; record is selected by business keys.",
            )
            aid = target[1]["id"] if target is not None else "binding"
            synced.append(f"{owner_check}/{aid}:{env}.{col}.{top_field}(unbound)")
            continue
        if target is None:
            continue
        check_id, assertion = target
        is_added = (env, col, item["record"]) in added_keys or any(
            (env, col, k) in added_keys for k in (item["record"].split("#v")[0], item["record"].split("@v")[0])
        )
        if is_added and (
            (top_field in {"version", "revision"} and type(rec.get(top_field)) is int and rec.get(top_field) == 1)
            or (top_field == "supersedes_version" and rec.get(top_field) is None)
        ):
            binding = evidence[check_id].setdefault("binding", {})
            binding.setdefault("unbound_fields", {}).setdefault(
                f"{env}.{col}.{top_field}",
                "Initial version/supersedes metadata on a newly created record may advance during a valid recovery route.",
            )
            synced.append(f"{check_id}/{assertion['id']}:{env}.{col}.{top_field}(unbound)")
            continue
        rows = assertion["expected"]
        if len(rows) == 1:
            if _match_rows_to_records(rows, assertion.get("predicates") or {}, [rec]) is None:
                continue
            if top_field not in assertion["fields"]:
                assertion["fields"].append(top_field)
            rows[0][top_field] = deepcopy(rec[top_field])
            synced.append(f"{check_id}/{assertion['id']}:{env}.{col}.{top_field}")
            continue
        dedup_key = (check_id, assertion["id"], env, col, top_field)
        if dedup_key in processed_multi:
            continue
        matched = _match_rows_to_records(rows, assertion.get("predicates") or {}, _all_state_record_dicts(col_records))
        if matched is None or not all(top_field in m for m in matched):
            continue
        processed_multi.add(dedup_key)
        if top_field not in assertion["fields"]:
            assertion["fields"].append(top_field)
        for row, mrec in zip(rows, matched):
            row[top_field] = deepcopy(mrec[top_field])
        synced.append(f"{check_id}/{assertion['id']}:{env}.{col}.{top_field}(multi:{len(rows)})")
    return synced


def _require_disposed_choices(
    gen, context: QueryGenContext, proposal: dict, sub_id: str, task: Task | None = None, *, reference: Attempt | None = None,
) -> Attempt | None:
    """Validate choices on the replay-verified reference; binding-only repairs reuse that exact execution."""
    from src.gen.grade_gen.bindings import (
        format_undisposed_choices, prune_stale_unbound_fields, unchanged_unbound_field_conflicts, undisposed_choices,
    )
    from .execute import execute_calls, is_readonly_variant, require_reference_delivery
    readonly = is_readonly_variant(context)
    attempt = reference
    if attempt is None:
        readonly_report: dict | None = {} if readonly else None
        if readonly:
            attempt, error = execute_calls(
                gen, context, proposal["task"]["request"], proposal["tool_calls"],
                proposal["task"]["reference_reply"], f"{context.id}-{sub_id}:choices",
                readonly_report=readonly_report,
            )
        else:
            attempt, error = execute_calls(
                gen, context, proposal["task"]["request"], proposal["tool_calls"],
                proposal["task"]["reference_reply"], f"{context.id}-{sub_id}:choices",
            )
        if error:
            if error.startswith("$from resolution failed"):
                # A bad result path is a cheap packet repair, not a fresh world exploration.
                raise ModelOutputValidationError(error)
            return  # Other plan errors keep the host's execution/crash routing.
        if task is not None:
            exec_meta = task.construction.setdefault("execution", {})
            if readonly_report:
                if readonly_report.get("mutated_steps"):
                    exec_meta["mutated_steps"] = list(readonly_report["mutated_steps"])
                else:
                    exec_meta.pop("mutated_steps", None)
                if readonly_report.get("mutated_envs"):
                    exec_meta["mutated_envs"] = list(readonly_report["mutated_envs"])
                else:
                    exec_meta.pop("mutated_envs", None)
                exec_meta["readonly_checked"] = bool(readonly_report.get("checked"))
            else:
                exec_meta.pop("mutated_steps", None)
                exec_meta.pop("mutated_envs", None)
                exec_meta.pop("readonly_checked", None)
    from src.tools.argument_schema import reference_schema_error
    if reference is None and (issue := reference_schema_error(attempt.trajectory, getattr(context, "assistant_tools", ()))):
        raise ModelOutputValidationError(issue)
    auto_diff = bool(getattr(gen.config, "enable_auto_diff_binding", False))
    draft = None
    if auto_diff and task is not None and getattr(task, "spec", None) is not None:
        from .binding_draft import render_binding_draft_for_prompt
        draft = draft_binding_from_execution(
            task.spec, context.current_turn.init_state, attempt.final_state, attempt.trajectory,
        )
        draft_record = draft.to_dict()
        unpinned = _auto_unpin_generated_ids(proposal["evidence"], draft)
        if unpinned:
            draft_record["auto_unpinned_ids"] = unpinned
        initial_choices = undisposed_choices(proposal["evidence"], context.current_turn.init_state,
                                             attempt.final_state, attempt.trajectory)
        if initial_choices:
            synced = _auto_sync_uncovered_choices(proposal["evidence"], initial_choices, attempt.final_state, draft)
            if synced:
                draft_record["auto_synced_fields"] = synced
        pinned = _pinned_generated_id_problems(proposal["evidence"], draft)
        if pinned:
            task.construction["binding_draft"] = draft_record
            raise ModelOutputValidationError(
                "Binding pins tool-generated IDs as literal expected values:\n- "
                + "\n- ".join(pinned)
                + "\nRemove the generated ID from fields/expected (select the record by business keys and declare the generated ID unbound or join-only).\n"
                + render_binding_draft_for_prompt(draft, only_paths=set(draft.generated_id_fields))
            )
        task.construction["binding_draft"] = draft_record
    pruned = prune_stale_unbound_fields(
        proposal["evidence"], context.current_turn.init_state, attempt.final_state, attempt.trajectory,
    )
    if pruned:
        if task is not None:
            task.construction.setdefault("auto_pruned_unbound_fields", []).extend(pruned)
        logger = getattr(getattr(gen, "logger", None), "logger", None)
        if logger is not None:
            logger.info("🧹 Auto-pruned %d stale same-check unbound_fields key(s)", len(pruned))
    unchanged_conflicts = unchanged_unbound_field_conflicts(proposal["evidence"])
    if unchanged_conflicts:
        raise ModelOutputValidationError(
            "Self-contradictory binding: unchanged assertion freezes fields that binding.unbound_fields "
            "declares free in the same check: " + json.dumps(unchanged_conflicts, ensure_ascii=False)
            + ". Either add each truly incidental field to that unchanged assertion's ignore_fields, "
              "or remove it from binding.unbound_fields if the record must stay strictly unchanged."
        )
    choices = undisposed_choices(proposal["evidence"], context.current_turn.init_state,
                                 attempt.final_state, attempt.trajectory)
    if choices:
        raise ModelOutputValidationError(
            "Your reference calls set these stored values, but no assertion compares them and "
            "no binding declares them unbound. Missing field paths with example records: "
            f"{format_undisposed_choices(choices)}. Compare the required values for all affected "
            "records, including required producer and recipient outcomes. Use a dynamic join for "
            "tool-generated identifiers, or attach structured \"predicates\" (one_of, numeric_range, "
            "contains_tokens, non_empty) on the assertion for legally bounded values or required stored "
            "reasons/notes instead of exact-literal pinning. For a field whose value the request and public rules leave "
            'open, add "unbound_fields": {"Env.collection.field": "why any value is acceptable"} '
            '(or "Env.collection" for an incidental append-only log/event collection) to the applicable check.'
        )
    if readonly and task is not None and getattr(task, "spec", None) is not None:
        from src.gen.grade_gen.bindings import is_readonly_delivery_subgoal
        missing_delivery = [
            check.id for check in task.spec.checks
            if check.kind == "subgoal" and not is_readonly_delivery_subgoal(proposal["evidence"], check.id)
        ]
        if missing_delivery:
            raise ModelOutputValidationError(
                "Read-only variant requires every subgoal's non-unchanged assertions to be covered by "
                f"binding.answer_facts; missing coverage on subgoal(s): {missing_delivery}. "
                "Bind each requested derived ID, currency amount (amount:<code>), or unit-bearing "
                "quantity (number:<unit>) via rows_equal + answer_facts and state them in reference_reply."
            )
    require_reference_delivery(proposal["evidence"], attempt.trajectory)
    return attempt


_FENCED_JSON = re.compile(r"```(?:json)?[^\S\n]*\n(.*?)\n?```", re.DOTALL)


def apply_proposal_patch(base_payload: dict, patch: dict, *, freeze_plan: bool = False) -> dict:
    """Apply typed replacements atomically; the caller validates the complete resulting proposal."""
    allowed = {"base_sha256", "set_evidence", "delete_evidence_checks", "set_task", "set_tool_calls", "patch_tool_calls"}
    if not isinstance(patch, dict):
        raise ModelOutputValidationError("proposal_patch must contain one JSON object.")
    if unknown := patch.keys() - allowed:
        raise ModelOutputValidationError(f"Unknown proposal_patch keys: {sorted(unknown)}.")
    # Older prompts emitted a digest; the host owns a single linear base now.
    # Accept the legacy field without treating an echoed hash as authoritative.
    if freeze_plan and patch.keys() & {"set_task", "set_tool_calls", "patch_tool_calls"}:
        raise ModelOutputValidationError("The parent task and tool_calls are frozen; patch only evidence.")
    result = deepcopy(base_payload)
    entries = patch.get("set_evidence", {})
    deletes = patch.get("delete_evidence_checks", [])
    if not isinstance(entries, dict) or not all(isinstance(k, str) and k.strip() and isinstance(v, dict)
                                                for k, v in entries.items()):
        raise ModelOutputValidationError("set_evidence must map check IDs to binding entries.")
    if not isinstance(deletes, list) or not all(isinstance(k, str) and k.strip() for k in deletes):
        raise ModelOutputValidationError("delete_evidence_checks must be a list of check IDs.")
    if entries or deletes:
        evidence = result.setdefault("evidence", {})
        if not isinstance(evidence, dict):
            raise ModelOutputValidationError("Base evidence is not an object; send a full proposal.")
        if len(set(deletes)) != len(deletes) or set(deletes) - evidence.keys() or entries.keys() & deletes:
            raise ModelOutputValidationError("Delete each existing check at most once; do not also replace it.")
        for key in deletes:
            del evidence[key]
        evidence.update(deepcopy(entries))
    if "set_task" in patch:
        fields = patch["set_task"]
        if (not isinstance(fields, dict) or fields.keys() - {"request", "reference_reply"}
                or not all(isinstance(v, str) for v in fields.values()) or not isinstance(result.setdefault("task", {}), dict)):
            raise ModelOutputValidationError("set_task can replace only request/reference_reply strings on an object.")
        result["task"].update(fields)
    if "set_tool_calls" in patch:
        calls = patch["set_tool_calls"]
        if "patch_tool_calls" in patch or not isinstance(calls, list) or not all(isinstance(c, dict) for c in calls):
            raise ModelOutputValidationError("set_tool_calls needs a list of calls and cannot accompany patch_tool_calls.")
        result["tool_calls"] = deepcopy(calls)
    if "patch_tool_calls" in patch:
        changes, calls = patch["patch_tool_calls"], base_payload.get("tool_calls")
        if not isinstance(changes, dict) or not isinstance(calls, list):
            raise ModelOutputValidationError("patch_tool_calls needs a map of replacements and a base list.")
        changed = set()
        for key, call in changes.items():
            matches = [i for i, old in enumerate(calls) if str(i) == key or isinstance(old, dict) and old.get("id") == key]
            if len(matches) != 1 or matches[0] in changed or not isinstance(call, dict):
                raise ModelOutputValidationError(f"Invalid or duplicate patch_tool_calls replacement at {key!r}.")
            changed.add(matches[0])
            result["tool_calls"][matches[0]] = deepcopy(call)
    return result


def _decode_proposal_patch(value) -> dict:
    """Allow formatting repairs, never complete a truncated replacement or choose among packets."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        raise ModelOutputValidationError("<proposal_patch> must contain one JSON object, not an array or multiple packets.")
    text = value.strip()
    stack, in_string, escaped, end, mismatch = [], False, False, None, False
    if text.startswith("{"):
        for index, char in enumerate(text):
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
            elif char == '"':
                in_string = True
            elif char in "{[":
                stack.append(char)
            elif char in "}]":
                if not stack or stack.pop() != {"}": "{", "]": "["}[char]:
                    mismatch = True
                    break
                if not stack:
                    end = index + 1
                    break
    if end is None:
        # Recover complete closed-tag patches that only dropped 1-3 trailing outer '}' braces,
        # while still rejecting arrays, open strings, or truncated array/value bodies.
        if (not mismatch and not in_string and text.endswith("}")
                and 1 <= len(stack) <= 3 and all(ch == "{" for ch in stack)):
            try:
                recovered = loads_lenient(text + "}" * len(stack), object_pairs_hook=unique_json_keys)
            except json.JSONDecodeError:
                recovered = None
            if isinstance(recovered, dict):
                return recovered
        raise ModelOutputValidationError(
            "<proposal_patch> requires one complete root JSON object; the packet is truncated or has mismatched brackets."
        )
    if not re.fullmatch(r"(?:\s|\}|<\|(?:end|eot_id|im_end)\|>)*", text[end:]):
        raise ModelOutputValidationError("<proposal_patch> contains ambiguous trailing content after its JSON object.")
    try:
        return loads_lenient(text[:end], object_pairs_hook=unique_json_keys)
    except json.JSONDecodeError as exc:
        raise ModelOutputValidationError(
            f"<proposal_patch> must contain one valid JSON object: {exc.msg} at "
            f"{json_error_context(text, exc)}. Check brackets there and escape quotes inside strings."
        ) from exc


def _proposal_payload(final_text: str, base_payload: dict | None = None, *, freeze_plan: bool = False) -> dict:
    """The <proposal> packet; a tag quoted in prose or a fenced block after prose still yields the last object."""
    blocks = parse_structured_output(final_text, object_pairs_hook=unique_json_keys)
    if "proposal_patch" in blocks:
        if base_payload is None or "proposal" in blocks:
            raise ModelOutputValidationError("Send a full <proposal> without a patch when there is no unambiguous base.")
        patch = _decode_proposal_patch(blocks["proposal_patch"])
        return apply_proposal_patch(base_payload, patch, freeze_plan=freeze_plan)
    tagged = blocks.get("proposal")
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


def proposal_feedback(task: Task, failure: str, *, draft: dict | None = None) -> str:
    """Give Propose its failed task/call/evidence packet for repair."""
    if task.spec is None or (not task.query and draft is None):
        return failure
    proposal = draft if draft is not None else {
        "task": {
            "request": task.query,
            "reference_reply": task.construction.get("reference_reply"),
        },
        "tool_calls": task.construction.get("tool_calls", []),
        "evidence": task.construction.get("evidence", {}),
    }
    text = json.dumps(proposal, ensure_ascii=False, separators=(",", ":"))
    if draft is not None and len(text) > 65536:
        # Never send truncated evidence or spend the whole new session on a rejected draft.
        text = json.dumps({"task": draft["task"], "tool_calls": draft["tool_calls"]}, ensure_ascii=False)
        if len(text) > 65536:
            return failure
        return f"{failure}\n# Failed proposal (evidence omitted for size; rebuild all bindings)\n{text}"
    return f"{failure}\n# Failed proposal\n{text}"
