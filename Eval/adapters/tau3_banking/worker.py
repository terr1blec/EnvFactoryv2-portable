"""Run the native tau2 v1.0.1 Banking evaluator with the HPC4 model settings."""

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
from lib.job import job, source, output as run_output
from lib.secrets import vllm_key

os.environ["TAU2_DATA_DIR"] = str(source() / "data")
from tau2.utils import utils as tau_utils
from lib.config import manifest
tau_utils.get_commit_hash = lambda: manifest()["tau2-bench"]["commit"]
from tau2.data_model.simulation import TextRunConfig
from tau2.domains.banking_knowledge.environment import get_tasks
from tau2.evaluator import evaluator_nl_assertions
from tau2.metrics.agent_metrics import compute_metrics
from tau2.runner.batch import run_domain


def ensure_no_proxy(*urls: str) -> None:
    entries = [x.strip() for x in os.environ.get("NO_PROXY", os.environ.get("no_proxy", "")).split(",") if x.strip()]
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


def save_metrics(results, output: Path) -> dict:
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


def check_results(results, config, smoke):
    task_ids = config.task_ids or [task.id for task in results.tasks]
    expected = {(task_id, trial) for task_id in task_ids for trial in range(config.num_trials)}
    completed = {(sim.task_id, sim.trial) for sim in results.simulations}
    if completed != expected or len(results.simulations) != len(expected) or any(
        sim.reward_info is None or sim.termination_reason.value in {"infrastructure_error", "unexpected_error"}
        for sim in results.simulations
    ):
        raise RuntimeError(f"Incomplete evaluation. Inspect {config.save_to}/results.json")
    if smoke:
        checks = {sim.task_id: sim.reward_info for sim in results.simulations}
        if not (
            checks["task_001"].db_check
            and checks["task_004"].action_checks
            and checks["task_102"].db_check
            and checks["task_102"].nl_assertions
        ):
            raise RuntimeError("Smoke run ended before all three native grading paths executed")


def main():
    j = job()
    args = argparse.Namespace(student_model=j["model"]["model"], output=run_output(), concurrency=j["concurrency"], smoke=j["smoke"])
    os.environ["HOSTED_VLLM_API_KEY"] = vllm_key()
    os.environ["HOSTED_VLLM_API_BASE"] = f"http://127.0.0.1:{j['port']}/v1"
    if args.concurrency < 1:
        raise ValueError("--concurrency must be >= 1")
    if version("tau2") != "1.0.1" or len(get_tasks()) != 97:
        raise RuntimeError("Expected tau2 v1.0.1 with its 97 individual banking tasks")
    student_url = os.environ["HOSTED_VLLM_API_BASE"]
    helper_url = os.environ["EVAL_LLM_BASE_URL"].rstrip("/").removesuffix("/v1") + "/v1"
    ensure_no_proxy(student_url, helper_url)
    configure_http_pool(args.concurrency)

    student = OpenAI(base_url=student_url, api_key=os.environ["HOSTED_VLLM_API_KEY"])
    served = next((m for m in student.models.list() if m.id == args.student_model), None)
    if served is None or served.max_model_len != 262144:
        raise RuntimeError(f"Expected {args.student_model} with a 262144-token context at {student_url}")

    # Use different provider credentials so native result files contain no API keys.
    os.environ["OPENAI_API_KEY"] = os.environ["EVAL_LLM_API_KEY"]
    helper_model = "openai/" + os.environ["EVAL_LLM_MODEL"]
    helper_args = {
        "api_base": helper_url,
        "temperature": 0.0,
        "top_p": 1.0,
        "presence_penalty": 0.0,
        "extra_body": {"repetition_penalty": 1.0, "chat_template_kwargs": {"enable_thinking": False}},
    }
    # The pinned grader reads these module defaults directly, even when llm_user is set.
    evaluator_nl_assertions.DEFAULT_LLM_NL_ASSERTIONS = helper_model
    evaluator_nl_assertions.DEFAULT_LLM_NL_ASSERTIONS_ARGS = copy.deepcopy(helper_args)

    output = args.output.resolve()
    student_sampling = dict(j["sampling"])
    extra = {k: student_sampling.pop(k) for k in ("top_k", "min_p", "repetition_penalty", "chat_template_kwargs")}
    config = TextRunConfig(
        domain="banking_knowledge",
        retrieval_config="bm25_grep",
        llm_agent="hosted_vllm/" + args.student_model,
        llm_args_agent={"api_base": student_url, **student_sampling, "extra_body": extra},
        llm_user=helper_model,
        llm_args_user=helper_args,
        task_ids=["task_001", "task_004", "task_102"] if args.smoke else None,
        num_trials=1 if args.smoke else j["benchmark"].get("num_trials", 5),
        max_steps=200,
        max_concurrency=args.concurrency,
        save_to=str(output),
        verbose_logs=args.smoke,
        auto_resume=True,
    )
    protocol = {
        "tau2": version("tau2"),
        "checkpoint": served.root,
        "context": served.max_model_len,
        "config": config.model_dump(mode="json"),
        "nl_judge": {"model": helper_model, "args": helper_args},
    }
    output.mkdir(parents=True, exist_ok=True)
    path = output / "protocol.json"
    if path.exists():
        if protocol_fingerprint(json.loads(path.read_text())) != protocol_fingerprint(protocol):
            raise ValueError(f"Run configuration differs from {path}")
    else:
        path.write_text(json.dumps(protocol, indent=2) + "\n")
    results = run_domain(config)
    check_results(results, config, args.smoke)
    summary = save_metrics(results, output)
    print(
        f"tau3-banking complete: tasks={summary['total_tasks']} "
        f"sims={summary['total_simulations']} avg_reward={summary['avg_reward']:.4f} "
        f"pass_hat_1={summary.get('pass_hat_1', 0.0):.4f}"
    )


if __name__ == "__main__":
    main()
