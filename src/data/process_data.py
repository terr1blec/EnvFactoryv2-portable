import argparse
import copy
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path
from contextlib import ExitStack
from tempfile import TemporaryDirectory
import csv
from concurrent.futures import ProcessPoolExecutor

from src.data.discovery import ecosystem_catalog, render_phase, validate_protocol
from src.tools.discovery import LOAD_ENVIRONMENT, PROTOCOL, TOOLS, UNLOCK, instructions
from src.grade.admission import QUARANTINED_SOURCES, quarantined_reference
from src.data.task_bundle import phase_name

from src.data.task_bundle import LIFECYCLE, assessment_verdict
from src.data.sft_messages import (
    current_thinking_issue,
    ensure_current_thinking,
    failed_tool_result as _failed_tool_result,
    has_supervised_final_reply as _has_supervised_final_reply,
    is_empty_thinking_wrapper,
    reasoning_and_content as _reasoning_and_content,
    text_defects,
)
from src.data.reasoning_weights import (
    REASONING_TOKEN_BASES,
    REASONING_WEIGHT_POLICIES,
    compute_reasoning_loss_scale_v2,
    get_reasoning_token_counter,
    is_grader_aware,
    parse_reasoning_weight_config,
)
from src.data.tool_name_styles import (
    TOOL_NAME_STYLE_GRANULARITIES,
    TOOL_NAME_STYLE_POLICIES,
    apply_style_to_swift_messages,
    apply_style_to_tool_schemas,
    apply_style_to_trajectory,
    build_style_plan,
    parse_tool_name_style_config,
    style_assignment_key,
    style_literals,
    validate_style_metadata,
    validate_tool_name_menu,
)
from src.utils.qwen_tool_serialization import serialize_tool_call

MIXED_PROTOCOL = "mixed"
RL_TOOL_PROTOCOLS = ("direct", PROTOCOL, MIXED_PROTOCOL)
ALL_VALID_TEACHERS = "all-valid"
REQUIRE_ALL_TEACHERS = "require-all"
TEACHER_POLICIES = (ALL_VALID_TEACHERS, REQUIRE_ALL_TEACHERS)
CLEAN_FIRST_SFT = "clean-first"
ALL_DISTINCT_SFT = "all-distinct"
SFT_SELECTION_POLICIES = (CLEAN_FIRST_SFT, ALL_DISTINCT_SFT)
# Solver aliases that identify the same deployed teacher weights.  A requested
# teacher resolves to the first candidate that has a complete evaluation bound
# to the phase's current fingerprints, so stale/legacy rollouts never count.
TEACHER_SOLVER_ALIASES = {
    "deepseek41": ("deepseek41",),
    "deepseek41_1017": ("deepseek41_1017", "deepseek41"),
    "deepseek41_1214": ("deepseek41_1214",),
}
# An alias fallback is accepted only for the expected model family.
TEACHER_MODEL_PREFIXES = {
    "deepseek41_1017": "deepseek_v41_flash_1017",
    "deepseek41_1214": "deepseek_v41_flash_1214",
}
from src.gen.evidence import current_time_note
from src.tools.schema_version import task_schema_exporter_version
from src.tools.frozen_menu import menu_order
from src.tools.argument_schema import history_schema_errors, validate_tool_args_against_schema
from src.gen.grade_gen.evidence import candidate_input_identity, qualification_diagnosis
from src.gen.query_gen.query import Attempt, Task, Turn, render_turns
from src.gen.query_gen.prompts import REFERENCE_ASSISTANT_PROMPT as INSTRUCTION
from src.gen.query_gen.complexity import difficulty_level, reference_profile
from src.gen.query_gen.execute import probe_outcome
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME, ToolManager
from src.utils.data_root import ROOT, portable_path, resolve_data_path
from src.utils.hashing import sha256_json, sha256_text
from src.utils.run_metadata import atomic_write
from src.utils.parser import to_JSON
from src.utils.query_sample import (
    is_query_sample, sample_turns, load_query_sample, query_sample_paths, selected_task_turn,
)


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


def _task_contract_problem(task: dict) -> str | None:
    """Known task defects are not the same as an unqualified Python grader.

    Inspect only the selected candidate's current evidence, never rejected siblings
    or historical repair feedback: a successfully repaired contract remains usable.
    """
    construction = task.get("construction") or {}
    qualification = construction.get("qualification") or {}
    if qualification.get("status") != "qualified":
        errors = [task.get("grade_error"), qualification.get("error"),
                  qualification.get("code"), qualification.get("reason")]
        for error in errors:
            text = str(error or "").lower().replace("_", " ")
            if "needs querygen contract review" in text:
                return "needs_querygen_contract_review"
            if "overrestrictive contract" in text:
                return "overrestrictive_contract"
    for group in ("cases", "audit_cases"):
        for trial in construction.get(group) or []:
            if trial.get("request_satisfied") is True and trial.get("judge_decision") is False:
                return "overrestrictive_contract"
    return None


def _standalone_grade_problem(sample: dict, turn: dict) -> str | None:
    """A present standalone Grade is an RL veto unless its safe pass is fresh."""
    from src.grade.admission import load_fresh_phase_grade

    registry = Path(sample.get("environment_config_path") or "")
    phase = turn.get("phase")
    if registry.name != LIFECYCLE or not phase:
        return None  # Raw checkpoints have no task-local Grade artifact.
    registry = Path(resolve_data_path(str(registry)))
    grade_path = registry.parent / phase / "grade.json"
    if not grade_path.exists():
        return None
    grade = load_fresh_phase_grade(registry.parent, phase)
    if grade is None:
        return "standalone_grade_stale_or_invalid"
    decision = grade.get("decision") or {}
    if not isinstance(decision, dict) or decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
        return "standalone_grade_excluded"
    return None


def _task_and_attempts(
    turn: dict,
    *,
    require_trust: bool,
    reject=lambda reason, diagnostic=None: None,
) -> tuple[dict, list[dict]] | None:
    """Require current qualification for RL; retain judged-reference selection for SFT."""
    task = turn.get("best_task")
    if not isinstance(task, dict):
        reject("no_task")
        return None
    if problem := _task_contract_problem(task):
        reject(problem)
        return None
    from src.gen.task_quality import quality_acceptance
    from src.grade.admission import quarantined_reference

    if quality_acceptance(task.get("construction"))["status"] == "waived":
        reject("task_quality_waiver")
        return None
    if quarantined_reference(task.get("reference")):
        reject("quarantined_reference")
        return None
    if require_trust:
        if task.get("grade_fcn_is_draft") is True:
            reject("draft_grade_fcn")
            return None
        if task.get("grade_trustworthy") is not True:
            reject("untrusted")
            return None
        grade_fcn = task.get("grade_fcn")
        if not isinstance(grade_fcn, str) or not grade_fcn.strip():
            reject("missing_grade_fcn")
            return None
    reference = task.get("reference")
    if not isinstance(reference, dict) or (
        task.get("validity_status") != "valid"
        or not (reference.get("judge") or {}).get("decision")
    ):
        reject("invalid_reference")
        return None
    if require_trust:
        if problem := qualification_diagnosis(task):
            reject(problem.code, problem.diagnostic())
            return None
        if (verdict := assessment_verdict(task.get("construction") or {})) in {"drop", "disputed"}:
            reject(f"assessment_{verdict}")
            return None
    return task, [reference]


EXPORT_REJECTION_CATEGORIES = {
    "no_task": "eligibility", "untrusted": "eligibility", "missing_grade_fcn": "eligibility",
    "invalid_reference": "eligibility",
    "assessment_drop": "assessment", "assessment_disputed": "assessment",
    "source_exclusion": "exclusion", "task_quality_exclusion": "exclusion",
    "stale_input_identity": "receipt_stale",
}


class MissingExportFile(FileNotFoundError):
    """A frozen registry or environment source is absent; the export still fails."""

    def __init__(self, component: str, cause: FileNotFoundError, **details):
        self.diagnostic = {
            "category": "missing_file", "code": "missing_file", "component": component,
            "path": None if cause.filename is None else str(cause.filename), **details, "error": str(cause),
        }
        super().__init__(f"missing_file {json.dumps(self.diagnostic, ensure_ascii=False)}")


class ExportLog:
    """Filter counts and the dropped (task folder, phase, reason, diagnostic) of one export."""

    def __init__(self, *, source_exclusions: set[str] | None = None, task_exclusions=None):
        self.counts, self.excluded, self.masked = Counter(), [], []
        self.source_exclusions = frozenset(source_exclusions or ())
        self.task_exclusions = dict(task_exclusions or {})

    def reject(self, sample: dict, turn: dict, reason: str, diagnostic: dict | None = None) -> None:
        if diagnostic is None:
            category = EXPORT_REJECTION_CATEGORIES.get(reason.partition(":")[0], "export_rejected")
            diagnostic = {"category": category, "code": reason}
        self.counts[f"rejected_{reason.partition(':')[0]}"] += 1
        covered = (turn.get("best_task") or {}).get("covered") or [None]
        self.excluded.append({"task": _task_folder(sample), "phase": covered[0], "reason": reason,
                              "diagnostic": diagnostic})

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
            digest = record.get("grade_fcn_sha256")
            if digest is not None and (not isinstance(digest, str) or len(digest) != 64
                                      or any(c not in "0123456789abcdef" for c in digest)):
                raise ValueError("Task exclusion hashes must be lowercase SHA256 identities")
            tasks[(identity, phase)] = digest
        return cls(source_exclusions=sources, task_exclusions=tasks)


def _task_folder(sample: dict) -> str | None:
    registry = Path(sample.get("environment_config_path") or "")
    return registry.parent.name if registry.name == LIFECYCLE else sample.get("id")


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


def _evaluation_inputs(folder, sample, protocol, ecosystem, eval_root=None):
    """Select one receipt location and reconstruct its identity from the source bundle."""
    from src.eval.toolagent.core.task_eval_store import phase_eval_dir

    binding = {"task_dir": folder.parent, "phase": folder.name, "lifecycle_id": sample.get("id")}
    if protocol in (PROTOCOL, MIXED_PROTOCOL):
        native = phase_eval_dir({**binding, "tool_protocol": PROTOCOL}, eval_root)
        if native.is_dir():
            return native, _hierarchical_fingerprints(folder, ecosystem)
    return phase_eval_dir(binding, eval_root), _current_fingerprints(folder, sample)


def _hierarchical_fingerprints(folder, ecosystem):
    from src.eval.toolagent.core.task_eval_store import task_fingerprints
    from src.eval.toolagent.core.tasks import freeze_tasks, load_tasks

    tasks = load_tasks([{"task_dir": str(folder)}])
    task = next(t for t in tasks if t["source"]["phase"] == folder.name)
    with TemporaryDirectory() as temporary:
        frozen = freeze_tasks([task], Path(temporary), discovery=True, ecosystem=ecosystem)[0]
        return task_fingerprints(frozen, task["private"])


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


def _load_solver_eval(directory: Path, name: str, fingerprints: dict) -> dict:
    from src.eval.toolagent.core.task_eval_store import _safe_name

    _safe_name(name, "solver")
    info = json.loads((directory / "solvers" / f"{name}.json").read_bytes())
    n = info.get("n_samples") if isinstance(info, dict) else None
    if (type(n) is not int or n < 1 or info.get("solver") != name
            or info.get("complete") is not True
            or info.get("judge_mode") != "grade" or not info.get("judge_id")
            or info.get("complete_attempts") != n or info.get("valid_judgments") != n):
        raise ValueError(f"Incomplete grade evaluation: {name}")
    _safe_name(info["judge_id"], "judge")
    if info.get("tool_protocol") != fingerprints.get("tool_protocol"):
        raise ValueError(f"Stale {name} evaluation: tool_protocol")
    for key, value in fingerprints.items():
        if info.get(key) != value:
            raise ValueError(f"Stale {name} evaluation: {key}")
    reward = info.get("mean_grade_reward")
    if (isinstance(reward, bool) or not isinstance(reward, (int, float))
            or not math.isfinite(reward) or not 0 <= reward <= 1):
        raise ValueError(f"Invalid mean_grade_reward: {name}")
    return info


