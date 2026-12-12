"""Convert agent-as-judge trajectories into tool-use SFT JSONL.

Two sources feed the same output schema ({"messages", "tools", "meta_info"}):
- EnvGen: one final verdict per environment, read from the configured EnvGen judges folder.
- QueryGen: one verdict per judged attempt, read from raw query sample .json files
  under one or more --data-dir directories.

Every row's meta_info carries "source": "EnvGen" | "QueryGen".
"""

import argparse
import json
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

from src.data.process_data import _write_jsonl, turns_with_phases, unlocked_envs
from src.gen.env_gen.prompts import AGENT_JUDGE_PROMPT as ENVGEN_AGENT_JUDGE_PROMPT
from src.gen.query_gen.prompts import JUDGE_AGENT_PROMPT as QUERYGEN_AGENT_JUDGE_PROMPT
from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_manager import ToolManager
from src.utils.query_sample import load_query_sample, query_sample_paths, selected_task_turn

# =============================================================================
# Shared
# =============================================================================

GRADE_FULL_CREDIT_EPSILON = 1e-6
ROOT = Path(__file__).resolve().parents[2]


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


# =============================================================================
# EnvGen (<judge_folder>/<env_name>.json)
# =============================================================================


def build_envgen_tools(tool_manager: ToolManager, env_name: str) -> List[dict]:
    return tool_manager.filter_tools([env_name])


def convert_envgen_judge_file(
    env_name: str,
    env_info: dict,
    judges_dir: Path,
    tool_manager: ToolManager,
) -> List[dict]:
    judge_path = judges_dir / f"{env_name}.json"
    if not judge_path.exists():
        return []

    judge_data = json.loads(judge_path.read_text(encoding="utf-8"))
    if judge_data.get("registered") is not True:
        return []
    tools = build_envgen_tools(tool_manager, env_name)
    # Rubric + guidelines now live in the recorded user turn; the system prompt is general
    system_prompt = ENVGEN_AGENT_JUDGE_PROMPT.strip()

    rows = []
    for scenario in judge_data.get("scenarios") or []:
        if not scenario.get("checklist_items") or not scenario.get("tool_ledger"):
            continue
        trajectory = scenario.get("trajectory") or []
        if not trajectory or trajectory[-1].get("role") != "assistant":
            continue

        decision = scenario.get("decision")
        if decision is not True:
            continue

        rows.append({
            "messages": trajectory_to_sft_messages(system_prompt, trajectory),
            "tools": tools,
            "meta_info": {
                "source": "EnvGen",
                "env_name": env_name,
                "mode": env_info.get("mode"),
                "decision": decision,
                "teacher": "DeepSeek-V4-Flash",
            },
        })

    return rows


def collect_envgen_rows(environment_config_path: Path, judges_dir: Path) -> List[dict]:
    if not environment_config_path.exists() or not judges_dir.exists():
        return []

    env_config = json.loads(environment_config_path.read_text(encoding="utf-8"))
    tool_manager = ToolManager(str(environment_config_path), check_determinism=False)

    rows = []
    for env_name, env_info in env_config.items():
        rows.extend(convert_envgen_judge_file(env_name, env_info, judges_dir, tool_manager))
    return rows


# =============================================================================
# QueryGen (current nested query samples)
# =============================================================================

def resolve_judge_trajectory_mode(judge_config: dict) -> str:
    """Return the configured trajectory rendering mode."""
    mode = judge_config.get("trajectory_mode")
    return mode if mode in ("full", "ajbench") else "full"


def _judge_terminated_cleanly(judge: dict) -> bool:
    """Whether the judge committed to a verdict rather than being cut off mid-deliberation.

    "max_step" is allowed through alongside "assistant_final": exhausting the step
    budget still ends on a closing turn, and a verdict reached under time pressure is
    a verdict. "missing_verdict" and "error" are not. The trailing structural check
    covers traces written before ``termination_reason`` existed, and doubles as the
    guarantee the reason alone cannot give -- that the trace ends on the judge's words.
    """
    reason = judge.get("termination_reason")
    if reason and reason not in ("assistant_final", "max_step"):
        return False
    trajectory = judge.get("trajectory") or []
    return bool(trajectory) and trajectory[-1].get("role") == "assistant"


def _is_complete_attempt(attempt: dict) -> bool:
    judge = attempt.get("judge") or {}
    decision = judge.get("decision")
    evidence = judge.get("evidence")
    return (
        isinstance(decision, bool)
        and isinstance(evidence, str)
        and bool(evidence.strip())
        and _judge_terminated_cleanly(judge)
    )


def _grade_agrees(
    decision: bool,
    grade_score: object,
    grade_success: object = None,
) -> Optional[bool]:
    if isinstance(grade_success, bool):
        return decision == grade_success
    if type(grade_score) not in (int, float) or not 0 <= grade_score <= 1:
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
    judge_error = judge.get("error") or ""
    retry_count = _judge_retry_count(attempt)
    verified = (
        complete
        and not judge_error
        and retry_count == 0
        and grade_agreement is True
    )

    reasons = []
    if not complete:
        reasons.append("incomplete")
    if judge_error:
        reasons.append("judge_error")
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
        "retry_count": retry_count,
        "judge_error": judge_error,
        "rejection_reasons": reasons,
    }


