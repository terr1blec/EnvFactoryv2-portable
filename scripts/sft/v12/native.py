"""HPC3 Swift train-mode prefilter and exhaustive Arrow acceptance (no model)."""

import hashlib
import json
import os
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from src.tools.argument_schema import (
    _is_nullable_prop,
    validate_tool_args_against_schema,
)
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict
from src.utils.tool_result import is_error_tool_response

from .freeze import read


def require(value, message):
    if not value:
        raise ValueError(message)


def groups(ms):
    start = 1 + max(i for i, m in enumerate(ms) if m["role"] == "user")
    i = 0
    while i < len(ms):
        if ms[i]["role"] in ("user", "system"):
            i += 1
            continue
        left = i
        while i < len(ms) and ms[i]["role"] == "assistant":
            i += 1
        mid = i
        while i < len(ms) and ms[i]["role"] == "tool_call":
            i += 1
        end = i
        while i < len(ms) and ms[i]["role"] == "tool_response":
            i += 1
        require(end > left and end - mid == i - end, "unpaired")
        yield left < start, ms[left:mid], ms[mid:end], ms[end:i]


def no_null(obj):
    if isinstance(obj, dict):
        return all(no_null(x) for x in obj.values())
    if isinstance(obj, list):
        return all(no_null(x) for x in obj)
    return obj is not None


def check(row, template, spec, arrow=None, *, opt1=False):
    ms = row["messages"]
    tools = loads_strict(row["tools"])
    require(sha256_json(tools, strict=True) == row["metadata"]["menu"], "menu")
    schemas = {t["function"]["name"]: t for t in tools}
    enc = template.encode({"messages": deepcopy(ms), "tools": row["tools"]})
    if arrow is not None:
        menu = arrow["tools"]
        require(
            (loads_strict(menu) if isinstance(menu, str) else menu) == tools,
            "arrow_menu",
        )
        for a, b in zip(ms, arrow["messages"], strict=True):
            require(
                all(
                    a.get(k) == b.get(k)
                    for k in ("role", "content", "loss", "loss_scale")
                ),
                "arrow_message",
            )
        proc = template.encode(arrow)
        require(
            all(
                enc.get(k) == proc.get(k) for k in ("input_ids", "labels", "loss_scale")
            ),
            "arrow_token",
        )
    x, l = enc["input_ids"], enc["labels"]
    require(len(x) <= 65536, "over")
    head, end, op, cl, th, te = spec
    pos = [i for i, v in enumerate(x) if v == head[0] and x[i : i + len(head)] == head]
    s = Counter(
        tokens=len(x), labels=len(l) - l.count(-100), leak=0, over=0, null=0, contract=0
    )
    require(len(l) == len(x) and l[0] == -100 and s["labels"] > 0, "label_length")

    def paid(a, b):
        return b - a - l[a:b].count(-100)

    covered = 0
    for j, (hist, aa, cc, rr) in zip(pos, groups(ms), strict=True):
        k = x.index(end, j)
        right = min(k + 2, len(l))
        flags = {m.get("loss") for m in aa + cc}
        require(
            len(flags) == 1
            and None not in flags
            and all("loss_scale" not in m for m in aa + cc),
            "mixed",
        )
        on = True in flags
        bad = sum(is_error_tool_response(m["content"]) for m in rr)
        require(not ((hist or bad) and on), "unmasked_error_history")
        if not hist:
            s["errors"] += bad
        if not on:
            require(paid(j, right) == 0, "mask_leak")
            s["masked"] += 1
        covered += paid(j, right)
        opens = [i for i in range(j, k) if x[i] == op]
        for i, c in zip(opens, cc, strict=True):
            stop = x.index(cl, i, k) + 1
            fn = loads_strict(c["content"])
            args = fn["arguments"]
            require(no_null(args), "null")
            # JSON Schema permits additionalProperties by default. Frozen
            # Python methods can still reject an undeclared keyword at runtime.
            params = schemas[fn["name"]]["function"]["parameters"]
            props = params["properties"]
            require(args.keys() <= props.keys(), "undeclared_keyword")
            require(
                not validate_tool_args_against_schema(
                    fn["name"], args, schemas, allow_omitted_nullable_required=opt1
                ),
                "contract",
            )
            if opt1:
                nullable = {
                    key
                    for key in params.get("required", [])
                    if _is_nullable_prop(props.get(key))
                }
                prefix = "" if on else "masked_"
                s[prefix + "required_nullable"] += len(nullable)
                s[prefix + "required_nullable_omitted"] += len(nullable - args.keys())
            n = paid(i, stop)
            require(n == (stop - i if on else 0), "partial_call")
            s["call"] += n
        for i in range(j, k):
            if x[i] == th:
                stop = x.index(te, i, k) + 1
                s["think"] += paid(i, stop)
        if not hist and not cc:
            require(on and l[k] != -100 and j == pos[-1], "final")
            lo = max([i + 1 for i in range(j, k) if x[i] == te] or [j + len(head)])
            s["final"] += paid(lo, k)
    require(covered == s["labels"] and s["final"] > 0, "outside")
    require(
        s["errors"] <= (2 if opt1 else 1)
        and bool(s["errors"]) == (row["metadata"]["kind"] == "recovery"),
        "recovery",
    )
    if opt1:
        require(s["errors"] == row["metadata"]["errors"], "error_count")
    s["other"] = s["labels"] - s["think"] - s["call"] - s["final"]
    require(s["other"] >= 0, "partition")
    return dict(s)


