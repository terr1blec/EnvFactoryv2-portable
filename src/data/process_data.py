import argparse
import hashlib
import json
import random
import re
from pathlib import Path

from src.gen.query_gen.prompts import REFERENCE_ASSISTANT_PROMPT as INSTRUCTION
from src.gen.grade_gen.evidence import (
    _sha256_json,
    candidate_input_identity,
    qualification_evidence_digest,
)
from src.gen.query_gen.execute import probe_outcome
from src.gen.query_gen.query import load_turn, render_turns
from src.tools.tool_manager import ToolManager
from src.utils.parser import to_JSON
from src.utils.query_sample import (
    is_query_sample, sample_turns, load_query_sample, query_sample_paths, selected_task_turn,
)


# The uni-agent scenario these rows are executed by, written into every row so
# routing is visible in the data instead of depending on the launcher's shell.
SLIME_SCENARIO = "toolagent"


def export_query_sample(sample: dict, data_root: str | Path, tool_manager) -> dict:
    """Replace cumulative exports; a result with zero rows has no file at its path."""
    from src.data.process_judge_sft import convert_querygen_sample_to_rows

    data_root = Path(data_root)
    # Route each exported task to its own snapshot, rather than the generator checkpoint.
    samples = [sample]
    registry = Path(sample.get("environment_config_path") or "")
    if registry.is_file():
        checkpoint = json.loads(registry.read_text(encoding="utf-8"))
        if "task_folder_path" in checkpoint or "task_collection_path" in checkpoint:
            samples = [load_query_sample(registry.parent / turn["task_path"])
                       for scenario in checkpoint["scenarios"] for turn in scenario["turns"]
                       if "task_path" in turn]
    outputs = {
        "sft": ("sft", [row for item in samples for row in convert_to_swift_format(item, tool_manager)]),
        "judge_sft": ("sft", [row for item in samples for row in convert_querygen_sample_to_rows(item, tool_manager=tool_manager)]),
        "rl": ("rl", [row for item in samples for row in convert_to_verl_format(item, tool_manager=tool_manager)]),
        "slime_rl": ("rl", [row for item in samples for row in convert_to_slime_format(item, tool_manager=tool_manager)]),
    }
    result = {}
    for kind, (folder, rows) in outputs.items():
        path = data_root / folder / f"query_{sample['id']}_{kind}.jsonl"
        _write_jsonl(path, rows)
        result[kind] = {"path": str(path), "rows": len(rows)}
    return result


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


_MALFORMED_CALL_RE = re.compile(
    r"unknown tool"                                          # name not namespaced, or absent from this env
    r"|invalid arguments \("                                 # arguments were not parsable JSON
    r"|\d+ validation errors? for "                          # pydantic rejected the argument shape
    r"|[\w.]+\(\) (got an unexpected keyword argument"       # wrong argument name
    r"|missing \d+ required|takes \d+ positional argument)"  # wrong argument count
)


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
            # New shape: content is a free-text note, tools holds the results; old shape: content is the list
            responses = list((step.get("tools") if isinstance(content, str) else content) or [])
            if isinstance(content, str) and content:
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
) -> tuple[dict, list[dict]] | None:
    """Return the current committed task and its reference."""
    task = turn.get("best_task")
    if not isinstance(task, dict):
        return None
    reference = task.get("reference")
    if (
        not isinstance(reference, dict)
        or task.get("validity_status") != "valid"
        or not (reference.get("judge") or {}).get("decision")
    ):
        return None
    if require_trust:
        qualification = (task.get("construction") or {}).get("qualification") or {}
        if (
            task.get("grade_status") != "successful"
            or task.get("grade_trustworthy") is not True
            or qualification.get("status") != "qualified"
            or not input_identity
            or input_identity != (task.get("construction") or {}).get("input_identity")
            or qualification.get("input_sha256") != input_identity.get("digest")
            or not task.get("grade_fcn")
            or qualification.get("grade_fcn_sha256") != hashlib.sha256(task["grade_fcn"].encode("utf-8")).hexdigest()
            or not task.get("spec")
            or qualification.get("contract_sha256") != _sha256_json(task["spec"])
            or qualification.get("evidence_sha256") != qualification_evidence_digest(task)
            or not task.get("grade_spec")
            or qualification.get("grade_spec_sha256") != _sha256_json(task["grade_spec"])
        ):
            return None
    return task, [reference]


