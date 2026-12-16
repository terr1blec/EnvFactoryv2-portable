#!/usr/bin/env python3
"""Portable Claw-Eval runner aligned with group Bench_Eval (cyborvirtue/bench-eval commit cbee656).

Key protocol pins:
- Context window: 122880 (CLAW_CONTEXT_LIMIT=122880)
- max_tokens: 16384
- trials: 3 (1 in --smoke unless --trials is explicitly set, or pass --task-list for frozen cohort)
- Student sampling: temp=1.0, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=1.5,
  repetition_penalty=1.0, chat_template_kwargs={"enable_thinking": True}
- reasoning_field: "reasoning_content" (default for SGLang; override via --reasoning-field for vLLM/OpenRouter)
- Judge & simulated user: EVAL_LLM_{MODEL,BASE_URL,API_KEY}, temperature=0.0, non-thinking extra_body
  auto-probed against the judge gateway (exact cbee656 payload when supported)
- Sandbox: Docker ("claw-eval-agent:latest") by default, or Apptainer (--sandbox-runtime apptainer)
"""

import argparse
import collections
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from openai import OpenAI

DEFAULT_STUDENT_SAMPLING = {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "repetition_penalty": 1.0,
    "chat_template_kwargs": {"enable_thinking": True},
}


def ensure_no_proxy(*urls: str) -> None:
    entries = [
        x.strip()
        for x in os.environ.get("NO_PROXY", os.environ.get("no_proxy", "")).split(",")
        if x.strip()
    ]
    for host in ("127.0.0.1", "localhost", *(urlparse(u).hostname for u in urls)):
        if host and host not in entries:
            entries.append(host)
    joined = ",".join(entries)
    os.environ["NO_PROXY"] = joined
    os.environ["no_proxy"] = joined


def normalize_v1_url(url: str) -> str:
    clean = url.rstrip("/")
    if clean.endswith("/v1"):
        return clean
    return clean + "/v1"


def probe_judge_extra_body(helper_url: str, model_id: str, api_key: str, mode: str) -> str:
    if mode in ("vllm", "none"):
        return mode

    # Always probe OpenAI chat completions because UserAgent uses OpenAI chat even when LLMJudge
    # talks to Gemini; native Google Gemini endpoints still accept OpenAI-compat /v1beta/openai.
    client = OpenAI(base_url=helper_url, api_key=api_key, timeout=60.0)
    extra = {
        "repetition_penalty": 1.0,
        "chat_template_kwargs": {"enable_thinking": False},
        "thinking": {"type": "disabled"},
    }
    try:
        client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=4,
            temperature=0.0,
            top_p=1.0,
            presence_penalty=0.0,
            extra_body=extra,
        )
        print(f"[judge-probe] {model_id} accepted non-thinking extra_body (exact Bench_Eval parity)", flush=True)
        return "vllm"
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in (400, 422):
            print(
                f"[judge-probe] HTTP {status} on vLLM extra_body; falling back to CLAW_JUDGE_EXTRA_BODY=none",
                flush=True,
            )
            client.chat.completions.create(
                model=model_id,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=4,
                temperature=0.0,
                top_p=1.0,
                presence_penalty=0.0,
            )
            return "none"
        raise


def task_requires_live_web(task_dir: Path) -> bool:
    raw = (task_dir / "task.yaml").read_text(encoding="utf-8", errors="ignore")
    markers = ("SERP_DEV_KEY", "web_search_serp", "serper.dev", "novada")
    return any(m in raw for m in markers)


