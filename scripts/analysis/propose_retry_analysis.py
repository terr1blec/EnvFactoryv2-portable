#!/usr/bin/env python3
"""Read captured JSON logs without importing environments or contacting models."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


CORRECTIONS = (
    ("uncovered_written_fields", "Your reference calls set these stored values"),
    ("invalid_opening_bindings", "Invalid opening bindings;"),
    ("unbound_fields_shape", "binding.unbound_fields maps"),
    ("duplicate_assertion_ids", "Assertion ids must be unique"),
    ("missing_design_check_ids", "evidence must contain exactly Design goal IDs"),
    ("invalid_json", "<proposal> must contain one valid JSON object"),
    ("unchanged_assertion_shape", "unchanged assertion has extra keys"),
)


def normalized(text):
    return " ".join(text.split())


def correction(text):
    parts = text.split("\n\n", 1)
    feedback = parts[1] if len(parts) == 2 else text
    for name, prefix in CORRECTIONS:
        if feedback.startswith(prefix):
            return name
    if "must quote" in feedback:
        return "request_quote_mismatch"
    return "other_contract_correction"


def outcome(text):
    match = re.search(r"<proposal>\s*(.*?)\s*</proposal>", text, re.S)
    try:
        packet = json.loads(match.group(1) if match else text)
    except (ValueError, TypeError):
        return "unparseable_output", None
    if not isinstance(packet, dict):
        return "non_object_output", None
    rejection = packet.get("rejection")
    if isinstance(rejection, dict):
        return "rejection:" + str(rejection.get("reason", "missing_reason")), rejection
    return "non_rejection_packet", None


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def analyze(root, usage_path):
    entries = []
    buckets = []
    corrections = []
    snapshots = []
    for path in sorted(root.glob("*/logs/QueryGen/**/*.json")):
        document = json.loads(path.read_text())
        is_snapshot = "in_progress" in path.relative_to(root).parts
        target = snapshots if is_snapshot else entries
        for bucket, group in document.items():
            if not bucket.startswith("ProposeAgent:") or not isinstance(group, list):
                continue
            phase = bucket.split(":")[1]
            for index, entry in enumerate(group):
                result, rejection = outcome(entry.get("output", ""))
                usage = entry.get("usage") or {}
                row = {
                    "path": str(path), "folder": path.relative_to(root).parts[0],
                    "phase": phase, "bucket": bucket, "entry": index,
                    "outcome": result, "total_tokens": usage.get("total_tokens", 0),
                    "requests": usage.get("requests", 0),
                    "evidence_sha256": digest(normalized(rejection.get("evidence", ""))) if rejection else None,
                }
                target.append(row)
                if is_snapshot:
                    continue
                if index:
                    corrections.append({
                        **row, "class": correction(entry.get("input", "")),
                        "previous_entry": index - 1,
                        "previous_tokens": group[index - 1].get("usage", {}).get("total_tokens", 0),
                    })
            if not is_snapshot and group:
                buckets.append({**entries[-1], "entries": len(group),
                                "bucket_tokens": sum(e.get("usage", {}).get("total_tokens", 0) for e in group)})

    with usage_path.open(newline="") as stream:
        usage = list(csv.DictReader(stream))
    denominator = sum(int(r["total_tokens"]) for r in usage)
    query_tokens = sum(int(r["total_tokens"]) for r in usage if r["stage"] == "QueryGen")
    propose_tokens = sum(r["total_tokens"] for r in entries)
    appendix_propose = sum(int(r["total_tokens"]) for r in usage if r["stage"] == "QueryGen" and r["agent"] == "ProposeAgent")
    assert propose_tokens == appendix_propose, (propose_tokens, appendix_propose)
    appendix_keys = {(str(Path(r["path"]).resolve()), r["bucket"], int(r["entry"])) for r in usage if r["stage"] == "QueryGen" and r["agent"] == "ProposeAgent"}
    assert appendix_keys == {(str(Path(r["path"]).resolve()), r["bucket"], r["entry"]) for r in entries}

    def aggregate(rows, key, token_key):
        groups = defaultdict(list)
        for row in rows:
            groups[row[key]].append(row)
        return [{"class": name, "count": len(group),
                 "tokens": sum(r[token_key] for r in group),
                 "propose_token_share": sum(r[token_key] for r in group) / propose_tokens,
                 "all_finalized_token_share": sum(r[token_key] for r in group) / denominator}
                for name, group in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))]

    rejected = [r for r in entries if r["outcome"].startswith("rejection:")]
    phase_reasons = defaultdict(list)
    exact = Counter()
    for row in rejected:
        phase_reasons[row["folder"], row["phase"], row["outcome"]].append(row)
        exact[row["folder"], row["phase"], row["outcome"], row["evidence_sha256"]] += 1
    repeated = [r for group in phase_reasons.values() for r in group[1:]]
    correction_seen = set()
    repeated_corrections = []
    for row in corrections:
        key = row["path"], row["bucket"], row["class"]
        if key in correction_seen:
            repeated_corrections.append(row)
        correction_seen.add(key)
    return {
        "denominators": {"finalized_all_tokens": denominator, "finalized_querygen_tokens": query_tokens,
                         "finalized_propose_tokens": propose_tokens,
                         "propose_entries": len(entries), "propose_buckets": len(buckets),
                         "finalized_files": len({r["path"] for r in entries}),
                         "requests_recorded": sum(r["requests"] for r in entries),
                         "correction_edges": len(corrections), "explicit_rejection_entries": len(rejected)},
        "output_classes": aggregate(entries, "outcome", "total_tokens"),
        "bucket_last_output_classes": aggregate(buckets, "outcome", "bucket_tokens"),
        "correction_classes": aggregate(corrections, "class", "previous_tokens"),
        "repeated_correction_classes_within_bucket": aggregate(repeated_corrections, "class", "previous_tokens"),
        "repeated_reason_across_phase_buckets": aggregate(repeated, "outcome", "total_tokens"),
        "repeated_reason_sequences": [group for group in phase_reasons.values() if len(group) > 1],
        "exact_reason_evidence_duplicate_entries_beyond_first": sum(n - 1 for n in exact.values()),
        "snapshots_excluded": {"files": len({r["path"] for r in snapshots}), "propose_entries": len(snapshots),
                               "propose_tokens_raw_not_deduplicated": sum(r["total_tokens"] for r in snapshots)},
        "entries": entries,
        "corrections": corrections,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usage", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and (args.output.resolve().is_relative_to(args.root.resolve()) or args.output.resolve() == args.usage.resolve()):
        parser.error("output must not overwrite raw input or the usage appendix")
    result = json.dumps(analyze(args.root, args.usage), indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
