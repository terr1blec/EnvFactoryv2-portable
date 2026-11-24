"""Design/build an ecosystem, or grade one or all existing workflow ecosystems."""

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
from src.utils.provenance import recorded, terminate


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--config", default=str(ROOT / "configs/gen/run.yaml"),
                        help="Path to generation run.yaml (default: configs/gen/run.yaml).")
    result.add_argument("--ecosystem", help="Create this exact name, or resume/optionally extend its saved ecosystem.")
    result.add_argument("--grade", action="store_true",
                        help="Reassess all existing workflow ecosystems, or only --ecosystem NAME.")
    return result


def load_settings(args):
    return Gen.load_config(EcoGenConfig, args.config)


async def main(args):
    config = load_settings(args)
    apply_logging_level(config.logging_level)
    count = Gen.load_section_runner_options(args.config, "eco_gen")["count"]
    if (args.ecosystem or args.grade) and count != 1:
        raise SystemExit("--ecosystem/--grade requires eco_gen.count == 1")
    if args.grade and not args.ecosystem:
        return await run_maintenance(config)
    with recorded("ecogen", config, ecosystem=args.ecosystem, count=count,
                  mode="grade" if args.grade else "gen") as record:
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


async def run_maintenance(config):
    """Bound parallel workflow grade runs; each worker retains its own agent-run limit."""
    names = [name for name, spec in load_ecosystems(config.ecosystem_config_path).items() if spec.get("workflow")]
    semaphore = asyncio.Semaphore(config.concurrency)

    async def run(name):
        async with semaphore:
            generator = EcoGen(replace(config))
            try:
                report = await generator.grade(name=name)
            except Exception as exc:
                report = {"ecosystem": name, "status": "incomplete", "outcome": "error", "reason": str(exc)}
            print(json.dumps(report, ensure_ascii=False), flush=True)
            return report

    with recorded("ecosystem_grade", config, ecosystems=names, concurrency=config.concurrency) as record:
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
