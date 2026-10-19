import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from src.data.task_bundle import LIFECYCLE, assessment_verdict
from src.gen.evidence import current_time_note
from src.gen.query_gen.prompts import REFERENCE_ASSISTANT_PROMPT as INSTRUCTION
from src.gen.grade_gen.evidence import candidate_input_identity, qualification_problem
from src.gen.grade_gen.grade import compile_grade_fcn
from src.gen.query_gen.complexity import difficulty_level, reference_profile
from src.gen.query_gen.execute import probe_outcome
from src.gen.query_gen.query import load_turn, render_turns
from src.tools.tool_manager import ToolManager
from src.utils.data_root import portable_path, resolve_data_path
from src.utils.hashing import sha256_text
from src.utils.run_metadata import atomic_write
from src.utils.parser import to_JSON
from src.utils.tool_result import MALFORMED_CALL
from src.utils.query_sample import (
    is_query_sample, sample_turns, load_query_sample, query_sample_paths, selected_task_turn,
)


# The uni-agent scenario these rows are executed by, written into every row so
# routing is visible in the data instead of depending on the launcher's shell.
SLIME_SCENARIO = "toolagent"


def _sample_tool_manager(sample: dict, tool_manager=None):
    """Use an explicit manager, or rebuild the exact registry recorded by QueryGen."""
    if tool_manager is not None:
        return tool_manager
    config_path = sample.get("environment_config_path")
    if not isinstance(config_path, str) or not config_path.strip():
        raise ValueError(
            "Trusted export requires environment_config_path in the sample "
            "or an explicit ToolManager."
        )
    return ToolManager(config_path, check_determinism=False)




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
    input_identity: dict | None = None,
    reject=lambda reason: None,
) -> tuple[dict, list[dict]] | None:
    """Return the current committed task and its reference; `reject` gets the reason a turn is dropped."""
    task = turn.get("best_task")
    if not isinstance(task, dict):
        reject("no_task")
        return None
    reference = task.get("reference")
    if (
        not isinstance(reference, dict)
        or task.get("validity_status") != "valid"
        or not (reference.get("judge") or {}).get("decision")
    ):
        reject("invalid_reference")
        return None
    if require_trust:
        construction = task.get("construction") or {}
        if (verdict := assessment_verdict(construction)) in {"disputed", "drop"}:
            reject(f"assessment_{verdict}")
            return None
        if problem := qualification_problem(task, input_identity):
            reject(problem)
            return None
    return task, [reference]


class ExportLog:
    """Filter counts and the dropped (task folder, phase, reason) of one export."""

    def __init__(self):
        self.counts, self.excluded = Counter(), []

    def reject(self, sample: dict, turn: dict, reason: str) -> None:
        self.counts[f"rejected_{reason.partition(':')[0]}"] += 1
        covered = (turn.get("best_task") or {}).get("covered") or [None]
        self.excluded.append({"task": _task_folder(sample), "phase": covered[0], "reason": reason})


def _task_folder(sample: dict) -> str | None:
    registry = Path(sample.get("environment_config_path") or "")
    return registry.parent.name if registry.name == LIFECYCLE else sample.get("id")


def _training_turns(sample: dict, *, require_trust: bool, tool_manager=None, log: ExportLog | None = None) -> list:
    """Each committed turn's selected task, with the history of earlier committed turns."""
    result = []
    committed = []
    for turn, phases in turns_with_phases(sample):
        if log is not None:
            log.counts["turns_seen"] += 1
        selected = selected_task_turn(sample, turn)
        task = turn.get("best_task") or {}
        reject = (lambda reason: log.reject(sample, turn, reason)) if log is not None else (lambda reason: None)
        construction = task.get("construction") or {}
        identity = None
        if require_trust and task.get("grade_trustworthy") is True:
            tool_manager = _sample_tool_manager(sample, tool_manager)
            active = set(unlocked_envs(phases, turn, turn.get("init_state") or {}))
            identity = candidate_input_identity(
                tool_manager,
                opening=turn.get("init_state") or {},
                query=task.get("query", ""),
                spec=task.get("spec"),
                evidence=construction.get("evidence") or {},
                tool_calls=construction.get("tool_calls") or [],
                history=render_turns(committed),
                opening_time=turn.get("start_time", ""),
                active_envs=[env for env in sample.get("envs", []) if env in active],
            )
        admitted = _task_and_attempts(turn, require_trust=require_trust, input_identity=identity, reject=reject)
        exportable = []
        if admitted is not None:
            if selected:
                exportable.append(admitted)
            elif log is not None:
                log.counts["skipped_not_selected_phase"] += 1
        result.append((turn, phases, exportable))
        if require_trust:
            committed.append(load_turn(turn))
    return result


def load_raw_data(raw_data_folders) -> list:
    """Load QueryGen sample files from one or more folders as ``[(path, sample)]``."""
    if isinstance(raw_data_folders, (str, Path)):
        raw_data_folders = [raw_data_folders]

    samples = []
    for raw_data_folder in raw_data_folders:
        folder = Path(raw_data_folder)
        files = query_sample_paths(folder)
        if not files:
            print(f"⚠️ No sample files found in {folder}")

        for f in files:
            try:
                data = load_query_sample(f)
            except Exception as e:
                print(f"⚠️ Bad json, skip {f}: {e}")
                continue
            if not is_query_sample(data):
                print(f"⚠️ Not a QueryGen sample, skip {f}")
                continue
            samples.append((str(f), data))
    return samples


