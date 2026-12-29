"""Foreground CUDA supervisor. Only the process owning the child signals its group."""
import argparse
from contextlib import ExitStack
import errno
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.paths import P, beneath
from lib.run_meta import lock, write_json
from lib.secrets import vllm_key


def check_port(port):
    address = ("127.0.0.1", port)
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(address) == 0:
            raise OSError(errno.EADDRINUSE, f"Active listener on 127.0.0.1:{port}")
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(address)


def launch(a, instance, resources):
    m = config.model(a.model_config, gpu=True)
    chips = a.chips or m["chips"]
    count = len(config.gpu_chips(chips))
    tp = config.positive(a.tp)
    if count % tp:
        raise ValueError("TP must divide the GPU lane size")
    dp = count // tp
    port = config.positive(a.port if a.port is not None else m["port"], 65435)
    check_port(port)
    common = ["--host", "127.0.0.1", "--port", str(port), "--served-model-name", m["model"],
              "--dtype", "bfloat16", "--tool-call-parser", "qwen3_coder", "--reasoning-parser", "qwen3",
              "--trust-remote-code"]
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=chips)
    env.pop("EVAL_LLM_API_KEY", None)
    if a.engine == "vllm":
        env["VLLM_API_KEY"] = vllm_key()
        command = ["vllm", "serve", m["checkpoint"], *common,
                   "--tensor-parallel-size", str(tp), "--data-parallel-size", str(dp),
                   "--data-parallel-address", "127.0.0.1", "--data-parallel-rpc-port", str(port + 100),
                   "--max-model-len", str(a.context), "--max-num-seqs", "48", "--max-num-batched-tokens", "8192",
                   "--gpu-memory-utilization", "0.85", "--enable-auto-tool-choice", "--generation-config", "vllm",
                   "--enable-prefix-caching", "--enable-chunked-prefill"]
    else:
        # Avoid exposing the key in ps, process errors, or instance metadata.
        auth = resources.enter_context(tempfile.NamedTemporaryFile("w", dir=P.secrets, suffix=".yaml"))
        json.dump({"api-key": vllm_key()}, auth)
        auth.flush()
        command = [sys.executable, "-m", "sglang.launch_server", "--model-path", m["checkpoint"], *common,
                   "--tp-size", str(tp), "--dp-size", str(dp), "--context-length", str(a.context),
                   "--config", auth.name]
    proc = subprocess.Popen(command, env=env, start_new_session=True)
    pid = instance / "server.pid"
    try:
        pid.write_text(str(proc.pid) + "\n")
        write_json(instance / "instance.txt", dict(engine=a.engine, chips=chips, port=port, context=a.context,
                                                  pid=proc.pid, dp=dp, tp=tp))
        while not (instance / "stop").exists():
            if proc.poll() is not None:
                raise RuntimeError(f"{a.engine} exited unexpectedly ({proc.returncode})")
            time.sleep(0.2)
    finally:
        # Children may outlive the launcher. Wait for the entire session group.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            for _ in range(200):
                proc.poll()
                os.killpg(proc.pid, 0)
                time.sleep(0.1)
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        pid.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("serve", "stop"))
    p.add_argument("--instance", type=Path, required=True)
    p.add_argument("--model-config", type=Path)
    p.add_argument("--chips")
    p.add_argument("--port", type=int)
    p.add_argument("--context", type=int, choices=(65536, 122880, 262144), default=262144)
    p.add_argument("--engine", choices=("vllm", "sglang"), default=os.getenv("ENGINE", "vllm"))
    p.add_argument("--tp", type=int, default=os.getenv("TP_SIZE", "1"))
    a = p.parse_args()
    instance = beneath(a.instance, P.runtime / "services")
    if a.action == "stop":
        (instance / "stop").touch()
        with lock(instance / ".owner"):
            if (instance / "server.pid").exists():
                raise RuntimeError("Lost GPU supervisor; inspect stale instance before reusing GPUs")
        return
    if not a.model_config or a.engine not in ("vllm", "sglang"):
        p.error("Provide --model-config and a supported ENGINE")
    with lock(instance / ".owner", blocking=False), ExitStack() as resources:
        if any((instance / name).exists() for name in ("instance.txt", "server.pid", "stop")):
            p.error("Use a fresh service instance")
        def stop(*_):
            (instance / "stop").touch()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        launch(a, instance, resources)


if __name__ == "__main__":
    main()
