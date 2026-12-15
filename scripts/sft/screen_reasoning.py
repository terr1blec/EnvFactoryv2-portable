"""Keep teacher actions and observations; isolate trajectories that speculate about the grader.

No text generation or repairs. Flagged rows become optional action-only views if
the reasoning can be removed as whole, standalone messages. Never edit user,
tool, or visible reply text. Native admission and replay still follow.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.sft import build_teacher_sft as sft
from src.utils.hashing import sha256_json


def flagged(messages):
    return any(m["role"] == "assistant" and sft.META_GAMING.search(m["content"]) for m in messages)


def screen(row):
    messages = row["messages"]
    if not flagged(messages):
        return "original"
    original = sha256_json(row, strict=True)
    public = []
    start = sft.current_phase_start(messages)
    for i, m in enumerate(messages):
        if (i >= start and m["role"] == "assistant" and "<think>" in m["content"]
                and sft.visible_final(m["content"]) == ("", True)):
            continue
        if m["role"] == "assistant" and (sft.META_GAMING.search(m["content"])
                                         or (i >= start and "<think>" in m["content"])):
            return "mixed_or_visible"
        public.append(m)
    if not public or public[-1] is not messages[-1] or public[-1]["role"] != "assistant":
        return "missing_final"
    row["messages"] = public
    row["metadata"].update(reasoning_view="action_only", original_row_sha256=original)
    return "action_only"


def run(paths, out):
    counts = Counter()
    out.mkdir(parents=True, exist_ok=False)
    with (out / "candidates.jsonl").open("x") as dst, (out / "screen.jsonl").open("x") as log:
        for path in paths:
            with path.open() as f:
                for line in f:
                    row = sft.loads_strict(line)
                    md = row["metadata"]
                    status = screen(row)
                    counts[status] += 1
                    log.write(json.dumps(dict(task_id=md["task_id"], rep=md["rep"], status=status)) + "\n")
                    if status in {"original", "action_only"}:
                        dst.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    print(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.sources, args.out)
