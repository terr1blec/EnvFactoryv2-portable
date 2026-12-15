"""Admission receipts from actual Qwen3.5 Swift labels, not estimated lengths.

Run as a module. Reads verified Swift exports before destructive null stripping.
Writes a compact, content-addressed receipt per row, never model inputs or logits.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import fileinput
import hashlib
import json
from pathlib import Path

from scripts.sft import build_teacher_sft as sft
from scripts.sft.clean_shared_sft import decode_row, pair_errors
from src.tools.tool_parser import Qwen35ToolParser
from src.utils.hashing import sha256_json


def call_boundaries(encoded, tags):
    """Count the next supervised decision after each complete Qwen call.

    A parallel batch has a separator plus a new call between siblings and
    one turn terminator at the end. Neither inference nor SFT should treat
    every closing XML tag as an end-of-turn token.
    """
    ids, labels = encoded["input_ids"], encoded["labels"]
    result = Counter()
    last_end = None
    for i, (token, label) in enumerate(zip(ids, labels, strict=True)):
        if tags.get(token) == "<|im_end|>":
            last_end = i
        if label == -100 or tags.get(token) != "</tool_call>":
            continue
        if i + 1 < len(ids) and tags.get(ids[i + 1]) == "<|im_end|>":
            key, width = "stop", 1
        elif (i + 2 < len(ids) and ids[i + 1] not in tags
              and tags.get(ids[i + 2]) == "<tool_call>"):
            key, width = "sibling", 2
        else:
            result["other_boundary"] += 1
            continue
        if labels[i:i + 1 + width] != ids[i:i + 1 + width]:
            key = "masked_" + key
        result[key] += 1
    if last_end is None or labels[last_end] != ids[last_end]:
        result["missing_final_stop"] += 1
    return result


def audit_boundaries(sources, target, model):
    """Count labels as stored, including historical masks. No relabeling."""
    from src.utils.hashing import sha256_file
    template = sft.native_swift_template(model)
    audit = LabelAudit(template.tokenizer)
    results = []
    for path in sources:
        digest = sha256_file(path)
        counts = Counter()
        with path.open() as data:
            for line in data:
                row = sft.loads_strict(line)
                encoded = template.encode({k: row[k] for k in ("messages", "tools")})
                stats = call_boundaries(encoded, audit.tags)
                counts.update(stats)
                counts.update(rows=1, tokens=len(encoded["labels"]), over_64k=int(len(encoded["labels"]) > 65536),
                              parallel_rows=int(bool(stats["sibling"])), labels=sum(x != -100 for x in encoded["labels"]))
        if digest != sha256_file(path) or not counts["rows"]:
            raise ValueError("Empty input or data changed during boundary audit")
        results.append(dict(source=path.name, sha256=digest, **counts))
        print(results[-1], flush=True)
    with target.open("x") as out:
        json.dump(results, out, indent=2, sort_keys=True)


class LabelAudit:
    def __init__(self, tokenizer):
        self.parser = Qwen35ToolParser()
        self.tokenizer = tokenizer
        self.tags = {}
        for tag in ("<think>", "</think>", "<tool_call>", "</tool_call>", "<|im_start|>", "<|im_end|>"):
            [token] = tokenizer.encode(tag, add_special_tokens=False)
            self.tags[token] = tag
        if len(self.tags) != 6:
            raise ValueError("Expected six distinct Qwen control tokens")
        self.user_ids = tokenizer.encode("<|im_start|>user", add_special_tokens=False)

    def measure(self, encoded, messages, schemas):
        ids, labels = encoded["input_ids"], encoded["labels"]
        current = messages[sft.current_phase_start(messages):]
        expected = [sft.loads_strict(m["content"]) for m in current
                    if m["role"] == "tool_call" and m.get("loss") is not False]
        thoughts = [block for m in current if m["role"] == "assistant" and m.get("loss") is not False
                    for block in sft.COMPLETE_THINK.findall(m["content"])]
        boundaries = [i for i, token in enumerate(ids) if self.tags.get(token) == "<|im_start|>"]
        # Qwen renders observation batches as user turns too. They do not
        # delimit phases. Decode only the header, never guess from the text length.
        users = [i for i in boundaries
                 if ids[i:i + len(self.user_ids)] == self.user_ids
                 and not self.tokenizer.decode(ids[i + len(self.user_ids):i + 12],
                                               skip_special_tokens=False).lstrip().startswith("<tool_response>")]
        if not users or len(users) != sum(m["role"] == "user" for m in messages):
            raise ValueError("ambiguous_user_turns")
        if any(v != -100 for v in labels[:users[-1]]):
            raise ValueError("native_history_supervised")
        last_turn = boundaries[-1]
        final_ids = []
        counts = Counter()
        position = thought_index = 0
        block = None
        for i, (token, label) in enumerate(zip(ids, labels, strict=True)):
            if label == -100:
                if block:
                    raise ValueError("partially_masked_block")
                continue
            if token != label:
                raise ValueError("label_token_mismatch")
            tag = self.tags.get(token)
            if tag in ("<think>", "<tool_call>"):
                if block:
                    raise ValueError("nested_control_tokens")
                block = "think" if tag == "<think>" else "call"
                first = i
            if block:
                counts[block] += 1
            elif i > last_turn and not tag:
                counts["final"] += 1
                final_ids.append(token)
            else:
                counts["other"] += 1
            if tag == "</tool_call>":
                if block != "call" or position >= len(expected):
                    raise ValueError("unexpected_call")
                call = expected[position]
                if call["name"] not in schemas:
                    raise ValueError("unknown_tool")
                text = self.tokenizer.decode(ids[first:i + 1], skip_special_tokens=False,
                                             clean_up_tokenization_spaces=False)
                parsed = self.parser.extract_tool_calls(text, [schemas[call["name"]]])
                if (len(parsed) != 1 or parsed[0].name != call["name"]
                        or sha256_json(sft.loads_strict(parsed[0].arguments), strict=True)
                        != sha256_json(call["arguments"], strict=True)):
                    raise ValueError("changed_call")
                position += 1
                block = None
            elif tag == "</think>":
                if block != "think":
                    raise ValueError("unexpected_think_end")
                text = self.tokenizer.decode(ids[first:i + 1], skip_special_tokens=False,
                                             clean_up_tokenization_spaces=False)
                if thought_index == len(thoughts) or thoughts[thought_index] != text:
                    raise ValueError("changed_or_masked_think")
                thought_index += 1
                block = None
        if block or position != len(expected) or thought_index != len(thoughts) or not counts["final"]:
            raise ValueError("incomplete_labels")
        visible, closed = sft.visible_final(messages[-1]["content"])
        decoded = self.tokenizer.decode(final_ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        if not closed or not visible or decoded.strip() != visible:
            raise ValueError("changed_final")
        return dict(counts, labels=sum(counts.values()), tokens=len(ids), calls=position)


def receipt(row, schemas, template, audit, max_length, *, upstream_mask=False):
    md, msgs = row["metadata"], row["messages"]
    result = dict(task_id=md["task_id"], rep=md["rep"], sha256=sha256_json(row, strict=True))
    result.update(argument_parser="schema-v2", upstream_mask=upstream_mask)
    if upstream_mask:
        result["masking"] = sft.mask_call_batches(msgs)
    result["target_sha256"] = sha256_json(row, strict=True)
    problems = []
    if any(m.get("loss") is not False and m["role"] in {"tool_call", "assistant"}
           for m in msgs[:sft.current_phase_start(msgs)]):
        problems.append("unmasked_history")
    _, _, valid, supervised = pair_errors(msgs, mask=False)
    if not valid or supervised:
        problems.append("error_supervision")
    checked = sft.audit_swift_row("row", msgs, schemas)
    for key in ("schema_errors", "format_errors", "leak_hits"):
        if checked[key]:
            problems.append(key)
    if checked["schema_errors"]:
        result["schema_examples"] = [issue[:180] for issue in checked["schema_errors"][:2]]
    nulls = sft.apply_null_policy(msgs, schemas, "keep")
    result["required_nulls"] = nulls["supervised_required_nulls"]
    encoded = template.encode({"messages": deepcopy(msgs), "tools": row["tools"]})
    if len(encoded["input_ids"]) > max_length:
        problems.append("over_length")
    try:
        result["native"] = audit.measure(encoded, msgs, schemas)
    except ValueError as exc:
        problems.append(str(exc)[:80])
    return {**result, "problems": problems}


def run(source, target, model, max_length, *, upstream_mask=False):
    template = sft.native_swift_template(model)
    audit = LabelAudit(template.tokenizer)
    summary = Counter()
    fingerprint = hashlib.sha256((model / "tokenizer.json").read_bytes()).hexdigest()
    seen = set()
    sources = [source] if isinstance(source, Path) else source
    with fileinput.input(files=sources, encoding="utf8") as data, target.open("x") as out:
        for line in data:
            if not line.strip():
                continue
            row, _, schemas, _ = decode_row(line)
            item = receipt(row, schemas, template, audit, max_length, upstream_mask=upstream_mask)
            key = item["task_id"], item["rep"]
            if key in seen:
                raise ValueError(f"Duplicate identity: {key}")
            seen.add(key)
            item.update(tokenizer_sha256=fingerprint, model=model.name, max_length=max_length)
            out.write(json.dumps(item, allow_nan=False) + "\n")
            summary["rows"] += 1
            summary["admitted"] += not item["problems"]
            summary.update(item["problems"])
            if len(seen) % 200 == 0:
                out.flush()
                print(summary, flush=True)
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="+", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--max-length", default=65536, type=int)
    parser.add_argument("--upstream-mask", action="store_true")
    parser.add_argument("--boundaries-only", action="store_true", help="Diagnostic counts, not an admission file")
    args = parser.parse_args()
    if args.boundaries_only:
        if args.upstream_mask or args.max_length != 65536:
            parser.error("Boundary audit is for unmodified 64k sources")
        audit_boundaries(args.source, args.target, args.model)
    else:
        run(args.source, args.target, args.model, args.max_length, upstream_mask=args.upstream_mask)