def _load_sft_attempt(
    directory: Path, solver: str, index: int, info: dict, *, include_provenance: bool = False,
) -> dict:
    """A cached passing index must still identify the successfully judged rollout."""
    stem = f"{solver}__{index:03d}.json"
    attempt_bytes = (directory / "attempts" / stem).read_bytes()
    judgment_bytes = (directory / "judgments" / info["judge_id"] / stem).read_bytes()
    attempt = json.loads(attempt_bytes)
    judgment = json.loads(judgment_bytes)
    verdict, report = judgment.get("verdict") or {}, judgment.get("grade_report") or {}
    sample = next((row for row in info.get("samples", []) if row.get("sample_index") == index), {})
    if (not attempt.get("session_id") or attempt.get("solver") != solver
            or attempt.get("tool_protocol", "direct") != info.get("tool_protocol", "direct")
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


def _eval_attempt_to_sft_attempt(query: str, attempt: dict, *, tool_names: set[str] | None = None) -> dict | None:
    """Convert a saved src.eval.toolagent rollout record into a trainable SFT attempt dict."""
    if attempt.get("status") != "complete" or attempt.get("termination_reason") != "assistant_final":
        return None
    final_reply = str(attempt.get("final_reply") or "").strip()
    if not final_reply or not query.strip():
        return None
    steps = attempt.get("steps") or []
    if not isinstance(steps, list) or not steps or any(
        not isinstance(step, dict) or step.get("malformed") or step.get("execution_skipped")
        or not isinstance(step.get("assistant_message") or {}, dict) for step in steps
    ):
        return None
    for step in steps:
        calls, results = step.get("tool_calls") or [], step.get("tool_results") or []
        if _tool_batch_mask_reasons(calls, results):
            return None
        for call in calls:
            if not isinstance(call.get("name"), str) or not call["name"]:
                return None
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


def _distinct_teacher_solvers(options: dict) -> list[str] | None:
    """Teacher solvers whose distinct passing trajectories should all be kept."""
    options = options or {}
    names = options.get("all_distinct_teachers")
    single = options.get("all_distinct_teacher")
    if names is None:
        if single is None:
            return None
        names = [single]
    if isinstance(names, str):
        names = [names]
    if (not isinstance(names, (list, tuple)) or not names
            or any(not isinstance(name, str) or not name.strip() for name in names)):
        raise ValueError("all_distinct_teachers must be a nonempty list of solver names")
    return list(dict.fromkeys(names))


def _validate_sft_selection_policy(policy: str | None) -> str:
    value = CLEAN_FIRST_SFT if policy is None else policy
    if value not in SFT_SELECTION_POLICIES:
        raise ValueError(f"Unknown sft_selection_policy: {value!r}")
    return value


def _attempt_mask_counts(attempt: dict, audit: dict | None = None) -> tuple[int, int]:
    """Return (masked_tool_calls, masked_text_messages) for clean-first selection."""
    if audit is not None:
        return (
            len(audit.get("masked_tool_calls") or ()),
            len(audit.get("masked_text_messages") or ()),
        )
    trajectory = attempt.get("trajectory") or []
    # The Swift exporter always splits content into reasoning and visible text
    # before masking; count the same way for non-reasoning-action candidates.
    mask_plan = _tool_call_mask_plan(trajectory, strict_ra=True)
    masked_calls = sum(
        1 for batch in mask_plan.values() for call in batch["calls"] if not call["loss"]
    )
    text_masks = _text_mask_plan(trajectory)
    masked_texts = sum(len(fields) for fields in text_masks.values())
    return masked_calls, masked_texts


def _attempt_tool_call_count(trajectory: list) -> int:
    """Count current-phase tool calls across assistant steps."""
    return sum(
        len(step.get("tools") or ())
        for step in trajectory
        if step.get("role") == "assistant"
    )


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
    selection_policy = _validate_sft_selection_policy(sft_options.get("sft_selection_policy"))

    def eligible(attempt: dict, source: str) -> tuple[bool, dict | None]:
        if not strict_ra:
            if not _has_supervised_final_reply(attempt.get("trajectory") or []):
                reject(f"sft_candidate_excluded:{source}:missing_current_supervised_final_reply")
                return False, None
            return True, None
        problem, audit = _validate_reasoning_action_attempt(attempt, TOOLS if attempt.get("tool_protocol") == PROTOCOL else tools)
        if log is not None:
            log.masked.extend({"task": _task_folder(sample), "phase": folder_phase, "candidate": source,
                               "mask_scope": "batch", "disposition": "candidate_excluded" if problem else "eligible_masked_context", **batch}
                              for batch in audit["masked_tool_batches"])
            log.masked.extend({"task": _task_folder(sample), "phase": folder_phase, "candidate": source,
                               "mask_scope": "tool_call", "disposition": "candidate_excluded" if problem else "eligible_masked_context", **call}
                              for call in audit["masked_tool_calls"])
        if problem:
            reject(f"sft_candidate_excluded:{source}:{problem}")
            return False, None
        return True, audit

    mode = sft_options.get("trajectory_source", "reference")
    distinct_teachers = _distinct_teacher_solvers(sft_options)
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
        if (ref := _valid_reference(task)) and eligible(ref, "reference")[0]:
            return [ref]
        reject("invalid_reference")
        return None

    eval_candidates: list[dict] = []
    # A passing rollout judged by quarantined code is not a verified SFT target.
    # Bundled quarantine is mandatory even for callers without a log/options
    # report (notably the reward splitter); an audited reference may still be safe.
    source_exclusions = QUARANTINED_SOURCES | (exclusions.source_exclusions if exclusions is not None else frozenset())
    precision_blocked = bool(
        (current_sha and current_sha in source_exclusions)
        or (grade is not None and decision.get("eval_grade_safe", decision.get("status") == "passed") is False)
    )
    if bundle_dir is not None and folder_phase and not precision_blocked:
        directory, fingerprints = _evaluation_inputs(
            bundle_dir / folder_phase, sample, sft_options.get("tool_protocol"),
            sft_options.get("ecosystem"), sft_options.get("eval_root"),
        )
        solvers_dir = directory / "solvers"
        solvers_map = {}
        if solvers_dir.is_dir():
            for sf in sorted(solvers_dir.glob("*.json")):
                try:
                    solvers_map[sf.stem] = _load_solver_eval(directory, sf.stem, fingerprints)
                except (OSError, ValueError):
                    continue

        if sft_options.get("solver_order"):
            chosen_solvers = [name for name in sft_options["solver_order"] if name in solvers_map]
        else:
            chosen_solvers = sorted(solvers_map, key=lambda name: (
                -(solvers_map[name].get("mean_grade_reward") or solvers_map[name].get("success_rate") or 0.0), name))
        max_samples = max(1, int(sft_options.get("max_samples_per_task", 1)))
        query = task.get("query", "")

        def collect(solvers_to_try):
            ranked: list[tuple[tuple, tuple[int, int], str, dict]] = []
            for s_name in solvers_to_try:
                for sample_idx in solvers_map[s_name].get("clean_passing_samples") or []:
                    source = f"{s_name}__{int(sample_idx):03d}"
                    raw_att = _load_sft_attempt(
                        directory, s_name, int(sample_idx), solvers_map[s_name],
                        include_provenance=bool(distinct_teachers),
                    )
                    native = raw_att.get("tool_protocol") == PROTOCOL
                    # Never substitute a full catalog the solver did not actually see.
                    if native and any(
                        result.get("name") in {LOAD_ENVIRONMENT, UNLOCK} and result.get("visible") is not None
                        and "raw" in result and result["visible"] != result["raw"]
                        for step in raw_att.get("steps") or [] if isinstance(step, dict)
                        for result in step.get("tool_results") or [] if isinstance(result, dict)
                    ):
                        reject(f"sft_candidate_excluded:{source}:truncated_discovery_result")
                        continue
                    allowed = {t["function"]["name"] for t in TOOLS} if native else tool_names
                    converted = _eval_attempt_to_sft_attempt(query, raw_att, tool_names=allowed)
                    if native and converted:
                        converted["tool_protocol"] = PROTOCOL
                    if converted is None:
                        if strict_ra:
                            reject(f"sft_candidate_excluded:{source}:invalid_eval_structure")
                        continue
                    ok, audit = eligible(converted, source)
                    if ok:
                        masked_calls, masked_texts = _attempt_mask_counts(converted, audit)
                        clean_key = (masked_calls, masked_texts)
                        tool_call_count = _attempt_tool_call_count(converted["trajectory"])
                        if distinct_teachers is not None:
                            try:
                                digest = tool_call_trajectory_sha256(converted["trajectory"])
                            except ValueError:
                                reject(f"sft_candidate_excluded:{source}:invalid_tool_call_fingerprint")
                                continue
                            converted["sft_selection"] = {
                                **raw_att["sft_selection"],
                                "policy": ("clean_first_distinct_teacher"
                                           if selection_policy == CLEAN_FIRST_SFT
                                           else "all_distinct_teacher"),
                                "selection_policy": selection_policy,
                                "tool_call_sha256": digest,
                                "duplicate_sample_indices": [int(sample_idx)],
                                "masked_tool_calls": masked_calls,
                                "masked_text_messages": masked_texts,
                                "current_tool_call_count": tool_call_count,
                            }
                        rank_key = (
                            masked_calls,
                            masked_texts,
                            int(raw_att.get("num_rejected_calls") or 0),
                            tool_call_count,
                            len(raw_att.get("steps") or ()),
                            int((raw_att.get("usage") or {}).get("completion_tokens") or 0),
                            int(sample_idx),
                        )
                        ranked.append((rank_key, clean_key, source, converted))
            return ranked

        def apply_clean_first(entries):
            if not entries or selection_policy != CLEAN_FIRST_SFT:
                return entries
            # Keep only the least-masked tier present. The fallback tier always
            # survives, so clean-first never drops an entire phase.
            best_clean = min(entry[1] for entry in entries)
            kept = []
            for entry in entries:
                if entry[1] == best_clean:
                    kept.append(entry)
                else:
                    reject(f"sft_candidate_excluded:{entry[2]}:clean_first_masked_filtered")
            return kept

        def finalize_selection_metadata(candidates, total_distinct):
            for rank, item in enumerate(candidates, 1):
                selection = item["sft_selection"]
                selection["duplicate_sample_indices"] = sorted(set(selection["duplicate_sample_indices"]))
                selection["selection_rank"] = rank
                selection["eligible_distinct_candidates"] = total_distinct
                is_clean = (
                    selection["masked_tool_calls"] == 0
                    and selection["masked_text_messages"] == 0
                )
                selection["selection_tier"] = (
                    "clean" if is_clean
                    else ("min_masked_fallback" if selection_policy == CLEAN_FIRST_SFT else "masked")
                )

        if distinct_teachers is not None:
            # Collect every eligible trajectory from every valid teacher, rank clean-first
            # then shortest-first, apply clean-first tier filtering when configured, and
            # deduplicate by canonical ordered tool calls across all teachers.
            teacher_set = set(distinct_teachers)
            teacher_order = [name for name in chosen_solvers if name in teacher_set]
            teacher_attempts = collect(teacher_order)
            if teacher_attempts:
                teacher_attempts.sort(key=lambda entry: entry[0])
                total_distinct = len({
                    item["sft_selection"]["tool_call_sha256"]
                    for _, _, _, item in teacher_attempts
                })
                selected_attempts = apply_clean_first(teacher_attempts)
                # Sorting first preserves the cleanest, shortest representative, not the
                # first cached sample. Collect duplicates before applying any cap.
                distinct = {}
                for _, _, _, item in selected_attempts:
                    selection = item["sft_selection"]
                    digest = selection["tool_call_sha256"]
                    if digest in distinct:
                        distinct[digest]["sft_selection"]["duplicate_sample_indices"].extend(
                            selection["duplicate_sample_indices"],
                        )
                    else:
                        distinct[digest] = item
                eval_candidates = list(distinct.values())
                finalize_selection_metadata(eval_candidates, total_distinct)
            else:
                # No eligible teacher trajectory: retain one cleanest verified student row.
                student_attempts = collect([name for name in chosen_solvers if name not in teacher_set])
                student_attempts.sort(key=lambda entry: entry[0])
                total_distinct = len({
                    item["sft_selection"]["tool_call_sha256"]
                    for _, _, _, item in student_attempts
                })
                eval_candidates = [item for _, _, _, item in student_attempts[:1]]
                finalize_selection_metadata(eval_candidates, total_distinct)
        else:
            if selection_policy == CLEAN_FIRST_SFT:
                # Do not let solver_order make a masked candidate win merely
                # because its solver appears first. Compare the complete
                # configured solver pool before clean-first filtering.
                ranked_attempts = collect(chosen_solvers)
                ranked_attempts.sort(key=lambda entry: entry[0])
                ranked_attempts = apply_clean_first(ranked_attempts)
                eval_candidates = [item for _, _, _, item in ranked_attempts[:max_samples]]
            else:
                # Preserve all-distinct's explicit solver-order priority.
                eval_candidates = []
                for s_name in chosen_solvers:
                    ranked_attempts = collect([s_name])
                    if ranked_attempts:
                        ranked_attempts.sort(key=lambda entry: entry[0])
                        eval_candidates = [item for _, _, _, item in ranked_attempts[:max_samples]]
                        break

    if eval_candidates:
        return eval_candidates
    if mode == "eval_then_reference":
        if (ref := _valid_reference(task)) and eligible(ref, "reference")[0]:
            return [ref]
    reject("sft_no_verified_eval_trajectory" if not precision_blocked else "sft_grader_precision_blocked")
    return None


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


def sft_schema_mode(options: dict | None) -> str:
    """Direct reference exports retain the legacy default; strict validation is opt-in."""
    options = options or {}
    mode = options.get("sft_schema", "auto")
    if mode == "auto":
        return "reasoning-action" if (options.get("all_distinct_teacher") or options.get("all_distinct_teachers")) else "legacy-action"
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


def _tool_call_failed(response: dict) -> bool:
    # Only the execution record's rejected flag is a transport rejection;
    # a returned business object can legitimately contain rejected=True.
    return response.get("rejected") is True or _failed_tool_result(response) or any(
        _failed_tool_result(response.get(key)) for key in ("result", "raw", "visible")
    )


def _step_after_error(trajectory: list, index: int) -> bool:
    """True when the assistant step at index immediately follows a failed tool result."""
    previous = index - 1
    while previous >= 0 and trajectory[previous].get("role") == "tool":
        step = trajectory[previous]
        for response in step.get("tools") or []:
            if isinstance(response, dict) and _tool_call_failed(response):
                return True
        content = step.get("content")
        if isinstance(content, str) and content and _failed_tool_result(content):
            return True
        previous -= 1
    return False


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


def _tool_call_mask_plan(trajectory: list, *, strict_ra: bool = False, mask_errors: bool = True) -> dict:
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
                if mask_errors and _tool_call_failed(response):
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
    from src.tools.tool_schema import schema_validator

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
    errors = sorted(schema_validator(json.dumps(schema, sort_keys=True)).iter_errors(arguments),
                    key=lambda error: (str(list(error.absolute_path)), error.message))
    if errors:
        error = errors[0]
        return f"schema:{name}:{'/'.join(map(str, error.absolute_path))}:{error.validator}"
    return None


def _has_replacement_character(*parts) -> bool:
    """U+FFFD marks text lost to a decoding failure; it must never become a training target."""
    return any(isinstance(part, str) and "\ufffd" in part for part in parts)


def _text_mask_plan(trajectory: list, *, strict_ra: bool = True) -> dict:
    """Map supervised assistant steps to garbled or non-English reasoning or content.

    Runs quoted verbatim from earlier prompts and tool responses are data, so
    only text the model introduced itself is masked.
    """
    plan, context = {}, ""
    for index, step in enumerate(trajectory):
        if step.get("role") != "assistant":
            context += f"{step.get('content') or ''}{json.dumps(step.get('tools') or '', ensure_ascii=False, default=str)}"
            continue
        if step.get("loss") is False:
            continue
        reasoning, content = (_reasoning_and_content(step) if strict_ra else
                             (step.get("reasoning_content"), step.get("content")))
        for field, text in (("reasoning", reasoning), ("content", content)):
            if isinstance(text, str) and (issues := text_defects(text, context)):
                plan.setdefault(index, {})[field] = issues
    return plan


def _text_defect_reason(issues: list[str]) -> str:
    garbled = any(issue.startswith(("garbled", "mojibake")) for issue in issues)
    return "corrupt_current_text" if garbled else "foreign_language_current_text"


def _validate_reasoning_action_attempt(attempt: dict, tools: list[dict]) -> tuple[str | None, dict]:
    """Require genuine current reasoning, schema-valid actions and a visible final reply."""
    trajectory = attempt.get("trajectory") or []
    audit = {"schema": "reasoning-action", "masked_tool_batches": [], "masked_tool_calls": [],
             "masked_text_messages": [], "supervised_tool_calls": 0,
             "tool_call_loss_policy": "any-masked-call-masks-batch-and-reasoning-v2"}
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
            arguments = call.get("arguments")
            if isinstance(arguments, str):
                arguments = json.loads(arguments)  # The schema check above already parsed it.
            if _has_replacement_character(call.get("name"), json.dumps(arguments, ensure_ascii=False)):
                return "corrupt_current_text", audit
            audit["supervised_tool_calls"] += 1
    if not audit["supervised_tool_calls"]:
        return "no_valid_current_supervised_action", audit
    masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
    text_masks = _text_mask_plan(trajectory)
    audit["masked_text_messages"] = [
        {"trajectory_step": index, "field": field, "issues": issues}
        for index, fields in text_masks.items() for field, issues in fields.items()]
    # The final reply must stay supervised, so defective text there rejects the attempt.
    if "content" in text_masks.get(len(trajectory) - 1, {}):
        return _text_defect_reason(text_masks[len(trajectory) - 1]["content"]), audit
    masked_reasoning.update(index for index, fields in text_masks.items() if "reasoning" in fields)
    if not any(_reasoning_and_content(step)[0] for index, step in enumerate(trajectory)
               if step.get("role") == "assistant" and step.get("loss") is not False
               and index not in masked_reasoning):
        return "no_valid_current_supervised_reasoning", audit
    return None, audit


def validate_swift_row(row: dict, *, sft_schema: str = "legacy-action", reasoning_loss_weight: float | None = None,
                       reasoning_weight_policy: str | None = None) -> None:
    """Validate native MS-Swift SFT messages; intentional zero reasoning weight does not drop rows."""
    metadata = row.get("metadata") if isinstance(row, dict) else None
    policy_meta = metadata.get("reasoning_loss_policy") if isinstance(metadata, dict) else None
    metadata_policy = policy_meta.get("policy") if isinstance(policy_meta, dict) else None
    if reasoning_weight_policy is None:
        reasoning_weight_policy = metadata_policy or "constant"
    elif metadata_policy is not None and reasoning_weight_policy != metadata_policy:
        raise ValueError("SFT reasoning weight policy conflicts with row metadata")
    if reasoning_loss_weight is None:
        config = policy_meta.get("config") if isinstance(policy_meta, dict) else None
        reasoning_loss_weight = config.get("w0", config.get("weight", 1.0)) if isinstance(config, dict) else 1.0
    weight = validate_reasoning_loss_weight(reasoning_loss_weight)
    if reasoning_weight_policy not in REASONING_WEIGHT_POLICIES:
        raise ValueError(f"Unknown SFT reasoning_weight_policy: {reasoning_weight_policy!r}")
    if sft_schema not in {"legacy-action", "reasoning-action"}:
        raise ValueError(f"Unknown SFT schema: {sft_schema!r}")
    if not isinstance(row, dict) or not isinstance(row.get("tools"), str):
        raise ValueError("SFT tools must be a JSON string")
    tools = json.loads(row["tools"])
    if not isinstance(tools, list) or not tools or any(
        not isinstance(tool, dict) or not isinstance(tool.get("function"), dict)
        or not isinstance(tool["function"].get("name"), str) or not tool["function"]["name"]
        for tool in tools
    ):
        raise ValueError("SFT requires valid named tools")
    tool_names_list = [tool["function"]["name"] for tool in tools]
    validate_tool_name_menu(tool_names_list)
    names = set(tool_names_list)
    messages = row.get("messages")
    if not isinstance(messages, list) or not messages or any(
        not isinstance(message, dict) or not isinstance(message.get("content"), str)
        or message.get("role") not in {"system", "user", "assistant", "tool_call", "tool_response"}
        for message in messages
    ):
        raise ValueError("Invalid SFT messages")
    if messages[0]["role"] != "system" or messages[-1]["role"] != "assistant":
        raise ValueError("SFT requires tools, a system prompt, and a final assistant reply")
    if not _has_supervised_final_reply(messages) or messages[-1].get("loss") is not True:
        raise ValueError("SFT final assistant reply must carry loss")
    validate_protocol(row, row.get("metadata"))
    batch_loss, reasoning, context = None, [], ""
    for message in messages:
        role = message["role"]
        if role in {"assistant", "tool_call"} and type(message.get("loss")) is not bool:
            raise ValueError("SFT assistant and tool_call messages require boolean loss")
        scale = validate_reasoning_loss_weight(message.get("loss_scale", 1.0))
        thought, rest = _reasoning_and_content(message) if role == "assistant" else ("", "")
        is_reasoning = role == "assistant" and bool(thought)
        is_empty_think = is_empty_thinking_wrapper(message)
        if role in {"assistant", "tool_call"}:
            if reasoning_weight_policy == "dynamic_cap_v2" and is_empty_think:
                if message["loss"] is not False or "loss_scale" not in message or scale != 0.0:
                    raise ValueError("SFT dynamic empty thinking wrapper requires loss=False and loss_scale 0")
            elif not is_reasoning and scale != 1:
                raise ValueError("SFT reasoning weight must not change action/content/final loss_scale")
        if role == "assistant":
            if batch_loss is not None:
                reasoning = []
            batch_loss = None
            if is_reasoning:
                if reasoning_weight_policy == "dynamic_cap_v2":
                    if rest.strip():
                        raise ValueError("SFT reasoning weight must not change action/content/final loss_scale")
                    if message["loss"]:
                        if "loss_scale" not in message:
                            raise ValueError("Dynamic SFT reasoning requires an explicit loss_scale")
                        if not 0 < scale <= weight:
                            raise ValueError("SFT dynamic reasoning loss_scale must be in (0, reasoning_loss_weight]")
                    elif "loss_scale" not in message or scale != 0.0:
                        raise ValueError("SFT dynamic masked reasoning requires loss_scale 0")
                else:
                    if scale != 1 and rest.strip():
                        raise ValueError("SFT reasoning weight must not change action/content/final loss_scale")
                    if message["loss"] and (weight == 0 or scale != weight):
                        raise ValueError("SFT reasoning loss does not match reasoning_loss_weight")
                reasoning.append(message)
            if message["loss"] and (issues := text_defects(message["content"], context)):
                raise ValueError(f"SFT supervised text is garbled or non-English: {issues[:3]}")
        elif role == "tool_call":
            if batch_loss is not None and message["loss"] != batch_loss:
                raise ValueError("SFT parallel tool calls must share batch loss")
            batch_loss = message["loss"]
            if not batch_loss and any(part["loss"] for part in reasoning):
                raise ValueError("SFT masked batch must also mask its reasoning")
            call = json.loads(message["content"])
            if (not isinstance(call, dict) or not isinstance(call.get("name"), str)
                    or not isinstance(call.get("arguments"), dict)):
                raise ValueError("Invalid SFT tool call structure")
            if call["name"] not in names and message.get("loss") is True:
                raise ValueError(f"Invalid SFT tool call: {call['name']}")
            if sft_schema == "reasoning-action" and message.get("loss") is True:
                if issue := _sft_call_schema_issue(call, tools):
                    raise ValueError(f"Invalid supervised SFT tool call: {issue}")
        else:
            batch_loss, reasoning = None, []
            context += message["content"]
            if role == "tool_response":
                json.loads(message["content"])
    validation = metadata.get("sft_validation") if isinstance(metadata, dict) else None
    current_start = validation.get("current_message_start") if isinstance(validation, dict) else None
    if sft_schema == "reasoning-action":
        if type(current_start) is not int or not 0 <= current_start < len(messages):
            raise ValueError("SFT requires a valid current_message_start boundary")
        if any(message.get("loss") is True for message in messages[:current_start]
               if message["role"] in {"assistant", "tool_call"}):
            raise ValueError("SFT history must remain masked")
        current = messages[current_start:]
        if not any(message["role"] == "assistant"
                   and (weight == 0 or message.get("loss") is True
                        or (reasoning_weight_policy == "dynamic_cap_v2"
                            and message.get("loss") is False and message.get("loss_scale") == 0.0))
                   and _reasoning_and_content(message)[0] for message in current):
            raise ValueError("SFT reasoning-action requires real current reasoning, supervised unless its weight is zero")
        if not any(message["role"] == "tool_call" and message.get("loss") is True for message in current):
            raise ValueError("SFT reasoning-action requires a valid current supervised action")
    elif current_start is not None and (type(current_start) is not int
                                         or not 0 <= current_start < len(messages)):
        raise ValueError("SFT requires a valid current_message_start boundary")
    if current_start is not None:
        if (issue := current_thinking_issue(messages, current_start)) is not None:
            raise ValueError(f"Invalid SFT thinking format: {issue}")
    style_meta = metadata.get("sft_tool_name_style") if isinstance(metadata, dict) else None
    if style_meta is not None:
        selection = metadata.get("sft_selection")
        selection_hash = selection.get("tool_call_sha256") if isinstance(selection, dict) else None
        style_key = (style_assignment_key(
            style_meta.get("granularity"),
            lifecycle_id=metadata.get("lifecycle_id"),
            phase=metadata.get("phase"),
            canonical_sha256=selection_hash,
        ) if isinstance(style_meta, dict) else None)
        validate_style_metadata(style_meta, menu_names=names, messages=messages, style_key=style_key)




def _training_turns(sample: dict, *, require_trust: bool, tool_manager=None,
                    log: ExportLog | None = None, admission: str = "qualification",
                    sft_options: dict | None = None) -> list:
    """Each committed turn's selected task, with the history of earlier committed turns."""
    result = []
    history_safe = True
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    invalid_history = False
    for turn, phases in turns_with_phases(sample):
        if log is not None:
            log.counts["turns_seen"] += 1
        selected = selected_task_turn(sample, turn)
        reject = ((lambda reason, diagnostic=None: log.reject(sample, turn, reason, diagnostic))
                  if log is not None else (lambda reason, diagnostic=None: None))
        if admission == "grade":
            task = turn.get("best_task") or {}
            bundle, phase = _bundle_phase_context(sample, phases, turn)
            grade = _load_fresh_phase_grade(bundle, phase, sample=sample)
            decision = (grade or {}).get("decision") or {}
            admitted = _task_and_attempts(turn, require_trust=False, reject=reject)
            if grade is None or decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
                reject("missing_stale_or_unsafe_grade")
                admitted = None
        else:
            admitted = _task_and_attempts(turn, require_trust=require_trust, reject=reject)
        eval_sft = not require_trust and (sft_options or {}).get("trajectory_source") in {"eval", "eval_then_reference"}
        if eval_sft and selected:
            task = turn.get("best_task") or {}
            envs = unlocked_envs(phases, turn, turn.get("init_state") or {}) or sample.get("envs") or []
            tools = tool_manager.filter_tools(envs, exporter_version=task_schema_exporter_version(task))
            attempts = _load_bound_sft_attempts(
                sample, phases, turn, task, sft_options, reject,
                tool_names={entry["function"]["name"] for entry in tools}, tools=tools, log=log,
            )
            admitted = (task, attempts) if attempts else None
        if eval_sft and (sft_options or {}).get("require_grade"):
            bundle, phase = _bundle_phase_context(sample, phases, turn)
            grade = _load_fresh_phase_grade(bundle, phase, sample=sample)
            if grade is None:
                admitted = None
        if admitted is not None and require_trust:
            if problem := _standalone_grade_problem(sample, turn):
                reject(problem)
                admitted = None
        if admitted is not None and require_trust and log is not None:
            source = sha256_text(admitted[0].get("grade_fcn") or "")
            if source in log.source_exclusions:
                reject("source_exclusion")
                admitted = None
            task_key = (sample.get("id"), turn.get("phase"))
            if task_key in log.task_exclusions and log.task_exclusions[task_key] in {None, source}:
                reject("task_quality_exclusion")
                admitted = None
        task = turn.get("best_task") or {}
        reference = task.get("reference")
        reference = reference if isinstance(reference, dict) else {}
        issue = "readonly_history" if invalid_history else _family_issue(sample, turn, task, reference)
        if issue:
            # A skipped turn still becomes prior context in both formats.
            # Do not rewrite that history or silently train its descendants.
            invalid_history = True
            if admitted is not None:
                reject(issue, {"category": "tool_contract", "code": issue})
                admitted = None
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
        current_safe = admitted is not None
        if quarantined_reference(reference):
            history_safe = False
        if eval_sft:
            from src.gen.task_quality import quality_acceptance
            if quality_acceptance(task.get("construction"))["status"] == "waived" and reference.get("trajectory"):
                history_safe = False
            if not history_safe:
                reject("unsafe_reference_history")
                admitted = None
        if require_trust and admitted is not None and not history_safe:
            reject("unsafe_reference_history")
            admitted = None
        if require_trust and reference.get("trajectory"):
            history_safe = history_safe and current_safe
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


def connected_split_groups(token_lists):
    """Return a stable component key for each row, joining any shared split token."""
    parent = {}

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    keys = []
    for first, *rest in token_lists:
        for token in rest:
            left, right = sorted((root(first), root(token)))
            parent[right] = left
        keys.append(first)
    return [root(key) for key in keys]


def split_raw_data(samples: list, train_val_split_ratio: float = 1.0):
    """Keep a lifecycle and related families in the same train/val partition."""
    if not 0 <= train_val_split_ratio <= 1:
        raise ValueError("train_val_split_ratio must be between 0 and 1")
    samples = list(samples)
    if not samples:
        return [], []
    keys = connected_split_groups(
        [str(sample.get("id") or path), *_family_split_tokens(sample)] for path, sample in samples
    )
    # Hash group keys so folder ordering does not determine the partition.
    groups = sorted(set(keys), key=sha256_text)
    train_ids = set(groups[:int(len(groups) * train_val_split_ratio)])
    train = [item for item, key in zip(samples, keys) if key in train_ids]
    val = [item for item, key in zip(samples, keys) if key not in train_ids]
    print(f"✅ Split {len(samples)} file(s) into {len(train)} train / {len(val)} val")
    return train, val


def _task_metrics(task: dict, reference: dict) -> dict:
    """Per-task construction metrics carried into RL rows for filtering and curricula."""
    construction = task.get("construction") or {}
    return {
        "grade_score": float(reference.get("grade_score") or 0.0),
        "solver_probe": probe_outcome(construction.get("solver_probe")),
        **({"assessments": [{key: value for key, value in run.items() if key != "trials"}
                            for run in construction["assessments"]]} if construction.get("assessments") else {}),
    }


def _task_difficulty(task: dict, reference: dict) -> dict:
    """One difficulty label for curricula, from the work the judged reference does."""
    trajectory = reference.get("trajectory") or []
    profile = reference_profile(trajectory)
    raw_checks = (task.get("spec") or {}).get("checks") or []
    checks = len(raw_checks)
    return {
        "level": difficulty_level(profile, raw_checks), "source": "structure", **profile, "checks": checks,
        "reference_calls": len(_gold_tool_calls(trajectory)),
        "levers": [lever.get("lever") for lever in (task.get("spec") or {}).get("levers") or []],
    }


def _family_records(record):
    """Visit only known sample/task containers, never arbitrary environment state."""
    if not isinstance(record, dict):
        return
    yield record
    for key in ("metadata", "task", "construction", "best_task", "family", "seed_receipt"):
        yield from _family_records(record.get(key))
    for key in ("scenarios", "turns", "tasks"):
        for child in record.get(key) or []:
            yield from _family_records(child)


def _family_split_tokens(record):
    return [
        "family:" + str(item[key])
        for item in _family_records(record)
        for key in ("family_id", "split_group", "contrastive_family_id")
        if item.get(key)
    ]


def _family_metadata(*records):
    result = {}
    for source in records:
        for record in _family_records(source):
            for key in ("family_id", "split_group", "variant_id", "archetype", "base_world_sha256",
                        "expected_action_mode"):
                if key in record and record[key] is not None:
                    result[key] = record[key]
    return result


def _family_sources(sample, turn, task):
    root = {k: v for k, v in sample.items() if k not in {"scenarios", "turns", "tasks"}}
    scenario = next((s for s in sample.get("scenarios", ()) if any(t is turn for t in s.get("turns", ()))), {})
    return root, scenario.get("seed_receipt"), task


def _family_issue(sample, turn, task, reference):
    modes = [r["expected_action_mode"] for source in _family_sources(sample, turn, task)
             for r in _family_records(source) if r.get("expected_action_mode") is not None]
    if any(not isinstance(mode, str) or not mode or mode != modes[0] for mode in modes):
        return "family_mode_conflict"
    if "readonly_reply" in modes:
        execution = (task.get("construction") or {}).get("execution") or {}
        if (execution.get("mutated_steps") or execution.get("mutated_envs")
                or sha256_json(reference.get("final_state"), strict=True)
                != sha256_json(turn.get("init_state") or {}, strict=True)):
            return "readonly_effect"
    return None


def _row_identity(sample: dict, turn: dict, task: dict) -> dict:
    """Persist the phase clock, verified qualification identity and curation decision."""
    phase_id = (task.get("covered") or [None])[0]
    return {
        "id": f"{sample.get('id')}:{phase_id}",
        "phase_id": phase_id,
        **({"ecosystem": sample.get("ecosystem")} if "ecosystem" in sample else {}),
        "start_time": turn.get("start_time", ""),
        "grade_trustworthy": task["grade_trustworthy"],
        "qualification": dict(task["construction"]["qualification"]),
        **({"evidence_protocol_version": task["construction"]["evidence_protocol_version"]}
           if "evidence_protocol_version" in task["construction"] else {}),
        "input_identity": dict(task["construction"]["input_identity"]),
        "grade_fcn_sha256": task["construction"]["qualification"]["grade_fcn_sha256"],
        "assessment_verdict": assessment_verdict(task["construction"]),
        "curation": {"decision": "admit", "reason": "current_qualification"},
        **_family_metadata(*_family_sources(sample, turn, task)),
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
    history_safe = True
    for turn, phases, exportable in training_turns:
        task = turn.get("best_task") or {}
        if exportable and not history_safe:
            if log is not None:
                log.reject(sample, turn, "unsafe_reference_history")
            exportable = []
        # Even an unselected prior phase supplies solver-visible tool history.
        # Authenticate its inputs rather than trusting receipt hashes alone.
        if tool_manager is not None and _task_and_attempts(turn, require_trust=True) is not None:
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
                exporter_version=task_schema_exporter_version(task),
            )
            if identity != stored:
                if log is not None and exportable:
                    log.reject(sample, turn, "stale_input_identity")
                exportable = []
                if (task.get("reference") or {}).get("trajectory"):
                    history_safe = False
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


def resolve_rl_tool_protocol(policy: str, eval_protocol: str | None = None) -> str:
    """Resolve the exported RL protocol; mixed follows each phase's evaluation protocol."""
    if policy not in RL_TOOL_PROTOCOLS:
        raise ValueError(f"Unknown RL tool protocol policy: {policy!r}")
    if policy == MIXED_PROTOCOL:
        return PROTOCOL if eval_protocol == PROTOCOL else "direct"
    return policy


def _discovery_env_binding(env: str, tool_manager=None) -> dict:
    """Source binding for an ecosystem member that was not active in this phase."""
    registry = json.loads((ROOT / "configs/environment_config.json").read_text())
    info = registry.get(env)
    if not isinstance(info, dict) or not isinstance(info.get("path"), str):
        raise ValueError(f"Missing ecosystem environment {env}")
    source_path = ROOT / info["path"]
    source = source_path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    expected = str(info.get("code_sha256") or info.get("sha256") or "").lower()
    if not expected or digest != expected:
        raise ValueError(f"Environment hash mismatch: {env}")
    if (tool_manager is not None and hasattr(tool_manager, "_servers")
            and env in tool_manager._servers
            and tool_manager._servers[env].get("source_code") not in (None, source)):
        raise ValueError(f"Frozen environment changed during export: {env}")
    return {"path": portable_path(source_path), "sha256": digest}


def _lifecycle_env_binding(env: str, sample: dict, tool_manager=None) -> dict | None:
    """Frozen member binding from the lifecycle snapshot, when the snapshot includes it."""
    config_path = (sample or {}).get("environment_config_path")
    if not isinstance(config_path, str) or not config_path.strip():
        return None
    registry = Path(resolve_data_path(config_path))
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Cannot read lifecycle environment snapshot: {registry}") from exc
    bindings = data.get("environment_bindings")
    if not isinstance(bindings, dict) or env not in bindings:
        return None
    binding = bindings[env]
    if (not isinstance(binding, dict) or not isinstance(binding.get("path"), str)
            or not isinstance(binding.get("sha256"), str)):
        raise ValueError(f"Invalid lifecycle environment binding for {env}")
    relative = Path(binding["path"])
    root = registry.parent.resolve()
    path = (root / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(root):
        raise ValueError(f"{env} does not point into the lifecycle environment snapshot: {path}")
    source = path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if digest != binding["sha256"].lower():
        raise ValueError(f"Lifecycle environment hash mismatch: {env}")
    if (tool_manager is not None and hasattr(tool_manager, "_servers")
            and env in tool_manager._servers
            and tool_manager._servers[env].get("source_code") not in (None, source)):
        raise ValueError(f"Frozen environment changed during export: {env}")
    return {"path": portable_path(path), "sha256": digest}


def _hierarchical_slime_inputs(sample, active_envs, init_state, reference, task,
                               tool_manager, ecosystem=None):
    """Freeze the full ecosystem and default worlds needed by hierarchical RL."""
    version = task_schema_exporter_version(task)
    name, members, _groups = ecosystem_catalog(
        tool_manager, sample.get("envs") or active_envs, version, ecosystem,
    )
    ordered = sorted(members)
    missing_active = set(active_envs) - set(ordered)
    if missing_active:
        raise ValueError(f"Active environments absent from selected ecosystem: {sorted(missing_active)}")
    paths = _snapshot_paths(sample, active_envs, tool_manager)
    for env in ordered:
        if env not in paths:
            paths[env] = (_lifecycle_env_binding(env, sample, tool_manager)
                          or _discovery_env_binding(env, tool_manager))
    env_paths = {env: paths[env] for env in ordered}
    expanded_initial = copy.deepcopy(init_state or {})
    for env in ordered:
        if env not in expanded_initial:
            default = tool_manager.default_world(env)
            result = tool_manager.validate_config(env, default)
            if not str(result).startswith("Successfully"):
                raise ValueError(f"Cannot validate default world for {env}: {result}")
            expanded_initial[env] = default
    expanded_final = copy.deepcopy(
        ((reference or {}).get("final_state") or {}) if isinstance(reference, dict) else {}
    )
    for env in ordered:
        if env not in expanded_final:
            expanded_final[env] = copy.deepcopy(expanded_initial[env])
    business_tools = tool_manager.filter_tools(ordered, exporter_version=version)
    return name, members, ordered, env_paths, expanded_initial, expanded_final, business_tools


def _hierarchical_slime_prompt(prompt: list, tool_manager, name: str, member_map: dict, members: list,
                               business_tools: list) -> list:
    """Render direct reference history as hierarchical discovery history and add instructions."""
    from src.eval.toolagent.runtime.discovery import render_history

    task = {"envs": members, "business_tools": business_tools, "tools": TOOLS}
    rendered = render_history(prompt, tool_manager, task)
    addition = instructions(name, member_map)
    if rendered and rendered[0].get("role") == "system":
        rendered[0] = {**rendered[0], "content": rendered[0].get("content", "") + "\n\n" + addition}
    else:
        rendered.insert(0, {"role": "system", "content": addition})
    return rendered


def convert_to_slime_format(
    sample: dict,
    *,
    tool_manager=None,
    log: ExportLog | None = None,
    admission: str = "qualification",
    tool_protocol: str = "direct",
    ecosystem: str | None = None,
) -> list:
    """Convert qualified tasks into RL rows with frozen environments and prior-turn history."""
    if tool_protocol not in RL_TOOL_PROTOCOLS:
        raise ValueError(f"Unknown RL tool protocol: {tool_protocol!r}")
    training_turns = _training_turns(sample, require_trust=True, tool_manager=tool_manager, log=log, admission=admission)
    own_manager = tool_manager is None and any(exportable for _, _, exportable in training_turns)
    try:
        if own_manager:
            tool_manager = _sample_tool_manager(sample, frozen=True)
        try:
            if admission == "qualification":
                training_turns = _verified_export_turns(sample, training_turns, tool_manager, log)
            return _slime_rows(sample, tool_manager, log, training_turns, admission=admission,
                               tool_protocol=tool_protocol, ecosystem=ecosystem)
        finally:
            if own_manager:
                tool_manager.shutdown()
    except FileNotFoundError as exc:
        missing = MissingExportFile("frozen_environment", exc)
        if log is not None:
            for turn, _, exportable in training_turns:
                if exportable:
                    log.reject(sample, turn, "missing_file", missing.diagnostic)
        raise missing from exc


def _slime_rows(sample, tool_manager, log, training_turns, *, admission="qualification",
                tool_protocol="direct", ecosystem=None):
    rows = []
    history = []
    if tool_protocol not in ("direct", PROTOCOL):
        raise ValueError(f"RL row conversion requires a resolved protocol, got {tool_protocol!r}")
    for turn, phases, exportable in training_turns:
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)

        for task, _ in exportable:
            reference = task.get("reference")
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            query = task.get("query", "")
            version = task_schema_exporter_version(task)
            menu = {}
            if tool_protocol == "direct" and admission == "qualification" and version >= 2:
                # An executable Python reference need not satisfy its public
                # JSON contract. Don't penalize a policy for copying that trace.
                tools = tool_manager.filter_tools(unlocked, exporter_version=version)
                menu = menu_order(tools)
                schemas = {tool["function"]["name"]: tool for tool in tools}
                problems = [reason for call in gold_calls for reason in
                            validate_tool_args_against_schema(call["name"], call["arguments"], schemas)]
                reason = "reference_schema" if problems else "history_schema"
                problems = problems or history_schema_errors(history, schemas)
                if problems:
                    if log is not None:
                        log.reject(sample, turn, reason, {
                            "category": "tool_contract", "code": reason,
                            "issues": sorted(set(problems))[:5],
                        })
                    continue
            if admission == "grade":
                bundle, phase = _bundle_phase_context(sample, phases, turn)
                grade = _load_fresh_phase_grade(bundle, phase, sample=sample)
                if grade is None:
                    raise ValueError("Grade changed during RL export")
                identity = {
                    "id": f"{sample['id']}:{phase}", "lifecycle_id": sample["id"],
                    "phase": phase, "phase_id": (task.get("covered") or [None])[0],
                    "start_time": turn.get("start_time", ""),
                    "grade_trustworthy": True, "grade_fcn_sha256": grade["grade_fcn_sha256"],
                    "grade_input_sha256": grade["input_sha256"], "grade_decision": grade["decision"],
                    "curation": {"decision": "admit", "reason": "current_phase_grade"},
                    **_family_metadata(sample, task),
                }
            else:
                identity = _row_identity(sample, turn, task)
            prompt = [_system_message(turn)]
            prompt.extend(history)
            prompt.append({"role": "user", "content": query})
            row_initial_state = init_state
            row_final_state = reference.get("final_state") or {}
            if tool_protocol == PROTOCOL:
                name, member_map, members, env_paths, row_initial_state, row_final_state, business_tools = (
                    _hierarchical_slime_inputs(
                        sample, unlocked, init_state, reference, task, tool_manager, ecosystem,
                    )
                )
                prompt = _hierarchical_slime_prompt(
                    prompt, tool_manager, name, member_map, members, business_tools,
                )
            else:
                env_paths = _snapshot_paths(sample, unlocked, tool_manager)

            metadata = {
                **{key: value for key, value in identity.items() if key != "id"},
                "envs": env_paths,
                "schema_exporter_version": version,
                **menu,
                "initial_state": row_initial_state,
                "final_state": row_final_state,
                "grade_fcn": task.get("grade_fcn") or "",
                "metrics": _task_metrics(task, reference),
                "difficulty": _task_difficulty(task, reference),
                "tool_protocol": tool_protocol,
            }
            if tool_protocol == PROTOCOL:
                metadata["ecosystem"] = name
            rows.append({
                "id": identity["id"],
                "prompt": prompt,
                "label": {"ground_truth": gold_calls},
                "metadata": metadata,
            })
        # Add the best attempt to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        best_traj = reference.get("trajectory") if isinstance(reference, dict) else None
        if best_traj:
            history.extend(_trajectory_to_messages(best_traj))
    if log is not None and rows:
        log.counts["exported"] += len(rows)
    return rows


def _validate_direct_sft_options(options: dict | None) -> None:
    """Reject unsupported selection policies before loading sources or writing output."""
    unsupported = set(options or {}) - {
        "sft_schema", "reasoning_loss_weight", "reasoning_weight_policy", "reasoning_t0",
        "reasoning_alpha", "reasoning_final_scale", "reasoning_poison_scale",
        "reasoning_cluster_factor",
        "reasoning_tokenizer", "reasoning_token_basis", "trajectory_source", "solver_order",
        "max_samples_per_task", "require_grade", "all_distinct_teacher", "all_distinct_teachers",
        "sft_selection_policy", "exclusions", "tool_protocol", "ecosystem", "eval_root",
        "tool_name_style_policy", "tool_name_style_weights",
        "tool_name_style_granularity", "tool_name_style_seed",
    }
    if unsupported:
        raise ValueError("Unsupported direct SFT options: " + ", ".join(sorted(unsupported)))
    if (options or {}).get("trajectory_source", "reference") not in {"reference", "eval", "eval_then_reference"}:
        raise ValueError("trajectory_source must be reference, eval, or eval_then_reference")
    if (options or {}).get("tool_protocol", "direct") not in {"direct", PROTOCOL}:
        raise ValueError("Unknown tool_protocol")
    teacher = (options or {}).get("all_distinct_teacher")
    if teacher is not None and (not isinstance(teacher, str) or not teacher.strip()):
        raise ValueError("all_distinct_teacher must be a nonempty solver name")
    _distinct_teacher_solvers(options)
    _validate_sft_selection_policy((options or {}).get("sft_selection_policy"))
    sft_schema_mode(options)
    validate_reasoning_loss_weight((options or {}).get("reasoning_loss_weight", 1.0))
    parse_reasoning_weight_config(options or {})
    style_config = parse_tool_name_style_config(options or {})
    if (options or {}).get("tool_protocol", "direct") == PROTOCOL and style_config.enabled:
        raise ValueError("tool_name_style_policy='diverse_v1' cannot be used with hierarchical SFT tool_protocol")


def convert_to_swift_format(
        sample: dict, tool_manager: ToolManager,
        *, sft_options: dict | None = None, log: ExportLog | None = None,
    ) -> list:
    """Export native MS-Swift agent messages with conservative batch loss masks.

    Swift 4.6.2 renders JSON literals and preserves message loss natively with
    template_backend=swift. No ToolAgent training plugin is required.
    """
    def _trajectory_to_swift_messages(
            trajectory: list, think: bool = True, loss: bool = True,
            *, mask_records: list | None = None, message_offset: int = 0,
            weight_records: list | None = None,
        ) -> list:
        messages = []
        last_assistant_index = max(
            (i for i, item in enumerate(trajectory) if item.get("role") == "assistant"), default=-1,
        )
        # Match emitted text boundaries in both schemas, including empty think blocks.
        mask_plan = _tool_call_mask_plan(trajectory, strict_ra=think)
        masked_reasoning = _masked_reasoning_steps(trajectory, mask_plan)
        text_masks = _text_mask_plan(trajectory, strict_ra=think) if loss else {}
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
                step_loss = loss and step.get("loss") is not False and step.get("loss_scale") != 0
                # Mask the reasoning associated with a rejected batch, not later recovery.
                if reasoning_content and think:
                    assert isinstance(reasoning_content, str)
                    reasoning_loss = (step_loss and index not in masked_reasoning
                                     and "reasoning" not in text_masks.get(index, {}))
                    if reasoning_weight_policy == "dynamic_cap_v2":
                        tokens = reasoning_token_counter.count(reasoning_content) if reasoning_loss else 0
                        is_post_error = _step_after_error(trajectory, index)
                        is_final_think = (index == last_assistant_index and not step.get("tools"))
                        flagged = bool(is_grader_aware(reasoning_content)) if reasoning_loss else False
                        scale = compute_reasoning_loss_scale_v2(
                            tokens=tokens, text=reasoning_content,
                            is_post_error=is_post_error, is_final_think=is_final_think,
                            w0=reasoning_config.weight, t0=reasoning_config.t0,
                            alpha=reasoning_config.alpha, final_scale=reasoning_config.final_scale,
                            poison_scale=reasoning_config.poison_scale,
                            cluster_factor=reasoning_config.cluster_factor,
                        ) if reasoning_loss else 0.0
                        reasoning_message = {
                            "role": "assistant", "content": f"<think>\n{reasoning_content}\n</think>\n",
                            "loss": bool(reasoning_loss and scale > 0),
                            "loss_scale": float(scale) if reasoning_loss else 0.0,
                        }
                        if weight_records is not None:
                            weight_records.append({
                                "message_index": message_offset + len(messages),
                                "step": index, "tokens": int(tokens), "scale": float(scale),
                                "supervised": bool(reasoning_loss), "is_post_error": bool(is_post_error),
                                "is_final_think": bool(is_final_think), "grader_aware": flagged,
                            })
                    else:
                        reasoning_message = {"role": "assistant", "content": f"<think>\n{reasoning_content}\n</think>\n",
                                                 "loss": reasoning_loss and reasoning_weight > 0}
                        if reasoning_weight != 1:
                            reasoning_message["loss_scale"] = reasoning_weight if reasoning_loss else 0.0
                    messages.append(reasoning_message)
                if content:
                    messages.append({"role": "assistant", "content": content,
                                     "loss": step_loss and "content" not in text_masks.get(index, {})})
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

    _validate_direct_sft_options(sft_options)
    rows = []
    history = []
    history_contracts = []
    hierarchical = (sft_options or {}).get("tool_protocol") == PROTOCOL
    strict_ra = sft_schema_mode(sft_options) == "reasoning-action"
    reasoning_config = parse_reasoning_weight_config(sft_options)
    reasoning_weight = reasoning_config.weight
    reasoning_weight_policy = reasoning_config.policy
    reasoning_token_counter = None
    if reasoning_weight_policy == "dynamic_cap_v2":
        reasoning_token_counter = get_reasoning_token_counter(
            reasoning_config.tokenizer, basis=reasoning_config.token_basis,
        )
    selection_policy = _validate_sft_selection_policy((sft_options or {}).get("sft_selection_policy"))
    distinct_teacher_selection = _distinct_teacher_solvers(sft_options) is not None
    style_config = parse_tool_name_style_config(sft_options)
    for turn, phases, exportable in _training_turns(
        sample, require_trust=False, tool_manager=tool_manager, log=log, sft_options=sft_options,
    ):
        # Tools must match the toolset the turn's gold trace actually ran under
        unlocked = unlocked_envs(phases, turn, turn.get("init_state") or {})
        if hierarchical:
            name, members, groups = ecosystem_catalog(
                tool_manager, sample.get("envs") or unlocked,
                task_schema_exporter_version(turn.get("best_task") or {}), sft_options.get("ecosystem"),
            )
            phase_contract = {"start": 1 + len(history), "groups": groups}
        for task, attempts in exportable:
            tool_schemas = tool_manager.filter_tools(
                unlocked or sample["envs"], exporter_version=task_schema_exporter_version(task),
            )
            candidate_servers = list(dict.fromkeys([
                *(unlocked or ()),
                *(sample.get("envs") or ()),
                *(getattr(tool_manager, "servers", ()) or ()),
                *(getattr(tool_manager, "builtin_servers", ()) or ()),
            ]))
            # Each trainable attempt is a SFT sample
            for attempt in attempts:
                if not _is_trainable(attempt):
                    if log is not None:
                        log.reject(sample, turn, "sft_candidate_excluded:reference:untrainable_attempt")
                    continue
                if strict_ra:
                    # Also cover direct reference conversion, which does not use eval admission.
                    problem, audit = _validate_reasoning_action_attempt(attempt, TOOLS if attempt.get("tool_protocol") == PROTOCOL else tool_schemas)
                    if problem:
                        if log is not None:
                            log.reject(sample, turn, f"sft_candidate_excluded:reference:{problem}")
                        continue
                    audit["current_message_start"] = 1 + len(history)
                row_tool_schemas = tool_schemas
                row_trajectory = attempt["trajectory"]
                row_history = history
                system = _system_message(turn)
                style_meta = None
                if style_config.enabled and not hierarchical:
                    lifecycle_id = sample.get("id") or ""
                    phase_label = turn.get("phase") or ""
                    canonical_sig = (
                        (attempt.get("sft_selection") or {}).get("tool_call_sha256")
                        or tool_call_trajectory_sha256(attempt["trajectory"])
                    )
                    style_key = (style_assignment_key(
                        style_config.granularity,
                        lifecycle_id=lifecycle_id, phase=phase_label, canonical_sha256=canonical_sig,
                    ) or (f"{lifecycle_id}:{phase_label}" if style_config.granularity == "phase"
                          else f"{lifecycle_id}:{phase_label}:{canonical_sig}"))
                    style_plan = build_style_plan(
                        tool_schemas, candidate_servers, config=style_config, key=style_key,
                    )
                    traj_rewrites = prefix_rewrites = 0
                    if style_plan.renamed_tools:
                        protected_literals = (
                            style_literals(trajectory=attempt["trajectory"])
                            | style_literals(messages=[system, *history])
                        )
                        row_tool_schemas = apply_style_to_tool_schemas(tool_schemas, style_plan.name_map)
                        row_trajectory, traj_rewrites = apply_style_to_trajectory(
                            attempt["trajectory"], style_plan.name_map, protected_literals=protected_literals,
                        )
                        styled_prefix, prefix_rewrites = apply_style_to_swift_messages(
                            [system, *history], style_plan.name_map, protected_literals=protected_literals,
                        )
                        system, row_history = styled_prefix[0], styled_prefix[1:]
                        if strict_ra:
                            for batch_entry in audit.get("masked_tool_batches") or ():
                                batch_entry["tool_names"] = [
                                    style_plan.name_map.get(n, n) if isinstance(n, str) else n
                                    for n in batch_entry.get("tool_names") or ()
                                ]
                    style_meta = style_plan.to_metadata(
                        text_rewrites=traj_rewrites + prefix_rewrites,
                        granularity=style_config.granularity,
                        seed=style_config.seed,
                        weights=style_config.effective_weights(),
                        style_key=style_key,
                        servers=candidate_servers,
                    )
                tools = json.dumps(TOOLS if hierarchical else row_tool_schemas, ensure_ascii=False)
                call_mask_records = []
                weight_records = []
                current = _trajectory_to_swift_messages(
                    trajectory=row_trajectory, mask_records=call_mask_records,
                    message_offset=1 + len(row_history),
                    weight_records=weight_records if reasoning_weight_policy == "dynamic_cap_v2" else None,
                )
                if hierarchical:
                    system = {**system, "content": system["content"] + "\n\n" + instructions(name, members)}
                    if attempt.get("tool_protocol") != PROTOCOL:
                        current, positions = render_phase(current, groups)
                        for mask in call_mask_records:
                            start = phase_contract["start"]
                            mask["message_index"] = start + positions[mask["message_index"] - start]
                        for record in weight_records:
                            start = phase_contract["start"]
                            record["message_index"] = start + positions[record["message_index"] - start]
                current_start = phase_contract["start"] if hierarchical else 1 + len(row_history)
                current, layout_positions = ensure_current_thinking(current, 0)
                if reasoning_weight_policy == "dynamic_cap_v2":
                    # Synthetic empty wrappers have no reasoning tokens.  Mark them
                    # masked so DRAW cannot silently train them at unit weight.
                    for message in current:
                        if is_empty_thinking_wrapper(message):
                            message["loss"] = False
                            message["loss_scale"] = 0.0
                for mask in call_mask_records:
                    mask["message_index"] = (
                        current_start + layout_positions[mask["message_index"] - current_start]
                    )
                for record in weight_records:
                    record["message_index"] = (
                        current_start + layout_positions[record["message_index"] - current_start]
                    )
                messages = [system] + row_history + current
                if log is not None:
                    log.counts["exported"] += 1
                rows.append({"messages": messages, "tools": tools, "metadata": {
                    **_family_metadata(
                        {k: v for k, v in sample.items() if k not in {"scenarios", "turns", "tasks"}}, task,
                    ),
                    "lifecycle_id": sample.get("id"), "phase": turn.get("phase"),
                    "schema_exporter_version": task_schema_exporter_version(task),
                    "trajectory_source": "eval" if attempt.get("eval_solver") else "reference",
                    "solver": attempt.get("eval_solver"), "sample_index": attempt.get("eval_sample_index"),
                    "sft_tool_serialization": {
                        "policy": "json-literals-v1", "backend": "ms-swift-native",
                    },
                    "sft_call_masking": {
                        "policy": "any-masked-call-masks-batch-and-reasoning-v2",
                        "granularity": "tool_call_batch_and_reasoning", "masked_calls": call_mask_records,
                    },
                }})
                if hierarchical:
                    metadata = rows[-1]["metadata"]
                    metadata.update(tool_protocol=PROTOCOL, discovery_phases=[*history_contracts, phase_contract])
                    validate_protocol(rows[-1], metadata)
                if distinct_teacher_selection:
                    rows[-1]["metadata"]["sft_selection"] = attempt.get("sft_selection") or {
                        "policy": ("clean_first_distinct_teacher"
                                   if selection_policy == CLEAN_FIRST_SFT
                                   else "all_distinct_teacher"),
                        "selection_policy": selection_policy,
                        "source": "reference",
                        "tool_call_sha256": tool_call_trajectory_sha256(attempt["trajectory"]),
                    }
                if reasoning_weight != 1:
                    rows[-1]["metadata"]["reasoning_loss_weight"] = reasoning_weight
                if reasoning_weight_policy == "dynamic_cap_v2":
                    policy_meta = reasoning_config.policy_metadata()
                    supervised = [record for record in weight_records if record["supervised"]]
                    policy_meta["blocks"] = weight_records
                    policy_meta["summary"] = {
                        "blocks": len(weight_records),
                        "supervised_blocks": len(supervised),
                        "supervised_tokens": sum(record["tokens"] for record in supervised),
                        "weighted_tokens": round(sum(record["tokens"] * record["scale"] for record in supervised), 3),
                        "capped_blocks": sum(1 for record in supervised if record["tokens"] > reasoning_config.t0),
                        "zero_scale_blocks": sum(1 for record in supervised if record["scale"] <= 0),
                        "grader_blocks": sum(1 for record in supervised if record["grader_aware"]),
                        "recovery_blocks": sum(1 for record in supervised if record["is_post_error"]),
                        "final_blocks": sum(1 for record in supervised
                                            if record["is_final_think"] and record["tokens"] > reasoning_config.t0),
                    }
                    rows[-1]["metadata"]["reasoning_loss_policy"] = policy_meta
                if style_meta is not None:
                    rows[-1]["metadata"]["sft_tool_name_style"] = style_meta
                if strict_ra:
                    audit["masked_tool_calls"] = call_mask_records
                    rows[-1]["metadata"]["sft_validation"] = audit
                    audit["context_warnings"] = [
                        {"message_index": i, "reason": issue,
                         "scope": "historical_context" if i < audit["current_message_start"] else "masked_current_action"}
                        for i, message in enumerate(messages)
                        if message["role"] == "tool_call" and message.get("loss") is False
                        if (issue := _sft_call_schema_issue(json.loads(message["content"]), TOOLS if hierarchical else row_tool_schemas))
                    ]

        # Add best attempt messages to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        if isinstance(reference, dict) and reference.get("trajectory"):
            previous = _trajectory_to_swift_messages(trajectory=reference["trajectory"], think=False, loss=False)
            if hierarchical and previous:
                previous, _ = render_phase(previous, groups)
                history_contracts.append(phase_contract)
            history.extend(previous)
    return rows


def convert_to_slime_data(
    samples: list, output_path, shuffle: bool = False, seed: int = 42,
    log: ExportLog | None = None, *, tool_protocol: str = "direct", ecosystem: str | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    if tool_protocol not in ("direct", PROTOCOL):
        raise ValueError(f"Raw RL conversion requires tool_protocol direct or hierarchical, got {tool_protocol!r}")
    rows, row_ids = [], set()
    for path, sample in samples:
        try:
            for row in convert_to_slime_format(
                    sample, log=log, tool_protocol=tool_protocol, ecosystem=ecosystem):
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
    *, sft_options: dict | None = None, log: ExportLog | None = None,
) -> list:
    """Write and return native MS-Swift agent-format SFT JSONL rows."""
    _validate_direct_sft_options(sft_options)
    # Fail closed on tokenizer/configuration errors before entering the
    # per-sample best-effort loop below. Otherwise a misspelled local DRAW
    # tokenizer is swallowed and an apparently successful empty export is
    # written to disk.
    reasoning_config = parse_reasoning_weight_config(sft_options)
    if reasoning_config.policy == "dynamic_cap_v2":
        get_reasoning_token_counter(reasoning_config.tokenizer, basis=reasoning_config.token_basis)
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
        _write_jsonl(Path(output_path), rows, shuffle, seed)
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
                try:
                    source = Path(resolve_data_path(relative)).read_bytes()
                except FileNotFoundError as exc:
                    raise MissingExportFile("bundled_environment", exc, env=name) from exc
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


def write_manifest(path, samples: list, outputs: list, logs: dict, *, reasoning_loss_weight: float = 1.0,
                   reasoning_weight_policy: str = "constant", reasoning_weight_config: dict | None = None,
                   reasoning_tokenizer: str | None = None, reasoning_token_basis: str = "auto",
                   tool_name_style_policy: str = "fixed", tool_name_style_weights: dict | None = None,
                   tool_name_style_granularity: str = "row", tool_name_style_seed: int | None = None) -> None:
    """Each file with its rows and hash, the filter counts, the dropped phases, and the runs behind them."""
    from src.utils.provenance import run_record, utc_now

    if reasoning_weight_policy not in REASONING_WEIGHT_POLICIES:
        raise ValueError(f"Unknown reasoning_weight_policy: {reasoning_weight_policy!r}")
    manifest_reasoning_config = dict(reasoning_weight_config or {})
    if reasoning_weight_policy == "dynamic_cap_v2":
        # Keep generic CLI manifests equivalent to export_task_folders manifests.
        manifest_reasoning_config.setdefault("w0", validate_reasoning_loss_weight(reasoning_loss_weight))
        manifest_reasoning_config.setdefault("weight", validate_reasoning_loss_weight(reasoning_loss_weight))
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
        "reasoning_loss_weight": validate_reasoning_loss_weight(reasoning_loss_weight),
        "reasoning_weight_policy": reasoning_weight_policy,
        "reasoning_weight_config": manifest_reasoning_config,
        "reasoning_tokenizer": reasoning_tokenizer,
        "reasoning_token_basis": reasoning_token_basis,
        "tool_name_style_policy": tool_name_style_policy,
        "tool_name_style_weights": tool_name_style_weights,
        "tool_name_style_granularity": tool_name_style_granularity,
        "tool_name_style_seed": tool_name_style_seed,
        "source_exclusions": sorted(first.source_exclusions) if first else [],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"✅ Manifest ({len(manifest['excluded'])} excluded phases) -> {path}")



