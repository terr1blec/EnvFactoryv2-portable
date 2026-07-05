import asyncio
import logging

from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenMode

logger = logging.getLogger(__name__)


async def main():
    # Configuration - edit values directly here
    config = QueryGenConfig(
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
        max_turns=3,

        # Environment Sampling
        sample_strategy="naive",
        min_envs=1,
        max_envs=3,
        seed=24,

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
        environment_config_path = "configs/environment_config.json",
    )

    ckpt_path = None

    # Run pipeline
    gen = QueryGen(config)
    await gen.gen(ckpt_path=ckpt_path)


if __name__ == "__main__":
    asyncio.run(main())
