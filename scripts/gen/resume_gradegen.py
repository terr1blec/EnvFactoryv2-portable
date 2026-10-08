"""Rebuild Contrast packets and rerun GradeGen for tasks saved in QueryGen checkpoints.

Fast iteration on GradeGen without a full run: each selected task reruns the production
`_grade_for_commit` (Contrast -> Grade -> Audit -> heldout) from its saved opening world, reference
and Judge labels. Nothing is committed back to the checkpoints.

    python scripts/gen/resume_gradegen.py --batch log_v5/ScenGen/batch_<id>.json [--batch ...]
    python scripts/gen/resume_gradegen.py log_v5/QueryGen/checkpoints/<id>.json --only 0:1
    python scripts/gen/resume_gradegen.py task/<lifecycle_id>

`--reuse log_v5/GradeGenResume/<tag>` keeps each task's Contrast packet from that prior resume, and
`--keep-cases` keeps the checkpoint's own packet; both rerun only Grade -> Audit -> heldout. Tasks whose
saved packet never reached Grade are reported as failed at the contrast stage without requests.
"""

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(ROOT))

from src.gen import Gen  # noqa: E402
from src.gen.grade_gen import GradeGenConfig, contrast  # noqa: E402
from src.gen.query_gen.query import load_scenario  # noqa: E402
from src.gen.query_gen.run import QueryGen, QueryGenConfig, QueryGenContext  # noqa: E402
from src.tools.tool_manager import ToolManager  # noqa: E402
from src.utils.pricing import estimate_cost  # noqa: E402
from src.utils.query_sample import load_query_sample, query_sample_paths, selected_task_turn  # noqa: E402


def _checkpoints(args) -> list[str]:
    paths = list(args.checkpoints)
    for batch in args.batch:
        for chain in json.loads(Path(batch).read_text(encoding="utf-8"))["chains"]:
            paths += [path for path in chain["artifacts"]
                      if Path(path).resolve().is_relative_to(ROOT / "task")
                      or Path(path).resolve().is_relative_to(ROOT / "data_v5")
                      or Path(path).parent.name == "checkpoints"]
    return paths


def _tasks(path: str, only: set[str]) -> list[tuple[str, int, int]]:
    """(checkpoint, scenario, turn) for every committed turn whose task was valid with a reference."""
    selected = []
    for file in query_sample_paths(path):
        checkpoint = load_query_sample(file)
        for s, scenario in enumerate(checkpoint["scenarios"]):
            for t, turn in enumerate(scenario["turns"]):
                task = turn.get("best_task") or {}
                if selected_task_turn(checkpoint, turn) and task.get("validity_status") == "valid" and task.get("reference") and (
                    not only or f"{s}:{t}" in only
                ):
                    selected.append((str(file), s, t))
    return selected


def _restore(query_gen: QueryGen, config: QueryGenConfig, path: str, s: int, t: int):
    """The saved phase opening as an in-progress turn, with its committed history."""
    checkpoint = load_query_sample(path)
    scenarios = [load_scenario(item) for item in checkpoint["scenarios"][:s + 1]]
    turn = scenarios[-1].turns[t]
    task = turn.best_task
    # A Contrast failure must not expose a grader retained from the old checkpoint.
    task.grade_fcn = ""
    task.grade_spec = {}
    task.grade_trustworthy = False
    task.construction = {
        key: value for key, value in task.construction.items()
        if key not in {"cases", "contrast_repairs", "failed_case", "qualification", "audit_cases",
                       "audit_rejections", "grade_feedback", "grade_validation_findings",
                       "grade_reports", "grade_separation", "edit_rejections"}
    }
    scenarios[-1].turns = scenarios[-1].turns[:t]
    at_target = False
    for phase in scenarios[-1].phases:
        at_target = at_target or phase.id in task.covered
        phase.status = "pending" if at_target else "done"
    context = QueryGenContext(
        config=config, id=f"{uuid4().hex[:8]}-{checkpoint['id'][:8]}-s{s}t{t}",
        scenarios=scenarios, envs=checkpoint.get("envs") or list(turn.init_state),
        current_turn=deepcopy(turn),
    )
    query_gen._prepare_context(context)
    return context, task


