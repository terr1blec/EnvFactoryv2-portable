"""Persist one lifecycle as a self-contained task folder; layout in src/gen/query_gen/README.md."""
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path

from src.utils.provenance import run_id, utc_now
from src.utils.run_metadata import RUN, atomic_write as _write

PLAN = "plan.json"
LIFECYCLE = "lifecycle.json"
STATUS = "status.json"
DRAFT_REWARD = "reward_draft.py"
_EXCEPTION_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Blocked|Exhausted|Cancelled))\b:?\s*(.*)$")


def save_environment_snapshots(folder: Path, tool_manager, names) -> dict:
    """Freeze the source actually loaded by this batch, never reread shared envs/."""
    folder = Path(folder)
    bindings, pending = {}, []
    for env in sorted(set(names)):
        if not isinstance(env, str) or not env or "/" in env or "\\" in env or env in {".", ".."}:
            raise ValueError(f"Invalid environment snapshot name: {env!r}")
        if env not in tool_manager._servers:
            raise ValueError(f"Environment {env} was not loaded; cannot freeze its source.")
        info = tool_manager._servers[env]
        source = info["source_code"]
        if not isinstance(source, bytes):
            raise TypeError(f"{env} loaded source must be bytes.")
        path = folder / "envs" / f"{env}.py"
        if path.is_file() and path.read_bytes() != source:
            raise ValueError(f"{env} changed within lifecycle; its snapshot is {path}.")
        if not path.is_file():
            pending.append((path, source))
        bindings[env] = {"path": f"envs/{env}.py",
                         "source_path": info.get("source_path", info["path"]),
                         "sha256": hashlib.sha256(source).hexdigest()}
    # Check all existing sources before writing any newly requested environment.
    for path, source in pending:
        _write(path, source)
    return bindings


def _error_parts(error: str | None) -> tuple[str, str]:
    """Exception type and message from a traceback or a one-line error, message cut to 500 chars."""
    lines = [line.rstrip() for line in (error or "").splitlines() if line.strip()]
    for index in range(len(lines) - 1, -1, -1):
        if match := _EXCEPTION_LINE.match(lines[index]):
            return match[1], " ".join([match[2], *lines[index + 1:]]).strip()[:500]
    return "", (lines[-1] if lines else "")[:500]


def save_status(folder: Path, *, stage: str, outcome: str, reason_code: str = "",
                error: str | None = None, phases: list | None = None) -> None:
    """status.json: stage plan|seed|query|done, outcome running|completed|partial|failed|blocked; phases=None keeps the last list.

    run_id is the run that last updated the folder; plan.json keeps the run that planned it.
    """
    path = Path(folder) / STATUS
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    error_type, error_message = _error_parts(error)
    _write(path, {
        "run_id": run_id(), "stage": stage, "outcome": outcome,
        "reason_code": reason_code, "error_type": error_type, "error_message": error_message,
        "phases": previous.get("phases", []) if phases is None else phases, "updated_at": utc_now(),
    })


def skip_code(skip_reason: str) -> str:
    """The reason category of a ladder block, from its `ladder_blocked:<code>: <evidence>` reason."""
    head, _, rest = skip_reason.partition(":")
    return rest.partition(":")[0].strip() if head == "ladder_blocked" and rest else ""


def _lifecycle_status(sample: dict) -> dict:
    """The save_status fields for a lifecycle sample."""
    phases, qualified, grade_errors = [], {}, {}
    for scenario in sample["scenarios"]:
        for turn in scenario["turns"]:
            task = turn["best_task"]
            qualified[task["covered"][0]] = task.get("grade_trustworthy") is True
            grade_errors[task["covered"][0]] = task.get("grade_error") or ""
        phases += [{"phase": phase["id"], "status": phase["status"], "skip_code": skip_code(phase.get("skip_reason", "")),
                    "qualified": qualified.get(phase["id"]), "grade_error": grade_errors.get(phase["id"], "")[:300]}
                   for phase in scenario["phases"]]
    if sample["status"] != "finalized":
        return {"stage": "query", "outcome": "running", "phases": phases}
    skipped = next((phase["skip_code"] or "ladder_blocked" for phase in phases if phase["status"] == "skipped"), "")
    done = any(phase["status"] == "done" for phase in phases)
    if sample.get("error"):
        outcome, reason = "failed", "pipeline_error"
    elif sample["outcome"] == "succeeded":
        outcome, reason = "completed", ""
    elif skipped:
        outcome, reason = ("partial" if done else "blocked"), skipped
    else:
        outcome, reason = ("partial" if done else "failed"), "incomplete"
    return {"stage": "done", "outcome": outcome, "reason_code": reason, "error": sample.get("error"), "phases": phases}


