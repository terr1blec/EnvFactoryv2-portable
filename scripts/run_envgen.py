import argparse
import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.env_gen import EnvGen, EnvGenConfig

logger = logging.getLogger(__name__)


MODE = "complex"
GUIDANCE = []
NUM_ENVS = 1
CONCURRENCY = 1

ENV_CONFIG_PATH = "configs/environment_config_v1.json"


def build_config(mode: str, guidance: str | None) -> EnvGenConfig:
    """Build the EnvGenConfig for one example run."""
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
        mode=mode,

        # Judge Configuration
        judge_backend="agent_as_judge",
        max_interaction_steps=100,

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
        judge_folder="envs/judges",
        environment_config_path=ENV_CONFIG_PATH,

        # User Guidance
        user_guidance=guidance,
    )


async def run_one(index: int, mode: str, guidance: str | None, semaphore: asyncio.Semaphore) -> None:
    """Run one full EnvGen pipeline (research -> ... -> terminate) under the concurrency limit."""
    async with semaphore:
        logger.info("🚀 Starting run %d", index)
        try:
            gen = EnvGen(build_config(mode, guidance))
            await gen.gen()
            logger.info("✅ Finished run %d", index)
        except Exception:
            logger.exception("❌ Run %d failed", index)


async def main(mode: str, guidance: str | None, num_envs: int) -> None:
    semaphore = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(run_one(i, mode, guidance, semaphore) for i in range(num_envs)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate example environment(s) with the agent-as-judge backend.")
    parser.add_argument("--mode", choices=["real", "complex"], default=MODE, help=f"Generation mode (default: {MODE}).")
    parser.add_argument("--guidance", default=GUIDANCE, help="Research direction; pass '' to let it pick a gap.")
    parser.add_argument("--num-envs", type=int, default=NUM_ENVS, help=f"How many envs to generate (default: {NUM_ENVS}).")
    args = parser.parse_args()

    asyncio.run(main(args.mode, args.guidance or None, args.num_envs))
