"""Prepare the fixed catalog once and distribute unfinished tasks across DP ranks."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

from lib.job import job, output
from lib.config import AB15
from lib.run_meta import write_json


def main():
    j, run = job(), output()
    base = [sys.executable, "-m", "adapters.automationbench.run_full", "--run-dir", str(run)]
    subprocess.run(base + ["--prepare-only"], check=True)
    manifest = json.loads((run / "manifest.json").read_text())
    slot = "index" if j["benchmark"]["name"] == AB15 else "name"
    done = {r[slot] for r in json.loads((run / "aggregate.json").read_text())["tasks"]}
    pending = [r[slot] for r in manifest["tasks"] if r[slot] not in done]
    queue = run / "queue"
    write_json(queue / "tasks.json", pending)
    (queue / "queue.next").write_text("0")
    count = min(j["concurrency"], len(pending))

    def worker(i):
        command = base + ["--queue", str(queue), "--base-url", f"http://127.0.0.1:{j['port']}/v1",
                          "--shard-index", str(i), "--shard-count", str(count)]
        if j.get("engine") != "sglang":
            command.extend(["--rank", str(i % j.get("dp", len(j["chips"])))])
        with (queue / f"worker-{i}.log").open("a") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)

    if count:
        with ThreadPoolExecutor(max_workers=count) as pool:
            list(pool.map(worker, range(count)))
    subprocess.run(base + ["--verify-only"], check=True)


if __name__ == "__main__":
    main()
