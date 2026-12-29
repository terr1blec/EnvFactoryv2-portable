"""Schedule native Bench_Eval workers on disjoint local CUDA lanes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.paths import P, beneath
from lib.results import native_file
from lib.run_meta import lock, now, record, write_json
from lib.runner import claw_settings, preflight
from orchestrator import run_suite
from orchestrator.collect_scores import collect, markdown_table


def schedule(a, m):
    keys = [key for arg in a.benchmarks for key in arg.split(",")]
    if keys == ["all"]:
        keys = list(config.GPU_DEFAULTS)
    if set(keys) - set(config.GPU_DEFAULTS) or len(keys) != len(set(keys)):
        raise ValueError("Unsupported or repeated GPU benchmark")
    for value in (a.num_trials, a.concurrency, a.repeats, a.tp):
        if value is not None:
            config.positive(value)
    lanes, devices, ports = [], set(), set()
    for spec in a.lane or [f"{m['chips']}:{m['port']}"]:
        chips, port = spec.split(":")
        ids = config.gpu_chips(chips)
        port = config.positive(int(port), 65435)
        if devices.intersection(ids) or ports.intersection((port, port + 100)) or len(ids) % a.tp:
            raise ValueError("Overlapping GPU lanes, conflicting ports or incompatible TP")
        devices.update(ids)
        ports.update((port, port + 100))
        lanes.append((chips, port))
    groups = run_suite.plan(keys, lanes, a)
    for (chips, _), group in groups:
        for b in group:
            key = b["name"]
            if key == config.AB15 and a.repeats is not None:
                b["repeats"] = a.repeats
            if key in ("automationbench", config.AB15):
                if a.toolset:
                    b["toolset"] = a.toolset
                if a.nonefix:
                    b["nonefix"] = True
            if key == "claw_eval":
                claw_settings(b)
            if key == "bfcl_v4_memory":
                b["protocol"]["serving"].update(data_parallel_size=len(config.gpu_chips(chips)) // a.tp,
                                                 tensor_parallel_size=a.tp, workers=b["concurrency"])
    return groups


@contextmanager
def shutdown_signals(a):
    a.interrupted = None

    def request_stop(signum, frame):
        # Only lane threads unwind their own children and leases.
        a.interrupted = signum

    previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def check_interrupted(a):
    if a.interrupted:
        raise SystemExit(128 + a.interrupted)


def terminate_runner(child):
    # Workers may outlive their runner and need time to stop nested task sessions.
    try:
        os.killpg(child.pid, signal.SIGTERM)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            child.poll()
            os.killpg(child.pid, 0)
            time.sleep(0.1)
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_child(a, cmd, log):
    check_interrupted(a)
    with subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as child:
        while child.poll() is None:
            if a.interrupted:
                terminate_runner(child)
                check_interrupted(a)
            time.sleep(0.2)
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, cmd)


@contextmanager
def service(a, lane, context):
    chips, port = lane
    base = beneath(P.runtime / "services", P.runtime)
    base.mkdir(exist_ok=True, parents=True)
    instance = Path(tempfile.mkdtemp(prefix=f"gpu-{port}-", dir=base))
    common = ["--model-config", a.model_config, "--port", str(port), "--context", str(context)]
    command = ["bash", P.serving / "serve_gpu.sh", "--instance", instance, "--chips", chips,
               "--engine", a.engine, "--tp", str(a.tp), *common]
    check = [sys.executable, P.serving / "verify_service.py", "--gpu", "--probe", *common]
    if a.engine == "sglang":
        check.append("--allow-sglang-root")
    with (instance / "service.log").open("a") as log:
        server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 60
            while not (instance / "instance.txt").exists():
                check_interrupted(a)
                if server.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f"Service startup failed; see {instance}")
                time.sleep(0.25)
            with subprocess.Popen(check, stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as probe:
                try:
                    while probe.poll() is None and server.poll() is None:
                        check_interrupted(a)
                        time.sleep(0.5)
                    if probe.poll() != 0 or server.poll() is not None:
                        raise RuntimeError(f"Service verification failed; see {instance}")
                finally:
                    if probe.poll() is None:
                        probe.terminate()
            yield
        finally:
            try:
                subprocess.run(["bash", P.serving / "stop_gpu.sh", "--instance", instance],
                               check=True, start_new_session=True)
            finally:
                if server.poll() is None:
                    server.terminate()
                server.wait(timeout=30)


def lane_work(a, run, lane, group):
    chips, port = lane
    resources = [f"gpu-{n}" for n in config.gpu_chips(chips)] + [f"port-{port}", f"port-{port + 100}"]
    with ExitStack() as leases, ExitStack() as serving:
        for resource in sorted(resources):
            leases.enter_context(lock(P.runtime / "locks" / "cuda" / resource, blocking=False))
        context = None
        for b in group:
            check_interrupted(a)
            key = b["name"]
            path = run / key
            cmd = [sys.executable, P.runners / f"run_{key}.py", "--model-config", a.model_config,
                   "--engine", a.engine, "--tp", str(a.tp), "--run-dir", path, "--port", str(port),
                   "--chips", chips, *run_suite.runner_flags(a, key)]
            if key in ("automationbench", config.AB15):
                cmd.extend(["--toolset", b["toolset"]])
                if a.nonefix:
                    cmd.append("--nonefix")
            if key == config.AB15:
                cmd.extend(["--repeats", str(b["repeats"])])
            receipt = path / "status.json"
            reuse = (a.resume and receipt.is_file() and config.read(receipt)["state"] == "completed"
                     and native_file(path, key, b.get("smoke", False)))
            if not reuse and context != b["context"]:
                serving.close()
                check_interrupted(a)
                context = b["context"]
                serving.enter_context(service(a, lane, context))
            with ExitStack() as execution, (run / (key + ".log")).open("a") as log:
                if key == "claw_eval":
                    offset = b.get("port_offset", 17000)
                    execution.enter_context(lock(P.runtime / "locks" / "cuda" / f"claw-offset-{offset}",
                                                 blocking=False))
                run_child(a, cmd, log)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-config", type=Path, default=P.configs / "models/example_qwen35_4b.json")
    p.add_argument("--run-id")
    p.add_argument("--benchmarks", nargs="+", default=config.GPU_DEFAULTS)
    p.add_argument("--lane", action="append", metavar="CHIPS:PORT")
    p.add_argument("--engine", choices=("vllm", "sglang"), default="vllm")
    p.add_argument("--tp", type=int, default=os.getenv("TP_SIZE", "1"))
    p.add_argument("--toolset", choices=config.LIMITED_TOOLSETS)
    for flag in ("concurrency", "num-trials", "repeats"):
        p.add_argument("--" + flag, type=int)
    for flag in ("dry-run", "resume", "smoke", "nonefix"):
        p.add_argument("--" + flag, action="store_true")
    a = p.parse_args()
    a.model_config = a.model_config.resolve()
    m = config.model(a.model_config, gpu=True)
    if a.engine == "sglang":
        os.environ.setdefault("CLAW_REASONING_FIELD", "reasoning_content")
    groups = schedule(a, m)
    run = beneath(P.runs / config.name(a.run_id or m["variant"]), P.runs)
    protocol = dict(model=m, sampling=config.sampling(), engine=a.engine, tp=a.tp,
                    lanes=[dict(chips=c, port=p, benchmarks=g) for (c, p), g in groups])
    if a.dry_run:
        print(json.dumps(protocol, indent=2))
        return
    os.umask(0o077)
    if any(m[k] != v for k, v in config.weights(Path(m["checkpoint"])).items()):
        raise ValueError("Checkpoint weights differ from model config")
    protocol["upstream"] = {}
    for _, group in groups:
        for b in group:
            protocol["upstream"].update(preflight(b))
    with lock(run / ".suite.lock", blocking=False), shutdown_signals(a):
        record(run, protocol, a.resume)
        started = time.monotonic()
        status = dict(state="running", started_at=now())
        write_json(run / "suite_status.json", status)
        try:
            with ThreadPoolExecutor(max_workers=len(groups)) as pool:
                futures = [pool.submit(lane_work, a, run, lane, group) for lane, group in groups]
                for future in futures:
                    future.result()
            check_interrupted(a)
            status["state"] = "completed"
        except BaseException:
            status["state"] = "failed"
            raise
        finally:
            if a.interrupted:
                status["state"] = "interrupted"
            status.update(finished_at=now(), elapsed_seconds=time.monotonic() - started)
            write_json(run / "suite_status.json", status)
            scores = collect(run)
            write_json(run / "scores.json", scores)
            (run / "scores.md").write_text(markdown_table(scores))
            print(run / "scores.md")


if __name__ == "__main__":
    main()