def candidates(folder, batches):
    for b in batches:
        menus = json.loads((folder / f"{b}.menus.json").read_text())
        for r in read(folder / f"{b}.jsonl"):
            r["tools"] = json.dumps(menus[r["metadata"]["menu"]], ensure_ascii=False)
            yield r


def run(out, model, paths, *, opt1=False):
    # ms-swift may redirect HF_DATASETS_CACHE into the ModelScope hub.
    # Cache writes must be private even when several ranks read the same JSONL.
    rank, size = int(os.environ["SLURM_PROCID"]), int(os.environ["SLURM_NTASKS"])
    cache = out.resolve() / f"cache_{rank}"
    for key in (
        "HF_DATASETS_CACHE",
        "MODELSCOPE_CACHE",
        "MODELSCOPE_DATASETS_CACHE",
        "HF_HOME",
    ):
        os.environ[key] = str(cache / key)
    from swift.model import get_model_processor
    from swift.template import get_template

    _, proc = get_model_processor(model, load_model=False)
    t = get_template(
        proc,
        agent_template="qwen3_5",
        max_length=None,
        template_backend="swift",
        preserve_thinking=True,
        add_non_thinking_prefix=False,
        loss_scale="default",
    )
    t.set_mode("train")
    t.max_length = None

    def ids(text):
        return t.tokenizer.encode(text, add_special_tokens=False)

    spec = [ids("<|im_start|>assistant\n")]
    for tag in ("<|im_end|>", "<tool_call>", "</tool_call>", "<think>", "</think>"):
        (tok,) = ids(tag)
        spec.append(tok)
    arrow = paths[0].is_file()
    if arrow:
        from swift.dataset import load_dataset

        (path,) = paths
        dataset, _ = load_dataset(
            str(path.resolve()),
            strict=True,
            shuffle=False,
            load_from_cache_file=False,
            num_proc=1,
        )
        items = read(path)
    else:
        items = (
            r
            for path in paths
            for r in candidates(
                path, sorted(p.name.split(".")[0] for p in path.glob("*.stats.json"))
            )
        )
    counts = Counter()
    with (out / f"rank{rank}.jsonl").open("x") as f:
        n = 0
        for i, r in enumerate(items):
            n += 1
            if i % size != rank:
                continue
            stats = dict(r["metadata"], index=i)
            try:
                stats.update(
                    check(r, t, spec, dataset[i] if arrow else None, opt1=opt1)
                )
                counts["ok"] += 1
            except ValueError as e:
                if arrow:
                    raise
                stats["reject"] = str(e)
                counts[str(e)] += 1
            print(json.dumps(stats), file=f)
        if arrow:
            require(len(dataset) == n, "arrow_count")
    print(rank, counts, flush=True)
    (out / f"done{rank}").write_text(
        json.dumps(
            {
                "rows": n,
                "ranks": size,
                "model": model,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()
                if arrow
                else None,
                "counts": counts,
            }
        )
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], list(map(Path, sys.argv[3:])))
