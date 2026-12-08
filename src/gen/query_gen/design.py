"""Design record-independent goals using a bounded opening-world inventory."""
from __future__ import annotations

from collections import Counter
import json
from typing import TYPE_CHECKING, Optional, Sequence, Tuple

from src.gen.task_contract import (
    MAX_CHECKS,
    MAX_INITIAL_CHECKS,
    MAX_PRESERVATION_CHECKS,
    TaskSpec,
    json_payload,
    parse_task_spec,
    phase_quality_target,
)
from src.gen.evidence import last_payload
from src.tools.tool_documentation import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import truncate
from src.utils.hashing import sha256_text
from src.gen.query_gen.complexity import leaves
from src.gen.query_gen.difficulty import pool_guidance, public_witness_summary
from src.gen.query_gen.query import Task, render_ladder, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary


from src.gen.query_gen.prompts import DESIGN_EVOLVE_PROMPT, DESIGN_EVOLVE_USER_PROMPT, DESIGN_USER_PROMPT

if TYPE_CHECKING:
    from .run import QueryGenContext


_INVENTORY_MAX_COLLECTIONS_PER_ENV = 20
_INVENTORY_MAX_FACETS = 6
_INVENTORY_MAX_NUMERIC = 3
_OUTCOME_FIELDS = ("status", "state", "stage", "decision", "outcome")
_CATEGORY_SUFFIXES = ("_type", "_kind", "_tier", "_class", "_priority", "_category", "_mode", "_level", "_role")
_ID_SUFFIXES = ("_id", "_key", "_code", "_ref", "_hash", "_sha256", "_version")


def _is_outcome(field: str) -> bool:
    return field in _OUTCOME_FIELDS or field.endswith(tuple(f"_{name}" for name in _OUTCOME_FIELDS))


def _is_category(field: str) -> bool:
    return field in {"type", "kind", "tier", "priority", "category", "role"} or field.endswith(_CATEGORY_SUFFIXES)


def render_opening_inventory(state: dict) -> str:
    """Show Design bounded collection counts, outcome/category facets, and numeric ranges without record IDs."""
    inventory = {}
    for env, world in state.items():
        if not isinstance(world, dict):
            continue
        collections = {}
        eligible = 0
        for name, value in world.items():
            if isinstance(value, dict) and all(isinstance(row, dict) for row in value.values()):
                rows = list(value.values())
            elif isinstance(value, list) and all(isinstance(row, dict) for row in value):
                rows = value
            else:
                continue
            eligible += 1
            if len(collections) >= _INVENTORY_MAX_COLLECTIONS_PER_ENV:
                continue
            entry = {"rows": len(rows)}
            facets = {}
            ranges = {}
            fields = sorted(
                {field for row in rows for field in row},
                key=lambda field: (0 if _is_outcome(field) else 1 if _is_category(field) else 2, field),
            )
            for field in fields:
                values = [row.get(field) for row in rows if row.get(field) is not None]
                if not values:
                    continue
                if len(facets) < _INVENTORY_MAX_FACETS:
                    if all(type(item) is bool for item in values):
                        if field.startswith(("is_", "has_")) or field in {"active", "enabled"}:
                            facets[field] = {"true": sum(values), "observed": len(values)}
                    elif _is_outcome(field) or _is_category(field):
                        if all(isinstance(item, str) and len(item) <= 40 for item in values):
                            counts = Counter(values)
                            # Two-letter upper-case values are region codes (e.g. a `state` field), not outcomes
                            if len(counts) <= 6 and not all(len(item) == 2 and item.isupper() for item in counts):
                                facets[field] = dict(sorted(counts.items()))
                if (len(ranges) < _INVENTORY_MAX_NUMERIC and len(values) >= 2
                        and field != "id" and not field.endswith(_ID_SUFFIXES)
                        and all(type(item) in (int, float) for item in values)):
                    lo, hi = min(values), max(values)
                    if lo != hi:
                        ranges[field] = {"min": lo, "max": hi, "distinct": len(set(values))}
            if facets:
                entry["facets"] = facets
            if ranges:
                entry["ranges"] = ranges
            collections[name] = entry
        inventory[env] = {
            "collections": collections,
            "omitted_collections": eligible - len(collections),
        }
    return json.dumps(inventory, ensure_ascii=False, indent=2)


