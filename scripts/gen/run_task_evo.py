"""Assess qualified saved tasks with the training policy, optionally build siblings of easy ones, or record a review."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.data.task_bundle import REVIEW_VERDICTS, append_task_evolution
from src.gen import Gen
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.query_gen.evolve import TaskEvoConfig, evolve
from src.tools.tool_manager import ToolManager


def review(args) -> int:
    """A reviewer's keep releases a disputed parent to export; drop excludes it."""
    record = {"verdict": args.review, "note": args.note,
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    append_task_evolution(args.tasks[0], args.phase[0], review=record)
    print(json.dumps({"task": str(args.tasks[0]), "phase": args.phase[0], "review": record}))
    return 0


async def run(args) -> int:
    evo = TaskEvoConfig(model=args.model, model_family=args.model_family, trials=args.trials,
                        max_tasks=args.max_tasks, max_calls=args.max_calls, max_cost=args.max_cost,
                        construct=not args.assess_only)
    # evolve() loads and verifies each folder's frozen registry itself, never the shared latest envs/.
    first = args.tasks[0]
    config = Gen.load_config(QueryGenConfig, args.config, environment_config_path=first / "lifecycle.json",
                             log_folder=first / "logs" / "QueryGen", save_folder=first.parent)
    grade_config = Gen.load_config(GradeGenConfig, args.grade_config, log_folder=first / "logs" / "GradeGen")
    manager = ToolManager(builtin_config_path=None)
    gen = QueryGen(config, grade_config, tool_manager=manager)
    try:
        result = await evolve(gen, args.tasks, evo, phases=args.phase)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if any(item["status"] == "failed" for item in result["phases"]) else 0
    finally:
        manager.shutdown()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path, nargs="+", help="Finalized task/<batch_id> folders, processed in order")
    parser.add_argument("--model", help="PROVIDER_MAPPING key of the measured policy, e.g. vllm")
    parser.add_argument("--model-family", help="The policy's chat template, e.g. Qwen3.5")
    parser.add_argument("--assess-only", action="store_true", help="Measure without constructing siblings")
    parser.add_argument("--phase", action="append", help="Select a committed phase, e.g. phase_0")
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--max-tasks", type=int, default=5, help="Parents examined across all folders")
    parser.add_argument("--max-calls", type=int, default=200, help="Separate agent-invocation cap")
    parser.add_argument("--max-cost", type=float, help="USD cap on priced (generator) models")
    parser.add_argument("--review", choices=REVIEW_VERDICTS, help="Record a review of one disputed phase instead")
    parser.add_argument("--note", default="", help="Why the review kept or dropped the task")
    parser.add_argument("--config", type=Path, default=ROOT / "configs/gen/query_gen.yaml")
    parser.add_argument("--grade-config", type=Path, default=ROOT / "configs/gen/grade_gen.yaml")
    args = parser.parse_args(argv)
    if args.review and (len(args.tasks) != 1 or len(args.phase or []) != 1):
        parser.error("--review takes one task folder and one --phase")
    if not args.review and not (args.model and args.model_family):
        parser.error("--model and --model-family are required to measure")
    args.tasks = [path.resolve() for path in args.tasks]
    for name in ("config", "grade_config"):
        setattr(args, name, getattr(args, name).resolve())
    return args


if __name__ == "__main__":
    args = parse_args()
    os.chdir(ROOT)
    raise SystemExit(review(args) if args.review else asyncio.run(run(args)))
