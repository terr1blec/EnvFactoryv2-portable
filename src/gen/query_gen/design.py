"""Design record-independent goals using a bounded opening-world inventory."""
from __future__ import annotations

from collections import Counter
import json
from typing import TYPE_CHECKING, Optional, Sequence, Tuple

from src.gen.task_contract import (
    MAX_CHECKS,
    MAX_INITIAL_CHECKS,
    MAX_HARD_INITIAL_CHECKS,
    MAX_PRESERVATION_CHECKS,
    TaskSpec,
    json_payload,
    parse_task_spec,
    validate_hard_lever_mix,
)
from src.gen.evidence import last_payload
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import truncate
from src.gen.query_gen.complexity import leaves
from src.gen.query_gen.execute import is_readonly_variant
from src.gen.query_gen.obstructions import WorldObstruction
from src.gen.query_gen.query import Task, phase_public_input, render_ladder, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary


from src.gen.query_gen.prompts import (
    DESIGN_EVOLVE_PROMPT, DESIGN_EVOLVE_USER_PROMPT, DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM, DESIGN_HARD_MODE_ADDENDUM,
    DESIGN_HARD_READONLY_AGENT_PROMPT, DESIGN_READONLY_AGENT_PROMPT,
    DESIGN_READONLY_EVOLVE_PROMPT, DESIGN_READONLY_MODE_ADDENDUM, DESIGN_USER_PROMPT,
)

if TYPE_CHECKING:
    from .run import QueryGenContext


_INVENTORY_MAX_COLLECTIONS_PER_ENV = 20
_INVENTORY_MAX_FACETS = 5
_OUTCOME_FIELDS = ("status", "state", "stage", "decision", "outcome")
_QUANTITATIVE_TOKENS = (
    "amount", "balance", "budget", "cap", "capacity", "cost", "gallons", "hours", "limit",
    "pounds", "price", "qty", "quantity", "remaining", "subtotal", "total", "volume",
    "weight", "acres", "units",
)
_DESIGN_COMMENTARY_KEYS = frozenset({"note", "notes", "comment", "comments", "_note", "_comment"})


def _is_commentary_key(key: str) -> bool:
    return key in _DESIGN_COMMENTARY_KEYS or key.endswith(("_note", "_notes", "_comment"))


def _strip_design_commentary(raw):
    """Drop harmless commentary-only keys (e.g. checks_note) when all required spec fields are present."""
    if not isinstance(raw, dict):
        return raw
    required = {"goal", "rationale", "levers", "checks"}
    if not required <= set(raw):
        return raw
    extra = set(raw) - required
    if extra and all(isinstance(k, str) and _is_commentary_key(k) for k in extra):
        return {k: v for k, v in raw.items() if k in required}
    return raw


def _base_record_key(key: str) -> str:
    text = str(key)
    for sep in ("@v", "@", ":", "#"):
        if sep in text:
            head, tail = text.rsplit(sep, 1)
            if tail.isdigit():
                return head
    return text


def _extract_collection_rows(value) -> tuple[set[str], list[dict]]:
    """Extract base record IDs and latest dict rows from flat dict, versioned-list dict, or list collections."""
    ids: set[str] = set()
    rows: list[dict] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(v, dict):
                ids.add(_base_record_key(k))
                rows.append(v)
            elif isinstance(v, list):
                dicts = [item for item in v if isinstance(item, dict)]
                if dicts:
                    ids.add(_base_record_key(k))
                    rows.append(dicts[-1])
    elif isinstance(value, list) and all(isinstance(r, dict) for r in value):
        rows.extend(value)
        for r in value:
            for id_key in ("id", "record_id"):
                if isinstance(r.get(id_key), str):
                    ids.add(_base_record_key(r[id_key]))
    return ids, rows


