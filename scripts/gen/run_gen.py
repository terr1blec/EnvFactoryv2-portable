import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.gen.env_gen import EnvGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 2
NUM_BATCHES = 1
JUDGE_BACKEND = "llm"
SAVE_FOLDER = "data/queries_llm"
LOG_FOLDER = "log/QueryGen_llm"

ENV_CONFIG_PATH = "configs/environment_config_v2.json"
SKETCH_FOLDER = "envs/sketches"

# QueryGen-standalone checkpoint resume (empty list -> full ScenGen pipeline)
CKPT_PATHS = []


def build_query_gen_config() -> QueryGenConfig:
    """Build the QueryGenConfig shared by every persona chain in a batch."""
    return QueryGenConfig(
        # Model Configuration
        seed_model="deepseek",
        evolve_model="deepseek",
        solve_model="deepseek",
        judge_model="deepseek",
        select_model="deepseek",
        grade_model="deepseek",
        grade_audit_model="deepseek",

        # Pipeline Configuration
        max_retries=4,
        max_turns=8,
        max_iterations_per_turn=20,
        max_agent_turns=15,

        # Solve / Judge
        pass_k=8,
        max_tool_response_len=1024,
        max_interaction_steps=30,
        judge_backend=JUDGE_BACKEND,

        # Difficulty Evolution
        max_evolve=3,
        max_repair=2,
        accept_threshold=0.5,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0.1,

        # Logging
        log_folder=LOG_FOLDER,

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        save_folder=SAVE_FOLDER,
        environment_config_path=ENV_CONFIG_PATH,
        sketch_folder=SKETCH_FOLDER,
    )


def build_env_gen_config() -> EnvGenConfig:
    """Build the EnvGenConfig used to fill any gap ScenGen's PlanAgent declares."""
    return EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        draft_model="deepseek",
        code_model="deepseek",
        seed_model="deepseek",
        judge_model="deepseek",

        # Pipeline Configuration
        max_retries=3,
        max_iterations=10,
        max_agent_turns=20,
        mode="real",

        # Judge Configuration
        max_interaction_steps=100,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0.1,

        # Logging
        log_folder="log/EnvGen",

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        research_folder="envs/research",
        sketch_folder=SKETCH_FOLDER,
        tool_folder="envs/tools",
        judge_folder="envs/judges",
        environment_config_path=ENV_CONFIG_PATH,
    )


def build_scen_gen_config() -> ScenGenConfig:
    """Build the ScenGenConfig for the batch-planning pass."""
    return ScenGenConfig(
        plan_model="deepseek",
        merge_model="deepseek",
        continue_model="deepseek",

        seed=0,
        max_retries=3,
        max_agent_turns=15,
        concurrency=CONCURRENCY,
        max_rounds=2,
        enable_env_gen=False,

        environment_config_path=ENV_CONFIG_PATH,
        sketch_folder=SKETCH_FOLDER,
        persona_pool_path="data/persona/persona.jsonl",

        log_folder="log/ScenGen",
        model_family="DeepSeek-V4",
    )


async def run_scengen() -> None:
    """Run the full pipeline: ScenGen plans personas, EnvGen fills gaps, QueryGen writes chains."""
    scen_gen = ScenGen(
        build_scen_gen_config(),
        query_gen_config=build_query_gen_config(),
        env_gen_config=build_env_gen_config(),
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
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def run_one(index: int, ckpt_path: str) -> None:
        async with semaphore:
            logger.info("🚀 Resuming run %d from %s", index, ckpt_path)
            try:
                gen = QueryGen(build_query_gen_config())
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
