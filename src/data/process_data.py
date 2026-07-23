import argparse
import json
import random
from pathlib import Path

from src.utils.parser import to_JSON


INSTRUCTION = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At each step, you will receive either the user's request/reply or the tool call results.
- If you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""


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


def load_raw_data(raw_data_folder) -> list:
    """Load QueryGen sample files from a folder as ``[(path, sample)]``."""
    folder = Path(raw_data_folder)
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not files:
        print(f"⚠️ No sample files found in {folder}")

    samples = []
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


def split_raw_data(samples: list, train_val_split_ratio: float = 0.9, shuffle: bool = False, seed: int = 42):
    """Split samples into train/val at the file level, keeping whole scenarios together."""
    samples = list(samples)
    if not samples:
        return [], []
    if shuffle:
        random.Random(seed).shuffle(samples)
        print(f"✅ Shuffled {len(samples)} sample file(s) with seed {seed}")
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


def convert_to_rl_data(samples: list, output_path, shuffle: bool = False, seed: int = 42) -> list:
    """Convert a split to verl RL rows, write them as JSONL, and return them."""
    rows = []
    for path, sample in samples:
        try:
            rows.extend(convert_to_verl_format(sample))
        except Exception as e:
            print(f"⚠️ RL conversion error ({path}): {e}")

    if shuffle:
        random.Random(seed).shuffle(rows)
    for i, row in enumerate(rows):
        row["extra_info"]["index"] = i

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _write_jsonl(output_path, rows)
    return rows


def _write_jsonl(path: Path, rows: list) -> None:
    """Serialize rows to a JSON Lines file."""
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"✅ Saved {len(rows)} rows -> {path}")


def _count_steps(trajectory: list) -> int:
    """Count agent decision steps (tool-call rounds plus the final answer) in a trajectory."""
    return sum(1 for step in trajectory or [] if step.get("role") == "assistant")


def print_stats(path, samples: list, rows: list) -> None:
    """Report structural and reward statistics for a converted split."""
    path = Path(path)
    n_files = len(samples)
    if not rows:
        print(f"⚠️ No rows produced from {n_files} file(s) -> {path} (empty split)")
        return

    # Conversation structure, measured on the raw samples.
    n_turns = n_tasks = 0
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

    n_solvable = len(gold_steps)  # tasks that become rows
    avg_turns = n_turns / n_files if n_files else 0.0
    avg_tasks = n_tasks / n_turns if n_turns else 0.0
    avg_steps = sum(gold_steps) / n_solvable if gold_steps else 0.0
    solvable_rate = n_solvable / n_tasks if n_tasks else 0.0

    # Reward signal, measured on the produced rows.
    n_calls = [len(to_JSON(r["reward_model"]["ground_truth"])) for r in rows]
    zero_call = sum(1 for n in n_calls if n == 0)
    acc = sum(r["extra_info"]["accuracy"] for r in rows) / len(rows)
    graded = sum(1 for r in rows if r["extra_info"].get("grade_fcn"))

    print(
        f"📊 Stats for {path.name}: {len(rows)} rows from {n_files} file(s)\n"
        f"        avg turns/sample {avg_turns:.1f} | avg tasks/turn {avg_tasks:.1f} "
        f"| solvable {solvable_rate:.0%} ({n_solvable}/{n_tasks}) | avg steps/task {avg_steps:.1f}\n"
        f"        avg gold calls {sum(n_calls) / len(rows):.1f} | zero-call rows {zero_call} | "
        f"graded rows {graded} | mean acc {acc:.2f}"
    )


def parse_args():
    parser = argparse.ArgumentParser(description="Process raw data samples into training samples.")
    parser.add_argument("--raw_data_folder", type=str, default="data/queries")
    parser.add_argument("--rl_output_train_path", type=str, default="data/rl/toolagent_train.jsonl")
    parser.add_argument("--rl_output_val_path", type=str, default="data/rl/toolagent_val.jsonl")
    parser.add_argument("--train_val_split_ratio", type=float, default=0.9)
    parser.add_argument("--shuffle", action="store_true", default=False)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main():
    args = parse_args()

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Load {len(samples)} raw data samples.")

    if args.rl_output_train_path:
        train, val = split_raw_data(samples, args.train_val_split_ratio, shuffle=args.shuffle, seed=args.seed)
        train_rows = convert_to_rl_data(train, args.rl_output_train_path, shuffle=args.shuffle, seed=args.seed)
        val_rows = convert_to_rl_data(val, args.rl_output_val_path, shuffle=args.shuffle, seed=args.seed)
        print_stats(args.rl_output_train_path, train, train_rows)
        print_stats(args.rl_output_val_path, val, val_rows)


if __name__ == "__main__":
    main()
