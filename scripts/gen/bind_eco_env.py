"""Bind unbound environments; create ecosystems immediately when existing settings do not fit."""

import asyncio
import os
from pathlib import Path
import signal
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.gen.run_ecogen import load_settings, parser
from src.gen.eco_gen import EcoGen
from src.utils.provenance import recorded, terminate


async def main(args):
    config = load_settings(args)
    with recorded("bind_eco_env", config, environments=args.environments) as record:
        report = await EcoGen(config).bind(args.environments)
        record.update(report_id=report["id"], created=report.get("created", []),
                      bindings=report["bindings"], admission_errors=report["admission_errors"])
        print(f"Bindings report: {config.log_folder}/bindings_{report['id']}.json")
        if report["admission_errors"]:
            record["outcome"] = "partial"
            raise RuntimeError(f"{len(report['admission_errors'])} registered env(s) excluded; inspect the report")


if __name__ == "__main__":
    args = parser(binding=True).parse_args()
    os.chdir(ROOT)
    signal.signal(signal.SIGTERM, terminate)
    asyncio.run(main(args))
