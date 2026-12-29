import logging
import json
import os
import subprocess
import sys
import threading
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from dataclasses import dataclass

from src.rewards.grade_runtime import GRADE_TIMEOUT, GradeFCN, compile_grade_fcn, enforceable_timeout
from src.rewards.penalty import calculate_penalty, parse_tool_calls
from src.rewards.tool_reward_rule import compute_tool_reward_rule
from src.tools.tool_parser import get_tool_parser
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("VERL_LOGGING_LEVEL", "WARN"))


def _reward(score=0.0, success=0.0, penalty=0.0, graded=0.0, success_bonus=0.0, grader_error=0.0, **metadata) -> dict:
    return {
        "score": max(0.0, score + success_bonus * success),
        "success": success,
        "penalty": penalty,
        "graded": graded,
        "grader_error": grader_error,
        "grade_reward": score + penalty,
        "length_penalty": penalty,
        **metadata,
    }


@lru_cache(maxsize=256)
def compile_grade_fcn_cache(code: str, timeout: float | None = None) -> GradeFCN:
    """Compile and cache a raw grade function."""
    return compile_grade_fcn(code, execution_timeout=timeout)


def _grade_timeout() -> float | None:
    """Use the in-process deadline only where POSIX signals are supported."""
    return enforceable_timeout(GRADE_TIMEOUT)


