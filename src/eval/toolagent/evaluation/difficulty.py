"""Offline dual-model calibration; no solver calls and no historical artifact writes.

Prepare a frozen confirmation plan BEFORE any rollout in a fresh evaluation run. Reports
always use samples 000..007; additional diagnostic samples cannot change primary bins.
Without such a plan the same report is explicitly diagnostic, never confirmatory.
"""
from __future__ import annotations

import argparse
import math
import re
from collections import Counter
from pathlib import Path

from src.utils.hashing import sha256_json

from ..core.storage import evidence_dir, now, read


SAMPLES = tuple(range(8))
_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


def _component(value):
    if not isinstance(value, str) or not _COMPONENT.fullmatch(value):
        raise ValueError("Task and solver IDs must be safe filename components")
    return value


def _inputs(run_dir, teacher, student):
    root = evidence_dir(Path(run_dir)).resolve()
    manifest, tasks, private = (read(root / name) for name in ("manifest.json", "tasks.json", "private.json"))
    if teacher == student:
        raise ValueError("Teacher and student must be distinct solver names")
    solvers = manifest["config"]["solvers"]
    selected = []
    for name in (teacher, student):
        _component(name)
        matches = [solver for solver in solvers if solver["name"] == name]
        if len(matches) != 1 or type(matches[0].get("n_samples")) is not int or matches[0]["n_samples"] < 8:
            raise ValueError(f"Solver {name!r} needs at least eight preplanned samples")
        selected.append(matches[0])
    if not tasks or len({_component(task["id"]) for task in tasks}) != len(tasks):
        raise ValueError("Calibration requires nonempty, uniquely identified tasks")
    if not isinstance(private, dict):
        raise ValueError("private.json must map task IDs to private evidence")
    identity = {name: sha256_json(value) for name, value in (
        ("manifest", manifest), ("tasks", tasks), ("private", private))}
    return root, tasks, private, selected, identity


def prepare_confirmation(run_dir, teacher, student):
    """Predesignate the cohort and first eight in a fresh, already-frozen eval run."""
    root, tasks, _private, solvers, identity = _inputs(run_dir, teacher, student)
    if any((root / "attempts").glob("**/*.json")) or any((root / "judgments").glob("**/*.json")):
        raise ValueError("Confirmation must be registered before any attempts or judgments; use a fresh run")
    result = {
        "schema_version": 1, "purpose": "independent_confirmation", "prepared_at": now(),
        "evidence_dir": str(root), "input_hashes": identity,
        "teacher": teacher, "student": student, "task_ids": [task["id"] for task in tasks],
        "sample_indices": list(SAMPLES), "prepared_before_samples": True,
        "model_config_hashes": {solver["name"]: sha256_json(solver) for solver in solvers},
        "note": "Use a fresh cohort not used for selection. This receipt fixes sampling/identity; it does not prove train/holdout independence.",
    }
    result["plan_sha256"] = sha256_json(result)
    return result


def _confirmation(plan, root, tasks, identity, teacher, student):
    if plan is None:
        return False
    expected = {
        "schema_version": 1, "purpose": "independent_confirmation", "evidence_dir": str(root),
        "input_hashes": identity, "teacher": teacher, "student": student,
        "task_ids": [task["id"] for task in tasks], "sample_indices": list(SAMPLES),
        "prepared_before_samples": True,
    }
    if not isinstance(plan, dict) or any(plan.get(key) != value for key, value in expected.items()):
        raise ValueError("Confirmation identity/cohort/sample plan changed; prepare a new run, not a retroactive plan")
    if plan.get("plan_sha256") != sha256_json({key: value for key, value in plan.items() if key != "plan_sha256"}):
        raise ValueError("Confirmation plan hash mismatch")
    return True


def _admission(private):
    """Require frozen-input verification; old RL metadata alone cannot certify history."""
    if not isinstance(private, dict):
        return {"eligible": False, "reasons": ["missing_private_evidence"]}
    acceptance = private.get("quality_acceptance") or {}
    if acceptance.get("status") == "waived":
        return {"eligible": False, "reasons": ["task_quality_waiver"]}
    receipt = private.get("calibration_admission")
    if isinstance(receipt, dict) and receipt.get("source") == "current_export_gates":
        reasons = list(receipt.get("reasons") or [])
        verified = receipt.get("input_status") == "verified"
        if not verified and not reasons:
            reasons = ["input_not_verified"]
        return {"eligible": receipt.get("eligible") is True and verified and not reasons, "reasons": reasons}
    meta = private.get("training_metadata") or {}
    metrics = meta.get("metrics") or {}
    if (metrics.get("quality_acceptance") or {}).get("status") == "waived":
        return {"eligible": False, "reasons": ["task_quality_waiver"]}
    # RL eligibility intentionally differs from SFT/history-safe difficulty calibration.
    # Old exports carry neither all identity inputs nor historical waiver provenance.
    # Keep descriptive results, but never silently upgrade them via another input format.
    return {"eligible": False, "reasons": ["unverified_oracle_or_task_quality"]}


