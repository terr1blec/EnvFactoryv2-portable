import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.query_gen import QueryGen, QueryGenConfig

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 4
SEEDS = range(50, 100)
CKPT_PATH = None
JUDGE_BACKEND = "agent"
SAVE_FOLDER = "data/queries_agent"
LOG_FOLDER = "log/QueryGen_agent"

# JUDGE_BACKEND = "llm"
# SAVE_FOLDER = "data/queries_llm"
# LOG_FOLDER = "log/QueryGen_llm"


def build_config(seed: int) -> QueryGenConfig:
    """Build a QueryGenConfig for a single seed."""
    return QueryGenConfig(
        # Model Configuration
        plan_model="deepseek",
        seed_model="deepseek",
        evolve_model="deepseek",
        solve_model="deepseek",
        judge_model="deepseek",
        select_model="deepseek",
        grade_model="deepseek",

        # Pipeline Configuration
        max_retries=4,
        max_turns=3,
        max_iterations_per_turn=20,
        max_agent_turns=15,

        # Environment Sampling
        sample_strategy="naive",
        min_envs=1,
        max_envs=3,
        seed=seed,

        # Solve / Judge
        pass_k=8,
        max_tool_response_len=1024,
        max_interaction_steps=20,
        judge_backend=JUDGE_BACKEND,

        # Difficulty Evolution
        max_evolve=3,
        max_repair=2,
        accept_threshold=0.5,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0,
        enable_thinking=True,

        # Logging
        log_folder=LOG_FOLDER,

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        save_folder=SAVE_FOLDER,
        environment_config_path="configs/environment_config_v1.json",
    )


async def run_seed(seed: int, semaphore: asyncio.Semaphore) -> None:
    """Run one QueryGen pipeline for a given seed under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Starting seed %d", seed)
        try:
            gen = QueryGen(build_config(seed))
            await gen.gen(ckpt_path=CKPT_PATH)
            logger.info("✅ Finished seed %d", seed)
        except Exception:
            logger.exception("❌ Seed %d failed", seed)


async def main():
    # Fan out the seeds, capping how many run at once.
    semaphore = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(run_seed(seed, semaphore) for seed in SEEDS))


if __name__ == "__main__":
    asyncio.run(main())