def _saved_packet(reuse: Path | None, path: str, s: int, t: int) -> dict | None:
    """The saved Contrast packet for one task, from a prior resume or else from the checkpoint."""
    checkpoint = load_query_sample(path)
    if reuse is None:
        construction = checkpoint["scenarios"][s]["turns"][t]["best_task"]["construction"]
    else:
        matches = list((reuse / "tasks").glob(f"*-{checkpoint['id'][:8]}-s{s}t{t}.json"))
        if len(matches) > 1:
            raise ValueError(f"Expected one saved task for {checkpoint['id'][:8]}:s{s}t{t} in {reuse}, found {len(matches)}.")
        if not matches: # The prior run never finished this task
            return None
        construction = json.loads(matches[0].read_text(encoding="utf-8"))["construction"]
    # Qualified tasks record no stage; only a Contrast failure leaves no usable packet
    if (not construction.get("cases") or construction.get("failed_case")
            or (construction.get("qualification") or {}).get("stage") == "contrast"):
        return None
    # Contrast no longer builds a paraphrase or heldout negative; drop them so older packets grade as new ones
    cases = [case for case in construction["cases"]
             if not case["id"].startswith(("paraphrase", "heldout_negative"))]
    return {"cases": deepcopy(cases), "input_identity": construction["input_identity"],
            "edit_rejections": construction.get("edit_rejections") or {}}


def _usage(log_folder: Path, context_id: str) -> dict:
    """Cost and requests by agent from every log this task dumped."""
    by_agent: Counter = Counter()
    requests: Counter = Counter()
    unpriced: Counter = Counter()
    for log in log_folder.glob(f"*id{context_id[:8]}.json"):
        for key, entries in json.loads(log.read_text(encoding="utf-8")).items():
            if not isinstance(entries, list):
                continue
            agent = key.split(":")[0]
            if agent == "ContrastAgent" and key.endswith((":edits", ":edits:retry")):
                agent = "ContrastAgent/edits"
            for entry in entries:
                usage = entry["usage"]
                cost = estimate_cost(
                    usage["model"], usage["prompt_tokens"], usage["cache_hit_tokens"],
                    usage["completion_tokens"],
                )
                if cost is None:
                    unpriced[usage["model"]] += usage["requests"]
                else:
                    by_agent[agent] += cost
                requests[agent] += usage["requests"]
    return {"cost": dict(by_agent), "requests": dict(requests), "unpriced_requests": dict(unpriced)}


