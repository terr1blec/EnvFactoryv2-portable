"""Audit delivery misses or final-step credit without exporting keys, values or answers."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from scripts.analysis.sft_coverage import rows
from scripts.sft.prepare_curriculum import index
from src.rewards.answer_delivery import diagnose_delivery_missing, evaluate_delivery, field_type
from src.rewards.grade_runtime import delivery_contract
from src.utils.hashing import sha256_json, sha256_text
from src.utils.trajectory import final_reply_text, normalize_trajectory


def disputed_tasks(receipts, delivery):
    """A disputed miss is not a clean negative. Keep the whole task out of controls."""
    gaps = index([delivery])
    expected = {k for k, r in receipts.items() if r["status"] == "verified" and r["term"] == "completed"
                and not r["constraints"] and not r["missed"] and r["collateral"] and r.get("delivery")}
    if expected != gaps.keys() or any(receipts[k]["success"] != g["passed"] for k, g in gaps.items()):
        raise ValueError("Incomplete delivery reconciliation")
    suspect = {t for (t, _), g in gaps.items() if g["scope_witness"]}
    suspect.update(t for (t, _), r in receipts.items() if r["status"] != "verified")
    return suspect


def scope_witness(contract, reply):
    """A verbatim passage passes the *whole* contract. Check for contradictions by hand."""
    seen = {reply.strip()}
    for kind, parts in (("line", reply.splitlines()), ("paragraph", re.split(r"\n\s*\n", reply))):
        for part in parts:
            part = part.strip()
            if not part or part in seen:
                continue
            seen.add(part)
            if evaluate_delivery(contract, part)["passed"]:
                return kind
    return None


def _reconcile(contract, reply, logged):
    report = evaluate_delivery(contract, reply)
    if report != logged:
        raise ValueError("Delivery report changed; review separately")
    declared = Counter()
    for entry in contract:
        for kind in entry["fields"].values():
            declared[field_type(kind)[0]] += len(entry["expected"])
    issues = [] if report["passed"] else diagnose_delivery_missing(contract, reply, limit=sum(declared.values()))
    missing = {(r["check"], r["assertion"], r["row"]) for r in issues}
    evidence = report["evidence"]
    if len(missing) != evidence["missing_count"]:
        raise ValueError("Incomplete field diagnostics")
    return report, declared, issues, missing


def diagnose(contract, reply, logged):
    report, declared, issues, missing = _reconcile(contract, reply, logged)
    evidence = report["evidence"]
    return dict(passed=report["passed"], missing_rows=len(missing), total_rows=evidence["total_rows"], declared=declared,
                scope_witness=scope_witness(contract, reply) if issues else None,
                absent=Counter(field_type(r["type"])[0] for r in issues),
                reason=Counter(r["reason"] for r in issues), fields=len(issues))


def claim_support(contract, reply, grade_report):
    """A matching answer string is not evidence that the requested effect occurred.

    Match each paid row to one observed row of its bound assertion. Other fields or
    extra rows may fail that assertion without contradicting the delivered facts.
    Alternative branches need manual review, never an inferred field rename.
    """
    from src.gen.grade_gen.helpers import _gg_same

    report, _, _, missing = _reconcile(contract, reply, grade_report["delivery"])
    items = grade_report["constraints"] + grade_report["subgoals"]
    checks = {item["id"]: item for item in items}
    if len(checks) != len(items):
        raise ValueError("Ambiguous evidence binding")
    support = Counter()
    for entry in contract:
        name, assertion = entry["check"], entry["assertion"]
        check = checks[name]
        evidence = check["evidence"]
        proof = evidence.get(assertion, {})
        observed = proof.get("observed")
        remaining = list(observed) if isinstance(observed, list) else []
        for i, target in enumerate(entry["expected"]):
            tag = target[entry["key"]] if entry["key"] else i
            if (name, assertion, tag) in missing:
                continue
            fields = entry["fields"]
            if not fields or target.keys() != fields.keys():
                raise ValueError("Invalid delivery projection")
            if evidence.get("_matched_branch"):
                support["alternate"] += 1
            elif not isinstance(observed, list):
                support["unbound"] += 1
            else:
                for j, row in enumerate(remaining):
                    if isinstance(row, dict) and all(k in row and _gg_same(row[k], target[k]) for k in fields):
                        remaining.pop(j)
                        support["observed" if check["passed"] and proof.get("passed") else "observed_partial"] += 1
                        break
                else:
                    support["unwitnessed"] += 1
    if support.total() != report["evidence"]["matched_rows"]:
        raise ValueError("Incomplete delivery reconciliation")
    return dict(support=support, hold_final=any(support[k] for k in ("alternate", "unbound", "unwitnessed")))


def audit(sources, receipts, *, final_credit=False):
    if final_credit:
        pending = {k: r for k, r in receipts.items() if r.get("final_gain", 0) > 0}
        if not pending or any(r["status"] != "verified" or r["term"] != "completed" for r in pending.values()):
            raise ValueError("Expected verified completed attempts with final credit")
    else:
        pending = {k: r for k, r in receipts.items() if r["status"] == "verified"
                   and r["term"] == "completed" and not r["constraints"] and not r["missed"]
                   and r["collateral"] and r.get("delivery") is not False}
    for source in sources:
        codes = {r["id"]: r["metadata"]["grade_fcn"] for r in rows(source)}
        for item in rows(source.parent / "attempts_k8.jsonl"):
            key = item["task_id"], item["replicate"]
            if key not in pending or item.get("error") or item["termination_reason"] != "completed":
                continue
            receipt = pending.pop(key)
            code, trajectory = codes[key[0]], item["executed_trajectory"]
            if (sha256_text(code) != receipt["grade_fcn_sha256"]
                    or sha256_json(trajectory, strict=True) != receipt["trajectory_sha256"]):
                raise ValueError(f"Mismatched frozen attempt {key}")
            contract = delivery_contract(code)
            reply = final_reply_text(normalize_trajectory(trajectory))
            if final_credit:
                report = item["grade_report"]
                if not contract or sha256_json(report, strict=True) != receipt["grade_report_sha256"]:
                    raise ValueError(f"Mismatched terminal evidence {key}")
                result = claim_support(contract, reply, report)
                if not result["support"]:
                    raise ValueError(f"No matched rows for final credit {key}")
                yield dict(task_id=key[0], rep=key[1], final_gain=receipt["final_gain"], **result)
                continue
            if not contract and not item.get("delivery") and receipt["success"]:
                continue
            result = diagnose(contract, reply, item["delivery"])
            if result["passed"] != receipt["success"]:
                raise ValueError(f"Delivery disagrees with replay: {key}")
            yield dict(task_id=key[0], rep=key[1], **result)
    if pending:
        raise ValueError(f"{len(pending)} delivery receipts missing from source")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--replays", nargs="+", required=True, type=Path)
    parser.add_argument("--final-credit", action="store_true", help="Audit paid final spans, including partial grades")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    records = list(audit(args.inputs, index(args.replays), final_credit=args.final_credit))
    with args.out.open("x") as out:
        for record in records:
            out.write(json.dumps(record, sort_keys=True) + "\n")
    if args.final_credit:
        print("final_spans", len(records), "hold_for_review", sum(r["hold_final"] for r in records),
              "rows", sum((r["support"] for r in records), Counter()))
        raise SystemExit(0)
    print("state_success_with_delivery", len(records), "tasks", len({r["task_id"] for r in records}))
    failed = [r for r in records if not r["passed"]]
    print("delivery_only_failures", len(failed), "tasks", len({r["task_id"] for r in failed}))
    for field in ("reason", "absent", "declared"):
        print(field, sum((r[field] for r in records), Counter()))
