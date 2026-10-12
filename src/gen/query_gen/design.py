"""Design record-independent goals using a bounded opening-world inventory."""
from __future__ import annotations

from collections import Counter
import json
from typing import TYPE_CHECKING, Sequence, Tuple

from src.gen.task_contract import (
    TaskSpec,
    parse_task_spec,
)
from src.gen.evidence import last_payload
from src.tools.tool_template import render_tools
from src.gen.query_gen.execute import probe_outcome
from src.utils.decorator import retry
from src.gen.query_gen.query import render_ladder, render_turns
from src.gen.query_gen.prompts import DESIGN_USER_PROMPT

if TYPE_CHECKING:
    from .run import QueryGenContext


_INVENTORY_MAX_COLLECTIONS_PER_ENV = 20
_INVENTORY_MAX_FACETS = 5
_OUTCOME_FIELDS = ("status", "state", "stage", "decision", "outcome")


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


def _render_probe(probe: dict | None) -> str:
    """The measured outcome of one ordinary solver attempt on an earlier task."""
    outcome = probe_outcome(probe)
    if outcome == "missing":
        return "solver probe unavailable"
    if outcome == "solved":
        return f"an ordinary solver completed it in {probe.get('calls', '?')} calls"
    if outcome == "inconclusive":
        return f"an ordinary solver stopped before finishing ({probe['termination']}), which is inconclusive"
    return f"an ordinary solver failed {', '.join(probe['failed_checks']) or 'to finish'}"


def _phase_manifest(context: QueryGenContext) -> list:
    """Complications Seed planted and the host checked for this phase's environments."""
    if not context.turns:
        return list(context.current_scenario.seed_receipt.get("manifest") or [])
    advance = context.turns[-1].advance
    return list(advance.seed_manifest) if advance else []


def _manifest_line(item: dict) -> str:
    """One planted complication as `claim - path = resolved value`, so Design reads the seeded truth."""
    return f"- {item['claim']}" + (" - " + "; ".join(item["resolved"][:4]) if item.get("resolved") else "")


@retry("design_agent")
async def design(
    gen,
    context: QueryGenContext,
    rejected: Sequence[Tuple[TaskSpec, str]] = (),
    *,
    sub_id: str,
) -> TaskSpec:
    """Create the record-independent TaskSpec for the current phase."""
    turn = context.start_turn()
    pending = context.current_scenario.pending_phases
    assert pending, "Design requires a pending phase."
    # A new turn may unlock the next phase's environments
    gen._prepare_context(context)
    active = gen._active_envs(context)
    agent = gen.design_agent

    def build_prompt() -> str:
        opening_state = {
            env: turn.init_state[env] for env in active if env in turn.init_state
        }
        situation = pending[0].event.situation
        advance = context.turns[-1].advance if context.turns else None
        if advance and advance.summary:
            situation += (
                "\n\nBoundary author's note on what was actually materialized (authoritative "
                f"where it differs from the situation):\n{advance.summary}"
            )
        prompt = DESIGN_USER_PROMPT.format(
            scenario=context.current_scenario.narrative,
            persona=context.persona,
            ladder=render_ladder(context.current_scenario),
            clock=context.current_time or "unspecified",
            event=pending[0].event.description,
            situation=situation,
            tools=render_tools(context.assistant_tools, mode="md"),
            history=render_turns(context.turns),
            difficulty="\n".join(
                f"- Turn {index + 1}: levers: "
                f"{', '.join(item['lever'] for item in past.best_task.spec.levers)} | "
                f"{_render_probe(past.best_task.construction.get('solver_probe'))}"
                for index, past in enumerate(context.turns)
                if past.best_task and past.best_task.spec
            ) or "No earlier task.",
            inventory=render_opening_inventory(opening_state),
            manifest="\n".join(_manifest_line(item) for item in _phase_manifest(context)) or "None",
            # Goal and checks only: the full spec invites copying the rejected design back
            rejected="\n".join(
                f"- {reason}\n" + json.dumps({
                    "goal": item.goal,
                    "checks": [{"id": check.id, "intent": check.intent} for check in item.checks],
                }, ensure_ascii=False)
                for item, reason in rejected
            ) or "None",
            max_plan_calls=gen.config.max_plan_calls,
        )
        if context.evolution_feedback:
            prompt += "\n\n# Sibling evolution (private guidance, not rejected goals)\n" + context.evolution_feedback
        return prompt

    output_json = await gen._run_stage(
        agent,
        id=context.id,
        sub_id=sub_id,
        context=context,
        tags=("spec",),
        bare_json_tag="spec",
        build_prompt=build_prompt,
    )
    spec = parse_task_spec(last_payload(output_json["spec"]), authoring=True)
    gen.logger.logger.info("✏️ Design | %s", spec.goal)
    return spec