def _training_turns(sample: dict, *, require_trust: bool, tool_manager=None) -> list:
    """Every turn in order with its exportable task; rejected turns still carry history."""
    result = []
    committed = []
    for turn, phases in turns_with_phases(sample):
        identity = None
        task = turn.get("best_task") or {}
        if require_trust and task.get("grade_trustworthy") is True:
            tool_manager = _sample_tool_manager(sample, tool_manager)
            active = set(unlocked_envs(phases, turn, turn.get("init_state") or {}))
            identity = candidate_input_identity(
                tool_manager,
                opening=turn.get("init_state") or {},
                query=task.get("query", ""),
                spec=task.get("spec"),
                evidence=(task.get("construction") or {}).get("evidence") or {},
                tool_calls=(task.get("construction") or {}).get("tool_calls") or [],
                history=render_turns(committed),
                opening_time=turn.get("start_time", ""),
                active_envs=[env for env in sample.get("envs", []) if env in active],
            )
        admitted = _task_and_attempts(turn, require_trust=require_trust, input_identity=identity)
        exportable = [admitted] if admitted is not None and selected_task_turn(sample, turn) else []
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
    groups = list(dict.fromkeys(sample.get("id") or path for path, sample in samples))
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
        # Older checkpoints carry the Forward Judge's rating; newer ones only the probe
        "difficulty": (construction.get("difficulty") or {}).get("level"),
        "solver_probe": probe_outcome(construction.get("solver_probe")),
    }


def convert_to_verl_format(
    sample: dict,
    data_source: str = "tool_agent",
    agent_name: str = "tool_agent",
    *,
    tool_manager=None,
    environment_config_path: str | None = None,
) -> list:
    """Convert one sample into verl RL rows, one per solvable task, with prior turns as frozen history."""
    if tool_manager is None and environment_config_path:
        tool_manager = ToolManager(environment_config_path, check_determinism=False)
    rows = []
    history = []
    for turn, phases, exportable in _training_turns(sample, require_trust=True, tool_manager=tool_manager):
        init_state = turn.get("init_state") or {}
        initial_state = json.dumps(init_state, ensure_ascii=False)
        envs = json.dumps(unlocked_envs(phases, turn, init_state), ensure_ascii=False)

        for task, _ in exportable:
            reference = task.get("reference")
            if not reference:
                continue
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            if not gold_calls:  # nothing for the trace reward to match against
                continue
            query = task.get("query", "")

            prompt = [{"role": "system", "content": INSTRUCTION}]
            prompt.extend(history)
            prompt.append({"role": "user", "content": query})

            rows.append({
                "data_source": data_source,
                "agent_name": agent_name,
                "prompt": prompt,
                "envs": envs,
                "reward_model": {"style": "rule", "ground_truth": json.dumps(gold_calls, ensure_ascii=False)},
                "extra_info": {
                    "need_tools_kwargs": False,
                    "environment_config_path": (
                        environment_config_path or sample.get("environment_config_path")
                    ),
                    "initial_state": initial_state,
                    "final_state": json.dumps(reference.get("final_state") or {}, ensure_ascii=False),
                    "grade_fcn": task.get("grade_fcn") or "",
                    "metrics": _task_metrics(task, reference),
                },
            })

        # Add the best attempt to history
        best_task = turn.get("best_task") or {}
        best_traj = (best_task.get("reference") or {}).get("trajectory")
        if best_traj:
            history = history + _trajectory_to_messages(best_traj)
    return rows