def _group(root, task_id, solver, seen_sessions, *, requested_model):
    samples, failures, models, terminations = [], Counter(), set(), Counter()
    for index in SAMPLES:
        key = f"{task_id}__{solver}__{index:03d}.json"
        attempt_path = root / "attempts" / key
        judgment_path = root / "judgments" / "grade" / key
        sample = {"index": index, "valid": False, "success": None, "reward": None}
        attempt = read(attempt_path) if attempt_path.is_file() else None
        judgment = read(judgment_path) if judgment_path.is_file() else None
        reason = None
        identity = {"task_id": task_id, "solver": solver, "sample_index": index}
        if not isinstance(attempt, dict):
            reason = "missing_attempt"
        elif (any(attempt.get(key) != value for key, value in identity.items())
              or type(attempt.get("sample_index")) is not int):
            reason = "attempt_identity_mismatch"
        elif attempt.get("requested_model") != requested_model:
            reason = "requested_model_mismatch"
        elif attempt.get("status") != "complete":
            reason = "incomplete_attempt"
        elif not isinstance(attempt.get("session_id"), str) or not attempt["session_id"]:
            reason = "missing_attempt_identity"
        elif attempt["session_id"] in seen_sessions:
            reason = "duplicate_attempt_session"
        else:
            seen_sessions.add(attempt["session_id"])
            terminations[attempt.get("termination_reason") or "unknown"] += 1
            models.update(str(step["actual_model"]) for step in attempt.get("steps") or [] if step.get("actual_model"))
            if not isinstance(judgment, dict):
                reason = "missing_judgment"
            elif (any(judgment.get(key) != value for key, value in identity.items())
                  or type(judgment.get("sample_index")) is not int):
                reason = "judgment_identity_mismatch"
            elif judgment.get("attempt_session_id") != attempt["session_id"]:
                reason = "stale_judgment"
            elif judgment.get("status") != "complete":
                reason = "incomplete_judgment"
            elif (judgment.get("verdict") or {}).get("task_issues"):
                reason = "task_issue"
            elif (judgment.get("grade_report") or {}).get("error"):
                reason = "grade_error"
            else:
                success = (judgment.get("verdict") or {}).get("success")
                reward = (judgment.get("grade_report") or {}).get("reward")
                if type(success) is not bool or type(reward) not in (int, float) or not math.isfinite(reward) or not 0 <= reward <= 1:
                    reason = "invalid_grade_result"
                else:
                    sample.update(valid=True, success=success, reward=reward)
        if reason:
            sample["reason"] = reason
            failures[reason] += 1
        samples.append(sample)
    if len(models) > 1:
        failures["model_drift"] += 1
    complete = all(sample["valid"] for sample in samples) and len(models) <= 1
    successes = sum(sample["success"] is True for sample in samples)
    return {
        "solver": solver, "planned": 8, "complete": complete,
        "valid_samples": sum(sample["valid"] for sample in samples),
        "successes": successes if complete else None,
        "success_rate": successes / 8 if complete else None,
        "pass_at_8": int(successes > 0) if complete else None,
        "bin": f"{successes}/8" if complete else None,
        "mean_reward": sum(sample["reward"] for sample in samples) / 8 if complete else None,
        "exceptions": dict(failures), "actual_models": sorted(models),
        "model_identity_status": "mixed" if len(models) > 1 else "reported" if models else "unknown",
        "termination_reasons": dict(terminations), "samples": samples,
    }


def _metrics(groups):
    complete = [group for group in groups if group["complete"]]
    def mean(key):
        return sum(group[key] for group in complete) / len(complete) if complete else None
    return {
        "planned_tasks": len(groups), "complete_tasks": len(complete),
        "incomplete_tasks": len(groups) - len(complete),
        "complete_subset": {
            "success_rate": mean("success_rate"), "mean_reward": mean("mean_reward"),
            "pass_at_8": mean("pass_at_8"),
            "zero_of_8_share": sum(g["successes"] == 0 for g in complete) / len(complete) if complete else None,
            "eight_of_8_share": sum(g["successes"] == 8 for g in complete) / len(complete) if complete else None,
            "one_to_five_share": sum(1 <= g["successes"] <= 5 for g in complete) / len(complete) if complete else None,
            "one_to_six_share": sum(1 <= g["successes"] <= 6 for g in complete) / len(complete) if complete else None,
        },
        "all_planned_complete": bool(groups) and len(complete) == len(groups),
    }


