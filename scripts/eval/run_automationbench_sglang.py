#!/usr/bin/env python3
"""Run the pinned official evaluator, one isolated subprocess and receipt per task.

Restart with the same configuration to retry only missing or invalid receipts.
The aggregate uses the latest attempt per task, never sums retries, and leaves
pass rates null until their selection is complete. Partial credit is the mean
official score among verified tasks. HTTP counts include failed requests.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import fcntl
import hashlib
import importlib.metadata
import itertools
import json
import math
import os
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from unittest.mock import patch

PIN = "4a8e1061254004d9dac807054eed33fad7d1ff14"
DOMAINS = "sales,marketing,operations,support,finance,hr"
SCRIPT = Path(__file__).resolve()


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--automationbench-root", default=os.getenv("AUTOMATIONBENCH_ROOT",
                   "/data/user/wangzilin/Projects/AutomationBench"))
    p.add_argument("--eval-python", default=os.getenv("TOOLAGENT_EVAL_PYTHON"))
    p.add_argument("--base-url", default="http://127.0.0.1:30100/v1")
    for name in ("model", "model-path", "run-dir"):
        p.add_argument("--" + name)
    p.add_argument("--domains", default=DOMAINS)
    p.add_argument("--toolset", choices=["limited_zapier", "zapier", "api"], default="limited_zapier")
    for name, default in (("max-tasks", 0), ("max-steps", 50), ("context-limit", 262144),
                          ("max-tokens", 65536), ("temperature", 1.0), ("top-p", 0.95),
                          ("top-k", 20), ("min-p", 0.0), ("presence-penalty", 1.5),
                          ("repetition-penalty", 1.0), ("concurrency", 8), ("task-timeout", 1800)):
        p.add_argument("--" + name, type=type(default), default=default)
    p.add_argument("--enable-thinking", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--qwen-argument-parser", choices=["schema-v1", "schema-v2"], default=argparse.SUPPRESS,
                   help="Record the patched server decoder; omitted for legacy manifests")
    p.add_argument("--decode-audit", action="store_true", default=argparse.SUPPRESS,
                   help="Match private server byte counts to HTTP usage on a new diagnostic run")
    p.add_argument("--api-key", default=os.getenv("AB_MODEL_API_KEY", "EMPTY"))
    modes = p.add_mutually_exclusive_group()
    for mode in ("verify-only", "prepare-only", "probe-server"):
        modes.add_argument("--" + mode, action="store_true")
    modes.add_argument("--run-single-task", metavar="INDEX", type=int, help=argparse.SUPPRESS)
    p.add_argument("--attempt", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if a.probe_server and not a.model:
        p.error("--probe-server requires --model")
    if not a.probe_server and not a.run_dir:
        p.error("specify --run-dir")
    if not (a.verify_only or a.probe_server) and not (a.model and a.model_path):
        p.error("specify --model and --model-path")
    a.automationbench_root = str(Path(a.automationbench_root).resolve())
    # Do not resolve the venv interpreter symlink.
    a.eval_python = os.path.abspath(a.eval_python or f"{a.automationbench_root}/.venv/bin/python")
    if a.run_dir:
        a.run_dir = str(Path(a.run_dir).resolve())
    a.base_url = a.base_url.rstrip("/")
    a.domains = [d.strip() for d in a.domains.split(",")]
    if (not a.base_url.endswith("/v1") or len(set(a.domains)) != len(a.domains)
            or not set(a.domains) <= set((DOMAINS + ",simple").split(","))
            or a.max_tasks < 0 or a.context_limit <= 256
            or min(a.concurrency, a.task_timeout, a.max_tokens, a.max_steps) < 1):
        p.error("invalid endpoint, domains or evaluation limits")
    if a.run_dir and Path(a.run_dir).is_relative_to(a.automationbench_root):
        p.error("run directory must be outside the official checkout")
    return a


def sampling(a):
    keys = "max_tokens temperature top_p top_k min_p presence_penalty repetition_penalty".split()
    return {**{k: getattr(a, k) for k in keys},
            "chat_template_kwargs": {"enable_thinking": a.enable_thinking}}


def protocol(a):
    omit = {"api_key", "prepare_only", "verify_only", "probe_server", "run_single_task", "attempt"}
    return {**{k: v for k, v in vars(a).items() if k not in omit}, "revision": PIN,
            **({"qwen_history": "json-literals-v1"} if getattr(a, "qwen_argument_parser", None) == "schema-v2" else {}),
            "verifiers": "0.2.1", "extra_body": sampling(a), "api": "chat_completions",
            "api_key_var": "AB_MODEL_API_KEY", "strict_assertions": True, "schema_version": 1}


def select_tasks(catalog, limit):
    groups = [[{"domain": domain, "name": name} for name in names]
              for domain, names in catalog.items()]
    if not all(groups) or any(len(set(names)) != len(names) for names in catalog.values()):
        raise ValueError("empty domain or ambiguous task names")
    if not limit:
        return list(itertools.chain.from_iterable(groups))
    return list(itertools.islice((t for row in itertools.zip_longest(*groups) for t in row if t), limit))


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_bytes())


def manifest(a):
    root = a.automationbench_root
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()
    if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("expected a clean AutomationBench checkout at " + PIN)
    # Only the worker interpreter imports the official dataset and its dependencies.
    code = """
