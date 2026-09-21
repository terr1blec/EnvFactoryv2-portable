"""Run one saved task as reference, witness, or contrast, without advancing the pipeline."""

import argparse
import asyncio
import json
import os
import sys
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.gen import Gen
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import Turn, load_scenario


def load_context(sample: dict, config: QueryGenConfig, *, scenario: int, turn: int,
                 task: int, run_id: str) -> QueryGenContext:
    """Reconstruct the selected task's opening, never its saved terminal state."""
    if min(scenario, turn, task) < 0:
        raise ValueError("Scenario, turn, and task indices must be nonnegative.")
    scenarios = [load_scenario(item) for item in deepcopy(sample["scenarios"])]
    selected = scenarios[scenario]
    saved_turn = selected.turns[turn]
    selected_task = saved_turn.tasks[task]
    if not selected_task.query.strip():
        raise ValueError("The selected candidate has no query to execute.")
    if len(selected_task.covered) != 1:
        raise ValueError("The selected task must cover exactly one phase.")
    phase_index = next(i for i, phase in enumerate(selected.phases)
                       if phase.id == selected_task.covered[0])
    for i, phase in enumerate(selected.phases):
        phase.status = "done" if i < phase_index else "pending"
        phase.skip_reason = ""
    selected.turns = selected.turns[:turn]
    context = QueryGenContext(
        config=config, id=run_id, envs=list(sample["envs"]),
        persona=sample.get("persona", ""), scenarios=scenarios[:scenario + 1],
        current_turn=Turn(start_time=saved_turn.start_time,
                          init_state=deepcopy(saved_turn.init_state), tasks=[selected_task]),
    )
    if context.turns:
        context.assistant_memory = deepcopy(context.turns[-1].assistant_memory)
        if not context.assistant_memory:
            raise ValueError("The preceding committed turn has no assistant memory.")
    active = selected.phases[phase_index].envs
    if not set(active).issubset(context.current_turn.init_state):
        raise ValueError("The selected turn is missing an active environment's initial state.")
    return context


async def run(args) -> int:
    sample = json.loads(args.checkpoint.read_text(encoding="utf-8"))
    run_id = uuid4().hex
    output = args.output or ROOT / "data_v5" / "rollouts" / (
        f"{datetime.now():%Y%m%d_%H%M%S}_{args.mode}_{run_id[:8]}.json"
    )
    overrides = {"log_folder": output.parent / "logs", "save_folder": output.parent}
    registry = args.environment_config or sample.get("environment_config_path")
    if not registry:
        raise ValueError("Checkpoint needs environment_config_path or --environment-config.")
    overrides["environment_config_path"] = registry
    if args.model:
        overrides["solve_model"] = args.model
    config = Gen.load_config(QueryGenConfig, args.config, **overrides)
    if args.max_steps is not None:
        config = replace(config, max_interaction_steps=args.max_steps,
                         max_required_steps=min(config.max_required_steps, args.max_steps))
    context = load_context(sample, config, scenario=args.scenario, turn=args.turn,
                           task=args.task, run_id=run_id)
    task = context.current_turn.current_task
    if args.mode == "reference" and not task.construction.get("decision"):
        raise ValueError("Reference requires the saved construction.decision.")
    gen = QueryGen(config, GradeGenConfig())
    payload = {
        "id": run_id, "mode": args.mode, "audited": False,
        "source": {"checkpoint": str(args.checkpoint), "scenario": args.scenario,
                   "turn": args.turn, "task": args.task},
        "environment_config_path": str(config.environment_config_path),
        "model": config.solve_model, "max_steps": config.max_interaction_steps,
        "query": task.query, "initial_state": context.current_turn.init_state,
        "history": context.assistant_memory,
        "case_kind": args.case_kind if args.mode == "contrast" else None,
        "instruction": args.instruction,
    }
    try:
        gen._prepare_context(context)
        payload["active_envs"] = gen._active_envs(context)
        attempt = await gen.rollout(
            context, task, mode=args.mode, case_id="standalone",
            provenance=args.case_kind, instruction=args.instruction or "",
        )
        payload["attempt"] = asdict(attempt)
        return 0 if attempt.termination_reason == "assistant_final" else 1
    except BaseException as exc:
        payload["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            name = await gen.dump_log(context.id, "rollout", args.mode)
            log_path = config.log_folder / name
            payload["log_path"] = str(log_path) if log_path.is_file() else None
        finally:
            gen.context_manager.close_session(context.id)
            gen.tool_manager.shutdown()
            output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Rollout saved to {output}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--mode", choices=("reference", "witness", "contrast"), required=True)
    parser.add_argument("--scenario", type=int, default=0, help="Zero-based scenario index")
    parser.add_argument("--turn", type=int, default=0, help="Zero-based committed turn index")
    parser.add_argument("--task", type=int, default=0, help="Zero-based index within turn.tasks")
    parser.add_argument("--config", type=Path, default=ROOT / "configs/gen/query_gen.yaml")
    parser.add_argument("--environment-config", type=Path, help="Override the checkpoint's registry")
    parser.add_argument("--model", help="Solve model alias from src.utils.mapping")
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--case-kind", default="near_miss", help="Contrast provenance, e.g. near_miss or alternative")
    parser.add_argument("--instruction", help="Required contrast behavior")
    parser.add_argument("--output", type=Path, help="Result JSON; logs go in its sibling logs directory")
    args = parser.parse_args(argv)
    if args.mode == "contrast" and not (args.instruction or "").strip():
        parser.error("--mode contrast requires --instruction")
    if args.max_steps is not None and args.max_steps < 1:
        parser.error("--max-steps must be positive")
    # User-supplied paths are relative to the caller; environment registries in
    # saved samples retain the repository-relative semantics of generation.
    for key in ("checkpoint", "config", "environment_config", "output"):
        value = getattr(args, key)
        if value is not None:
            setattr(args, key, value.resolve())
    return args


if __name__ == "__main__":
    args = parse_args()
    os.chdir(ROOT)
    sys.exit(asyncio.run(run(args)))
