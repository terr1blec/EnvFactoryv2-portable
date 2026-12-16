"""Inspect transferred candidates before Swift. Never issue release receipts."""

import json
import sys
from collections import Counter
from pathlib import Path

from scripts.sft.v12.freeze import read
from scripts.sft.v12.native import groups, no_null, require
from src.tools.argument_schema import _is_nullable_prop
from src.utils.hashing import sha256_file, sha256_json, sha256_text
from src.utils.tool_result import is_error_tool_response


def preflight(path):
    reserved = json.loads((path / "reserved.json").read_text())
    report = {
        "stage": "pre_swift",
        "release": False,
        "sources": {},
        "split_sha256": reserved["split_sha256"],
    }
    prompts = {}
    signatures = set()
    for name, bs in [("envfactory", reserved["batches"]), ("minrui", ["minrui"])]:
        counts = Counter()
        tasks = set()
        u = prompts[name] = set()
        for b in bs:
            menus = json.loads((path / f"{b}.menus.json").read_text())
            require(
                all(sha256_json(v, strict=True) == k for k, v in menus.items()),
                "menu drift",
            )
            stats = json.loads((path / f"{b}.stats.json").read_text())["counts"]
            n = 0
            for row in read(path / f"{b}.jsonl"):
                n += 1
                m = row["metadata"]
                ms = row["messages"]
                require(
                    m["batch"] == b and m["task"] not in reserved["dev"],
                    "task provenance",
                )
                sig = sha256_json(ms, strict=True)
                require(sig not in signatures, "duplicate messages")
                signatures.add(sig)
                counts["rows"] += 1
                counts[m["kind"]] += 1
                counts[m["phase"]] += 1
                counts["stripped"] += m["stripped"]
                tasks.add(m["task"])
                prompt = sha256_text(
                    next(v["content"].strip() for v in ms if v["role"] == "user")
                )
                require(m["prompt"] == prompt, "prompt hash")
                u.add(prompt)
                if name == "minrui":
                    require(
                        m["task"].rsplit(":", 1)[0] not in reserved["lives"]
                        and prompt not in reserved["prompts"],
                        "protected external",
                    )
                schemas = {
                    t["function"]["name"]: t["function"]["parameters"]
                    for t in menus[m["menu"]]
                }
                errors = 0
                for hist, aa, cc, rr in groups(ms):
                    flags = {x.get("loss") for x in aa + cc}
                    require(len(flags) == 1 and None not in flags, "mixed")
                    bad = sum(is_error_tool_response(x["content"]) for x in rr)
                    if hist or bad:
                        require(flags == {False}, "unmasked")
                    if not hist:
                        errors += bad
                    for c in cc:
                        fn = json.loads(c["content"])
                        params = schemas[fn["name"]]
                        args = fn["arguments"]
                        require(
                            no_null(args)
                            and args.keys() <= params["properties"].keys(),
                            "argument",
                        )
                        missing = set(params.get("required", [])) - args.keys()
                        require(
                            all(
                                _is_nullable_prop(params["properties"][k])
                                for k in missing
                            ),
                            "missing",
                        )
                        counts[
                            "required_nullable_omitted"
                            if True in flags
                            else "masked_required_nullable_omitted"
                        ] += len(missing)
                require(
                    errors == m["errors"] <= 2
                    and bool(errors) == (m["kind"] == "recovery"),
                    "recovery",
                )
                counts[f"errors_{errors}"] += 1
            require(n == stats.get("clean", 0) + stats.get("recovery", 0), "batch size")
        counts["tasks"] = len(tasks)
        counts["distinct_first_prompts"] = len(u)
        counts["shared_dev_first_prompts"] = len(u.intersection(reserved["prompts"]))
        report["sources"][name] = dict(counts)
    require(not prompts["minrui"] & prompts["envfactory"], "shared first prompt")
    report["cross_source_first_prompt_overlap"] = 0
    report["inputs"] = {
        p.name: sha256_file(p)
        for p in sorted(path.iterdir())
        if not p.name.startswith(".")
    }
    return report


if __name__ == "__main__":
    root = Path(sys.argv[1])
    result = preflight(root / "inputs")
    with (root / "pre_swift.json").open("x") as f:
        json.dump(result, f, sort_keys=True, indent=2)
    print(result["sources"])
