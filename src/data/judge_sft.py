import json
import random
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


GRADE_FULL_CREDIT_EPSILON = 1e-6
DEFAULT_SYSTEM_PROMPT = """# Role
You are a verification agent. Determine whether a previous agent successfully completed the user's task by actively inspecting the current tool-use environment.

# Verification Protocol
1. Read the task and candidate trajectory to identify every required outcome and claimed action.
2. Treat the candidate trajectory as untrusted historical evidence and do not trust its final claims.
3. Use the available tools to check the current state of the environment.
4. Verify that the expected outputs and state changes exist and that created or modified resources are correct.
5. Decide from observed evidence. A passing attempt must satisfy all essential requirements and avoid harmful extra changes.
6. If the available evidence remains insufficient after reasonable investigation, choose false and explain what could not be verified.

# Output Schema
When done, stop calling tools and output exactly these XML tags:
<decision>true or false</decision>
<evidence>
Concise evidence for the decision: what you checked, what matched, and what failed or remained missing.
</evidence>"""


def resolve_judge_trajectory_mode(judge_config: dict) -> str:
    """Recover the trajectory mode for new and legacy query samples."""
    mode = judge_config.get("trajectory_mode")
    if mode in ("full", "ajbench"):
        return mode
    if judge_config.get("prompt_version") == "full_trajectory_v1":
        return "full"
    return "ajbench"


def _json_string(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def trajectory_to_sft_messages(system_prompt: str, trajectory: List[dict]) -> List[dict]:
    messages = [{"role": "system", "content": system_prompt}]
    pending_calls: List[Tuple[str, str]] = []
    tool_group_index = 0

    for step in trajectory:
        role = step.get("role")
        content = step.get("content")
        reasoning = step.get("reasoning_content", "")

        if role == "user":
            messages.append({"role": "user", "content": _json_string(content)})
        elif role == "assistant":
            message = {"role": "assistant", "content": _json_string(content)}
            calls = step.get("tools")
            if calls:
                tool_group_index += 1
                tool_calls = []
                pending_calls = []
                for call_index, call in enumerate(calls):
                    call_id = f"call_{tool_group_index:04d}_{call_index:02d}"
                    name = call.get("name", "")
                    tool_calls.append({
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": _json_string(call.get("arguments", "{}")),
                        },
                    })
                    pending_calls.append((call_id, name))
                message["tool_calls"] = tool_calls
            if reasoning:
                message["reasoning_content"] = reasoning
            messages.append(message)
        elif role == "tool":
            # New shape: content is a free-text note, tools holds the results; old shape: content is the list
            responses = list((step.get("tools") if isinstance(content, str) else content) or [])
            if isinstance(content, str) and content:
                responses.append({"name": "", "result": content})
            for response_index, response in enumerate(responses):
                if response_index < len(pending_calls):
                    call_id, name = pending_calls[response_index]
                else:
                    call_id = f"call_{tool_group_index:04d}_{response_index:02d}"
                    name = response.get("name", "")
                message = {
                    "role": "tool",
                    "content": _json_string(response.get("result", "")),
                    "tool_call_id": call_id,
                }
                if name:
                    message["name"] = name
                messages.append(message)
            pending_calls = []

    return messages


def _is_complete_attempt(attempt: dict) -> bool:
    judge = attempt.get("judge") or {}
    decision = judge.get("decision")
    evidence = judge.get("evidence")
    trajectory = judge.get("trajectory") or []
    return (
        isinstance(decision, bool)
        and isinstance(evidence, str)
        and bool(evidence.strip())
        and bool(trajectory)
        and trajectory[-1].get("role") == "assistant"
    )


def _grade_agrees(
    decision: bool,
    grade_score: object,
    grade_success: object = None,
) -> Optional[bool]:
    if isinstance(grade_success, bool):
        return decision == grade_success
    if not isinstance(grade_score, (int, float)):
        return None
    checklist_decision = float(grade_score) >= 1.0 - GRADE_FULL_CREDIT_EPSILON
    return decision == checklist_decision