def discover_tasks(claw_root: Path, args: argparse.Namespace) -> list[str]:
    tasks_dir = claw_root / "tasks"
    all_dirs = sorted(
        d for d in tasks_dir.iterdir()
        if d.is_dir() and (d / "task.yaml").exists()
    )
    all_names = {d.name for d in all_dirs}

    if args.task_list:
        requested = [
            line.strip()
            for line in Path(args.task_list).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if not requested:
            raise ValueError(f"--task-list file {args.task_list} contains zero task IDs")
        missing = [t for t in requested if t not in all_names]
        if missing:
            raise ValueError(f"Tasks in --task-list not found under {tasks_dir}: {missing[:10]}")
        if len(requested) != len(set(requested)):
            raise ValueError("Duplicate task IDs in --task-list")
        if args.smoke:
            return requested[:1]
        return requested

    if args.smoke:
        smoke_task = "T001zh_email_triage"
        if smoke_task not in all_names:
            smoke_task = all_dirs[0].name
        return [smoke_task]

    from claw_eval.models.task import TaskDefinition

    selected: list[str] = []
    has_serp = bool(os.environ.get("SERP_DEV_KEY"))
    for d in all_dirs:
        td = TaskDefinition.from_yaml(d / "task.yaml")
        tags = set(getattr(td, "tags", []) or [])
        if args.tag and args.tag not in tags:
            continue
        if args.task_mode == "offline_general":
            if "general" not in tags:
                continue
            if not has_serp and task_requires_live_web(d):
                continue
        elif args.task_mode == "general":
            if "general" not in tags:
                continue
        elif args.task_mode == "text":
            if "multimodal" in tags:
                continue
            if not has_serp and task_requires_live_web(d):
                continue
        elif args.task_mode == "all":
            if not has_serp and task_requires_live_web(d):
                continue
        selected.append(d.name)

    if not selected:
        raise ValueError(f"No Claw-Eval tasks matched task_mode={args.task_mode!r}, tag={args.tag!r}")
    return selected


def protocol_fingerprint(protocol: dict) -> dict:
    """Strip ephemeral runtime fields (port/concurrency/base_url) while enforcing full protocol parity."""
    fp = copy.deepcopy(protocol)
    fp.pop("concurrency", None)
    fp.pop("port_offset", None)
    fp.pop("student_base_url", None)
    return fp


def parse_trace_events(path: Path):
    start = end = grade = None
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "trace_start":
                start = event
            elif kind == "trace_end":
                end = event
            elif kind == "grading_result":
                grade = event
    return start, end, grade


def summarize_results(run_dir: Path, cohort: list[str], expected_trials: int, batch_exit_code: int) -> dict:
    from claw_eval.context_failure import task_with_context_failure

    if not cohort:
        raise ValueError("Cannot summarize an empty Claw-Eval cohort")

    cohort_set = set(cohort)
    trials: dict[str, dict[str, bool]] = collections.defaultdict(dict)
    context_failures = 0

    for path in sorted((run_dir / "traces").glob("*.jsonl")):
        start, end, grade = parse_trace_events(path)
        if not start or not end or start.get("trace_id") != end.get("trace_id"):
            continue
        task = start.get("task_id")
        if task not in cohort_set:
            continue
        if task_with_context_failure(start, end):
            passed = False
            context_failures += 1
        elif not end.get("failure_modes") and grade and isinstance(grade.get("passed"), bool):
            passed = grade["passed"]
        else:
            continue
        trials[task][start["trace_id"]] = passed

    missing = {
        task: len(trials.get(task, ()))
        for task in cohort
        if len(trials.get(task, ())) != expected_trials
    }
    count = len(cohort)
    complete = len(missing) == 0
    completed_rows = [list(trials[t].values()) for t in cohort if len(trials.get(t, ())) == expected_trials]
    pass_at_k = sum(any(row) for row in completed_rows)
    strict_pass_k = sum(all(row) for row in completed_rows)

    summary = {
        "tasks": count,
        "completed_tasks": len(completed_rows),
        "expected_trials_per_task": expected_trials,
        "trials": count * expected_trials,
        f"pass_at_{expected_trials}": pass_at_k if complete else None,
        f"strict_pass_{expected_trials}": strict_pass_k if complete else None,
        f"pass_at_{expected_trials}_rate": (pass_at_k / count) if complete else None,
        f"strict_pass_{expected_trials}_rate": (strict_pass_k / count) if complete else None,
        "partial_completed_pass_at_k": pass_at_k,
        "partial_completed_strict_pass_k": strict_pass_k,
        "pass_at_3_rate": (pass_at_k / count) if (complete and expected_trials == 3) else None,
        "strict_pass_3_rate": (strict_pass_k / count) if (complete and expected_trials == 3) else None,
        "context_limit_trials": context_failures,
        "missing_tasks_count": len(missing),
        "missing_tasks_sample": sorted(missing.items())[:20],
        "batch_exit_code": batch_exit_code,
        "complete": complete,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def resolve_server_context(student_url: str, served) -> int | None:
    served_max_len = getattr(served, "max_model_len", None)
    if served_max_len is not None:
        return int(served_max_len)
    root_url = student_url.removesuffix("/v1")
    for endpoint in ("/get_model_info", "/server_info"):
        try:
            resp = httpx.get(root_url + endpoint, timeout=10.0)
            if resp.status_code == 200:
                payload = resp.json()
                for key in ("context_length", "max_model_len", "max_total_num_tokens"):
                    if payload.get(key) is not None:
                        return int(payload[key])
        except Exception:
            pass
    return None


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run portable Claw-Eval benchmark aligned with group Bench_Eval")
    p.add_argument("--claw-root", required=True, type=Path, help="Path to patched claw-eval checkout")
    p.add_argument("--base-url", required=True, help="OpenAI-compatible student server URL (e.g. http://127.0.0.1:30482/v1)")
    p.add_argument("--model", required=True, help="Served student model name")
    p.add_argument("--model-path", default="", help="Optional checkpoint path recorded in protocol.json")
    p.add_argument("--qwen-argument-parser", default=os.environ.get("QWEN_ARGUMENT_PARSER", "legacy"))
    p.add_argument("--api-key", default=os.environ.get("CLAW_MODEL_API_KEY", "EMPTY"), help="Student server API key")
    p.add_argument("--run-dir", required=True, type=Path, help="Output directory")
    p.add_argument("--context-limit", type=int, default=122880, help="Serving context limit (group Bench_Eval = 122880)")
    p.add_argument("--require-reported-context", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--max-tokens", type=int, default=16384, help="Max output tokens per turn (group Bench_Eval = 16384)")
    p.add_argument("--trials", type=int, default=3, help="Trials per task (group Bench_Eval = 3; smoke defaults to 1)")
    p.add_argument("--smoke-trials", type=int, default=1, help="Trials per task when --smoke is set (use 3 for exact upstream smoke parity)")
    p.add_argument("--concurrency", type=int, default=16, help="Parallel task workers")
    p.add_argument("--port-offset", type=int, default=17000, help="Base port offset for mock services")
    p.add_argument("--reasoning-field", default=os.environ.get("CLAW_REASONING_FIELD", "reasoning_content"),
                   help="OpenAI reasoning field name (SGLang='reasoning_content', vLLM-0.30/OpenRouter='reasoning')")
    p.add_argument("--sandbox-runtime", choices=("docker", "apptainer"), default="docker")
    p.add_argument("--sandbox-image", default="claw-eval-agent:latest",
                   help="Docker image tag or path to Apptainer .sif image")
    p.add_argument("--apptainer-config", default=None, help="Optional apptainer.conf path")
    p.add_argument("--memory-limit", default="4g")
    p.add_argument("--cpu-limit", type=int, default=2)
    p.add_argument("--task-list", type=Path, default=None, help="Explicit frozen tasks.txt (one task_id per line)")
    p.add_argument("--task-mode", choices=("offline_general", "general", "text", "all"), default="offline_general",
                   help="Task cohort when --task-list is not provided")
    p.add_argument("--tag", default=None, help="Optional claw-eval tag filter (general, multi_turn, multimodal)")
    p.add_argument("--smoke", action="store_true", help="Run 1-task smoke test (first task in --task-list or T001zh_email_triage)")
    p.add_argument("--judge-extra-body", choices=("auto", "vllm", "none"),
                   default=os.environ.get("EVAL_JUDGE_EXTRA_BODY", "auto"))
    p.add_argument("--strict-complete", action="store_true",
                   help="Exit non-zero if any task has fewer than --trials valid trials")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    for env_key in ("EVAL_LLM_MODEL", "EVAL_LLM_BASE_URL", "EVAL_LLM_API_KEY"):
        if not os.environ.get(env_key):
            raise RuntimeError(f"Missing required judge environment variable: {env_key}")

    claw_root = args.claw_root.resolve()
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    traces_dir = run_dir / "traces"
    traces_dir.mkdir(exist_ok=True)

    student_url = normalize_v1_url(args.base_url)
    helper_url = normalize_v1_url(os.environ["EVAL_LLM_BASE_URL"])
    ensure_no_proxy(student_url, helper_url)

    student = OpenAI(base_url=student_url, api_key=args.api_key)
    served = next((m for m in student.models.list() if m.id == args.model), None)
    if served is None:
        raise RuntimeError(f"Model {args.model!r} not found at {student_url}")
    served_max_len = resolve_server_context(student_url, served)
    if served_max_len is None:
        if args.require_reported_context:
            raise RuntimeError(
                f"Server at {student_url} did not report max_model_len/context_length "
                f"(pass --no-require-reported-context only if verified)"
            )
    elif int(served_max_len) != args.context_limit:
        raise RuntimeError(
            f"Expected {args.model} with context={args.context_limit}, got max_model_len={served_max_len}"
        )

    judge_extra_mode = probe_judge_extra_body(
        helper_url=helper_url,
        model_id=os.environ["EVAL_LLM_MODEL"],
        api_key=os.environ["EVAL_LLM_API_KEY"],
        mode=args.judge_extra_body,
    )

    tasks = discover_tasks(claw_root, args)
    trials = args.smoke_trials if args.smoke else args.trials
    if not args.task_list and not args.smoke:
        print(
            f"[claw_eval] NOTE: Auto-selected {len(tasks)} task(s) via task_mode={args.task_mode!r}. "
            "For exact parity with group Bench_Eval's frozen 139-task leaderboard, supply --task-list /path/to/tasks.txt.",
            flush=True,
        )

    protocol = {
        "model": args.model,
        "checkpoint": args.model_path or getattr(served, "root", args.model),
        "qwen_argument_parser": args.qwen_argument_parser,
        "expected_context": args.context_limit,
        "reported_context": served_max_len,
        "max_tokens": args.max_tokens,
        "trials": trials,
        "reasoning_field": args.reasoning_field,
        "student_sampling": DEFAULT_STUDENT_SAMPLING,
        "judge_model": os.environ["EVAL_LLM_MODEL"],
        "judge_base_url": helper_url,
        "judge_extra_body_mode": judge_extra_mode,
        "sandbox_runtime": args.sandbox_runtime,
        "sandbox_image": args.sandbox_image,
        "tasks": tasks,
        "concurrency": args.concurrency,
        "port_offset": args.port_offset,
        "student_base_url": student_url,
    }
    proto_path = run_dir / "protocol.json"
    if proto_path.exists():
        existing = json.loads(proto_path.read_text(encoding="utf-8"))
        if protocol_fingerprint(existing) != protocol_fingerprint(protocol):
            raise ValueError(
                f"Run protocol differs from existing {proto_path} (checkpoint, judge, sampling, parser, "
                "sandbox, or task cohort changed). Use a fresh --run-dir to prevent mixing stale traces."
            )
    else:
        proto_path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")

    tasks_file = run_dir / "tasks.txt"
    tasks_file.write_text("\n".join(tasks) + "\n", encoding="utf-8")
    print(f"[claw_eval] Cohort: {len(tasks)} task(s) x {trials} trial(s), runtime={args.sandbox_runtime}", flush=True)

    helper = {
        "api_key": "${DS_API_KEY}",
        "base_url": "${DEEPSEEK_OPENAI_BASE_URL}",
        "model_id": "${EVAL_LLM_MODEL}",
    }
    params = dict(DEFAULT_STUDENT_SAMPLING, max_tokens=args.max_tokens)
    model_cfg = {
        "api_key": "${CLAW_MODEL_API_KEY}",
        "base_url": student_url,
        "model_id": args.model,
        "context_window": args.context_limit,
        "temperature": params.pop("temperature"),
        "extra_body": params,
        "input_modalities": ["text", "image"],
        "reasoning_field": args.reasoning_field,
    }
    sandbox_cfg = {
        "enabled": True,
        "runtime": args.sandbox_runtime,
        "image": args.sandbox_image,
        "memory_limit": args.memory_limit,
        "cpu_limit": args.cpu_limit,
    }
    if args.sandbox_runtime == "apptainer":
        sandbox_cfg["runtime_dir"] = str(run_dir / "sandboxes")
        if args.apptainer_config:
            sandbox_cfg["apptainer_config"] = str(Path(args.apptainer_config).resolve())

    # JSON is valid YAML and keeps credential placeholders unexpanded on disk.
    config = {
        "model": model_cfg,
        "judge": {**helper, "enabled": True, "temperature": 0.0},
        "user_agent_model": helper,
        "defaults": {"tasks_dir": str(claw_root / "tasks"), "trace_dir": str(traces_dir)},
        "media": {"strict_mode": True},
        "sandbox": sandbox_cfg,
    }
    cfg_path = run_dir / "config.yaml"
    cfg_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    # Prepend the Claw venv bin/ to PATH so spawned mock services (uvicorn, python, etc.)
    # resolve from the isolated Claw environment instead of the caller's SGLang environment.
    venv_bin = str(Path(sys.executable).resolve().parent)
    child_path = os.pathsep.join(p for p in (venv_bin, os.environ.get("PATH", "")) if p)
    env = dict(
        os.environ,
        PATH=child_path,
        CLAW_CONTEXT_LIMIT=str(args.context_limit),
        CLAW_JUDGE_EXTRA_BODY=judge_extra_mode,
        DS_API_KEY=os.environ["EVAL_LLM_API_KEY"],
        CLAW_MODEL_API_KEY=args.api_key,
        DEEPSEEK_OPENAI_BASE_URL=helper_url,
        APPTAINER_CACHEDIR=str(run_dir / "apptainer-cache"),
    )

    cmd = [
        sys.executable,
        "-c",
        "from claw_eval.cli import main; main()",
        "batch",
        "--tasks-dir", str(claw_root / "tasks"),
        "--task-list", str(tasks_file),
        "--config", str(cfg_path),
        "--sandbox",
        "--trials", str(trials),
        "--parallel", str(args.concurrency),
        "--port-base-offset", str(args.port_offset),
        "--continue", str(traces_dir),
    ]
    proc = subprocess.run(cmd, env=env, cwd=claw_root, check=False)

    os.environ["CLAW_CONTEXT_LIMIT"] = str(args.context_limit)
    summary = summarize_results(run_dir, tasks, trials, proc.returncode)
    if summary["complete"]:
        print(
            f"claw_eval COMPLETE: {summary['completed_tasks']}/{summary['tasks']} tasks "
            f"pass@{trials}={100.0 * summary[f'pass_at_{trials}_rate']:.2f}% "
            f"strict_pass^{trials}={100.0 * summary[f'strict_pass_{trials}_rate']:.2f}% "
            f"ctx_limit_trials={summary['context_limit_trials']}",
            flush=True,
        )
    else:
        print(
            f"claw_eval INCOMPLETE: completed={summary['completed_tasks']}/{summary['tasks']} "
            f"missing={summary['missing_tasks_count']} batch_rc={proc.returncode} "
            f"ctx_limit_trials={summary['context_limit_trials']} sample={summary['missing_tasks_sample'][:8]}",
            flush=True,
        )
    if args.strict_complete and not summary["complete"]:
        raise RuntimeError(
            f"Claw-Eval incomplete: {summary['missing_tasks_count']}/{summary['tasks']} tasks missing "
            f"{trials} valid trials (batch_rc={proc.returncode}). Re-run to resume."
        )


if __name__ == "__main__":
    main()
