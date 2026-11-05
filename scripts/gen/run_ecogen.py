"""Design/build an ecosystem, or grade/repair an existing --ecosystem NAME."""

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


def _positive_count(value):
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("--count must be positive")
    return count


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
        mode = result.add_mutually_exclusive_group()
        mode.add_argument("--grade", action="store_true",
                            help="Reassess an existing ecosystem without designing or building members.")
        mode.add_argument("--repair", action="store_true", help="Stage and validate repairs of one existing ecosystem.")
        result.add_argument("--dry-run", action="store_true", help="With --repair, validate without changing library files or receipts.")
        result.add_argument("--allow-contract-update", action="store_true", help="Allow reviewed, scoped facts/handoff corrections during repair.")
        result.add_argument("--enable-envs-extension", action=argparse.BooleanOptionalAction, default=None,
                            help="Let Design optionally add members to the saved --ecosystem; defaults to config (true).")
        result.add_argument("--environment-guidance")
        result.add_argument("--max-env-retries", type=int, help="Additional attempts per missing environment; defaults to config.")
        result.add_argument("--concurrency", type=int, help="Maximum simultaneous environment builds; defaults to config.")
        result.add_argument("--count", type=_positive_count, default=1,
                            help="Design this many ecosystems; a failed one does not stop the rest.")
    return result


def load_settings(args):
    overrides = {key: value for key, value in vars(args).items()
                 if key not in {"config", "ecosystem", "environments", "count", "grade", "repair", "dry_run", "allow_contract_update"}
                 and value is not None}
    return Gen.load_config(EcoGenConfig, args.config, **overrides)


async def main(args):
    if (args.grade or args.repair) and not args.ecosystem:
        raise SystemExit("--grade/--repair requires --ecosystem NAME")
    if (args.dry_run or args.allow_contract_update) and not args.repair:
        raise SystemExit("--dry-run and --allow-contract-update require --repair")
    if args.ecosystem and args.count != 1:
        raise SystemExit("--ecosystem names one ecosystem; it cannot be combined with --count")
    config = load_settings(args)
    with recorded("ecogen", config, ecosystem=args.ecosystem, count=args.count,
                  mode="grade" if args.grade else "repair" if args.repair else "gen") as record:
        if args.repair:
            report = await EcoGen(config).repair(name=args.ecosystem, dry_run=args.dry_run,
                                                allow_contract_update=args.allow_contract_update)
            record.update(repair=report["artifact"], outcome=report["outcome"])
            print(f"Ecosystem repair: {report['ecosystem']} — {report['outcome']} ({report['artifact']})")
            if report["status"] != "passed":
                raise SystemExit(2 if report["status"] == "incomplete" else 1)
            return
        if args.grade:
            report = await EcoGen(config).grade(name=args.ecosystem)
            record.update(grade=report["artifact"], outcome=report["status"])
            print(f"Ecosystem grade: {report['ecosystem']} — {report['status']} ({report['artifact']})")
            if report["status"] != "passed":
                raise SystemExit(2 if report["status"] == "incomplete" else 1)
            return
        built, failed = [], []
        record.update(ecosystems=built, failures=failed)
        generator = EcoGen(config)
        for index in range(1, args.count + 1):
            try:
                spec = await generator.gen(name=args.ecosystem)
            except Exception as exc:
                if args.count == 1:
                    raise
                failed.append(f"{type(exc).__name__}: {exc}"[:500])
                print(f"Ecosystem {index}/{args.count} failed: {failed[-1]}")
                continue
            built.append({"ecosystem": spec["name"], "environments": list(spec["environments"])})
            print(f"Ecosystem ready: {spec['name']} ({len(spec['environments'])} environments)")
        if failed:
            record["outcome"] = "partial" if built else "failed"
            raise RuntimeError(f"{len(failed)} of {args.count} ecosystems failed; {len(built)} completed")

if __name__ == "__main__":
    args = parser().parse_args()
    os.chdir(ROOT)
    signal.signal(signal.SIGTERM, terminate)
    asyncio.run(main(args))