def render_link_coverage_summary(state: dict, *, max_lines: int = 10) -> str:
    """Record-independent aggregate link coverage across/within collections and empty-collection notices (no record IDs)."""
    col_ids: dict[tuple[str, str], set[str]] = {}
    col_refs: dict[tuple[str, str], set[str]] = {}
    empty_cols: list[str] = []
    for env, world in state.items():
        if not isinstance(world, dict):
            continue
        for name, value in world.items():
            if isinstance(value, (dict, list)) and len(value) == 0:
                empty_cols.append(f"{env}.{name}")
                continue
            ids, rows = _extract_collection_rows(value)
            if not rows:
                continue
            if ids:
                col_ids[(env, name)] = ids
            refs: set[str] = set()
            for row in rows:
                for k, v in row.items():
                    if isinstance(v, str) and (k.endswith("_id") or k in {"id", "ref", "target"}):
                        refs.add(_base_record_key(v))
                for sub in row.values():
                    if isinstance(sub, list):
                        for item in sub:
                            if isinstance(item, dict):
                                for k, v in item.items():
                                    if isinstance(v, str) and k.endswith("_id"):
                                        refs.add(_base_record_key(v))
            if refs:
                col_refs[(env, name)] = refs

    lines: list[str] = []
    for (c_env, child), refs in sorted(col_refs.items()):
        for (p_env, parent), pids in sorted(col_ids.items()):
            if (c_env, child) == (p_env, parent):
                continue
            linked = len(refs & pids)
            if 0 < linked < len(pids):
                lines.append(
                    f"- {c_env}.{child} references {linked}/{len(pids)} distinct {p_env}.{parent} "
                    f"({len(pids) - linked} {parent} have no linked {child})"
                )
                if len(lines) >= max_lines - (1 if empty_cols else 0):
                    break
        if len(lines) >= max_lines - (1 if empty_cols else 0):
            break
    if empty_cols:
        lines.append(
            f"- Empty collections (0 existing rows; nothing to revise, only create): {', '.join(sorted(empty_cols)[:8])}"
        )
    return "\n".join(lines)


def _is_outcome(field: str) -> bool:
    return field in _OUTCOME_FIELDS or field.endswith(tuple(f"_{name}" for name in _OUTCOME_FIELDS))


def render_opening_inventory(state: dict) -> str:
    """Show Design bounded collection counts and outcome flags, without record identities."""
    inventory = {}
    for env, world in state.items():
        if not isinstance(world, dict):
            continue
        collections = {}
        eligible = 0
        for name, value in world.items():
            if isinstance(value, dict) and all(isinstance(row, dict) for row in value.values()):
                rows = list(value.values())
            elif isinstance(value, dict) and value and all(
                isinstance(v, list) and v and all(isinstance(item, dict) for item in v)
                for v in value.values()
            ):
                rows = [v[-1] for v in value.values()]
            elif isinstance(value, list) and all(isinstance(row, dict) for row in value):
                rows = value
            else:
                continue
            eligible += 1
            if len(collections) >= _INVENTORY_MAX_COLLECTIONS_PER_ENV:
                continue
            entry = {"rows": len(rows)}
            facets = {}
            fields = sorted({field for row in rows for field in row}, key=lambda field: (not _is_outcome(field), field))
            for field in fields:
                if len(facets) >= _INVENTORY_MAX_FACETS:
                    break
                values = [row.get(field) for row in rows if row.get(field) is not None]
                if not values:
                    continue
                if all(type(item) is bool for item in values):
                    if field.startswith(("is_", "has_")) or field in {"active", "enabled"}:
                        facets[field] = {"true": sum(values), "observed": len(values)}
                elif _is_outcome(field):
                    if all(isinstance(item, str) and len(item) <= 40 for item in values):
                        counts = Counter(values)
                        # Two-letter upper-case values are region codes (e.g. a `state` field), not outcomes
                        if len(counts) <= 4 and not all(len(item) == 2 and item.isupper() for item in counts):
                            facets[field] = dict(sorted(counts.items()))
            if facets:
                entry["facets"] = facets
            collections[name] = entry
        inventory[env] = {
            "collections": collections,
            "omitted_collections": eligible - len(collections),
        }
    return json.dumps(inventory, ensure_ascii=False, indent=2)


def render_opening_schema_summary(state: dict, *, max_collections_per_env: int = 20, max_fields: int = 16) -> str:
    """Expose collection shapes and quantitative totals, never individual records."""
    lines = []
    for env, world in state.items():
        if not isinstance(world, dict):
            continue
        shown = 0
        for name, value in world.items():
            if shown >= max_collections_per_env:
                break
            _, rows = _extract_collection_rows(value)
            if not rows:
                continue
            fields = sorted({field for row in rows for field in row})
            labels = fields[:max_fields]
            if len(labels) < len(fields):
                labels.append(f"+{len(fields) - len(labels)} more")
            line = f"- {env}.{name} ({len(rows)} rows): fields=[{', '.join(labels)}]"
            stats = []
            for field in fields:
                key = field.lower()
                if key.endswith(("_id", "_ids")) or not any(token in key for token in _QUANTITATIVE_TOKENS):
                    continue
                values = [row[field] for row in rows if row.get(field) is not None]
                if values and all(type(v) in (int, float) for v in values):
                    total, low, high = (round(n, 6) for n in (sum(values), min(values), max(values)))
                    stats.append(f"{field}: sum={total} [{low}..{high}]")
                    if len(stats) == 4:
                        break
            lines.append("; ".join([line, *stats]))
            shown += 1
    return "\n".join(lines)