def _grade_in_worker(payload: dict) -> dict:
    """Run threaded training rewards on a killable Python main thread."""
    result = subprocess.run(
        [sys.executable, "-m", "src.rewards.grade_worker"],
        # stderr is inherited so the child's grader failures reach the worker log.
        input=json.dumps(payload), text=True, stdout=subprocess.PIPE, timeout=GRADE_TIMEOUT, check=True,
        cwd=Path(__file__).resolve().parents[2],
        # One hash seed for every grading, so set-order-dependent graders score identical rollouts alike.
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    return json.loads(result.stdout)


def get_state(extra_info: dict, key: str = "rollout_state") -> dict:
    """Load one environment-state mapping from reward metadata."""
    state = to_JSON(extra_info.get(key, {}))
    if not isinstance(state, dict):
        return {}
    return {env: to_JSON(cfg) for env, cfg in state.items()}


def get_grade_states(extra_info: dict) -> tuple[dict, dict]:
    """Return initial state and a full final state from sparse rollout output."""
    initial_state = get_state(extra_info, "initial_state")
    final_state = deepcopy(initial_state)
    final_state.update(get_state(extra_info))
    return initial_state, final_state


def has_complete_rollout_state(extra_info: dict) -> bool:
    """Whether host-recorded rollout_state covers every opening environment."""
    if not isinstance(extra_info, dict) or "rollout_state" not in extra_info:
        return False
    state = to_JSON(extra_info.get("rollout_state"))
    if not isinstance(state, dict):
        return False
    initial = to_JSON(extra_info.get("initial_state") or {})
    return not isinstance(initial, dict) or set(initial) <= set(state)


@dataclass(frozen=True)
class AttemptEvidence:
    initial_state: dict
    final_state: dict
    events: list
    final_reply: str
    provenance: str
    completeness: str
    backend: str
    protocol_version: int = 1


def parse_attempt_evidence(extra_info, solution_str, tool_format="qwen3", strict_evidence=False):
    host = "executed_trajectory" in extra_info
    present = has_complete_rollout_state(extra_info)
    if strict_evidence and (not host or not present):
        raise ValueError("strict evidence requires executed_trajectory and rollout_state")
    events = extra_info["executed_trajectory"] if host else get_tool_parser(tool_format).reconstruct_trajectory(solution_str)
    if not isinstance(events, list):
        raise ValueError("executed_trajectory must be a list")
    initial, final = get_grade_states(extra_info)
    return AttemptEvidence(initial, final, events, solution_str,
                           "host_executed" if host else "legacy_reconstructed",
                           "missing_rollout_state" if not present else "no_op" if initial == final and not events else "complete",
                           "bound_fcn" if extra_info.get("grade_fcn") else "legacy_rule")


def compute_tool_reward_fcn(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    trace_weight: float = 0.5,
    state_weight: float = 0.5,
    success_bonus: float = 0.0,
    tool_format: str = "qwen3",
    length_tolerance_ratio: float = 0.0,
    apply_penalty: bool = True,
    strict_evidence: bool = False,
    use_shaped_reward: bool = False,
    include_grade_digest: bool = False,
    **kwargs,
) -> dict:
    """Compute reward for tool agent loop using function-based method."""
    extra_info = extra_info or {}
    code = extra_info.get("grade_fcn") or ""
    metadata = dict(evidence_provenance="host_executed" if "executed_trajectory" in extra_info else "legacy_reconstructed",
                    state_completeness="missing_rollout_state", grader_backend="bound_fcn" if code else "legacy_rule",
                    error_category="none")
    try:
        evidence = parse_attempt_evidence(extra_info, solution_str, tool_format, strict_evidence)
        metadata["state_completeness"] = evidence.completeness
    except Exception:
        return _reward(grader_error=1.0, **{**metadata, "error_category": "runtime_error"})
    if not code:
        rule = compute_tool_reward_rule(
            data_source,
            solution_str,
            ground_truth,
            extra_info,
            trace_weight=trace_weight,
            state_weight=state_weight,
            tool_format=tool_format,
            length_tolerance_ratio=length_tolerance_ratio,
            apply_penalty=apply_penalty,
            **kwargs,
        )
        return _reward(
            score=rule["score"],
            success=float(rule["trace_score"] == 1.0 and rule["state_score"] == 1.0),
            penalty=rule["penalty"],
            graded=0.0,
            success_bonus=success_bonus,
            **metadata,
        )

    try:
        # A bound grader must see the host-captured terminal state. Treating a
        # missing rollout_state as final==initial silently turns stateful
        # failures into valid zero-information training examples.
        if evidence.completeness == "missing_rollout_state":
            return _reward(graded=0.0, grader_error=0.0,
                           **{**metadata, "error_category": "missing_rollout_state"})
        if threading.current_thread() is not threading.main_thread():
            # asyncio.to_thread cannot use SIGALRM, and cancelling an executor
            # future leaves its Python code running. A spawned interpreter has
            # a hard wall deadline; subprocess.run kills and reaps it on expiry.
            return _grade_in_worker({
                "data_source": data_source, "solution_str": solution_str,
                "ground_truth": ground_truth,
                # The graded path reads only these fields, not the rollout transcript.
                "extra_info": {key: extra_info[key] for key in ("grade_fcn", "initial_state", "rollout_state", "executed_trajectory")
                               if key in extra_info},
                "trace_weight": trace_weight, "state_weight": state_weight,
                "success_bonus": success_bonus, "tool_format": tool_format,
                "length_tolerance_ratio": length_tolerance_ratio,
                "apply_penalty": apply_penalty,
                "strict_evidence": strict_evidence,
                "use_shaped_reward": use_shaped_reward,
                "include_grade_digest": include_grade_digest,
                **kwargs,
            })
        grade_fcn = compile_grade_fcn_cache(code, _grade_timeout())
        trajectory = evidence.events
        initial_state, final_state = evidence.initial_state, evidence.final_state
        report = grade_fcn.evaluate(trajectory, initial_state, final_state)
        if report.error:
            # Keep crashes distinguishable from timeouts. graded=0 marks an
            # invalid result that the Slime adapter excludes from learning.
            logger.warning(f"⚠️ compute_tool_reward_fcn: grade function failed: {report.error}")
            return _reward(grader_error=0.0 if report.timed_out else 1.0,
                           **{**metadata, "error_category": "timeout" if report.timed_out else "runtime_error"})

        penalty = 0.0
        if apply_penalty:
            gt_calls = to_JSON(ground_truth)
            sol_calls, n_fail = parse_tool_calls(solution_str, tool_format)
            penalty = calculate_penalty(
                len(sol_calls), len(gt_calls) if isinstance(gt_calls, list) else 0, n_fail, length_tolerance_ratio
            )

        base_reward = float(report.shaped_reward if use_shaped_reward else report.reward)
        collateral_passed = float(report.collateral.get("passed", True))
        constraints_passed = float(all(c["passed"] for c in report.constraints)) if report.constraints else 1.0
        subgoal_pass_rate = (
            sum(1 for s in report.subgoals if s["passed"]) / len(report.subgoals)
            if report.subgoals else 0.0
        )
        delivery_passed = float(report.delivery["passed"]) if report.delivery else 1.0
        if include_grade_digest:
            metadata["grade_report_sha256"] = report.evidence_digest()

        return _reward(
            score=base_reward - penalty,
            success=float(report.success),
            penalty=penalty,
            graded=1.0,
            success_bonus=success_bonus,
            coarse_reward=float(report.reward),
            shaped_reward=float(report.shaped_reward),
            collateral_passed=collateral_passed,
            constraints_passed=constraints_passed,
            subgoal_pass_rate=subgoal_pass_rate,
            delivery_passed=delivery_passed,
            **metadata,
        )
    except Exception as e:
        logger.warning(f"⚠️ compute_tool_reward_fcn failed: {e}")
        category = "timeout" if isinstance(e, (subprocess.TimeoutExpired, TimeoutError)) else "worker_error" if isinstance(e, (subprocess.CalledProcessError, json.JSONDecodeError)) else "runtime_error"
        return _reward(grader_error=float(category != "timeout"), **{**metadata, "error_category": category})
