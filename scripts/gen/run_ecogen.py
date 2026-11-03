"""Design an ecosystem and build its missing environments; resume or optionally extend with --ecosystem NAME."""

import argparse
import asyncio
import os
from pathlib import Path
import signal
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.gen import Gen
from src.gen.eco_gen import EcoGen, EcoGenConfig
from src.utils.provenance import recorded, terminate


def parser(*, binding=False):
    result = argparse.ArgumentParser(description=(
        "Bind unbound environments to existing ecosystems, creating settings when none fit."
        if binding else __doc__
    ))
    result.add_argument("--config", default=str(ROOT / "configs/gen/eco_gen.yaml"))
    result.add_argument("--ecosystem-config", dest="ecosystem_config_path")
    result.add_argument("--environment-config", dest="environment_config_path")
    result.add_argument("--env-config", dest="env_gen_config_path")
    result.add_argument("--ecosystem-guidance")
    result.add_argument("--log-folder")
    if binding:
        result.add_argument("--environments", nargs="+", help="Limit binding to these environment names.")
    else:
        result.add_argument("--ecosystem", help="Create this exact name, or resume/optionally extend its saved ecosystem.")
        result.add_argument("--enable-envs-extension", action=argparse.BooleanOptionalAction, default=None,
                            help="Let Design optionally add members to the saved --ecosystem; defaults to config (true).")
        result.add_argument("--environment-guidance")
        result.add_argument("--max-env-retries", type=int, help="Additional attempts per missing environment; defaults to config.")
        result.add_argument("--concurrency", type=int, help="Maximum simultaneous environment builds; defaults to config.")
    return result


def load_settings(args):
    overrides = {key: value for key, value in vars(args).items()
                 if key not in {"config", "ecosystem", "environments"} and value is not None}
    return Gen.load_config(EcoGenConfig, args.config, **overrides)


async def main(args):
    config = load_settings(args)
    with recorded("ecogen", config, ecosystem=args.ecosystem) as record:
        spec = await EcoGen(config).gen(name=args.ecosystem)
        record.update(ecosystem=spec["name"], environments=list(spec["environments"]))
        print(f"Ecosystem ready: {spec['name']} ({len(spec['environments'])} environments)")


if __name__ == "__main__":
    args = parser().parse_args()
    os.chdir(ROOT)
    signal.signal(signal.SIGTERM, terminate)
    asyncio.run(main(args))
