"""Persist pass@k rollouts, judgments, solver metrics, and RL/SFT routing in tasks/<name>/<phase>/eval/."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import math
from pathlib import Path
import re

from .storage import archive, now, read, write
from ..evaluation.metrics import pass_at_k
from src.data.task_bundle import LIFECYCLE
from src.grade.scanner import phase_input_sha256
from src.tools.tool_schema import LEGACY_SCHEMA_EXPORTER_VERSION, validate_schema_exporter_version
from src.utils.data_root import resolve_data_path
from src.utils.hashing import sha256_json, sha256_text

_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9_.-]+$")
_FINGERPRINT_KEYS = ("prompt_sha256", "initial_state_sha256", "grade_fcn_sha256", "env_sha256",
                     "schema_exporter_version", "tool_protocol", "tool_catalog_sha256")
_ROLLOUT_FINGERPRINT_KEYS = tuple(k for k in _FINGERPRINT_KEYS if k != "grade_fcn_sha256")

_SUMMARY_SOLVER_KEYS = (
    "solver", "model", "judge_id", "n_samples", "complete",
    "complete_attempts", "valid_judgments", "successes",
    "success_rate", "pass_at_k", "mean_grade_reward",
    "min_grade_reward", "max_grade_reward", "reward_std",
    "clean_passing_samples", "grade_fcn_sha256", "updated_at",
)


def _matching_fingerprints(saved: dict, current: dict, keys=_FINGERPRINT_KEYS) -> bool:
    return all(
        saved.get(key, LEGACY_SCHEMA_EXPORTER_VERSION) == current.get(key, LEGACY_SCHEMA_EXPORTER_VERSION)
        if key == "schema_exporter_version" else saved.get(key) == current.get(key)
        for key in keys
    )


def _safe_name(value: str, label: str) -> str:
    if not isinstance(value, str) or not value or value in {".", ".."} or not _SAFE_COMPONENT.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _read_if_exists(path: Path) -> dict | None:
    return read(path) if path.exists() else None


def phase_grade_allows_eval(
    phase_dir: Path, *, require_grade: bool = False, ignore_grade: bool = False,
) -> tuple[bool, str]:
    """Check tasks/<name>/<phase>/grade.json so evaluation skips excluded low-quality phases."""
    if require_grade and ignore_grade:
        raise ValueError("require_grade and ignore_grade cannot both be enabled")
    if ignore_grade:
        return True, "ignored"
    grade_file = Path(phase_dir) / "grade.json"
    if not grade_file.is_file():
        return (False, "missing_grade") if require_grade else (True, "ungraded")
    try:
        grade = json.loads(grade_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "corrupt_grade"
    if not isinstance(grade, dict) or not isinstance(grade.get("decision", {}), dict):
        return False, "corrupt_grade"
    current_input = phase_input_sha256(phase_dir)
    if current_input is None:
        return False, 'invalid_grade_inputs'
    if (require_grade or grade.get("input_sha256")) and grade.get("input_sha256") != current_input:
        return (False, "stale_grade") if require_grade else (True, "stale_grade")
    if require_grade:
        # Strict admission authenticates both the evidence packet and the executable grader;
        # legacy hashless decisions remain usable only as default-mode exclusion hints.
        try:
            current_source = sha256((Path(phase_dir) / "reward.py").read_bytes()).hexdigest()
        except OSError:
            return False, "invalid_grade_inputs"
        if grade.get("grade_fcn_sha256") != current_source:
            return False, "stale_grade"
    decision = grade.get("decision") or {}
    status = decision.get("status")
    safe = (decision.get("eval_grade_safe") is True if require_grade
            else decision.get("eval_grade_safe", True) is not False)
    if status == "passed" and safe:
        return True, "passed"
    if status == "prechecked" and not require_grade:
        return True, "prechecked"
    return False, f"grade_{status or 'excluded'}"


def index_task_bundles(task_roots: list[str | Path] | None) -> dict[str, Path]:
    """Map lifecycle_id -> canonical resolved task bundle directory across up to three container levels."""
    candidates: dict[str, list[Path]] = {}
    if not task_roots:
        return {}

    def bundle_rank(folder: Path) -> tuple:
        synth = any(part.endswith("_grade_inputs") for part in folder.parts)
        valid_bindings = False
        try:
            b = (json.loads((folder / LIFECYCLE).read_text(encoding="utf-8")).get("environment_bindings") or {})
            valid_bindings = bool(b) and all(
                isinstance(v, dict) and isinstance(v.get("sha256"), str) and len(v["sha256"]) == 64
                and (folder / v.get("path", "")).is_file()
                for v in b.values()
            )
        except (OSError, ValueError):
            pass
        reward_count = sum(1 for p in folder.glob("phase_*/reward.py") if p.is_file())
        const_size = sum(p.stat().st_size for p in folder.glob("phase_*/construction.json") if p.is_file())
        return (int(synth), -int(valid_bindings), -reward_count, -const_size, str(folder))

    def visit(folder: Path, depth: int) -> None:
        if not folder.is_dir():
            return
        lifecycle_file = folder / LIFECYCLE
        if lifecycle_file.is_file():
            try:
                header = json.loads(lifecycle_file.read_text(encoding="utf-8"))
                lid = header.get("id")
                turns = [t for s in (header.get("scenarios") or []) if isinstance(s, dict) for t in (s.get("turns") or [])]
                if isinstance(lid, str) and lid and turns:
                    candidates.setdefault(lid, []).append(folder.resolve())
            except (OSError, ValueError):
                pass
            return
        if depth <= 0:
            return
        for child in sorted(folder.iterdir(), key=lambda item: item.name):
            if not child.name.startswith((".", "_")) and child.is_dir():
                visit(child, depth - 1)

    for raw in task_roots:
        if not raw:
            continue
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute() and not candidate.exists():
            try:
                candidate = Path(resolve_data_path(str(raw)))
            except FileNotFoundError:
                continue
        if candidate.is_file() and candidate.name in {LIFECYCLE, "task.json"}:
            candidate = candidate.parent
            if (candidate.parent / LIFECYCLE).is_file():
                candidate = candidate.parent
        visit(candidate, 3)
    return {lid: min(paths, key=bundle_rank) for lid, paths in candidates.items()}


def _resolve_phase_folder_name(bundle_dir: Path, *, turn_index: int | None = None,
                               scenario_index: int = 0, phase_id: str | None = None,
                               explicit_phase: str | None = None) -> str | None:
    def committed_folder(name):
        if not isinstance(name, str) or not re.fullmatch(r"phase_\d+", name):
            return None
        folder = bundle_dir / name
        if folder.resolve() == bundle_dir.resolve() / name and folder.is_dir():
            return folder
        return None

    if committed_folder(explicit_phase) is not None:
        return explicit_phase
    try:
        scenarios = json.loads((bundle_dir / LIFECYCLE).read_text(encoding="utf-8")).get("scenarios") or []
    except (OSError, ValueError):
        return None
    if turn_index is not None and 0 <= scenario_index < len(scenarios):
        turns = scenarios[scenario_index].get("turns") or []
        if 0 <= turn_index < len(turns) and committed_folder(turns[turn_index]) is not None:
            return turns[turn_index]
    if phase_id:
        for scenario in scenarios:
            for turn_name in scenario.get("turns") or []:
                folder = committed_folder(turn_name)
                if folder is None:
                    continue
                task_file = folder / "task.json"
                if not task_file.is_file():
                    continue
                try:
                    covered = ((json.loads(task_file.read_text(encoding="utf-8")).get("best_task") or {}).get("covered") or [])
                except (OSError, ValueError):
                    continue
                if phase_id in covered:
                    return turn_name
    return None


def _binding_from_bundle(bundle_dir: Path, *, fallback_lid: str | None = None, **phase_kwargs) -> dict | None:
    if not (bundle_dir / LIFECYCLE).is_file():
        return None
    header = json.loads((bundle_dir / LIFECYCLE).read_text(encoding="utf-8"))
    lid = header.get("id") or fallback_lid
    phase = _resolve_phase_folder_name(bundle_dir, **phase_kwargs)
    if isinstance(lid, str) and lid and phase:
        return {"task_dir": str(bundle_dir.resolve()), "lifecycle_id": str(lid), "phase": _safe_name(phase, "phase")}
    return None


def resolve_task_binding(
    task: dict, private: dict | None = None, *, task_index: dict[str, Path] | None = None,
) -> dict | None:
    """Resolve a task record to its on-disk tasks/<name> bundle and committed phase folder."""
    existing = task.get("task_binding")
    if isinstance(existing, dict) and existing.get("task_dir") and existing.get("phase"):
        bundle_dir = Path(existing["task_dir"])
        if (bundle_dir / LIFECYCLE).is_file():
            return {"task_dir": str(bundle_dir.resolve()), "lifecycle_id": str(existing["lifecycle_id"]),
                    "phase": _safe_name(str(existing["phase"]), "phase")}

    source = task.get("source") or {}
    meta = (private or {}).get("training_metadata") or {}
    for key in ("task_dir", "checkpoint"):
        if not (raw_loc := source.get(key)):
            continue
        loc, explicit_phase = Path(raw_loc), source.get("phase")
        if loc.is_file() and loc.name in {LIFECYCLE, "task.json"}:
            loc = loc.parent
        if (loc.parent / LIFECYCLE).is_file() and re.fullmatch(r"phase_\d+", loc.name):
            explicit_phase = explicit_phase or loc.name
            loc = loc.parent
        if bound := _binding_from_bundle(
            loc, turn_index=source.get("turn"), scenario_index=int(source.get("scenario") or 0),
            phase_id=meta.get("phase_id"), explicit_phase=explicit_phase,
        ):
            return bound

    lid = meta.get("lifecycle_id") or source.get("lifecycle_id")
    phase_id = meta.get("phase_id") or source.get("phase_id")
    if isinstance(dataset_id := source.get("dataset_id"), str) and ":" in dataset_id:
        parsed_lid, _, parsed_pid = dataset_id.partition(":")
        lid, phase_id = lid or parsed_lid, phase_id or parsed_pid

    bundle_dir: Path | None = None
    if isinstance(task_path := meta.get("task_path"), str) and task_path.strip():
        try:
            candidate = Path(resolve_data_path(task_path))
            if (candidate / LIFECYCLE).is_file():
                bundle_dir = candidate.resolve()
        except FileNotFoundError:
            pass
    if bundle_dir is None and isinstance(lid, str) and lid and task_index:
        bundle_dir = task_index.get(lid)
    if bundle_dir is not None:
        return _binding_from_bundle(
            bundle_dir, fallback_lid=str(lid) if lid else None,
            phase_id=str(phase_id) if phase_id else None, explicit_phase=meta.get("phase"),
        )
    return None


def phase_eval_dir(binding: dict, output_dir: str | Path | None = None) -> Path:
    """Resolve phase evidence inside the source bundle or the configured output root."""
    if output_dir is None:
        root = task_dir = Path(binding["task_dir"]).resolve()
    else:
        root = Path(output_dir).resolve()
        task_dir = root / "tasks" / _safe_name(binding["lifecycle_id"], "lifecycle_id")
    directory = "eval_hierarchical" if binding.get("tool_protocol") == "hierarchical" else "eval"
    target = (task_dir / _safe_name(binding["phase"], "phase") / directory).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"Escaping phase eval directory: {target}")
    return target


def task_fingerprints(task: dict, private: dict | None = None) -> dict:
    private = private or {}
    code = (private.get("training_metadata") or {}).get("grade_fcn") or private.get("grade_fcn")
    if not code and task.get("task_binding"):
        reward_file = Path(task["task_binding"]["task_dir"]) / task["task_binding"]["phase"] / "reward.py"
        if reward_file.is_file():
            code = reward_file.read_bytes().decode("utf-8")
    version = validate_schema_exporter_version(task.get("schema_exporter_version", LEGACY_SCHEMA_EXPORTER_VERSION))
    return {
        # Unmarked/v1 tasks keep the exact historical fingerprint dictionary.
        **({"schema_exporter_version": version} if version != LEGACY_SCHEMA_EXPORTER_VERSION else {}),
        **({"tool_protocol": task["tool_protocol"], "tool_catalog_sha256": sha256_json(task["business_tools"])}
           if task.get("tool_protocol") == "hierarchical" else {}),
        "prompt_sha256": sha256_json(task.get("messages") or []),
        "initial_state_sha256": sha256_json(task.get("initial_state") or {}),
        "grade_fcn_sha256": sha256_text(code) if isinstance(code, str) and code else None,
        "env_sha256": {
            env: str(info["sha256"]).lower()
            for env, info in sorted((task.get("registry") or {}).items())
            if isinstance(info, dict) and info.get("sha256")
        },
    }


@contextmanager
def _phase_lock(eval_dir: Path):
    eval_dir.mkdir(parents=True, exist_ok=True)
    with (eval_dir / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _sync_record(dest: Path, record: dict) -> Path:
    if dest.exists():
        if read(dest) == record:
            return dest
        archive(dest)
    write(dest, record)
    return dest


def _rollout_config_sha256(model: dict, runtime: dict) -> str:
    return sha256_json({
        'solver': {k: v for k, v in model.items() if k not in {'n_samples', 'concurrency'}},
        'runtime': {k: v for k, v in runtime.items() if k != 'profile_overrides'},
    })


def _bound_attempt(task: dict, attempt: dict, model: dict, runtime: dict, private: dict | None) -> dict:
    return {**attempt, 'task_fingerprints': task_fingerprints(task, private),
            'rollout_config_sha256': _rollout_config_sha256(model, runtime)}


def load_bound_attempt(
    task: dict, model: dict, sample_index: int, *, runtime: dict, private: dict | None = None,
    output_dir: str | Path | None = None,
) -> dict | None:
    """Reuse only evidence carrying its own matching task and rollout configuration identity."""
    binding = task.get('task_binding')
    if not binding:
        return None
    attempt_file = (phase_eval_dir(binding, output_dir) / 'attempts'
                    / f"{_safe_name(model['name'], 'solver')}__{sample_index:03d}.json")
    try:
        saved = read(attempt_file)
        if not isinstance(saved, dict) or not isinstance(saved.get('task_fingerprints'), dict):
            return None
        fps = task_fingerprints(task, private)
        saved_fps = saved['task_fingerprints']
        if (saved.get('status') != 'complete' or not saved.get('session_id')
                or saved.get('solver') != model['name'] or saved.get('sample_index') != sample_index
                or saved.get('requested_model') != model['model']
                or saved.get('rollout_config_sha256') != _rollout_config_sha256(model, runtime)
                or not _matching_fingerprints(saved_fps, fps, _ROLLOUT_FINGERPRINT_KEYS)):
            return None
        return {**saved, 'task_id': task['id']}
    except (OSError, ValueError, KeyError):
        return None


def _sync_bound_attempt(eval_dir: Path, dest: Path, record: dict, solver: str) -> Path:
    """Invalidate derived evidence under an already-held phase lock."""
    saved = _read_if_exists(dest)
    # Rebinding the run-local task id alone is not a new rollout. Any other
    # evidence change (including an offline reparse in the same session) is.
    if not saved or {k: v for k, v in saved.items() if k != 'task_id'} != {
            k: v for k, v in record.items() if k != 'task_id'}:
        archive(eval_dir / 'summary.json')
        archive(eval_dir / 'solvers' / f'{solver}.json')
        for judgment in (eval_dir / 'judgments').glob(f'*/{dest.name}'):
            archive(judgment)
    return _sync_record(dest, record)


def sync_attempt_to_task(task: dict, attempt: dict, *, model: dict, runtime: dict,
                         private: dict | None = None, output_dir: str | Path | None = None) -> Path | None:
    """Persist a rollout and invalidate metrics that described a different sample."""
    binding = task.get('task_binding')
    if (not binding or attempt.get('status') != 'complete' or not attempt.get('session_id')
            or attempt.get('solver') != model['name']
            or attempt.get('requested_model') != model['model']):
        return None
    eval_dir = phase_eval_dir(binding, output_dir)
    solver = _safe_name(str(attempt['solver']), 'solver')
    dest = eval_dir / 'attempts' / f"{solver}__{int(attempt['sample_index']):03d}.json"
    record = _bound_attempt(task, attempt, model, runtime, private)
    with _phase_lock(eval_dir):
        return _sync_bound_attempt(eval_dir, dest, record, solver)


def sync_judgment_to_task(task: dict, judgment: dict, judge_id: str, *,
                          output_dir: str | Path | None = None) -> Path | None:
    """Persist only a judgment of the currently bound attempt, including rejudgments."""
    binding = task.get('task_binding')
    if not binding or judgment.get('status') != 'complete':
        return None
    eval_dir = phase_eval_dir(binding, output_dir)
    solver = _safe_name(str(judgment['solver']), 'solver')
    stem = f"{solver}__{int(judgment['sample_index']):03d}.json"
    dest = eval_dir / 'judgments' / _safe_name(str(judge_id), 'judge_id') / stem
    with _phase_lock(eval_dir):
        attempt = _read_if_exists(eval_dir / 'attempts' / stem)
        if (not attempt or attempt.get('status') != 'complete' or not attempt.get('session_id')
                or judgment.get('attempt_session_id') != attempt['session_id']
                or not _matching_fingerprints(attempt.get('task_fingerprints') or {},
                                              task_fingerprints(task), _ROLLOUT_FINGERPRINT_KEYS)):
            return None
        saved = _read_if_exists(dest)
        if saved != judgment:
            archive(eval_dir / 'summary.json')
            archive(eval_dir / 'solvers' / f'{solver}.json')
        return _sync_record(dest, judgment)


def _current_judgment(judgment: dict | None, attempt: dict | None, *, require_report: bool = False) -> bool:
    """Accept only this slot's session-bound, well-formed completed judgment."""
    if not isinstance(judgment, dict) or not isinstance(attempt, dict):
        return False
    verdict = judgment.get('verdict')
    report = judgment.get('grade_report')
    return bool(
        attempt.get('session_id') and judgment.get('attempt_session_id') == attempt['session_id']
        and judgment.get('solver') == attempt.get('solver')
        and judgment.get('sample_index') == attempt.get('sample_index')
        and judgment.get('status') == 'complete' and isinstance(verdict, dict)
        and type(verdict.get('success')) is bool and not verdict.get('task_issues')
        and (not require_report or (isinstance(report, dict) and not report.get('error')))
    )