def split_raw_data(samples: list, train_val_split_ratio: float = 0.9):
    """Keep a lifecycle's task folders in the same train/val partition."""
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
    checks = len((task.get("spec") or {}).get("checks") or [])
    return {
        "level": difficulty_level(profile, checks), "source": "structure", **profile, "checks": checks,
        "reference_calls": len(_gold_tool_calls(trajectory)),
        "levers": [lever.get("lever") for lever in (task.get("spec") or {}).get("levers") or []],
    }


def _row_identity(sample: dict, turn: dict, task: dict) -> dict:
    """Who a row is: `<lifecycle id>:<phase id>`, its opening clock and the hashes it was qualified under."""
    phase_id = (task.get("covered") or [None])[0]
    qualification = (task.get("construction") or {}).get("qualification") or {}
    return {
        "id": f"{sample.get('id')}:{phase_id}",
        "phase_id": phase_id,
        "start_time": turn.get("start_time", ""),
        "qualification": {key: qualification.get(key) for key in ("input_sha256", "grade_fcn_sha256")},
    }


def _snapshot_paths(sample: dict, active_envs: list[str], tool_manager: ToolManager) -> dict:
    """The active phase's frozen files, with hashes of the exact qualified code."""
    registry = Path(resolve_data_path(sample["environment_config_path"]))
    bindings = json.loads(registry.read_text(encoding="utf-8")).get("environment_bindings")
    if not isinstance(bindings, dict):
        raise ValueError("RL export requires a task's frozen environment_bindings, not a shared registry")
    snapshots = (registry.parent / "envs").resolve()
    paths = {}
    for env in active_envs:
        binding = bindings[env]
        path = (registry.parent / binding["path"]).resolve()
        if not path.is_relative_to(snapshots):
            raise ValueError(f"{env} does not point into the task's frozen envs/: {path}")
        source = path.read_bytes()
        digest = hashlib.sha256(source).hexdigest()
        if binding.get("sha256", digest) != digest:
            raise ValueError(f"Frozen environment hash mismatch: {env}")
        if source != tool_manager._servers[env]["source_code"]:
            raise ValueError(f"Frozen environment changed during export: {env}")
        paths[env] = {"path": portable_path(path), "sha256": digest}
    if not paths:
        raise ValueError("RL export requires at least one active frozen environment")
    return paths


def _grade_replay_problem(turn: dict, task: dict) -> str:
    """A saved qualification must still grade reference=1 and no-op=0 today."""
    try:
        grade = compile_grade_fcn(task["grade_fcn"], execution_timeout=10.0)
    except Exception as exc:
        return f"grade_replay_compile_error:{type(exc).__name__}: {exc}"[:500]
    opening = turn.get("init_state") or {}
    reference = task["reference"]
    report = grade.evaluate(reference.get("trajectory") or [], opening, reference.get("final_state") or {})
    if report.error:
        return f"grade_replay_reference_error:{report.error}"[:500]
    if not report.success or report.reward != 1.0:
        failed = report.failed_constraint_ids + report.failed_subgoal_ids
        return f"grade_replay_reference:reward={report.reward:g},success={report.success},failed={','.join(failed)}"
    noop = grade.evaluate([], opening, opening)
    if noop.error:
        return f"grade_replay_noop_error:{noop.error}"[:500]
    if noop.reward != 0.0:
        return f"grade_replay_noop:reward={noop.reward:g}"
    return ""


def _system_message(turn: dict) -> dict:
    """The assistant prompt with the clock the task was validated under."""
    return {"role": "system", "content": INSTRUCTION.strip() + current_time_note(turn.get("start_time", ""))}


def convert_to_slime_format(
    sample: dict,
    scenario: str = SLIME_SCENARIO,
    image: str = None,
    *,
    tool_manager=None,
    log: ExportLog | None = None,
) -> list:
    """Convert one sample into slime RL rows, one per solvable task, with prior turns as frozen history.

    `scenario` and `image` travel in each row's metadata because slime's uni-agent
    router reads them from the sample, and rollouts run in Ray workers that only
    receive an allow-listed subset of the launcher's environment -- a scenario or
    image exported at launch time never reaches them.
    """
    own_manager = tool_manager is None
    tool_manager = _sample_tool_manager(sample, tool_manager)
    try:
        return _slime_rows(sample, tool_manager, scenario, image, log)
    finally:
        if own_manager:
            tool_manager.shutdown()


