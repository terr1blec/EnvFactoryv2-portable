"""Build, evolve, grade, or repair tool environments."""
import argparse
import asyncio
from collections import Counter
from dataclasses import replace
import json
import logging
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen import Gen, apply_logging_level
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.utils.provenance import generation_startup, recorded, terminate

logger = logging.getLogger(__name__)


ROOT = Path(__file__).resolve().parents[2]
CONFIG_FOLDER = ROOT / "configs" / "gen"
CONFIG_PATH = CONFIG_FOLDER / "gen.yaml"


def build_config(mode: str | None, guidance: str | None, path=None, **overrides) -> EnvGenConfig:
    """Build the EnvGenConfig for one example run, applying CLI overrides onto gen.yaml."""
    if mode is not None:
        overrides["mode"] = mode
    if guidance is not None:
        overrides["environment_guidance"] = guidance
    return Gen.load_config(EnvGenConfig, path or CONFIG_PATH, **overrides)


async def run_one(index: int, config: EnvGenConfig, semaphore: asyncio.Semaphore) -> bool:
    """Run one full EnvGen pipeline (research -> ... -> terminate) under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Starting run %d", index)
        try:
            gen = EnvGen(replace(config, evolve=False))
            name = await gen.gen()
            if not name:
                logger.error("❌ Run %d produced no admitted environment", index)
                return False
            logger.info("✅ Finished run %d: %s", index, name)
            return True
        except Exception:
            logger.exception("❌ Run %d failed", index)
            return False


async def _run_parallel(coroutines):
    tasks = [asyncio.create_task(coroutine) for coroutine in coroutines]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def main(config: EnvGenConfig, num_envs: int, concurrency: int) -> None:
    if num_envs < 1 or concurrency < 1:
        raise ValueError("--num-envs and --concurrency must be positive.")
    semaphore = asyncio.Semaphore(concurrency)
    with recorded("envgen", config, num_envs=num_envs, concurrency=concurrency) as record:
        succeeded = await _run_parallel(
            run_one(i, config, semaphore) for i in range(num_envs)
        )
        record.update(admitted=succeeded.count(True), failed=succeeded.count(False))
        if not all(succeeded):
            record["outcome"] = "partial" if any(succeeded) else "failed"
            raise RuntimeError(f"{succeeded.count(False)} EnvGen run(s) failed.")


async def run_evolve(folders: list[str], mode: str, config=None) -> int:
    """Evolve shared envs from saved batch folders, one after another."""
    config = config or build_config(None, None)
    config = replace(config, evolve=True, evolve_mode=mode)
    outcomes = Counter()
    for task in folders:
        folder = Path(task).resolve()
        logs = folder / "logs" / "environments"
        # A publication from an earlier folder makes later folders' snapshots of that env stale, so they skip it.
        # Read-only audits log beside the batch's own evolution record, never over it
        result = await EnvGen.for_evolution(replace(config, log_folder=logs if mode == "publish" else logs / mode)).evolve(folder)
        outcomes[result.outcome] += 1
        print(json.dumps({"task": folder.name, **result.to_dict()}, ensure_ascii=False), flush=True)
    print(json.dumps({"mode": mode, "tasks": len(folders), "outcomes": dict(outcomes)}))
    return 1 if outcomes["failed"] or outcomes["incomplete"] else 0


async def run_maintenance(config, names, operation, concurrency, *, dry_run=False):
    """Grade or repair registered environments with one independent worker per item."""
    if concurrency < 1:
        raise ValueError("--concurrency must be positive")
    registry = json.loads(config.environment_config_path.read_text())
    names = list(dict.fromkeys(names or registry))
    if not names or set(names) - set(registry):
        raise ValueError("--environments must name registered environments")
    semaphore = asyncio.Semaphore(concurrency)
    async def run(name):
        async with semaphore:
            try:
                generator = EnvGen.for_evolution(config)
                report = (await generator.grade(name=name) if operation == "grade"
                          else await generator.repair(name=name, dry_run=dry_run))
            except Exception as exc:
                report = {"environment": name, "status": "incomplete", "outcome": "error",
                          "reason": f"{type(exc).__name__}: {exc}"}
            print(json.dumps(report, ensure_ascii=False), flush=True)
            return report
    with recorded(f"env_{operation}", config, environments=names, concurrency=concurrency) as record:
        reports = await _run_parallel(run(name) for name in names)
        record["results"] = reports
        record["outcome"] = "completed" if all(r["status"] == "passed" for r in reports) else "partial"
    return 0 if all(r["status"] == "passed" for r in reports) else 1


def requested_envs(root: str, config=None) -> dict[str, str]:
    """Environments evolution requested in saved batches and not yet registered: name -> reasons."""
    registry = json.loads((config or build_config(None, None)).environment_config_path.read_text(encoding="utf-8"))
    requests: dict[str, list[str]] = {}
    for path in sorted(Path(root).glob("*/run.json")):
        evolution = json.loads(path.read_text(encoding="utf-8")).get("evolution") or {}
        if evolution.get("outcome") == "requested" and (names := evolution.get("changed_environments")):
            if names[0] not in registry:
                requests.setdefault(names[0], []).append(evolution.get("reason", ""))
    return {name: "\n".join(dict.fromkeys(reasons)) for name, reasons in requests.items()}


async def run_requests(root: str, config: EnvGenConfig, concurrency: int) -> None:
    if concurrency < 1:
        raise ValueError("--concurrency must be positive.")
    requests = requested_envs(root, config)
    logger.info("📮 %d requested environment(s): %s", len(requests), ", ".join(requests) or "none")
    semaphore = asyncio.Semaphore(concurrency)

    async def build(name: str, reasons: str) -> bool:
        async with semaphore:
            guidance = (f"Build ONLY the environment named {name}. Generated tasks needed it; the requests were:\n"
                        f"{reasons}")
            settings = replace(config, expected_name=name, evolve=False,
                               environment_guidance="\n\n".join(filter(None, (config.environment_guidance, guidance))))
            try:
                return await EnvGen(settings).gen() == name
            except Exception:
                logger.exception("❌ Requested environment %s failed", name)
                return False

    with recorded("envgen", config, requests=list(requests)) as record:
        results = await _run_parallel(build(name, reasons) for name, reasons in requests.items())
        record.update(admitted=results.count(True), failed=results.count(False))
        if not all(results):
            record["outcome"] = "partial" if any(results) else "failed"
            raise RuntimeError(f"{results.count(False)} requested environment(s) failed.")


def parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(CONFIG_PATH),
                        help="Path to generation gen.yaml (default: configs/gen/gen.yaml).")
    parser.add_argument("--environment-config", dest="environment_config_path")
    parser.add_argument("--mode", choices=["real", "complex"], help="Environment mode; defaults to config.")
    parser.add_argument("--environment-guidance", help="Describe the desired environment; defaults to config.")
    parser.add_argument("--research-guidance", help="Source targets and questions for Research only; defaults to config.")
    parser.add_argument("--num-envs", type=int, default=None, help="How many envs to generate; defaults to env_gen.num_envs in gen.yaml.")
    parser.add_argument("--concurrency", type=int, default=None, help="Maximum parallel runs; defaults to env_gen.concurrency in gen.yaml.")
    operations = parser.add_mutually_exclusive_group()
    operations.add_argument("--requests", metavar="ROOT", help="Build envs that evolution requested in ROOT/*/run.json.")
    operations.add_argument("--evolve", nargs="+", metavar="FOLDER", help="Evolve shared envs from saved batch folders.")
    operations.add_argument("--grade", action="store_true", help="Grade fixed rubrics for existing environments.")
    operations.add_argument("--repair", action="store_true", help="Witness, revise and independently review existing environments.")
    parser.add_argument("--environments", nargs="+", help="With --grade/--repair: names; defaults to all registered environments.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--critique-only", action="store_true", help="With --evolve: stop after decision.json")
    modes.add_argument("--dry-run", action="store_true", help="With --evolve/--repair: validate without publishing")
    return parser


if __name__ == "__main__":
    cli = parser()
    args = cli.parse_args()
    if args.critique_only and not args.evolve:
        cli.error("--critique-only requires --evolve")
    if args.dry_run and not (args.evolve or args.repair):
        cli.error("--dry-run requires --evolve or --repair")
    if args.environments and not (args.grade or args.repair):
        cli.error("--environments requires --grade or --repair")
    args.evolve = [str(Path(folder).resolve()) for folder in args.evolve or []]
    args.requests = args.requests and str(Path(args.requests).resolve())
    # Registry paths and envs/ folders are relative to the repo root
    os.chdir(ROOT)
    # SIGTERM exits through finally blocks, so an interrupted library commit rolls back
    signal.signal(signal.SIGTERM, terminate)
    generation_startup("envgen")
    config = build_config(args.mode, args.environment_guidance, args.config,
                          **({"environment_config_path": args.environment_config_path}
                             if args.environment_config_path is not None else {}),
                          **({"research_guidance": args.research_guidance}
                             if args.research_guidance is not None else {}))
    apply_logging_level(config.logging_level)
    opts = Gen.load_section_runner_options(args.config, "env_gen")
    num_envs = args.num_envs if args.num_envs is not None else opts["num_envs"]
    concurrency = args.concurrency if args.concurrency is not None else opts["concurrency"]

    if args.grade or args.repair:
        raise SystemExit(asyncio.run(run_maintenance(config, args.environments, "grade" if args.grade else "repair",
                                                    concurrency, dry_run=args.dry_run)))
    elif args.evolve:
        mode = "critique_only" if args.critique_only else "dry_run" if args.dry_run else "publish"
        raise SystemExit(asyncio.run(run_evolve(args.evolve, mode, config)))
    elif args.requests:
        asyncio.run(run_requests(args.requests, config, concurrency))
    else:
        asyncio.run(main(config, num_envs, concurrency))