def _fallback_tools(sample: dict, tool_manager: Optional[ToolManager]) -> List[dict]:
    if tool_manager is None:
        return []
    return tool_manager.filter_tools(sample.get("envs") or [], exporter_version=1)


def convert_querygen_sample_to_rows(
    sample: dict,
    *,
    fallback_tools: Optional[List[dict]] = None,
    tool_manager: Optional[ToolManager] = None,
) -> List[dict]:
    judge_config = sample.get("judge_config") or {}
    system_prompt = judge_config.get("system_prompt") or QUERYGEN_AGENT_JUDGE_PROMPT
    configured_tools = judge_config.get("tools")

    rows = []
    turns = turns_with_phases(sample)
    if isinstance(sample.get("current_turn"), dict):
        turns.append((sample["current_turn"], []))

    for turn, phases in turns:
        if not selected_task_turn(sample, turn):
            continue
        if configured_tools:
            tools = configured_tools
            envs = sample.get("envs") or []
        elif tool_manager is not None:
            envs = unlocked_envs(phases, turn, turn.get("init_state") or {})
            tools = None
        else:
            envs = sample.get("envs") or []
            tools = fallback_tools or []
        for task in turn.get("tasks") or []:
            exporter_version = task_schema_exporter_version(task)
            task_tools = (tool_manager.filter_tools(envs, exporter_version=exporter_version)
                          if tool_manager is not None and not configured_tools else tools)
            attempt = task.get("reference")
            if not isinstance(attempt, dict):
                continue
            status = judge_attempt_status(attempt)
            if not status["verified"]:
                continue

            judge = attempt.get("judge") or {}
            rows.append({
                "messages": trajectory_to_sft_messages(system_prompt, judge["trajectory"]),
                "tools": task_tools,
                "meta_info": {
                    "schema_exporter_version": exporter_version,
                    "source": "QueryGen",
                    "envs": envs,
                    "decision": judge["decision"],
                    "teacher": "DeepSeek-V4-Flash",
                },
            })

    return rows


def collect_querygen_rows(data_dirs: List[str], environment_config_path: Optional[Path]) -> List[dict]:
    tool_manager = (
        ToolManager(str(environment_config_path), check_determinism=False)
        if environment_config_path and environment_config_path.exists()
        else None
    )

    rows = []
    for data_dir in data_dirs:
        data_dir = Path(data_dir)
        if not data_dir.exists():
            continue
        for path in query_sample_paths(data_dir):
            sample = load_query_sample(path)
            manager = tool_manager
            registry = sample.get("environment_config_path")
            owns_manager = registry and (not environment_config_path or
                                        Path(registry).resolve() != environment_config_path.resolve())
            if owns_manager:
                manager = ToolManager(registry, check_determinism=False)
            try:
                fallback_tools = []
                if not (sample.get("judge_config") or {}).get("tools"):
                    fallback_tools = _fallback_tools(sample, manager)
                rows.extend(convert_querygen_sample_to_rows(
                    sample,
                    fallback_tools=fallback_tools,
                    tool_manager=manager,
                ))
            finally:
                if owns_manager:
                    manager.shutdown()
    return rows


# =============================================================================
# CLI
# =============================================================================

def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment-config-path", default="configs/environment_config.json")
    parser.add_argument("--judges-dir", help="EnvGen verdict folder; defaults to judge_folder in configs/gen/env_gen.yaml.")
    parser.add_argument(
        "--data-dir", nargs="+", default=["tasks"],
        help="One or more QueryGen task roots or raw sample directories to process (default: tasks).",
    )
    parser.add_argument("--output-path", default="data/sft/judge_sft.jsonl")
    return parser.parse_args(argv)


def export_judge_sft(
    *,
    environment_config_path: Path | str = "configs/environment_config.json",
    judges_dir: Path | str | None = None,
    data_dirs: Optional[List[str]] = None,
    output_path: Path | str = "data/sft/judge_sft.jsonl",
) -> dict:
    if judges_dir is None:
        config = yaml.safe_load((ROOT / "configs/gen/env_gen.yaml").read_text(encoding="utf-8"))
        judges_dir = Path(config["judge_folder"])
        if not judges_dir.is_absolute():
            judges_dir = ROOT / judges_dir
    environment_config_path = Path(environment_config_path)
    judges_dir = Path(judges_dir)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    envgen_rows = collect_envgen_rows(environment_config_path, judges_dir)
    querygen_rows = collect_querygen_rows(data_dirs or [], environment_config_path)

    all_rows = envgen_rows + querygen_rows
    _write_jsonl(output_path, all_rows)

    return {
        "rows": len(all_rows),
        "envgen_rows": len(envgen_rows),
        "querygen_rows": len(querygen_rows),
    }


def main():
    args = parse_args()
    stats = export_judge_sft(
        environment_config_path=args.environment_config_path,
        judges_dir=args.judges_dir,
        data_dirs=args.data_dir,
        output_path=args.output_path,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
