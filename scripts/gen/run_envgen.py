import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen import Gen
from src.gen.env_gen import EnvGen, EnvGenConfig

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
            await gen.gen()
            logger.info("✅ Finished run %d", index)
            return True
        except Exception:
            logger.exception("❌ Run %d failed", index)
            return False


async def main(mode: str, guidance: str | None, num_envs: int, concurrency: int) -> None:
    if num_envs < 1 or concurrency < 1:
        raise ValueError("--num-envs and --concurrency must be positive.")
    semaphore = asyncio.Semaphore(concurrency)
    succeeded = await asyncio.gather(
        *(run_one(i, mode, guidance, semaphore) for i in range(num_envs))
    )
    if not all(succeeded):
        raise RuntimeError(f"{succeeded.count(False)} EnvGen run(s) failed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate example environment(s) with the agent-as-judge backend.")
    parser.add_argument("--mode", choices=["real", "complex"], default=MODE, help=f"Generation mode (default: {MODE}).")
    parser.add_argument("--guidance", default=GUIDANCE, help="Research direction; pass '' to let it pick a gap.")
    parser.add_argument("--num-envs", type=int, default=NUM_ENVS, help=f"How many envs to generate (default: {NUM_ENVS}).")
    parser.add_argument("--concurrency", type=int, default=CONCURRENCY, help=f"Maximum parallel runs (default: {CONCURRENCY}).")
    args = parser.parse_args()

    asyncio.run(main(args.mode, args.guidance or None, args.num_envs, args.concurrency))
