import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from src.data.task_bundle import LIFECYCLE, assessment_verdict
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
from src.utils.tool_result import MALFORMED_CALL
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
    reference = task.get("reference")
    if not isinstance(reference, dict) or (
        task.get("validity_status") != "valid"
        or not (reference.get("judge") or {}).get("decision")
    ):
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
        self.counts, self.excluded = Counter(), []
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


def _training_turns(sample: dict, *, require_trust: bool, tool_manager=None, log: ExportLog | None = None) -> list:
    """Each committed turn's selected task, with the history of earlier committed turns."""
    result = []
    unsafe_history = False
    waived_history = False
    builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(tool_manager, "builtin_servers", ()))}
    for turn, phases in turns_with_phases(sample):
        if log is not None:
            log.counts["turns_seen"] += 1
        selected = selected_task_turn(sample, turn)
        reject = (lambda reason: log.reject(sample, turn, reason)) if log is not None else (lambda reason: None)
        admitted = _task_and_attempts(turn, require_trust=require_trust, reject=reject)
        reference = (turn.get("best_task") or {}).get("reference") or {}
        unsafe_history |= _quarantined_reference(reference)
        if unsafe_history and admitted is not None:
            reject("reference_history_exclusion")
            admitted = None
        if not require_trust:
            acceptance = quality_acceptance((turn.get("best_task") or {}).get("construction"))
            if log is not None:
                log.counts[f"quality_acceptance_{acceptance['status']}"] += 1
            if waived_history and admitted is not None:
                reject("quality_history_exclusion")
                admitted = None
            # A masked prior reference is still in the SFT prompt. Do not silently keep it,
            # or drop its context and pretend a later history-dependent task is unchanged.
            waived_history |= (acceptance["status"] == "waived" and isinstance(reference, dict)
                               and bool(reference.get("trajectory")))
        if admitted is not None and require_trust and log is not None:
            source = admitted[0]["construction"]["qualification"]["grade_fcn_sha256"]
            if source in log.source_exclusions:
                reject("source_exclusion")
                admitted = None
            task_key = (sample.get("id"), turn.get("phase"))
            exclusion = log.task_exclusions.get(task_key)
            if exclusion is not None and exclusion[0] == source:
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
        task = turn.get("best_task") or {}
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


def _row_identity(sample: dict, turn: dict, task: dict) -> dict:
    """Persist the phase clock, verified qualification identity and curation decision."""
    phase_id = (task.get("covered") or [None])[0]
    return {
        "id": f"{sample.get('id')}:{phase_id}",
        "phase_id": phase_id,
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
) -> list:
    """Convert qualified tasks into RL rows with frozen environments and prior-turn history."""
    training_turns = _training_turns(sample, require_trust=True, tool_manager=tool_manager, log=log)
    own_manager = tool_manager is None and any(exportable for _, _, exportable in training_turns)
    if own_manager:
        tool_manager = _sample_tool_manager(sample, frozen=True)
    try:
        training_turns = _verified_export_turns(sample, training_turns, tool_manager, log)
        return _slime_rows(sample, tool_manager, log, training_turns)
    finally:
        if own_manager:
            tool_manager.shutdown()