def _is_clean_rollout_for_sft(attempt: dict) -> bool:
    steps = attempt.get("steps") or []
    return bool(
        attempt.get("status") == "complete"
        and attempt.get("termination_reason") == "assistant_final"
        and str(attempt.get("final_reply") or "").strip()
        and steps
        and not any(step.get("malformed") or step.get("execution_skipped") for step in steps)
    )


def classify_phase_routing(
    solvers_map: dict[str, dict],
    *,
    student_solver: str | None = None,
    teacher_solver: str | None = None,
    rl_min_reward: float = 0.0,
    rl_max_reward: float = 1.0,
) -> dict:
    """Classify a phase for RL vs SFT from per-solver evaluation statistics."""
    complete_solvers = {k: v for k, v in solvers_map.items() if isinstance(v, dict) and v.get("complete")}
    if (not complete_solvers
            or (student_solver is not None and student_solver not in complete_solvers)
            or (teacher_solver is not None and teacher_solver not in complete_solvers)):
        return {"status": "incomplete", "rl_eligible": False, "sft_eligible": False,
                "bucket": "pending_eval", "student_solver": student_solver, "teacher_solver": teacher_solver}

    def solver_score(item: dict) -> float:
        for key in ("mean_grade_reward", "success_rate"):
            if isinstance(val := item.get(key), (int, float)):
                return float(val)
        return -1.0

    ordered = sorted(complete_solvers.items(), key=lambda pair: (solver_score(pair[1]), pair[0]))
    chosen_student = student_solver if student_solver in complete_solvers else ordered[0][0]
    chosen_teacher = teacher_solver if teacher_solver in complete_solvers else ordered[-1][0]
    s_info, t_info = complete_solvers[chosen_student], complete_solvers[chosen_teacher]
    s_reward = s_info.get("mean_grade_reward")
    if s_reward is None:
        s_reward = s_info.get("success_rate")
    s_sr = s_info.get("success_rate")
    s_std = float(s_info.get("reward_std") or 0.0)
    clean_sft_sources = {k: v["clean_passing_samples"] for k, v in sorted(complete_solvers.items())
                         if v.get("clean_passing_samples")}
    rl_eligible = isinstance(s_reward, (int, float)) and rl_min_reward < float(s_reward) < rl_max_reward
    rl_binary_variance = isinstance(s_sr, (int, float)) and 0.0 < float(s_sr) < 1.0
    sft_eligible = bool(clean_sft_sources)

    if isinstance(s_reward, (int, float)) and float(s_reward) >= rl_max_reward:
        bucket = "easy_saturated"
    elif (s_sr == 0.0 or s_reward == 0.0) and clean_sft_sources.get(chosen_teacher):
        bucket = "hard_teacher_solved"
    elif rl_eligible:
        bucket = "rl_sweet_spot" if rl_binary_variance else "rl_partial_reward_only"
    elif not sft_eligible:
        bucket = "unsolved_by_all"
    else:
        bucket = "sft_clean_demo"

    return {
        "status": "complete",
        "student_solver": chosen_student,
        "teacher_solver": chosen_teacher,
        "student_mean_reward": s_reward,
        "student_success_rate": s_sr,
        "student_reward_std": round(s_std, 6),
        "teacher_mean_reward": t_info.get("mean_grade_reward"),
        "teacher_success_rate": t_info.get("success_rate"),
        "rl_eligible": rl_eligible,
        "rl_binary_variance": rl_binary_variance,
        "rl_reward_variance": s_std > 0.0,
        "sft_eligible": sft_eligible,
        "sft_clean_samples_by_solver": clean_sft_sources,
        "bucket": bucket,
    }


