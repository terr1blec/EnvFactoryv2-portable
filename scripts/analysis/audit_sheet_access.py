"""Bounded, read-only HR entry-path audit of the pinned limited_zapier simulator.

Never reads assertions or enumerates state. Probe code gets public text, the
available tool names and a restricted invoker. A miss is not an impossibility proof.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re


SHEET = "google_sheets_get_spreadsheet_by_id"
EMAIL = "gmail_find_email"
SLACK = ("slack_find_message_in_channel", "slack_find_message")
ALLOW = frozenset((SHEET, EMAIL, *SLACK))
HANDLE = re.compile(
    r"(?:spreadsheets/d/|(?:spreadsheet|workbook|sheet)[_ -]?(?:id|key)[\"']?\s*[:=]\s*[\"']?)"
    r"([a-z0-9_-]{3,128})|\b((?:spreadsheet|sheets?|ss|workbook)[-_][a-z0-9_-]{2,100})\b"
    r"|\b((?=[a-z0-9_-]*[0-9])[a-z0-9_-]{24,100})\b", re.I,
)


def handles(text):
    for match in HANDLE.finditer(text):
        yield next(v for v in match.groups() if v is not None)


def probe(public, menu, invoke, budget=50):
    stats, checked = Counter(), set()

    def run(name, **kwargs):
        if name not in ALLOW or name not in menu or stats["calls"] >= budget:
            raise ValueError("Disallowed tool or budget exceeded")
        stats["calls"] += 1
        return invoke(name, **kwargs)

    def try_ids(text):
        for identifier in handles(text):
            if identifier in checked or stats["calls"] >= budget:
                continue
            checked.add(identifier)
            stats["candidate_lookups"] += 1
            result = run(SHEET, spreadsheet_id=identifier, includeGridData=False)
            if result.get("success") and result.get("spreadsheet"):
                return True
        return False

    if SHEET not in menu:
        return "no_sheet_tool", stats
    if try_ids(public):
        return "prompt", stats
    if EMAIL in menu and stats["calls"] < budget:
        result = run(EMAIL, query="", max_results=50, format="full")
        stats["email_probed"] += 1
        stats["email_nonempty"] += bool(result.get("messages"))
        stats["email_has_more"] += bool(result.get("has_more"))
        if try_ids(json.dumps(result.get("messages") or [], ensure_ascii=False)):
            return "email", stats
    for name in SLACK:
        if name not in menu:
            continue
        stats["slack_probed"] = 1
        for keyword in ("docs.google.com", "spreadsheet", "sheet", "tracker", "workbook"):
            if stats["calls"] >= budget:
                break
            result = run(name, query=keyword)
            if result.get("success"):
                stats["slack_nonempty"] = 1
                if try_ids(json.dumps(result, ensure_ascii=False)):
                    return "slack", stats
    return "not_found", stats


def sandbox(row, tools):
    from automationbench.runner import WorldState, strip_none_values

    info = json.loads(row["info"])
    menu = frozenset(info["zapier_tools"])
    world = WorldState(**strip_none_values(info["initial_state"]))
    before = world.model_dump(mode="json")

    def invoke(name, **kwargs):
        if name not in ALLOW & menu:
            raise ValueError("This tool is not available to the probe")
        return json.loads(tools[name](world, **kwargs))

    public = "\n".join(m["content"] for m in row["prompt"])
    route, stats = probe(public, menu, invoke)
    if before != world.model_dump(mode="json"):
        raise RuntimeError("Unexpected side effect during read-only probe")
    return dict(route=route, **stats)


def main():
    from automationbench.domains import get_domain_dataset
    from automationbench.runner import ALL_TOOLS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.limit <= 100:
        parser.error("Use 1 to 100 publicly prompted HR cases")
    tools = {f.__name__: f for f in ALL_TOOLS if f.__name__ in ALLOW}
    routes, counts = Counter(), Counter()
    with args.out.open("x") as stream:
        for i, row in enumerate(get_domain_dataset("hr")):
            if i >= args.limit:
                break
            result = sandbox(row, tools)
            stream.write(json.dumps(dict(index=i, **result)) + "\n")
            routes[result.pop("route")] += 1
            counts.update(result)
    print(dict(routes), dict(counts))


if __name__ == "__main__":
    main()