def save_plan(folder: Path, plan: dict) -> None:
    """The PlanAgent outcome, before Seed or any phase work."""
    folder = Path(folder)
    _write(folder / PLAN, {**plan, "run_id": run_id()})
    status_path = folder / STATUS
    previous = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {}
    if not previous or (previous.get("stage") == "plan" and not previous.get("phases")):
        phases = [{"phase": f"phase_{i + 1}", "status": "pending", "skip_code": "", "qualified": None, "grade_error": ""}
                  for i in range(len(plan.get("phases", [])))]
        save_status(folder, stage="plan", outcome="running", phases=phases)


def phase_name(scenario: dict, turn: dict) -> str:
    """A committed turn is stored under the plan phase its task covers."""
    phase_id = turn["best_task"]["covered"][0]
    return f"phase_{next(i for i, phase in enumerate(scenario['phases']) if phase['id'] == phase_id)}"


def save_task(sample: dict, folder: Path, tool_manager) -> Path:
    """Write the environment snapshot, each committed phase, then the lifecycle header."""
    if len(sample["scenarios"]) > 1:
        raise ValueError("A task folder holds one planned scenario.")
    folder = Path(folder)
    if sample.get("plan"):
        save_plan(folder, sample["plan"])

    needed = {*sample["envs"], *tool_manager.builtin_servers}
    for scenario in sample["scenarios"]:
        needed.update(env for phase in scenario["phases"] for env in phase["envs"])
        needed.update(scenario.get("state") or {})
    bindings = save_environment_snapshots(folder, tool_manager, needed)

    header = {key: deepcopy(value) for key, value in sample.items()
              if key not in {"plan", "environment_config_path", "task_selection"}}
    header["environment_bindings"] = bindings
    for scenario in header["scenarios"]:
        names, previous = [], None
        for turn in scenario["turns"]:
            name = phase_name(scenario, turn)
            _save_phase(folder / name, turn, task_id=sample["id"], previous=previous)
            names.append(previous := name)
        scenario["turns"] = names
    _write(folder / LIFECYCLE, header)
    save_status(folder, **_lifecycle_status(sample))
    return folder


def validate_evolution_folder(folder: Path) -> dict:
    """Require a finalized lifecycle with no active or interrupted run writer."""
    folder = Path(folder)
    lifecycle = json.loads((folder / LIFECYCLE).read_text(encoding="utf-8"))
    if lifecycle.get("status") != "finalized":
        raise ValueError("Task evolution requires a finalized lifecycle.")
    for name in (STATUS, RUN):
        path = folder / name
        if path.is_file():
            record = json.loads(path.read_text(encoding="utf-8"))
            if (record.get("outcome") in {"running", "interrupted"}
                    or record.get("generation_outcome") in {"running", "interrupted"}
                    or (name == RUN and record.get("started_at") and not record.get("finished_at"))):
                raise ValueError("Task evolution cannot update an active or interrupted run.")
    return lifecycle


# Construction keys task evolution adds to a frozen parent; generation never writes them.
EVOLUTION_KEYS = ("assessments", "assessment_review")
REVIEW_VERDICTS = ("keep", "drop")


def assessment_verdict(construction: dict) -> str:
    """A reviewer's keep/drop, else "disputed" once any trial disputed the grader, else ""."""
    if verdict := (construction.get("assessment_review") or {}).get("verdict"):
        return verdict
    trials = (trial for run in construction.get("assessments") or [] for trial in run.get("trials") or [])
    return "disputed" if any(trial.get("outcome") == "disputed" for trial in trials) else ""


def is_sibling(task: dict) -> bool:
    return ((task.get("construction") or {}).get("evolution") or {}).get("kind") == "sibling"


def sibling_problem(candidate: dict, parent: dict) -> str:
    """Why a tagged sibling does not belong to its saved parent, or ""; index uniqueness is the caller's."""
    marker = (candidate.get("construction") or {}).get("evolution") or {}
    index = candidate.get("candidate_index")
    parent_hash = ((parent.get("construction") or {}).get("input_identity") or {}).get("digest")
    if (marker.get("kind") != "sibling" or marker.get("parent_candidate_index") != parent.get("candidate_index")
            or candidate.get("covered") != parent.get("covered")):
        return "Evolution candidate does not belong to the saved parent."
    if not parent_hash or marker.get("parent_input_sha256") != parent_hash:
        return "Evolution candidate's saved parent identity is stale."
    if type(index) is not int or index < 0:
        return f"Evolution candidate index is invalid: {index!r}"
    return ""