def rebuild_phase_eval_summary(
    phase_dir: Path,
    *,
    lifecycle_id: str | None = None,
    fingerprints: dict | None = None,
    student_solver: str | None = None,
    teacher_solver: str | None = None,
    rl_min_reward: float = 0.0,
    rl_max_reward: float = 1.0,
) -> dict:
    """Aggregate tasks/<name>/<phase>/eval/solvers/*.json into <phase>/eval/summary.json."""
    with _phase_lock(Path(phase_dir).resolve() / 'eval'):
        return _rebuild_phase_eval_summary(
            phase_dir, lifecycle_id=lifecycle_id, fingerprints=fingerprints,
            student_solver=student_solver, teacher_solver=teacher_solver,
            rl_min_reward=rl_min_reward, rl_max_reward=rl_max_reward,
        )


def _rebuild_phase_eval_summary(phase_dir, *, lifecycle_id, fingerprints, student_solver,
                                teacher_solver, rl_min_reward, rl_max_reward, eval_dir=None):
    phase_dir = Path(phase_dir).resolve()
    eval_dir = eval_dir or phase_dir / "eval"
    solvers_dir = eval_dir / "solvers"
    solvers_map = {}
    if solvers_dir.is_dir():
        for solver_file in sorted(solvers_dir.glob("*.json")):
            try:
                info = read(solver_file)
                if isinstance(info, dict):
                    solvers_map[solver_file.stem] = info
            except (OSError, ValueError):
                continue

    if lifecycle_id is None and (phase_dir.parent / LIFECYCLE).is_file():
        lifecycle_id = json.loads((phase_dir.parent / LIFECYCLE).read_text(encoding="utf-8")).get("id")
    if fingerprints is None and solvers_map:
        first = next(iter(solvers_map.values()))
        fingerprints = {k: first[k] for k in _FINGERPRINT_KEYS if k in first}
    solvers_map = {
        name: info for name, info in solvers_map.items()
        if _matching_fingerprints(info, fingerprints or {})
    }

    summary = {
        "version": 2,
        "lifecycle_id": lifecycle_id,
        "phase": phase_dir.name,
        "updated_at": now(),
        "fingerprints": fingerprints or {},
        "solvers": {name: {k: info.get(k) for k in _SUMMARY_SOLVER_KEYS} for name, info in solvers_map.items()},
        "routing": classify_phase_routing(
            solvers_map, student_solver=student_solver, teacher_solver=teacher_solver,
            rl_min_reward=rl_min_reward, rl_max_reward=rl_max_reward,
        ),
    }
    write(eval_dir / "summary.json", summary)
    return summary