EXPECTED_SAMPLES = 8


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


def _checked_solver_evaluation(directory: Path, solver: str, fingerprints: dict) -> dict:
    """Verify all eight raw sessions/judgments against the current summary."""
    from src.eval.toolagent.core.task_eval_store import _safe_name

    info = _load_solver_eval(directory, solver, fingerprints)
    _solver_success_count(info, solver)
    _safe_name(info["judge_id"], "judge")
    sessions = set()
    rewards = []
    for cached in info["samples"]:
        index = cached["sample_index"]
        stem = f"{solver}__{index:03d}.json"
        attempt = json.loads((directory / "attempts" / stem).read_bytes())
        judgment = json.loads((directory / "judgments" / info["judge_id"] / stem).read_bytes())
        if not isinstance(attempt, dict) or not isinstance(judgment, dict):
            raise ValueError(f"{solver}: attempt and judgment must be objects at sample {index}")
        session = attempt.get("session_id")
        verdict = judgment.get("verdict") or {}
        report = judgment.get("grade_report") or {}
        if not isinstance(verdict, dict) or not isinstance(report, dict):
            raise ValueError(f"{solver}: verdict and grade report must be objects at sample {index}")
        if (not isinstance(session, str) or not session or session in sessions
                or attempt.get("tool_protocol", "direct") != fingerprints.get("tool_protocol", "direct")
                or attempt.get("solver") != solver or type(attempt.get("sample_index")) is not int
                or attempt["sample_index"] != index
                or attempt.get("status") != "complete"
                or judgment.get("attempt_session_id") != session
                or ("session_id" in cached and cached["session_id"] != session)
                or judgment.get("status") != "complete"
                or judgment.get("solver") != solver or type(judgment.get("sample_index")) is not int
                or judgment["sample_index"] != index
                or ("task_fingerprints" in attempt and attempt["task_fingerprints"] != fingerprints)
                or type(verdict.get("success")) is not bool
                or verdict["success"] != cached["success"]):
            raise ValueError(f"{solver}: unbound or inconsistent sample {index}")
        reward = report.get("reward")
        if (report.get("error") or type(reward) not in (int, float)
                or not math.isfinite(reward) or not 0 <= reward <= 1):
            raise ValueError(f"{solver}: invalid grade judgment at sample {index}")
        if "grade_reward" in cached and cached["grade_reward"] != reward:
            raise ValueError(f"{solver}: cached grade reward mismatch at sample {index}")
        if index in info["clean_passing_samples"] and (not verdict["success"] or verdict.get("task_issues") or reward != 1):
            raise ValueError(f"{solver}: unclean passing sample {index}")
        sessions.add(session)
        rewards.append(reward)
    if not math.isclose(sum(rewards) / 8, info["mean_grade_reward"], abs_tol=1e-12):
        raise ValueError(f"{solver}: mean grade reward mismatch")
    return info