def _phase_manifest(context: QueryGenContext) -> list:
    """Complications Seed or Advance planted and the host checked for this phase's environments."""
    if not context.turns:
        return list(context.current_scenario.seed_receipt.get("manifest") or [])
    advance = context.turns[-1].advance
    if not advance:
        return []
    return list(getattr(advance, "seed_manifest", None) or ()) + list(getattr(advance, "advance_manifest", None) or ())


def _manifest_line(item: dict) -> str:
    """One planted complication as `claim - path = resolved value`, so Design reads the seeded truth."""
    return f"- {item['claim']}" + (" - " + "; ".join(item["resolved"][:4]) if item.get("resolved") else "")


def _context_fields(gen, context: QueryGenContext, manifest: str, task: Task | None = None) -> dict:
    """The phase context Design and its evolve pass share."""
    turn = context.current_turn
    scenario = context.current_scenario
    public_input = phase_public_input(scenario, task)
    phase = next((item for item in scenario.phases if task is not None and task.covered == [item.id]), None)
    phase = phase or scenario.pending_phases[0]
    active = gen._active_envs(context)
    opening_state = {env: turn.init_state[env] for env in active if env in turn.init_state}
    situation = phase.event.situation
    return dict(
        scenario=context.current_scenario.narrative,
        persona=context.persona,
        ladder=render_ladder(context.current_scenario),
        clock=context.current_time or "unspecified",
        event=phase.event.description,
        public_input=public_input or "None: use public world evidence.",
        situation=situation + "\n\n" + render_materialized_boundary(context, phase.id),
        tools=render_tools(context.assistant_tools, mode="md"),
        history=render_turns(context.turns),
        difficulty="\n".join(
            f"- Turn {index + 1}: levers: "
            f"{', '.join(item['lever'] for item in past.best_task.spec.levers)}"
            for index, past in enumerate(context.turns)
            if past.best_task and past.best_task.spec
        ) or "No earlier task.",
        inventory=(
            render_opening_inventory(opening_state)
            + (
                "\n\nPartial link coverage (aggregate counts only; do not assume every upstream record has a downstream counterpart):\n"
                + coverage
                if (coverage := render_link_coverage_summary(opening_state))
                else ""
            )
            + (
                "\n\nCollection schemas and aggregate numeric ranges (no record IDs; use ONLY collections/fields "
                "listed here and in Available Tools):\n" + schema
                if (schema := render_opening_schema_summary(opening_state))
                else ""
            )
        ),
        manifest=manifest,
        max_plan_calls=gen.config.max_plan_calls,
    )