def _judge_retry_count(attempt: dict) -> int:
    judge = attempt.get("judge") or {}
    explicit_count = judge.get("retry_count")
    if not isinstance(explicit_count, int) or isinstance(explicit_count, bool):
        explicit_count = 0
    trajectory_count = sum(
        1
        for step in (judge.get("trajectory") or [])
        if step.get("role") == "user"
        and "Error attempt:" in str(step.get("content", ""))
        and "Please retry" in str(step.get("content", ""))
    )
    return max(explicit_count, trajectory_count)


def judge_attempt_status(attempt: dict) -> dict:
    """Return the shared all/verified eligibility decision for one judge trace."""
    judge = attempt.get("judge") or {}
    complete = _is_complete_attempt(attempt)
    decision = judge.get("decision")
    grade_score = attempt.get("grade_score")
    grade_success = attempt.get("grade_success")
    grade_agreement = (
        _grade_agrees(decision, grade_score, grade_success)
        if isinstance(decision, bool)
        else None
    )
    mutated = bool(judge.get("mutated"))
    if "mutated" not in judge:
        mutated = judge.get("state_diff") not in (
            None,
            "",
            "No environment state changed.",
        )
    judge_error = judge.get("error") or ""
    retry_count = _judge_retry_count(attempt)
    verified = (
        complete
        and not judge_error
        and not mutated
        and retry_count == 0
        and grade_agreement is True
    )

    reasons = []
    if not complete:
        reasons.append("incomplete")
    if judge_error:
        reasons.append("judge_error")
    if mutated:
        reasons.append("mutation")
    if retry_count:
        reasons.append("retry")
    if grade_agreement is None:
        reasons.append("missing_grade")
    elif not grade_agreement:
        reasons.append("grade_disagreement")

    return {
        "complete": complete,
        "verified": verified,
        "grade_agreement": grade_agreement,
        "mutated": mutated,
        "retry_count": retry_count,
        "judge_error": judge_error,
        "rejection_reasons": reasons,
    }


def _empty_stats() -> dict:
    return {
        "attempts": 0,
        "complete": 0,
        "incomplete": 0,
        "verified": 0,
        "rejected": {
            "judge_error": 0,
            "mutation": 0,
            "retry": 0,
            "missing_grade": 0,
            "grade_disagreement": 0,
        },
    }


def convert_sample_to_judge_sft_rows(
    sample: dict,
    source_file: str,
    *,
    fallback_tools: Optional[List[dict]] = None,
) -> Tuple[List[dict], List[dict], dict]:
    judge_config = sample.get("judge_config") or {}
    system_prompt = judge_config.get("system_prompt") or DEFAULT_SYSTEM_PROMPT
    tools = judge_config.get("tools") or fallback_tools or []
    trajectory_mode = resolve_judge_trajectory_mode(judge_config)
    compression = judge_config.get("trajectory_compression")
    if trajectory_mode == "full":
        compression = None
    elif compression is None:
        compression = {}
    backend = judge_config.get("backend")

    all_rows = []
    verified_rows = []
    stats = _empty_stats()

    turns = list(sample.get("turns") or [])
    if isinstance(sample.get("current_turn"), dict):
        turns.append(sample["current_turn"])

    for turn_index, turn in enumerate(turns):
        for task_index, task in enumerate(turn.get("tasks") or []):
            for attempt_index, attempt in enumerate(task.get("attempts") or []):
                stats["attempts"] += 1
                status = judge_attempt_status(attempt)
                if not status["complete"]:
                    stats["incomplete"] += 1
                    continue

                stats["complete"] += 1
                judge = attempt.get("judge") or {}
                decision = judge["decision"]
                grade_score = attempt.get("grade_score")
                grade_agreement = status["grade_agreement"]
                mutated = status["mutated"]
                retry_count = status["retry_count"]
                judge_error = status["judge_error"]

                row = {
                    "messages": trajectory_to_sft_messages(
                        system_prompt,
                        judge["trajectory"],
                    ),
                    "tools": tools,
                    "metadata": {
                        "source_file": source_file,
                        "sample_id": sample.get("id"),
                        "turn_index": turn_index,
                        "task_index": task_index,
                        "attempt_index": attempt_index,
                        "termination_reason": attempt.get("termination_reason"),
                        "envs": sample.get("envs") or [],
                        "judge_backend": backend,
                        "canonical_judge": backend == "agent",
                        "agent_model": judge_config.get("agent_model"),
                        "model_family": judge_config.get("model_family"),
                        "prompt_version": judge_config.get("prompt_version"),
                        "trajectory_mode": trajectory_mode,
                        "trajectory_compression": compression,
                        "decision": decision,
                        "evidence": judge.get("evidence"),
                        "grade_score": grade_score,
                        "grade_success": attempt.get("grade_success"),
                        "grade_report": attempt.get("grade_report") or {},
                        "grade_agreement": grade_agreement,
                        "judge_mutated_environment": mutated,
                        "judge_retry_count": retry_count,
                        "judge_retry_errors": (
                            judge.get("retry_errors") or []
                        ),
                        "judge_error": judge_error,
                    },
                }
                all_rows.append(row)

                if status["verified"]:
                    verified_rows.append(row)
                    stats["verified"] += 1
                else:
                    if judge_error:
                        stats["rejected"]["judge_error"] += 1
                    if mutated:
                        stats["rejected"]["mutation"] += 1
                    if retry_count:
                        stats["rejected"]["retry"] += 1
                    if grade_agreement is None:
                        stats["rejected"]["missing_grade"] += 1
                    elif not grade_agreement:
                        stats["rejected"]["grade_disagreement"] += 1

    return all_rows, verified_rows, stats


