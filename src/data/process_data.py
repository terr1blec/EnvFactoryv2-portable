import argparse
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path

from src.data.task_bundle import LIFECYCLE, assessment_verdict, phase_name
from src.utils.qwen_tool_serialization import serialize_tool_call
from src.gen.evidence import current_time_note
from src.gen.grade_gen.evidence import candidate_input_identity, qualification_problem
from src.gen.query_gen.query import Attempt, Task, Turn, render_turns
from src.gen.query_gen.prompts import REFERENCE_ASSISTANT_PROMPT as INSTRUCTION
from src.gen.query_gen.complexity import workload_level, reference_profile
from src.gen.query_gen.execute import probe_outcome
from src.gen.task_quality import quality_acceptance, review_quality_metrics
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME, ToolManager
from src.utils.data_root import portable_path, resolve_data_path
from src.utils.hashing import sha256_json, sha256_text
from src.utils.run_metadata import atomic_write
from src.utils.parser import to_JSON
from src.utils.query_sample import (
    is_query_sample, sample_turns, load_query_sample, query_sample_paths, selected_task_turn,
)


_QUARANTINE = json.loads(Path(__file__).with_name("grade_quarantine.json").read_text(encoding="utf-8"))
_QUARANTINED_SOURCES = frozenset(record["grade_fcn_sha256"] for record in _QUARANTINE["sources"])
_QUARANTINED_REFERENCES = frozenset(record["reference_sha256"] for record in _QUARANTINE["references"])


def _quarantined_reference(reference: dict) -> bool:
    return isinstance(reference, dict) and sha256_json({
        key: reference.get(key) for key in ("trajectory", "final_state")
    }) in _QUARANTINED_REFERENCES


def _sample_tool_manager(sample: dict, tool_manager=None, *, frozen: bool = False):
    """Use an explicit manager, or rebuild the exact registry recorded by QueryGen."""
    if tool_manager is not None:
        return tool_manager
    config_path = sample.get("environment_config_path")
    if not isinstance(config_path, str) or not config_path.strip():
        raise ValueError(
            "Trusted export requires environment_config_path in the sample "
            "or an explicit ToolManager."
        )
    config_path = _frozen_bindings(sample)[0] if frozen else resolve_data_path(config_path)
    return ToolManager(config_path, check_determinism=False, require_snapshot_hashes=frozen)




def _trajectory_to_messages(trajectory: list) -> list:
    """Render a QueryGen trajectory as OpenAI chat messages for use as frozen history."""
    messages = []
    for step in trajectory:
        role, content = step.get("role"), step.get("content")
        if role == "user":
            messages.append({"role": "user", "content": content})
        elif role == "assistant":
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            message = {"role": "assistant", "content": text}
            calls = step.get("tools")
            if calls:
                tool_calls = []
                for call in calls:
                    # Arguments must be an object, not the OpenAI API's JSON
                    # string: these messages are rendered by the chat template,
                    # which serializes `arguments` itself, so a string here comes
                    # out escaped inside quotes and teaches the policy a shape
                    # the tool parser cannot execute.
                    args = to_JSON(call.get("arguments", {}))
                    tool_calls.append({
                        "type": "function",
                        "function": {"name": call.get("name", ""),
                                     "arguments": args if isinstance(args, dict) else {}},
                    })
                message["tool_calls"] = tool_calls
            messages.append(message)
        elif role == "tool":
            # `tools` holds the results; `content` is an optional free-text note
            responses = list(step.get("tools") or [])
            if content:
                responses.append({"name": "", "result": content})
            for resp in responses:
                message = {"role": "tool", "content": resp.get("result", "")}
                if resp.get("name"):
                    message["name"] = resp["name"]
                messages.append(message)
    return messages


def _write_jsonl(path: Path, rows: list, shuffle: bool = False, seed: int = 42) -> None:
    """Replace an export with eligible rows, or remove it when none remain."""
    if not rows:
        path.unlink(missing_ok=True)
        print(f"No eligible rows; no export file -> {path}")
        return
    if shuffle:
        random.Random(seed).shuffle(rows)
        print(f"✅ Shuffled {len(rows)} row(s) with seed {seed}")
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    with pending.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    pending.replace(path)
    print(f"✅ Saved {len(rows)} rows -> {path}")


def _count_steps(trajectory: list) -> int:
    """Count agent decision steps (tool-call rounds plus the final answer) in a trajectory."""
    return sum(1 for step in trajectory or [] if step.get("role") == "assistant")


def _gold_tool_calls(trajectory: list) -> list:
    """Extract the gold tool-call sequence the trace reward matches a rollout against."""
    calls = []
    for step in trajectory or []:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or []:
            name, args = call.get("name"), call.get("arguments")
            # `arguments` is the raw parser string, so "{}" — a no-argument call —
            # is truthy and kept; only a genuinely absent one is dropped.
            if name and args is not None:
                args = to_JSON(args)
                calls.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
    return calls


