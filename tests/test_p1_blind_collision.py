import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.gen.query_gen.blind_collision import BlindAttempt, compute_state_divergences, run_blind_collision
from src.gen.query_gen.evolve import _collect_route_blockers


def state(value):
    return {'calendar': {'events': [{'id': '1', 'time': value}]}}


def run(finals, reference, labels=(), errors=0):
    async def solve(index, request, initial):
        return BlindAttempt(index, [], finals[index], 'done', 'assistant_final', errors)
    judge = AsyncMock(side_effect=[{'classification': label} for label in labels])
    report = asyncio.run(run_blind_collision('schedule', state(0), reference, [], solver_fn=solve,
                                             adjudicator_fn=judge, num_samples=len(finals)))
    return report, judge


def test_consensus_no_judge():
    report, judge = run([state(1), state(1)], state(1))
    assert report.consensus_count == 2
    judge.assert_not_called()


def test_time_ambiguity_and_negative():
    report, _ = run([state(2), state(3)], state(1), ['request_ambiguity', 'authentic_hard_negative'])
    assert len(report.ambiguities) == len(report.hard_negatives) == 1
    assert report.hard_negatives[0]['source'] == 'blind_collision'


def test_receiver_alternative():
    extra = state(1)
    extra['calendar']['events'].append({'id': '2', 'time': 1})
    assert compute_state_divergences(state(0), state(1), extra)[0].kind == 'extra_record'
    report, _ = run([extra], state(1), ['valid_alternative'])
    assert report.valid_alternatives[0]['final_state'] == extra
    assert 'executed_trajectory' in report.valid_alternatives[0]


def test_stall_and_noop():
    report, _ = run([state(0), state(0)], state(1), errors=2)
    assert report.observability_warning
    report, _ = run([state(0), state(0)], state(0), errors=2)
    assert not report.observability_warning


def test_blocker_shared_scope():
    turn = SimpleNamespace(init_state=state(0), tasks=[SimpleNamespace(construction={
        'hard_blocks': [{'design': 'specific', 'category': 'unsupported', 'evidence': 'PortfolioBook'}]})])
    record = {}
    blockers = _collect_route_blockers(turn, record)
    assert blockers[0]['evidence']['design'] == 'specific'
    next_record = {'typed_route_blockers': blockers, 'round': 1}
    assert _collect_route_blockers(turn, next_record) == blockers
    assert len(blockers) == 1
