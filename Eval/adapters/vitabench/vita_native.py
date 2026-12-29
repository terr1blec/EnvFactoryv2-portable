"""Run the fixed VitaBench native interaction and scorer with per-task checkpoints."""
import json
import os
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep, time_ns

from lib.job import job, source, output
from lib.config import manifest
from lib.paths import P
from adapters.vitabench.hooks import install

install(source())
os.environ["VITA_MODEL_CONFIG_PATH"] = str(P.secrets / "vita_models.yaml")
import requests
from loguru import logger
from vita.config import models
from vita.data_model.simulation import Results, SimulationRun
from vita.metrics.agent_metrics import compute_metrics
from vita import run as native_run
from vita.run import get_info, load_tasks, run_task

native_run.get_commit_hash = lambda: manifest()["vitabench"]["commit"]
from vita.utils import evaluator_extracter

ROOT = output()
DOMAINS = ["delivery,instore,ota"]
LANGUAGE = "english"
JUDGE = os.environ["EVAL_LLM_MODEL"]
models[JUDGE] = dict(models.get(JUDGE, models.get("deepseek_v41_flash_1017_H100_64card", models["default"])), name=JUDGE)
models[JUDGE]["base_url"] = os.environ["EVAL_LLM_BASE_URL"].rstrip("/").removesuffix("/v1") + "/v1/chat/completions"
DEFAULT_SEED = 300
TRIAL_SEED = random.Random(DEFAULT_SEED).randint(0, 1000000)
SMOKE_TASK = "A0812003"
MAX_STEPS = 300
MAX_ERRORS = 10
REAL_POST = requests.post
WIRE = None
PLAN = job()["benchmark"]
SAMPLING = PLAN["student"]
judge_params = {key: val for key, val in PLAN["judge"].items() if key != "model"}

models[JUDGE].update(judge_params)
models[JUDGE]["headers"] = {"Authorization": "Bearer " + os.environ["EVAL_LLM_API_KEY"], "Content-Type":"application/json"}



def atomic_write(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(content + "\n")
    os.replace(f.name, path)


def write_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))


