"""Stage and publish the targeted MCP-Atlas proxy recovery."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
import re
import shutil
from statistics import mean
import time


ARCHIVE = "pre-proxy-recovery"
RECOVERY = "proxy-recovery"
LOCAL = {
    "calculator", "cli-mcp-server", "desktop-commander", "filesystem", "git",
    "memory", "mcp-code-executor", "mcp-server-code-runner",
}
HARD_ERRORS = {
    "synthetic_dns_address": re.compile(rb"\b224\.0\.0\.1\b"),
    "connection_refused": re.compile(rb"ECONNREFUSED|connection refused", re.I),
    "proxy_timeout": re.compile(
        rb"(?:Proxy CONNECT aborted"
        rb"|proxy[^\r\n]{0,120}(?:timed?\s*out|timeout)"
        rb"|(?:timed?\s*out|timeout)[^\r\n]{0,120}proxy)", re.I,
    ),
}
SOFT_ADVISORIES = {
    "model_context_budget": re.compile(rb"This model.s maximum context length is 262144 tokens", re.I),
    "context7_quota": re.compile(rb"context7[^\r\n]{0,300}(?:429|quota)|monthly quota", re.I),
    "mcp_client_timeout": re.compile(rb"MCPClientTimeoutError", re.I),
    "proxied_fetch_connection_failure": re.compile(
        rb"Failed to fetch[^\r\n]{0,500}due to a connection issue", re.I,
    ),
    "met_museum_410": re.compile(
        rb"Error searching museum objects: Error: HTTP error! status: 410", re.I,
    ),
    "github_rate_limit": re.compile(
        rb"API rate limit exceeded|secondary rate limit", re.I,
    ),
    "notion_http_403": re.compile(
        rb"notion-mcp-server[^\r\n]{0,200}403|Error in http client[^\r\n]{0,120}status code 403", re.I,
    ),
}
ERRORS = HARD_ERRORS



def read(path):
    return json.loads(path.read_text())


def write(path, value):
    tmp = path.with_name(f".{path.name}.next")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def _attempt_log_paths(run, task_id):
    """Return infrastructure logs only; exclude logs/server_*.log (which embeds model reasoning)."""
    task_attempts = run / "attempts" / task_id
    return sorted([
        *task_attempts.glob("*/mcp.log"),
        *task_attempts.glob("*/harness.log"),
        *task_attempts.glob("*/receipt.json"),
    ])


def scan_attempts(run, task_id, routes, include_soft=False):
    paths = _attempt_log_paths(run, task_id)
    proxy_servers = [re.escape(server.encode()) for server, route in routes.items() if route == "proxy"]
    tool_timeout = re.compile(
        rb"Failed to call tool ['\"]?(?:" + b"|".join(proxy_servers)
        + rb")_[\w.-]+[^\r\n]{0,120}(?:ETIMEDOUT|MCPClientTimeoutError|timed out)", re.I
    ) if (include_soft and proxy_servers) else None
    patterns = {**HARD_ERRORS, **SOFT_ADVISORIES} if include_soft else HARD_ERRORS
    evidence = {}
    for path in paths:
        data = path.read_bytes()
        signatures = [
            kind for kind, pattern in patterns.items()
            if (kind != "proxied_fetch_connection_failure" or routes.get("fetch") == "proxy")
            and pattern.search(data)
        ]
        if tool_timeout and tool_timeout.search(data):
            signatures.append("proxied_tool_timeout")
        if signatures:
            evidence[str(path.relative_to(run))] = signatures
    return task_id, evidence


def scan(run, selected, task_ids, include_soft=False):
    with ThreadPoolExecutor(max_workers=12) as pool:
        return {
            task_id: evidence
            for task_id, evidence in pool.map(
                lambda tid: scan_attempts(run, tid, selected[tid]["routes"], include_soft=include_soft),
                sorted(task_ids),
            )
            if evidence
        }


def scan_advisories(run, selected, task_ids):
    return scan(run, selected, task_ids, include_soft=True)


def chunks(run):
    return {
        path.parent.name: read(path)
        for path in sorted((run / "scoring").glob("chunk-*/scores.json"))
    }


def scores(by_chunk):
    result = {}
    for rows in by_chunk.values():
        assert not (result.keys() & rows.keys()), "Duplicate native claim scores"
        result.update(rows)
    return result


def stats(rows, ids):
    return {
        "n": len(ids),
        "mean": mean(float(rows[key]["coverage_score"]) for key in sorted(ids)) if ids else None,
    }


def retire_failed(work, selected):
    """Preserve infrastructure failures, then allow native resume to replay only affected tasks."""
    pending = work / "network-retry.json"
    if not pending.exists():
        hits = scan(work, selected, {p.name for p in (work / "attempts").glob("*")})
        if not hits:
            return
        write(pending, {"archive": "network-retry-" + str(time.time_ns()), "hits": hits})
    transaction = read(pending)
    archive = work / transaction["archive"]
    archive.mkdir(exist_ok=True)
    affected = set(transaction["hits"])
    for task in affected:
        for path in (work / "tasks" / (task + ".json"), work / "attempts" / task):
            dest = archive / path.relative_to(work)
            if path.exists():
                dest.parent.mkdir(exist_ok=True)
                path.rename(dest)
    for path in (work / "scoring").glob("chunk-*/scores.json"):
        rows = read(path)
        if affected & rows.keys():
            dest = archive / path.relative_to(work)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(path, dest)
            write(path, {k: v for k, v in rows.items() if k not in affected})
    pending.replace(archive / "network-retry.json")


def copy_tree(source, dest):
    shutil.copytree(source, dest, copy_function=os.link, symlinks=True)


def stage(atlas, variant, selected):
    live = atlas / variant
    archive = live / ARCHIVE
    recovery = atlas / RECOVERY / "work"
    work = recovery / variant
    if work.exists():
        assert (work / "staged.json").is_file(), f"Inspect interrupted staging in {work}"
        return read(archive / "affected-task-ids.json")

    previous = chunks(live)
    assert scores(previous).keys() == selected.keys() and len(selected) == 197
    assert {p.stem for p in (live / "tasks").glob("*.json")} == selected.keys()
    if not archive.exists():
        evidence = scan(live, selected, selected, include_soft=True)
        assert evidence, "No affected tasks found in old attempt logs"
        pending_archive = live / f".{ARCHIVE}.next"
        pending_archive.mkdir()
        for field in ("tasks", "attempts"):
            (pending_archive / field).mkdir()
        for task_id in evidence:
            os.link(live / "tasks" / f"{task_id}.json", pending_archive / "tasks" / f"{task_id}.json")
            copy_tree(live / "attempts" / task_id, pending_archive / "attempts" / task_id)
        copy_tree(live / "scoring", pending_archive / "scoring")
        for name in ("aligned-summary.json", "summary.json", "model_outputs.csv"):
            os.link(live / name, pending_archive / name)
        write(pending_archive / "affected-task-ids.json", sorted(evidence))
        write(pending_archive / "network-evidence.json", evidence)
        pending_archive.rename(archive)

    affected = set(read(archive / "affected-task-ids.json"))
    recovery.mkdir(exist_ok=True)
    pending_work = recovery / f".{variant}.next"
    (pending_work / "tasks").mkdir(parents=True)
    for task_id in selected.keys() - affected:
        os.link(live / "tasks" / f"{task_id}.json", pending_work / "tasks" / f"{task_id}.json")
    for chunk, rows in previous.items():
        path = pending_work / "scoring" / chunk / "scores.json"
        path.parent.mkdir(parents=True)
        write(path, {key: value for key, value in rows.items() if key not in affected})
    write(pending_work / "staged.json", {"affected": len(affected)})
    pending_work.rename(work)
    return sorted(affected)


def publish_tree(staged, live, backup):
    if live.exists() and not backup.exists():
        live.rename(backup)
    if not live.exists():
        tmp = live.with_name(f".{live.name}.next")
        copy_tree(staged, tmp)
        tmp.rename(live)


def publish_file(staged, live):
    tmp = live.with_name(f".{live.name}.next")
    os.link(staged, tmp)
    tmp.replace(live)


def cohorts_for(atlas, selected):
    from lib.paths import P
    original_csv = P.runtime / "atlas/original.csv"
    csv.field_size_limit(1 << 27)
    with original_csv.open(newline="") as handle:
        original = {row["TASK"] for row in csv.DictReader(handle)}
    assert len(original) == 93 and original <= selected.keys()
    return {"all": set(selected), "original": original, "available": selected.keys() - original}


def breakdown(variant, selected, cohorts, affected, before, after=None, evidence=None, advisories=None):
    local = {key for key, row in selected.items() if set(row["services"]) <= LOCAL}
    direct_only = {key for key, row in selected.items() if "proxy" not in row.get("routes", {}).values()}
    groups = {
        "Local-Deterministic": local,
        "Live-External-API": selected.keys() - local,
    }
    route_groups = {
        "Direct-Only": direct_only,
        "Proxy-Dependent": selected.keys() - direct_only,
    }
    result = {
        "variant": variant,
        "status": "awaiting_recovery" if after is None else "complete",
        "classification": "The frozen menu is live if any enabled MCP service depends on an external API or network service.",
        "local_servers": sorted(LOCAL),
        "task_counts_by_server": Counter(server for t in selected.values() for server in t["services"]),
        "groups": {},
        "route_groups": {},
        "affected_task_ids": sorted(affected),
        "network_verification": None if evidence is None else {
            "checked": len(affected),
            "remaining_signature_tasks": sorted(evidence),
            "soft_advisory_tasks": sorted(advisories or {}),
        },
    }
    for key_name, mapping in (("groups", groups), ("route_groups", route_groups)):
        for group, group_ids in mapping.items():
            result[key_name][group] = {
                label: {
                    "before": stats(before, ids & group_ids),
                    "after": stats(after, ids & group_ids) if after is not None else None,
                    "recovered_only": {
                        "before": stats(before, ids & group_ids & affected),
                        "after": stats(after, ids & group_ids & affected) if after is not None else None,
                    },
                }
                for label, ids in cohorts.items()
            }
    return result


def publish(atlas, variant, selected):
    live = atlas / variant
    archive = live / ARCHIVE
    work = atlas / RECOVERY / "work" / variant
    affected = set(read(archive / "affected-task-ids.json"))
    before = scores(chunks(archive))
    after = scores(chunks(work))
    assert before.keys() == after.keys() == selected.keys()
    assert {p.name for p in (work / "attempts").iterdir()} == affected
    assert all(before[key] == after[key] for key in selected.keys() - affected)
    assert read(work / "summary.json")["complete"]
    evidence = scan(work, selected, affected, include_soft=False)
    advisories = scan_advisories(work, selected, affected)
    write(work / "network-verification.json", {
        "checked_tasks": sorted(affected),
        "errors": evidence,
        "soft_advisories": advisories,
    })
    if any("synthetic_dns_address" in signatures
           for paths in evidence.values() for signatures in paths.values()):
        raise RuntimeError(f"224.0.0.1 still appears in new attempts: {sorted(evidence)}")
    cohorts = cohorts_for(atlas, selected)
    assert read(work / "aligned-summary.json") == {label: stats(after, ids) for label, ids in cohorts.items()}
    write(work / "server-split-summary.json", breakdown(variant, selected, cohorts, affected, before, after, evidence, advisories))

    backup = work / ("previous-live" if not (work / "previous-live").exists() else f"previous-live-{int(time.time())}")
    (backup / "attempts").mkdir(parents=True, exist_ok=True)
    for task_id in sorted(affected):
        publish_tree(work / "attempts" / task_id, live / "attempts" / task_id, backup / "attempts" / task_id)
        publish_file(work / "tasks" / f"{task_id}.json", live / "tasks" / f"{task_id}.json")
    publish_tree(work / "scoring", live / "scoring", backup / "scoring")
    for name in ("model_outputs.csv", "summary.json", "server-split-summary.json", "aligned-summary.json"):
        publish_file(work / name, live / name)
    print(variant, len(affected), "recovered", read(live / "aligned-summary.json"), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("stage", "baseline", "publish"))
    parser.add_argument("atlas", type=Path)
    parser.add_argument("variant")
    args = parser.parse_args()
    from lib.paths import P, beneath
    from lib.config import name
    beneath(args.atlas, P.runs)
    name(args.variant)
    selected = {row["task_id"]: row for row in read(P.runtime / "atlas/selection.json")["selected"]}
    if args.mode == "stage":
        affected = stage(args.atlas, args.variant, selected)
        print(args.variant, len(affected), "affected tasks staged", flush=True)
    elif args.mode == "baseline":
        live = args.atlas / args.variant
        path = live / "server-split-summary.json"
        if not path.exists():
            archive = live / ARCHIVE
            affected = set(read(archive / "affected-task-ids.json"))
            before = scores(chunks(archive))
            cohorts = cohorts_for(args.atlas, selected)
            assert before.keys() == selected.keys()
            write(path, breakdown(args.variant, selected, cohorts, affected, before))
    else:
        publish(args.atlas, args.variant, selected)


if __name__ == "__main__":
    main()
