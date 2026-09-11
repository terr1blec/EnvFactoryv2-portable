import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen import Gen
from src.gen.env_gen import EnvGenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig

logger = logging.getLogger(__name__)

# Batch configuration
NUM_BATCHES = 1
CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"

# QueryGen-standalone checkpoint resume (empty list -> full ScenGen pipeline)
CKPT_PATHS = []
MAX_CONCURRENT_QUERYGEN_RUNS = 1


async def run_scengen() -> None:
    """Run the full pipeline: ScenGen plans personas, EnvGen fills gaps, QueryGen writes chains."""
    scen_overrides = {}
    shared_overrides = {}
    if seed := os.getenv("SCENGEN_SEED"):
        scen_overrides["seed"] = int(seed)
    if os.getenv("DISABLE_ENVGEN") == "1":
        scen_overrides["enable_env_gen"] = False
    if environment_config := os.getenv("ENVIRONMENT_CONFIG_PATH"):
        shared_overrides["environment_config_path"] = environment_config
        scen_overrides.update(shared_overrides)
    scen_gen = ScenGen(
        Gen.load_config(ScenGenConfig, CONFIG_FOLDER / "scen_gen.yaml", **scen_overrides),
        query_gen_config=Gen.load_config(
            QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml", **shared_overrides
        ),
        grade_gen_config=Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml"),
        env_gen_config=Gen.load_config(
            EnvGenConfig, CONFIG_FOLDER / "env_gen.yaml", **shared_overrides
        ),
    )

    for batch in range(NUM_BATCHES):
        logger.info("🚀 Starting batch %d", batch)
        try:
            await scen_gen.gen()
            logger.info("✅ Finished batch %d", batch)
        except Exception:
            logger.exception("❌ Batch %d failed", batch)


async def run_querygen() -> None:
    """Resume standalone QueryGen runs from saved checkpoints, capping concurrency."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_QUERYGEN_RUNS)

    async def run_one(index: int, ckpt_path: str) -> None:
        async with semaphore:
            logger.info("🚀 Resuming run %d from %s", index, ckpt_path)
            try:
                gen = QueryGen(
                    Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml"),
                    Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml"),
                )
                await gen.gen(ckpt_path=ckpt_path)
                logger.info("✅ Finished run %d", index)
            except Exception:
                logger.exception("❌ Run %d failed", index)

    await asyncio.gather(*(run_one(i, path) for i, path in enumerate(CKPT_PATHS)))


async def main():
    if CKPT_PATHS:
        await run_querygen()
    else:
        await run_scengen()


if __name__ == "__main__":
    asyncio.run(main())
