import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.env_gen import EnvGen, EnvGenConfig

logger = logging.getLogger(__name__)

CONCURRENCY = 4
NUM_ENVS = 8


def build_config(research_guidance: str = None) -> EnvGenConfig:
    """Build the EnvGenConfig for one run, seeded with a single complex-mode research guideline."""
    return EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        draft_model="deepseek",
        code_model="deepseek",
        validate_model="deepseek",

        # Pipeline Configuration
        mode="complex",
        max_retries=3,
        max_iterations=15,
        max_agent_turns=20,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0,
        enable_thinking=True,

        # Logging
        log_folder="log/EnvGen",

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        research_folder="envs/research",
        sketch_folder="envs/sketches",
        tool_folder="envs/tools",
        environment_config_path="configs/environment_config_v1.json",

        # User Guidance
        user_guidance=research_guidance,
    )


async def run_one(index: int, semaphore: asyncio.Semaphore) -> None:
    """Run one full EnvGen pipeline (research -> ... -> terminate) under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Starting run %d", index)
        try:
            gen = EnvGen(build_config(None))
            await gen.gen()
            logger.info("✅ Finished run %d", index)
        except Exception:
            logger.exception("❌ Run %d failed", index)


async def main():
    semaphore = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(run_one(i, semaphore) for i in range(NUM_ENVS)))


if __name__ == "__main__":
    asyncio.run(main())
