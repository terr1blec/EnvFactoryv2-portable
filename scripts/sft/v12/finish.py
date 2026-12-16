"""After HPC4's afterok replay, merge the frozen shards and audit both model sizes on HPC3 CPUs."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from .freeze import read
from .release import export, verify
from .select_rows import plan

ROOT = Path("outputs/sft_v12_20261215")
REMOTE = f"Projects/EnvFactoryv2/{ROOT}"
LOCK = "7a803fa75248f450876a76e22c212546455b8a8f9fefb7cc5f202814a1e9f732"


def ssh(cluster, command):
    subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            f"wangzilin@hpc{cluster}",
            f"cd {REMOTE} && {command}",
        ],
        check=True,
    )


def fetch(cluster, name):
    subprocess.run(
        [
            "rsync",
            "-az",
            "--exclude=cache*",
            "--exclude=*.rl.jsonl",
            f"wangzilin@hpc{cluster}:{REMOTE}/{name}",
            str(ROOT) + "/",
        ],
        check=True,
    )


def send(path):
    subprocess.run(["rsync", "-az", str(path), f"wangzilin@hpc3:{REMOTE}/"], check=True)


def swift(name, source, size):
    ssh(
        3,
        f"MODEL_SIZE={size} sbatch --wait -n 3 code/scripts/sft/v12/swift.sh {name} {source}",
    )
    fetch(3, name)


def run():
    if sha256((ROOT / "split.json").read_bytes()).hexdigest() != LOCK:
        raise ValueError("Not the approved split")
    ssh(4, "test -s last/10b.stats.json")
    fetch(4, "last")
    fetch(4, "tasks_v12/menus.json")
    menus = json.loads((ROOT / "menus.json").read_text())
    if not (ROOT / "last_measured").exists():
        send(ROOT / "last")
        swift("last_measured", "last", "4B")
    dest = ROOT / "full"
    if not dest.exists():
        plan(ROOT, dest, [ROOT / "strict_measured", ROOT / "last_measured"])
    if not (dest / "manifest.json").exists():
        export(ROOT, dest, [ROOT / "pre", ROOT / "last"])
    for r in read(dest / "candidate.jsonl"):
        m = r["metadata"]
        if menus.get(m["task"]) != m["menu"]:
            raise ValueError("SFT/RL projection mismatch")
    send(dest)
    blocked = False
    for size in ("4B", "9B"):
        name = "full_arrow_" + size
        if not (ROOT / name).exists():
            swift(name, "full/candidate.jsonl", size)
        receipt = ROOT / name / "acceptance.json"
        if not receipt.exists():
            try:
                verify(ROOT, dest, ROOT / name)
            except SystemExit as exc:
                if exc.code != 2:
                    raise
        data = json.loads(receipt.read_text())
        if (
            data["sha256"]
            != sha256((dest / "candidate.jsonl").read_bytes()).hexdigest()
        ):
            raise ValueError("Stale acceptance")
        blocked |= not data["release"]
        send(ROOT / name)
    print("BLOCKED" if blocked else "ACCEPTED", "No training submitted.")
    return 2 if blocked else 0


if __name__ == "__main__":
    sys.exit(run())