@retry("design_agent")
async def design(
    gen,
    context: QueryGenContext,
    rejected: Sequence[Tuple[TaskSpec, str]] = (),
    *,
    sub_id: str,
    world_obstructions: Sequence[WorldObstruction] | None = None,
) -> TaskSpec:
    """Create the record-independent TaskSpec for the current phase."""
    context.start_turn()
    assert context.current_scenario.pending_phases, "Design requires a pending phase."
    # A new turn may unlock the next phase's environments
    gen._prepare_context(context)
    tier = getattr(gen.config, "difficulty_tier", "standard")
    readonly = is_readonly_variant(context)

    def build_prompt() -> str:
        from src.gen.scen_gen.prompts import goal_hard_mode_addendum
        pending = context.current_scenario.pending_phases
        goal_kind = getattr(pending[0], "goal_kind", None) if pending else None
        mode_addendum = (
            DESIGN_READONLY_MODE_ADDENDUM if readonly
            else (DESIGN_HARD_MODE_ADDENDUM if tier == "hard" else "")
        )
        if tier == "hard" and not getattr(context, "family", None) and not readonly and goal_kind != "retrieve_explain":
            mode_addendum += goal_hard_mode_addendum(goal_kind)
        return DESIGN_USER_PROMPT.format(
            **_context_fields(
                gen, context, "\n".join(_manifest_line(item) for item in _phase_manifest(context)) or "None",
            ),
            # Goal and checks only: the full spec invites copying the rejected design back
            rejected="\n".join(
                f"- {reason}\n" + json.dumps({
                    "goal": item.goal,
                    "checks": [{"id": check.id, "intent": check.intent} for check in item.checks],
                }, ensure_ascii=False)
                for item, reason in rejected
            ) or "None",
        ) + mode_addendum + (
            "\nWorld obstructions observed on this opening world:\n"
            + json.dumps([w.prompt_entry() for w in world_obstructions], ensure_ascii=False)
            + "\nPivot to a genuinely different reachable goal or entity subset in the same difficulty tier. "
            "Rephrasing the blocked obligations is not a pivot."
            if world_obstructions else ""
        )

    design_agent = gen.design_agent
    if readonly and hasattr(design_agent, "clone"):
        design_agent = design_agent.clone(
            instructions=DESIGN_HARD_READONLY_AGENT_PROMPT if tier == "hard" else DESIGN_READONLY_AGENT_PROMPT,
        )

    output_json = await gen._run_stage(
        design_agent,
        id=context.id,
        sub_id=sub_id,
        context=context,
        tags=("spec",),
        bare_json_tag="spec",
        build_prompt=build_prompt,
    )
    raw_spec = _strip_design_commentary(json_payload(last_payload(output_json["spec"])))
    spec = parse_task_spec(raw_spec, authoring=True, difficulty_tier=tier,
                           max_checks=MAX_HARD_INITIAL_CHECKS if tier == "hard" else MAX_INITIAL_CHECKS)
    gen.logger.logger.info("✏️ Design | %s", spec.goal)
    return spec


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
    """Planted complications, each marked by whether the parent's solution addressed its record."""
    touched = _touched_ids(parent)
    lines = []
    for item in _phase_manifest(context):
        records = {pointer.strip("/").split("/")[2] for pointer in item.get("paths") or [] if pointer.count("/") >= 3}
        lines.append(_manifest_line(item) + (" (used by the parent)" if records & touched else " (unused)"))
    return "\n".join(lines) or "None"


def _parent_locked_summary(parent: Task) -> str:
    """Compact summary of each parent check's host-preserved scopes, unchanged paths, and unbound_fields."""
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
            **({"unbound_fields": sorted((binding.get("unbound_fields") or {}).keys())}
               if binding.get("unbound_fields") else {}),
        }
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False, indent=2) if rows else "None"


def _child_spec(
    output_json: dict, parent: TaskSpec, *, difficulty_tier: str = "standard",
) -> Tuple[TaskSpec, dict]:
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
    spec = parse_task_spec(
        _strip_design_commentary(json_payload(last_payload(output_json["spec"]))),
        authoring=True,
        max_preservation=max(MAX_PRESERVATION_CHECKS, preserved),
        max_checks=MAX_CHECKS,
    )
    # Only the lever mix is tier-specific here: noop relabeling may leave one state check.
    # Reapplying hard initial Design's check floors would reject that legitimate parent shape.
    if difficulty_tier == "hard":
        validate_hard_lever_mix(spec.levers)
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
    tier = getattr(gen.config, "difficulty_tier", "standard")
    readonly = is_readonly_variant(context)
    agent = gen.design_agent.clone(
        instructions=DESIGN_READONLY_EVOLVE_PROMPT if readonly else DESIGN_EVOLVE_PROMPT,
    )

    def build_prompt() -> str:
        return DESIGN_EVOLVE_USER_PROMPT.format(
            **_context_fields(gen, context, _marked_manifest(context, parent), task=parent),
            parent_spec=_spec_json(parent.spec), parent_request=parent.query,
            parent_calls=_parent_calls(parent),
            parent_locked=_parent_locked_summary(parent),
            headroom=headroom,
            rejected_attempt=(
                f"\n# Prior Failed Evolution Attempt (avoid this conflict; choose a non-colliding operator/scope)\n"
                f"{rejected_attempt}\n"
                if rejected_attempt else ""
            ),
        ) + (DESIGN_READONLY_MODE_ADDENDUM if readonly else "") + (
            DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM if tier == "hard" else ""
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
    spec, operator = _child_spec(output_json, parent.spec, difficulty_tier=tier)
    gen.logger.logger.info("🧬 Evolve | %s %s | %s", operator["name"], ", ".join(operator["check_ids"]), spec.goal)
    return spec, operator
