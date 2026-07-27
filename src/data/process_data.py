import argparse
import json
import random
import re
from pathlib import Path

from src.data.process_judge_sft import trajectory_to_sft_messages
from src.gen.query_gen.prompts import SOLVE_AGENT_PROMPT as INSTRUCTION
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import get_template
from src.utils.parser import to_JSON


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
                    args = call.get("arguments", "")
                    if not isinstance(args, str):
                        args = json.dumps(args, ensure_ascii=False)
                    tool_calls.append({"type": "function", "function": {"name": call.get("name", ""), "arguments": args}})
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


def _gold_tool_calls(trajectory: list) -> list:
    """Flatten a trajectory's tool calls into gold ``[{name, arguments}]`` targets."""
    calls = []
    for step in trajectory:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or []:
            args = to_JSON(call.get("arguments", {}))
            calls.append({"name": call.get("name", ""), "arguments": args if isinstance(args, dict) else {}})
    return calls


def _format_step(step: dict, tool_parser) -> str:
    """Render one trajectory step as text tagged with the tool parser's own tokens."""
    role, content = step.get("role"), step.get("content")
    if role == "user":
        return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    if role == "assistant":
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        for call in step.get("tools") or []:
            args = call.get("arguments", {})
            if isinstance(args, str):
                args = to_JSON(args)
            tool_call = {"name": call.get("name", ""), "arguments": args if isinstance(args, dict) else {}}
            text += (
                f"\n{tool_parser.tool_call_start_token}\n"
                f"{json.dumps(tool_call, ensure_ascii=False)}\n"
                f"{tool_parser.tool_call_end_token}"
            )
        return text.strip()
    if role == "tool":
        # New shape: content is a free-text note, tools holds the results; old shape: content is the list
        responses = list((step.get("tools") if isinstance(content, str) else content) or [])
        if isinstance(content, str) and content:
            responses.append({"name": "", "result": content})
        return tool_parser.format_tool_responses(responses)
    raise ValueError(f"Unknown role: {role}")


def _write_jsonl(path: Path, rows: list, shuffle: bool = False, seed: int = 42) -> None:
    """Serialize rows to a JSON Lines file, shuffling them in place first if asked."""
    if shuffle:
        random.Random(seed).shuffle(rows)
        print(f"✅ Shuffled {len(rows)} row(s) with seed {seed}")
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"✅ Saved {len(rows)} rows -> {path}")


def _count_steps(trajectory: list) -> int:
    """Count agent decision steps (tool-call rounds plus the final answer) in a trajectory."""
    return sum(1 for step in trajectory or [] if step.get("role") == "assistant")


def load_raw_data(raw_data_folders) -> list:
    """Load QueryGen sample files from one or more folders as ``[(path, sample)]``."""
    if isinstance(raw_data_folders, (str, Path)):
        raw_data_folders = [raw_data_folders]

    samples = []
    for raw_data_folder in raw_data_folders:
        folder = Path(raw_data_folder)
        files = sorted(folder.glob("*.json")) if folder.is_dir() else []
        if not files:
            print(f"⚠️ No sample files found in {folder}")

        for f in files:
            try:
                data = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception as e:
                print(f"⚠️ Bad json, skip {f}: {e}")
                continue
            if not isinstance(data, dict) or "turns" not in data:
                print(f"⚠️ Not a QueryGen sample, skip {f}")
                continue
            samples.append((str(f), data))
    return samples


def split_raw_data(samples: list, train_val_split_ratio: float = 0.9):
    """Split samples into train/val at the file level, keeping whole scenarios together."""
    samples = list(samples)
    if not samples:
        return [], []
    split_idx = int(len(samples) * train_val_split_ratio)
    train, val = samples[:split_idx], samples[split_idx:]
    print(f"✅ Split {len(samples)} file(s) into {len(train)} train / {len(val)} val")
    return train, val


def convert_to_verl_format(sample: dict, data_source: str = "tool_agent", agent_name: str = "tool_agent") -> list:
    """Convert one sample into verl RL rows, one per solvable task, with prior turns as frozen history."""
    rows = []
    history = []
    for turn in sample.get("turns") or []:
        init_state = turn.get("init_state") or {}
        initial_state = json.dumps(init_state, ensure_ascii=False)
        envs = json.dumps(list(init_state.keys()), ensure_ascii=False)

        for task in turn.get("tasks") or []:
            best = task.get("best_attempt")
            if not best:  # unsolvable evolution step
                continue
            gold_calls = _gold_tool_calls(best.get("trajectory") or [])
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
                    "accuracy": task.get("judge_acc", 0.0),
                    "need_tools_kwargs": False,
                    "initial_state": initial_state,
                    "final_state": json.dumps(best.get("final_state") or {}, ensure_ascii=False),
                    "grade_fcn": task.get("grade_fcn") or "",
                    "consistency": task.get("consistency") or 0.0,
                    "grade_acc": task.get("grade_acc") or 0.0,
                },
            })

        # Advance the canonical thread with this turn's best task for later turns.
        best_task = turn.get("best_task") or {}
        best_traj = (best_task.get("best_attempt") or {}).get("trajectory")
        if best_traj:
            history = history + _trajectory_to_messages(best_traj)
    return rows