def _teacher_solver_candidates(spec: str) -> tuple[str, ...]:
    """Known solver aliases for one requested teacher, in precedence order."""
    return tuple(TEACHER_SOLVER_ALIASES.get(spec, (spec,)))


def _normalize_solver_specs(teachers) -> list[str]:
    """Accept one solver name or an ordered list; keep the first occurrence."""
    if isinstance(teachers, str):
        teachers = [teachers]
    if teachers is None:
        raise ValueError("At least one teacher solver is required")
    specs = []
    for name in teachers:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Teacher solver names must be nonempty strings")
        if name not in specs:
            specs.append(name)
    if not specs:
        raise ValueError("At least one teacher solver is required")
    return specs


def _evaluate_phase_teachers(directory: Path, specs: list[str], fingerprints: dict):
    """Return valid current teachers and diagnostics for rejected candidates.

    Every candidate must pass the same strict fresh-fingerprint check as a
    single teacher.  Legacy or stale rollouts are recorded as rejections and
    never contribute successes or SFT trajectories.
    """
    from src.eval.toolagent.core.task_eval_store import _safe_name

    valid, rejected, seen = [], {}, set()
    for spec in specs:
        chosen = None
        errors = []
        for candidate in _teacher_solver_candidates(spec):
            _safe_name(candidate, "solver")
            try:
                info = _checked_solver_evaluation(directory, candidate, fingerprints)
            except (OSError, ValueError) as error:
                errors.append(f"{candidate}: {error}")
                continue
            expected_model = TEACHER_MODEL_PREFIXES.get(spec)
            if (candidate != spec and expected_model
                    and not str(info.get("model") or "").startswith(expected_model)):
                errors.append(f"{candidate}: model {info.get('model')!r} does not match {spec}")
                continue
            chosen = (candidate, info)
            break
        if chosen is None:
            rejected[spec] = "; ".join(errors) or "No matching teacher evaluation"
            continue
        solver, info = chosen
        if solver in seen:
            continue
        seen.add(solver)
        valid.append({
            "spec": spec, "solver": solver, "model": info.get("model"),
            "successes": info["successes"], "reward": info["mean_grade_reward"],
        })
    return valid, rejected