def _slime_rows(sample, tool_manager, scenario, image, log):
    rows = []
    history = []
    for turn, phases, exportable in _training_turns(sample, require_trust=True, tool_manager=tool_manager, log=log):
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)

        for task, _ in exportable:
            reference = task.get("reference")
            if not reference:
                continue
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            if not gold_calls:  # nothing for the trace reward to match against
                if log is not None:
                    log.reject(sample, turn, "no_gold_calls")
                continue
            query = task.get("query", "")
            identity = _row_identity(sample, turn, task)
            env_paths = _snapshot_paths(sample, unlocked, tool_manager)
            if problem := _grade_replay_problem(turn, task):
                if log is not None:
                    log.reject(sample, turn, problem)
                continue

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
                    "scenario": scenario,
                    **{key: value for key, value in identity.items() if key != "id"},
                    "envs": env_paths,
                    "initial_state": init_state,
                    "final_state": reference.get("final_state") or {},
                    "grade_fcn": task.get("grade_fcn") or "",
                    "metrics": _task_metrics(task, reference),
                    "difficulty": _task_difficulty(task, reference),
                },
            })
            if image:
                rows[-1]["metadata"]["image"] = image

        # Add the best attempt to history
        best_task = turn.get("best_task") or {}
        best_traj = (best_task.get("reference") or {}).get("trajectory")
        if best_traj:
            history = history + _trajectory_to_messages(best_traj)
    return rows


def convert_to_swift_format(
        sample: dict, tool_manager: ToolManager,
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
        last_step = attempt["trajectory"][-1]
        return (last_step["role"] == "assistant") and (last_step["content"].strip())

    rows = []
    history = []
    for turn, phases, exportable in _training_turns(sample, require_trust=False):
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
                })

        # Add best attempt messages to history
        best_task = turn.get("best_task") or {}
        reference = best_task.get("reference")
        if reference:
            history = history + _trajectory_to_swift_messages(
                trajectory=reference["trajectory"], think=False, loss=False,
            )
    return rows


def convert_to_slime_data(
    samples: list, output_path, shuffle: bool = False, seed: int = 42,
    scenario: str = SLIME_SCENARIO, image: str = None,
    log: ExportLog | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_slime_format(
                sample,
                scenario=scenario,
                image=image,
                log=log,
            ))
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
) -> list:
    """Convert a split to MS-Swift agent-format SFT rows, write them as JSONL, and return them."""
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path else None
    )

    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_swift_format(
                sample,
                _sample_tool_manager(sample, tool_manager),
            ))
        except Exception as e:
            print(f"⚠️ Swift SFT conversion error ({path}): {e}")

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
                    # The RL converter drops these; the SFT one keeps them.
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
            f"dropped (no gold calls) {n_no_gold} | "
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
    """Copy exactly the files named by the rows; TOOLAGENT_ROOT=destination runs them."""
    destination = Path(destination)
    sources = {}
    # Verify every path and hash before copying any file.
    for row in rows:
        envs = row["metadata"]["envs"]
        if not isinstance(envs, dict) or not envs:
            raise ValueError("Bundling requires per-sample environment paths")
        for binding in envs.values():
            relative = binding["path"]
            if Path(relative).is_absolute() or ".." in Path(relative).parts:
                raise ValueError(f"{relative} is not under the data root and cannot be bundled")
            source = Path(resolve_data_path(relative)).read_bytes()
            if hashlib.sha256(source).hexdigest() != binding["sha256"]:
                raise ValueError(f"Frozen environment hash mismatch: {relative}")
            if relative in sources and sources[relative] != source:
                raise ValueError(f"Conflicting environment snapshots: {relative}")
            sources[relative] = source
    for relative, source in sources.items():
        atomic_write(destination / relative, source)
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
        "excluded": first.excluded if first else [], # Every RL format applies the same filters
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
    parser.add_argument("--slime_scenario", type=str, default=SLIME_SCENARIO,
                        help="uni-agent scenario written into every slime row's metadata")
    parser.add_argument("--slime_image", type=str, default=None,
                        help="sandbox image written into every slime row's metadata; "
                             "omit to let the scenario fall back to its own default")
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
    parser.add_argument("--train_val_split_ratio", type=float, default=1.0,
                        help="Fraction of lifecycles used for training; default: all training.")
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main():
    args = parse_args()

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Load {len(samples)} raw data samples.")

    outputs, logs = [], {}
    if args.slime_output_train_path:
        if not args.slime_output_val_path and args.train_val_split_ratio != 1.0:
            raise ValueError("A held-out split requires --slime_output_val_path; use ratio 1 for all training")
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {"shuffle": args.shuffle, "seed": args.seed,
                        "scenario": args.slime_scenario, "image": args.slime_image}
        logs["slime"] = slime_kwargs["log"] = ExportLog()
        train_rows = convert_to_slime_data(train, None, **slime_kwargs)
        outputs.append(("slime", "train", args.slime_output_train_path, train_rows))
        print_stats(args.slime_output_train_path, train, train_rows)
        if args.slime_output_val_path:
            val_rows = convert_to_slime_data(val, None, **slime_kwargs)
            outputs.append(("slime", "val", args.slime_output_val_path, val_rows))
            print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed,
        )
        print_stats(args.swift_sft_output_path, samples, swift_rows)
        outputs.append(("sft", "all", args.swift_sft_output_path, swift_rows))

    if outputs:
        manifest_path = args.manifest_path or Path(outputs[0][2]).parent / "manifest.json"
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
