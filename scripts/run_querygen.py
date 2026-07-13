import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.query_gen import QueryGen, QueryGenConfig

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 5
SEEDS = range(110, 111)
CKPT_PATH = None
RUN_AGENT_JUDGE_TEACHER = False
JUDGE_BACKEND = "llm"
JUDGE_TRAJECTORY_MODE = "full"
GRADE_HOLDOUT_RATIO = 0.25


def build_config(seed: int) -> QueryGenConfig:
    """Build a QueryGenConfig for a single seed."""
    return QueryGenConfig(
        # Model Configuration
        plan_model="deepseek",
        seed_model="deepseek",
        evolve_model="deepseek",
        solve_model="deepseek",
        judge_model="deepseek",
        agent_judge_teacher_model="deepseek",
        select_model="deepseek",
        grade_model="deepseek",

        # Pipeline Configuration
        max_retries=3,
        max_iterations=20,
        max_agent_turns=15,
        max_turns=1,

        # Environment Sampling
        sample_strategy="naive",
        min_envs=1,
        max_envs=1,
        seed=seed,

        # Solve / Judge
        pass_k=8,
        max_solve_turns=20,
        max_interaction_turns=5,
        judge_backend=JUDGE_BACKEND,
        run_agent_judge_teacher=RUN_AGENT_JUDGE_TEACHER,
        judge_trajectory_mode=JUDGE_TRAJECTORY_MODE,
        grade_holdout_ratio=GRADE_HOLDOUT_RATIO,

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
        save_folder="data/queries_v1",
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