def sync_run_to_task_dirs(
    records_dir: Path,
    manifest: dict,
    tasks: list[dict],
    *,
    output_dir: Path | None = None,
    judge_ids: dict[str, str] | None = None,
    task_roots: list[str | Path] | None = None,
    student_solver: str | None = None,
    teacher_solver: str | None = None,
    rl_min_reward: float = 0.0,
    rl_max_reward: float = 1.0,
) -> dict:
    """Bind all completed attempts, judgments, and pass@k metrics into tasks/<name>/<phase>/eval/."""
    records_dir = Path(records_dir).resolve()
    output_dir = Path(output_dir or records_dir).resolve()
    private_all = _read_if_exists(records_dir / "private.json") or {}
    cfg = manifest["config"]
    curation_cfg = cfg.get("curation") or {}
    student_solver = student_solver or curation_cfg.get("student_solver")
    teacher_solver = teacher_solver or curation_cfg.get("teacher_solver")
    rl_min_reward = float(curation_cfg.get("rl_min_reward", rl_min_reward))
    rl_max_reward = float(curation_cfg.get("rl_max_reward", rl_max_reward))

    roots = list(task_roots or cfg.get("task_roots") or [])
    task_index = index_task_bundles(roots) if roots else {}
    modes = cfg.get("judge_modes", ["llm"])
    judge_ids = judge_ids or {mode: ("grade" if mode == "grade" else "primary") for mode in modes}
    primary_mode = "grade" if "grade" in judge_ids else next(iter(judge_ids))
    primary_jid = judge_ids[primary_mode]
    pass_ks = cfg.get("metrics", {}).get("pass_k", [1, 4, 8])

    touched_task_dirs: set[Path] = set()
    bucket_counts: Counter = Counter()
    bound_phases = unbound_tasks = rl_eligible_count = sft_eligible_count = 0

    for task in tasks:
        hidden = private_all.get(task["id"], {})
        binding = resolve_task_binding(task, hidden, task_index=task_index)
        if binding is None:
            unbound_tasks += 1
            continue
        if task.get("tool_protocol") == "hierarchical":
            binding = {**binding, "tool_protocol": task["tool_protocol"]}
        task_with_binding = {**task, "task_binding": binding}
        p_eval_dir = phase_eval_dir(binding, cfg.get("output_dir"))
        fps = task_fingerprints(task_with_binding, hidden)

        with _phase_lock(p_eval_dir):
            archive(p_eval_dir / 'summary.json')
            for model in cfg.get("solvers", []):
                solver_name = model["name"]
                solver_path = p_eval_dir / 'solvers' / f"{_safe_name(solver_name, 'solver')}.json"
                archive(solver_path)
                n_planned = int(model["n_samples"])
                sample_rows, rewards, clean_passing = [], [], []
                complete_attempts = valid_judgments = successes = 0

                for sample_idx in range(n_planned):
                    stem = f'{task["id"]}__{solver_name}__{sample_idx:03d}'
                    local_stem = f'{solver_name}__{sample_idx:03d}.json'
                    attempt = _read_if_exists(records_dir / "attempts" / f"{stem}.json")
                    if not isinstance(attempt, dict):
                        attempt = None
                    attempt_ok = bool(
                        attempt and attempt.get("status") == "complete" and attempt.get('session_id')
                        and attempt.get('solver') == solver_name
                        and attempt.get('sample_index') == sample_idx
                        and attempt.get('requested_model') == model['model']
                        and (not attempt.get('task_fingerprints')
                             or _matching_fingerprints(attempt['task_fingerprints'], fps, _ROLLOUT_FINGERPRINT_KEYS))
                        and (not attempt.get('rollout_config_sha256')
                             or attempt['rollout_config_sha256'] == _rollout_config_sha256(model, cfg.get('runtime', {})))
                    )
                    if attempt_ok:
                        complete_attempts += 1
                        _sync_bound_attempt(
                            p_eval_dir, p_eval_dir / 'attempts' / local_stem,
                            _bound_attempt(task_with_binding, attempt, model, cfg.get('runtime', {}), hidden),
                            solver_name,
                        )

                    judgments = {}
                    for jid in set(judge_ids.values()):
                        j_rec = _read_if_exists(records_dir / "judgments" / jid / f"{stem}.json")
                        if isinstance(j_rec, dict):
                            judgments[jid] = j_rec
                            if (attempt_ok and j_rec.get('status') == 'complete'
                                    and j_rec.get("attempt_session_id") == attempt['session_id']):
                                _sync_record(p_eval_dir / 'judgments' / _safe_name(jid, 'judge_id') / local_stem, j_rec)

                    j_primary = judgments.get(primary_jid)
                    j_grade = judgments.get(judge_ids.get('grade'))
                    sample_entry = {
                        "sample_index": sample_idx,
                        "session_id": attempt.get('session_id') if attempt else None,
                        "status": attempt.get("status") if attempt else "pending",
                        "termination_reason": attempt.get("termination_reason") if attempt else None,
                        "num_tool_calls": attempt.get("num_tool_calls", 0) if attempt else 0,
                        "num_rejected_calls": attempt.get("num_rejected_calls", 0) if attempt else 0,
                        "success": None, "grade_reward": None, "clean_for_sft": False,
                    }
                    if attempt_ok and _current_judgment(j_grade, attempt, require_report=True):
                        if (type(r_val := (j_grade.get("grade_report") or {}).get("reward")) in (int, float)
                                and math.isfinite(r_val)):
                            rewards.append(float(r_val))
                            sample_entry["grade_reward"] = float(r_val)

                    if attempt_ok and _current_judgment(j_primary, attempt, require_report=primary_mode == "grade"):
                        valid_judgments += 1
                        is_ok = j_primary['verdict']['success']
                        successes += int(is_ok)
                        sample_entry["success"] = is_ok
                        if is_ok and _is_clean_rollout_for_sft(attempt):
                            clean_passing.append(sample_idx)
                            sample_entry["clean_for_sft"] = True

                    sample_rows.append(sample_entry)

                is_complete = valid_judgments == n_planned
                mean_reward = (sum(rewards) / n_planned) if len(rewards) == n_planned else None
                reward_std = math.sqrt(sum((x - mean_reward) ** 2 for x in rewards) / n_planned) if mean_reward is not None else None
                write(solver_path, {
                    "solver": solver_name, "model": model["model"], "judge_mode": primary_mode,
                    "judge_id": primary_jid, "run_dir": str(output_dir), "updated_at": now(),
                    **fps, "n_samples": n_planned, "complete": is_complete,
                    "complete_attempts": complete_attempts, "valid_judgments": valid_judgments,
                    "successes": successes, "success_rate": (successes / n_planned) if is_complete else None,
                    "pass_at_k": {str(k): pass_at_k(n_planned, successes, k) for k in pass_ks if 1 <= k <= n_planned} if is_complete else {},
                    "mean_grade_reward": mean_reward,
                    "min_grade_reward": min(rewards) if len(rewards) == n_planned else None,
                    "max_grade_reward": max(rewards) if len(rewards) == n_planned else None,
                    "reward_std": round(reward_std, 6) if reward_std is not None else None,
                    "clean_passing_samples": clean_passing, "samples": sample_rows,
                })

            routing = _rebuild_phase_eval_summary(
                p_eval_dir.parent, eval_dir=p_eval_dir, lifecycle_id=binding["lifecycle_id"], fingerprints=fps,
                student_solver=student_solver, teacher_solver=teacher_solver,
                rl_min_reward=rl_min_reward, rl_max_reward=rl_max_reward,
            ).get("routing") or {}
        bucket_counts[str(routing.get("bucket") or "pending_eval")] += 1
        rl_eligible_count += int(bool(routing.get("rl_eligible")))
        sft_eligible_count += int(bool(routing.get("sft_eligible")))
        touched_task_dirs.add(Path(binding["task_dir"]))
        bound_phases += 1

    return {
        "updated_at": now(), "bound_task_dirs": len(touched_task_dirs), "bound_phases": bound_phases,
        "unbound_tasks": unbound_tasks, "bucket_counts": dict(bucket_counts),
        "rl_eligible_count": rl_eligible_count, "sft_eligible_count": sft_eligible_count,
    }
