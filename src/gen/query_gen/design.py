"""Design a decision sketch for the current phase."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Sequence, Tuple

from src.gen.task_contract import (
    DecisionSketch,
    parse_decision_sketch,
    render_decision_sketch,
)
from src.gen.grade_gen.state import last_payload
from src.tools.tool_template import render_tools
from src.utils.decorator import retry
from src.utils.parser import truncate
from src.gen.query_gen.query import render_ladder
from src.gen.query_gen.prompts import DESIGN_STATE_USER_PROMPT, DESIGN_USER_PROMPT

if TYPE_CHECKING:
    from .run import QueryGenContext


_STATE_MAX_STR = 120 # Longest string body shown in Evolve prompts
_STATE_MAX_ROWS = 30 # Rows shown per table; the rest are listed by key
_STATE_MAX_NESTED = 200 # Longest inline JSON for a nested field value


def _compact_state(value, depth: int = 0):
    """Prune a state for prompts: long strings and nested field values truncated, big tables cut to their first rows."""
    if isinstance(value, str):
        return truncate(value, _STATE_MAX_STR)
    if depth >= 4 and isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
        return truncate(text, _STATE_MAX_NESTED) if len(text) > _STATE_MAX_NESTED else value
    if isinstance(value, dict):
        items = list(value.items())
        pruned = {key: _compact_state(item, depth + 1) for key, item in items[:_STATE_MAX_ROWS]}
        if len(items) > _STATE_MAX_ROWS:
            pruned["..."] = f"{len(items) - _STATE_MAX_ROWS} more rows: " + ", ".join(
                str(key) for key, _ in items[_STATE_MAX_ROWS:]
            )
        return pruned
    if isinstance(value, list):
        pruned = [_compact_state(item, depth + 1) for item in value[:_STATE_MAX_ROWS]]
        if len(value) > _STATE_MAX_ROWS:
            pruned.append(f"... {len(value) - _STATE_MAX_ROWS} more items")
        return pruned
    return value


def render_state(state: dict) -> str:
    """Render an Environment State for Evolve prompts; citation paths into the shown rows stay valid."""
    return json.dumps(_compact_state(state), ensure_ascii=False, indent=2)


@retry("design_agent", max_retries=1)
async def design(
    gen,
    context: QueryGenContext,
    rejected: Sequence[Tuple[DecisionSketch, str]] = (),
) -> DecisionSketch:
    """Design: choose the current phase's decision without binding concrete records.

    The sketch is private construction input; it becomes a task only after Stage 2 binds and
    executes it. `rejected` carries earlier sketches with their classified failure so the
    replacement proposal avoids them. One malformed output is retried in the same session.
    """
    turn = context.start_turn()
    pending = context.current_scenario.pending_phases
    assert pending, "sketch requires a pending phase."
    # A new turn may unlock the next phase's environments
    gen._prepare_context(context)
    active = gen._active_envs(context)
    agent = gen.design_agent

    def build_prompt() -> str:
        state = ""
        if not gen.config.sketch_hides_state:
            state = DESIGN_STATE_USER_PROMPT.format(
                init_state=render_state({
                    env: turn.init_state[env] for env in active if env in turn.init_state
                }),
            )
        return DESIGN_USER_PROMPT.format(
            scenario=context.current_scenario.narrative,
            persona=context.persona,
            ladder=render_ladder(context.current_scenario),
            clock=context.current_time or "unspecified",
            event=pending[0].event.description,
            tools=render_tools(context.assistant_tools, mode="md"),
            history=gen._render_turns(context.turns),
            state=state,
            rejected="\n".join(
                f"- {reason}\n{render_decision_sketch(item)}" for item, reason in rejected
            ) or "None",
            max_required_steps=gen.config.max_required_steps,
        )

    output_json = await gen._run_stage(
        agent,
        id=context.id,
        sub_id=f"{agent.name}:{len(context.turns)}:{len(turn.tasks)}",
        mailbox_sub_id=agent.name,
        context=context,
        tags=("sketch",),
        bare_json_tag="sketch",
        build_prompt=build_prompt,
    )
    sketch = parse_decision_sketch(last_payload(output_json["sketch"]))
    gen.logger.logger.info("✏️ Design | %s", sketch.decision)
    return sketch
