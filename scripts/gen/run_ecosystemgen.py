"""Match new environments, queue unmatched ones, and plan ecosystems in batches."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.gen import Gen
from src.gen.scen_gen import ScenGenConfig
from src.gen.scen_gen.ecosystem_gen import EcosystemGen
from src.utils.provenance import recorded


async def main(args):
    overrides = {"log_folder": args.log_folder}
    for option, field in (
        (args.environment_config, "environment_config_path"),
        (args.ecosystem_config, "ecosystem_config_path"),
        (args.pending_file, "ecosystem_pending_path"),
        (args.threshold, "ecosystem_pending_threshold"),
    ):
        if option is not None:
            overrides[field] = option
    config = Gen.load_config(ScenGenConfig, args.config, **overrides)
    with recorded("ecosystemgen", config, seed=config.seed, flush=args.flush) as record:
        report = await EcosystemGen(config).gen(flush=args.flush)
        record.update(report_id=report["id"], admission_errors=len(report["admission_errors"]))
        print(f"Maintenance report: {config.log_folder}/maintenance_{report['id']}.json")
        if report["admission_errors"]:
            record["outcome"] = "partial"
            raise RuntimeError(f"{len(report['admission_errors'])} registered env(s) excluded; inspect the report")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/gen/scen_gen.yaml")
    parser.add_argument("--environment-config")
    parser.add_argument("--ecosystem-config")
    parser.add_argument("--pending-file")
    parser.add_argument("--log-folder", default="log_v5/EcosystemGen")
    parser.add_argument("--threshold", type=int)
    parser.add_argument("--flush", action="store_true", help="Plan a nonempty queue even below threshold or unchanged.")
    asyncio.run(main(parser.parse_args()))