def _summary(task, context_id: str, label: str, log_folder: Path) -> dict:
    construction = task.construction
    cases = construction.get("cases") or []
    return {
        "task": label,
        "context_id": context_id,
        "status": task.grade_status,
        "error": task.grade_error,
        "stage": (construction.get("qualification") or {}).get("stage"),
        "failure_kind": (construction.get("qualification") or {}).get("failure_kind"),
        "edit_plan_rejections": construction.get("edit_rejections") or {},
        "executors": dict(Counter(f"{case['id'].split('_')[0]}:{case.get('executor')}" for case in cases)),
        "edit_exec_failures": [
            item["error"][:300] for item in construction.get("contrast_repairs") or []
            if item.get("executor") == "edit"
        ],
        "contrast_repairs": len(construction.get("contrast_repairs") or []),
        "audit_cases": [
            (case["id"], case.get("audit_expect"), case.get("judge_decision"), case.get("target_check_ids"))
            for case in construction.get("audit_cases") or []
        ],
        "findings": construction.get("grade_validation_findings"),
        **_usage(log_folder, context_id),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoints", nargs="*")
    parser.add_argument("--batch", action="append", default=[])
    parser.add_argument("--only", action="append", default=[], help="scenario:turn within one checkpoint")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--tag", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--provider", choices=["openai", "mimo", "deepseek"],
                        help="Override model aliases for this resume only; credentials remain in .env.")
    parser.add_argument("--agent", action="append", default=[], metavar="NAME=EFFORT[:MAX_TOKENS]",
                        help="Override one agent's agent_settings entry, e.g. grade=none or grade=high:16384.")
    parser.add_argument("--request-concurrency", type=int, default=4)
    packets = parser.add_mutually_exclusive_group()
    packets.add_argument("--reuse", type=Path, help="Prior resume log folder whose Contrast packets are kept.")
    packets.add_argument("--keep-cases", action="store_true", help="Keep each checkpoint's own Contrast packet.")
    args = parser.parse_args()
    if args.reuse or args.keep_cases:
        async def keep_packet(_gen, _context, _task):
            return None
        contrast.build_contrast_cases = keep_packet

    log_folder = ROOT / "log_v5/GradeGenResume" / args.tag
    env_config = os.getenv("ENVIRONMENT_CONFIG_PATH", os.fspath(ROOT / "configs/environment_config_v5.json"))
    # GEN_MODEL_FAMILY selects the tool template when the provider behind the model aliases changes
    family = {"model_family": os.environ["GEN_MODEL_FAMILY"]} if os.getenv("GEN_MODEL_FAMILY") else {}
    query_models, grade_models = {}, {}
    if args.provider:
        query_models = {key: args.provider for key in (
            "design_model", "propose_model", "review_model", "backward_judge_model", "forward_judge_model", "advance_model",
        )}
        grade_models = {key: args.provider for key in ("grade_model", "audit_model", "contrast_model")}
        family = {"model_family": "responses" if args.provider == "openai" else "DeepSeek-V4"}
    overrides = {}
    for item in args.agent:
        name, _, value = item.partition("=")
        effort, _, max_tokens = value.partition(":")
        overrides[name] = {"effort": effort, **({"max_tokens": int(max_tokens)} if max_tokens else {})}
    configs = []
    for config_cls, yaml_name, extra in ((QueryGenConfig, "query_gen.yaml", {**query_models, "environment_config_path": env_config}),
                                         (GradeGenConfig, "grade_gen.yaml", grade_models)):
        config = Gen.load_config(config_cls, ROOT / "configs/gen" / yaml_name, log_folder=os.fspath(log_folder),
                                 max_concurrent_requests=args.request_concurrency, **family, **extra)
        config.agent_settings = {**config.agent_settings, **overrides}
        configs.append(config)
    query_gen = QueryGen(*configs, ToolManager(env_config))
    selected = [item for path in _checkpoints(args) for item in _tasks(path, set(args.only))]
    print(f"Resuming GradeGen for {len(selected)} tasks -> {log_folder}")
    gate = asyncio.Semaphore(args.concurrency)
    stopped = asyncio.Event()
    stop_reason: list[str] = []
    summaries = []
    out = log_folder / "summary.json"

    def save_summary():
        cost = Counter()
        for summary in summaries:
            cost.update(summary.get("cost") or {})
        report = {"qualified": sum(s.get("status") == "successful" for s in summaries), "tasks": len(selected),
                  "status": dict(Counter(s.get("status", "crashed") for s in summaries)),
                  "cost_by_agent": dict(cost),
                  "cost_total": None if any(s.get("unpriced_requests") for s in summaries) else sum(cost.values()),
                  "summaries": summaries}
        log_folder.mkdir(parents=True, exist_ok=True)
        temporary = out.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        temporary.replace(out)
        return report

    save_summary()

    async def run(path: str, s: int, t: int) -> dict:
        label = f"{Path(path).stem[-10:]}:s{s}t{t}"
        async with gate:
            if stopped.is_set():
                summary = {"task": label, "status": "not_started", "failure_kind": stop_reason[0],
                           "error": f"Not started: an earlier task hit a terminal {stop_reason[0]} failure."}
                summaries.append(summary)
                save_summary()
                return summary
            runner = query_gen
            registry = load_query_sample(path).get("environment_config_path")
            if registry and Path(registry).resolve() != configs[0].environment_config_path.resolve():
                runner = QueryGen(*configs, ToolManager(registry))
                runner._request_gate = query_gen._request_gate
                runner.grade_gen._request_gate = runner._request_gate
            context, task = _restore(runner, configs[0], path, s, t)
            if args.reuse or args.keep_cases:
                packet = _saved_packet(args.reuse, path, s, t)
                if packet is None:
                    summary = {"task": label, "status": "failed", "stage": "contrast",
                               "error": "Reused packet missing or never reached Grade."}
                    summaries.append(summary)
                    save_summary()
                    return summary
                task.construction.update(deepcopy(packet))
            try:
                await runner._grade_for_commit(context, task)
            finally:
                await runner.dump_log(context.id, "resume")
                runner.context_manager.close_session(context.id)
            summary = _summary(task, context.id, label, log_folder)
            # The transport already retried; a terminal provider failure means a sustained outage
            if summary.get("failure_kind") and not stopped.is_set():
                stop_reason.append(summary["failure_kind"])
                stopped.set()
            # The graded task (cases, grader, reports) for diagnosis
            (log_folder / "tasks").mkdir(parents=True, exist_ok=True)
            (log_folder / "tasks" / f"{context.id}.json").write_text(
                json.dumps(asdict(task), ensure_ascii=False, default=str), encoding="utf-8",
            )
            print(f"{'✅' if task.grade_status == 'successful' else '❌'} {label} {task.grade_error[:160]}")
            summaries.append(summary)
            save_summary()
            return summary

    results = await asyncio.gather(*(run(*item) for item in selected), return_exceptions=True)
    summaries[:] = [
        result if isinstance(result, dict) else {"error": f"{type(result).__name__}: {result}"}
        for result in results
    ]
    report = save_summary()
    cost_text = "unknown (unpriced requests)" if report["cost_total"] is None else f"${report['cost_total']:.2f}"
    print(f"Qualified {report['qualified']}/{report['tasks']} | estimated cost {cost_text} | {out}")


if __name__ == "__main__":
    asyncio.run(main())
