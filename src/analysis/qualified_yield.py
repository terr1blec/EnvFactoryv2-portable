"""Offline qualified-task accounting. Never invokes a model or modifies source evidence."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from src.utils.telemetry import usage, cost, parse_prices


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))


def load(path):
    return decode(Path(path).read_bytes())


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def summarize(requests, inventory_complete):
    observed = Counter()
    missing, durations, amounts = 0, [], defaultdict(float)
    priced_count = 0
    for request in requests:
        used = request.get("usage") or {}
        parsed = usage(*(used.get(key) for key in ("prompt_tokens", "completion_tokens", "cache_hit_tokens", "reasoning_tokens"))) or {}
        complete = all(parsed.get(key) is not None for key in ("prompt_tokens", "completion_tokens"))
        missing += not complete
        for key, value in parsed.items():
            if value is not None:
                observed[key] += value
        if complete:
            observed["total_tokens"] += parsed["prompt_tokens"] + parsed["completion_tokens"]
        if number(request.get("duration_seconds")):
            durations.append(request["duration_seconds"])
        price = request.get("price")
        amount = cost(price, parsed.get("prompt_tokens"), parsed.get("cache_hit_tokens"), parsed.get("completion_tokens"))
        if amount is not None:
            amounts[price["currency"]] += amount
            priced_count += 1
    covered = bool(requests) and not missing and inventory_complete
    return {"requests": len(requests), "failed_requests": sum(r.get("outcome") != "ok" for r in requests),
            "requests_missing_usage": missing, "usage_coverage": ratio(len(requests) - missing, len(requests)),
            "inventory_complete": inventory_complete, "observed_tokens": dict(observed),
            "total_tokens": observed["total_tokens"] if covered else None,
            "request_seconds_sum": sum(durations) if len(durations) == len(requests) and requests else None,
            "observed_cost_by_currency": dict(amounts),
            "cost_by_currency": dict(amounts) if covered and priced_count == len(requests) else None}


def labels(candidates, producers):
    ids, clusters, artifacts, decisions = set(), {}, {}, Counter()
    for candidate in candidates:
        identity = candidate["id"]
        if not isinstance(identity, str) or not identity or identity in ids:
            raise ValueError("Candidate IDs must be unique and nonempty")
        ids.add(identity)
        if not sha(candidate.get("artifact_sha256")) or not sha(candidate.get("cluster_sha256")):
            raise ValueError("Each candidate needs artifact and dedup-cluster SHA256 identities")
        artifact, cluster = candidate["artifact_sha256"], candidate["cluster_sha256"]
        if artifact in artifacts and artifacts[artifact] != cluster:
            raise ValueError("Identical artifacts assigned different dedup clusters")
        artifacts[artifact] = cluster
        if type(candidate.get("complete")) is not bool or candidate.get("decision") not in ("accept", "reject", "unresolved"):
            raise ValueError("Invalid candidate completeness or pipeline decision")
        label = candidate.get("label") or {}
        verdict = label.get("verdict", "unjudged")
        if verdict not in ("qualified", "bad", "unjudged", "protocol_error"):
            raise ValueError("Invalid independent verdict")
        if verdict in ("qualified", "bad"):
            if (label.get("independent") is not True or label.get("blinded") is not True
                    or not isinstance(label.get("reviewer"), str) or not label["reviewer"]
                    or label["reviewer"] in producers or not sha(label.get("evidence_sha256"))
                    or label.get("artifact_sha256") != candidate["artifact_sha256"]):
                raise ValueError("Independent blinded label must bind reviewer, evidence and exact artifact")
        if verdict == "qualified" and not candidate["complete"]:
            raise ValueError("An incomplete artifact cannot be independently qualified")
        decisions[verdict] += 1
        if verdict in ("qualified", "bad"):
            decisions[f"{verdict}_{candidate['decision']}"] += 1
            cluster = candidate["cluster_sha256"]
            if cluster in clusters and clusters[cluster] != verdict:
                raise ValueError("Conflicting independent labels within a dedup cluster")
            clusters[cluster] = verdict
    qualified = {c["cluster_sha256"] for c in candidates if c["decision"] == "accept" and (c.get("label") or {}).get("verdict") == "qualified"}
    return {"candidates": len(candidates), "verdicts": dict(decisions),
            "unjudged": decisions["unjudged"], "protocol_errors": decisions["protocol_error"],
            "pipeline_decisions": dict(Counter(c["decision"] for c in candidates)),
            "independent_coverage": ratio(decisions["qualified"] + decisions["bad"], len(candidates)),
            "accepted_qualified_unique_observed": len(qualified),
            "bad_release": {"numerator": decisions["bad_accept"], "denominator": decisions["bad"],
                            "rate": ratio(decisions["bad_accept"], decisions["bad"])},
            "good_rejection": {"numerator": decisions["qualified_reject"], "denominator": decisions["qualified"],
                               "rate": ratio(decisions["qualified_reject"], decisions["qualified"])}}


def legacy_projection(raw, stage):
    data = decode(raw)
    fields = ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens", "cache_hit_tokens", "cache_miss_tokens", "total_tokens", "cost")
    records = []
    for bucket, entries in data.items():
        if bucket == "_telemetry":
            continue
        for entry in entries:
            used = entry.get("usage") or {}
            if "telemetry_schema" in used:
                if "_telemetry" not in data:
                    raise ValueError("Telemetry-backed summary without ledger")
                continue
            safe = {key: used[key] if number(used[key]) and (key == "cost" or type(used[key]) is int) else None
                    for key in fields if key in used}
            records.append({"agent": bucket.split(":")[0], "usage": safe})
    return {"format": "legacy-usage-projection-v1", "source_sha256": digest(raw), "stage": stage, "records": records}


def project_log(path, stage):
    """Strip all content except numeric legacy usage fields and agent names."""
    raw = Path(path).read_bytes()
    if "_telemetry" in decode(raw):
        raise ValueError("Projection accepts legacy logs only")
    return legacy_projection(raw, stage)


def build_report(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    manifest_raw = manifest_path.read_bytes()
    manifest = decode(manifest_raw)
    if manifest.get("schema") != 1 or manifest.get("cohort") not in ("heldout", "targeted", "stage_only"):
        raise ValueError("Expected schema 1 and explicit cohort")
    for field in ("baseline_revision", "protocol_version", "seed", "budget", "producers"):
        if field not in manifest:
            raise ValueError(f"Missing frozen field: {field}")
    if type(manifest.get("inventory_complete")) is not bool or type(manifest.get("candidate_inventory_complete")) is not bool:
        raise ValueError("Explicit request and candidate inventory completeness required")
    if (not isinstance(manifest["producers"], list) or not manifest["producers"]
            or any(not isinstance(p, str) or not p for p in manifest["producers"])):
        raise ValueError("Name generation and pipeline-review producers")
    for flag, evidence in (("inventory_complete", "inventory_evidence_sha256"),
                           ("candidate_inventory_complete", "candidate_inventory_evidence_sha256")):
        if manifest[flag] and not sha(manifest.get(evidence)):
            raise ValueError(f"{flag} requires frozen completeness evidence")
    prices = parse_prices(manifest.get("prices", {}))
    requests, runs, retries, sources, legacy, seen_files = {}, {}, {}, [], [], {}
    legacy_sources = {}
    def keep(table, identity, row):
        if not isinstance(identity, str) or not identity:
            raise ValueError("Missing telemetry identity")
        if identity in table and table[identity] != row:
            raise ValueError(f"Conflicting telemetry identity: {identity}")
        table[identity] = row
    for source in manifest["sources"]:
        path = (manifest_path.parent / source["path"]).resolve()
        raw = path.read_bytes()
        fingerprint = digest(raw)
        if fingerprint != source["sha256"]:
            raise ValueError(f"Source hash mismatch: {path.name}")
        role = source["role"]
        if role not in ("production", "evaluation"):
            raise ValueError("Source role must be production or evaluation")
        attribution = (role, source.get("stage"))
        if fingerprint in seen_files:
            if seen_files[fingerprint] != attribution:
                raise ValueError("Same source assigned conflicting cost roles or stages")
            continue
        seen_files[fingerprint] = attribution
        sources.append({"sha256": fingerprint, "role": role})
        data = decode(raw)
        if "_telemetry" in data:
            for run in data["_telemetry"]:
                if run.get("kind") == "retry":
                    keep(retries, run.get("event_id"), {**run, "role": role})
                    continue
                if run.get("kind") != "agent_run" or run.get("schema") != 1:
                    raise ValueError("Unsupported telemetry row")
                stage = run["stage"]
                keep(runs, run.get("run_id"), {**run, "role": role})
                for request in run["requests"]:
                    keep(requests, request.get("request_id"), {**request, "role": role, "stage": stage,
                         "run_id": run["run_id"]})
        projection = data if data.get("format") == "legacy-usage-projection-v1" else legacy_projection(raw, source.get("stage", "unknown"))
        original = projection.get("source_sha256")
        if not sha(original):
            raise ValueError("Projection needs its original source hash")
        sources[-1]["original_source_sha256"] = original
        evidence = {"role": role, "stage": projection["stage"], "records": projection["records"]}
        if original in legacy_sources:
            if legacy_sources[original] != evidence:
                raise ValueError("Conflicting legacy source projection or attribution")
            continue
        legacy_sources[original] = evidence
        for index, entry in enumerate(projection["records"]):
            legacy.append({"role": role, "stage": projection["stage"], "agent": entry["agent"],
                           "index": index, "usage": entry["usage"]})
    grouped = defaultdict(list)
    for request in requests.values():
        request["price"] = prices.get(request.get("model"))
        grouped[(request["role"], request["stage"])].append(request)
    totals = {}
    for role in ("production", "evaluation"):
        complete = manifest["inventory_complete"] and not any(x["role"] == role for x in legacy)
        totals[role] = summarize([r for r in requests.values() if r["role"] == role], complete)
    review = labels(manifest.get("candidates", []), manifest["producers"])
    count = review["accepted_qualified_unique_observed"]
    exact = (manifest["cohort"] != "stage_only" and manifest["candidate_inventory_complete"]
             and (not manifest.get("candidates") or review["independent_coverage"] == 1)
             and not any(c["decision"] == "unresolved" for c in manifest["candidates"]))
    tokens = totals["production"]["total_tokens"]
    qualified = count if exact else None
    reconciliation = None
    if manifest.get("reconciliation"):
        from src.eval.toolagent.reconcile import validate
        binding = manifest["reconciliation"]
        bundle = validate(load(manifest_path.parent / binding["snapshot"]), manifest_path.parent / binding["source"])
        reconciliation = {"payload_sha256": bundle["payload_sha256"], "summary": bundle["summary"],
                          "use": "Saved solver grades only; never independent task-quality labels"}
    legacy_groups = defaultdict(list)
    for row in legacy:
        legacy_groups[(row["role"], row["stage"], row["agent"])].append(row["usage"])
    legacy_summary = []
    for (role, stage, agent), rows in sorted(legacy_groups.items()):
        fields = ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens", "cost")
        legacy_summary.append({"role": role, "stage": stage, "agent": agent, "summary_rows": len(rows),
                               "observed": {field: sum(r[field] for r in rows if number(r.get(field))) for field in fields},
                               "missing_by_field": {field: sum(not number(r.get(field)) for r in rows) for field in fields},
                               "request_usage_coverage": None, "failed_requests": None, "seconds": None})
    return {"format": "qualified-yield-v1", "manifest_sha256": digest(manifest_raw),
            "frozen": {k: manifest[k] for k in ("baseline_revision", "protocol_version", "seed", "budget", "cohort")},
            "source_inventory": sources, "cost": totals,
            "stages": [{"role": role, "stage": stage, **summarize(rows, manifest["inventory_complete"] and not any(
                            x["role"] == role and x["stage"] in (stage, "unknown") for x in legacy))}
                       for (role, stage), rows in sorted(grouped.items())],
            "legacy_stage_observations": legacy_summary,
            "retry_events": len(retries), "agent_run_retries": dict(sum((Counter(r.get("retries", {})) for r in runs.values()), Counter())),
            "independent_review": review, "qualified_unique": qualified,
            "qualified_per_million_production_tokens": ratio(qualified * 1e6, tokens) if qualified is not None else None,
            "production_cost_per_qualified": {currency: ratio(amount, qualified) for currency, amount in totals["production"]["cost_by_currency"].items()}
                 if qualified is not None and totals["production"]["cost_by_currency"] is not None else None,
            "reconciliation": reconciliation,
            "limitations": ["Null means unknown, never zero. Observed token sums exclude missing usage.",
                            "Reasoning tokens are a completion subset and are not added again.",
                            "Legacy summaries are stage observations, not a complete request ledger.",
                            "Inventory completeness, dedup clusters and reviewer independence are audited attestations, not inferred facts.",
                            "Targeted cohorts are diagnostic only; no population extrapolation or weighted estimate is emitted."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, nargs="?")
    parser.add_argument("--project-log", type=Path)
    parser.add_argument("--stage")
    args = parser.parse_args()
    if args.project_log:
        if not args.stage or args.manifest:
            parser.error("--project-log requires --stage and no manifest")
        result = project_log(args.project_log, args.stage)
    else:
        if not args.manifest or args.stage:
            parser.error("Provide a manifest, or --project-log with --stage")
        result = build_report(args.manifest)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
