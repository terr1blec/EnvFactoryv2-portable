"""Materialize a quarantined candidate, then verify every selected Arrow row."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .freeze import dump
from .native import candidates, require
from .select_rows import receipts, totals, validate


def export(root, dest, dirs):
    selected = json.loads((dest / "chosen.json").read_text())
    split = json.loads((root / "split.json").read_text())
    validate(selected, split)
    lookup = {(r["task"], r["rep"]): i for i, r in enumerate(selected)}
    found = {}
    stats, sources = Counter(), {}
    for folder in dirs:
        batches = [p.name.split(".")[0] for p in sorted(folder.glob("*.stats.json"))]
        for b in batches:
            stat = json.loads((folder / f"{b}.stats.json").read_text())
            require(b not in sources, "duplicate batch")
            sources[b] = stat["attempts_sha256"]
            stats.update(stat["counts"])
        for r in candidates(folder, batches):
            m = r["metadata"]
            i = lookup.get((m["task"], m["rep"]))
            if i is None:
                continue
            require(
                i not in found and all(selected[i][k] == v for k, v in m.items()),
                "source drift",
            )
            found[i] = r
    path = dest / "candidate.jsonl"
    with path.open("x") as f:
        for i in range(len(selected)):
            print(json.dumps(found[i], ensure_ascii=False, allow_nan=False), file=f)
    dump(
        dest / "manifest.json",
        {
            "sha256": sha256(path.read_bytes()).hexdigest(),
            "stats": stats,
            "missing": sorted(split["batches"].keys() - sources.keys()),
            "sources": sources,
            "split_sha256": sha256((root / "split.json").read_bytes()).hexdigest(),
        },
    )


def verify(root, dest, audit):
    manifest = json.loads((dest / "manifest.json").read_text())
    require(
        sha256((root / "split.json").read_bytes()).hexdigest()
        == manifest["split_sha256"],
        "split",
    )
    require(
        sha256((dest / "candidate.jsonl").read_bytes()).hexdigest()
        == manifest["sha256"],
        "file",
    )
    rows = receipts(audit, manifest["sha256"])
    chosen = json.loads((dest / "chosen.json").read_text())
    for a, b in zip(rows, chosen, strict=True):
        require({**b, "index": a["index"]} == a, "label or metadata drift")
    split = json.loads((root / "split.json").read_text())
    validate(rows, split)
    menus = json.loads((root / "menus.json").read_text())
    require(all(menus.get(r["task"]) == r["menu"] for r in rows), "RL menu")
    result = totals(rows)
    require(not any(result[k] for k in ("leak", "over", "null", "contract")), "native")
    if manifest["missing"]:
        result["blocked"].append("incomplete_batches")
    result.update(
        manifest,
        arrow_pairs=len(rows),
        rl_menu_pairs=len(rows),
        release=not result["blocked"],
        model=json.loads((audit / "done0").read_text())["model"],
    )
    dump(audit / "acceptance.json", result)
    print(result)
    if not result["release"]:
        sys.exit(2)


if __name__ == "__main__":
    mode, root, dest, *args = sys.argv[1:]
    if mode == "export":
        export(Path(root), Path(dest), list(map(Path, args)))
    elif mode == "verify":
        verify(Path(root), Path(dest), Path(*args))
    else:
        raise ValueError(mode)
