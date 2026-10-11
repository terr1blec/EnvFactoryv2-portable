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
from src.utils.provenance import recorded

logger = logging.getLogger(__name__)

# Batch configuration
NUM_BATCHES = 1
CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"

# QueryGen-standalone resume: task folders continue in place, phase folders branch (empty list -> full ScenGen pipeline)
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
    if num_lifecycles := os.getenv("SCENGEN_NUM_LIFECYCLES"):
        scen_overrides["num_lifecycles"] = int(num_lifecycles)
    if max_phases := os.getenv("SCENGEN_MAX_PHASES"):
        scen_overrides["max_phases"] = int(max_phases)
    if environment_config := os.getenv("ENVIRONMENT_CONFIG_PATH"):
        shared_overrides["environment_config_path"] = environment_config
        scen_overrides.update(shared_overrides)
    scen_config = Gen.load_config(ScenGenConfig, CONFIG_FOLDER / "scen_gen.yaml", **scen_overrides)
    query_config = Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml", **shared_overrides)
    grade_config = Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml")
    scen_gen = ScenGen(scen_config, query_gen_config=query_config, grade_gen_config=grade_config)
    with recorded("scengen", scen_config, query_config, grade_config, seed=getattr(scen_config, "seed", None)) as record:
        await _run_batches(scen_gen, record)


async def _run_batches(scen_gen: ScenGen, record: dict) -> None:
    failures, batches = [], record.setdefault("batches", [])
    for batch in range(NUM_BATCHES):
        logger.info("🚀 Starting batch %d", batch)
        try:
            await scen_gen.gen()
            summary = scen_gen.last_batch_summary
            batches.append({key: summary.get(key) for key in (
                "id", "lifecycles_attempted", "lifecycles_completed", "valid_tasks", "qualified_graders")})
            logger.info(
                "Batch %d ended | completed lifecycles %d/%d | valid tasks %d | qualified graders %d",
                batch,
                summary["lifecycles_completed"],
                summary["lifecycles_attempted"],
                summary["valid_tasks"],
                summary["qualified_graders"],
            )
            if not summary["valid_tasks"]:
                failures.append((batch, RuntimeError("batch produced no valid tasks")))
                logger.error("❌ Batch %d produced no valid tasks", batch)
        except Exception as exc:
            failures.append((batch, exc))
            logger.exception("❌ Batch %d failed", batch)
    if failures:
        record["outcome"] = "partial" if len(failures) < NUM_BATCHES else "failed"
        raise RuntimeError(
            f"{len(failures)}/{NUM_BATCHES} ScenGen batch(es) failed."
        ) from failures[-1][1]


async def run_querygen() -> None:
    """Resume standalone QueryGen runs from saved checkpoints, capping concurrency."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_QUERYGEN_RUNS)
    failures = []

    async def run_one(index: int, ckpt_path: str) -> None:
        async with semaphore:
            logger.info("🚀 Resuming run %d from %s", index, ckpt_path)
            try:
                gen = QueryGen(
                    Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml"),
                    Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml"),
                )
                context = await gen.gen(ckpt_path=ckpt_path)
                valid_tasks = sum(
                    turn.best_task is not None
                    and turn.best_task.validity_status == "valid"
                    for turn in getattr(context, "turns", ())
                )
                if (
                    context.error
                    or context.outcome == "failed"
                    or (context.outcome in {"blocked", "incomplete"} and not valid_tasks)
                ):
                    raise RuntimeError(
                        f"QueryGen returned outcome={context.outcome}: "
                        f"{context.error or 'no valid committed task'}"
                    )
                if context.outcome == "succeeded":
                    logger.info("✅ Finished run %d | valid tasks %d", index, valid_tasks)
                else:
                    logger.warning(
                        "⚠️ Partial run %d | outcome %s | valid tasks %d",
                        index,
                        context.outcome,
                        valid_tasks,
                    )
            except Exception as exc:
                failures.append((index, exc))
                logger.exception("❌ Run %d failed", index)

    query_config = Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml")
    grade_config = Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml")
    with recorded("querygen", query_config, grade_config, checkpoints=list(CKPT_PATHS)) as record:
        await asyncio.gather(*(run_one(i, path) for i, path in enumerate(CKPT_PATHS)))
        record.update(runs=len(CKPT_PATHS), failed_runs=len(failures))
        if failures:
            record["outcome"] = "partial" if len(failures) < len(CKPT_PATHS) else "failed"
            raise RuntimeError(
                f"{len(failures)}/{len(CKPT_PATHS)} QueryGen run(s) failed."
            ) from failures[-1][1]


async def main():
    if CKPT_PATHS:
        await run_querygen()
    else:
        await run_scengen()


if __name__ == "__main__":
    asyncio.run(main())
