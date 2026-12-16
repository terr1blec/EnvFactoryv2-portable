#!/usr/bin/env python3
"""Portable native tau2 v1.0.1 Banking (tau3_banking) evaluator.

Aligned with group Bench_Eval (cyborvirtue/bench-eval commit cbee656):
- Domain: banking_knowledge (97 tasks), retrieval_config="bm25_grep"
- Student sampling: temp=1.0, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=1.5,
  repetition_penalty=1.0, chat_template_kwargs={"enable_thinking": True}
- Helper (user simulator + NL assertion grader): EVAL_LLM_{MODEL,BASE_URL,API_KEY},
  temp=0.0, top_p=1.0, presence_penalty=0.0, non-thinking extra_body when accepted
- Default full protocol: num_trials=5, max_steps=200, context=262144, auto_resume=True
- Smoke protocol (--smoke): task_001, task_004, task_102 (1 trial), verifies all 3 grading paths
"""

import argparse
import copy
import json
import os
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlparse

import httpx
import litellm
from openai import OpenAI

PINNED_TAU2_COMMIT = "fc0055dc4e0a316c3f83133267fbd6faaa770992"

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


def configure_http_pool(concurrency: int) -> None:
    limits = httpx.Limits(
        max_keepalive_connections=max(8, concurrency + 2),
        max_connections=max(16, concurrency * 2 + 4),
    )
    timeout = httpx.Timeout(None, connect=30.0)
    old_sync = getattr(litellm, "client_session", None)
    if isinstance(old_sync, httpx.Client):
        old_sync.close()
    litellm.client_session = httpx.Client(limits=limits, timeout=timeout)
    litellm.aclient_session = httpx.AsyncClient(limits=limits, timeout=timeout)


def normalize_v1_url(url: str) -> str:
    clean = url.rstrip("/")
    if clean.endswith("/v1"):
        return clean
    return clean + "/v1"


