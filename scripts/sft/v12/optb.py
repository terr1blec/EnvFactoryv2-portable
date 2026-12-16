"""Opt B: exclude only exact dev IDs; no quotas, recovery floor or phase caps."""

import json
import sys
from hashlib import sha256
from pathlib import Path

from .freeze import dump

LOCK = "7a803fa75248f450876a76e22c212546455b8a8f9fefb7cc5f202814a1e9f732"


def init(root, source):
    if sha256(source.read_bytes()).hexdigest() != LOCK:
        raise ValueError("Frozen task split changed")
    old = json.loads(source.read_text())
    out = root / "optB_full"
    out.mkdir(exist_ok=False)
    batches = {b: info for b, info in old["batches"].items() if b != "10b"}
    train = sorted(
        t
        for t, v in old["pool"].items()
        if v["batch"] in batches and t not in old["dev"]
    )
    added = sorted(set(train) & set(old["quarantine"]))
    config = dict(
        old,
        train=train,
        quarantine=[],
        batches=batches,
        version="v12_optB_train",
        exclude="task_id_only",
        source_split=LOCK,
        scope="B1-B9+B10a",
        added=added,
    )
    dump(out / "split.json", config)
    (out / "delta").mkdir()
    dump(out / "delta/split.json", dict(config, train=added, dev=[]))
    print(len(train), len(added), sorted({old["pool"][t]["batch"] for t in added}))


if __name__ == "__main__":
    init(*map(Path, sys.argv[1:]))
