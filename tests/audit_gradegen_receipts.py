"""Read-only receipt audit. Usage: PYTHONPATH=. python tests/audit_gradegen_receipts.py AUDIT_DIR.

Executes the supplied local environment snapshots in memory, never contacts a model,
regenerates a grader, or modifies the corpus. Use only trusted environment snapshots.
"""
import argparse
from collections import Counter
from copy import deepcopy
import importlib.util
import inspect
import json
from pathlib import Path
import sys

from src.gen.grade_gen.helpers import _gg_decode, _gg_records, _gg_same, _gg_stable, _gg_unclaimed
from src.gen.grade_gen.receipts import faithful_pairs


sys.dont_write_bytecode = True


def load(path):
    return json.loads(path.read_text())


def events(attempt, tools):
    out = []
    schemas = {tool["function"]["name"]: tool["function"]["parameters"].get("properties", {}) for tool in tools}
    for step in attempt["steps"]:
        for index, (call, result) in enumerate(zip(step["tool_calls"], step["tool_results"])):
            value = _gg_decode(result["raw"])
            arguments = _gg_decode(call["arguments"])
            properties = schemas.get(call["name"], {})
            arguments = {key: None if value == "null" and properties.get(key, {}).get("nullable") is True
                         else value for key, value in arguments.items()}
            out.append({"call_id": f"{step['turn']}_{index}", "name": call["name"],
                        "arguments": arguments, "result": value,
                        "ok": not (isinstance(value, str) and value.startswith(("Error calling ", "Unknown function '"))
                                   or isinstance(value, dict) and ("error" in value or "errors" in value))})
    return out


def snapshot(env):
    return env.config.model_dump(mode="json")


def receipt_claims(raw, task_id, task, trajectory, final, *, reserved=()):
    """Claim only records whose entire final business value is explained by replayed receipts."""
    instances = {}
    for member in task["initial_state"]:
        source = raw / "environments" / task_id / f"{member}.py"
        name = f"receipt_audit_{task_id.replace('-', '_')}_{member}"
        spec = importlib.util.spec_from_file_location(name, source)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        instances[member] = getattr(module, member)(deepcopy(task["initial_state"][member]))
    paired = {received["call_id"] for _, received in faithful_pairs(trajectory)}
    expected = {member: _gg_records(snapshot(env)) for member, env in instances.items()}
    claims = set()
    errors = []
    for event in trajectory:
        owners = [member for member in instances if event["name"].startswith(member.lower() + "_")]
        if len(owners) != 1:
            if event["ok"]:
                errors.append(f"unknown tool owner: {event['name']}")
            continue
        member = owners[0]
        env = instances[member]
        method = event["name"][len(member) + 1:]
        function = getattr(env, method, None)
        if function is None and not event["ok"]:
            continue
        try:
            inspect.signature(function).bind(**event["arguments"])
        except TypeError:
            if not event["ok"]:
                continue
            raise
        before = _gg_records(snapshot(env))
        try:
            result = function(**event["arguments"])
        except TypeError as exc:
            result = f"Error calling {event['name']}: {exc}"
        if not _gg_same(_gg_decode(result), event["result"]):
            raise ValueError(f"replay result diverged: {event['name']} {event['call_id']}: "
                             f"actual={result!r} expected={event['result']!r}")
        after = _gg_records(snapshot(env))
        if event["call_id"] not in paired or member in reserved:
            continue
        for collection in before.keys() | after.keys():
            old, new = before.get(collection, {}), after.get(collection, {})
            for key in old.keys() | new.keys():
                if key not in new or _gg_same(old.get(key), new[key]):
                    continue
                prior = expected[member].get(collection, {}).get(key)
                if not _gg_same(prior, old.get(key)):
                    continue
                expected[member].setdefault(collection, {})[key] = deepcopy(new[key])
                claims.add((member, collection, key))
    if errors:
        raise ValueError("; ".join(errors))
    verified = set()
    for member, collection, key in claims:
        actual = _gg_records(final.get(member)).get(collection, {}).get(key)
        wanted = expected[member][collection][key]
        if actual is not None and _gg_same(_gg_stable(actual), _gg_stable(wanted)):
            verified.add((member, collection, key))
    return verified


