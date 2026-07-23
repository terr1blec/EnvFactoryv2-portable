import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.query_gen import QueryGen, QueryGenConfig

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 3
JUDGE_BACKEND = "agent"
# JUDGE_BACKEND = "llm"

# Checkpoints (saved sample json) to resume from; the seed is the list position.
CHECKPOINTS = [
    "data/queries_v1/20260723_125743-evo_deepseek-sol_deepseek-seed1.json",
    "data/queries_v1/20260723_130054-evo_deepseek-sol_deepseek-seed2.json",
    "data/queries_v1/20260723_130404-evo_deepseek-sol_deepseek-seed0.json",
    "data/queries_v1/20260723_131653-evo_deepseek-sol_deepseek-seed1.json",
    "data/queries_v1/20260723_131741-evo_deepseek-sol_deepseek-seed2.json",
    "data/queries_v1/20260723_131854-evo_deepseek-sol_deepseek-seed0.json",
]

CHECKPOINTS = CHECKPOINTS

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
        max_retries=5,
        max_turns=3,
        max_iterations_per_turn=8,
        max_agent_turns=15,

        # Environment Sampling
        sample_strategy="naive",
        min_envs=1,
        max_envs=2,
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
        log_folder="log/QueryGen",

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        save_folder="data/queries_v1",
        environment_config_path="configs/environment_config_v1.json",
    )


async def run_seed(seed: int, ckpt_path: str, semaphore: asyncio.Semaphore) -> None:
    """Resume one QueryGen pipeline for a given seed under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Resuming seed %d from %s", seed, ckpt_path)
        try:
            gen = QueryGen(build_config(seed))
            await gen.gen(ckpt_path=ckpt_path)
            logger.info("✅ Finished seed %d", seed)
        except Exception:
            logger.exception("❌ Seed %d failed", seed)


async def main():
    # Fan out the checkpoints, capping how many run at once.
    semaphore = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(
        run_seed(seed, ckpt_path, semaphore) for seed, ckpt_path in enumerate(CHECKPOINTS)
    ))


if __name__ == "__main__":
    asyncio.run(main())
