"""Collect native metrics and observed wall times. Missing scores stay null."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.config import AB15, ALL_BENCHMARKS, benchmark, manifest, name, read
from lib.paths import P, beneath
from lib.run_meta import write_json

from lib.results import ARTIFACTS, native_file


def collect(run):
    if not run.is_dir():
        raise ValueError(f"Missing run directory: {run}")
    results = {}
    suite = run / "run_meta.json"
    requested = set()
    if suite.exists():
        requested = {b["name"] for lane in read(suite)["protocol"].get("lanes", []) for b in lane["benchmarks"]}
    for key in ALL_BENCHMARKS:
        directory = run / key
        if not directory.is_dir() and key not in requested:
            continue
        meta = directory / "run_meta.json"
        smoke = meta.exists() and read(meta)["protocol"].get("smoke", False)
        path = native_file(directory, key, smoke)
        fields = ["reward", "accepted"] if key == "vitabench" and smoke else ARTIFACTS[key][1]
        native = read(path) if path else {}
        if key in ("automationbench", AB15) and "upstream_revision" in native:
            if native["upstream_revision"] != manifest()[benchmark(key)["repository"]]["commit"]:
                raise ValueError(f"Unexpected AutomationBench release in {path}")
        if key == AB15:
            fields = fields + [k for k in native if k.startswith(("pass_at_", "pass_pow_"))
                               and k.rsplit("_", 1)[1].isdigit()]
        status = read(directory / "status.json") if (directory / "status.json").exists() else {}
        values = {k: native[k] for k in fields if native.get(k) is not None} if fields else native
        state = status.get("state", "unverified" if path else "pending")
        results[key] = dict(scope="smoke" if smoke else "full", state=state, elapsed_seconds=status.get("elapsed_seconds"),
                            metrics=values or None, artifact=str(path.relative_to(run)) if path else None)
    return results


def markdown_table(rows, artifact_prefix=""):
    lines = ["| Benchmark | Scope | State | Native metrics | Seconds |", "|---|---|---|---|---:|"]
    for key, row in rows.items():
        metrics = row["metrics"] or {}
        display = ", ".join(f"{k}={v:.6g}" for k, v in metrics.items() if type(v) in (float, int))
        elapsed = row["elapsed_seconds"]
        value = display or (f"[native statistics]({artifact_prefix}{row['artifact']})" if metrics else "—")
        lines.append(f"| {key} | {row['scope']} | {row['state']} | {value} | {round(elapsed, 2) if elapsed is not None else '—'} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run-dir", type=Path)
    group.add_argument("--run-id")
    a = parser.parse_args()
    run = beneath(a.run_dir or P.runs / name(a.run_id), P.runs)
    rows = collect(run)
    write_json(run / "scores.json", rows)
    (run / "scores.md").write_text(markdown_table(rows))
    print(run / "scores.md")


if __name__ == "__main__":
    main()
