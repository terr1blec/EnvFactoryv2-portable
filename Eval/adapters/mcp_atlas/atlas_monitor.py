from adapters.mcp_atlas.proxy_recovery import LOCAL, chunks, cohorts_for, scan, scan_advisories, scores, stats
from lib.run_meta import write_json


def inspect_attempts(work, selected):
    attempts = {p.name for p in (work / "attempts").glob("*")}
    if attempts - selected.keys():
        raise ValueError("Atlas attempted tasks outside the frozen selection")
    hits = scan(work, selected, attempts)
    if hits:
        write_json(work / "hard-proxy-errors.json", hits)
        raise RuntimeError("Infrastructure errors in Atlas attempts")


def finish(work, selected):
    rows = scores(chunks(work))
    if rows.keys() != selected.keys():
        raise ValueError("Incomplete Atlas native claim scores")
    cohorts = cohorts_for(work.parent, selected)
    write_json(work / "aligned-summary.json", {k: stats(rows, ids) for k, ids in cohorts.items()})
    local = {k for k, row in selected.items() if set(row["services"]) <= LOCAL}
    direct = {k for k, row in selected.items() if "proxy" not in row["routes"].values()}
    groups = {"Local-Deterministic": local, "Live-External-API": selected.keys() - local,
              "Direct-Only": direct, "Proxy-Dependent": selected.keys() - direct}
    write_json(work / "server-split-summary.json", dict(complete=True, scored=len(rows),
               soft_advisory_tasks=sorted(scan_advisories(work, selected, rows)),
               groups={k: {c: stats(rows, ids & subset) for c, subset in cohorts.items()}
                       for k, ids in groups.items()}))