def audit(root):
    attribution = load(root / "attributions.json")
    raw = root / "raw"
    counts, successes = Counter(), Counter()
    details, success_errors = [], []
    for row in attribution:
        if row["group"] != "B" or not row.get("extra_write_failed_samples"):
            continue
        task_id = row["task_id"]
        for model in ("deepseek41", "qwen9b"):
            task = load(raw / model / "tasks" / f"{task_id}.json")
            for sample in range(8):
                stem = f"{task_id}__{model}__{sample:03d}.json"
                judgment = load(raw / model / "judgments" / "grade" / stem)
                selected = model == "deepseek41" and sample in row["extra_write_failed_samples"]
                success = judgment["verdict"]["success"] is True
                if not selected and not success:
                    continue
                attempt = load(raw / model / "attempts" / stem)
                assert attempt["session_id"] == judgment["attempt_session_id"]
                trajectory = events(attempt, task["tools"])
                # The public request explicitly reserves these two members to their desks.
                reserved = ("TripDesk", "FleetWatch") if task_id == "task-0004" else ()
                try:
                    claims = receipt_claims(raw / model, task_id, task, trajectory,
                                            attempt["final_state"], reserved=reserved)
                    error = None
                except Exception as exc:
                    claims, error = set(), f"{type(exc).__name__}: {exc}"
                original = judgment["grade_report"].get("collateral", {}).get("evidence", {}).get("unrequested_changes", [])
                remaining = []
                for change in original:
                    member, collection, key = change["env"], change["collection"], str(change["id"])
                    if key == "*new":
                        before = _gg_records(task["initial_state"].get(member)).get(collection, {})
                        after = _gg_records(attempt["final_state"].get(member)).get(collection, {})
                        remaining.extend({**change, "id": added} for added in sorted(after.keys() - before.keys())
                                         if (member, collection, added) not in claims)
                    elif (member, collection, key) not in claims:
                        remaining.append(change)
                if success:
                    successes["checked"] += 1
                    successes["unchanged"] += not remaining
                    successes["replay_errors"] += error is not None
                    if error:
                        success_errors.append((task_id, model, sample, error))
                if selected:
                    label = row.get("legitimacy_by_sample", {}).get(str(sample), row["extra_write_legitimacy"])
                    disposition = "unclaimed" if remaining else "claimed" if original else "no_original_collateral"
                    counts[f"{label}/{disposition}"] += 1
                    receipt_only = _gg_unclaimed(claims, {}, task["initial_state"], attempt["final_state"])
                    failed_constraints = [check["id"] for check in judgment["grade_report"]["constraints"]
                                          if check["passed"] is False]
                    if label == "true_overreach":
                        assert receipt_only, (task_id, sample, "all business changes were claimed as receipt")
                        assert remaining or failed_constraints, (task_id, sample, "unauthorized attempt became acceptable")
                    details.append({"task": task_id, "sample": sample, "label": label,
                                    "original": original, "remaining": remaining,
                                    "receipt_only_unclaimed_count": len(receipt_only),
                                    "failed_constraints": failed_constraints,
                                    "receipt_claims": sorted(claims), "replay_error": error})
    assert len(details) == 78
    assert counts["ambiguous/claimed"] + counts["overstrict/claimed"] == 53
    assert successes["checked"] == successes["unchanged"]
    assert successes["replay_errors"] == 0, success_errors
    assert not any(item["replay_error"] for item in details)
    return {"classification": dict(counts), "successful_attempts": dict(successes), "attempts": details}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.audit_dir), ensure_ascii=False, indent=2))
