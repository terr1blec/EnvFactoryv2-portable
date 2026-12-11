"""Split audited tasks by validated solver successes out of eight, then export RL / SFT.

SFT: student 0/8 with teacher >0/8, or student 6/8, 7/8, 8/8.
RL: every other grade-safe task, including student=teacher=0/8.

Run from the repository root: python -m scripts.data.split_training_data --help
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path
import random
from tempfile import TemporaryDirectory

from src.data import process_data as export
from src.grade.scanner import scan_task_phases
from src.utils.query_sample import load_query_sample
from src.utils.run_metadata import atomic_write


SUCCESS_COUNT_POLICY = "success-count-v1"
LEGACY_REWARD_POLICY = "legacy-reward"
EXPECTED_SAMPLES = 8


def split_policy_metadata(student: str, teacher: str, *, split_policy: str = SUCCESS_COUNT_POLICY,
                          lower: float = 0.2, upper: float = 0.8) -> dict:
    """Keep routing policy separate from SFT trajectory-selection options."""
    policy = {"student_solver": student, "teacher_solver": teacher}
    if split_policy == SUCCESS_COUNT_POLICY:
        return {**policy, "split_policy": split_policy, "metric": "successes", "n_samples": EXPECTED_SAMPLES,
                "sft_student_successes": [6, 7, 8], "sft_student_zero_requires_teacher_positive": True,
                "rl_all_other_grade_safe": True, "exclude_sft_both_zero": False}
    if split_policy == LEGACY_REWARD_POLICY:
        reward_split(0.5, 1.0, lower, upper)
        # Preserve the old policy shape for explicit, byte-identical manifest replay.
        return {**policy, "metric": "mean_grade_reward", "rl_min": lower, "rl_max": upper,
                "inclusive": True, "exclude_sft_both_zero": True}
    raise ValueError(f"Unknown split policy: {split_policy!r}")


def _validate_success_count(samples, successes, *, label: str) -> None:
    if type(samples) is not int or samples != EXPECTED_SAMPLES:
        raise ValueError(f"{label}: n_samples must be exactly {EXPECTED_SAMPLES}")
    if type(successes) is not int or not 0 <= successes <= samples:
        raise ValueError(f"{label}: successes must be an integer in [0, {samples}]")


def _validate_success_summary(samples, successes, rate, *, label: str) -> None:
    _validate_success_count(samples, successes, label=label)
    if (isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate)
            or rate != successes / samples):
        raise ValueError(f"{label}: success_rate must equal successes / n_samples")


def success_count_split(student_successes: int, teacher_successes: int,
                        student_samples: int = EXPECTED_SAMPLES,
                        teacher_samples: int = EXPECTED_SAMPLES) -> str:
    """SFT for hard-but-teacher-solvable or >=6/8; all others (including 0/0) are RL."""
    for label, count, samples in (("student", student_successes, student_samples),
                                  ("teacher", teacher_successes, teacher_samples)):
        _validate_success_count(samples, count, label=label)
    return "sft" if (student_successes == 0 and teacher_successes > 0) or student_successes >= 6 else "rl"


def _solver_success_count(info: dict, name: str) -> int:
    """Validate cached aggregates against all eight sample verdicts; never infer from reward."""
    n, successes = info.get("n_samples"), info.get("successes")
    _validate_success_summary(n, successes, info.get("success_rate"), label=name)
    if info.get("complete") is not True:
        raise ValueError(f"{name}: incomplete evaluation")
    for key in ("complete_attempts", "valid_judgments"):
        if type(info.get(key)) is not int or info[key] != n:
            raise ValueError(f"{name}: {key} must be exactly {n}")
    samples = info.get("samples")
    if not isinstance(samples, list) or len(samples) != n:
        raise ValueError(f"{name}: samples must contain exactly {n} verdicts")
    # Older bound caches predate sample session IDs. Preserve that supported shape;
    # when any row supplies the field, require it consistently on all eight rows.
    # _load_solver_eval still enforces complete grade judgments and current fingerprints.
    has_sessions = any(isinstance(row, dict) and "session_id" in row for row in samples)
    by_index, sessions = {}, set()
    for row in samples:
        if not isinstance(row, dict):
            raise ValueError(f"{name}: invalid sample metadata")
        index, session = row.get("sample_index"), row.get("session_id")
        if type(index) is not int or not 0 <= index < n or index in by_index:
            raise ValueError(f"{name}: invalid/duplicate sample_index")
        if row.get("status") != "complete":
            raise ValueError(f"{name}: incomplete sample")
        if has_sessions:
            if not isinstance(session, str) or not session or session in sessions:
                raise ValueError(f"{name}: missing/invalid/duplicate sample session")
            sessions.add(session)
        if type(row.get("success")) is not bool:
            raise ValueError(f"{name}: sample success must be boolean")
        by_index[index] = row
    if sum(row["success"] for row in samples) != successes:
        raise ValueError(f"{name}: cached successes disagree with sample verdicts")
    passing = info.get("clean_passing_samples")
    if (not isinstance(passing, list) or any(type(i) is not int or i not in by_index for i in passing)
            or len(set(passing)) != len(passing) or any(not by_index[i]["success"] for i in passing)):
        raise ValueError(f"{name}: invalid clean_passing_samples cache")
    if any("clean_for_sft" in row for row in samples):
        if (any(type(row.get("clean_for_sft")) is not bool for row in samples)
                or {row["sample_index"] for row in samples if row["clean_for_sft"]} != set(passing)):
            raise ValueError(f"{name}: clean_passing_samples disagree with sample metadata")
    return successes


def reward_split(student_reward: float, teacher_reward: float, lower: float, upper: float) -> str:
    """Legacy reward policy only; the default splitter never uses this rule."""
    if not 0 < lower < upper < 1:
        raise ValueError("Reward bounds must satisfy 0 < lower < upper < 1")
    for reward in (student_reward, teacher_reward):
        if isinstance(reward, bool) or not isinstance(reward, (int, float)) or not math.isfinite(reward) or not 0 <= reward <= 1:
            raise ValueError(f"Invalid mean_grade_reward: {reward!r}")
    if lower <= student_reward <= upper:
        return "rl"
    return "excluded_both_zero" if student_reward == teacher_reward == 0 else "sft"


def _read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def validate_swift_row(row: dict, *, sft_schema: str = "legacy-action", reasoning_loss_weight: float = 1.0) -> None:
    """Validate native messages; intentional zero reasoning weight does not drop rows."""
    weight = export.validate_reasoning_loss_weight(reasoning_loss_weight)
    tools = json.loads(row["tools"])
    names = {tool["function"]["name"] for tool in tools}
    messages = row["messages"]
    if not names or messages[0]["role"] != "system" or messages[-1]["role"] != "assistant":
        raise ValueError("SFT requires tools, a system prompt, and a final assistant reply")
    if not export._reasoning_and_content(messages[-1])[1].strip() or messages[-1].get("loss") is not True:
        raise ValueError("SFT final assistant reply must carry loss")
    batch_loss, reasoning = None, []
    for message in messages:
        role = message["role"]
        if role not in {"system", "user", "assistant", "tool_call", "tool_response"} or not isinstance(message["content"], str):
            raise ValueError("Invalid SFT message")
        if role in {"assistant", "tool_call"} and type(message.get("loss")) is not bool:
            raise ValueError("SFT assistant and tool_call messages require boolean loss")
        scale = export.validate_reasoning_loss_weight(message.get("loss_scale", 1.0))
        is_reasoning = role == "assistant" and bool(export._reasoning_and_content(message)[0])
        if role in {"assistant", "tool_call"} and not is_reasoning and scale != 1:
            raise ValueError("SFT reasoning weight must not change action/content/final loss_scale")
        if role == "assistant":
            if batch_loss is not None:
                reasoning = []
            batch_loss = None
            if is_reasoning:
                if message["loss"] and (weight == 0 or scale != weight):
                    raise ValueError("SFT reasoning loss does not match reasoning_loss_weight")
                reasoning.append(message)
        elif role == "tool_call":
            if batch_loss is not None and message["loss"] != batch_loss:
                raise ValueError("SFT parallel tool calls must share batch loss")
            batch_loss = message["loss"]
            if not batch_loss and any(part["loss"] for part in reasoning):
                raise ValueError("SFT masked batch must also mask its reasoning")
        else:
            batch_loss, reasoning = None, []
        if role == "tool_call":
            call = json.loads(message["content"])
            if not isinstance(call["arguments"], dict) or (
                call["name"] not in names and (sft_schema != "reasoning-action" or message.get("loss") is True)
            ):
                raise ValueError(f"Invalid SFT tool call: {call['name']}")
            if sft_schema == "reasoning-action" and message.get("loss") is True:
                if issue := export._sft_call_schema_issue(call, tools):
                    raise ValueError(f"Invalid supervised SFT tool call: {issue}")
        elif role == "tool_response":
            json.loads(message["content"])
    if sft_schema == "reasoning-action":
        current_start = row["metadata"]["sft_validation"]["current_message_start"]
        current = messages[current_start:]
        if not any(message["role"] == "assistant" and (weight == 0 or message.get("loss") is True)
                   and export._reasoning_and_content(message)[0] for message in current):
            raise ValueError("SFT reasoning-action requires real current reasoning, supervised unless its weight is zero")
        if not any(message["role"] == "tool_call" and message.get("loss") is True for message in current):
            raise ValueError("SFT reasoning-action requires a valid current supervised action")


def process_phase(job: tuple) -> tuple[dict, list[dict]]:
    # Keep the first seven slots stable for existing programmatic SFT callers.
    # Slot eight is an explicit routing policy, never inferred from reward bounds.
    folder, student, teacher, lower, upper, *options = job
    policy = options[0] if options else "single"
    if len(options) > 4 or policy not in {"single", "all-distinct-teacher"}:
        raise ValueError(f"Invalid SFT policy: {options!r}")
    split_policy = options[2] if len(options) > 2 else SUCCESS_COUNT_POLICY
    reasoning_weight = export.validate_reasoning_loss_weight(options[3] if len(options) > 3 else 1.0)
    routing_policy = split_policy_metadata(student, teacher, split_policy=split_policy, lower=lower, upper=upper)
    schema = export.sft_schema_mode({"sft_schema": options[1] if len(options) > 1 else "auto",
                                    "all_distinct_teacher": teacher if policy == "all-distinct-teacher" else None})
    folder = Path(folder)
    grade = export._load_fresh_phase_grade(folder.parent, folder.name)
    if grade is None:
        raise ValueError(f"Missing/stale standalone grade: {folder}")
    decision = grade.get("decision") or {}
    if decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
        raise ValueError(f"Phase is not grade-safe: {folder}")
    sample = load_query_sample(folder)
    fps = export._current_fingerprints(folder, sample)
    qwen, deepseek = export._load_solver_eval(folder, student, fps), export._load_solver_eval(folder, teacher, fps)
    qr, dr = qwen.get("mean_grade_reward"), deepseek.get("mean_grade_reward")
    success_fields = {}
    if split_policy == SUCCESS_COUNT_POLICY:
        qs, ds = _solver_success_count(qwen, student), _solver_success_count(deepseek, teacher)
        split = success_count_split(qs, ds, qwen["n_samples"], deepseek["n_samples"])
        success_fields = {"student_successes": qs, "teacher_successes": ds,
                          "student_success_rate": qs / EXPECTED_SAMPLES,
                          "teacher_success_rate": ds / EXPECTED_SAMPLES}
    else:
        split = reward_split(qr, dr, lower, upper)
    record = {
        "lifecycle_id": sample["id"], "phase": folder.name, "path": str(folder), "split": split,
        "student_reward": qr, "teacher_reward": dr,
        "input_sha256": grade["input_sha256"], "fingerprints": fps,
        "student_samples": qwen["n_samples"], "teacher_samples": deepseek["n_samples"],
        **success_fields,
    }
    if split == "excluded_both_zero":
        return record, []
    log = export.ExportLog()
    if split == "rl":
        rows = export.convert_to_slime_format(sample, admission="grade", log=log)
    else:
        if decision.get("sft_reference_safe") is not True:
            raise ValueError(f"SFT reference is not audited safe: {folder}")
        manager = export._sample_tool_manager(sample, frozen=True)
        sft_options = {
            "trajectory_source": "eval_then_reference", "solver_order": [teacher, student],
            "max_samples_per_task": 1, "require_grade": True,
        }
        if policy == "all-distinct-teacher":
            sft_options["all_distinct_teacher"] = teacher
        try:
            if schema == "reasoning-action":
                # Independently reselect the old single candidate with all freshness/session
                # gates intact, rather than trusting a copied baseline source string.
                legacy_options = {key: value for key, value in sft_options.items() if key != "all_distinct_teacher"}
                legacy_options["sft_schema"] = "legacy-action"
                try:
                    legacy_rows = export.convert_to_swift_format(sample, manager, sft_options=legacy_options)
                except ValueError as exc:
                    if split_policy == LEGACY_REWARD_POLICY:
                        raise
                    # A legacy candidate may be unrenderable (for example NaN
                    # arguments) while strict selection can reject it and recover.
                    # The actual export below independently reruns all source gates;
                    # explicit legacy replay must still prove its baseline source.
                    record["sft_source_baseline_error"] = str(exc)
                    legacy_rows = []
                if len(legacy_rows) > 1 or (not legacy_rows and split_policy == LEGACY_REWARD_POLICY):
                    raise ValueError(f"Cannot verify legacy SFT source for {folder}: {len(legacy_rows)}")
                # A fresh count-based SFT task can have no admissible demonstration.
                # Preserve its zero-row audit instead of aborting the entire export.
                if legacy_rows:
                    record["sft_source_baseline"] = legacy_rows[0]["metadata"].get("solver") or "reference"
                record["sft_schema"] = schema
            sft_options["sft_schema"] = schema
            sft_options["reasoning_loss_weight"] = reasoning_weight
            rows = export.convert_to_swift_format(sample, manager, log=log, sft_options=sft_options)
        finally:
            manager.shutdown()
        for row in rows:
            validate_swift_row(row, sft_schema=schema, reasoning_loss_weight=reasoning_weight)
        if schema == "reasoning-action":
            record["sft_exclusions"] = log.excluded
            record["sft_masked_tool_batches"] = [item for item in log.masked if item.get("mask_scope") == "batch"]
            record["sft_masked_tool_calls"] = [item for item in log.masked if item.get("mask_scope") == "tool_call"]
            record["sft_context_warning_count"] = sum(
                len(row["metadata"]["sft_validation"]["context_warnings"]) for row in rows
            )
            record["sft_filter_counts"] = dict(log.counts)
            if not rows:
                record["row_count"] = 0
                record["exclusion_reason"] = "no_valid_reasoning_action_candidate"
                return record, []
        if not rows:
            record.update(row_count=0, exclusion_reason="no_verified_sft_candidate",
                          sft_exclusions=log.excluded, sft_filter_counts=dict(log.counts))
            return record, []
        record["sft_source"] = rows[0]["metadata"]["solver"] or "reference"
        record["sample_index"] = rows[0]["metadata"]["sample_index"]
    multiple = split == "sft" and policy == "all-distinct-teacher"
    if not rows or (not multiple and len(rows) != 1):
        raise ValueError(f"Invalid {split} row count for {folder}: {len(rows)}; {log.excluded}")
    if multiple:
        sources = {row["metadata"].get("solver") for row in rows}
        if len(sources) != 1 or (sources != {teacher} and len(rows) != 1):
            raise ValueError(f"Multiple rows may come only from the named teacher: {folder}")
        signatures = set()
        record["samples"] = []
        for row in rows:
            metadata = row["metadata"]
            selection = metadata["sft_selection"]
            signature = selection["tool_call_sha256"]
            if signature in signatures:
                raise ValueError(f"Duplicate SFT tool-call trajectory: {folder}: {signature}")
            signatures.add(signature)
            selection["task_example_count"] = len(rows)
            # Audit/sampling hint only: this does not alter SFT token loss.
            selection["uniform_task_weight"] = 1.0 / len(rows)
            source = metadata.get("solver") or "reference"
            metadata["example_id"] = f"{sample['id']}:{folder.name}:{source}:{signature}"
            record["samples"].append({
                "solver": metadata.get("solver"), "sample_index": metadata.get("sample_index"),
                "trajectory_source": metadata["trajectory_source"], "sft_selection": dict(selection),
            })
    for row in rows:
        if split_policy == SUCCESS_COUNT_POLICY:
            # Keep the established metadata key, but label the actual metric explicitly.
            # Mean rewards are audit-only diagnostics, not the routing criterion.
            row["metadata"]["reward_split"] = {
                **routing_policy, "split": split, **success_fields,
                "student_samples": qwen["n_samples"], "teacher_samples": deepseek["n_samples"],
                "student_reward": qr, "teacher_reward": dr,
            }
        else:
            row["metadata"]["reward_split"] = {
                "student_solver": student, "teacher_solver": teacher,
                "student_reward": qr, "teacher_reward": dr, "rl_min": lower, "rl_max": upper,
            }
    return record, rows


def load_split_manifest(path: Path, task_roots: list[str], *, student: str, teacher: str,
                        lower: float = 0.2, upper: float = 0.8,
                        split_policy: str = SUCCESS_COUNT_POLICY) -> dict:
    """Freeze membership/order and counts; refuse implicit replay of an old reward policy."""
    baseline = _read(path)
    expected_policy = split_policy_metadata(student, teacher, split_policy=split_policy, lower=lower, upper=upper)
    saved_policy = baseline.get("policy")
    if not isinstance(saved_policy, dict):
        raise ValueError("Split manifest policy mismatch: missing policy")
    for key, value in expected_policy.items():
        if type(saved_policy.get(key)) is not type(value) or saved_policy[key] != value:
            raise ValueError(f"Split manifest policy mismatch: {key}")
    if split_policy == SUCCESS_COUNT_POLICY and any(key in saved_policy for key in ("rl_min", "rl_max", "inclusive")):
        raise ValueError("Split manifest policy mismatch: legacy reward bounds under count policy")
    if split_policy == LEGACY_REWARD_POLICY and saved_policy.get("split_policy", LEGACY_REWARD_POLICY) != split_policy:
        raise ValueError("Split manifest policy mismatch: split_policy")
    roots = []
    for root in task_roots:
        resolved = Path(root).expanduser().resolve()
        if resolved.is_file():
            if resolved.name not in {"lifecycle.json", "task.json"}:
                raise ValueError(f"Not a lifecycle.json or task.json: {resolved}")
            resolved = resolved.parent
        roots.append(resolved)
    phases = baseline.get("phases")
    if not isinstance(phases, list) or not phases:
        raise ValueError("Split manifest must contain phases")
    seen = set()
    for record in phases:
        key = (record.get("lifecycle_id"), record.get("phase"))
        if not all(isinstance(part, str) and part for part in key) or key in seen:
            raise ValueError(f"Invalid/duplicate split manifest phase: {key}")
        seen.add(key)
        folder = Path(record["path"]).resolve()
        if folder.name != record["phase"] or not any(folder.is_relative_to(root) for root in roots):
            raise ValueError(f"Split manifest phase outside task roots: {folder}")
        allowed_splits = {"rl", "sft", "excluded_not_grade_safe"}
        if split_policy == LEGACY_REWARD_POLICY:
            allowed_splits.add("excluded_both_zero")
        if record.get("split") not in allowed_splits:
            raise ValueError(f"Unknown split for {key}")
        if split_policy == SUCCESS_COUNT_POLICY and record["split"] != "excluded_not_grade_safe":
            for role in ("student", "teacher"):
                _validate_success_summary(record.get(f"{role}_samples"), record.get(f"{role}_successes"),
                                          record.get(f"{role}_success_rate"), label=f"manifest {key} {role}")
            expected_split = success_count_split(record["student_successes"], record["teacher_successes"])
            if record["split"] != expected_split:
                raise ValueError(f"Split manifest routing mismatch: {key}")
    # Legacy phase-only scans counted unselected history ancestors as canonical.
    # The phase records, not that legacy scan count, define the fixed task pool.
    canonical = baseline.get("canonical_phases")
    if type(canonical) is not int or canonical < len(phases):
        raise ValueError("Split manifest canonical phase count mismatch")
    if baseline.get("counts") != dict(Counter(record["split"] for record in phases)):
        raise ValueError("Split manifest counts mismatch")
    return baseline


def validate_fixed_phase(record: dict, baseline: dict) -> None:
    """Refuse changed counts, scores, identities or routing instead of silently changing the split."""
    for key in ("lifecycle_id", "phase", "path", "split", "student_reward", "teacher_reward",
                "input_sha256", "fingerprints", "student_samples", "teacher_samples",
                "student_successes", "teacher_successes", "student_success_rate", "teacher_success_rate"):
        if record.get(key) != baseline.get(key):
            raise ValueError(f"Fixed split drift for {record['lifecycle_id']}:{record['phase']}: {key}")
    # Filtering may change the emitted source, but not the independently verified
    # legacy source on which the frozen manifest's source admission was based.
    source = record.get("sft_source_baseline", record.get("sft_source"))
    baseline_source = baseline.get("sft_source_baseline", baseline.get("sft_source"))
    if source != baseline_source:
        raise ValueError(f"Fixed split drift for {record['lifecycle_id']}:{record['phase']}: sft_source")


def write_phase_rows(record: dict, rows: list[dict], stream, digest, row_counts: Counter,
                     sources: Counter) -> None:
    """Count examples independently from task phases and attach exact JSONL line identities."""
    kind = record["split"]
    record["row_count"] = len(rows)
    lines = []
    for index, row in enumerate(rows):
        payload = (json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        stream.write(payload)
        digest.update(payload)
        row_counts[kind] += 1
        line = row_counts[kind]
        lines.append(line)
        if "samples" in record:
            record["samples"][index]["line"] = line
        if kind == "sft":
            sources[row["metadata"].get("solver") or "reference"] += 1
    if lines:
        record["line"] = lines[0]
        record["lines"] = lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-root", nargs="+", default=["../ToolAgent-data"])
    parser.add_argument("--output-dir", default="../ToolAgent-data/data")
    parser.add_argument("--student-solver", default="qwen9b")
    parser.add_argument("--teacher-solver", default="deepseek41")
    parser.add_argument("--split-policy", choices=(SUCCESS_COUNT_POLICY, LEGACY_REWARD_POLICY),
                        default=SUCCESS_COUNT_POLICY,
                        help="Default: SFT student=0/8 and teacher>0/8, or student>=6/8; "
                             "RL all others including double-zero. legacy-reward is explicit old-manifest replay only")
    parser.add_argument("--rl-min", type=float, help="Legacy replay only: inclusive lower mean-reward bound (default 0.2)")
    parser.add_argument("--rl-max", type=float, help="Legacy replay only: inclusive upper mean-reward bound (default 0.8)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--sft-policy", choices=("single", "all-distinct-teacher"), default="single",
                        help="Keep one trajectory, or all unique teacher tool-call paths with one-row fallbacks")
    parser.add_argument("--sft-schema", choices=("auto", "legacy-action", "reasoning-action"), default="auto",
                        help="auto: all-distinct-teacher requires real current reasoning+valid action; "
                             "single keeps the legacy action-only contract")
    parser.add_argument("--reasoning-loss-weight", "--reasoning_loss_weight", type=float, default=1.0,
                        help="SFT reasoning token weight (default: 1); 0 masks reasoning only, without changing source selection")
    parser.add_argument("--split-manifest", type=Path,
                        help="Freeze membership/order, counts, rewards and fingerprints; policy must match. "
                             "Old reward manifests require --split-policy legacy-reward")
    args = parser.parse_args()
    try:
        args.reasoning_loss_weight = export.validate_reasoning_loss_weight(args.reasoning_loss_weight)
    except ValueError as exc:
        parser.error(str(exc))
    if args.split_policy == SUCCESS_COUNT_POLICY and (args.rl_min is not None or args.rl_max is not None):
        parser.error("--rl-min/--rl-max require --split-policy legacy-reward; the default uses successes out of eight")
    if args.split_policy == LEGACY_REWARD_POLICY and args.split_manifest is None:
        parser.error("--split-policy legacy-reward requires --split-manifest (replay only)")
    args.rl_min = 0.2 if args.rl_min is None else args.rl_min
    args.rl_max = 0.8 if args.rl_max is None else args.rl_max
    routing_policy = split_policy_metadata(args.student_solver, args.teacher_solver,
                                          split_policy=args.split_policy, lower=args.rl_min, upper=args.rl_max)
    if args.workers < 1:
        parser.error("--workers must be positive")
    for name in (args.student_solver, args.teacher_solver):
        if not name or name in {".", ".."} or Path(name).name != name or "\\" in name:
            parser.error("Solver names must be plain filename components")
    destination = Path(args.output_dir).resolve()
    if destination.exists():
        parser.error(f"Output already exists; choose a new --output-dir: {destination}")
    baseline = None
    baseline_sha = None
    if args.split_manifest:
        baseline = load_split_manifest(
            args.split_manifest, args.task_root, student=args.student_solver, teacher=args.teacher_solver,
            lower=args.rl_min, upper=args.rl_max, split_policy=args.split_policy,
        )
        baseline_sha = hashlib.sha256(args.split_manifest.read_bytes()).hexdigest()
    records, jobs, rejected = [], [], []
    if baseline is not None:
        canonical_count = len(baseline["phases"])
        rejected = baseline.get("rejected_bundles", [])
        for record in baseline["phases"]:
            if record["split"] == "excluded_not_grade_safe":
                records.append({**record, "row_count": 0})
            else:
                jobs.append((record["path"], args.student_solver, args.teacher_solver,
                             args.rl_min, args.rl_max, args.sft_policy, args.sft_schema, args.split_policy, args.reasoning_loss_weight))
        # Do not reshuffle: preserving the baseline phase order also preserves RL bytes.
        baseline_records = {(r["lifecycle_id"], r["phase"]): r for r in baseline["phases"]}
    else:
        rejected_bundles = []
        phases = scan_task_phases(args.task_root, rejected_bundles=rejected_bundles)
        rejected = [vars(item) for item in rejected_bundles]
        canonical_count = sum(phase.selected for phase in phases)
        for phase in phases:
            if not phase.selected:
                continue
            grade_file = phase.folder / "grade.json"
            grade = _read(grade_file) if grade_file.is_file() else {}
            decision = grade.get("decision") or {}
            if decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
                records.append({"lifecycle_id": phase.lifecycle_id, "phase": phase.phase,
                                "path": str(phase.folder), "split": "excluded_not_grade_safe", "row_count": 0})
                continue
            jobs.append((str(phase.folder), args.student_solver, args.teacher_solver,
                         args.rl_min, args.rl_max, args.sft_policy, args.sft_schema, args.split_policy, args.reasoning_loss_weight))
        random.Random(args.seed).shuffle(jobs)
    if not jobs:
        raise ValueError("No grade-safe tasks found; no outputs written")
    print(f"Selected {canonical_count} canonical phases; processing {len(jobs)} grade-safe phases", flush=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    counts, sources, row_counts = Counter(), Counter(), Counter()
    hashes = {kind: hashlib.sha256() for kind in ("rl", "sft")}
    with TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as staging:
        staged = Path(staging)
        with ExitStack() as stack:
            streams = {}
            for kind in hashes:
                (staged / kind).mkdir()
                streams[kind] = stack.enter_context((staged / kind / "train.jsonl").open("wb"))
            executor = stack.enter_context(ProcessPoolExecutor(max_workers=args.workers))
            for processed, (record, rows) in enumerate(executor.map(process_phase, jobs, chunksize=1), 1):
                kind = record["split"]
                if baseline is not None:
                    validate_fixed_phase(record, baseline_records[(record["lifecycle_id"], record["phase"])])
                if kind == "rl":
                    export.bundle_environments(rows, staged / "rl")
                write_phase_rows(record, rows, streams.get(kind), hashes.get(kind), row_counts, sources)
                counts[kind] += 1
                records.append(record)
                if processed % 25 == 0 or processed == len(jobs):
                    print(f"Processed {processed}/{len(jobs)}: {dict(counts)}", flush=True)
        if baseline is not None:
            phase_order = {(r["lifecycle_id"], r["phase"]): i for i, r in enumerate(baseline["phases"])}
            records.sort(key=lambda r: phase_order[(r["lifecycle_id"], r["phase"])])
        manifest = {
            "policy": {**routing_policy,
                       "sft_source_priority": [args.teacher_solver, args.student_solver, "audited_reference"],
                       "sft_samples_per_task": 1 if args.sft_policy == "single" else "all_distinct_teacher",
                       "sft_policy": args.sft_policy, "sft_fallback_samples_per_task": 1,
                       "sft_schema": export.sft_schema_mode({"sft_schema": args.sft_schema,
                           "all_distinct_teacher": args.teacher_solver if args.sft_policy == "all-distinct-teacher" else None}),
                       "sft_schema_requested": args.sft_schema,
                       "reasoning_loss_weight": args.reasoning_loss_weight,
                       "sft_invalid_argument_policy": "any-masked-call-masks-batch-and-reasoning-v2",
                       "sft_tool_call_mask_policy": "any-masked-call-masks-batch-and-reasoning-v2",
                       "sft_mask_granularity": "tool_call_batch_and_reasoning",
                       "sft_backend": "ms-swift-native",
                       "sft_swift_template_backend": "swift",
                       "sft_swift_add_non_thinking_prefix": False,
                       "sft_deduplication": None if args.sft_policy == "single" else "ordered_tool_names_and_canonical_json_arguments",
                       "rl_admission": "current_phase_grade", "seed": args.seed,
                       "ordering": "split_manifest" if baseline is not None else "seeded_shuffle"},
            "task_roots": [str(Path(root).resolve()) for root in args.task_root],
            "canonical_phases": canonical_count, "grade_safe_phases": len(jobs),
            "counts": dict(Counter(record["split"] for record in records)),
            "row_counts": {kind: row_counts[kind] for kind in hashes},
            "sft_zero_row_phases": sum(r["split"] == "sft" and r.get("row_count") == 0 for r in records),
            "sft_sources": dict(sources),
            "sft_task_sources": dict(Counter(r["sft_source"] for r in records if "sft_source" in r)),
            "files": {f"{kind}/train.jsonl": {"rows": row_counts[kind], "sha256": digest.hexdigest()}
                      for kind, digest in hashes.items()},
            "bundled_environments": len(list((staged / "rl" / "envs").glob("*.py"))),
            "rejected_bundles": rejected, "phases": records,
        }
        if baseline is not None:
            if manifest["counts"] != baseline["counts"]:
                raise ValueError("Fixed split phase counts changed")
            if manifest["files"]["rl/train.jsonl"] != baseline["files"]["rl/train.jsonl"]:
                raise ValueError("Fixed split RL output is not byte-identical to the baseline")
            if hashlib.sha256(args.split_manifest.read_bytes()).hexdigest() != baseline_sha:
                raise ValueError("Split manifest changed during export")
            manifest["split_manifest"] = {"path": str(args.split_manifest.resolve()), "sha256": baseline_sha}
        atomic_write(staged / "manifest.json", manifest, default=str)
        if destination.exists() or destination.is_symlink() or staged.resolve().parent != destination.parent:
            raise ValueError(f"Unsafe or already existing publication target: {destination}")
        staged.rename(destination)
    print(json.dumps({"output_dir": str(destination), "counts": manifest["counts"],
                      "sft_sources": manifest["sft_sources"], "files": manifest["files"]}, indent=2), flush=True)


if __name__ == "__main__":
    main()
