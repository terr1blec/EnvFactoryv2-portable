"""Persist one lifecycle as a self-contained task folder; layout in src/gen/query_gen/README.md."""
from copy import deepcopy
import json
import re
from pathlib import Path

from src.utils.provenance import run_id, utc_now

PLAN = "plan.json"
LIFECYCLE = "lifecycle.json"
STATUS = "status.json"
DRAFT_REWARD = "reward_draft.py"
_EXCEPTION_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Blocked|Exhausted|Cancelled))\b:?\s*(.*)$")


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    if isinstance(value, bytes):
        pending.write_bytes(value)
    else:
        pending.write_text(value if isinstance(value, str) else json.dumps(
            value, ensure_ascii=False, indent=2,
        ), encoding="utf-8")
    pending.replace(path)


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
    if not (folder / STATUS).is_file():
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
    bindings = {}
    for env, info in tool_manager._servers.items():
        if env not in needed:
            continue
        path = folder / "envs" / f"{env}.py"
        # Earlier phases were generated and graded on this snapshot
        if path.is_file() and path.read_bytes() != info["source_code"]:
            raise ValueError(f"{env} changed within lifecycle {sample['id']}; its snapshot is {path}.")
        if not path.is_file():
            _write(path, info["source_code"])
        bindings[env] = {"path": f"envs/{env}.py", "source_path": info.get("source_path", info["path"])}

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


def _save_phase(folder: Path, turn: dict, *, task_id: str, previous: str | None) -> None:
    """Runnable material in task.md/reward.py/state.json/task.json, diagnostics in construction.json and reward_draft.py."""
    record = deepcopy(turn)
    states = {key: record.pop(key) for key in ("init_state", "final_state", "next_state")}
    best = record["best_task"]
    selected = best["candidate_index"]
    _write(folder / "task.md", best.pop("query"))
    # Only a qualified grader is a reward; an unqualified one stays a draft for diagnosis
    name, stale = ("reward.py", DRAFT_REWARD) if best.get("grade_trustworthy") is True else (DRAFT_REWARD, "reward.py")
    _write(folder / name, best.pop("grade_fcn"))
    (folder / stale).unlink(missing_ok=True)
    _write(folder / "state.json", states)
    _write(folder / "construction.json", {
        "construction": best.pop("construction"),
        "candidates": [task for task in record.pop("tasks") if task["candidate_index"] != selected],
    })
    _write(folder / "task.json", {"task_id": task_id, "phase": folder.name, "previous_phase": previous, **record})