def _slime_rows(sample, tool_manager, log, training_turns):
    rows = []
    history = []
    for turn, phases, exportable in training_turns:
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)

        for task, _ in exportable:
            reference = task.get("reference")
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            query = task.get("query", "")
            identity = _row_identity(sample, turn, task)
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
        sample: dict, tool_manager: ToolManager, *, log: ExportLog | None = None,
    ) -> list:
    """MS-Swift Agent SFT Format (https://swift.readthedocs.io/en/latest/Customization/Custom-dataset.html#agent-format)"""
    def _format_tool_response(tr: dict) -> str:
        """Format tool response into a JSON string."""
        result = tr.get("result", "")
        if isinstance(result, str):
            try:
                json.loads(result)
                return result
            except (TypeError, ValueError):
                return json.dumps({"result": result}, ensure_ascii=False)
        return json.dumps(result, ensure_ascii=False)

    def _get_tool_responses(trajectory: list, assistant_index: int) -> list:
        next_step = trajectory[assistant_index + 1] if assistant_index + 1 < len(trajectory) else None
        if not next_step or next_step.get("role") != "tool":
            return []
        return next_step.get("tools") or []

    def _include_failed_tool_calls(tool_calls: list, tool_responses: list) -> bool:
        """Whether a step's tool calls include one that was malformed or left unanswered."""
        # Check 1-to-1 correspondence: one response per call, in order
        if len(tool_calls) != len(tool_responses):
            return True

        for tc, tr in zip(tool_calls, tool_responses):
            # Check tool name matching
            name = tc.get("name", "")
            if tr.get("name") != name:
                return True

            # Check tool response
            result, prefix = tr.get("result", ""), f"Error calling {name}: "
            if isinstance(result, str) and result.startswith(prefix):
                if MALFORMED_CALL.match(result[len(prefix):]):
                    return True
        return False

    def _trajectory_to_swift_messages(
            trajectory: list, think: bool = True, loss: bool = True
        ) -> list:
        messages = []
        for index, step in enumerate(trajectory):
            role, content = step["role"], step["content"]
            assert isinstance(content, str)
            if role == "user":
                assert content, f"User content should never be empty: {content}."
                messages.append({"role": "user", "content": content})
            elif role == "assistant":
                # reasoning content
                reasoning_content = step.get("reasoning_content", None)
                if reasoning_content and think:
                    assert isinstance(reasoning_content, str)
                    messages.append({"role": "assistant", "content": f"<think>\n{reasoning_content}\n</think>\n", "loss": loss})
                # content
                if content:
                    messages.append({"role": "assistant", "content": content, "loss": loss})
                # tool_calls
                tools = step.get("tools")
                if tools:
                    tool_responses = _get_tool_responses(trajectory, index)
                    tool_calls_loss = loss and not _include_failed_tool_calls(tools, tool_responses)
                    for tc in tools:
                        name = tc["name"]
                        args = tc["arguments"]
                        if isinstance(args, str):
                            args = to_JSON(args)
                        tool_call = json.dumps({"name": name, "arguments": args}, ensure_ascii=False)
                        messages.append({"role": "tool_call", "content": tool_call, "loss": tool_calls_loss})
            elif role == "tool":
                # content
                if content:
                    messages.append({"role": "user", "content": content})
                # tool responses
                for tr in step.get("tools") or []:
                    messages.append({"role": "tool_response", "content": _format_tool_response(tr)})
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
        trajectory = attempt.get("trajectory") or []
        if not trajectory:
            return False
        last_step = trajectory[-1]
        return (last_step["role"] == "assistant") and (last_step["content"].strip())

    rows = []
    history = []
    history_quality = []
    for turn, phases, exportable in _training_turns(sample, require_trust=False, tool_manager=tool_manager, log=log):
        # Tools must match the toolset the turn's gold trace actually ran under
        unlocked = unlocked_envs(phases, turn, turn.get("init_state") or {})
        tools = json.dumps(tool_manager.filter_tools(unlocked or sample["envs"]), ensure_ascii=False)
        for task, attempts in exportable:
            # Each trainable attempt is a SFT sample
            for attempt in attempts:
                if not _is_trainable(attempt):
                    continue
                messages = (
                    [_system_message(turn)]
                    + history
                    + _trajectory_to_swift_messages(trajectory=attempt["trajectory"])
                )
                rows.append({
                    "messages": messages, "tools": tools,
                    "metadata": {
                        "quality_acceptance": quality_acceptance(task.get("construction")),
                        "history_quality_acceptance": list(history_quality),
                    },
                })
                if log is not None:
                    log.counts["exported"] += 1

        # Add best attempt messages to history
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
    log: ExportLog | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    rows, row_ids = [], set()
    for path, sample in samples:
        try:
            for row in convert_to_slime_format(sample, log=log):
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
    log: ExportLog | None = None,
) -> list:
    """Convert a split to MS-Swift agent-format SFT rows, write them as JSONL, and return them."""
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
                rows.extend(convert_to_swift_format(sample, manager, **({"log": log} if log is not None else {})))
            except Exception as e:
                print(f"⚠️ Swift SFT conversion error ({path}): {e}")
            finally:
                if tool_manager is None and manager is not None:
                    manager.shutdown()
    finally:
        if tool_manager is not None:
            tool_manager.shutdown()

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


def write_manifest(path, samples: list, outputs: list, logs: dict) -> None:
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
    parser.add_argument("--swift_sft_output_path", type=str, default=None)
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
                        help="Additional source-bound RL quarantine JSON; bundled audited exclusions always apply.")
    parser.add_argument("--train_val_split_ratio", type=float, default=1.0,
                        help="Fraction of lifecycles used for training; default: all training.")
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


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
    if args.slime_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {"shuffle": args.shuffle, "seed": args.seed}
        logs["slime"] = slime_kwargs["log"] = ExportLog.from_source_exclusions(args.source_exclusions_path)
        train_rows = convert_to_slime_data(train, None, **slime_kwargs)
        outputs.append(("slime", "train", args.slime_output_train_path, train_rows))
        print_stats(args.slime_output_train_path, train, train_rows)
        if args.slime_output_val_path:
            val_rows = convert_to_slime_data(val, None, **slime_kwargs)
            outputs.append(("slime", "val", args.slime_output_val_path, val_rows))
            print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        logs["sft"] = ExportLog()
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed, log=logs["sft"],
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
        write_manifest(manifest_path, samples, outputs, logs)


if __name__ == "__main__":
    main()
