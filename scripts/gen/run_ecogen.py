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
from src.utils.provenance import recorded, terminate


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--config", default=str(ROOT / "configs/gen/run.yaml"),
                        help="Path to generation run.yaml (default: configs/gen/run.yaml).")
    result.add_argument("--ecosystem", help="Create this exact name, or resume/optionally extend its saved ecosystem.")
    mode = result.add_mutually_exclusive_group()
    mode.add_argument("--grade", action="store_true",
                        help="Reassess all existing ecosystems, or only --ecosystem NAME.")
    mode.add_argument("--repair", action="store_true",
                        help="Repair all existing ecosystems, or only --ecosystem NAME.")
    result.add_argument("--dry-run", action="store_true", help="With --repair, validate without changing library files or receipts.")
    result.add_argument("--allow-contract-update", action="store_true", help="Allow reviewed, scoped facts/handoff corrections during repair.")
    result.add_argument("--repair-cases", type=Path, help="JSON list of public-call reproductions for --repair --ecosystem NAME.")
    return result


def load_settings(args):
    return Gen.load_config(EcoGenConfig, args.config)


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
    config = load_settings(args)
    apply_logging_level(config.logging_level)
    count = Gen.load_section_runner_options(args.config, "eco_gen")["count"]
    if (args.ecosystem or args.grade or args.repair) and count != 1:
        raise SystemExit("--ecosystem/--grade/--repair requires eco_gen.count == 1")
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
    if not all(r["status"] == "passed" for r in reports):
        raise SystemExit(2 if any(r["status"] == "incomplete" for r in reports) else 1)


if __name__ == "__main__":
    os.chdir(ROOT)
    signal.signal(signal.SIGTERM, terminate)
    asyncio.run(main(parser().parse_args()))
