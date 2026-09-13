import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen import Gen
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
    """Produce isolated lifecycles from existing ecosystem capabilities."""
    scen_overrides = {}
    shared_overrides = {}
    if seed := os.getenv("SCENGEN_SEED"):
        scen_overrides["seed"] = int(seed)
    if ecosystem_config := os.getenv("ECOSYSTEM_CONFIG_PATH"):
        scen_overrides["ecosystem_config_path"] = ecosystem_config
    if ecosystem_name := os.getenv("ECOSYSTEM_NAME"):
        scen_overrides["ecosystem_name"] = ecosystem_name
    if environment_config := os.getenv("ENVIRONMENT_CONFIG_PATH"):
        shared_overrides["environment_config_path"] = environment_config
        scen_overrides.update(shared_overrides)
    scen_gen = ScenGen(
        Gen.load_config(ScenGenConfig, CONFIG_FOLDER / "scen_gen.yaml", **scen_overrides),
        query_gen_config=Gen.load_config(
            QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml", **shared_overrides
        ),
        grade_gen_config=Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml"),
    )

    failures = []
    for batch in range(NUM_BATCHES):
        logger.info("🚀 Starting batch %d", batch)
        try:
            await scen_gen.gen()
            summary = scen_gen.last_batch_summary
            report = logger.info if summary["valid_tasks"] else logger.warning
            report("Batch %d ended | completed lifecycles %d/%d | valid tasks %d | qualified graders %d",
                   batch, summary["lifecycles_completed"], summary["lifecycles_attempted"],
                   summary["valid_tasks"], summary["qualified_graders"])
        except Exception as exc:
            failures.append((batch, exc))
            logger.exception("❌ Batch %d failed", batch)
    if failures:
        raise RuntimeError(
            f"{len(failures)}/{NUM_BATCHES} ScenGen batch(es) failed."
        ) from failures[-1][1]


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
