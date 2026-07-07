import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.env_gen import EnvGen, EnvGenConfig

logger = logging.getLogger(__name__)


async def main():
    # Configuration - edit values directly here
    config = EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        draft_model="deepseek",
        code_model="deepseek",
        evaluate_model="deepseek",
        test_model="deepseek",

        # Pipeline Configuration
        mode="complex",
        max_retries=3,
        max_iterations=20,
        max_agent_turns=20,

        # Model Settings
        temperature=1.0,
        top_p=1.0,
        presence_penalty=0,
        enable_thinking=True,

        # Logging
        log_folder="log/EnvGen",
        enable_dump_token_usage=False,

        # Tool Configuration
        model_family="DeepSeek-V4",

        # File Management
        research_folder="envs/research",
        sketch_folder="envs/sketches",
        tool_folder="envs/tools",
        environment_config_path="configs/environment_config.json",
    )

    # Run pipeline
    gen = EnvGen(config)
    await gen.gen()


if __name__ == "__main__":
    asyncio.run(main())
