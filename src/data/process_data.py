import argparse
import json
import random
from pathlib import Path


DEFAULT_SYSTEM_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At each step, you will receive either the user's request/reply or the tool call results.
- If you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""


def _load_json(obj):
    """Parse a JSON string to dict/list; pass anything else through."""
    if isinstance(obj, str):
        try:
            return json.loads(obj)
        except Exception:
            return {}
    return obj


def _trajectory_to_messages(trajectory: list) -> list:
    """Render a QueryGen trajectory as OpenAI chat messages (for frozen history).

    tool_call step -> one assistant message with parallel ``tool_calls``;
    tool_response step -> one ``tool`` message per response (index-aligned).
    """
    messages = []
    for step in trajectory:
        role, content = step.get("role"), step.get("content")
        if role == "user":
            messages.append({"role": "user", "content": content})
        elif role == "assistant":
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            messages.append({"role": "assistant", "content": text})
        elif role == "tool_call":
            tool_calls = []
            for call in content or []:
                args = call.get("arguments", "")
                if not isinstance(args, str):
                    args = json.dumps(args, ensure_ascii=False)
                tool_calls.append({"type": "function", "function": {"name": call.get("name", ""), "arguments": args}})
            messages.append({"role": "assistant", "content": "", "tool_calls": tool_calls})
        elif role == "tool_response":
            for resp in content if isinstance(content, list) else [content]:
                text = resp if isinstance(resp, str) else json.dumps(resp, ensure_ascii=False)
                messages.append({"role": "tool", "content": text})
    return messages


def _gold_tool_calls(trajectory: list) -> list:
    """Flatten every tool call into gold ``[{name, arguments}]`` (arguments as dict)."""
    calls = []
    for step in trajectory:
        if step.get("role") != "tool_call":
            continue
        for call in step.get("content") or []:
            args = _load_json(call.get("arguments", {}))
            calls.append({"name": call.get("name", ""), "arguments": args if isinstance(args, dict) else {}})
    return calls


def load_raw_data(raw_data_folder) -> list:
    """Load QueryGen sample files from a folder -> ``[(path, sample_dict)]``."""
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
    """File-level train/val split (whole scenarios stay together to avoid leakage).

    ``train_val_split_ratio`` is the *train* fraction: the first ``ratio`` of files go to
    train, the rest to val. Files are only reordered when ``shuffle`` is set.
    """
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


def convert_to_verl_format(
    sample: dict,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    data_source: str = "toolagent",
    agent_name: str = "tool_agent",
) -> list:
    """Convert one QueryGen sample into verl RL rows: one row per solvable task (turn).

    The prompt for turn N carries the prior turns' gold conversation as frozen history.

    Each row is reward-agnostic: ``reward_model.ground_truth`` holds the gold tool
    calls for the rule reward (``compute_tool_reward``), while ``extra_info.grade_fcn``
    holds the generated grade function source for the fcn reward
    (``compute_tool_reward_fcn``). Which one is used is a launch-time choice.
    """
    rows = []
    history = []  # accumulated prior-turn gold conversation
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

            prompt = [{"role": "system", "content": system_prompt}]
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
                    # Grade function for the fcn reward (empty when the task has no grader).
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


def convert_to_rl_data(samples: list, output_path, shuffle: bool = False, seed: int = 42) -> None:
    """Convert one split of QueryGen samples to verl RL rows and write JSONL to ``output_path``."""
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
    _print_stats(output_path, len(samples), rows)


def _write_jsonl(path: Path, rows: list) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _print_stats(path: Path, n_files: int, rows: list) -> None:
    if not rows:
        print(f"⚠️ Saved 0 rows from {n_files} file(s) -> {path} (empty split)")
        return
    n_calls = [len(_load_json(r["reward_model"]["ground_truth"])) for r in rows]
    zero_call = sum(1 for n in n_calls if n == 0)
    acc = sum(r["extra_info"]["accuracy"] for r in rows) / len(rows)
    graded = sum(1 for r in rows if r["extra_info"].get("grade_fcn"))
    print(
        f"✅ Saved {len(rows)} rows from {n_files} file(s) -> {path}\n"
        f"        avg gold calls {sum(n_calls) / len(rows):.1f} | "
        f"zero-call rows {zero_call} | graded rows {graded} | mean acc {acc:.2f}"
    )


def parse_args():
    parser = argparse.ArgumentParser(description="Convert QueryGen samples to verl RL JSONL.")
    parser.add_argument("--raw_data_folder", type=str, default="data/queries",
                        help="Folder of QueryGen sample JSON files.")
    parser.add_argument("--rl_output_train_path", type=str, default="data/rl/toolagent_train.jsonl",
                        help="Output JSONL path for the train split.")
    parser.add_argument("--rl_output_val_path", type=str, default="data/rl/toolagent_val.jsonl",
                        help="Output JSONL path for the val split.")
    parser.add_argument("--train_val_split_ratio", type=float, default=0.9,
                        help="Fraction of files used for training (rest go to val).")
    parser.add_argument("--shuffle", action="store_true", default=False,
                        help="Shuffle files before the split and rows before saving.")
    parser.add_argument("--seed", type=int, default=42, help="Shuffle seed.")
    return parser.parse_args()


def main():
    args = parse_args()

    samples = load_raw_data(args.raw_data_folder)
    print(f"✅ Loaded {len(samples)} sample file(s)")

    train, val = split_raw_data(samples, args.train_val_split_ratio, shuffle=args.shuffle, seed=args.seed)
    convert_to_rl_data(train, args.rl_output_train_path, shuffle=args.shuffle, seed=args.seed)
    convert_to_rl_data(val, args.rl_output_val_path, shuffle=args.shuffle, seed=args.seed)


if __name__ == "__main__":
    main()