def report_difficulty(run_dir, teacher, student, *, confirmation=None):
    root, tasks, private, solvers, identity = _inputs(run_dir, teacher, student)
    confirmed = _confirmation(confirmation, root, tasks, identity, teacher, student)
    rows, seen_sessions = [], set()
    model_configs = {solver["name"]: solver for solver in solvers}
    for task in tasks:
        evidence = private.get(task["id"], {})
        admission = _admission(evidence)
        profile = evidence.get("difficulty_profile") or (evidence.get("training_metadata") or {}).get("metrics", {}).get("difficulty_profile") or {}
        groups = {name: _group(root, task["id"], name, seen_sessions,
                               requested_model=model_configs[name]["model"]) for name in (teacher, student)}
        a, b = (groups[name]["successes"] for name in (teacher, student))
        if not admission["eligible"]:
            route = "quarantine_or_unverified"
        elif a is None or b is None:
            route = "pending_evaluation"
        elif 1 <= b <= 6:
            route = "standard_rl_candidate"
        elif 1 <= a <= 5:
            route = "hard_teacher_candidate"
        elif a == b == 8:
            route = "routine_reserve"
        else:
            route = "diagnostic_reserve"
        source = task.get("source") or {}
        rows.append({
            "task_id": task["id"], "lifecycle_group": source.get("lifecycle_id") or source.get("checkpoint") or source.get("dataset_id"),
            "phase_id": source.get("phase_id"), "target_pool": profile.get("target_pool"),
            "admission": admission, "models": groups, "routing_proposal": route,
            "measured_pool": None,  # Routing is a reviewable proposal, not an automatic training export.
        })
    reports = {}
    for name in (teacher, student):
        descriptive = _metrics([row["models"][name] for row in rows])
        eligible = _metrics([row["models"][name] for row in rows if row["admission"]["eligible"]])
        actual_models = sorted({model for row in rows for model in row["models"][name]["actual_models"]})
        primary = eligible["complete_subset"] if confirmed and eligible["all_planned_complete"] and len(actual_models) <= 1 else None
        reports[name] = {"descriptive": descriptive, "eligible": eligible, "primary_metrics": primary,
                         "actual_models": actual_models, "model_drift": len(actual_models) > 1}
    result = {
        "schema_version": 1, "reported_at": now(), "purpose": "confirmation" if confirmed else "diagnostic",
        "input_hashes": identity, "confirmation_plan_sha256": confirmation.get("plan_sha256") if confirmed else None,
        "sample_indices": list(SAMPLES), "task_count": len(rows),
        "models": reports, "tasks": rows,
        "solver_configuration_hashes": {solver["name"]: sha256_json(solver) for solver in solvers},
        "extra_planned_samples_per_task": {solver["name"]: solver["n_samples"] - 8 for solver in solvers},
        "notes": [
            "Samples 000..007 alone determine every bin and primary metric; additional samples are not merged.",
            "For eight complete samples, pass@8 = 1 - zero-of-eight share; these are not independent metrics.",
            "Missing, stale, errored or disputed evidence is unresolved, never 0/8.",
            "Metrics are task-macro descriptive summaries. Use lifecycle/near-duplicate grouped splits and cluster uncertainty before rollout decisions.",
            "Internal qualification and a confirmation receipt do not certify semantic truth or training/holdout independence.",
            "Routing proposals do not alter tasks, rewards, empirical profiles or training exports.",
        ],
    }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "report"))
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--teacher", required=True)
    parser.add_argument("--student", required=True)
    parser.add_argument("--confirmation", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.is_relative_to(args.run_dir.resolve()):
        parser.error("Write calibration outputs outside the frozen evaluation run")
    if args.action == "prepare":
        if args.confirmation:
            parser.error("prepare does not consume a confirmation plan")
        result = prepare_confirmation(args.run_dir, args.teacher, args.student)
    else:
        result = report_difficulty(args.run_dir, args.teacher, args.student,
                                   confirmation=read(args.confirmation) if args.confirmation else None)
    import json
    output.parent.mkdir(parents=True, exist_ok=True)
    # Never silently overwrite an earlier registration or report.
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(f"{result['purpose']}: {output}")


if __name__ == "__main__":
    main()
