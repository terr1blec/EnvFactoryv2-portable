"""Schedule benchmark workers and their node-local vLLM services in one Slurm allocation."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.paths import P, beneath
from lib.results import native_file
from lib.run_meta import lock, now, record, verify, write_json


def plan(keys, lanes, a):
    assigned = [[] for _ in lanes]
    for i, key in enumerate(keys):
        b = config.benchmark(key)
        if a.num_trials is not None and key == "tau3_banking":
            b["num_trials"] = a.num_trials
        if a.concurrency is not None:
            b["concurrency"] = a.concurrency
            if key.startswith("bfcl_"):
                b["protocol"]["serving"]["workers"] = a.concurrency
        if a.smoke and key in config.SMOKE_BENCHMARKS:
            b["smoke"] = True
        assigned[i % len(lanes)].append(b)
    return [(lane, sorted(group, key=lambda b: -b["context"])) for lane, group in zip(lanes, assigned) if group]


def runner_flags(a, key=None):
    """With no benchmark key, forward the options to a whole suite."""
    flags = []
    if a.concurrency is not None:
        flags.extend(["--concurrency", str(a.concurrency)])
    if a.num_trials is not None and key in (None, "tau3_banking"):
        flags.extend(["--num-trials", str(a.num_trials)])
    if a.smoke and (key is None or key in config.SMOKE_BENCHMARKS):
        flags.append("--smoke")
    if a.resume:
        flags.append("--resume")
    return flags


def client(job, command):
    return ["srun", "--jobid=" + job, "--overlap", "--exact", "-N1", "-n1", "-c16", "--gres=none", *map(str, command)]


@contextmanager
def service(a, lane, context, allocated):
    chips, port = lane
    parent = beneath(P.runtime / "services", P.runtime)
    parent.mkdir(parents=True, exist_ok=True)
    instance = Path(tempfile.mkdtemp(prefix=f"{a.jobid}-{port}-", dir=parent))
    common = ["--jobid", a.jobid, "--instance", str(instance), "--chips", chips, "--port", str(port)]
    cmd = ["bash", str(P.serving / "serve_vllm.sh"), *common, "--context", str(context),
           "--model-config", str(a.model_config), "--allocated-chips", str(allocated)]
    with (instance / "service.log").open("a") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            until = time.monotonic() + 1500
            while not (instance / "instance.txt").is_file():
                if proc.poll() is not None or time.monotonic() > until:
                    raise RuntimeError(f"Service did not start. See {instance}")
                time.sleep(1)
            verify_cmd = [sys.executable, P.serving / "verify_service.py", "--model-config", a.model_config,
                          "--context", context, "--port", port, "--probe"]
            # Detect a failed native process while the readiness probe is waiting.
            with subprocess.Popen(client(a.jobid, verify_cmd), stdout=log, stderr=subprocess.STDOUT) as probe:
                try:
                    while probe.poll() is None and proc.poll() is None:
                        time.sleep(1)
                    if proc.poll() is not None or probe.poll() != 0:
                        raise RuntimeError(f"Service verification failed. See {instance}")
                finally:
                    if probe.poll() is None:
                        probe.terminate()
            yield
        finally:
            try:
                if (instance / "instance.txt").is_file():
                    subprocess.run(["bash", str(P.serving / "stop_vllm.sh"), *common], check=True)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def lane_work(a, run, lane, group, allocated):
    chips, port = lane
    resources = [f"chip-{i}" for i in config.chips(chips)] + [f"port-{port}", f"port-{port+100}"]
    with ExitStack() as leases, ExitStack() as serving:
        for resource in sorted(resources):
            leases.enter_context(lock(P.runtime / "locks" / a.jobid / resource, blocking=False))
        context = None
        for b in group:
            key = b["name"]
            path = run / key
            cmd = [sys.executable, P.runners / ("run_" + key + ".py"), "--model-config", a.model_config,
                   "--run-dir", path, "--port", port, "--chips", chips, *runner_flags(a, key)]
            status = path / "status.json"
            if (a.resume and status.is_file() and config.read(status)["state"] == "completed"
                    and native_file(path, key, b.get("smoke", False))):
                # Validate the child manifest as well as the suite manifest before reusing it.
                subprocess.run(list(map(str, cmd)), check=True)
                continue
            if context != b["context"]:
                serving.close()
                context = b["context"]
                serving.enter_context(service(a, lane, context, allocated))
            with (run / (key + ".log")).open("a") as log:
                subprocess.run(client(a.jobid, cmd), check=True, stdout=log, stderr=subprocess.STDOUT)


def add_suite_arguments(p):
    p.add_argument("--benchmarks", "--benchmark", nargs="+", default=["all"])
    p.add_argument("--lane", action="append", metavar="CHIPS:PORT", help="Repeat for concurrent lanes, e.g. 0,1:34751")
    p.add_argument("--allocated-chips", type=int, help="All chips visible in the service Slurm step")
    p.add_argument("--jobid", default=os.environ.get("SLURM_JOB_ID"))
    p.add_argument("--num-trials", type=int, help="Trials per task for tau3_banking (one in smoke mode)")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--smoke", action="store_true", help="Use smoke subsets where supported")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true")


def selection(a, m):
    for value in (a.num_trials, a.concurrency):
        if value is not None:
            config.positive(value)
    keys = list(config.BENCHMARKS) if a.benchmarks == ["all"] else [k for arg in a.benchmarks for k in arg.split(",")]
    if set(keys) - set(config.BENCHMARKS) or len(set(keys)) != len(keys):
        raise ValueError("Unknown or repeated benchmark")
    lanes = []
    devices, ports = set(), set()
    for spec in a.lane or [f"{m['chips']}:{m['port']}"]:
        chips, port = spec.split(":")
        ids = set(config.chips(chips))
        port = config.positive(int(port), 65435)
        if devices & ids or ports & {port, port + 100}:
            raise ValueError("Overlapping lane chips or serving ports")
        devices.update(ids)
        ports.update((port, port + 100))
        lanes.append((chips, port))
    allocated = max(devices) + 1 if a.allocated_chips is None else a.allocated_chips
    if allocated <= max(devices):
        raise ValueError("--allocated-chips does not cover the selected devices")
    if not a.dry_run and (not a.jobid or not re.fullmatch(r"[0-9]+", a.jobid)):
        raise ValueError("Set --jobid or SLURM_JOB_ID")
    return keys, lanes, allocated


def main():
    p = argparse.ArgumentParser(description=__doc__)
    add_suite_arguments(p)
    p.add_argument("--model-config", type=Path, default=P.configs / "models/example_qwen35_4b.json")
    p.add_argument("--run-id")
    a = p.parse_args()
    a.model_config = a.model_config.resolve()
    m = config.model(a.model_config)
    try:
        keys, lanes, allocated = selection(a, m)
    except ValueError as exc:
        p.error(str(exc))
    schedule = plan(keys, lanes, a)
    protocol = dict(model=m, sampling=config.sampling(), allocated_chips=allocated,
                    lanes=[dict(chips=lane[0], port=lane[1], benchmarks=group) for lane, group in schedule])
    if a.dry_run:
        print(json.dumps(protocol, indent=2))
        return
    os.umask(0o077)
    nodes = subprocess.check_output(["squeue", "-h", "-j", a.jobid, "-o", "%D"], text=True).strip()
    if nodes != "1":
        p.error("The loopback serving protocol requires a single-node allocation")
    protocol["upstream"] = verify({b["repository"] for _, group in schedule for b in group})
    run = beneath(P.runs / config.name(a.run_id or m["variant"]), P.runs)
    with lock(run / ".suite.lock", blocking=False):
        record(run, protocol, a.resume)
        started = time.monotonic()
        status = {"state": "running", "started_at": now()}
        write_json(run / "suite_status.json", status)
        try:
            with ThreadPoolExecutor(max_workers=len(schedule)) as pool:
                tasks = [pool.submit(lane_work, a, run, lane, group, allocated) for lane, group in schedule]
                for task in tasks:
                    task.result()
            status["state"] = "completed"
        except BaseException:
            status["state"] = "failed"
            raise
        finally:
            status.update(finished_at=now(), elapsed_seconds=time.monotonic() - started)
            write_json(run / "suite_status.json", status)


if __name__ == "__main__":
    main()