def resolve_helper_args(helper_url: str, helper_model_id: str, api_key: str, mode: str) -> tuple[dict, str]:
    base_args: dict = {
        "api_base": helper_url,
        "temperature": 0.0,
        "top_p": 1.0,
        "presence_penalty": 0.0,
    }
    vllm_extra = {
        "repetition_penalty": 1.0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if mode == "none":
        return base_args, "none"
    if mode == "vllm":
        return {**base_args, "extra_body": vllm_extra}, "vllm"

    # mode == "auto": probe 1-token judge call with group non-thinking extra_body;
    # fall back cleanly if a strict OpenAI/OpenRouter/Gemini gateway rejects extra_body fields.
    client = OpenAI(base_url=helper_url, api_key=api_key, timeout=60.0)
    try:
        client.chat.completions.create(
            model=helper_model_id,
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=4,
            temperature=0.0,
            top_p=1.0,
            presence_penalty=0.0,
            extra_body=vllm_extra,
        )
        print(f"[judge-probe] {helper_model_id} accepted non-thinking extra_body (exact Bench_Eval parity)", flush=True)
        return {**base_args, "extra_body": vllm_extra}, "vllm"
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in (400, 422):
            print(
                f"[judge-probe] HTTP {status} on vLLM extra_body; retrying standard OpenAI params without extra_body",
                flush=True,
            )
            client.chat.completions.create(
                model=helper_model_id,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=4,
                temperature=0.0,
                top_p=1.0,
                presence_penalty=0.0,
            )
            return base_args, "none"
        raise


def protocol_fingerprint(protocol: dict) -> dict:
    """Strip ephemeral runtime fields so resume works across port or concurrency changes."""
    fp = copy.deepcopy(protocol)
    cfg = fp.get("config")
    if isinstance(cfg, dict):
        cfg.pop("max_concurrency", None)
        cfg.pop("save_to", None)
        agent_args = cfg.get("llm_args_agent")
        if isinstance(agent_args, dict):
            agent_args.pop("api_base", None)
    return fp


def save_metrics(results, output: Path, compute_metrics) -> dict:
    metrics = compute_metrics(results)
    summary = metrics.as_dict()
    summary["terminations"] = {
        "user_stop": metrics.termination_user_stop,
        "agent_stop": metrics.termination_agent_stop,
        "max_steps": metrics.termination_max_steps,
        "error": metrics.termination_error,
        "infrastructure_error": metrics.termination_infrastructure_error,
    }
    (output / "metrics.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def check_results(results, config, smoke: bool) -> None:
    task_ids = config.task_ids or [task.id for task in results.tasks]
    expected = {(task_id, trial) for task_id in task_ids for trial in range(config.num_trials)}
    completed = {(sim.task_id, sim.trial) for sim in results.simulations}
    bad_sims = [
        (sim.task_id, sim.trial, getattr(sim.termination_reason, "value", str(sim.termination_reason)))
        for sim in results.simulations
        if sim.reward_info is None
        or getattr(sim.termination_reason, "value", "") in {"infrastructure_error", "unexpected_error"}
    ]
    if completed != expected or len(results.simulations) != len(expected) or bad_sims:
        raise RuntimeError(
            f"Incomplete evaluation: completed={len(completed)}/{len(expected)}, "
            f"total_sims={len(results.simulations)}, bad_sims={bad_sims[:5]}. "
            f"Inspect {config.save_to}/results.json"
        )
    if smoke:
        checks = {sim.task_id: sim.reward_info for sim in results.simulations}
        if not (
            checks["task_001"].db_check
            and checks["task_004"].action_checks
            and checks["task_102"].db_check
            and checks["task_102"].nl_assertions
        ):
            raise RuntimeError("Smoke run ended before all three native grading paths executed")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run native tau2 v1.0.1 banking_knowledge evaluation")
    p.add_argument("--tau2-root", required=True, type=Path, help="Path to pinned tau2-bench v1.0.1 checkout")
    p.add_argument("--base-url", required=True, help="OpenAI-compatible student server URL (e.g. http://127.0.0.1:30481/v1)")
    p.add_argument("--model", required=True, help="Served student model name")
    p.add_argument("--api-key", default=os.environ.get("HOSTED_VLLM_API_KEY", "EMPTY"), help="Student server API key")
    p.add_argument("--run-dir", required=True, type=Path, help="Output directory for protocol.json, results.json, metrics.json")
    p.add_argument("--concurrency", type=int, default=16, help="Max concurrent tau2 simulations")
    p.add_argument("--num-trials", type=int, default=5, help="Trials per task (default 5; smoke forces 1)")
    p.add_argument("--max-steps", type=int, default=200, help="Max steps per simulation")
    p.add_argument("--context-limit", type=int, default=262144, help="Expected model context length")
    p.add_argument(
        "--require-reported-context",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Require the OpenAI/SGLang server to explicitly report max_model_len matching --context-limit",
    )
    p.add_argument("--smoke", action="store_true", help="Run 3-task smoke test verifying db_check/action_checks/nl_assertions")
    p.add_argument(
        "--judge-extra-body",
        choices=("auto", "vllm", "none"),
        default=os.environ.get("EVAL_JUDGE_EXTRA_BODY", "auto"),
        help="Whether to pass vLLM/DeepSeek non-thinking extra_body to EVAL_LLM judge",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if args.concurrency < 1:
        raise ValueError("--concurrency must be >= 1")
    for env_key in ("EVAL_LLM_MODEL", "EVAL_LLM_BASE_URL", "EVAL_LLM_API_KEY"):
        if not os.environ.get(env_key):
            raise RuntimeError(f"Missing required judge environment variable: {env_key}")

    tau2_root = args.tau2_root.resolve()
    data_dir = tau2_root / "data"
    if not data_dir.is_dir():
        raise RuntimeError(f"Missing tau2 data dir: {data_dir}")

    os.environ["TAU2_DATA_DIR"] = str(data_dir)
    from tau2.utils import utils as tau_utils
    tau_utils.get_commit_hash = lambda: PINNED_TAU2_COMMIT
    from tau2.data_model.simulation import TextRunConfig
    from tau2.domains.banking_knowledge.environment import get_tasks
    from tau2.evaluator import evaluator_nl_assertions
    from tau2.metrics.agent_metrics import compute_metrics
    from tau2.runner.batch import run_domain

    if version("tau2") != "1.0.1" or len(get_tasks()) != 97:
        raise RuntimeError(
            f"Expected tau2 v1.0.1 with 97 banking_knowledge tasks, got tau2={version('tau2')}, tasks={len(get_tasks())}"
        )

    student_url = normalize_v1_url(args.base_url)
    helper_url = normalize_v1_url(os.environ["EVAL_LLM_BASE_URL"])
    os.environ["HOSTED_VLLM_API_KEY"] = args.api_key
    os.environ["HOSTED_VLLM_API_BASE"] = student_url
    ensure_no_proxy(student_url, helper_url)
    configure_http_pool(args.concurrency)

    student = OpenAI(base_url=student_url, api_key=args.api_key)
    served = next((m for m in student.models.list() if m.id == args.model), None)
    if served is None:
        raise RuntimeError(f"Model {args.model!r} not found at {student_url}")
    served_max_len = getattr(served, "max_model_len", None)
    if served_max_len is None:
        # SGLang also exposes context length on /get_model_info or /server_info
        root_url = student_url.removesuffix("/v1")
        for endpoint in ("/get_model_info", "/server_info"):
            try:
                resp = httpx.get(root_url + endpoint, timeout=10.0)
                if resp.status_code == 200:
                    payload = resp.json()
                    for key in ("context_length", "max_model_len", "max_total_num_tokens"):
                        if payload.get(key) is not None:
                            served_max_len = int(payload[key])
                            break
                if served_max_len is not None:
                    break
            except Exception:
                pass
    if served_max_len is None:
        if args.require_reported_context:
            raise RuntimeError(
                f"Server at {student_url} did not report max_model_len/context_length "
                f"(pass --no-require-reported-context only if you verified context={args.context_limit})"
            )
    elif int(served_max_len) != args.context_limit:
        raise RuntimeError(
            f"Expected {args.model} with context={args.context_limit}, got max_model_len={served_max_len}"
        )

    # Use distinct provider credentials so native result files never embed raw API keys.
    os.environ["OPENAI_API_KEY"] = os.environ["EVAL_LLM_API_KEY"]
    helper_model_id = os.environ["EVAL_LLM_MODEL"]
    helper_model = "openai/" + helper_model_id
    helper_args, resolved_extra_mode = resolve_helper_args(
        helper_url=helper_url,
        helper_model_id=helper_model_id,
        api_key=os.environ["EVAL_LLM_API_KEY"],
        mode=args.judge_extra_body,
    )
    evaluator_nl_assertions.DEFAULT_LLM_NL_ASSERTIONS = helper_model
    evaluator_nl_assertions.DEFAULT_LLM_NL_ASSERTIONS_ARGS = copy.deepcopy(helper_args)

    output = args.run_dir.resolve()
    student_sampling = copy.deepcopy(DEFAULT_STUDENT_SAMPLING)
    extra = {k: student_sampling.pop(k) for k in ("top_k", "min_p", "repetition_penalty", "chat_template_kwargs")}
    config = TextRunConfig(
        domain="banking_knowledge",
        retrieval_config="bm25_grep",
        llm_agent="hosted_vllm/" + args.model,
        llm_args_agent={"api_base": student_url, **student_sampling, "extra_body": extra},
        llm_user=helper_model,
        llm_args_user=helper_args,
        task_ids=["task_001", "task_004", "task_102"] if args.smoke else None,
        num_trials=1 if args.smoke else args.num_trials,
        max_steps=args.max_steps,
        max_concurrency=args.concurrency,
        save_to=str(output),
        verbose_logs=args.smoke,
        auto_resume=True,
    )
    protocol = {
        "tau2": version("tau2"),
        "tau2_commit": PINNED_TAU2_COMMIT,
        "checkpoint": getattr(served, "root", args.model),
        "expected_context": args.context_limit,
        "reported_context": int(served_max_len) if served_max_len is not None else None,
        "judge_extra_body_mode": resolved_extra_mode,
        "config": config.model_dump(mode="json"),
        "nl_judge": {"model": helper_model, "args": helper_args},
    }
    output.mkdir(parents=True, exist_ok=True)
    proto_path = output / "protocol.json"
    if proto_path.exists():
        if protocol_fingerprint(json.loads(proto_path.read_text())) != protocol_fingerprint(protocol):
            raise ValueError(f"Run configuration differs from existing {proto_path}; use a fresh --run-dir")
    else:
        proto_path.write_text(json.dumps(protocol, indent=2) + "\n")

    results = run_domain(config)
    check_results(results, config, args.smoke)
    summary = save_metrics(results, output, compute_metrics)

    pass_hats = " ".join(
        f"pass^{k}={summary[f'pass_hat_{k}']:.4f}"
        for k in range(1, config.num_trials + 1)
        if f"pass_hat_{k}" in summary
    )
    print(
        f"tau3_banking complete: tasks={summary['total_tasks']} "
        f"sims={summary['total_simulations']} avg_reward={summary['avg_reward']:.4f} {pass_hats}",
        flush=True,
    )


if __name__ == "__main__":
    main()