def _phase_manifest(context: QueryGenContext) -> list:
    """Private phase claims and citations; saved readback is refreshed before Design uses it."""
    if not context.turns:
        return list(context.current_scenario.seed_receipt.get("manifest") or [])
    advance = context.turns[-1].advance
    if not advance:
        return []
    return list(getattr(advance, "seed_manifest", None) or ()) + list(getattr(advance, "advance_manifest", None) or ())


def _manifest_line(item: dict, state: dict) -> str:
    """Read the current opening, never promote a saved author claim/readback to public authority."""
    from src.gen.scen_gen import _seed_manifest

    checked, dropped = _seed_manifest([item], state)
    label = f"- Author claim (meaning unverified): {item['claim']}"
    if checked:
        return label + " - " + "; ".join(checked[0]["resolved"][:4])
    problems = "; ".join(dropped[0]["problems"][:3]) if dropped else "no current path evidence"
    return label + f" - Unsupported in this opening: {problems}"


def _recent_cross_batch_tasks(gen, context: QueryGenContext, active: list[str]) -> str:
    """Compact digest of recent sibling-batch goals/families so Design varies task structures."""
    from pathlib import Path
    from src.gen.eco_gen.registry import read_prior_storylines

    folders = getattr(gen, "_task_folders", None) or {}
    folder = folders.get(getattr(context, "id", None)) or getattr(gen, "batch_folder", None)
    if folder is None:
        return "None."
    folder = Path(folder)
    task_root = folder.parent
    if not task_root.is_dir():
        return "None."
    target = active[0] if active else ""
    try:
        lines = read_prior_storylines(
            task_root, target, folder, limit=5, include_recent=True, related_envs=active,
        )
    except Exception:
        return "None."
    if not lines:
        return "None."
    return "\n".join(f"- {truncate(line, 420)}" for line in lines)


def _context_fields(gen, context: QueryGenContext, manifest: str) -> dict:
    """The phase context Design and its evolve pass share."""
    turn = context.current_turn
    pending = context.current_scenario.pending_phases
    active = gen._active_envs(context)
    opening_state = {env: turn.init_state[env] for env in active if env in turn.init_state}
    situation = pending[0].event.situation
    past_work = []
    for index, past in enumerate(context.turns):
        task = past.best_task
        if past is turn or not task or not task.spec:
            continue
        reviewed = task.construction.get("judges", {}).get("review", {}).get("items", {})
        past_work.append({
            "turn": index + 1, "goal": task.spec.goal, "reviewed": bool(reviewed),
            "family": reviewed.get("quality", {}).get("family"),
            "grader_qualified": task.grade_trustworthy,
            "choices": reviewed.get("quality", {}).get("choices", []),
            "goal_narrowing": reviewed.get("quality", {}).get("goal_narrowing", ""),
            "decisions": [{"decision": item["decision"], "evidence": item["evidence"]}
                          for item in reviewed.get("quality", {}).get("choices", [])
                          if item.get("kind") == "consumer_selected"],
        })
    # context.turns contains committed turns only, not the current draft.
    turn_index = len(context.turns)
    target = phase_quality_target(context.plan, turn_index)
    target_pool = target.get("target_pool", getattr(gen.config, "target_pool", "standard_rl"))
    # Keep the reserved target as recorded; the private guidance is not a success condition.
    difficulty_guidance = pool_guidance(target_pool)
    witness = public_witness_summary(context.current_scenario.seed_receipt if not context.turns else None)
    difficulty_guidance += "\nSeed preflight (not proof of semantic topology): " + json.dumps(witness, ensure_ascii=False)
    return dict(
        scenario=context.current_scenario.narrative,
        quality_target=json.dumps(target, ensure_ascii=False),
        persona=context.persona,
        ladder=render_ladder(context.current_scenario),
        clock=context.current_time or "unspecified",
        event=pending[0].event.description,
        public_input=pending[0].event.public_input or "None: use public world evidence.",
        situation=situation + "\n\n" + render_materialized_boundary(context, pending[0].id),
        tools=render_tools(context.assistant_tools, mode="md"),
        history=render_turns(context.turns),
        difficulty=json.dumps(past_work, ensure_ascii=False) if past_work else "No earlier task.",
        recent_tasks=_recent_cross_batch_tasks(gen, context, active),
        inventory=render_opening_inventory(opening_state),
        manifest=manifest + "\n\n# Private Generation Objective (advisory, not public evidence)\n" + difficulty_guidance,
        max_plan_calls=gen.config.max_plan_calls,
    )


