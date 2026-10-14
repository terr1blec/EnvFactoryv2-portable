"""Run EnvEvo on saved task folders, one after another."""
import argparse
import asyncio
from collections import Counter
from dataclasses import replace
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.gen import Gen
from src.gen.env_evo import EnvEvo, EnvEvoConfig


async def run(args) -> int:
    mode = "critique_only" if args.critique_only else "dry_run" if args.dry_run else "publish"
    overrides = {"enabled": True, "mode": mode}
    if registry := args.environment_config or os.getenv("ENVIRONMENT_CONFIG_PATH"):
        overrides["environment_config_path"] = registry
    config = Gen.load_config(EnvEvoConfig, args.config, **overrides)
    outcomes = Counter()
    for task in args.tasks:
        folder = Path(task).resolve()
        # Publication in an earlier folder makes later folders' snapshots of that env stale, so they skip it.
        result = await EnvEvo(replace(config, log_folder=folder / "logs" / "EnvEvo")).gen(folder)
        outcomes[result.outcome] += 1
        print(json.dumps({"task": folder.name, **result.to_dict()}, ensure_ascii=False), flush=True)
    print(json.dumps({"mode": mode, "tasks": len(args.tasks), "outcomes": dict(outcomes)}))
    return 1 if outcomes["failed"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="+", help="Saved terminal task/<batch_id> folders")
    parser.add_argument("--config", default=str(ROOT / "configs" / "gen" / "env_evo.yaml"))
    parser.add_argument("--environment-config", help="Override the shared environment registry")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--critique-only", action="store_true", help="Stop after decision.json; one call per folder")
    modes.add_argument("--dry-run", action="store_true", help="Critique, revise and validate; never publish")
    args = parser.parse_args()
    args.tasks = [str(Path(task).resolve()) for task in args.tasks]
    if args.environment_config:
        args.environment_config = str(Path(args.environment_config).resolve())
    # Registry paths and envs/ folders are relative to the repo root
    os.chdir(ROOT)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