import sys, json, importlib.metadata
if importlib.metadata.version('verifiers') != '0.2.1':
    raise ValueError('expected verifiers==0.2.1')
sys.path.insert(0, sys.argv[1])
from automationbench.domains import get_domain_dataset
def name(info):
    return (json.loads(info) if isinstance(info, str) else info)['task_name']
print(json.dumps({d: [name(r['info']) for r in get_domain_dataset(d)] for d in sys.argv[2:]}))
"""
    result = subprocess.check_output([a.eval_python, "-I", "-B", "-c", code, root, *a.domains],
                                     cwd=a.run_dir, text=True)
    return {"protocol": protocol(a), "tasks": select_tasks(json.loads(result.splitlines()[-1]), a.max_tasks)}


def wire_size(messages):
    # UTF-8 bytes bound byte-level BPE tokens. Reserve extra space for template framing.
    return sum(len(json.dumps(m, ensure_ascii=False).encode()) + 32 for m in messages)


def http_hook(attempt, limit, base_url, *, decode_audit=False):
    import httpx
    base = httpx.URL(base_url)
    chat_path = base.path.rstrip("/") + "/chat/completions"
    tokenize_url = base.copy_with(path=base.path.rstrip("/").removesuffix("/v1") + "/tokenize")
    original = httpx.AsyncClient.send
    previous, used, schemas = [], None, None
    seen = set()

    async def send(client, request, **kwargs):
        nonlocal previous, used, schemas
        url = request.url
        if (url.scheme, url.host, url.port, url.path.rstrip("/")) != (base.scheme, base.host, base.port, chat_path):
            return await original(client, request, **kwargs)
        started = time.time()
        body = json.loads(await request.aread())
        msgs, tools = body["messages"], body.get("tools", [])
        budget = body["max_tokens"]
        event = dict(path=chat_path, started_at=started, status_code=None, prompt_tokens=None, completion_tokens=None,
                     finish_reason=None, tool_calls=0, has_reasoning_content=False, reasoning_chars=0,
                     seen_identical_tool_calls=False, request_history_reasoning_msgs=sum(
                         m["role"] == "assistant" and bool(m.get("reasoning_content")) for m in msgs))
        try:
            estimate = wire_size(msgs) + wire_size(tools)
            if used is not None and schemas == tools and msgs[:len(previous)] == previous:
                # Previous usage includes the generated assistant reply; bound all new tool data.
                delta = msgs[len(previous):]
                estimate = min(estimate, used + wire_size(delta))
            effective_limit = limit
            if estimate + budget + 256 > limit:
                fields = ("model", "messages", "tools", "tool_choice", "chat_template_kwargs")
                # Ask SGLang to apply the actual chat template before reducing the cap.
                # Older proxies may not expose /tokenize; retain the byte estimate there.
                with contextlib.suppress(httpx.HTTPError, ValueError, KeyError):
                    tokenized = await client.post(tokenize_url,
                        json={k: body[k] for k in fields if k in body},
                        headers={k: v for k, v in request.headers.items() if k == "authorization"})
                    tokenized.raise_for_status()
                    info = tokenized.json()
                    if type(info["count"]) is int and info["count"] > 0:
                        estimate = info["count"]
                        server_limit = info.get("max_model_len")
                        if type(server_limit) is int and server_limit > 0:
                            effective_limit = min(limit, server_limit)
            available = effective_limit - estimate - 256
            if available < 1:
                raise ValueError("context budget exhausted; refusing an oversized request")
            event["max_tokens"] = min(budget, available)
            if available < budget:
                body["max_tokens"] = available
                headers = request.headers.copy()
                headers.pop("content-length", None)
                request = httpx.Request(request.method, request.url, headers=headers, json=body,
                                        extensions=request.extensions)
            response = await original(client, request, **kwargs)
            event["status_code"] = response.status_code
            if response.is_success:
                payload = json.loads(await response.aread())
                if decode_audit and isinstance(payload.get("id"), str):
                    event["decode_sha256"] = hashlib.sha256(payload["id"].encode()).hexdigest()
                choice = payload["choices"][0]
                msg, usage = choice["message"], payload.get("usage") or {}
                calls = msg.get("tool_calls") or []
                reasoning = msg.get("reasoning_content") or ""
                event.update(prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                             finish_reason=choice.get("finish_reason"), tool_calls=len(calls),
                             has_reasoning_content=bool(reasoning), reasoning_chars=len(reasoning))
                for call in calls:
                    fn = call["function"].copy()
                    with contextlib.suppress(TypeError, ValueError):
                        fn["arguments"] = json.loads(fn["arguments"])
                    key = json.dumps(fn, sort_keys=True)
                    event["seen_identical_tool_calls"] |= key in seen
                    seen.add(key)
                if all(isinstance(usage.get(k), int) for k in ("prompt_tokens", "completion_tokens")):
                    previous, schemas = msgs, tools
                    used = usage["prompt_tokens"] + usage["completion_tokens"]
            return response
        except Exception as exc:
            event["error"] = type(exc).__name__
            raise
        finally:
            event["elapsed_seconds"] = time.time() - started
            with (attempt / "model-http.jsonl").open("a") as f:
                print(json.dumps(event), file=f)
    return patch.object(httpx.AsyncClient, "send", send)


def worker(a, receipt):
    p = argparse.Namespace(**receipt["protocol"])
    task = receipt["tasks"][a.run_single_task]
    attempt = Path(a.attempt).resolve()
    if not attempt.is_relative_to(p.run_dir):
        raise ValueError("attempt outside the run directory")
    os.chdir(attempt)
    proxy = ",".join(filter(None, [os.getenv("NO_PROXY"), os.getenv("no_proxy"), "127.0.0.1,localhost"]))
    os.environ.update(OPENAI_API_KEY="", AB_MODEL_API_KEY=a.api_key, AUTOMATIONBENCH_STRICT_ASSERTIONS="1",
                      NO_PROXY=proxy, no_proxy=proxy)
    sys.dont_write_bytecode = True
    if importlib.metadata.version("verifiers") != p.verifiers:
        raise RuntimeError("expected verifiers==0.2.1")
    sys.path.insert(0, p.automationbench_root)
    from automationbench.tools import ALL_TOOLS
    from automationbench.tools.zapier.slack.users import slack_find_user_by_id
    if not any(t.__name__ == slack_find_user_by_id.__name__ for t in ALL_TOOLS):
        ALL_TOOLS.append(slack_find_user_by_id)
    sys.argv = ["automationbench.scripts.eval", "--model", p.model, "--base-url", p.base_url,
                "--api", p.api, "--api-key-var", p.api_key_var, "--toolset", p.toolset,
                "--domains", task["domain"], "--tasks", task["name"], "--num-examples", "1",
                "--max-steps", str(p.max_steps), "--max-concurrent", "1", "--extra-body",
                json.dumps(p.extra_body), "--no-ensure-complete", "--export-json", str(attempt / "official.json")]
    with http_hook(attempt, p.context_limit, p.base_url, decode_audit=getattr(p, "decode_audit", False)):
        runpy.run_module("automationbench.scripts.eval", run_name="__main__")


def validate(data, task, p):
    meta, summary = data["meta"], data["summary"]
    row, = data["tasks"]
    score, passed, tools = row["score"], row["passed"], row["num_tool_calls"]
    if not (meta["model"] == p["model"] and meta["toolset"] == p["toolset"]
            and meta["max_steps"] == p["max_steps"] and meta["domains"] == [task["domain"]]
            and meta["total_tasks"] == 1 and row["name"] == task["name"]
            and type(score) in (int, float) and 0 <= score <= 1 and passed is (score == 1)
            and summary["avg_score"] == score and summary["pass_rate"] == int(passed)
            and summary["passed_count"] == int(passed) and summary["failed_count"] == int(not passed)
            and not summary["aborted_tasks"] and not row.get("errors")
            and type(row.get("num_model_calls")) is int and row["num_model_calls"] >= 1
            and isinstance(row["end_state"], dict) and row["end_state"]
            and isinstance(row["assertion_results"], list) and row["assertion_results"]
            and type(tools) is int and tools >= 0 and summary["total_tool_calls"] == tools):
        raise ValueError("invalid or aborted official receipt")
    assertions = row["assertion_results"]
    if any(not isinstance(r, dict) or type(r.get("passed")) is not bool
           or type(r.get("excluded", False)) is not bool for r in assertions):
        raise ValueError("malformed assertion results")
    scored = [r["passed"] for r in assertions if not r.get("excluded")]
    if not math.isclose(score, sum(scored) / len(scored) if scored else 0):
        raise ValueError("assertions disagree with score")
    return row


def attempts(root, index):
    paths = (root / "tasks" / f"{index:04d}").glob("attempt-[0-9]*")
    return sorted((p for p in paths if p.is_dir() and p.name[8:].isdecimal()),
                  key=lambda p: int(p.name[8:]))


def verified(path, task, p):
    try:
        if read(path / "exit.json")["exit_code"] == 0:
            log = path / "model-http.jsonl"
            if log.exists():
                # Older logs omit the path; the hook logged only chat completions.
                last_ok = False
                with log.open() as f:
                    for line in f:
                        event = json.loads(line)
                        if event.get("path", "/chat/completions").rstrip("/").endswith("/chat/completions"):
                            last_ok = event.get("status_code") == 200 and not event.get("error")
                if not last_ok:
                    return None
            return validate(read(path / "official.json"), task, p)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def aggregate(root, receipt):
    p = receipt["protocol"]
    domains = {d: dict(expected=0, completed=0, passed=0) for d in p["domains"]}
    diag = dict.fromkeys(("length_stops step_limit_stops timeout_tasks error_tasks total_executed_tools "
                          "total_model_calls tasks_with_identical_tool_loop tasks_with_empty_reasoning "
                          "total_history_reasoning_turns_sent").split(), 0)
    scores = []
    for i, task in enumerate(receipt["tasks"]):
        domain = domains[task["domain"]]
        domain["expected"] += 1
        paths = attempts(root, i)
        if not paths:
            continue
        path = paths[-1]
        row = verified(path, task, p)
        repeated = empty = False
        log = path / "model-http.jsonl"
        if log.exists():
            with log.open() as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue  # SIGKILL may interrupt the last append.
                    diag["total_model_calls"] += 1
                    diag["length_stops"] += e["finish_reason"] == "length"
                    diag["total_history_reasoning_turns_sent"] += e["request_history_reasoning_msgs"]
                    repeated |= e["seen_identical_tool_calls"]
                    empty |= e["status_code"] == 200 and not e["has_reasoning_content"]
        diag["tasks_with_identical_tool_loop"] += repeated
        diag["tasks_with_empty_reasoning"] += empty
        if row is None:
            diag["timeout_tasks" if (path / "timeout.json").exists() else "error_tasks"] += 1
            continue
        domain["completed"] += 1
        domain["passed"] += row["passed"]
        scores.append(row["score"])
        diag["total_executed_tools"] += row["num_tool_calls"]
        diag["step_limit_stops"] += row.get("steps", 0) >= p["max_steps"]
    for d in domains.values():
        d["pass_rate"] = d["passed"] / d["expected"] if d["expected"] and d["expected"] == d["completed"] else None
    n, completed = len(receipt["tasks"]), len(scores)
    passed = sum(d["passed"] for d in domains.values())
    selection_rate = passed / n if n and completed == n else None
    full = set(domains) == set(DOMAINS.split(",")) and all(d["expected"] == 100 for d in domains.values())
    result = dict(protocol=p, status="complete" if completed == n else "incomplete",
                  expected_tasks=n, completed_tasks=completed, passed_tasks=passed,
                  selection_pass_rate=selection_rate, full_benchmark_pass_rate=selection_rate if full else None,
                  partial_credit_mean=sum(scores) / completed if completed else None,
                  by_domain=domains, **diag)
    write(root / "aggregate.json", result)
    return result


class Workers:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = set()
        self.signum = None

    def interrupted(self, signum, frame):
        # Signal handlers must not acquire locks or interrupt executor internals.
        self.signum = signum

    def terminate(self):
        with self.lock:
            procs = list(self.active)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for proc in procs:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, sig)
            if procs and sig == signal.SIGTERM:
                time.sleep(1)


def execute(root, a, receipt, index, workers=None):
    workers = workers or Workers()
    if workers.signum:
        return
    paths = attempts(root, index)
    if paths and verified(paths[-1], receipt["tasks"][index], receipt["protocol"]):
        return
    next_index = int(paths[-1].name[8:]) + 1 if paths else 1
    path = root / "tasks" / f"{index:04d}" / f"attempt-{next_index:06d}"
    path.mkdir(parents=True)
    cmd = [a.eval_python, "-I", "-B", str(SCRIPT), "--model", a.model, "--model-path", a.model_path,
           "--automationbench-root", a.automationbench_root, "--run-dir", str(root),
           "--run-single-task", str(index), "--attempt", str(path)]
    env = dict(os.environ, AB_MODEL_API_KEY=a.api_key)
    with (path / "worker.log").open("w") as log:
        try:
            with workers.lock:
                if workers.signum:
                    return
                proc = subprocess.Popen(cmd, cwd=path, env=env, stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=True)
                workers.active.add(proc)
        except OSError as exc:
            write(path / "exit.json", {"exit_code": 1, "error": str(exc)})
            return
        try:
            code = proc.wait(timeout=a.task_timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
                time.sleep(1)
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            code = 124
            write(path / "timeout.json", {"exit_code": code, "seconds": a.task_timeout})
        finally:
            with workers.lock:
                workers.active.discard(proc)
    write(path / "exit.json", {"exit_code": code})


def probe_qwen_history(request, model):
    """Exercise the actual OpenAI message -> Jinja path, independent of what a model generates."""
    values = {"previous": None, "on": True, "off": False, "id": "0001", "literal": "None"}
    call = {"type": "function", "id": "history", "function": {
        "name": "history_probe", "arguments": json.dumps(values)}}
    messages = [{"role": "user", "content": "Check history."},
                {"role": "assistant", "content": "", "tool_calls": [call]},
                {"role": "tool", "tool_call_id": "history", "content": "ok"}]
    ids = request("/tokenize", {"model": model, "messages": messages})["tokens"]
    rendered = request("/detokenize", {"model": model, "tokens": ids, "skip_special_tokens": False})["text"]
    params = re.findall(r"<parameter=(\w+)>(.*?)</parameter>", rendered, flags=re.S)
    expected = {k: v if isinstance(v, str) else json.dumps(v) for k, v in values.items()}
    if len(params) != len(values) or {k: v.strip() for k, v in params} != expected:
        raise ValueError("Server does not preserve Qwen JSON history literals")


def probe(a):
    def request(route, body=None):
        req = urllib.request.Request(a.base_url + route, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + a.api_key})
        with urllib.request.urlopen(req, timeout=a.task_timeout) as response:
            return json.load(response)

    if a.model not in [m["id"] for m in request("/models")["data"]]:
        raise ValueError("served model missing from /v1/models")
    if getattr(a, "qwen_argument_parser", None) == "schema-v2":
        probe_qwen_history(request, a.model)

    def chat(messages, **kwargs):
        payload = request("/chat/completions", {**sampling(a), "model": a.model, "messages": messages, **kwargs})
        msg = payload["choices"][0]["message"]
        if a.enable_thinking and not (msg.get("reasoning_content") or "").strip():
            raise ValueError("probe missing parsed reasoning_content")
        return msg

    if not chat([{"role": "user", "content": "What is 2+3?"}]).get("content"):
        raise ValueError("basic chat probe returned no answer")
    messages = [{"role": "user", "content": "Call lookup once, then report its result."}]
    tools = [{"type": "function", "function": {"name": "lookup", "description": "Look up the answer.",
              "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}]
    msg = chat(messages, tools=tools)
    call, = msg["tool_calls"]
    if call["function"]["name"] != "lookup" or json.loads(call["function"]["arguments"]) != {}:
        raise ValueError("invalid parsed tool call")
    messages.extend([{k: msg[k] for k in ("role", "content", "reasoning_content", "tool_calls") if k in msg},
                     {"role": "tool", "tool_call_id": call["id"], "content": "42"}])
    if not chat(messages, tools=tools).get("content"):
        raise ValueError("history probe returned no answer")


def main(argv=None):
    a = arguments(argv)
    if a.probe_server:
        probe(a)
        return 0
    root = Path(a.run_dir)
    file = root / "manifest.json"
    if a.run_single_task is not None:
        worker(a, read(file))
        return 0
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".coordinator.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if a.verify_only:
            receipt = read(file)
        else:
            receipt = manifest(a)
            if file.exists() and read(file) != receipt:
                raise ValueError("run directory contains a different manifest")
            if not file.exists() and (root / "tasks").exists():
                raise ValueError("orphaned attempts without manifest")
            write(file, receipt)
            if a.prepare_only:
                return 0
            workers = Workers()
            with contextlib.ExitStack() as stack:
                for sig in (signal.SIGTERM, signal.SIGINT):
                    stack.callback(signal.signal, sig, signal.signal(sig, workers.interrupted))
                with concurrent.futures.ThreadPoolExecutor(max_workers=a.concurrency) as pool:
                    pending = {pool.submit(execute, root, a, receipt, i, workers)
                               for i in range(len(receipt["tasks"]))}
                    while pending and not workers.signum:
                        done, pending = concurrent.futures.wait(pending, timeout=.2,
                            return_when=concurrent.futures.FIRST_COMPLETED)
                        for future in done:
                            future.result()
                    if workers.signum:
                        for future in pending:
                            future.cancel()
                        workers.terminate()
                        return 128 + workers.signum
        result = aggregate(root, receipt)
        print(f"{result['status']}: {result['completed_tasks']}/{result['expected_tasks']} receipts in {root}")
        return int(result["status"] != "complete")


if __name__ == "__main__":
    sys.exit(main())