def post(url, *, json, headers, timeout):
    gateway = url == models[JUDGE]["base_url"]
    role = "deepseek" if gateway else "agent"
    if not gateway:
        json.update(SAMPLING)
    if gateway:
        assert json["model"] == JUDGE
        assert json["chat_template_kwargs"] == {"enable_thinking": False}
        assert json["thinking"] == {"type": "disabled"}
    json.pop("headers", None)
    if gateway:
        assert all(json.get(k) == v for k,v in judge_params.items())
    delays = (0, 2, 6) if gateway else (0,)
    for attempt, delay in enumerate(delays, start=1):
        if delay:
            sleep(delay)
        retry_available = attempt < len(delays)
        try:
            response = REAL_POST(url, json=json, headers=headers, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if retry_available:
                WIRE["deepseek_retries"][type(exc).__name__] += 1
                continue
            WIRE["transport_error_types"][type(exc).__name__] += 1
            raise
        except requests.RequestException as exc:
            WIRE["transport_error_types"][type(exc).__name__] += 1
            raise
        if gateway and retry_available and response.status_code in (429, 502, 503, 504):
            WIRE["deepseek_retries"][str(response.status_code)] += 1
            continue
        break
    WIRE["http"][f"{role}:{response.status_code}"] += 1
    evidence = ROOT / f"first-{role}-200.json"
    if response.ok and not evidence.exists():
        write_json(evidence, {"status":response.status_code,"model":json["model"],"request_params":{k:json.get(k) for k in [*SAMPLING]},"job":os.environ.get("SLURM_JOB_ID"),"port_or_gateway":url,"at":time_ns()})
    if gateway and response.ok:
        data = response.json()
        message = data.get("choices", [{}])[0].get("message", {})
        details = data.get("usage", {}).get("completion_tokens_details") or {}
        if details.get("reasoning_tokens") == 0 and not (message.get("reasoning") or message.get("reasoning_content")):
            WIRE["deepseek_zero_reasoning"] += 1
    return response


def setup_logger(key):
    secrets = (key, models[JUDGE]["headers"]["Authorization"].split()[-1])

    def sink(message):
        value = str(message)
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        print(value, end="", flush=True)

    logger.remove()
    logger.add(sink, level="WARNING", diagnose=False)


def agent_config(model, port, rank):
    sampling = ("temperature", "top_p", "top_k", "min_p", "presence_penalty", "repetition_penalty", "max_tokens")
    key = (P.secrets / "vllm_api_key").read_text().strip()
    setup_logger(key)
    return {
        **{k: SAMPLING[k] for k in sampling},
        "name": model, "base_url": f"http://127.0.0.1:{port}/v1/chat/completions",
        "max_input_tokens": 57344, "chat_template_kwargs": {"enable_thinking": True},
        "headers": {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                    "X-data-parallel-rank": str(rank)},
    }


def native_options(model, domain):
    return {
        "domain": domain,
        "agent": "llm_agent", "llm_agent": model, "llm_args_agent": models[model],
        "user": "user_simulator", "llm_user": JUDGE, "llm_args_user": models[JUDGE],
        "max_steps": MAX_STEPS, "max_errors": MAX_ERRORS, "language": LANGUAGE,
    }


def run_one(root, model, domain, task, port, rank):
    global WIRE
    path = root / "tasks" / f"{task.id}.json"
    models[model] = agent_config(model, port, rank)
    WIRE = {"http": Counter(), "transport_error_types": Counter(),
            "deepseek_retries": Counter(), "deepseek_zero_reasoning": 0}
    requests.post = post
    try:
        print(f"start {task.id} port={port} rank={rank}", flush=True)
        simulation = run_task(
            task=task, **native_options(model, domain), evaluation_type="trajectory",
            enable_think=True, seed=TRIAL_SEED, max_retries=3, llm_evaluator=JUDGE,
            llm_args_evaluator=models[JUDGE],
        )
        simulation.trial = 0
        reward = simulation.reward_info
        windows = reward.window_evaluations or []
        parsed = sum(bool(evaluator_extracter(w["assistant_message_content"])) for w in windows)
        roles = Counter(message.role for message in simulation.messages)
        receipt = {
            "status": "completed", "num_trials": 1, "context": 65536, "output": 8192,
            "judge_and_user": JUDGE, "port": port, "rank": rank, "wire": WIRE,
            "messages_by_role": roles, "reward": reward.reward, "windows": len(windows),
            "parsed_windows": parsed, "termination_reason": simulation.termination_reason.value,
        }
        ds_calls = WIRE["http"]["deepseek:200"]
        if (ds_calls != WIRE["deepseek_zero_reasoning"] or
                parsed != len(windows) or
                any(not status.endswith(":200") and not status.endswith(":400")
                    for status in WIRE["http"])):
            receipt["status"] = "needs_review"
        if windows and not roles.get("assistant"):
            receipt["status"] = "needs_review"
        result = {"receipt": receipt, "simulation": simulation.model_dump(mode="json")}
        dest = path if receipt["status"] == "completed" else root / "attempts" / f"{task.id}-{time_ns()}.json"
        write_json(dest, result)
    except Exception as exc:
        message = str(exc)
        for config in (models[model], models[JUDGE]):
            message = message.replace(config["headers"]["Authorization"].split()[-1], "[redacted]")
        receipt = {"status":"error", "error_type":type(exc).__name__, "reason":message[:1000], "wire":WIRE}
        write_json(root / "attempts" / f"{task.id}-{time_ns()}.json", {"receipt":receipt})
    finally:
        requests.post = REAL_POST
    print(f"finish {task.id} {receipt['status']} reward={receipt.get('reward')} windows={receipt.get('windows')}", flush=True)
    return receipt


def summarize(root, model, tasksets, port):
    models[model] = agent_config(model, port, 0)
    totals = Counter()
    domains = {}
    for domain, tasks in tasksets.items():
        path = root / ("cross_domain" if "," in domain else domain)
        simulations = []
        disposition = Counter()
        for task in tasks:
            f = root / "tasks" / f"{task.id}.json"
            if not f.exists():
                disposition["failed_or_missing"] += 1
                continue
            saved = json.loads(f.read_text())
            sim = SimulationRun.model_validate(saved["simulation"])
            simulations.append(sim)
            disposition["completed"] += 1
            disposition["rubric_scored" if sim.reward_info.window_evaluations else "native_terminal_score"] += 1
            disposition["passed" if sim.reward_info.reward == 1 else "benchmark_failed"] += 1
        disposition["expected"] = len(tasks)
        totals.update(disposition)
        output = {"counts": dict(disposition)}
        if simulations:
            info = get_info(**native_options(model, domain), num_trials=1, seed=DEFAULT_SEED)
            results = Results(info=info, tasks=tasks, simulations=simulations)
            atomic_write(path / "native-result.json", results.model_dump_json(indent=2))
            output["native_metrics"] = compute_metrics(results).model_dump(mode="json")
        domains[domain] = output
    result = {
        "model":model, "counts":dict(totals), "domains":domains, "num_trials":1,
        "judge_and_user":JUDGE, "thinking":False, "runner_seed":DEFAULT_SEED, "trial_seed":TRIAL_SEED,
        "runtime_context":65536, "max_tokens":8192,
        "full_cohort_score": totals["passed"] / totals["expected"] if totals["expected"] == totals["completed"] else None,
    }
    write_json(root / "summary.json", result)
    return result


def main():
    j = job()
    model = j["model"]["model"]
    port = j["port"]
    root = ROOT
    os.environ["VITA_MODEL"] = model
    if j["smoke"]:
        task, = [t for t in load_tasks(DOMAINS[0], LANGUAGE) if t.id == SMOKE_TASK]
        path = root / "tasks" / f"{SMOKE_TASK}.json"
        receipt = (json.loads(path.read_text())["receipt"] if path.exists()
                   else run_one(root, model, DOMAINS[0], task, port, 0))
        roles = receipt.get("messages_by_role", {})
        accepted = (
            receipt["status"] == "completed" and receipt.get("parsed_windows", 0) > 0 and
            roles.get("user", 0) > 0 and roles.get("assistant", 0) > 0 and roles.get("tool", 0) > 0
            and receipt["wire"]["deepseek_zero_reasoning"] >= receipt["windows"] + 1
        )
        write_json(root / "smoke.json", {"task_id":SMOKE_TASK, "accepted":accepted, **receipt})
        if not accepted:
            raise SystemExit("Native A0812003 interaction and rubric assessment did not pass acceptance")
        return
    tasksets = {domain: load_tasks(domain, LANGUAGE) for domain in DOMAINS}
    tasks = [(domain, task) for domain, entries in tasksets.items() for task in entries]
    assert len({t.id for _, t in tasks}) == len(tasks) == 100
    assert all(len(entries) == 100 for entries in tasksets.values())
    expected = set(PLAN["task_ids"])
    assert {task.id for _,task in tasks} == expected
    pending = [(index, domain, task) for index, (domain, task) in enumerate(tasks)
               if not (root / "tasks" / f"{task.id}.json").exists()]
    print(f"{model}: {100-len(pending)} checkpoints, {len(pending)} pending", flush=True)
    if pending:
        slots = [(port, rank) for rank in range(len(j["chips"]))]
        with ProcessPoolExecutor(max_workers=j["concurrency"]) as executor:
            active = [executor.submit(run_one, root, model, domain, task, *slots[index % len(slots)])
                      for index, domain, task in pending]
            for future in as_completed(active):
                future.result()
    report = summarize(root, model, tasksets, port)
    print(json.dumps(report["counts"]), flush=True)
    if report["full_cohort_score"] is None:
        raise SystemExit("VitaBench has tasks to resume. See attempts and summary.json.")


if __name__ == "__main__":
    main()
