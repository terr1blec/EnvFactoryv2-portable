"""Build environments, build those evolution requested, or evolve shared envs from saved batches."""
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

from src.gen import Gen
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.scen_gen.ecosystem import load_ecosystems, render_ecosystem
from src.utils.provenance import recorded, terminate
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility

logger = logging.getLogger(__name__)


MODE = "real"
GUIDANCE = None
NUM_ENVS = 1
CONCURRENCY = 2

ROOT = Path(__file__).resolve().parents[2]
CONFIG_FOLDER = ROOT / "configs" / "gen"


def build_config(mode: str, guidance: str | None) -> EnvGenConfig:
    """Build the EnvGenConfig for one example run, applying CLI overrides onto the yaml base."""
    return Gen.load_config(
        EnvGenConfig,
        CONFIG_FOLDER / "env_gen.yaml",
        mode=mode,
        user_guidance=guidance,
    )


async def run_one(index: int, mode: str, guidance: str | None, semaphore: asyncio.Semaphore) -> bool:
    """Run one full EnvGen pipeline (research -> ... -> terminate) under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Starting run %d", index)
        try:
            gen = EnvGen(build_config(mode, guidance))
            name = await gen.gen()
            if not name:
                logger.error("❌ Run %d produced no admitted environment", index)
                return False
            logger.info("✅ Finished run %d: %s", index, name)
            return True
        except Exception:
            logger.exception("❌ Run %d failed", index)
            return False


async def main(mode: str, guidance: str | None, num_envs: int, concurrency: int) -> None:
    if num_envs < 1 or concurrency < 1:
        raise ValueError("--num-envs and --concurrency must be positive.")
    semaphore = asyncio.Semaphore(concurrency)
    with recorded("envgen", build_config(mode, guidance), num_envs=num_envs, concurrency=concurrency) as record:
        succeeded = await asyncio.gather(
            *(run_one(i, mode, guidance, semaphore) for i in range(num_envs))
        )
        record.update(admitted=succeeded.count(True), failed=succeeded.count(False))
        if not all(succeeded):
            record["outcome"] = "partial" if any(succeeded) else "failed"
            raise RuntimeError(f"{succeeded.count(False)} EnvGen run(s) failed.")


async def run_ecosystem(path: str, name: str, mode: str, concurrency: int) -> None:
    with recorded("envgen", build_config(mode, None), ecosystem=name, mode=mode, concurrency=concurrency) as record:
        await _run_ecosystem(path, name, mode, concurrency, record)


async def _run_ecosystem(path: str, name: str, mode: str, concurrency: int, record: dict) -> None:
    """Build missing systems from one shared ecosystem brief."""
    if concurrency < 1:
        raise ValueError("--concurrency must be positive.")
    registry = load_ecosystems(path)
    if name not in registry:
        raise ValueError(f"Ecosystem {name!r} is not registered in {path}")
    spec = registry[name]
    config = build_config(mode, None)
    registry = json.loads(config.environment_config_path.read_text(encoding="utf-8"))
    manager = ToolManager(str(config.environment_config_path))
    missing = []
    for name in spec["environments"]:
        if name not in registry:
            missing.append(name)
            continue
        if name not in manager.servers:
            raise RuntimeError(f"Registered ecosystem system {name!r} is not loadable")
        try:
            validate_authoring_compatibility(manager, name)
        except Exception as exc:
            raise RuntimeError(
                f"Registered ecosystem system {name!r} is incompatible with lifecycle authoring: {exc}"
            ) from exc
    semaphore = asyncio.Semaphore(concurrency)

    async def build(name: str) -> bool:
        async with semaphore:
            guidance = render_ecosystem(spec)
            guidance += (
                f"\n\nBuild ONLY the environment named {name}. Its exact responsibility is: "
                f"{spec['environments'][name]}"
                " Do not implement or rename any other system in this run."
            )
            build_settings = build_config(mode, guidance)
            build_settings.expected_name = name
            gen = EnvGen(build_settings)
            try:
                result = await gen.gen()
            except Exception:
                logger.exception("❌ Ecosystem system %s failed during generation", name)
                return False
            if result != name:
                logger.error("❌ Requested %s, EnvGen returned %r", name, result)
                return False
            return True

    results = await asyncio.gather(*(build(name) for name in missing), return_exceptions=True)
    cancellation = next(
        (result for result in results if isinstance(result, asyncio.CancelledError)),
        None,
    )
    if cancellation is not None:
        raise cancellation
    results = [False if isinstance(result, Exception) else result for result in results]
    record.update(missing=missing, admitted=results.count(True), failed=results.count(False))
    if not all(results):
        record["outcome"] = "partial" if any(results) else "failed"
        raise RuntimeError(f"{results.count(False)} ecosystem system(s) failed or returned an unexpected name.")
    logger.info("✅ Ecosystem development built %d missing system(s); registered systems passed compatibility preflight", len(missing))


async def run_evolve(folders: list[str], mode: str) -> int:
    """Evolve shared envs from saved batch folders, one after another."""
    # The registry run_gen evolved against: launchers point ENVIRONMENT_CONFIG_PATH at an ecosystem's subset
    registry = os.getenv("ENVIRONMENT_CONFIG_PATH")
    config = Gen.load_config(EnvGenConfig, CONFIG_FOLDER / "env_gen.yaml", evolve=True, evolve_mode=mode,
                             **({"environment_config_path": registry} if registry else {}))
    outcomes = Counter()
    for task in folders:
        folder = Path(task).resolve()
        logs = folder / "logs" / "EnvEvo"
        # A publication from an earlier folder makes later folders' snapshots of that env stale, so they skip it.
        # Read-only audits log beside the batch's own evolution record, never over it
        result = await EnvGen.for_evolution(replace(config, log_folder=logs if mode == "publish" else logs / mode)).evolve(folder)
        outcomes[result.outcome] += 1
        print(json.dumps({"task": folder.name, **result.to_dict()}, ensure_ascii=False), flush=True)
    print(json.dumps({"mode": mode, "tasks": len(folders), "outcomes": dict(outcomes)}))
    return 1 if outcomes["failed"] else 0


def requested_envs(root: str) -> dict[str, str]:
    """Environments evolution requested in saved batches and not yet registered: name -> reasons."""
    registry = json.loads(build_config(MODE, None).environment_config_path.read_text(encoding="utf-8"))
    requests: dict[str, list[str]] = {}
    for path in sorted(Path(root).glob("*/run.json")):
        evolution = json.loads(path.read_text(encoding="utf-8")).get("evolution") or {}
        if evolution.get("outcome") == "requested" and (names := evolution.get("changed_environments")):
            if names[0] not in registry:
                requests.setdefault(names[0], []).append(evolution.get("reason", ""))
    return {name: "\n".join(dict.fromkeys(reasons)) for name, reasons in requests.items()}


async def run_requests(root: str, mode: str, concurrency: int) -> None:
    requests = requested_envs(root)
    logger.info("📮 %d requested environment(s): %s", len(requests), ", ".join(requests) or "none")
    semaphore = asyncio.Semaphore(concurrency)

    async def build(name: str, reasons: str) -> bool:
        async with semaphore:
            guidance = (f"Build ONLY the environment named {name}. Generated tasks needed it; the requests were:\n"
                        f"{reasons}")
            config = replace(build_config(mode, guidance), expected_name=name)
            try:
                return await EnvGen(config).gen() == name
            except Exception:
                logger.exception("❌ Requested environment %s failed", name)
                return False

    with recorded("envgen", build_config(mode, None), requests=list(requests)) as record:
        results = await asyncio.gather(*(build(name, reasons) for name, reasons in requests.items()))
        record.update(admitted=results.count(True), failed=results.count(False))
        if not all(results):
            record["outcome"] = "partial" if any(results) else "failed"
            raise RuntimeError(f"{results.count(False)} requested environment(s) failed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate example environment(s) with the agent-as-judge backend.")
    parser.add_argument("--mode", choices=["real", "complex"], default=MODE, help=f"Generation mode (default: {MODE}).")
    parser.add_argument("--guidance", default=GUIDANCE, help="Research direction; pass '' to let it pick a gap.")
    parser.add_argument("--num-envs", type=int, default=NUM_ENVS, help=f"How many envs to generate (default: {NUM_ENVS}).")
    parser.add_argument("--concurrency", type=int, default=CONCURRENCY, help=f"Maximum parallel runs (default: {CONCURRENCY}).")
    parser.add_argument("--ecosystem", help="Build missing systems in this named ecosystem.")
    parser.add_argument("--ecosystem-config", default=str(ROOT / "configs" / "ecosystem_config.json"), help="Ecosystem registry JSON path.")
    parser.add_argument("--requests", metavar="ROOT", help="Build envs that evolution requested in ROOT/*/run.json.")
    parser.add_argument("--evolve", nargs="+", metavar="FOLDER", help="Evolve shared envs from saved batch folders.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--critique-only", action="store_true", help="With --evolve: stop after decision.json")
    modes.add_argument("--dry-run", action="store_true", help="With --evolve: critique, revise and validate; never publish")
    args = parser.parse_args()
    args.evolve = [str(Path(folder).resolve()) for folder in args.evolve or []]
    args.requests = args.requests and str(Path(args.requests).resolve())
    args.ecosystem_config = str(Path(args.ecosystem_config).resolve())
    # Registry paths and envs/ folders are relative to the repo root
    os.chdir(ROOT)
    # SIGTERM exits through finally blocks, so an interrupted library commit rolls back
    signal.signal(signal.SIGTERM, terminate)

    if args.evolve:
        mode = "critique_only" if args.critique_only else "dry_run" if args.dry_run else "publish"
        raise SystemExit(asyncio.run(run_evolve(args.evolve, mode)))
    elif args.requests:
        asyncio.run(run_requests(args.requests, args.mode, args.concurrency))
    elif args.ecosystem:
        asyncio.run(run_ecosystem(args.ecosystem_config, args.ecosystem, args.mode, args.concurrency))
    else:
        asyncio.run(main(args.mode, args.guidance or None, args.num_envs, args.concurrency))