def convert_to_slime_format(
    sample: dict,
    scenario: str = SLIME_SCENARIO,
    image: str = None,
    *,
    tool_manager=None,
    environment_config_path: str | None = None,
) -> list:
    """Convert one sample into slime RL rows, one per solvable task, with prior turns as frozen history.

    `scenario` and `image` travel in each row's metadata because slime's uni-agent
    router reads them from the sample, and rollouts run in Ray workers that only
    receive an allow-listed subset of the launcher's environment -- a scenario or
    image exported at launch time never reaches them.
    """
    if tool_manager is None and environment_config_path:
        tool_manager = ToolManager(environment_config_path, check_determinism=False)
    rows = []
    history = []
    for turn, phases, exportable in _training_turns(sample, require_trust=True, tool_manager=tool_manager):
        init_state = turn.get("init_state") or {}
        unlocked = unlocked_envs(phases, turn, init_state)

        for task, _ in exportable:
            reference = task.get("reference")
            if not reference:
                continue
            gold_calls = _gold_tool_calls(reference.get("trajectory") or [])
            if not gold_calls:  # nothing for the trace reward to match against
                continue
            query = task.get("query", "")

            prompt = [{"role": "system", "content": INSTRUCTION}]
            prompt.extend(history)
            prompt.append({"role": "user", "content": query})

            rows.append({
                "id": None,  # assigned by convert_to_slime_data once every row exists
                "prompt": prompt,
                "label": {"ground_truth": gold_calls},
                "metadata": {
                    "scenario": scenario,
                    "environment_config_path": (
                        environment_config_path or sample.get("environment_config_path")
                    ),
                    "envs": unlocked,
                    "initial_state": init_state,
                    "final_state": reference.get("final_state") or {},
                    "grade_fcn": task.get("grade_fcn") or "",
                    "metrics": _task_metrics(task, reference),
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
                if _MALFORMED_CALL_RE.match(result[len(prefix):]):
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
                    [{"role": "system", "content": INSTRUCTION}]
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


def convert_to_rl_data(samples: list, output_path, shuffle: bool = False, seed: int = 42,
                       environment_config_path: str | None = None) -> list:
    """Convert a split to verl RL rows, write them as JSONL, and return them."""
    rows = []
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path else None
    )
    for path, sample in samples:
        try:
            rows.extend(convert_to_verl_format(
                sample,
                tool_manager=tool_manager,
                environment_config_path=environment_config_path,
            ))
        except Exception as e:
            print(f"⚠️ RL conversion error ({path}): {e}")

    # A stable id per row, independent of the order they end up written in.
    for i, row in enumerate(rows):
        row["extra_info"]["index"] = i

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows, shuffle, seed)
    return rows


def convert_to_slime_data(
    samples: list, output_path, shuffle: bool = False, seed: int = 42,
    scenario: str = SLIME_SCENARIO, image: str = None,
    environment_config_path: str | None = None,
) -> list:
    """Convert a split to slime RL rows, write them as JSONL, and return them."""
    rows = []
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path else None
    )
    for path, sample in samples:
        try:
            rows.extend(convert_to_slime_format(
                sample,
                scenario=scenario,
                image=image,
                tool_manager=tool_manager,
                environment_config_path=environment_config_path,
            ))
        except Exception as e:
            print(f"⚠️ slime conversion error ({path}): {e}")

    # A stable id per row, independent of the order they end up written in.
    for i, row in enumerate(rows):
        row["id"] = i

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows, shuffle, seed)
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

    # Reward signal, measured on the produced rows (RL rows only; SFT rows lack these fields).
    # verl rows carry reward_model/extra_info with JSON-encoded values; slime rows
    # carry label/metadata with the values as real objects.
    if "reward_model" in rows[0] or "label" in rows[0]:
        if "label" in rows[0]:
            gold_calls = [r["label"]["ground_truth"] for r in rows]
            info = [r["metadata"] for r in rows]
        else:
            gold_calls = [to_JSON(r["reward_model"]["ground_truth"]) for r in rows]
            info = [r["extra_info"] for r in rows]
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


def parse_args():
    parser = argparse.ArgumentParser(description="Process raw data samples into training samples.")
    parser.add_argument("--raw_data_folder", type=str, nargs="+", default=["task"])
    parser.add_argument("--rl_output_train_path", type=str, default=None)
    parser.add_argument("--rl_output_val_path", type=str, default=None)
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
            "Override the environment registry for all inputs. By default each sample's "
            "recorded environment_config_path is used."
        ),
    )
    parser.add_argument("--train_val_split_ratio", type=float, default=0.9)
    parser.add_argument("--shuffle", action="store_true", default=False, help="Shuffle the rows of each written file.")
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main():
    args = parse_args()

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Load {len(samples)} raw data samples.")

    if args.rl_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        train_rows = convert_to_rl_data(train, args.rl_output_train_path, shuffle=args.shuffle, seed=args.seed, environment_config_path=args.environment_config_path)
        val_rows = convert_to_rl_data(val, args.rl_output_val_path, shuffle=args.shuffle, seed=args.seed, environment_config_path=args.environment_config_path)
        print_stats(args.rl_output_train_path, train, train_rows)
        print_stats(args.rl_output_val_path, val, val_rows)

    if args.slime_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio)
        slime_kwargs = {"shuffle": args.shuffle, "seed": args.seed,
                        "environment_config_path": args.environment_config_path,
                        "scenario": args.slime_scenario, "image": args.slime_image}
        train_rows = convert_to_slime_data(train, args.slime_output_train_path, **slime_kwargs)
        val_rows = convert_to_slime_data(val, args.slime_output_val_path, **slime_kwargs)
        print_stats(args.slime_output_train_path, train, train_rows)
        print_stats(args.slime_output_val_path, val, val_rows)

    if args.swift_sft_output_path:
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed,
        )
        print_stats(args.swift_sft_output_path, samples, swift_rows)


if __name__ == "__main__":
    main()
