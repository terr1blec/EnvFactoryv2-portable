import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen import Gen
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.scen_gen.ecosystem import load_ecosystems, render_ecosystem
from src.utils.provenance import recorded
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility

logger = logging.getLogger(__name__)


MODE = "real"
GUIDANCE = None
NUM_ENVS = 1
CONCURRENCY = 2

CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate example environment(s) with the agent-as-judge backend.")
    parser.add_argument("--mode", choices=["real", "complex"], default=MODE, help=f"Generation mode (default: {MODE}).")
    parser.add_argument("--guidance", default=GUIDANCE, help="Research direction; pass '' to let it pick a gap.")
    parser.add_argument("--num-envs", type=int, default=NUM_ENVS, help=f"How many envs to generate (default: {NUM_ENVS}).")
    parser.add_argument("--concurrency", type=int, default=CONCURRENCY, help=f"Maximum parallel runs (default: {CONCURRENCY}).")
    parser.add_argument("--ecosystem", help="Build missing systems in this named ecosystem.")
    parser.add_argument("--ecosystem-config", default="configs/ecosystem_config.json", help="Ecosystem registry JSON path.")
    args = parser.parse_args()

    if args.ecosystem:
        asyncio.run(run_ecosystem(args.ecosystem_config, args.ecosystem, args.mode, args.concurrency))
    else:
        asyncio.run(main(args.mode, args.guidance or None, args.num_envs, args.concurrency))
