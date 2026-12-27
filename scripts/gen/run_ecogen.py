"""Design/build an ecosystem, or grade/repair one or all existing ecosystems."""

import argparse
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import signal
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.gen import Gen, apply_logging_level
from src.gen.eco_gen import EcoGen, EcoGenConfig
from src.gen.eco_gen.registry import load_ecosystems
from src.gen.env_gen.grade import latest_grades
from src.utils.provenance import generation_startup, recorded, terminate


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
    result.add_argument("--config", default=str(ROOT / "configs/gen/gen.yaml"),
                        help="Path to generation gen.yaml (default: configs/gen/gen.yaml).")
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
                            help="Reassess all existing ecosystems, or only --ecosystem NAME.")
        mode.add_argument("--repair", action="store_true",
                            help="Repair all existing ecosystems, or only --ecosystem NAME.")
        result.add_argument("--dry-run", action="store_true", help="With --repair, validate without changing library files or receipts.")
        result.add_argument("--allow-contract-update", action="store_true", help="Allow reviewed, scoped facts/handoff corrections during repair.")
        result.add_argument("--repair-cases", type=Path, help="JSON list of public-call reproductions for --repair --ecosystem NAME.")
        result.add_argument("--enable-envs-extension", action=argparse.BooleanOptionalAction, default=None,
                            help="Let Design optionally add members to the saved --ecosystem; defaults to config (true).")
        result.add_argument("--environment-guidance")
        result.add_argument("--max-env-retries", type=int, help="Additional attempts per missing environment; defaults to config.")
        result.add_argument("--concurrency", type=int, help="Maximum parallel member builds or maintenance workers; defaults to config.")
        result.add_argument("--count", type=_positive_count, default=None,
                            help="Design this many ecosystems; defaults to eco_gen.count in gen.yaml.")
    return result


def load_settings(args):
    overrides = {key: value for key, value in vars(args).items()
                 if key not in {"config", "ecosystem", "environments", "count", "grade", "repair", "dry_run", "allow_contract_update", "repair_cases"}
                 and value is not None}
    return Gen.load_config(EcoGenConfig, args.config, **overrides)


async def grade_saved(generator, config, name):
    spec = load_ecosystems(config.ecosystem_config_path).get(name, {})
    if spec.get("workflow"):
        return await generator.grade(name=name)
    cached = latest_grades(generator._env_config(), spec.get("environments", []), ecosystems={name: spec})
    return await generator.grade(name=name, member_grades=cached)


async def main(args):
    if args.repair_cases and not (args.repair and args.ecosystem):
        raise SystemExit("--repair-cases requires --repair and a named --ecosystem")
    if (args.dry_run or args.allow_contract_update) and not args.repair:
        raise SystemExit("--dry-run and --allow-contract-update require --repair")
    count = args.count if args.count is not None else Gen.load_section_runner_options(args.config, "eco_gen")["count"]
    if (args.ecosystem or args.grade or args.repair) and count != 1:
        raise SystemExit("--ecosystem/--grade/--repair cannot be combined with --count")
    config = load_settings(args)
    # Keep the CLI robust to lightweight test/dry-run config doubles that only
    # provide the fields consumed by the selected operation.
    apply_logging_level(getattr(config, "logging_level", "INFO"))
    if (args.grade or args.repair) and not args.ecosystem:
        return await run_maintenance(args, config)
    with recorded("ecogen", config, ecosystem=args.ecosystem, count=count,
                  mode="grade" if args.grade else "repair" if args.repair else "gen") as record:
        if args.repair:
            cases = json.loads(args.repair_cases.read_bytes()) if args.repair_cases else []
            report = await EcoGen(config).repair(name=args.ecosystem, dry_run=args.dry_run,
                                                allow_contract_update=args.allow_contract_update, cases=cases)
            record.update(repair=report["artifact"], outcome=report["outcome"])
            print(f"Ecosystem repair: {report['ecosystem']} — {report['outcome']} ({report['artifact']})")
            if report["status"] != "passed":
                raise SystemExit(2 if report["status"] == "incomplete" else 1)
            return
        if args.grade:
            generator = EcoGen(config)
            report = await grade_saved(generator, config, args.ecosystem)
            record.update(grade=report["artifact"], outcome=report["status"])
            print(f"Ecosystem grade: {report['ecosystem']} — {report['status']} ({report['artifact']})")
            if report["status"] != "passed":
                raise SystemExit(2 if report["status"] == "incomplete" else 1)
            return
        built, failed = [], []
        record.update(ecosystems=built, failures=failed)
        generator = EcoGen(config)
        for index in range(1, count + 1):
            try:
                spec = await generator.gen(name=args.ecosystem)
            except Exception as exc:
                if count == 1:
                    raise
                failed.append(f"{type(exc).__name__}: {exc}"[:500])
                print(f"Ecosystem {index}/{count} failed: {failed[-1]}")
                continue
            built.append({"ecosystem": spec["name"], "environments": list(spec["environments"])})
            print(f"Ecosystem built: {spec['name']} ({len(spec['environments'])} environments)")
        if failed:
            record["outcome"] = "partial" if built else "failed"
            raise RuntimeError(f"{len(failed)} of {count} ecosystems failed; {len(built)} completed")


async def run_maintenance(args, config):
    """Bound parallel ecosystem operations; each worker retains its own agent-run limit."""
    names = list(load_ecosystems(config.ecosystem_config_path))
    semaphore = asyncio.Semaphore(config.concurrency)
    async def run(name):
        async with semaphore:
            generator = EcoGen(replace(config))
            try:
                if args.repair:
                    report = await generator.repair(name=name, dry_run=args.dry_run,
                                                    allow_contract_update=args.allow_contract_update)
                else:
                    report = await grade_saved(generator, config, name)
            except Exception as exc:
                report = {"ecosystem": name, "status": "incomplete", "outcome": "error", "reason": str(exc)}
            print(json.dumps(report, ensure_ascii=False), flush=True)
            return report
    with recorded("ecosystem_repair" if args.repair else "ecosystem_grade", config,
                  ecosystems=names, concurrency=config.concurrency) as record:
        tasks = [asyncio.create_task(run(name)) for name in names]
        try:
            reports = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        record["results"] = reports
        record["outcome"] = "completed" if all(r["status"] == "passed" for r in reports) else "partial"
    if any(r["status"] != "passed" for r in reports):
        raise SystemExit(1)

if __name__ == "__main__":
    args = parser().parse_args()
    os.chdir(ROOT)
    signal.signal(signal.SIGTERM, terminate)
    generation_startup("ecogen")
    asyncio.run(main(args))