def _design_disposition(value: object, public_input: str, tools: list) -> TaskSpec | dict:
    """Authenticate a terminal contradiction's sources, not its semantic entailment.

    Only immutable input and the active public contract can support this early exit.
    Private inventories and rejected exploration opinions are deliberately not sources.
    """
    raw = json_payload(value)
    if not isinstance(raw, dict) or "rejection" not in raw:
        return parse_task_spec(raw, authoring=True, max_checks=MAX_INITIAL_CHECKS)
    rejection = raw["rejection"]
    fields = {"reason", "evidence", "duty_quote", "tool", "tool_quote"}
    if (set(raw) != {"rejection"} or not isinstance(rejection, dict) or set(rejection) != fields
            or not all(isinstance(rejection[key], str) and rejection[key].strip() for key in fields)):
        raise ModelOutputValidationError(
            "Design rejection needs exactly reason, evidence, duty_quote, tool and tool_quote strings."
        )
    if rejection["reason"] not in {"scope_contradiction", "unsupported_transition", "inaccessible_evidence"}:
        raise ModelOutputValidationError("Terminal Design rejection needs an immutable public contradiction, not difficulty.")
    if not public_input or rejection["duty_quote"] not in public_input:
        raise ModelOutputValidationError("Design duty_quote must occur exactly in immutable public input.")
    tool = next((item for item in tools if item["function"]["name"] == rejection["tool"]), None)
    document = render_tools([tool], mode="md") if tool else ""
    if not document or rejection["tool_quote"] not in document:
        raise ModelOutputValidationError("Design tool_quote must occur exactly in the named active public tool contract.")
    return {"rejection": dict(rejection), "source_sha256": {
        "public_input": sha256_text(public_input), "tool_contract": sha256_text(document),
    }}


@retry("design_agent")
async def design(
    gen,
    context: QueryGenContext,
    rejected: Sequence[Tuple[TaskSpec, str]] = (),
    *,
    sub_id: str,
) -> TaskSpec | dict:
    """Create a TaskSpec or a source-authenticated immutable-input rejection."""
    context.start_turn()
    assert context.current_scenario.pending_phases, "Design requires a pending phase."
    # A new turn may unlock the next phase's environments
    gen._prepare_context(context)

    def build_prompt() -> str:
        return DESIGN_USER_PROMPT.format(
            **_context_fields(
                gen, context, "\n".join(
                    _manifest_line(item, context.current_turn.init_state) for item in _phase_manifest(context)
                ) or "None",
            ),
            # Goal and checks only: the full spec invites copying the rejected design back
            rejected="\n".join(
                f"- {reason}\n" + json.dumps({
                    "goal": item.goal,
                    "checks": [{"id": check.id, "intent": check.intent} for check in item.checks],
                    "rationale": item.rationale,
                }, ensure_ascii=False)
                for item, reason in rejected
            ) or "None",
        )

    output_json = await gen._run_stage(
        gen.design_agent,
        id=context.id,
        sub_id=sub_id,
        context=context,
        tags=("spec",),
        bare_json_tag="spec",
        build_prompt=build_prompt,
    )
    disposition = _design_disposition(
        last_payload(output_json["spec"]), context.current_scenario.pending_phases[0].event.public_input,
        context.assistant_tools,
    )
    if isinstance(disposition, TaskSpec):
        gen.logger.logger.info("✏️ Design | %s", disposition.goal)
    return disposition


