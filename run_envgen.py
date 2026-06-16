import asyncio
import logging

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenMode

logger = logging.getLogger(__name__)


async def main():
    # Configuration - edit values directly here
    config = EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        code_model="mimo-pro",
        test_model="mimo",

        # Pipeline Configuration
        mode="real",  # "real", "complex", or "guided"
        max_retries=3,
        max_iterations=20,
        max_turns=20,

        # Model Settings
        temperature=1.0,
        top_p=0.95,
        presence_penalty=1.5,
        enable_thinking=False,

        # Logging
        log_folder="log",
        enable_dump_token_usage=False,

        # Tool Configuration
        tool_parser_name="hermes",

        # File Management
        research_folder="envs/research",
        sketch_folder="envs/sketches",
        database_folder="envs/schemas",
        tool_folder="envs/tools",
    )

    # Run pipeline
    gen = EnvGen(config)
    await gen.gen()


if __name__ == "__main__":
    asyncio.run(main())