def tool_call_trajectory_sha256(trajectory: list) -> str:
    """Hash ordered assistant calls, ignoring reasoning, results, IDs and batching.

    Arguments must be JSON objects; reject ambiguous or non-JSON values rather
    than repairing them. Object key order and JSON whitespace are immaterial,
    while call order, array order and argument values remain significant.
    """
    def reject_constant(value):
        raise ValueError(f"Nonfinite tool argument: {value}")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate tool argument key: {key}")
            result[key] = value
        return result

    def validate_json(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("Tool argument object keys must be strings")
                validate_json(item)
        elif isinstance(value, list):
            for item in value:
                validate_json(item)
        elif value is None or isinstance(value, (str, bool, int)):
            return
        elif isinstance(value, float) and math.isfinite(value):
            return
        else:
            raise ValueError("Tool arguments must contain only finite JSON values")

    calls = []
    for step in trajectory:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or []:
            name, arguments = call.get("name"), call.get("arguments")
            if not isinstance(name, str) or not name:
                raise ValueError("Tool calls require a nonempty name")
            if isinstance(arguments, str):
                arguments = json.loads(arguments, parse_constant=reject_constant, object_pairs_hook=unique_object)
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be a JSON object")
            validate_json(arguments)
            calls.append({"name": name, "arguments": arguments})
    return sha256_json(calls, strict=True)


def turns_with_phases(sample: dict) -> list:
    """Pair every current-format turn with its scenario's phase ladder."""
    return [
        (turn, scenario.get("phases") or [])
        for scenario in sample.get("scenarios") or []
        for turn in scenario.get("turns") or []
    ]


def unlocked_envs(phases: list, turn: dict, init_state: dict) -> list:
    """Return the covered phase's cumulative active environment set."""
    covered = set((turn.get("best_task") or {}).get("covered") or [])
    phase = next(
        (phase for phase in phases if phase.get("id") in covered),
        None,
    )
    if phase is None:
        return []
    active = set(phase.get("envs") or [])
    return [env for env in init_state if env in active]


def _valid_reference(task: dict) -> dict | None:
    ref = task.get("reference")
    if isinstance(ref, dict) and task.get("validity_status") == "valid" and (ref.get("judge") or {}).get("decision"):
        return ref
    return None


def _grade_blocks_sft_reference(grade: dict) -> bool:
    decision = grade.get("decision") or {}
    sft_safe = decision.get("sft_reference_safe")
    return sft_safe is False or (
        sft_safe is None
        and decision.get("status") in {"failed", "invalid"}
        and decision.get("owner") in {"task", "input"}
    )


def _task_and_attempts(
    turn: dict,
    *,
    require_trust: bool,
    reject=lambda reason: None,
) -> tuple[dict, list[dict]] | None:
    """Require qualification for RL; keep SFT references free of known unresolved waivers."""
    task = turn.get("best_task")
    if not isinstance(task, dict):
        reject("no_task")
        return None
    if require_trust:
        if task.get("grade_trustworthy") is not True:
            reject("untrusted")
            return None
        grade_fcn = task.get("grade_fcn")
        if not isinstance(grade_fcn, str) or not grade_fcn.strip():
            reject("missing_grade_fcn")
            return None
    reference = _valid_reference(task)
    if reference is None:
        reject("invalid_reference")
        return None
    if _quarantined_reference(reference):
        reject("reference_quality_exclusion")
        return None
    if not require_trust:
        acceptance = quality_acceptance(task.get("construction"))
        if acceptance["status"] == "waived":
            reject("quality_waiver:" + ",".join(acceptance["reasons"]))
            return None
    if require_trust and sha256_text(task["grade_fcn"]) in _QUARANTINED_SOURCES:
        reject("source_exclusion")
        return None
    if require_trust:
        if problem := qualification_problem(task):
            reject(problem)
            return None
        if (verdict := assessment_verdict(task.get("construction") or {})) in {"drop", "disputed"}:
            reject(f"assessment_{verdict}")
            return None
    return task, [reference]


class ExportLog:
    """Filter counts and the dropped (task folder, phase, reason) of one export."""

    def __init__(self, *, source_exclusions: set[str] | None = None, task_exclusions=None):
        self.counts, self.excluded, self.masked = Counter(), [], []
        self.source_exclusions = _QUARANTINED_SOURCES | frozenset(source_exclusions or ())
        self.task_exclusions = dict(task_exclusions or {})

    def reject(self, sample: dict, turn: dict, reason: str) -> None:
        self.counts[f"rejected_{reason.partition(':')[0]}"] += 1
        covered = (turn.get("best_task") or {}).get("covered") or [None]
        self.excluded.append({"task": _task_folder(sample), "phase": covered[0], "reason": reason})

    @classmethod
    def from_source_exclusions(cls, path):
        """Consume source-wide quarantine and exact task-phase quality exclusions."""
        if path is None:
            return cls()
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        sources, tasks = set(), {}
        for record in report.get("sources", []):
            digest = record.get("grade_fcn_sha256")
            if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("Source exclusions require lowercase SHA256 identities")
            sources.add(digest)
        for record in report.get("tasks", []):
            identity, phase = record.get("lifecycle_id"), record.get("phase")
            if not isinstance(identity, str) or not identity or not isinstance(phase, str) or not phase:
                raise ValueError("Task exclusions require lifecycle_id and phase")
            digest, input_digest = record.get("grade_fcn_sha256"), record.get("input_sha256")
            if any(not isinstance(value, str) or len(value) != 64
                   or any(c not in "0123456789abcdef" for c in value) for value in (digest, input_digest)):
                raise ValueError("Task exclusions require current grader and frozen input SHA256 identities; regenerate older reports")
            tasks[(identity, phase)] = (digest, input_digest)
        return cls(source_exclusions=sources, task_exclusions=tasks)


def _task_folder(sample: dict) -> str | None:
    registry = Path(sample.get("environment_config_path") or "")
    return registry.parent.name if registry.name == LIFECYCLE else sample.get("id")


def _bundle_phase_context(sample: dict, phases: list, turn: dict) -> tuple[Path | None, str | None]:
    """Return (task_bundle_dir, phase_folder_name) when sample comes from a tasks/<name> folder."""
    raw_cfg = sample.get("environment_config_path") or ""
    if not raw_cfg:
        return None, None
    try:
        cfg_path = Path(resolve_data_path(raw_cfg))
    except FileNotFoundError:
        cfg_path = Path(raw_cfg)
    if cfg_path.name != LIFECYCLE or not cfg_path.is_file():
        return None, None
    try:
        folder_phase = phase_name({"phases": phases}, turn)
    except (KeyError, IndexError, StopIteration):
        folder_phase = None
    return cfg_path.parent.resolve(), folder_phase


def _phase_export_identity(sample: dict, folder_phase: str) -> str:
    """Bind an audit to actual training inputs, not mutable construction metadata."""
    inputs = []
    for turn, phases in turns_with_phases(sample):
        task = turn.get("best_task") or {}
        reference = task.get("reference") or {}
        committed_phase = phase_name({"phases": phases}, turn)
        inputs.append({
            "phase": committed_phase, "covered": task.get("covered"),
            "query": task.get("query"), "start_time": turn.get("start_time"),
            "initial_state": turn.get("init_state"),
            "active_envs": unlocked_envs(phases, turn, turn.get("init_state") or {}),
            "grade_fcn": task.get("grade_fcn"),
            "reference": {key: reference.get(key) for key in ("trajectory", "final_state")},
        })
        if committed_phase == folder_phase:
            return sha256_json(inputs)
    raise ValueError(f"No committed phase {folder_phase!r} in the export sample")


def _load_fresh_phase_grade(
    bundle_dir: Path | None, folder_phase: str | None, *, sample: dict | None = None,
) -> dict | None:
    """Match both current frozen files and, when supplied, the actual export inputs."""
    if bundle_dir is None or not folder_phase:
        return None
    phase_dir = bundle_dir / folder_phase
    grade_file = phase_dir / "grade.json"
    if not grade_file.is_file():
        return None
    try:
        grade = json.loads(grade_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(grade, dict):
        return None
    from src.grade.scanner import phase_input_sha256

    current_input = phase_input_sha256(phase_dir)
    if not current_input or grade.get("input_sha256") != current_input:
        return None
    reward_file = phase_dir / "reward.py"
    if not reward_file.is_file() or grade.get("grade_fcn_sha256") != hashlib.sha256(reward_file.read_bytes()).hexdigest():
        return None
    if sample is not None:
        try:
            frozen = load_query_sample(phase_dir)
            if _phase_export_identity(sample, folder_phase) != _phase_export_identity(frozen, folder_phase):
                return None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
    return grade


def _current_fingerprints(folder: Path, sample: dict) -> dict:
    """Rebuild the same frozen prompt/state/source identity used by task evaluation."""
    from src.eval.toolagent.core.task_eval_store import task_fingerprints
    from src.eval.toolagent.core.tasks import _make_bundle_task
    from src.eval.toolagent.runtime.common import _trajectory_to_messages as eval_messages

    header = json.loads((folder.parent / LIFECYCLE).read_bytes())
    history = []
    for si, scenario in enumerate(sample["scenarios"]):
        for ti, turn in enumerate(scenario["turns"]):
            if phase_name(scenario, turn) == folder.name:
                task = _make_bundle_task(
                    folder.parent, header, sample, scenario, turn, folder.name, si, ti, {}, history,
                )
                task["registry"] = {env: header["environment_bindings"][env] for env in task["envs"]}
                return task_fingerprints(task, task["private"])
            history.extend(eval_messages((turn.get("best_task", {}).get("reference") or {}).get("trajectory") or []))
    raise ValueError(f"No committed task: {folder}")


def _load_solver_eval(folder: Path, name: str, fingerprints: dict) -> dict:
    from src.eval.toolagent.core.task_eval_store import _safe_name

    _safe_name(name, "solver")
    info = json.loads((folder / "eval" / "solvers" / f"{name}.json").read_bytes())
    n = info.get("n_samples") if isinstance(info, dict) else None
    if (type(n) is not int or n < 1 or info.get("solver") != name
            or info.get("complete") is not True
            or info.get("judge_mode") != "grade" or not info.get("judge_id")
            or info.get("complete_attempts") != n or info.get("valid_judgments") != n):
        raise ValueError(f"Incomplete grade evaluation: {name}")
    _safe_name(info["judge_id"], "judge")
    for key, value in fingerprints.items():
        if info.get(key) != value:
            raise ValueError(f"Stale {name} evaluation: {key}")
    reward = info.get("mean_grade_reward")
    if (isinstance(reward, bool) or not isinstance(reward, (int, float))
            or not math.isfinite(reward) or not 0 <= reward <= 1):
        raise ValueError(f"Invalid mean_grade_reward: {name}")
    return info


def _load_sft_attempt(
    folder: Path, solver: str, index: int, info: dict, *, include_provenance: bool = False,
) -> dict:
    """A cached passing index must still identify the successfully judged rollout."""
    stem = f"{solver}__{index:03d}.json"
    attempt_bytes = (folder / "eval" / "attempts" / stem).read_bytes()
    judgment_bytes = (folder / "eval" / "judgments" / info["judge_id"] / stem).read_bytes()
    attempt = json.loads(attempt_bytes)
    judgment = json.loads(judgment_bytes)
    verdict, report = judgment.get("verdict") or {}, judgment.get("grade_report") or {}
    sample = next((row for row in info.get("samples", []) if row.get("sample_index") == index), {})
    if (not attempt.get("session_id") or attempt.get("solver") != solver
            or attempt.get("sample_index") != index
            or judgment.get("attempt_session_id") != attempt["session_id"]
            or ("session_id" in sample and sample["session_id"] != attempt["session_id"])
            or judgment.get("status") != "complete" or verdict.get("success") is not True
            or verdict.get("task_issues") or report.get("error") or report.get("reward") != 1.0):
        raise ValueError(f"Unverified SFT attempt: {stem}")
    if include_provenance:
        attempt["sft_selection"] = {
            "policy": "all_distinct_teacher", "source": "eval",
            "selected_trajectory_reward": 1.0,
            "selected_session_id": attempt["session_id"],
            "attempt_sha256": hashlib.sha256(attempt_bytes).hexdigest(),
            "judgment_sha256": hashlib.sha256(judgment_bytes).hexdigest(),
        }
    return attempt


def _check_rl_eval_band(
    sample: dict,
    phases: list,
    turn: dict,
    task: dict,
    rl_eval_filter: dict,
    reject,
) -> bool:
    """Keep RL phase only when tasks/<id>/<phase>/eval/solvers/<solver>.json reward lies in band."""
    bundle_dir, folder_phase = _bundle_phase_context(sample, phases, turn)
    if bundle_dir is None or not folder_phase:
        reject("eval_unbound_task")
        return False
    solver = rl_eval_filter["solver"]
    solver_file = bundle_dir / folder_phase / "eval" / "solvers" / f"{solver}.json"
    if not solver_file.is_file():
        reject("eval_missing")
        return False
    try:
        info = _load_solver_eval(bundle_dir / folder_phase, solver, _current_fingerprints(bundle_dir / folder_phase, sample))
    except (OSError, ValueError):
        reject("eval_invalid_or_stale")
        return False
    reward = info["mean_grade_reward"]
    min_r = float(rl_eval_filter.get("min_reward", 0.0))
    max_r = float(rl_eval_filter.get("max_reward", 1.0))
    if float(reward) <= min_r:
        reject("eval_reward_too_low")
        return False
    if float(reward) >= max_r:
        reject("eval_reward_saturated")
        return False
    if rl_eval_filter.get("require_variance") and not (float(info.get("reward_std") or 0.0) > 0.0):
        reject("eval_zero_variance")
        return False
    return True


def sft_schema_mode(options: dict | None) -> str:
    """Diversity exports are reasoning+action by default; legacy single remains unchanged."""
    options = options or {}
    mode = options.get("sft_schema", "auto")
    if mode == "auto":
        return "reasoning-action" if options.get("all_distinct_teacher") else "legacy-action"
    if mode not in {"legacy-action", "reasoning-action"}:
        raise ValueError(f"Invalid SFT schema: {mode!r}")
    return mode


def validate_reasoning_loss_weight(value: float) -> float:
    """Accept finite nonnegative weights; booleans are masks, not numeric weights."""
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError("reasoning_loss_weight must be finite, nonnegative, and numeric")
    return float(value)


def _reasoning_and_content(step: dict) -> tuple[str, str]:
    """Only use saved reasoning or a genuine nonempty leading think block."""
    content = step.get("content") if isinstance(step.get("content"), str) else ""
    reasoning = step.get("reasoning_content")
    if content.lstrip().startswith("<think>") and "</think>" in content:
        think, _, rest = content.lstrip()[len("<think>"):].partition("</think>")
        if not isinstance(reasoning, str) or not reasoning.strip():
            reasoning = think
        content = rest.lstrip()
    return reasoning.strip() if isinstance(reasoning, str) else "", content


def _has_supervised_final_reply(trajectory: list) -> bool:
    if not trajectory:
        return False
    final = trajectory[-1]
    raw_content = final.get("content")
    # A truncated leading think block is not visible final-answer content.
    if (isinstance(raw_content, str) and raw_content.lstrip().startswith("<think>")
            and "</think>" not in raw_content):
        return False
    _, content = _reasoning_and_content(final)
    return (final.get("role") == "assistant" and final.get("loss") is not False
            and bool(content.strip()))


def _tool_batch_mask_reasons(calls: list, responses: list) -> list[str]:
    """Fail closed only when call/response pairing or execution order is damaged."""
    if not isinstance(calls, list) or not isinstance(responses, list):
        return ["invalid_tool_batch_structure"]
    if len(calls) != len(responses):
        return ["unanswered_tool_batch"]
    reasons = []
    for call, response in zip(calls, responses):
        if not isinstance(call, dict) or not isinstance(response, dict):
            reasons.append("invalid_tool_batch_structure")
            continue
        if not call.get("name") or response.get("name") != call["name"]:
            reasons.append("mismatched_tool_response")
        # A repeated tool name cannot expose reordered responses on its own.
        # Compare recorded identities when present, but never invent missing IDs.
        for key in ("call_id", "tool_call_id", "id"):
            if call.get(key) is not None and response.get(key) is not None and call[key] != response[key]:
                reasons.append("mismatched_tool_response_id")
        if (call.get("id") is not None and response.get("tool_call_id") is not None
                and call["id"] != response["tool_call_id"]):
            reasons.append("mismatched_tool_response_id")
    return list(dict.fromkeys(reasons))


def _failed_tool_result(result) -> bool:
    """Inspect execution envelopes, never nested business records or keywords."""
    if isinstance(result, str):
        if result.startswith(("Error calling ", "Unknown function", "Invalid JSON")):
            return True
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if isinstance(result, str):
        return result.startswith(("Error calling ", "Unknown function", "Invalid JSON"))
    if not isinstance(result, dict):
        return False
    if (result.get("success") is False or bool(result.get("error")) or bool(result.get("error_code"))):
        return True
    # Canonical SFT responses wrap non-JSON execution text this way.
    return set(result) == {"result"} and _failed_tool_result(result["result"])


def _tool_call_failed(response: dict) -> bool:
    # Only the execution record's rejected flag is a transport rejection;
    # a returned business object can legitimately contain rejected=True.
    return response.get("rejected") is True or _failed_tool_result(response) or any(
        _failed_tool_result(response.get(key)) for key in ("result", "raw", "visible")
    )


def _sft_tool_response_content(response: dict) -> str:
    """Keep the existing visible response representation, including error context."""
    result = response.get("result", "")
    if isinstance(result, str):
        try:
            json.loads(result)
            return result
        except ValueError:
            return json.dumps({"result": result}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def _tool_call_mask_plan(trajectory: list, *, strict_ra: bool = False) -> dict:
    """Any masked call masks the contiguous canonical SFT tool-call batch.

    Duplicate detection follows saved executions and resets at user/phase
    boundaries. Empty response placeholders do not split an emitted batch.
    """
    plan, previous, phase, response_index = {}, None, None, None
    pending = []

    def finish_batch():
        reasons = list(dict.fromkeys(reason for batch in pending
                                     for call in batch["calls"] for reason in call["reasons"]))
        for batch in pending:
            batch["batch_reasons"], batch["loss"] = reasons, not reasons
            for call in batch["calls"]:
                if reasons and call["loss"]:
                    call["reasons"] = ["batch_contains_masked_tool_call"]
                call["loss"] = not reasons
        pending.clear()

    for index, step in enumerate(trajectory):
        role = step.get("role")
        if role == "assistant":
            reasoning, content = (_reasoning_and_content(step) if strict_ra else
                                  (step.get("reasoning_content"), step.get("content")))
            boundary = bool(reasoning or content)
        else:
            boundary = role == "user" or (role == "tool" and bool(step.get("content") or step.get("tools")))
        if boundary:
            finish_batch()
        current_phase = step.get("phase")
        if step.get("role") in {"user", "system"} or (current_phase is not None and current_phase != phase):
            previous = None
        if current_phase is not None:
            phase = current_phase
        if step.get("role") == "tool" and index != response_index:
            previous = None  # An orphan response must not create false adjacency.
        calls = step.get("tools") if step.get("role") == "assistant" else None
        if not calls:
            continue
        if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
            raise ValueError("Invalid tool call batch structure")
        following = trajectory[index + 1] if index + 1 < len(trajectory) else {}
        response_index = index + 1 if following.get("role") == "tool" else None
        responses = (following.get("tools") or []) if following.get("role") == "tool" else []
        batch_reasons = _tool_batch_mask_reasons(calls, responses)
        entries = []
        for call_index, call in enumerate(calls):
            reasons = list(batch_reasons)
            if step.get("loss") is False or call.get("loss") is False:
                reasons.append("existing_loss_false")
            # Raw execution errors may not survive visible-response truncation.
            recorded = call.get("sft_mask_reasons") or []
            if not isinstance(recorded, list) or any(not isinstance(reason, str) for reason in recorded):
                raise ValueError("Invalid per-call mask reasons")
            reasons.extend(recorded)
            identity = None
            if not batch_reasons:
                response = responses[call_index]
                if _tool_call_failed(response):
                    reasons.append("failed_tool_call")
                try:
                    call_digest = tool_call_trajectory_sha256([{"role": "assistant", "tools": [call]}])
                    # Use the same serialization as the emitted tool_response;
                    # strict hashing rejects duplicate keys, nonfinite/lossy JSON.
                    response_digest = tool_call_trajectory_sha256([{"role": "assistant", "tools": [{
                        "name": "response", "arguments": '{"response":' + _sft_tool_response_content(response) + '}',
                    }]}])
                    identity = (call_digest, response_digest)
                except (TypeError, ValueError):
                    pass  # Unknown equality is not proof of a duplicate.
                if identity is not None and identity == previous:
                    reasons.append("adjacent_identical_tool_call_and_response")
            reasons = list(dict.fromkeys(reasons))
            entries.append({"trajectory_step": index, "call_index": call_index,
                            "tool_name": call.get("name"), "reasons": reasons, "loss": not reasons})
            # Retain failed/already-masked predecessors; never bridge a damaged batch.
            previous = identity
        plan[index] = {"batch_reasons": batch_reasons, "calls": entries}
        pending.append(plan[index])
    finish_batch()
    return plan


def _masked_reasoning_steps(trajectory: list, mask_plan: dict) -> set[int]:
    """Associate reasoning fragments with the next call batch, never a later turn.

    Separate assistant reasoning messages belong to the following calls until an
    emitted user/observation or earlier call intervenes. Empty tool placeholders
    and skipped system records are not message boundaries.
    """
    masked, preceding = set(), []
    for index, step in enumerate(trajectory):
        role = step.get("role")
        if role == "assistant":
            preceding.append(index)
            if step.get("tools"):
                if not mask_plan[index]["loss"]:
                    masked.update(preceding)
                preceding.clear()
        elif role == "user" or (role == "tool" and (step.get("content") or step.get("tools"))):
            preceding.clear()
    return masked


def _sft_call_schema_issue(call: dict, tools: list[dict]) -> str | None:
    """Validate exactly the corrected advertised schema plus closed Python kwargs."""
    from src.rollout.slime.format_mask import _schema_validator

    functions = {tool["function"]["name"]: tool["function"] for tool in tools}
    name = call.get("name")
    if name not in functions:
        return f"unknown_tool:{name}"
    arguments = call.get("arguments")
    try:
        # The canonicalizer also rejects duplicate keys, NaN and lossy JSON shapes.
        tool_call_trajectory_sha256([{"role": "assistant", "tools": [call]}])
        arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (TypeError, ValueError):
        return f"invalid_json_arguments:{name}"
    schema = functions[name].get("parameters") or {"type": "object", "properties": {}}
    extra = set(arguments) - set(schema.get("properties") or {})
    # build_schema_from_fn rejects **kwargs; additionalProperties omitted by
    # transformers therefore does NOT authorize unknown top-level parameters.
    if extra:
        return f"unexpected_parameters:{name}:{','.join(sorted(extra))}"
    errors = sorted(_schema_validator(json.dumps(schema, sort_keys=True)).iter_errors(arguments),
                    key=lambda error: (str(list(error.absolute_path)), error.message))
    if errors:
        error = errors[0]
        return f"schema:{name}:{'/'.join(map(str, error.absolute_path))}:{error.validator}"
    return None


def _validate_reasoning_action_attempt(attempt: dict, tools: list[dict]) -> tuple[str | None, dict]:
    """Filter before ranking/dedup/capping so a valid same-teacher attempt can win."""
    trajectory = attempt.get("trajectory") or []
    audit = {"schema": "reasoning-action", "masked_tool_batches": [], "masked_tool_calls": [],
             "supervised_tool_calls": 0, "tool_call_loss_policy": "any-masked-call-masks-batch-and-reasoning-v2"}
    if not any(_reasoning_and_content(step)[0] for step in trajectory
               if step.get("role") == "assistant" and step.get("loss") is not False):
        return "missing_current_reasoning", audit
    if not _has_supervised_final_reply(trajectory):
        return "missing_current_supervised_final_reply", audit
    try:
        mask_plan = _tool_call_mask_plan(trajectory, strict_ra=True)
    except ValueError:
        return "invalid_current_tool_batch_structure", audit
    for index, batch in mask_plan.items():
        calls = trajectory[index]["tools"]
        reasons = batch["batch_reasons"]
        if reasons:
            audit["masked_tool_batches"].append({"trajectory_step": index, "reasons": reasons,
                                                  "tool_names": [call.get("name") for call in calls]})
        for call, mask in zip(calls, batch["calls"]):
            if not mask["loss"]:
                audit["masked_tool_calls"].append(dict(mask))
                continue
            if issue := _sft_call_schema_issue(call, tools):
                return f"invalid_current_tool_call:{issue}", audit
            audit["supervised_tool_calls"] += 1
    if not audit["supervised_tool_calls"]:
        return "no_valid_current_supervised_action", audit
    masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
    if not any(_reasoning_and_content(step)[0] for index, step in enumerate(trajectory)
               if step.get("role") == "assistant" and step.get("loss") is not False
               and index not in masked_reasoning):
        return "no_valid_current_supervised_reasoning", audit
    return None, audit


def _eval_attempt_to_sft_attempt(query: str, attempt: dict, *, tool_names: set[str] | None = None) -> dict | None:
    """Convert a saved src.eval.toolagent rollout record into a trainable SFT attempt dict."""
    if attempt.get("status") != "complete" or attempt.get("termination_reason") != "assistant_final":
        return None
    final_reply = str(attempt.get("final_reply") or "").strip()
    if not final_reply or not query.strip():
        return None
    steps = attempt.get("steps") or []
    if not steps or any(step.get("malformed") or step.get("execution_skipped") for step in steps):
        return None
    for step in steps:
        calls, results = step.get("tool_calls") or [], step.get("tool_results") or []
        if _tool_batch_mask_reasons(calls, results):
            return None
        for call in calls:
            if tool_names is not None and call.get("name") not in tool_names:
                return None
            arguments = call.get("arguments")
            try:
                arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
            except ValueError:
                return None
            if not isinstance(arguments, dict):
                return None

    trajectory: list[dict] = [{"role": "user", "content": query}]
    for step in steps:
        msg = step.get("assistant_message") or {}
        reasoning, content = _reasoning_and_content(msg)
        entry: dict = {"role": "assistant", "content": content}
        if msg.get("loss") is False or step.get("loss") is False:
            entry["loss"] = False
        if reasoning:
            entry["reasoning_content"] = reasoning
        tcalls = step.get("tool_calls") or []
        if tcalls:
            entry["tools"] = []
            for tc, response in zip(tcalls, step.get("tool_results") or []):
                converted_call = {"name": tc.get("name", ""), "arguments": tc.get("arguments", "{}")}
                if tc.get("loss") is False:
                    converted_call["loss"] = False
                # Preserve raw error detection without replacing the visible context
                # or transferring one rejected call's mask to its normal siblings.
                if _tool_call_failed(response):
                    converted_call["sft_mask_reasons"] = ["failed_tool_call"]
                entry["tools"].append(converted_call)
        trajectory.append(entry)

        tresults = step.get("tool_results") or []
        if tresults:
            trajectory.append({
                "role": "tool",
                "content": "",
                "tools": [
                    {
                        "name": tr.get("name") or "",
                        "result": tr.get("visible") if tr.get("visible") is not None else tr.get("raw", ""),
                    }
                    for tr in tresults
                ],
            })
    if trajectory[-1].get("role") != "assistant" or not str(trajectory[-1].get("content") or "").strip():
        return None
    return {
        "trajectory": trajectory,
        "termination_reason": "assistant_final",
        "judge": {"decision": True},
        "eval_solver": attempt.get("solver"),
        "eval_sample_index": attempt.get("sample_index"),
    }


def _load_bound_sft_attempts(
    sample: dict,
    phases: list,
    turn: dict,
    task: dict,
    sft_options: dict,
    reject,
    *,
    tool_names: set[str],
    tools: list[dict],
    log: ExportLog | None = None,
) -> list[dict] | None:
    """Select verified SFT attempts using tasks/<id>/<phase>/grade.json and <phase>/eval/."""
    strict_ra = sft_schema_mode(sft_options) == "reasoning-action"

    def eligible(attempt: dict, source: str) -> bool:
        if not strict_ra:
            if not _has_supervised_final_reply(attempt.get("trajectory") or []):
                reject(f"sft_candidate_excluded:{source}:missing_current_supervised_final_reply")
                return False
            return True
        problem, audit = _validate_reasoning_action_attempt(attempt, tools)
        if log is not None:
            log.masked.extend({"task": _task_folder(sample), "phase": folder_phase, "candidate": source,
                               "mask_scope": "batch", "disposition": "candidate_excluded" if problem else "eligible_masked_context", **batch}
                              for batch in audit["masked_tool_batches"])
            log.masked.extend({"task": _task_folder(sample), "phase": folder_phase, "candidate": source,
                               "mask_scope": "tool_call", "disposition": "candidate_excluded" if problem else "eligible_masked_context", **call}
                              for call in audit["masked_tool_calls"])
        if problem:
            reject(f"sft_candidate_excluded:{source}:{problem}")
            return False
        return True

    mode = sft_options.get("trajectory_source", "reference")
    distinct_teacher = sft_options.get("all_distinct_teacher")
    require_grade = bool(sft_options.get("require_grade"))
    exclusions: ExportLog | None = sft_options.get("exclusions")
    bundle_dir, folder_phase = _bundle_phase_context(sample, phases, turn)
    current_sha = None
    if bundle_dir is not None and folder_phase and (bundle_dir / folder_phase / "reward.py").is_file():
        current_sha = hashlib.sha256((bundle_dir / folder_phase / "reward.py").read_bytes()).hexdigest()
    elif isinstance(task.get("grade_fcn"), str) and task["grade_fcn"]:
        current_sha = sha256_text(task["grade_fcn"])

    grade = _load_fresh_phase_grade(bundle_dir, folder_phase, sample=sample)
    if grade is None and require_grade:
        reject("missing_or_stale_grade")
        return None
    decision = (grade or {}).get("decision") or {}
    if grade is not None and _grade_blocks_sft_reference(grade):
        reject(f"grade_{decision.get('status', 'excluded')}")
        return None

    if mode == "reference":
        if (ref := _valid_reference(task)) and eligible(ref, "reference"):
            return [ref]
        reject("invalid_reference")
        return None

    eval_candidates: list[dict] = []
    # A passing rollout judged by quarantined code is not a verified SFT target.
    # Bundled quarantine is mandatory even for callers without a log/options
    # report (notably the reward splitter); an audited reference may still be safe.
    source_exclusions = _QUARANTINED_SOURCES | (exclusions.source_exclusions if exclusions is not None else frozenset())
    precision_blocked = bool(
        (current_sha and current_sha in source_exclusions)
        or (grade is not None and decision.get("eval_grade_safe", decision.get("status") == "passed") is False)
    )
    if bundle_dir is not None and folder_phase and not precision_blocked:
        phase_eval = bundle_dir / folder_phase / "eval"
        solvers_dir = phase_eval / "solvers"
        solvers_map = {}
        fingerprints = _current_fingerprints(bundle_dir / folder_phase, sample)
        if solvers_dir.is_dir():
            for sf in sorted(solvers_dir.glob("*.json")):
                try:
                    solvers_map[sf.stem] = _load_solver_eval(bundle_dir / folder_phase, sf.stem, fingerprints)
                except (OSError, ValueError):
                    continue

        student_name = sft_options.get("student_solver")
        max_student_r = sft_options.get("max_student_reward")
        max_student_sr = sft_options.get("max_student_pass_rate")
        if student_name and (max_student_r is not None or max_student_sr is not None):
            s_info = solvers_map.get(student_name)
            if s_info is None:
                reject("sft_eval_student_missing")
                return None
            s_r, s_sr = s_info.get("mean_grade_reward"), s_info.get("success_rate")
            if max_student_r is not None and isinstance(s_r, (int, float)) and float(s_r) > float(max_student_r):
                reject("sft_student_reward_above_cap")
                return None
            if max_student_sr is not None and isinstance(s_sr, (int, float)) and float(s_sr) > float(max_student_sr):
                reject("sft_student_pass_rate_above_cap")
                return None

        teacher_name = sft_options.get("teacher_solver")
        chosen_solvers = (
            ([teacher_name] if teacher_name in solvers_map else []) if teacher_name else
            [name for name, _ in sorted(
                solvers_map.items(),
                key=lambda kv: (-(kv[1].get("mean_grade_reward") or kv[1].get("success_rate") or 0.0), kv[0]),
            )]
        )
        if sft_options.get("solver_order"):
            chosen_solvers = [name for name in sft_options["solver_order"] if name in solvers_map]
        max_samples = max(1, int(sft_options.get("max_samples_per_task", 1)))
        query = task.get("query", "")
        ranked_attempts: list[tuple[tuple, dict]] = []
        for s_name in chosen_solvers:
            for sample_idx in solvers_map[s_name].get("clean_passing_samples") or []:
                raw_att = _load_sft_attempt(
                    bundle_dir / folder_phase, s_name, int(sample_idx), solvers_map[s_name],
                    include_provenance=bool(distinct_teacher),
                )
                converted = _eval_attempt_to_sft_attempt(query, raw_att, tool_names=tool_names)
                if converted is None:
                    if strict_ra:
                        reject(f"sft_candidate_excluded:{s_name}__{int(sample_idx):03d}:invalid_eval_structure")
                    continue
                if eligible(converted, f"{s_name}__{int(sample_idx):03d}"):
                    if distinct_teacher:
                        try:
                            digest = tool_call_trajectory_sha256(converted["trajectory"])
                        except ValueError:
                            reject(f"sft_candidate_excluded:{s_name}__{int(sample_idx):03d}:invalid_tool_call_fingerprint")
                            continue
                        converted["sft_selection"] = {
                            **raw_att["sft_selection"], "tool_call_sha256": digest,
                            "duplicate_sample_indices": [int(sample_idx)],
                        }
                    rank_key = (
                        int(raw_att.get("num_rejected_calls") or 0),
                        len(raw_att.get("steps") or ()),
                        int((raw_att.get("usage") or {}).get("completion_tokens") or 0),
                        int(sample_idx),
                    )
                    ranked_attempts.append((rank_key, converted))
            if ranked_attempts and (teacher_name is None or distinct_teacher):
                break
        ranked_attempts.sort(key=lambda pair: pair[0])
        if distinct_teacher:
            # Sorting first preserves the existing best representative, not the
            # first cached sample. Collect duplicates before applying any cap.
            distinct = {}
            for _, item in ranked_attempts:
                selection = item["sft_selection"]
                digest = selection["tool_call_sha256"]
                if digest in distinct:
                    distinct[digest]["sft_selection"]["duplicate_sample_indices"].extend(
                        selection["duplicate_sample_indices"],
                    )
                else:
                    distinct[digest] = item
            eval_candidates = list(distinct.values())
            for item in eval_candidates:
                selection = item["sft_selection"]
                selection["duplicate_sample_indices"] = sorted(set(selection["duplicate_sample_indices"]))
            if eval_candidates and eval_candidates[0]["eval_solver"] != distinct_teacher:
                eval_candidates = eval_candidates[:1]
        else:
            eval_candidates = [item for _, item in ranked_attempts[:max_samples]]

    if eval_candidates:
        return eval_candidates
    if mode == "eval_then_reference":
        if (ref := _valid_reference(task)) and eligible(ref, "reference"):
            return [ref]
    reject("sft_no_verified_eval_trajectory" if not precision_blocked else "sft_grader_precision_blocked")
    return None


def _training_turns(
    sample: dict,
    *,
    require_trust: bool,
    require_grade: bool = False,
    sft_options: dict | None = None,
    tool_manager=None,
    log: ExportLog | None = None,
    rl_admission: str = "qualification",
) -> list:
    """Each committed turn's selected task, with the history of earlier committed turns."""
    result = []
    unsafe_history = False
    waived_history = False
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    eval_sft = not require_trust and (sft_options or {}).get("trajectory_source") in {"eval", "eval_then_reference"}
    for turn, phases in turns_with_phases(sample):
        if log is not None:
            log.counts["turns_seen"] += 1
        selected = selected_task_turn(sample, turn)
        reject = (lambda reason: log.reject(sample, turn, reason)) if log is not None else (lambda reason: None)
        task = turn.get("best_task")
        task = task if isinstance(task, dict) else {}
        admitted = None
        if eval_sft:
            if selected and isinstance(task.get("query"), str) and task["query"].strip():
                envs = unlocked_envs(phases, turn, turn.get("init_state") or {}) or sample.get("envs") or []
                tools = tool_manager.filter_tools(envs)
                tool_names = {tool["function"]["name"] for tool in tools}
                if attempts := _load_bound_sft_attempts(
                    sample, phases, turn, task, sft_options or {}, reject, tool_names=tool_names, tools=tools, log=log,
                ):
                    admitted = (task, attempts)
        else:
            admitted = _task_and_attempts(
                turn, require_trust=require_trust and rl_admission == "qualification", reject=reject,
            )
            if admitted is not None:
                bundle_dir, folder_phase = _bundle_phase_context(sample, phases, turn)
                grade = _load_fresh_phase_grade(bundle_dir, folder_phase, sample=sample)
                if require_trust:
                    if grade is None and (require_grade or rl_admission == "grade"):
                        reject("missing_or_stale_grade")
                        admitted = None
                    elif grade is not None:
                        decision = grade.get("decision") or {}
                        if decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
                            reject(f"grade_{decision.get('status', 'excluded')}")
                            admitted = None
                        elif decision.get("rl_tier") == "sft_only" and rl_admission != "grade":
                            reject("grade_sft_only")
                            admitted = None
                elif grade is None and require_grade:
                    reject("missing_or_stale_grade")
                    admitted = None
                elif grade is not None and _grade_blocks_sft_reference(grade):
                    reject(f"grade_{(grade.get('decision') or {}).get('status', 'excluded')}")
                    admitted = None

        # Current replacements do not erase unsafe committed references in later prompts.
        reference = task.get("reference") or {}
        unsafe_history |= _quarantined_reference(reference)
        if unsafe_history and admitted is not None:
            reject("reference_history_exclusion")
            admitted = None
        if not require_trust:
            acceptance = quality_acceptance(task.get("construction"))
            if log is not None:
                log.counts[f"quality_acceptance_{acceptance['status']}"] += 1
            if (waived_history or acceptance["status"] == "waived") and admitted is not None:
                reject("quality_history_exclusion" if waived_history else
                       "quality_waiver:" + ",".join(acceptance["reasons"]))
                admitted = None
            waived_history |= (acceptance["status"] == "waived" and isinstance(reference, dict)
                               and bool(reference.get("trajectory")))
        if admitted is not None and require_trust:
            source = sha256_text(admitted[0]["grade_fcn"])
            exclusions = log.source_exclusions if log is not None else _QUARANTINED_SOURCES
            if source in exclusions:
                reject("source_exclusion")
                admitted = None
            task_key = (sample.get("id"), turn.get("phase"))
            exclusion = log.task_exclusions.get(task_key) if log is not None else None
            if admitted is not None and exclusion is not None and exclusion[0] == source:
                registry = Path(sample.get("environment_config_path") or "")
                if registry.name == LIFECYCLE:
                    from src.grade.scanner import _files, _hash, scan_task_phases

                    phase = scan_task_phases([registry.parent / turn["phase"]])[-1]
                    frozen = load_query_sample(phase.folder)
                    effective = {item["phase"]: (item, unlocked_envs(ladder, item, item.get("init_state") or {}))
                                 for item, ladder in turns_with_phases(sample)}
                    matches = all(effective.get(item["phase"]) == (
                        item, unlocked_envs(ladder, item, item.get("init_state") or {}))
                        for item, ladder in turns_with_phases(frozen))
                    if matches and _hash(_files(phase, diagnostics=True)) == exclusion[1]:
                        reject("task_quality_exclusion")
                        admitted = None
        reference = task.get("reference")
        reference = reference if isinstance(reference, dict) else {}
        envs = unlocked_envs(phases, turn, turn.get("init_state") or {}) or sample.get("envs") or []
        for env in set(envs) | set(turn.get("init_state") or {}) | set(reference.get("final_state") or {}):
            if env.lower() in builtin:
                raise ValueError(f"Builtin environment {env} cannot be exported for training.")
        # Earlier committed references also become training history, even when their row is skipped.
        for step in reference.get("trajectory") or []:
            if step.get("role") not in {"assistant", "tool"}:
                continue
            for call in step.get("tools") or []:
                name = call.get("name") or ""
                if name.lower().split("_", 1)[0] in builtin:
                    raise ValueError(f"Builtin tool {name} cannot be exported in training trajectories.")
        exportable = []
        if admitted is not None:
            if selected:
                exportable.append(admitted)
            elif log is not None:
                log.counts["skipped_not_selected_phase"] += 1
        result.append((turn, phases, exportable))
    return result


def load_raw_data(raw_data_folders) -> list:
    """Load QueryGen sample files from one or more folders as ``[(path, sample)]``."""
    if isinstance(raw_data_folders, (str, Path)):
        raw_data_folders = [raw_data_folders]

    samples, seen = {}, set()
    for raw_data_folder in raw_data_folders:
        folder = Path(raw_data_folder)
        files = query_sample_paths(folder)
        if not files:
            print(f"⚠️ No sample files found in {folder}")

        for f in files:
            f = f.resolve()
            identity = f
            if f.is_file() and f.name in {LIFECYCLE, "task.json"}:
                identity = identity.parent
            if identity in seen:
                continue
            seen.add(identity)
            try:
                data = load_query_sample(f)
            except Exception as e:
                print(f"⚠️ Bad json, skip {f}: {e}")
                continue
            if not is_query_sample(data):
                print(f"⚠️ Not a QueryGen sample, skip {f}")
                continue
            if not f.is_file() or f.name in {LIFECYCLE, "task.json"}:
                identity = Path(resolve_data_path(data["environment_config_path"])).resolve()
            selection = data.get("task_selection")
            phase = (selection["scenario"], selection["turn"]) if selection else None
            lifecycle = samples.setdefault(identity, {})
            if phase is None:
                lifecycle.clear()
            elif None in lifecycle:
                continue
            lifecycle.setdefault(phase, (str(f), data))
    return [item for lifecycle in samples.values() for item in lifecycle.values()]


def split_raw_data(samples: list, train_val_split_ratio: float = 1.0):
    """Keep a lifecycle's task folders in the same train/val partition."""
    if not 0 <= train_val_split_ratio <= 1:
        raise ValueError("train_val_split_ratio must be between 0 and 1")
    samples = list(samples)
    if not samples:
        return [], []
    # A hash of the lifecycle id, not folder order: sorted names put one domain's last folders in val
    groups = sorted(dict.fromkeys(sample.get("id") or path for path, sample in samples),
                    key=lambda group: sha256_text(str(group)))
    train_ids = set(groups[:int(len(groups) * train_val_split_ratio)])
    train = [item for item in samples if (item[1].get("id") or item[0]) in train_ids]
    val = [item for item in samples if (item[1].get("id") or item[0]) not in train_ids]
    print(f"✅ Split {len(samples)} file(s) into {len(train)} train / {len(val)} val")
    return train, val


def _task_metrics(task: dict, reference: dict) -> dict:
    """Per-task construction metrics carried into RL rows for filtering and curricula."""
    construction = task.get("construction") or {}
    review = (construction.get("judges") or {}).get("review") or {}
    items = review.get("items") or {}
    quality = review_quality_metrics(items)
    return {
        "grade_score": float(reference.get("grade_score") or 0.0),
        "solver_probe": probe_outcome(construction.get("solver_probe")),
        "quality_status": quality["attribution_status"],
        **({"quality": quality} if quality["attribution_status"] != "unknown" else {}),
        "quality_acceptance": quality_acceptance(construction),
        **({"difficulty_profile": construction["difficulty_profile"]}
           if isinstance(construction.get("difficulty_profile"), dict) else {}),
        **({"assessments": [{key: value for key, value in run.items() if key != "trials"}
                            for run in construction["assessments"]]} if construction.get("assessments") else {}),
    }


def _task_difficulty(task: dict, reference: dict) -> dict:
    """Uncalibrated structural workload; unknown effects stay unassessed, not easy."""
    trajectory = reference.get("trajectory") or []
    profile = reference_profile(trajectory)
    raw_checks = (task.get("spec") or {}).get("checks") or []
    checks = len(raw_checks)
    return {
        "level": workload_level(profile, raw_checks), **profile, "checks": checks,
        "reference_calls": len(_gold_tool_calls(trajectory)),
        "levers": [lever.get("lever") for lever in (task.get("spec") or {}).get("levers") or []],
    }


def _row_identity(sample: dict, phases: list, turn: dict, task: dict, *, grade: dict | None = None) -> dict:
    """Persist the phase clock, verified qualification identity and curation decision."""
    phase_id = (task.get("covered") or [None])[0]
    bundle_dir, folder_phase = _bundle_phase_context(sample, phases, turn)
    extra = {}
    if sample.get("id"):
        extra["lifecycle_id"] = sample["id"]
    if folder_phase:
        extra["phase"] = folder_phase
    if bundle_dir is not None:
        extra["task_path"] = portable_path(bundle_dir)
    if grade is not None:
        return {
            "id": f"{sample.get('id')}:{phase_id}", "phase_id": phase_id, **extra,
            "start_time": turn.get("start_time", ""), "grade_trustworthy": True,
            "grade_fcn_sha256": grade["grade_fcn_sha256"],
            "phase_grade": {key: grade[key] for key in (
                "input_sha256", "grade_fcn_sha256", "decision",
            )},
            "curation": {"decision": "admit", "reason": "current_phase_grade"},
        }
    return {
        "id": f"{sample.get('id')}:{phase_id}",
        "phase_id": phase_id,
        **extra,
        "start_time": turn.get("start_time", ""),
        "grade_trustworthy": task["grade_trustworthy"],
        "qualification": dict(task["construction"]["qualification"]),
        "input_identity": dict(task["construction"]["input_identity"]),
        "grade_fcn_sha256": task["construction"]["qualification"]["grade_fcn_sha256"],
        "assessment_verdict": assessment_verdict(task["construction"]),
        "curation": {"decision": "admit", "reason": "current_qualification"},
    }


def _frozen_bindings(sample: dict) -> tuple[Path, dict]:
    """Check the task-local boundary before any frozen module can be imported."""
    registry = Path(resolve_data_path(sample["environment_config_path"]))
    bindings = json.loads(registry.read_text(encoding="utf-8")).get("environment_bindings")
    if not isinstance(bindings, dict):
        raise ValueError("RL export requires a task's frozen environment_bindings, not a shared registry")
    snapshots = registry.parent.resolve() / "envs"
    for env, binding in bindings.items():
        relative = Path(binding["path"])
        path = (registry.parent / relative).resolve()
        if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(snapshots):
            raise ValueError(f"{env} does not point into the task's frozen envs/: {path}")
    return registry, bindings


def _snapshot_paths(sample: dict, active_envs: list[str], tool_manager: ToolManager) -> dict:
    """The active phase's frozen files, with hashes of the exact qualified code."""
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    for env in active_envs:
        if env.lower() in builtin:
            raise ValueError(f"Builtin environment {env} cannot be exported for training.")
    registry, bindings = _frozen_bindings(sample)
    if len({env.lower() for env in active_envs}) != len(active_envs):
        raise ValueError(f"Active environment names must be unique ignoring case: {active_envs}")
    paths = {}
    for env in active_envs:
        # Reject here what the training loader would reject on every rollout.
        if not ENVIRONMENT_NAME.fullmatch(env) or not tool_manager._servers[env]["tool_names"]:
            raise ValueError(f"{env} cannot be loaded for training: invalid name or no public tools")
        binding = bindings[env]
        path = (registry.parent / binding["path"]).resolve()
        source = path.read_bytes()
        digest = hashlib.sha256(source).hexdigest()
        if str(binding.get("sha256")).lower() != digest:
            raise ValueError(f"Frozen environment hash mismatch: {env}")
        if source != tool_manager._servers[env]["source_code"]:
            raise ValueError(f"Frozen environment changed during export: {env}")
        paths[env] = {"path": portable_path(path), "sha256": digest}
    if not paths:
        raise ValueError("RL export requires at least one active frozen environment")
    return paths



def _verified_export_turns(sample, training_turns, tool_manager, log):
    """Recompute immutable candidate inputs once, after the frozen import boundary."""
    verified = []
    previous = []
    for turn, phases, exportable in training_turns:
        task = turn.get("best_task") or {}
        if exportable:
            construction = task["construction"]
            stored = construction["input_identity"]
            identity = candidate_input_identity(
                tool_manager,
                opening=turn.get("init_state") or {}, query=task.get("query", ""),
                spec=task["spec"], evidence=construction.get("evidence") or {},
                tool_calls=construction.get("tool_calls") or [], history=render_turns(previous),
                opening_time=turn.get("start_time", ""),
                active_envs=unlocked_envs(phases, turn, turn.get("init_state") or {}),
                version=stored.get("version", 1),
            )
            if identity != stored:
                if log is not None:
                    log.reject(sample, turn, "stale_input_identity")
                exportable = []
        verified.append((turn, phases, exportable))
        reference = task.get("reference")
        previous.append(Turn(best_task=Task(
            query=task.get("query", ""),
            reference=Attempt(trajectory=reference.get("trajectory") or []) if isinstance(reference, dict) else None,
        )))
    return verified



def _system_message(turn: dict) -> dict:
    """The assistant prompt with the clock the task was validated under."""
    return {"role": "system", "content": INSTRUCTION.strip() + current_time_note(turn.get("start_time", ""))}


def convert_to_slime_format(
    sample: dict,
    *,
    tool_manager=None,
    log: ExportLog | None = None,
    require_grade: bool = False,
    rl_eval_filter: dict | None = None,
    admission: str = "qualification",
) -> list:
    """Export frozen RL tasks using generation qualification or current standalone grading."""
    if admission not in {"qualification", "grade"}:
        raise ValueError(f"Unknown RL admission policy: {admission}")
    training_turns = _training_turns(
        sample, require_trust=True, require_grade=require_grade, tool_manager=tool_manager, log=log,
        rl_admission=admission,
    )
    own_manager = tool_manager is None and any(exportable for _, _, exportable in training_turns)
    if own_manager:
        tool_manager = _sample_tool_manager(sample, frozen=True)
    try:
        if admission == "qualification":
            training_turns = _verified_export_turns(sample, training_turns, tool_manager, log)
        return _slime_rows(sample, tool_manager, log, training_turns, rl_eval_filter=rl_eval_filter, admission=admission)
    finally:
        if own_manager:
            tool_manager.shutdown()


def _slime_rows(sample, tool_manager, log, training_turns, *, rl_eval_filter: dict | None = None, admission="qualification"):
    rows = []
    history = []
    for turn, phases, exportable in training_turns:
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)
        reject = (lambda reason: log.reject(sample, turn, reason)) if log is not None else (lambda reason: None)

        for task, _ in exportable:
            if rl_eval_filter is not None and not _check_rl_eval_band(
                sample, phases, turn, task, rl_eval_filter, reject
            ):
                continue
            reference = task.get("reference")
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            query = task.get("query", "")
            grade = None
            if admission == "grade":
                grade = _load_fresh_phase_grade(*_bundle_phase_context(sample, phases, turn), sample=sample)
                if grade is None:
                    raise ValueError("Phase grade changed during export")
            identity = _row_identity(sample, phases, turn, task, grade=grade)
            env_paths = _snapshot_paths(sample, unlocked, tool_manager)

            prompt = [_system_message(turn)]
            prompt.extend(history)
            prompt.append({"role": "user", "content": query})

            if log is not None:
                log.counts["exported"] += 1
            rows.append({
                "id": identity["id"],
                "prompt": prompt,
                "label": {"ground_truth": gold_calls},
                "metadata": {
                    **{key: value for key, value in identity.items() if key != "id"},
                    "envs": env_paths,
                    "initial_state": init_state,
                    "final_state": reference.get("final_state") or {},
                    "grade_fcn": task.get("grade_fcn") or "",
                    "metrics": _task_metrics(task, reference),
                    "difficulty": _task_difficulty(task, reference),
                },
            })
        # Add the best attempt to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        best_traj = reference.get("trajectory") if isinstance(reference, dict) else None
        if best_traj:
            history.extend(_trajectory_to_messages(best_traj))
    return rows


def convert_to_swift_format(
        sample: dict,
        tool_manager: ToolManager,
        *,
        sft_options: dict | None = None,
        log: ExportLog | None = None,
    ) -> list:
    """Export native MS-Swift agent messages with conservative batch loss masks.

    Swift 4.6.2 renders JSON literals and preserves message loss natively with
    template_backend=swift. No ToolAgent training plugin is required.
    """
    def _trajectory_to_swift_messages(
            trajectory: list, think: bool = True, loss: bool = True,
            *, mask_records: list | None = None, message_offset: int = 0,
        ) -> list:
        messages = []
        # Match emitted text boundaries in both schemas, including empty think blocks.
        mask_plan = _tool_call_mask_plan(trajectory, strict_ra=think)
        masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
        for index, step in enumerate(trajectory):
            role, content = step["role"], step["content"]
            assert isinstance(content, str)
            reasoning_content = step.get("reasoning_content")
            if think and role == "assistant":
                reasoning_content, content = _reasoning_and_content(step)
            if role == "user":
                assert content, f"User content should never be empty: {content}."
                messages.append({"role": "user", "content": content})
            elif role == "assistant":
                step_loss = loss and step.get("loss") is not False
                # Mask the reasoning associated with a rejected batch, not later recovery.
                if reasoning_content and think:
                    assert isinstance(reasoning_content, str)
                    reasoning_loss = step_loss and index not in masked_reasoning
                    reasoning_message = {"role": "assistant", "content": f"<think>\n{reasoning_content}\n</think>\n",
                                         "loss": reasoning_loss and reasoning_weight > 0}
                    if reasoning_weight != 1:
                        reasoning_message["loss_scale"] = reasoning_weight if reasoning_loss else 0.0
                    messages.append(reasoning_message)
                if content:
                    messages.append({"role": "assistant", "content": content, "loss": step_loss})
                tools = step.get("tools")
                if tools:
                    call_loss = step_loss and mask_plan[index]["loss"]
                    for tc, mask in zip(tools, mask_plan[index]["calls"]):
                        name = tc["name"]
                        args = tc["arguments"]
                        if isinstance(args, str):
                            args = to_JSON(args)
                        tool_call = serialize_tool_call(name, args)
                        if mask_records is not None and not call_loss:
                            mask_records.append({**mask, "message_index": message_offset + len(messages),
                                                 "loss": False})
                        # Native Swift keeps the first call's flags when merging;
                        # every call in this batch must have the same loss.
                        messages.append({"role": "tool_call", "content": tool_call, "loss": call_loss})
            elif role == "tool":
                # content
                if content:
                    messages.append({"role": "user", "content": content})
                # tool responses
                for tr in step.get("tools") or []:
                    messages.append({"role": "tool_response", "content": _sft_tool_response_content(tr)})
        return messages

    def _is_trainable(attempt: dict) -> bool:
        """Check whether an attempt is trainable."""
        # Judge decision is true
        if not (attempt.get("judge") or {}).get("decision"):
            return False

        # Terminate reason is assistant_final or max_step
        if attempt.get("termination_reason") not in ("assistant_final", "max_step"):
            return False

        # End with valid assistant message
        return _has_supervised_final_reply(attempt.get("trajectory") or [])

    rows = []
    history = []
    history_quality = []
    strict_ra = sft_schema_mode(sft_options) == "reasoning-action"
    reasoning_weight = validate_reasoning_loss_weight((sft_options or {}).get("reasoning_loss_weight", 1.0))
    distinct_teacher = (sft_options or {}).get("all_distinct_teacher")
    if distinct_teacher is not None and (not isinstance(distinct_teacher, str) or not distinct_teacher.strip()):
        raise ValueError("all_distinct_teacher must be a nonempty solver name")
    require_grade = bool((sft_options or {}).get("require_grade"))
    for turn, phases, exportable in _training_turns(
        sample, require_trust=False, require_grade=require_grade,
        sft_options=sft_options, tool_manager=tool_manager, log=log,
    ):
        # Tools must match the toolset the turn's selected trace actually ran under.
        unlocked = unlocked_envs(phases, turn, turn.get("init_state") or {})
        tool_schemas = tool_manager.filter_tools(unlocked or sample.get("envs") or [])
        tools = json.dumps(tool_schemas, ensure_ascii=False)
        for task, attempts in exportable:
            for attempt in attempts:
                if not _is_trainable(attempt):
                    continue
                if strict_ra:
                    # Also cover direct reference conversion, which does not use eval admission.
                    problem, audit = _validate_reasoning_action_attempt(attempt, tool_schemas)
                    if problem:
                        if log is not None:
                            log.reject(sample, turn, f"sft_candidate_excluded:reference:{problem}")
                        continue
                    audit["current_message_start"] = 1 + len(history)
                call_mask_records = []
                messages = (
                    [_system_message(turn)]
                    + history
                    + _trajectory_to_swift_messages(
                        trajectory=attempt["trajectory"], mask_records=call_mask_records,
                        message_offset=1 + len(history),
                    )
                )
                if log is not None:
                    log.counts["exported"] += 1
                bundle_dir, folder_phase = _bundle_phase_context(sample, phases, turn)
                rows.append({"messages": messages, "tools": tools, "metadata": {
                    "lifecycle_id": sample.get("id"), "phase": folder_phase,
                    "trajectory_source": "eval" if attempt.get("eval_solver") else "reference",
                    "solver": attempt.get("eval_solver"), "sample_index": attempt.get("eval_sample_index"),
                    "quality_acceptance": quality_acceptance(task.get("construction")),
                    "history_quality_acceptance": list(history_quality),
                    "sft_tool_serialization": {
                        "policy": "json-literals-v1",
                        "backend": "ms-swift-native",
                    },
                    "sft_call_masking": {
                        "policy": "any-masked-call-masks-batch-and-reasoning-v2", "granularity": "tool_call_batch_and_reasoning",
                        "masked_calls": call_mask_records,
                    },
                }})
                if reasoning_weight != 1:
                    rows[-1]["metadata"]["reasoning_loss_weight"] = reasoning_weight
                if strict_ra:
                    # Admission above uses hard masks only; zero-weight ablations
                    # retain exactly the same eligible candidates and text.
                    audit["masked_tool_calls"] = call_mask_records
                    rows[-1]["metadata"]["sft_validation"] = audit
                    rows[-1]["metadata"]["sft_validation"]["context_warnings"] = [
                        {"message_index": i, "reason": issue,
                         "scope": "historical_context" if i < audit["current_message_start"] else "masked_current_action"}
                        for i, message in enumerate(messages)
                        if message["role"] == "tool_call" and message.get("loss") is False
                        if (issue := _sft_call_schema_issue(json.loads(message["content"]), tool_schemas))
                    ]
                if distinct_teacher:
                    rows[-1]["metadata"]["sft_selection"] = (
                        attempt["sft_selection"] if attempt.get("eval_solver") else {
                            "policy": "all_distinct_teacher", "source": "reference",
                            "selected_trajectory_reward": None,
                            "tool_call_sha256": tool_call_trajectory_sha256(attempt["trajectory"]),
                        }
                    )

        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        if isinstance(reference, dict) and reference.get("trajectory"):
            history.extend(_trajectory_to_swift_messages(
                trajectory=reference["trajectory"], think=False, loss=False,
            ))
            history_quality.append({
                "phase_id": (best_task.get("covered") or [None])[0],
                **quality_acceptance(best_task.get("construction")),
            })
    return rows


def convert_to_slime_data(
    samples: list, output_path, shuffle: bool = False, seed: int = 42,
    log: ExportLog | None = None, require_grade: bool = False, rl_eval_filter: dict | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    rows, row_ids = [], set()
    for path, sample in samples:
        try:
            for row in convert_to_slime_format(
                sample, log=log, require_grade=require_grade, rl_eval_filter=rl_eval_filter,
            ):
                if row["id"] in row_ids:
                    raise ValueError(f"Duplicate RL row id: {row['id']}")
                row_ids.add(row["id"])
                rows.append(row)
        except Exception as e:
            raise ValueError(f"Slime conversion failed for {path}: {e}") from e

    if output_path is not None:
        _write_jsonl(Path(output_path), rows, shuffle, seed)
    return rows


def convert_to_swift_data(
    samples: list,
    output_path,
    environment_config_path: str | None = None,
    shuffle: bool = False,
    seed: int = 42,
    *,
    sft_options: dict | None = None,
    log: ExportLog | None = None,
) -> list:
    """Write and return native MS-Swift agent-format SFT JSONL rows."""
    validate_reasoning_loss_weight((sft_options or {}).get("reasoning_loss_weight", 1.0))
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path else None
    )

    rows = []
    try:
        for path, sample in samples:
            manager = None
            try:
                manager = _sample_tool_manager(sample, tool_manager)
                options = {}
                if sft_options is not None:
                    options["sft_options"] = sft_options
                if log is not None:
                    options["log"] = log
                rows.extend(convert_to_swift_format(sample, manager, **options))
            except Exception as e:
                print(f"⚠️ SFT conversion error ({path}): {e}")
            finally:
                if tool_manager is None and manager is not None:
                    manager.shutdown()
    finally:
        if tool_manager is not None:
            tool_manager.shutdown()

    if output_path is not None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _write_jsonl(output_path, rows, shuffle, seed)
    return rows


def print_stats(path, samples: list, rows: list) -> None:
    """Report structural and reward statistics for a converted split."""
    path = Path(path)
    n_files = len(samples)
    if not rows:
        print(f"⚠️ No rows produced from {n_files} file(s) -> {path} (empty split)")
        return

    # Conversation structure, measured on the raw samples.
    n_turns = n_tasks = n_no_gold = 0
    gold_steps = []
    for _, sample in samples:
        turns = sample_turns(sample)
        for turn in turns:
            if not selected_task_turn(sample, turn):
                continue
            n_turns += 1
            tasks = turn.get("tasks") or []
            n_tasks += len(tasks)
            for task in tasks:
                reference = task.get("reference")
                if reference:
                    gold_steps.append(_count_steps(reference.get("trajectory") or []))
                    if not _gold_tool_calls(reference.get("trajectory") or []):
                        n_no_gold += 1

    n_solvable = len(gold_steps)  # tasks that become rows
    avg_turns = n_turns / n_files if n_files else 0.0
    avg_tasks = n_tasks / n_turns if n_turns else 0.0
    avg_steps = sum(gold_steps) / n_solvable if gold_steps else 0.0
    solvable_rate = n_solvable / n_tasks if n_tasks else 0.0

    stats = (
        f"📊 Stats: {len(rows)} rows from {n_files} file(s)\n"
        f"Avg turns per data {avg_turns:.1f} | "
        f"Avg tasks per turn {avg_tasks:.1f} | "
        f"Avg steps per task {avg_steps:.1f} | "
        f"Solvable tasks {solvable_rate:.0%} ({n_solvable}/{n_tasks})"
    )

    # Reward signal, measured on slime rows (SFT rows lack these fields)
    if "label" in rows[0]:
        gold_calls = [r["label"]["ground_truth"] for r in rows]
        info = [r["metadata"] for r in rows]
        n_calls = [len(calls) for calls in gold_calls]
        graded = sum(1 for i in info if i.get("grade_fcn"))
        metrics = [i.get("metrics") or {} for i in info]
        def mean(key):
            measured = [m[key] for m in metrics if isinstance(m.get(key), (int, float))]
            return sum(measured) / len(measured) if measured else None
        def shown(value):
            return "N/A" if value is None else f"{value:.2f}"
        stats += (
            f"\n        avg gold calls {sum(n_calls) / len(rows):.1f} | "
            f"references without gold calls {n_no_gold} | "
            f"graded rows {graded} | grade reward {shown(mean('grade_score'))}"
        )

    print(stats)


def _file_sha256(path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None # No eligible rows, so no file


def _source_runs(samples: list) -> list:
    """The generation runs behind the loaded task folders, from their plan.json."""
    runs = set()
    for _, sample in samples:
        runs.add((sample.get("plan") or {}).get("run_id"))
    return sorted(run for run in runs if run)


def bundle_environments(rows: list, destination) -> int:
    """Bundle each named source version once at ``envs/<EnvName>_<sha256>.py``."""
    destination = Path(destination)
    sources, paths, bindings = {}, {}, []
    # Verify every path and hash before copying any file.
    for row in rows:
        envs = row["metadata"]["envs"]
        if not isinstance(envs, dict) or not envs:
            raise ValueError("Bundling requires per-sample environment paths")
        for name, binding in envs.items():
            if not isinstance(name, str) or not ENVIRONMENT_NAME.fullmatch(name):
                raise ValueError(f"Invalid bundled environment name: {name!r}")
            relative = binding["path"]
            if ".." in Path(relative).parts:
                raise ValueError(f"{relative} traverses outside the data root and cannot be bundled")
            if relative not in paths:
                source = Path(resolve_data_path(relative)).read_bytes()
                digest = hashlib.sha256(source).hexdigest()
                paths[relative] = digest, source
            digest, source = paths[relative]
            if digest != str(binding["sha256"]).lower():
                raise ValueError(f"Frozen environment hash mismatch: {relative}")
            filename = f"{name}_{digest}.py"
            sources[filename] = source
            bindings.append((binding, f"envs/{filename}"))
    snapshots = destination.resolve() / "envs"
    if sources and (destination / "envs").resolve() != snapshots:
        raise ValueError("Bundle destination envs/ must not be a symlink outside the dataset")
    for filename, source in sources.items():
        atomic_write(destination / "envs" / filename, source)
    # Shared rows/bindings remain valid if validation or a file write fails.
    for binding, relative in bindings:
        binding["path"] = relative
    return len(sources)


def write_manifest(path, samples: list, outputs: list, logs: dict, *, reasoning_loss_weight: float = 1.0) -> None:
    """Each file with its rows and hash, the filter counts, the dropped phases, and the runs behind them."""
    from src.utils.provenance import run_record, utc_now

    record = run_record()
    first = next(iter(logs.values()), None)
    manifest = {
        "created_at": utc_now(),
        "exporter": {key: record[key] for key in ("commit", "dirty_files", "diff_sha256")},
        "source_runs": _source_runs(samples),
        "samples_loaded": len(samples),
        "files": {str(file): {"kind": kind, "split": split, "rows": len(rows), "sha256": _file_sha256(file)}
                  for kind, split, file, rows in outputs},
        "filters": {kind: dict(sorted(log.counts.items())) for kind, log in logs.items()},
        "excluded": first.excluded if first else [], # Retained for older manifest readers.
        "excluded_by_format": {kind: log.excluded for kind, log in logs.items()},
        "sft_quality_policy": "exclude_known_waivers_and_their_history; retain_explicitly_unknown_legacy",
        "reasoning_loss_weight": validate_reasoning_loss_weight(reasoning_loss_weight),
        "source_exclusions": sorted(first.source_exclusions) if first else [],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"✅ Manifest ({len(manifest['excluded'])} excluded phases) -> {path}")


def parse_args():
    parser = argparse.ArgumentParser(description="Process raw data samples into training samples.")
    parser.add_argument("--raw_data_folder", type=str, nargs="+", default=["tasks"])
    parser.add_argument("--slime_output_train_path", type=str, default=None)
    parser.add_argument("--slime_output_val_path", type=str, default=None)
    parser.add_argument("--swift_sft_output_path", type=str, default=None,
                        help="Native MS-Swift agent-format SFT JSONL (Swift 4.6.2, no plugin).")
    parser.add_argument(
        "--environment_config_path",
        type=str,
        default=None,
        help=(
            "Environment registry override for SFT only. RL always uses each task's frozen envs/."
        ),
    )
    parser.add_argument("--bundle_envs", action="store_true", default=False,
                        help="Copy the frozen environment files named by RL rows next to the outputs.")
    parser.add_argument("--manifest_path", type=str, default=None,
                        help="Where to write manifest.json; default: next to the first output file.")
    parser.add_argument("--require_grade", action="store_true", default=False,
                        help="Require a fresh in-place tasks/<id>/<phase>/grade.json on every exported phase.")
    parser.add_argument("--source_exclusions_path", type=str, default=None,
                        help="Additional source-bound RL quarantine JSON; bundled audited exclusions always apply.")
    parser.add_argument("--rl_eval_solver", type=str, default=None,
                        help="Filter RL tasks using tasks/<id>/<phase>/eval/solvers/<solver>.json reward band.")
    parser.add_argument("--rl_min_reward", type=float, default=0.0,
                        help="Exclusive lower bound on RL eval solver mean_grade_reward (default: 0.0 -> requires > 0).")
    parser.add_argument("--rl_max_reward", type=float, default=1.0,
                        help="Exclusive upper bound on RL eval solver mean_grade_reward (default: 1.0 -> requires < 1).")
    parser.add_argument("--rl_require_variance", action="store_true", default=False,
                        help="Require strictly positive reward_std across eval samples for RL tasks.")
    parser.add_argument("--sft_trajectory_source", choices=("reference", "eval", "eval_then_reference"),
                        default="reference",
                        help="Trajectory source for MS-Swift SFT: authoring reference or tasks/<id>/<phase>/eval rollouts.")
    parser.add_argument("--sft_eval_teacher", type=str, default=None,
                        help="Teacher solver in tasks/<id>/<phase>/eval whose verified passing trajectories feed SFT.")
    parser.add_argument("--sft_eval_student", type=str, default=None,
                        help="Optional student solver in tasks/<id>/<phase>/eval used to cap SFT task easiness.")
    parser.add_argument("--sft_max_student_reward", type=float, default=None,
                        help="Optional inclusive upper bound on student mean_grade_reward (e.g. 0.0 for Qwen=0, Teacher>0).")
    parser.add_argument("--sft_max_student_pass_rate", type=float, default=None,
                        help="Optional inclusive upper bound on student success_rate (e.g. 0.0 for hard-but-solvable SFT).")
    parser.add_argument("--reasoning_loss_weight", "--reasoning-loss-weight", type=float, default=1.0,
                        help="SFT reasoning token weight (default: 1); 0 masks reasoning without removing its text or changing candidate selection.")
    parser.add_argument("--sft_max_samples_per_task", type=int, default=1,
                        help="Maximum verified passing eval trajectories exported per task phase for SFT.")
    parser.add_argument("--train_val_split_ratio", type=float, default=1.0,
                        help="Fraction of lifecycles used for training; default: all training.")
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        args.reasoning_loss_weight = validate_reasoning_loss_weight(args.reasoning_loss_weight)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main():
    args = parse_args()
    if args.slime_output_val_path and not args.slime_output_train_path:
        raise ValueError("--slime_output_val_path requires --slime_output_train_path")
    destinations = [Path(path).resolve() for path in (
        args.slime_output_train_path, args.slime_output_val_path, args.swift_sft_output_path,
    ) if path]
    manifest_path = args.manifest_path or (destinations[0].parent / "manifest.json" if destinations else None)
    if destinations:
        destinations.append(Path(manifest_path).resolve())
        if len(destinations) != len(set(destinations)):
            raise ValueError("Dataset and manifest output paths must be distinct")

    if args.slime_output_train_path:
        if not args.slime_output_val_path and args.train_val_split_ratio != 1.0:
            raise ValueError("A held-out split requires --slime_output_val_path; use ratio 1 for all training")
        if args.slime_output_val_path and args.train_val_split_ratio == 1.0:
            raise ValueError("--slime_output_val_path needs --train_val_split_ratio below 1; ratio 1 leaves it empty")

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Load {len(samples)} raw data samples.")
    if not samples:
        # A missing or mistyped root must not delete the previous export.
        raise ValueError(f"No task folders or samples found in {args.raw_data_folder}; existing exports are unchanged")

    outputs, logs = [], {}
    rl_eval_filter = None
    if args.rl_eval_solver:
        if args.rl_min_reward >= args.rl_max_reward:
            raise ValueError("--rl_min_reward must be strictly less than --rl_max_reward")
        rl_eval_filter = {
            "solver": args.rl_eval_solver,
            "min_reward": args.rl_min_reward,
            "max_reward": args.rl_max_reward,
            "require_variance": args.rl_require_variance,
        }
    if args.slime_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {
            "shuffle": args.shuffle,
            "seed": args.seed,
            "require_grade": args.require_grade,
            "rl_eval_filter": rl_eval_filter,
        }
        logs["slime"] = slime_kwargs["log"] = ExportLog.from_source_exclusions(args.source_exclusions_path)
        train_rows = convert_to_slime_data(train, None, **slime_kwargs)
        outputs.append(("slime", "train", args.slime_output_train_path, train_rows))
        print_stats(args.slime_output_train_path, train, train_rows)
        if args.slime_output_val_path:
            val_rows = convert_to_slime_data(val, None, **slime_kwargs)
            outputs.append(("slime", "val", args.slime_output_val_path, val_rows))
            print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        sft_options = None
        sft_log = ExportLog.from_source_exclusions(args.source_exclusions_path)
        logs["sft"] = sft_log
        if (args.sft_trajectory_source != "reference" or args.sft_eval_teacher or args.sft_eval_student
                or args.require_grade or args.source_exclusions_path):
            sft_options = {
                "trajectory_source": args.sft_trajectory_source,
                "teacher_solver": args.sft_eval_teacher,
                "student_solver": args.sft_eval_student,
                "max_student_reward": args.sft_max_student_reward,
                "max_student_pass_rate": args.sft_max_student_pass_rate,
                "max_samples_per_task": args.sft_max_samples_per_task,
                "require_grade": args.require_grade,
                "exclusions": sft_log,
            }
        sft_options = {**(sft_options or {}), "reasoning_loss_weight": args.reasoning_loss_weight}
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed,
            sft_options=sft_options, log=sft_log,
        )
        print_stats(args.swift_sft_output_path, samples, swift_rows)
        outputs.append(("sft", "all", args.swift_sft_output_path, swift_rows))

    if outputs:
        # Bundle beside the JSONLs; a custom manifest path does not move the data root.
        if args.bundle_envs:
            rl_outputs = [(Path(path).resolve().parent, rows) for kind, _, path, rows in outputs if kind == "slime"]
            roots = {root for root, _ in rl_outputs}
            if len(roots) > 1:
                raise ValueError("Bundled RL train and validation files must share the same directory")
            if roots:
                bundle_root = roots.pop()
                count = bundle_environments([row for _, rows in rl_outputs for row in rows], bundle_root)
                print(f"✅ Bundled {count} frozen environment file(s) -> {bundle_root}")
        for kind, _, path, rows in outputs:
            if kind == "slime":
                _write_jsonl(Path(path), rows, args.shuffle, args.seed)
        write_manifest(manifest_path, samples, outputs, logs, reasoning_loss_weight=args.reasoning_loss_weight)


if __name__ == "__main__":
    main()
