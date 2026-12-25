"""Isolated blind rollouts and business-state collision witnesses."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Literal

from src.gen.grade_gen.helpers import _gg_records, _gg_stable
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


@dataclass
class BlindAttempt:
    sample_index: int
    executed_trajectory: list[dict]
    final_state: dict
    final_reply: str
    termination_reason: str
    tool_error_count: int


@dataclass
class StateDivergence:
    env: str
    collection: str
    record_id: str
    field: str
    reference_value: object
    blind_value: object
    kind: Literal['value_diff', 'extra_record', 'missing_record', 'extra_field']


@dataclass
class CollisionVerdict:
    sample_index: int
    classification: Literal['consensus', 'observability_stall', 'authentic_hard_negative', 'valid_alternative', 'request_ambiguity', 'unverified']
    divergences: list[StateDivergence]
    reason: str
    target_check_ids: list[str] = field(default_factory=list)


@dataclass
class CollisionReport:
    num_samples: int
    consensus_count: int = 0
    stall_count: int = 0
    hard_negatives: list[dict] = field(default_factory=list)
    valid_alternatives: list[dict] = field(default_factory=list)
    ambiguities: list[dict] = field(default_factory=list)
    verdicts: list[CollisionVerdict] = field(default_factory=list)
    observability_warning: bool = False


def compute_state_divergences(initial_state, reference_final, blind_final):
    """Compare record business fields, excluding volatile fields and append-only logs."""
    result = []
    for env in sorted(set(reference_final) | set(blind_final)):
        ref, blind = _gg_records(reference_final.get(env)), _gg_records(blind_final.get(env))
        for collection in sorted(set(ref) | set(blind)):
            left, right = ref.get(collection, {}), blind.get(collection, {})
            for key in sorted(set(left) | set(right)):
                a = _gg_stable(left[key]) if key in left else None
                b = _gg_stable(right[key]) if key in right else None
                if a is None or b is None:
                    result.append(StateDivergence(env, collection, str(key), '*', a, b,
                                                 'extra_record' if a is None else 'missing_record'))
                    continue
                for name in sorted(set(a) | set(b)):
                    if name not in a or name not in b or a[name] != b[name]:
                        result.append(StateDivergence(env, collection, str(key), name, a.get(name), b.get(name),
                                                     'extra_field' if name not in a else 'value_diff'))
    return result


def tool_actions(trajectory):
    """Compare actual calls, not transport IDs, tool responses or private reasoning."""
    return [{'tool': event['name'], 'arguments': event['arguments']} for event in normalize_trajectory(trajectory)
            if event['name'] != FINAL_REPLY]


def detect_observability_stall(attempts, initial_state):
    """Detect unanimous lack of progress with tool errors, repeated calls, or truncation (excluding infra solver errors)."""
    valid_attempts = [a for a in attempts if a.termination_reason != 'solver_error']
    def stalled(attempt):
        calls = [json.dumps(call, sort_keys=True) for call in tool_actions(attempt.executed_trajectory)]
        return (not compute_state_divergences(initial_state, initial_state, attempt.final_state)
                and (attempt.tool_error_count > 0 or len(calls) != len(set(calls))
                     or attempt.termination_reason in {'max_turns', 'max_steps', 'max_step', 'repeated_failure', 'truncated', 'timeout'}))
    return bool(valid_attempts) and all(stalled(attempt) for attempt in valid_attempts)


ADJUDICATION_RULES = (
    "reference_value is the verified reference trajectory's final state; blind_value is the blind solver's final state. "
    "A missing_record with blind_value: null means the blind solver omitted a record the reference created. "
    "If the only difference is a swap of tool-allocated sequential IDs because otherwise identical independent "
    "records were created in a different order, classify it as valid_alternative, never request_ambiguity. "
    "Use request_ambiguity only when the request leaves a required user-owned choice unspecified or contradicts itself. "
    "Misreading public rules, failing to reconcile public records, or abstaining prematurely are solver errors "
    "(authentic_hard_negative), not ambiguity."
)


def build_adjudication_prompt(request, divergences, blind_attempt, *, checks=None, history='', reference=()):
    return json.dumps({'request': request, 'divergences': [asdict(d) for d in divergences],
                       'final_reply': blind_attempt.final_reply,
                       'history': history, 'blind_calls': tool_actions(blind_attempt.executed_trajectory),
                       'reference_calls': tool_actions(reference),
                       **({'checks': checks} if checks is not None else {}),
                       'rules': ADJUDICATION_RULES,
                       'classifications': ['authentic_hard_negative', 'valid_alternative', 'request_ambiguity', 'unverified'],
                       'output': {'classification': '', 'reason': '', 'target_check_ids': []}}, ensure_ascii=False)


async def run_blind_collision(request, initial_state, reference_final, reference_trajectory, *,
                              solver_fn, adjudicator_fn, num_samples=2, envs=None):
    if num_samples < 1:
        raise ValueError('num_samples must be positive')
    async def solve(index):
        try:
            value = await solver_fn(index, request, deepcopy(initial_state))
            return value if isinstance(value, BlindAttempt) else BlindAttempt(**value)
        except Exception:
            return BlindAttempt(index, [], deepcopy(initial_state), '', 'solver_error', 1)
    attempts = await asyncio.gather(*(solve(i) for i in range(num_samples)))
    report = CollisionReport(num_samples)
    requires_progress = bool(compute_state_divergences(initial_state, initial_state, reference_final))
    reference_calls = tool_actions(reference_trajectory)
    for attempt in attempts:
        diffs = compute_state_divergences(initial_state, reference_final, attempt.final_state)
        classification, reason, ids = 'unverified', '', []
        if attempt.termination_reason in {'solver_error', 'error'}:
            reason = 'Blind solver failed.'
        elif requires_progress and detect_observability_stall([attempt], initial_state):
            classification = 'observability_stall'
            report.stall_count += 1
        elif attempt.termination_reason not in {'assistant_final', 'completed'}:
            reason = 'Incomplete blind rollout.'
        elif not diffs and tool_actions(attempt.executed_trajectory) == reference_calls:
            classification = 'consensus'
            report.consensus_count += 1
        else:
            try:
                verdict = await adjudicator_fn(request, diffs, attempt, reference_trajectory)
                verdict = asdict(verdict) if isinstance(verdict, CollisionVerdict) else verdict
                classification = verdict['classification']
                if classification not in {'authentic_hard_negative', 'valid_alternative', 'request_ambiguity', 'unverified'}:
                    classification = 'unverified'
                reason, ids = verdict.get('reason', ''), verdict.get('target_check_ids', [])
                if not isinstance(reason, str) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    classification, reason, ids = 'unverified', 'Invalid adjudication fields.', []
            except Exception:
                classification, reason = 'unverified', 'Adjudication failed.'
        report.verdicts.append(CollisionVerdict(attempt.sample_index, classification, diffs, reason, ids))
        bucket = {'authentic_hard_negative': report.hard_negatives, 'valid_alternative': report.valid_alternatives,
                  'request_ambiguity': report.ambiguities}.get(classification)
        if bucket is not None:
            bucket.append({**asdict(attempt), 'source': 'blind_collision', 'divergences': [asdict(d) for d in diffs],
                           'classification': classification, 'reason': reason, 'target_check_ids': ids})
    # Truncation alone, a single solver mistake or an infrastructure error cannot veto Design.
    report.observability_warning = (report.stall_count == num_samples >= 2 and all(
        attempt.tool_error_count > 0 or attempt.termination_reason == 'repeated_failure' for attempt in attempts
    ))
    return report