def process_task_phase(folder: Path, student_solvers: list[str], teacher,
                       *, reasoning_loss_weight: float = 1.0, tool_protocol="direct", ecosystem=None,
                       eval_root=None, hierarchical_teacher_solver: str | None = None,
                       teacher_policy: str = ALL_VALID_TEACHERS,
                       rl_tool_protocol: str = "direct",
                       sft_selection_policy: str = CLEAN_FIRST_SFT,
                       reasoning_weight_policy: str = "constant", reasoning_t0: float = 400.0,
                       reasoning_alpha: float = 1.0, reasoning_final_scale: float = 0.4,
                       reasoning_poison_scale: float = 0.1, reasoning_tokenizer: str | None = None,
                       reasoning_cluster_factor: float = 1.0,
                       reasoning_token_basis: str = "auto",
                       tool_name_style_policy: str = "fixed",
                       tool_name_style_weights: dict | str | None = None,
                       tool_name_style_granularity: str = "row",
                       tool_name_style_seed: int = 42) -> tuple[dict, list]:
    """Route one canonical phase, preserving zero-row admission diagnostics."""
    if teacher_policy not in TEACHER_POLICIES:
        raise ValueError(f"Unknown teacher policy: {teacher_policy!r}")
    parse_reasoning_weight_config({
        "reasoning_weight_policy": reasoning_weight_policy,
        "reasoning_loss_weight": reasoning_loss_weight,
        "reasoning_t0": reasoning_t0, "reasoning_alpha": reasoning_alpha,
        "reasoning_final_scale": reasoning_final_scale,
        "reasoning_poison_scale": reasoning_poison_scale,
        "reasoning_cluster_factor": reasoning_cluster_factor,
        "reasoning_tokenizer": reasoning_tokenizer,
        "reasoning_token_basis": reasoning_token_basis,
    })
    sft_selection_policy = _validate_sft_selection_policy(sft_selection_policy)
    style_config = parse_tool_name_style_config({
        "tool_name_style_policy": tool_name_style_policy,
        "tool_name_style_weights": tool_name_style_weights,
        "tool_name_style_granularity": tool_name_style_granularity,
        "tool_name_style_seed": tool_name_style_seed,
    })
    teacher_specs = _normalize_solver_specs(teacher)
    if hierarchical_teacher_solver is not None:
        _normalize_solver_specs(hierarchical_teacher_solver)
    folder = Path(folder)
    sample = load_query_sample(folder)
    record = {"lifecycle_id": sample["id"], "phase": folder.name, "path": str(folder), "row_count": 0}
    grade = _load_fresh_phase_grade(folder.parent, folder.name, sample=sample)
    if grade is None:
        return {**record, "split": "excluded_stale_grade",
                "exclusion_reason": "missing_stale_or_invalid_grade"}, []
    decision = grade.get("decision") or {}
    if decision.get("status") != "passed" or decision.get("eval_grade_safe") is not True:
        return {**record, "split": "excluded_not_grade_safe", "exclusion_reason": "not_grade_safe"}, []
    directory, fingerprints = _evaluation_inputs(folder, sample, tool_protocol, ecosystem, eval_root)
    eval_protocol = fingerprints.get("tool_protocol", "direct")
    phase_teachers = ([hierarchical_teacher_solver]
                      if (eval_protocol == PROTOCOL and hierarchical_teacher_solver) else teacher_specs)
    record.update(input_sha256=grade["input_sha256"], fingerprints=fingerprints, grade_safe=True,
                  eval_tool_protocol=eval_protocol)
    valid_teachers, teacher_rejections = _evaluate_phase_teachers(directory, phase_teachers, fingerprints)
    teacher_solvers = [item["solver"] for item in valid_teachers]
    record.update(teacher_policy=teacher_policy, teacher_specs=phase_teachers,
                  teacher_solvers_actual=teacher_solvers, teacher_evaluations=valid_teachers,
                  teacher_solver_rejections=teacher_rejections)
    if not valid_teachers or (teacher_policy == REQUIRE_ALL_TEACHERS and teacher_rejections):
        return {**record, "split": "excluded_invalid_eval",
                "exclusion_reason": ("No valid complete teacher evaluation"
                                     if not valid_teachers
                                     else "Incomplete teacher evaluations for the configured policy")}, []
    rejected = {}
    for student in student_solvers:
        try:
            student_info = _checked_solver_evaluation(directory, student, fingerprints)
        except (OSError, ValueError) as error:
            rejected[student] = str(error)
        else:
            break
    else:
        return {**record, "split": "excluded_invalid_eval",
                "exclusion_reason": "No valid complete student evaluation",
                "student_alias_rejections": rejected}, []
    qs = student_info["successes"]
    routing_teacher = max(valid_teachers, key=lambda item: item["successes"])
    ds = routing_teacher["successes"]
    split = success_count_split(qs, ds)
    export_protocol = eval_protocol if tool_protocol == MIXED_PROTOCOL else tool_protocol
    rl_protocol = resolve_rl_tool_protocol(rl_tool_protocol, eval_protocol)
    record.update(
        split=split, tool_protocol=(export_protocol if split == "sft" else rl_protocol),
        student_solver_actual=student, teacher_solver_actual=routing_teacher["solver"],
        teacher_solvers_actual=teacher_solvers, teacher_evaluations=valid_teachers,
        teacher_policy=teacher_policy, teacher_specs=phase_teachers,
        teacher_solver_rejections=teacher_rejections,
        teacher_successes_by_solver={item["solver"]: item["successes"] for item in valid_teachers},
        student_model_actual=student_info.get("model"), teacher_model_actual=routing_teacher["model"],
        student_alias_rejections=rejected, student_successes=qs, teacher_successes=ds,
        student_samples=8, teacher_samples=8, student_reward=student_info["mean_grade_reward"],
        teacher_reward=routing_teacher["reward"],
    )
    log = ExportLog()
    try:
        if split == "rl":
            rows = convert_to_slime_format(
                sample, admission="grade", log=log,
                tool_protocol=rl_protocol, ecosystem=ecosystem,
            )
        else:
            if decision.get("sft_reference_safe") is not True:
                return {**record, "exclusion_reason": "sft_reference_not_audited_safe"}, []
            manager = _sample_tool_manager(sample, frozen=True)
            try:
                sft_options = {
                    "trajectory_source": "eval_then_reference",
                    "solver_order": [*teacher_solvers, student],
                    "max_samples_per_task": 1, "require_grade": True,
                    "all_distinct_teachers": teacher_solvers,
                    "sft_selection_policy": sft_selection_policy,
                    "sft_schema": "reasoning-action",
                    "reasoning_loss_weight": reasoning_loss_weight,
                    "reasoning_weight_policy": reasoning_weight_policy, "reasoning_t0": reasoning_t0,
                    "reasoning_alpha": reasoning_alpha, "reasoning_final_scale": reasoning_final_scale,
                    "reasoning_poison_scale": reasoning_poison_scale,
                    "reasoning_tokenizer": reasoning_tokenizer, "reasoning_token_basis": reasoning_token_basis,
                    "tool_protocol": export_protocol, "ecosystem": ecosystem,
                    "eval_root": eval_root,
                    **(style_config.to_options() if export_protocol != PROTOCOL else {"tool_name_style_policy": "fixed"}),
                }
                if len(teacher_solvers) == 1:
                    sft_options["all_distinct_teacher"] = teacher_solvers[0]
                rows = convert_to_swift_format(sample, manager, log=log, sft_options=sft_options)
            finally:
                manager.shutdown()
    except ValueError as error:
        message = str(error)
        if message.startswith("Cannot load frozen environment "):
            if _load_fresh_phase_grade(folder.parent, folder.name, sample=sample) != grade:
                raise ValueError(f"Grade changed while exporting {folder}") from error
            record.update(exclusion_reason="frozen_environment_admission_error", environment_admission_error=message)
            return record, []
        if message.startswith("Expected one ecosystem containing "):
            if _load_fresh_phase_grade(folder.parent, folder.name, sample=sample) != grade:
                raise ValueError(f"Grade changed while exporting {folder}") from error
            record.update(exclusion_reason="hierarchical_ecosystem_unresolved", environment_admission_error=message)
            return record, []
        raise
    if _load_fresh_phase_grade(folder.parent, folder.name, sample=sample) != grade:
        raise ValueError(f"Grade changed while exporting {folder}")
    if _evaluation_inputs(folder, sample, tool_protocol, ecosystem, eval_root) != (directory, fingerprints):
        raise ValueError(f"Frozen inputs changed while exporting {folder}")
    record.update(row_count=len(rows), exclusions=log.excluded, filter_counts=dict(log.counts))
    if not rows:
        record["exclusion_reason"] = f"no_admissible_{split}_candidate"
    if split == "rl" and len(rows) > 1:
        raise ValueError(f"Expected one RL row per phase: {folder}")
    signatures = set()
    model_by_solver = {item["solver"]: item["model"] for item in valid_teachers}
    for row in rows:
        metadata = row["metadata"]
        metadata.update(lifecycle_id=sample["id"], phase=folder.name)
        metadata["reward_split"] = {
            "split_policy": "success-count-v1", "split": split, "metric": "successes",
            "student_solver": student, "teacher_solver": routing_teacher["solver"],
            "teacher_solvers": teacher_solvers, "teacher_policy": teacher_policy,
            "teacher_successes_by_solver": {item["solver"]: item["successes"] for item in valid_teachers},
            "student_successes": qs, "teacher_successes": ds, "student_samples": 8, "teacher_samples": 8,
        }
        if split == "sft":
            validate_swift_row(row, sft_schema="reasoning-action", reasoning_loss_weight=reasoning_loss_weight,
                               reasoning_weight_policy=reasoning_weight_policy)
            signature = metadata["sft_selection"]["tool_call_sha256"]
            if signature in signatures:
                raise ValueError(f"Duplicate SFT trajectory: {folder}")
            signatures.add(signature)
            source = metadata.get("solver") or "reference"
            metadata["example_id"] = f"{sample['id']}:{folder.name}:{source}:{signature}"
            if export_protocol == PROTOCOL:
                metadata["example_id"] += ":" + PROTOCOL
            metadata["sft_selection"].update(task_example_count=len(rows), uniform_task_weight=1 / len(rows))
            metadata["solver_actual"] = metadata.get("solver")
            metadata["solver"] = {
                "deepseek41": "deepseek_v41_flash_1017",
                "deepseek41_1017": "deepseek_v41_flash_1017",
                "qwen9b": "qwen3.5_9b", "qwen9b_base": "qwen3.5_9b",
            }.get(source, metadata.get("solver"))
            metadata["solver_model_actual"] = (
                model_by_solver.get(source) if source in model_by_solver
                else student_info.get("model") if source == student else None
            )
    return record, rows


