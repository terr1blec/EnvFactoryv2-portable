import argparse
import asyncio
import json
import logging
import os
import sys
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenState

logger = logging.getLogger(__name__)

# Batch configuration
CONCURRENCY = 4


# Real-mode environments (default) — filtered from the v0 reports, deduplicated.
REAL_ENVS = [
    # finance
    "StripeInvoicing", "PlaidFinancialDataAggregation", "SubscriptionManagement",
    # travel
    "FlightBooking", "HotelBooking", "CarRental", "TrainBooking", "ActivityBooking",
    "CorporateTravelBooking", "TravelGuard", "MapFlow",
    # cloud / infra / code
    "BucketManager", "CloudFrontCDN", "CloudInfrastructure", "CloudVM", "DnsManager",
    "IAManager", "DevPlatform",
    # business / media / social / academic
    "DealFlow", "StoreFlow", "GameStore", "CinemaPro", "LearnHub",
    # health / legal / energy / agriculture / environment
    "HealthBridge", "DocketPro", "GridFlow", "CarbonLedger", "CropCycle",
]

# Complex-mode environments — run separately with mode="complex".
COMPLEX_ENVS = ["EnvSight", "LabBench", "EntombedMaze", "CompostPile"]

# Each mode is paired with the env list whose reports were written for that mode.
MODE_ENVS = {
    "real": REAL_ENVS,
    "complex": COMPLEX_ENVS,
}


def load_registered_envs(config_path) -> set:
    """Return the set of env names already registered in the environment config."""
    try:
        registry = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    return set(registry) if isinstance(registry, dict) else set()


async def resume_one(config: EnvGenConfig, env_name: str, semaphore: asyncio.Semaphore) -> None:
    """Run one environment from Draft onward (reusing its research report) under the concurrency limit."""
    async with semaphore:
        report_path = config.research_folder / f"{env_name}.md"
        if not report_path.exists():
            logger.warning("⏭️  Skipping %s: no research report at %s", env_name, report_path)
            return

        logger.info("🚀 Starting %s", env_name)
        gen = EnvGen(config)

        # Seed the context with the preloaded report and start at Draft.
        context = EnvGenContext(config=config, id=uuid4().hex)
        context.extra_info["research_report"] = report_path.read_text(encoding="utf-8")

        state = EnvGenState.Drafting
        try:
            for iteration in range(config.max_iterations):
                gen.logger.logger.info("🔄 [%s] Iter: %d | State: %s", env_name, iteration, state.value)

                if state == EnvGenState.Drafting:
                    state = await gen.draft(context)
                elif state == EnvGenState.Coding:
                    state = await gen.code(context)
                elif state == EnvGenState.Validating:
                    state = await gen.validate(context)
                elif state == EnvGenState.Terminated:
                    break
        except Exception:
            gen.logger.logger.exception("❌ [%s] Pipeline aborted, saving generated artifacts and logs", env_name)
        finally:
            await gen.terminate(context, success=(state == EnvGenState.Terminated))
        logger.info("✅ Finished %s", env_name)


async def main(mode: str = "real"):
    # Configuration - edit values directly here
    config = EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        draft_model="deepseek",
        code_model="deepseek",
        validate_model="deepseek",

        # Pipeline Configuration
        mode=mode,
        max_retries=3,
        max_iterations=12,
        max_agent_turns=30,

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
        research_guidance=None,
    )

    # Env list is paired with the mode so real reports never feed the complex prompts.
    env_names = MODE_ENVS[mode]

    # Skip envs already registered in the config — they are already generated.
    registered = load_registered_envs(config.environment_config_path)
    pending = [name for name in env_names if name not in registered]
    skipped = [name for name in env_names if name in registered]
    if skipped:
        logger.info("⏭️  Skipping %d already-registered env(s): %s", len(skipped), ", ".join(skipped))

    # Fan out the pending environments, capping how many run at once.
    semaphore = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(resume_one(config, name, semaphore) for name in pending))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Resume EnvGen from existing research reports (skip Research).")
    parser.add_argument(
        "--mode", choices=list(MODE_ENVS), default="real",
        help="Generation mode and its matching env list (default: real).",
    )
    args = parser.parse_args()
    asyncio.run(main(args.mode))