def convert_to_openai_format(sample: dict, tool_manager: ToolManager = None) -> list:
    """Convert one sample into OpenAI-format SFT rows, one per solvable task, with prior turns as frozen history."""
    rows = []
    history = []
    tools = tool_manager.filter_tools(sample.get("envs") or []) if tool_manager else []
    for turn in sample.get("turns") or []:
        for task in turn.get("tasks") or []:
            best = task.get("best_attempt")
            if not best:  # unsolvable evolution step
                continue
            trajectory = history + (best.get("trajectory") or [])

            rows.append({
                "messages": trajectory_to_sft_messages(INSTRUCTION, trajectory),
                "tools": tools,
                "meta_info": {
                    "source": "QueryGen",
                    "envs": sample.get("envs") or [],
                    "judge_acc": task.get("judge_acc", 0.0),
                },
            })

        # Advance the canonical thread with this turn's best task for later turns.
        best_task = turn.get("best_task") or {}
        best_traj = (best_task.get("best_attempt") or {}).get("trajectory")
        if best_traj:
            history = history + best_traj
    return rows


def convert_to_sharegpt_format(sample: dict, tool_manager: ToolManager = None, template=None) -> list:
    """LlamaFactory ShareGPT SFT format."""
    tool_parser = template.tool_parser
    tools = tool_manager.filter_tools(sample["envs"])

    sharegpt_role = {"user": "human", "assistant": "gpt", "tool": "observation"}

    def _trajectory_to_conversations(trajectory: list) -> list:
        """Render a trajectory into ShareGPT's conversation format."""
        return [
            {"from": sharegpt_role[step["role"]], "value": _format_step(step, tool_parser)} for step in trajectory
        ]

    # TODO: should be a step for each sample
    # need to look into the llamafactory how to deal with the sharegpt format (mask history)

    rows = []
    history = []
    for turn in sample["turns"]:
        for task in turn["tasks"]:
            best_attempt = task.get("best_attempt", None)
            if not best_attempt:  # skip unsolvable task
                continue
            conversations = history + _trajectory_to_conversations(best_attempt["trajectory"])
            rows.append({
                "conversations": conversations,
                "system": INSTRUCTION,
                "tools": json.dumps(tools, ensure_ascii=False),
            })

        # Advance the canonical thread with this turn's best task for later turns.
        best_task = turn.get("best_task") or {}
        best_traj = (best_task.get("best_attempt") or {}).get("trajectory")
        if best_traj:
            history = history + _trajectory_to_conversations(best_traj)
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
    tools = json.dumps(tool_manager.filter_tools(sample["envs"]), ensure_ascii=False)
    for turn in sample["turns"]:
        for task in turn["tasks"]:
            # Each trainable attempt is a SFT sample
            for attempt in task["attempts"]:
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
        best_attempt = best_task.get("best_attempt")
        if best_attempt:
            history = history + _trajectory_to_swift_messages(
                trajectory=best_attempt["trajectory"], think=False, loss=False,
            )
    return rows


def convert_to_rl_data(samples: list, output_path, shuffle: bool = False, seed: int = 42) -> list:
    """Convert a split to verl RL rows, write them as JSONL, and return them."""
    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_verl_format(sample))
        except Exception as e:
            print(f"⚠️ RL conversion error ({path}): {e}")

    # A stable id per row, independent of the order they end up written in.
    for i, row in enumerate(rows):
        row["extra_info"]["index"] = i

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows, shuffle, seed)
    return rows


def convert_to_openai_data(
    samples: list,
    output_path,
    environment_config_path: str = "configs/environment_config_v1.json",
    shuffle: bool = False,
    seed: int = 42,
) -> list:
    """Convert a split to OpenAI-format SFT rows, write them as JSONL, and return them."""
    environment_config_path = Path(environment_config_path)
    tool_manager = (
        ToolManager(str(environment_config_path), check_behavior=False)
        if environment_config_path.exists()
        else None
    )

    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_openai_format(sample, tool_manager))
        except Exception as e:
            print(f"⚠️ SFT conversion error ({path}): {e}")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows, shuffle, seed)
    return rows


def convert_to_swift_data(
    samples: list,
    output_path,
    environment_config_path: str = "configs/environment_config_v1.json",
    shuffle: bool = False,
    seed: int = 42,
) -> list:
    """Convert a split to MS-Swift agent-format SFT rows, write them as JSONL, and return them."""
    environment_config_path = Path(environment_config_path)
    if not environment_config_path.exists():
        raise FileNotFoundError(f"Environment config not found: {environment_config_path}.")
    tool_manager = ToolManager(str(environment_config_path), check_behavior=False)

    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_swift_format(sample, tool_manager))
        except Exception as e:
            print(f"⚠️ Swift SFT conversion error ({path}): {e}")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows, shuffle, seed)
    return rows


