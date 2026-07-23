import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenState

logger = logging.getLogger(__name__)


CONCURRENCY = 2
ENV_CONFIG_PATH = "configs/environment_config_v1.json"

REAL_ENVS = [
    # finance
    "DealFlow", "PaymentGateway", "StripeInvoicing", "Plaid", "SubscriptionManagement", "CarbonLedger",

    # cloud / infra / code / health
    "BucketManager", "CloudFrontCDN", "CloudInfrastructure", "DnsManager", "DevPlatform", "IAManager", "HealthBridge",

    # travel / media / retail / academic
    "ActivityBooking", "CarRentalLegacy", "FlightHub", "HotelBooking", "TrainBooking", "TravelGuard", "MapFlow",
    "CinemaPro", "GameStore", "LearnHub", "StoreFlow", "TMDB",

    # legal / energy ops
    "DocketPro", "GridFlow",
]

COMPLEX_ENVS = [
    # trading / operations desks / energy
    "AetherExchange", "MercuryTrading", "ThePowerHub", "BlockDesk", "ChokePoint", "ApogeeControl",

    # legal / security / discovery puzzles / ops
    "ClaimCraft", "FinePrint", "GateKeeper", "EnvSight", "PatternForge", "ContainmentDesk", "WildFireDesk",
    "PipelinePulse", "PivotChain", "LabBench", "NetPivot", "ReactorCore", "SignalBreak",

    # travel / film / media
    "CorporateTravelBooking", "FareHarbor", "ReelDeal", "FeedPulse", "WorkingTitle",

    # chemistry / pharma / brewing / agriculture / ecology
    "AlchemicalAtelier", "ReagentForge", "DoseWatch", "WortWarden", "CropCircle", "CompostPile",
    "TheLineKitchen", "TheFlyRoom", "TheGridWeaver", "DeepBlue", "TidePoolObservatory",
    "DrownedArchive", "EntombedMaze", "TheBusyFactory",

    # process/manufacturing ops
    "TheCatalyticCascade", "TheFabLattice", "TheMineralVein", "TheHiddenBistro",
]

MODE_ENVS = {
    "real": REAL_ENVS,
    "complex": COMPLEX_ENVS,
}

def load_registered_envs(config_path) -> set:
    """Return the set of env names already registered in the environment config."""
    try:
        registry = json.loads(Path(config_path).read_text(encoding="utf-8"))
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

        # Seed the context
        context = EnvGenContext(config=config, id=uuid4().hex)
        context.research_report = report_path.read_text(encoding="utf-8")

        # Start from drafting
        state = EnvGenState.Drafting
        try:
            for iteration in range(config.max_iterations):
                gen.logger.logger.info("🔄 [%s] Iter: %d | State: %s", env_name, iteration, state.value)

                if state == EnvGenState.Drafting:
                    state = await gen.draft(context)
                elif state == EnvGenState.Coding:
                    state = await gen.code(context)
                elif state == EnvGenState.Judging:
                    state = await gen.judge(context)
                elif state == EnvGenState.Terminated:
                    break
        except Exception:
            gen.logger.logger.exception("❌ [%s] Pipeline aborted, saving generated artifacts and logs", env_name)
        finally:
            await gen.terminate(context, success=(state == EnvGenState.Terminated))
        logger.info("✅ Finished %s", env_name)


async def main(mode: str = "real"):
    # Configuration
    config = EnvGenConfig(
        # Model Configuration
        research_model="deepseek",
        draft_model="deepseek",
        code_model="deepseek",
        seed_model="deepseek",
        judge_model="deepseek",

        # Pipeline Configuration
        max_retries=3,
        max_iterations=15,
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
        user_guidance=None,
    )

    # Prepare envs
    envs = MODE_ENVS[mode]
    registered_envs = load_registered_envs(config.environment_config_path)
    pending = [name for name in envs if name not in registered_envs]
    skipped = [name for name in envs if name in registered_envs]
    if skipped:
        logger.info("⏭️  Skipping %d already-registered env(s): %s", len(skipped), ", ".join(skipped))

    # Start envs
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