def _write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")


def _merge_stats(target: dict, source: dict) -> None:
    for key in ("attempts", "complete", "incomplete", "verified"):
        target[key] += source[key]
    for key, value in source["rejected"].items():
        target["rejected"][key] += value


def _fallback_tools(sample: dict, environment_config_path: Optional[Path]) -> List[dict]:
    if not environment_config_path:
        return []
    from src.tools.tool_manager import ToolManager

    manager = ToolManager(str(environment_config_path))
    return manager.filter_tools(sample.get("envs") or [])


def export_judge_sft(
    raw_data_folder: Path | str,
    output_dir: Path | str,
    *,
    train_ratio: float = 0.9,
    shuffle: bool = False,
    seed: int = 42,
    environment_config_path: Optional[Path | str] = None,
) -> dict:
    if not 0.0 <= train_ratio <= 1.0:
        raise ValueError("train_ratio must be between 0 and 1")

    raw_data_folder = Path(raw_data_folder)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    environment_config = Path(environment_config_path) if environment_config_path else None

    files = sorted(raw_data_folder.glob("*.json"))
    if shuffle:
        random.Random(seed).shuffle(files)
    split_index = int(len(files) * train_ratio)
    split_files = {"train": files[:split_index], "val": files[split_index:]}

    result_stats: Dict[str, object] = {
        "raw_files": len(files),
        "train_ratio": train_ratio,
        "shuffle": shuffle,
        "seed": seed,
        "splits": {},
    }

    for split, paths in split_files.items():
        all_rows = []
        verified_rows = []
        aggregate = _empty_stats()
        for path in paths:
            sample = json.loads(path.read_text(encoding="utf-8"))
            fallback_tools = []
            if not (sample.get("judge_config") or {}).get("tools"):
                fallback_tools = _fallback_tools(sample, environment_config)
            sample_all, sample_verified, sample_stats = convert_sample_to_judge_sft_rows(
                sample,
                str(path),
                fallback_tools=fallback_tools,
            )
            all_rows.extend(sample_all)
            verified_rows.extend(sample_verified)
            _merge_stats(aggregate, sample_stats)

        _write_jsonl(output_dir / f"judge_all_{split}.jsonl", all_rows)
        _write_jsonl(output_dir / f"judge_verified_{split}.jsonl", verified_rows)
        result_stats["splits"][split] = {
            "files": len(paths),
            "all": len(all_rows),
            "verified": len(verified_rows),
            **aggregate,
        }

    (output_dir / "judge_export_stats.json").write_text(
        json.dumps(result_stats, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result_stats