def _process_canonical_phase(job):
    phase, students, teacher, weight, options = job
    folder = phase.folder
    record, rows = process_task_phase(folder, students, teacher, reasoning_loss_weight=weight, **options)
    if record["split"] == "excluded_invalid_eval":
        grade = _load_fresh_phase_grade(folder.parent, folder.name)
        if grade is not None:
            for mirror in sorted(phase.mirror_folders):
                mirror_grade = _load_fresh_phase_grade(mirror.parent, mirror.name)
                if mirror_grade is None or mirror_grade.get("input_sha256") != grade.get("input_sha256"):
                    continue
                alternative, alternative_rows = process_task_phase(
                    mirror, students, teacher, reasoning_loss_weight=weight, **options,
                )
                if alternative["split"] in {"sft", "rl"}:
                    return alternative, alternative_rows
    return record, rows


def export_task_folders(task_roots, output_dir, *, student_solvers=None, teacher_solver="deepseek41",
                        teacher_solvers=None, teacher_policy=ALL_VALID_TEACHERS,
                        reasoning_loss_weight=1.0, seed=42, workers=8, tool_protocol="direct", ecosystem=None,
                        eval_root=None, hierarchical_teacher_solver=None,
                        rl_tool_protocol="direct",
                        sft_selection_policy=CLEAN_FIRST_SFT,
                        reasoning_weight_policy="constant", reasoning_t0=400.0, reasoning_alpha=1.0,
                        reasoning_final_scale=0.4, reasoning_poison_scale=0.1,
                        reasoning_cluster_factor=1.0,
                        reasoning_tokenizer=None, reasoning_token_basis="auto",
                        tool_name_style_policy="fixed", tool_name_style_weights=None,
                        tool_name_style_granularity="row", tool_name_style_seed=None) -> dict:
    """Write a validated SFT/RL package atomically; never overwrite an existing target."""
    from src.grade.scanner import scan_task_phases
    from src.data.validate_data import validate_package
    from src.utils.provenance import run_record, utc_now

    if tool_protocol not in ("direct", PROTOCOL, MIXED_PROTOCOL):
        raise ValueError("Unknown tool_protocol")
    if rl_tool_protocol not in RL_TOOL_PROTOCOLS:
        raise ValueError("Unknown rl_tool_protocol")
    if teacher_policy not in TEACHER_POLICIES:
        raise ValueError(f"Unknown teacher policy: {teacher_policy!r}")
    sft_selection_policy = _validate_sft_selection_policy(sft_selection_policy)
    if eval_root is not None:
        eval_root = Path(eval_root).expanduser().resolve()
        if not (eval_root / "tasks").is_dir():
            raise ValueError("Expected an evaluation root containing tasks/")
    if isinstance(student_solvers, str):
        student_solvers = [student_solvers]
    student_solvers = list(student_solvers or ["qwen9b", "qwen9b_base"])
    if not student_solvers or any(not isinstance(name, str) or not name.strip() for name in student_solvers):
        raise ValueError("student_solvers must be a nonempty list of solver names")
    teacher_specs = _normalize_solver_specs(teacher_solvers if teacher_solvers is not None else teacher_solver)
    from src.eval.toolagent.core.task_eval_store import _safe_name
    for name in [*student_solvers, *teacher_specs, *([hierarchical_teacher_solver] if hierarchical_teacher_solver else [])]:
        _safe_name(name, "solver")
    reasoning_config = parse_reasoning_weight_config({
        "reasoning_weight_policy": reasoning_weight_policy,
        "reasoning_loss_weight": reasoning_loss_weight,
        "reasoning_t0": reasoning_t0, "reasoning_alpha": reasoning_alpha,
        "reasoning_final_scale": reasoning_final_scale,
        "reasoning_poison_scale": reasoning_poison_scale,
        "reasoning_cluster_factor": reasoning_cluster_factor,
        "reasoning_tokenizer": reasoning_tokenizer,
        "reasoning_token_basis": reasoning_token_basis,
    })
    weight = reasoning_config.weight
    style_config = parse_tool_name_style_config({
        "tool_name_style_policy": tool_name_style_policy,
        "tool_name_style_weights": tool_name_style_weights,
        "tool_name_style_granularity": tool_name_style_granularity,
        "tool_name_style_seed": seed if tool_name_style_seed is None else tool_name_style_seed,
    }, default_seed=seed)
    if tool_protocol == PROTOCOL and style_config.enabled:
        raise ValueError("tool_name_style_policy='diverse_v1' cannot be combined with tool_protocol='hierarchical'")
    if type(workers) is not int or workers < 1:
        raise ValueError("workers must be a positive integer")
    destination = Path(output_dir).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Output already exists; choose a new target: {destination}")
    roots = [Path(root).expanduser().resolve() for root in task_roots]
    if any(root == destination or root.is_relative_to(destination) for root in roots):
        raise ValueError("Output must not contain an input task folder")
    rejected = []
    phases = [phase for phase in scan_task_phases(roots, rejected_bundles=rejected) if phase.selected]
    if not phases:
        raise ValueError("No canonical task phases found; no outputs written")
    random.Random(seed).shuffle(phases)
    destination.parent.mkdir(parents=True, exist_ok=True)
    records, counts, sources, sft_protocols, rl_protocols, sft_tiers, sft_name_styles = (
        [], Counter(), Counter(), Counter(), Counter(), Counter(), Counter(),
    )
    with TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as temporary:
        staging = Path(temporary)
        with ExitStack() as stack:
            streams = {}
            for relative in ["sft/train.jsonl", "sft/swift_train.jsonl", "sft/swift_train.row-map.jsonl", "rl/train.jsonl"]:
                path = staging / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                streams[relative] = stack.enter_context(path.open("w", encoding="utf-8"))
            (staging / "rl/envs").mkdir()
            options = {"tool_protocol": tool_protocol, "ecosystem": ecosystem, "eval_root": eval_root,
                       "hierarchical_teacher_solver": hierarchical_teacher_solver,
                       "teacher_policy": teacher_policy, "rl_tool_protocol": rl_tool_protocol,
                       "sft_selection_policy": sft_selection_policy,
                       "reasoning_weight_policy": reasoning_config.policy,
                       "reasoning_t0": reasoning_config.t0, "reasoning_alpha": reasoning_config.alpha,
                       "reasoning_final_scale": reasoning_config.final_scale,
                       "reasoning_poison_scale": reasoning_config.poison_scale,
                       "reasoning_cluster_factor": reasoning_config.cluster_factor,
                       "reasoning_tokenizer": reasoning_config.tokenizer,
                       "reasoning_token_basis": reasoning_config.token_basis,
                       **style_config.to_options()}
            jobs = [(phase, student_solvers, teacher_specs, weight, options) for phase in phases]
            if workers == 1:
                results = map(_process_canonical_phase, jobs)
            else:
                executor = stack.enter_context(ProcessPoolExecutor(max_workers=workers))
                results = executor.map(_process_canonical_phase, jobs, chunksize=1)
            for number, (record, rows) in enumerate(results, 1):
                kind = record["split"]
                if kind == "rl":
                    bundle_environments(rows, staging / "rl")
                for row in rows:
                    streams[f"{kind}/train.jsonl"].write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                    if kind == "sft":
                        projection = {key: row[key] for key in ("messages", "tools")}
                        streams["sft/swift_train.jsonl"].write(json.dumps(projection, ensure_ascii=False, allow_nan=False) + "\n")
                        streams["sft/swift_train.row-map.jsonl"].write(json.dumps({
                            "row": counts["sft"] + 1, "lifecycle_id": record["lifecycle_id"],
                            "phase": record["phase"], "example_id": row["metadata"]["example_id"],
                        }, ensure_ascii=False) + "\n")
                        sources[row["metadata"].get("solver_actual") or "reference"] += 1
                        sft_protocols[row["metadata"].get("tool_protocol", "direct")] += 1
                        selection = row["metadata"].get("sft_selection") or {}
                        if tier := selection.get("selection_tier"):
                            sft_tiers[tier] += 1
                        style_info = row["metadata"].get("sft_tool_name_style")
                        if isinstance(style_info, dict) and style_info.get("style"):
                            sft_name_styles[style_info["style"]] += 1
                    elif kind == "rl":
                        rl_protocols[record.get("tool_protocol", "direct")] += 1
                    counts[kind] += 1
                records.append(record)
                if number % 25 == 0 or number == len(phases):
                    print(f"Processed {number}/{len(phases)}: {dict(counts)}", flush=True)
        if not counts["sft"] and not counts["rl"]:
            raise ValueError("No trainable rows found; no dataset published")
        source_record = run_record()
        sft_trajectory_policy = (
            "clean-first-distinct-teacher"
            if sft_selection_policy == CLEAN_FIRST_SFT
            else "all-distinct-teacher"
        )
        manifest = {
            "created_at": utc_now(), "exporter": {key: source_record[key] for key in ("commit", "dirty_files", "diff_sha256")},
            "task_roots": [str(root) for root in roots], "canonical_phases": len(phases),
            **({"eval_root": str(eval_root)} if eval_root is not None else {}),
            "grade_safe_phases": sum(record.get("grade_safe", False) for record in records),
            "counts": dict(Counter(record["split"] for record in records)),
            "row_counts": {"sft": counts["sft"], "rl": counts["rl"]}, "sft_sources": dict(sources),
            "sft_tool_protocols": dict(sft_protocols), "rl_tool_protocols": dict(rl_protocols),
            "sft_selection_tiers": dict(sft_tiers),
            **({"sft_tool_name_styles": dict(sorted(sft_name_styles.items()))} if style_config.enabled else {}),
            "policy": {"split_policy": "success-count-v1", "metric": "successes", "n_samples": 8,
                       "student_solvers": student_solvers, "teacher_solver": teacher_specs[0],
                       "teacher_solvers": teacher_specs,
                       "teacher_policy": {
                           "name": teacher_policy,
                           "validity": "current-fingerprints-only",
                           "routing": "max-teacher-successes",
                           "sft_trajectory_policy": sft_trajectory_policy,
                           "solver_aliases": {spec: list(_teacher_solver_candidates(spec)) for spec in teacher_specs},
                       },
                       **({"hierarchical_teacher_solver": hierarchical_teacher_solver} if hierarchical_teacher_solver else {}),
                       "sft_student_successes": [6, 7, 8], "sft_student_zero_requires_teacher_positive": True,
                       "rl_all_other_grade_safe": True, "sft_policy": sft_trajectory_policy,
                       "sft_selection_policy": sft_selection_policy,
                       "sft_schema": "reasoning-action", "reasoning_loss_weight": weight,
                       "reasoning_weight_policy": reasoning_config.policy,
                        "reasoning_weight_config": reasoning_config.policy_metadata()["config"],
                        "reasoning_tokenizer": reasoning_config.tokenizer,
                        "reasoning_token_basis": reasoning_config.token_basis,
                       "sft_tool_name_style_policy": style_config.policy,
                       **({
                           "sft_tool_name_style_weights": style_config.effective_weights(),
                           "sft_tool_name_style_granularity": style_config.granularity,
                           "sft_tool_name_style_seed": style_config.seed,
                       } if style_config.enabled else {}),
                       "sft_tool_protocol": tool_protocol,
                       "rl_tool_protocol": rl_tool_protocol,
                       "sft_source_priority": [*teacher_specs, *student_solvers, "audited_reference"],
                       "seed": seed, "ordering": "seeded_shuffle"},
            "files": {}, "phases": records, "rejected_bundles": [vars(item) for item in rejected],
            "bundled_environments": len(list((staging / "rl/envs").glob("*.py"))),
        }
        for relative in streams:
            path = staging / relative
            manifest["files"][relative] = {
                "sha256": _file_sha256(path), "rows": counts["rl" if relative.startswith("rl/") else "sft"],
            }
        for kind in ("sft", "rl"):
            zeros = [record for record in records if record["split"] == kind and not record["row_count"]]
            manifest[f"{kind}_zero_row_phases"] = len(zeros)
            atomic_write(staging / f"{kind}_zero_rows.jsonl",
                         "".join(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in zeros))
        with (staging / "task_split.csv").open("w", encoding="utf-8", newline="") as stream:
            fields = ["lifecycle_id", "phase", "split", "row_count", "student_successes",
                      "teacher_successes", "student_solver_actual", "teacher_solver_actual",
                      "teacher_solvers_actual", "teacher_policy", "tool_protocol",
                      "eval_tool_protocol", "exclusion_reason", "path"]
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({**record, "teacher_solvers_actual": ";".join(record.get("teacher_solvers_actual") or ())}
                             for record in records)
        atomic_write(staging / "manifest.json", manifest, default=str)
        sft_selection_note = (
            "SFT uses clean-first selection over distinct eligible tool trajectories from every valid configured teacher "
            "(keeping only 0-masked trajectories when available, otherwise minimal-masked fallback trajectories, ordered shortest-first), "
            "then one cleanest student or audited reference.\n"
            if sft_selection_policy == CLEAN_FIRST_SFT
            else "SFT uses all distinct eligible tool trajectories from every valid configured teacher, then one student or audited reference.\n"
        )
        atomic_write(staging / "README.md", (
            "# ToolAgent SFT / RL dataset\n\n"
            "Generated by src.data.process_data from the task roots in manifest.json.\n\n"
            "Train SFT with sft/swift_train.jsonl; sft/train.jsonl is the metadata audit view.\n"
            "Train RL with rl/train.jsonl and set TOOLAGENT_ROOT to this package's rl directory.\n\n"
            "Routing: fresh grade-safe inputs and complete teacher/student eight-attempt evaluations.\n"
            "SFT: student 6-8 successes, or student zero and teacher positive; all others go to RL.\n"
            + sft_selection_note
            + "Failed tool batches and their reasoning are masked together. Reasoning weight is recorded in manifest.json.\n\n"
            "RL rows carry metadata.tool_protocol (direct or hierarchical; default direct for legacy rows).\n"
            "Slime reads this field per sample; hierarchical rows include discovery instructions/history and bundled ecosystem envs.\n\n"
            "Validate with bash scripts/data/validate_data.sh <package> [--split sft|rl].\n"
            "No tokenization, training or train/dev/test partition was performed.\n"
            "Future evaluation partitions should group by lifecycle_id.\n"
        ))
        validation = validate_package(staging, max_issues=0)
        atomic_write(staging / "validation.json", validation)
        if validation["errors"]:
            raise ValueError(f"Package validation failed: {validation['errors']} errors")
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Output appeared during processing: {destination}")
        staging.rename(destination)
    print(json.dumps({"output_dir": str(destination), "row_counts": manifest["row_counts"],
                      "counts": manifest["counts"]}, ensure_ascii=False, indent=2), flush=True)
    return manifest

