"""CPU check: actual Qwen history template -> pinned SGLang detector and RL parser.

Only call blocks are re-rendered. This is a contract test, not server/streaming
or on-policy evaluation. Lengths are for an offline credit sensitivity check.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from scripts.eval.launch_qwen_sglang import install, self_test
from scripts.sft import build_teacher_sft as sft
from scripts.sft.prepare_curriculum import identity, index
from src.rollout.slime.format_mask import locate_tool_call_token_spans
from src.tools.tool_parser import Qwen35ToolParser
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import patch_tokenizer_chat_template


def probe(row, tokenizer, detector, tool_type):
    parser = Qwen35ToolParser()
    raw = json.loads(row["tools"])
    tools = [tool_type(**entry) for entry in raw]
    messages = row["messages"]
    i = 0
    phase = sft.current_phase_start(messages)
    context_calls = 0
    lengths, issues = [], Counter()
    while i < len(messages):
        if messages[i]["role"] != "tool_call":
            i += 1
            continue
        start = i
        while i < len(messages) and messages[i]["role"] == "tool_call":
            i += 1
        group = messages[start:i]
        masked = all(m.get("loss") is False for m in group)
        if not masked and (start < phase or any(m.get("loss") is False for m in group)):
            raise ValueError("Unexpected mixed native batch")
        functions = [sft.loads_strict(m["content"]) for m in group]
        history = [{"role": "user", "content": "_"}, {"role": "assistant", "content": "",
                    "tool_calls": [{"type": "function", "function": f} for f in functions]}]
        rendered = tokenizer.apply_chat_template(history, tokenize=False, add_generation_prompt=False)
        text = rendered[rendered.index("<tool_call>"):rendered.rindex("</tool_call>") + len("</tool_call>")]
        expected = sha256_json([(f["name"], f["arguments"]) for f in functions], strict=True)
        sg = detector().detect_and_parse(text, tools).calls
        actual = sha256_json([(c.name, sft.loads_strict(c.parameters)) for c in sg], strict=True)
        if actual != expected:
            issues["sglang_changed"] += 1
        rl = parser.extract_tool_calls(text, raw)
        if sha256_json([(c.name, sft.loads_strict(c.arguments)) for c in rl], strict=True) != expected:
            issues["rl_changed"] += 1
        ids = tokenizer.encode(text, add_special_tokens=False)
        spans = locate_tool_call_token_spans(parser, tokenizer, ids, text, raw, rl, range(len(rl)))
        if len(spans) != len(functions):
            issues["alignment"] += 1
        if masked:
            context_calls += len(group)
        if start >= phase:
            lengths.extend([0] * len(group) if masked else (b - a for a, b in spans))
    final = sft.visible_final(messages[-1]["content"])[0]
    lengths.append(len(tokenizer.encode(final, add_special_tokens=False)))
    return dict(lengths=lengths, issues=issues, context_calls=context_calls)


def run(sources, native, model, out):
    from sglang.srt.entrypoints.openai.protocol import Tool
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True)
    fingerprint = hashlib.sha256((model / "tokenizer.json").read_bytes()).hexdigest()
    patched = patch_tokenizer_chat_template(tokenizer)
    detector = install("schema-v2")
    self_test(detector, "schema-v2")
    receipts = index([native])
    results = Counter()
    with out.open("x") as target:
        for source in sources:
            with source.open() as lines:
                for line in lines:
                    row = sft.loads_strict(line)
                    key = identity(row["metadata"])
                    receipt = receipts.pop(key)
                    if receipt["problems"]:
                        continue
                    sft.mask_call_batches(row["messages"])
                    if (sha256_json(row, strict=True) != receipt["target_sha256"]
                            or fingerprint != receipt["tokenizer_sha256"]):
                        raise ValueError("Native target changed")
                    item = probe(row, tokenizer, detector, Tool)
                    results["rows"] += 1
                    results["calls"] += receipt["native"]["calls"]
                    results["context_calls"] += item["context_calls"]
                    results["stable"] += not item["issues"]
                    results.update(item["issues"])
                    item.update(task_id=key[0], rep=key[1], target_sha256=receipt["target_sha256"],
                                patched=patched, argument_parser="schema-v2", tokenizer_sha256=fingerprint)
                    target.write(json.dumps(item) + "\n")
                    if results["rows"] % 500 == 0:
                        print(results, flush=True)
    if receipts:
        raise ValueError("Missing candidates")
    print(results, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.sources, args.native, args.model, args.out)