def append_task_evolution(folder: Path, phase_name: str, *, assessments=(), review=None, candidates=()) -> dict:
    """Atomically append measurements, a review or siblings; parent and accounting remain unchanged.

    Concurrent augmentation or lifecycle writers are unsupported.
    """
    folder = Path(folder)
    if not re.fullmatch(r"phase_\d+", phase_name):
        raise ValueError(f"Invalid phase folder: {phase_name!r}")
    if review is not None and review.get("verdict") not in REVIEW_VERDICTS:
        raise ValueError(f"Review verdict must be one of {REVIEW_VERDICTS}")
    guards = [folder / name for name in (LIFECYCLE, STATUS, RUN) if (folder / name).is_file()]
    before = {path: path.read_bytes() for path in guards}
    lifecycle = validate_evolution_folder(folder)
    if not any(phase_name in scenario.get("turns", []) for scenario in lifecycle.get("scenarios", [])):
        raise ValueError(f"{phase_name} is not a committed phase.")
    phase = folder / phase_name
    task_path, path = phase / "task.json", phase / "construction.json"
    before[task_path], before[path] = task_path.read_bytes(), path.read_bytes()
    parent = json.loads(before[task_path])["best_task"]
    diagnostics = json.loads(before[path])
    construction = diagnostics["construction"]
    # Append-only: a later run never erases an earlier dispute or another policy's measurement.
    if assessments:
        construction["assessments"] = [*(construction.get("assessments") or []), *deepcopy(list(assessments))]
    if review is not None:
        construction["assessment_review"] = deepcopy(review)
    taken = {parent["candidate_index"], *(task["candidate_index"] for task in diagnostics["candidates"])}
    # task.json's best_task omits construction; the parent identity lives in construction.json
    parent = {**parent, "construction": construction}
    for candidate in candidates:
        candidate = deepcopy(candidate)
        if problem := sibling_problem(candidate, parent):
            raise ValueError(problem)
        if candidate["candidate_index"] in taken:
            raise ValueError(f"Evolution candidate index collides: {candidate['candidate_index']}")
        taken.add(candidate["candidate_index"])
        diagnostics["candidates"].append(candidate)
    if any(guard.read_bytes() != payload for guard, payload in before.items()):
        raise ValueError("Task artifacts changed during evolution persistence.")
    _write(path, diagnostics)
    return diagnostics


def _preserve_task_evolution(folder: Path, record: dict, candidates: list) -> None:
    """A resume may retain diagnostics, but cannot overwrite their frozen parent."""
    path = folder / "construction.json"
    if not path.is_file():
        return
    saved = json.loads(path.read_text(encoding="utf-8"))
    siblings = [task for task in saved["candidates"] if is_sibling(task)]
    kept = {name: saved["construction"][name] for name in EVOLUTION_KEYS if name in saved["construction"]}
    if not siblings and not kept:
        return
    previous = json.loads((folder / "task.json").read_text(encoding="utf-8"))
    best, old = record["best_task"], previous["best_task"]
    reward = folder / ("reward.py" if old.get("grade_trustworthy") is True else DRAFT_REWARD)
    metadata = {key: value for key, value in best.items() if key not in {"query", "grade_fcn", "construction"}}
    base_construction = {key: value for key, value in best["construction"].items() if key not in kept}
    saved_construction = {key: value for key, value in saved["construction"].items() if key not in kept}
    if (metadata != old or base_construction != saved_construction
            or best["query"] != (folder / "task.md").read_bytes().decode("utf-8")
            or best["grade_fcn"] != reward.read_bytes().decode("utf-8")
            or record.get("start_time") != previous.get("start_time")
            or {key: record[key] for key in ("init_state", "final_state", "next_state")} != json.loads((folder / "state.json").read_text(encoding="utf-8"))):
        raise ValueError("Cannot overwrite a phase's frozen task-evolution parent.")
    for name, value in kept.items():
        current = best["construction"].get(name)
        if current is not None and current != value:
            raise ValueError("Cannot overwrite saved task-evolution measurements during resume.")
        best["construction"][name] = value
    by_index = {task["candidate_index"]: task for task in candidates}
    for sibling in siblings:
        index = sibling["candidate_index"]
        if index in by_index and by_index[index] != sibling:
            raise ValueError(f"Cannot overwrite evolution candidate {index} during resume.")
        if index not in by_index:
            candidates.append(sibling)


def _save_phase(folder: Path, turn: dict, *, task_id: str, previous: str | None) -> None:
    """Runnable material in task.md/reward.py/state.json/task.json, diagnostics in construction.json and reward_draft.py."""
    record = deepcopy(turn)
    selected = record["best_task"]["candidate_index"]
    candidates = [task for task in record.pop("tasks") if task["candidate_index"] != selected]
    _preserve_task_evolution(folder, record, candidates)
    states = {key: record.pop(key) for key in ("init_state", "final_state", "next_state")}
    best = record["best_task"]
    _write(folder / "task.md", best.pop("query"))
    # Only a qualified grader is a reward; an unqualified one stays a draft for diagnosis
    name, stale = ("reward.py", DRAFT_REWARD) if best.get("grade_trustworthy") is True else (DRAFT_REWARD, "reward.py")
    _write(folder / name, best.pop("grade_fcn"))
    (folder / stale).unlink(missing_ok=True)
    _write(folder / "state.json", states)
    _write(folder / "construction.json", {
        "construction": best.pop("construction"),
        "candidates": candidates,
    })
    _write(folder / "task.json", {"task_id": task_id, "phase": folder.name, "previous_phase": previous, **record})