def parse_args():
    parser = argparse.ArgumentParser(description="Split fresh evaluated task folders into SFT/RL and export a validated package.")
    parser.add_argument("task_folders", nargs="*", help="One or more task folders.")
    parser.add_argument("--raw_data_folder", "--task-root", nargs="+", default=None,
                        help="Task folders (alternative to positional folders).")
    parser.add_argument("--output-dir", "--target-folder", "--output_dir", type=Path,
                        help="Target SFT/RL package directory; defaults to data/data_<valid count>.")
    parser.add_argument("--student-solvers", "--student-solver", dest="student_solvers", nargs="+",
                        default=["qwen9b", "qwen9b_base"],
                        help="Ordered student solver candidates; use the first valid complete evaluation.")
    parser.add_argument("--tool-protocol", choices=("direct", PROTOCOL, MIXED_PROTOCOL), default="direct",
                        help="SFT tool protocol (mixed keeps direct rows direct and native hierarchical rows hierarchical)")
    parser.add_argument("--rl-tool-protocol", choices=RL_TOOL_PROTOCOLS, default="direct",
                        help="RL tool protocol: direct (default), hierarchical, or mixed (follow each phase's evaluation protocol)")
    parser.add_argument("--ecosystem", help="Select an ecosystem when membership is ambiguous")
    parser.add_argument("--eval-root", type=Path, help="Read phase eval evidence from this external root")
    parser.add_argument("--teacher-solver", action="append", dest="teacher_solver_args", default=None,
                        help="Teacher solver ID; repeat the option for multiple teachers.")
    parser.add_argument("--teacher-solvers", nargs="+", dest="teacher_solver_list", default=None,
                        help="One or more teacher solver IDs in priority order.")
    parser.add_argument("--teacher-policy", choices=TEACHER_POLICIES, default=ALL_VALID_TEACHERS,
                        help="all-valid uses every currently valid configured teacher; require-all excludes a phase if any configured teacher is not valid.")
    parser.add_argument("--sft-selection-policy", choices=SFT_SELECTION_POLICIES, default=CLEAN_FIRST_SFT,
                        help="SFT trajectory selection per phase: clean-first (default: keep only 0-masked distinct trajectories when available, else minimal-masked fallback, shortest-first) or all-distinct (keep all distinct eligible teacher trajectories).")
    parser.add_argument("--hierarchical-teacher-solver", default=None,
                        help="Legacy single-teacher override for phases evaluated with eval_hierarchical/.")
    parser.add_argument("--workers", type=int, default=8, help="Local conversion processes (default: 8).")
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
    parser.add_argument("--source_exclusions_path", type=str, default=None,
                        help="Source-bound quarantine JSON (sources[].grade_fcn_sha256) for RL only.")
    parser.add_argument("--reasoning_loss_weight", "--reasoning-loss-weight", type=float, default=1.0,
                        help="SFT reasoning weight; zero masks reasoning, without changing source admission or text.")
    parser.add_argument("--reasoning-weight-policy", choices=REASONING_WEIGHT_POLICIES, default="constant",
                        help="SFT reasoning weight policy: constant (legacy) or dynamic_cap_v2 (DRAW v2).")
    parser.add_argument("--reasoning-t0", type=float, default=400.0,
                        help="DRAW v2 healthy reasoning-block budget in rendered tokens.")
    parser.add_argument("--reasoning-alpha", type=float, default=1.0,
                        help="DRAW v2 tail exponent >=1; alpha=1 gives a strict token-budget cap.")
    parser.add_argument("--reasoning-final-scale", type=float, default=0.4,
                        help="DRAW v2 multiplier for long non-recovery final-turn reasoning.")
    parser.add_argument("--reasoning-poison-scale", type=float, default=0.1,
                        help="DRAW v2 multiplier for high-confidence grader-aware reasoning blocks.")
    parser.add_argument("--reasoning-cluster-factor", type=float, default=1.0,
                        help="DRAW v2 multiplicative cluster factor in [0, 1].")
    parser.add_argument("--reasoning-tokenizer", type=str, default=None,
                        help="Local Qwen3.5 tokenizer path required by dynamic_cap_v2.")
    parser.add_argument("--reasoning-token-basis", choices=REASONING_TOKEN_BASES, default="auto",
                        help="DRAW v2 token counting basis (auto -> hf-content).")
    parser.add_argument("--tool-name-style-policy", choices=TOOL_NAME_STYLE_POLICIES, default="fixed",
                        help="Direct SFT tool-name style policy: fixed (default snake_lower) or diverse_v1 (40/15/15/15/15 across snake_lower, kebab_server, bare_unique, camel_server, mixed_menu).")
    parser.add_argument("--tool-name-style-weights", type=str, default=None,
                        help="Optional style weight override for diverse_v1 as JSON or 'style=weight,...'.")
    parser.add_argument("--tool-name-style-granularity", choices=TOOL_NAME_STYLE_GRANULARITIES, default="row",
                        help="Style sampling granularity for diverse_v1: row (default, distinct attempts in one phase can contrast styles) or phase.")
    parser.add_argument("--tool-name-style-seed", type=int, default=None,
                        help="Deterministic RNG seed for diverse_v1 tool-name styling (default: --seed).")
    parser.add_argument("--train_val_split_ratio", type=float, default=1.0,
                        help="Fraction of lifecycles used for training; default: all training.")
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.teacher_solver_list is not None and args.teacher_solver_args is not None:
        parser.error("Use either --teacher-solver or --teacher-solvers, not both")
    teacher_solvers = (args.teacher_solver_list if args.teacher_solver_list is not None
                       else (args.teacher_solver_args or ["deepseek41"]))
    try:
        args.teacher_solvers = _normalize_solver_specs(teacher_solvers)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        args.reasoning_loss_weight = validate_reasoning_loss_weight(args.reasoning_loss_weight)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        parse_reasoning_weight_config({
            "reasoning_weight_policy": args.reasoning_weight_policy,
            "reasoning_loss_weight": args.reasoning_loss_weight,
            "reasoning_t0": args.reasoning_t0, "reasoning_alpha": args.reasoning_alpha,
            "reasoning_final_scale": args.reasoning_final_scale,
            "reasoning_poison_scale": args.reasoning_poison_scale,
            "reasoning_cluster_factor": args.reasoning_cluster_factor,
            "reasoning_tokenizer": args.reasoning_tokenizer,
            "reasoning_token_basis": args.reasoning_token_basis,
        })
    except ValueError as exc:
        parser.error(str(exc))
    try:
        style_cfg = parse_tool_name_style_config({
            "tool_name_style_policy": args.tool_name_style_policy,
            "tool_name_style_weights": args.tool_name_style_weights,
            "tool_name_style_granularity": args.tool_name_style_granularity,
            "tool_name_style_seed": args.seed if args.tool_name_style_seed is None else args.tool_name_style_seed,
        }, default_seed=args.seed)
        if args.tool_protocol == PROTOCOL and style_cfg.enabled:
            raise ValueError("--tool-name-style-policy diverse_v1 cannot be combined with --tool-protocol hierarchical")
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main():
    args = parse_args()
    roots = args.raw_data_folder or args.task_folders or ["tasks"]
    if args.raw_data_folder and args.task_folders:
        raise ValueError("Use positional task folders or --task-root, not both")
    legacy = any((args.slime_output_train_path, args.slime_output_val_path, args.swift_sft_output_path))
    if legacy and args.eval_root is not None:
        raise ValueError("--eval-root requires folder export")
    if legacy and args.tool_protocol == MIXED_PROTOCOL:
        raise ValueError("--tool-protocol mixed requires folder export with per-phase evaluation protocols")
    if args.output_dir is not None and legacy:
        raise ValueError("--output-dir cannot be combined with legacy output-file options")
    if not legacy:
        if args.train_val_split_ratio != 1:
            raise ValueError("Folder export does not partition train/validation")
        if any((args.environment_config_path, args.source_exclusions_path, args.manifest_path)):
            raise ValueError("Folder export uses task-local frozen environments and target/manifest.json")
        destination = args.output_dir
        if destination is None:
            from src.grade.scanner import scan_task_phases
            valid = 0
            for phase in scan_task_phases(roots):
                if not phase.selected:
                    continue
                grade = _load_fresh_phase_grade(phase.folder.parent, phase.phase)
                decision = (grade or {}).get("decision") or {}
                valid += decision.get("status") == "passed" and decision.get("eval_grade_safe") is True
            destination = Path("data") / f"data_{valid}"
        export_task_folders(roots, destination, student_solvers=args.student_solvers,
                            teacher_solvers=args.teacher_solvers, teacher_policy=args.teacher_policy,
                            hierarchical_teacher_solver=args.hierarchical_teacher_solver,
                            tool_protocol=args.tool_protocol, ecosystem=args.ecosystem, eval_root=args.eval_root,
                            rl_tool_protocol=args.rl_tool_protocol,
                            sft_selection_policy=args.sft_selection_policy,
                            reasoning_loss_weight=args.reasoning_loss_weight,
                            reasoning_weight_policy=args.reasoning_weight_policy,
                            reasoning_t0=args.reasoning_t0, reasoning_alpha=args.reasoning_alpha,
                            reasoning_final_scale=args.reasoning_final_scale,
                            reasoning_poison_scale=args.reasoning_poison_scale,
                            reasoning_cluster_factor=args.reasoning_cluster_factor,
                            reasoning_tokenizer=args.reasoning_tokenizer,
                            reasoning_token_basis=args.reasoning_token_basis,
                            tool_name_style_policy=args.tool_name_style_policy,
                            tool_name_style_weights=args.tool_name_style_weights,
                            tool_name_style_granularity=args.tool_name_style_granularity,
                            tool_name_style_seed=args.tool_name_style_seed,
                            seed=args.seed, workers=args.workers)
        return
    args.raw_data_folder = roots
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
    if args.slime_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {"shuffle": args.shuffle, "seed": args.seed}
        if args.rl_tool_protocol == MIXED_PROTOCOL:
            raise ValueError("--rl-tool-protocol mixed requires folder export with per-phase evaluation protocols")
        slime_kwargs.update(tool_protocol=args.rl_tool_protocol, ecosystem=args.ecosystem)
        logs["slime"] = slime_kwargs["log"] = ExportLog.from_source_exclusions(args.source_exclusions_path)
        train_rows = convert_to_slime_data(train, None, **slime_kwargs)
        outputs.append(("slime", "train", args.slime_output_train_path, train_rows))
        print_stats(args.slime_output_train_path, train, train_rows)
        if args.slime_output_val_path:
            val_rows = convert_to_slime_data(val, None, **slime_kwargs)
            outputs.append(("slime", "val", args.slime_output_val_path, val_rows))
            print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        sft_log = logs["sft"] = ExportLog()
        sft_options = {"reasoning_loss_weight": args.reasoning_loss_weight, "tool_protocol": args.tool_protocol,
                       "reasoning_weight_policy": args.reasoning_weight_policy,
                       "reasoning_t0": args.reasoning_t0, "reasoning_alpha": args.reasoning_alpha,
                       "reasoning_final_scale": args.reasoning_final_scale,
                       "reasoning_poison_scale": args.reasoning_poison_scale,
                       "reasoning_cluster_factor": args.reasoning_cluster_factor,
                       "reasoning_tokenizer": args.reasoning_tokenizer,
                       "reasoning_token_basis": args.reasoning_token_basis,
                       "tool_name_style_policy": args.tool_name_style_policy,
                       "tool_name_style_weights": args.tool_name_style_weights,
                       "tool_name_style_granularity": args.tool_name_style_granularity,
                       "tool_name_style_seed": args.seed if args.tool_name_style_seed is None else args.tool_name_style_seed,
                       "ecosystem": args.ecosystem, "sft_selection_policy": args.sft_selection_policy}
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed, sft_options=sft_options, log=sft_log,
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
        write_manifest(
            manifest_path, samples, outputs, logs, reasoning_loss_weight=args.reasoning_loss_weight,
            reasoning_weight_policy=args.reasoning_weight_policy,
            reasoning_tokenizer=args.reasoning_tokenizer,
            reasoning_token_basis=args.reasoning_token_basis,
            reasoning_weight_config={"t0": args.reasoning_t0, "alpha": args.reasoning_alpha,
                                     "final_scale": args.reasoning_final_scale,
                                     "poison_scale": args.reasoning_poison_scale,
                                     "cluster_factor": args.reasoning_cluster_factor},
            tool_name_style_policy=args.tool_name_style_policy,
            tool_name_style_weights=(
                parse_tool_name_style_config({
                    "tool_name_style_policy": args.tool_name_style_policy,
                    "tool_name_style_weights": args.tool_name_style_weights,
                    "tool_name_style_granularity": args.tool_name_style_granularity,
                    "tool_name_style_seed": args.seed if args.tool_name_style_seed is None else args.tool_name_style_seed,
                }, default_seed=args.seed).effective_weights()
                if args.tool_name_style_policy != "fixed" else None
            ),
            tool_name_style_granularity=args.tool_name_style_granularity,
            tool_name_style_seed=args.seed if args.tool_name_style_seed is None else args.tool_name_style_seed,
        )


if __name__ == "__main__":
    main()
