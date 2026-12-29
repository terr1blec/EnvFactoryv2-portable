"""Run the foreground private client. Reuse its remote job ID after interruption."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from lib.import_patch import patches, transform
from lib.job import job, output, source
from lib.paths import P
from lib.run_meta import write_json


def main():
    j, src, run = job(), source(), output()
    b = j["benchmark"]
    client = src.parent / "private-client"
    client.mkdir(exist_ok=True)
    for name, hunks in patches(Path(__file__).with_name("hpc4.patch")).items():
        text = transform((src / name).read_text(), hunks, name)
        (client / name).write_text(text)
    params = run / "sampling.json"
    write_json(params, dict(j["sampling"], max_tokens=b["max_tokens"]))
    job_id = "hpc4-" + hashlib.sha256(str(run).encode()).hexdigest()[:24]
    attempt = src.parent / "downloads"
    attempt.mkdir(exist_ok=True)
    dest = attempt / str(len(list(attempt.iterdir())) + 1)
    command = [sys.executable, str(client / "eval_client.py"), "run", "--mode", "private",
               "--job-id", job_id, "--base-url", f"http://127.0.0.1:{j['port']}/v1",
               "--model-name", j["model"]["model"], "--server-host", b["server_host"],
               "--server-port", str(b["server_port"]), "--ws-proxy-port", str(b["ws_proxy_port"]),
               "--output-dir", str(dest), "--workers", str(j["concurrency"]), "--model-params-file", str(params)]
    env = dict(os.environ, TOOLATHLON_LOCAL_KEY_FILE=str(P.secrets / "vllm_api_key"), TOOLATHLON_SLURM_FOREGROUND="1")
    write_json(run / "submission.json", dict(job_id=job_id, download_dir=str(dest)))
    subprocess.run(command, env=env, cwd=client, check=True)
    write_json(run / "eval_stats.json", json.loads((dest / "eval_stats.json").read_text()))


if __name__ == "__main__":
    main()
