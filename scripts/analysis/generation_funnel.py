"""Count closed generation jobs separately from provider requests and accepted graders.

Use the launcher's progress journal as the completion boundary. Request seconds
can overlap, and neither request counts nor reported usage represent model cost.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics


def stats(requests):
    latencies = sorted(q["duration_seconds"] for q in requests if q["outcome"] == "ok")
    known = [r["usage"] for r in requests if r["usage_status"] == "reported"]
    return dict(requests=len(requests), outcomes=Counter(q["outcome"] for q in requests),
                errors=Counter(q["error_type"] for q in requests if q["outcome"] == "error"),
                reported=len(known), reported_completion=sum(u["completion_tokens"] for u in known),
                request_seconds=round(sum(q["duration_seconds"] for q in requests), 2),
                ok_p50=round(statistics.median(latencies), 2) if latencies else None,
                ok_p95=round(latencies[math.ceil(.95 * len(latencies)) - 1], 2) if latencies else None)


def breakdown(records, key):
    by_key = defaultdict(list)
    for q in records:
        by_key[q[key]].append(q)
    return {k: stats(v) for k, v in sorted(by_key.items())}


def hour(request):
    dt = datetime.fromisoformat(request["started_at"])
    if dt.tzinfo is None:
        raise ValueError("Missing provider time zone")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00Z")


def request_overlap(jobs, requests):
    """Union within each job, never across simultaneous worlds or resumed runs.

    A model role may dominate summed request time only because its calls overlap.
    Separate its exclusive intervals from intervals shared with other roles.
    Neither identifies the dependency graph or predicts savings.
    """
    by_job, completed = defaultdict(list), defaultdict(list)
    for r in requests:
        if jobs[r["job"]].get("resumed"):
            continue
        when = datetime.fromisoformat(r["started_at"])
        if when.tzinfo is None:
            raise ValueError("Missing provider time zone")
        start = when.timestamp()
        seconds = r["duration_seconds"]
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Invalid request duration")
        by_job[r["job"]].extend(((start, r["agent"], 1), (start + seconds, r["agent"], -1)))
        if r["outcome"] == "ok":
            completed[r["job"]].append((start + seconds, seconds))
    buckets = {}
    early = defaultdict(Counter)
    for job, events in by_job.items():
        record = jobs[job]
        group = "timeout" if record["reason"] == "batch_timeout" else "other"
        # Fixed diagnostic cut, not a reason to drop a job or change a deadline.
        first = [seconds for _, seconds in sorted(completed[job])[:6]]
        band = "under_six" if len(first) < 6 else "ge90" if statistics.median(first) >= 90 else "lt90"
        early[band].update(jobs=1, timeouts=int(group == "timeout"),
                           productive=int(record["qualified_graders"] > 0), qualified=record["qualified_graders"])
        result = buckets.setdefault(group, dict(jobs=0, job_seconds=0., union_seconds=0., mixed_seconds=0.,
                                                 exclusive_by_agent=Counter(), single_by_agent=Counter()))
        result["jobs"] += 1
        result["job_seconds"] += record["elapsed_s"]
        active = Counter()
        previous = None
        for t, agent, delta in sorted(events):
            if active and t > previous:
                span = t - previous
                result["union_seconds"] += span
                if len(active) == 1:
                    role, = active
                    result["exclusive_by_agent"][role] += span
                    if active[role] == 1:
                        result["single_by_agent"][role] += span
                else:
                    result["mixed_seconds"] += span
            active[agent] += delta
            if not active[agent]:
                del active[agent]
            previous = t
    for result in buckets.values():
        for field in ("job_seconds", "union_seconds", "mixed_seconds"):
            result[field] = round(result[field], 2)
        for field in ("exclusive_by_agent", "single_by_agent"):
            result[field] = {k: round(v, 2) for k, v in result[field].items()}
    return dict(excluded_resumed=sum(bool(j.get("resumed")) for j in jobs.values()),
                no_requests=sum(not j.get("resumed") and k not in by_job for k, j in jobs.items()),
                first_six_ok_p50_seconds=early, groups=buckets)


def _boundary(root, prefix, receipt):
    n = receipt["journal_bytes"]
    if (receipt["root"] != root.name or type(n) is not int or not 0 <= n <= len(prefix)
            or (n and prefix[n - 1] != 10)
            or hashlib.sha256(prefix[:n]).hexdigest() != receipt["journal_sha256"]):
        raise ValueError("Journal prefix does not match the saved boundary")
    return n


def summarize(root, *, after=None, through=None):
    journal = (root / "progress.jsonl").read_bytes()
    # An active writer may have an incomplete last append.
    prefix = journal[:journal.rfind(b"\n") + 1]
    if through is not None:
        prefix = prefix[:_boundary(root, prefix, through)]
    start = _boundary(root, prefix, after) if after is not None else 0
    # Use append order, not launch time or an unzoned, rounded wall clock.
    # Detect repeated job IDs even across the cutoff.
    previous = [json.loads(line)["job_id"] for line in prefix[:start].splitlines()]
    if len(set(previous)) != len(previous):
        raise ValueError("Duplicate prior job")
    previous = set(previous)
    jobs, requests, runs = {}, {}, {}
    retry_reasons = Counter()
    for line in prefix[start:].splitlines():
        event = json.loads(line)
        job = event["job_id"]
        directory = Path(event["out_dir"]).resolve()
        if (job in previous or job in jobs or directory.parent != root.resolve() or directory.name != job
                or not 0 <= event["qualified_graders"] <= event["valid_tasks"]):
            raise ValueError("Duplicate, misplaced or inconsistent closed job")
        status, = directory.glob("*/status.json")
        record = json.loads(status.read_bytes())
        jobs[job] = dict(event, reason=record["reason_code"] or record["outcome"])
        found = False
        for path in status.parent.glob("**/logs/*/*.json"):
            for item in json.loads(path.read_bytes()).get("_telemetry", ()):
                if item["kind"] != "agent_run":
                    continue
                found = True
                rid = item["run_id"]
                if rid in runs:
                    if runs[rid] != (job, item):
                        raise ValueError("Conflicting run id")
                    continue
                runs[rid] = (job, item)
                retry_reasons.update(item.get("retries", {}))
                for q in item["requests"]:
                    entry = dict(q, agent=item["agent"], cluster=event["cluster"], hour=hour(q), run=rid, job=job)
                    if requests.setdefault(q["request_id"], entry) != entry:
                        raise ValueError("Conflicting request id")
        jobs[job]["observed"] = found
    closed = list(jobs.values())
    req = list(requests.values())
    return dict(root=root.name, journal_bytes=len(prefix), journal_sha256=hashlib.sha256(prefix).hexdigest(),
                after_bytes=start, after_sha256=hashlib.sha256(prefix[:start]).hexdigest(),
                closed=len(closed), missing_telemetry=sum(not j["observed"] for j in closed),
                last_finish=max((j["finished_at"] for j in closed), default=None),
                valid=sum(j["valid_tasks"] for j in closed), qualified=sum(j["qualified_graders"] for j in closed),
                jobs_with_qualified=sum(j["qualified_graders"] > 0 for j in closed),
                timed_out_with_qualified=sum(j["reason"] == "batch_timeout" and j["qualified_graders"] > 0
                                             for j in closed),
                sum_job_hours=round(sum(j["elapsed_s"] for j in closed) / 3600, 3),
                closure=Counter(j["reason"] for j in closed), retries=retry_reasons,
                request_overlap=request_overlap(jobs, req),
                provider=stats(req), by_agent=breakdown(req, "agent"), by_cluster=breakdown(req, "cluster"),
                by_start_utc=breakdown(req, "hour"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", type=Path, nargs="+")
    parser.add_argument("--after", type=Path, help="Only jobs closed after this saved journal prefix")
    parser.add_argument("--through", type=Path, help="Stop at this saved journal prefix (inclusive)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    def boundaries(path):
        if path is None:
            return dict.fromkeys(root.name for root in args.roots)
        rows = json.loads(path.read_bytes())
        saved = {r["root"]: r for r in rows}
        if len(rows) != len(saved) or set(saved) != {r.name for r in args.roots}:
            parser.error("Saved journal roots must match the requested roots")
        return saved

    if len({r.name for r in args.roots}) != len(args.roots):
        parser.error("Expected distinct root names")
    after, through = boundaries(args.after), boundaries(args.through)
    report = [summarize(root, after=after[root.name], through=through[root.name]) for root in args.roots]
    with args.out.open("x") as target:
        json.dump(report, target, indent=2, sort_keys=True, allow_nan=False)
    for run in report:
        print(run["root"], run["closed"], run["valid"], run["qualified"], run["closure"])