EVOLVE_OPERATORS = ("depth", "breadth")
_RESULT_BRIEF = 600 # Characters of one parent call result Design sees


def _spec_json(spec: TaskSpec) -> str:
    return json.dumps({
        "goal": spec.goal, "rationale": spec.rationale, "levers": spec.levers,
        "checks": [{"id": check.id, "evidence_kind": check.evidence_kind, "intent": check.intent,
                    "mistake": check.mistake} for check in spec.checks],
    }, ensure_ascii=False, indent=2)


def _parent_calls(parent: Task) -> str:
    """The parent reference's executed calls with abbreviated results."""
    rows, trajectory = [], parent.reference.trajectory
    for index, step in enumerate(trajectory):
        if step.get("role") != "assistant" or not step.get("tools"):
            continue
        results = trajectory[index + 1].get("tools") or [] if index + 1 < len(trajectory) else []
        for position, call in enumerate(step["tools"]):
            result = str(results[position].get("result", "")) if position < len(results) else ""
            rows.append({"tool": call["name"], "arguments": call.get("arguments"), "result": truncate(result, _RESULT_BRIEF)})
    return json.dumps(rows, ensure_ascii=False, indent=2)


def _touched_ids(parent: Task) -> set:
    """Scalar argument values of the parent's calls: the records its solution addressed."""
    return {
        str(value) for step in parent.reference.trajectory if step.get("role") == "assistant"
        for call in step.get("tools") or [] for value in leaves(call.get("arguments"))
        if isinstance(value, (str, int)) and not isinstance(value, bool)
    }


def _marked_manifest(context: QueryGenContext, parent: Task) -> str:
    """Current path evidence with argument-mention hints, never proof the parent resolved a claim."""
    touched = _touched_ids(parent)
    lines = []
    for item in _phase_manifest(context):
        records = {pointer.strip("/").split("/")[2] for pointer in item.get("paths") or [] if pointer.count("/") >= 3}
        lines.append(_manifest_line(item, context.current_turn.init_state)
                     + (" (record mentioned in parent arguments)" if records & touched
                        else " (no record match in parent arguments)"))
    return "\n".join(lines) or "None"


def _parent_locked_summary(parent: Task) -> str:
    """Compact summary of each parent check's host-preserved scopes and unchanged paths."""
    evidence = (parent.construction or {}).get("evidence") or {}
    if not evidence:
        return "None"
    rows = []
    for check in parent.spec.checks:
        entry = evidence.get(check.id) or {}
        binding = entry.get("binding") if isinstance(entry, dict) else None
        if not isinstance(binding, dict):
            continue
        unchanged = []
        scopes = []
        for assertion in binding.get("assertions") or []:
            if assertion.get("op") == "unchanged":
                unchanged.append({
                    "env": assertion.get("env"),
                    "path": assertion.get("path"),
                    "where": assertion.get("where") or {},
                })
            else:
                scopes.append(truncate(str(assertion.get("scope") or ""), 140))
        row = {
            "check_id": check.id,
            "evidence_kind": check.evidence_kind,
            **({"unchanged_targets": unchanged} if unchanged else {}),
            **({"scopes": scopes[:3]} if scopes else {}),
        }
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False, indent=2) if rows else "None"


