import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenMode

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 5
SEEDS = range(100, 101)
CKPT_PATH = None


def build_config(seed: int) -> QueryGenConfig:
    """Build a QueryGenConfig for a single seed."""
    return QueryGenConfig(
        # Model Configuration
        plan_model="deepseek",
        seed_model="deepseek",
        evolve_model="deepseek",
        solve_model="deepseek",
        evaluate_model="deepseek",
        select_model="deepseek",
        user_model="deepseek",

        # Pipeline Configuration
        mode=QueryGenMode.NoUser,
        max_retries=3,
        max_iterations=20,
        max_agent_turns=15,
        max_turns=2,

        # Environment Sampling
        sample_strategy="naive",
        min_envs=1,
        max_envs=2,
        seed=seed,

        # Solve / Evaluate
        pass_k=8,
        max_solve_turns=20,
        max_interaction_turns=5,

        # Difficulty Evolution
        max_evolve=3,
        accept_threshold=0.5,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0,
        enable_thinking=True,

        # Logging
        log_folder="log/QueryGen",
        enable_dump_token_usage=False,

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        save_folder="data/queries",
        environment_config_path="configs/environment_config.json",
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