def convert_to_sft_data(
    samples: list,
    output_path,
    environment_config_path: str = "configs/environment_config_v1.json",
    model_family: str = "Qwen3",
) -> list:
    """Convert a split to LlamaFactory ShareGPT-format SFT rows, write them as a JSON array, and return them."""
    environment_config_path = Path(environment_config_path)
    tool_manager = (
        ToolManager(str(environment_config_path), check_behavior=False)
        if environment_config_path.exists()
        else None
    )
    template = get_template(model_family)

    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_sharegpt_format(sample, tool_manager, template))
        except Exception as e:
            print(f"⚠️ ShareGPT SFT conversion error ({path}): {e}")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ Saved {len(rows)} rows -> {output_path}")
    return rows


def print_stats(path, samples: list, rows: list) -> None:
    """Report structural and reward statistics for a converted split."""
    path = Path(path)
    n_files = len(samples)
    if not rows:
        print(f"⚠️ No rows produced from {n_files} file(s) -> {path} (empty split)")
        return

    # Conversation structure, measured on the raw samples.
    n_turns = n_tasks = 0
    n_attempts = n_successful_attempts = 0
    gold_steps = []
    for _, sample in samples:
        turns = sample.get("turns") or []
        n_turns += len(turns)
        for turn in turns:
            tasks = turn.get("tasks") or []
            n_tasks += len(tasks)
            for task in tasks:
                best = task.get("best_attempt")
                if best:  # a solvable task -> one training row
                    gold_steps.append(_count_steps(best.get("trajectory") or []))

                attempts = task.get("attempts") or []
                n_attempts += len(attempts)
                n_successful_attempts += sum(1 for a in attempts if (a.get("judge") or {}).get("decision"))

    n_solvable = len(gold_steps)  # tasks that become rows
    avg_turns = n_turns / n_files if n_files else 0.0
    avg_tasks = n_tasks / n_turns if n_turns else 0.0
    avg_steps = sum(gold_steps) / n_solvable if gold_steps else 0.0
    solvable_rate = n_solvable / n_tasks if n_tasks else 0.0
    attempt_solvable_rate = n_successful_attempts / n_attempts if n_attempts else 0.0

    stats = (
        f"📊 Stats: {len(rows)} rows from {n_files} file(s)\n"
        f"Avg turns per data {avg_turns:.1f} | "
        f"Avg tasks per turn {avg_tasks:.1f} | "
        f"Avg steps per task {avg_steps:.1f} | "
        f"Solvable tasks {solvable_rate:.0%} ({n_solvable}/{n_tasks}) |"
        f"Solvable attempts {attempt_solvable_rate:.0%} ({n_successful_attempts}/{n_attempts})"
    )

    # Reward signal, measured on the produced rows (RL rows only; SFT rows lack these fields).
    if "reward_model" in rows[0]:
        n_calls = [len(to_JSON(r["reward_model"]["ground_truth"])) for r in rows]
        zero_call = sum(1 for n in n_calls if n == 0)
        acc = sum(r["extra_info"]["accuracy"] for r in rows) / len(rows)
        graded = sum(1 for r in rows if r["extra_info"].get("grade_fcn"))
        stats += (
            f"\n        avg gold calls {sum(n_calls) / len(rows):.1f} | zero-call rows {zero_call} | "
            f"graded rows {graded} | mean acc {acc:.2f}"
        )

    print(stats)


def parse_args():
    parser = argparse.ArgumentParser(description="Process raw data samples into training samples.")
    parser.add_argument("--raw_data_folder", type=str, nargs="+", default=["data/queries"])
    parser.add_argument("--rl_output_train_path", type=str, default=None)
    parser.add_argument("--rl_output_val_path", type=str, default=None)
    parser.add_argument("--sft_output_path", type=str, default=None)
    parser.add_argument("--openai_sft_output_path", type=str, default=None)
    parser.add_argument("--swift_sft_output_path", type=str, default=None)
    parser.add_argument("--environment_config_path", type=str, default="configs/environment_config_v1.json")
    parser.add_argument("--model_family", type=str, default="Qwen3", help="Tool-call parser family for rendering trajectories (see src/tools/tool_template.py).")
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
        train_rows = convert_to_rl_data(train, args.rl_output_train_path, shuffle=args.shuffle, seed=args.seed)
        val_rows = convert_to_rl_data(val, args.rl_output_val_path, shuffle=args.shuffle, seed=args.seed)
        print_stats(args.rl_output_train_path, train, train_rows)
        print_stats(args.rl_output_val_path, val, val_rows)

    if args.openai_sft_output_path:
        openai_rows = convert_to_openai_data(
            samples, args.openai_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed,
        )
        print_stats(args.openai_sft_output_path, samples, openai_rows)

    if args.swift_sft_output_path:
        swift_rows = convert_to_swift_data(
            samples, args.swift_sft_output_path, args.environment_config_path,
            shuffle=args.shuffle, seed=args.seed,
        )
        print_stats(args.swift_sft_output_path, samples, swift_rows)

    if args.sft_output_path:
        sft_rows = convert_to_sft_data(samples, args.sft_output_path, args.environment_config_path, args.model_family)
        print_stats(args.sft_output_path, samples, sft_rows)


if __name__ == "__main__":
    main()