def _child_spec(output_json: dict, parent: TaskSpec) -> Tuple[TaskSpec, dict]:
    """Parse an evolve answer and check the child keeps the parent and changes only what its operator names."""
    operator = json_payload(last_payload(output_json["operator"]))
    if (not isinstance(operator, dict) or set(operator) != {"name", "check_ids"}
            or operator["name"] not in EVOLVE_OPERATORS or not isinstance(operator["check_ids"], list)
            or not operator["check_ids"] or not all(isinstance(item, str) for item in operator["check_ids"])):
        raise ModelOutputValidationError(
            '<operator> must be {"name": "depth" or "breadth", "check_ids": [check ids]}.'
        )
    # The noop judge may relabel idle subgoals past the cap; a child keeps every parent check as it is
    preserved = sum(check.evidence_kind == "preservation" for check in parent.checks)
    spec = parse_task_spec(last_payload(output_json["spec"]), authoring=True,
                           max_preservation=max(MAX_PRESERVATION_CHECKS, preserved),
                           max_checks=MAX_CHECKS)
    before = {check.id: check for check in parent.checks}
    after = {check.id: check for check in spec.checks}
    named = set(operator["check_ids"])
    if missing := sorted(set(before) - set(after)):
        raise ModelOutputValidationError(f"The child must keep every parent check; missing: {missing}.")
    if operator["name"] == "depth" and named != set(after) - set(before):
        raise ModelOutputValidationError(
            "depth adds new checks: check_ids must list exactly the child's new check ids "
            f"({sorted(set(after) - set(before))}), none of the parent's."
        )
    if operator["name"] == "breadth" and (set(after) != set(before) or not named <= set(before)):
        raise ModelOutputValidationError(
            "breadth widens parent checks: keep exactly the parent's check ids and name only those you widened."
        )
    changed = sorted(
        check_id for check_id, check in before.items() if check_id not in named
        and (after[check_id].intent, after[check_id].evidence_kind) != (check.intent, check.evidence_kind)
    )
    if changed:
        raise ModelOutputValidationError(
            f"Checks your operator does not name must keep their intent and evidence_kind exactly: {changed}."
        )
    return spec, {"name": operator["name"], "check_ids": sorted(named)}


@retry("design_agent")
async def evolve_design(
    gen,
    context: QueryGenContext,
    parent: Task,
    *,
    headroom: str,
    sub_id: str,
    rejected_attempt: str = "",
) -> Optional[Tuple[TaskSpec, dict]]:
    """Ask Design for a child of a judged parent and its operator; None when the world supports no change."""
    agent = gen.design_agent.clone(instructions=DESIGN_EVOLVE_PROMPT)

    def build_prompt() -> str:
        return DESIGN_EVOLVE_USER_PROMPT.format(
            **_context_fields(gen, context, _marked_manifest(context, parent)),
            parent_spec=_spec_json(parent.spec), parent_request=parent.query,
            parent_calls=_parent_calls(parent),
            parent_locked=_parent_locked_summary(parent),
            headroom=headroom,
            rejected_attempt=(
                f"\n# Prior Failed Evolution Attempt (avoid this conflict; choose a non-colliding operator/scope)\n"
                f"{rejected_attempt}\n"
                if rejected_attempt else ""
            ),
        )

    output_json = await gen._run_stage(
        agent, id=context.id, sub_id=sub_id, context=context, build_prompt=build_prompt,
    )
    if "no_change" in output_json:
        gen.logger.logger.info("🧬 Evolve | no supported change: %s", truncate(str(output_json["no_change"]), 300))
        return None
    if "spec" not in output_json or "operator" not in output_json:
        raise ModelOutputValidationError(
            "Reply with <operator>...</operator> and <spec>...</spec>, or only <no_change>...</no_change>."
        )
    spec, operator = _child_spec(output_json, parent.spec)
    gen.logger.logger.info("🧬 Evolve | %s %s | %s", operator["name"], ", ".join(operator["check_ids"]), spec.goal)
    return spec, operator
