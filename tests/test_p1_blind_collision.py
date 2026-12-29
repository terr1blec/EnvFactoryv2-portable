import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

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
    # A single witness is diagnostic only and cannot discard a valid task.
    async def solve(index, request, initial):
        return BlindAttempt(index, [], initial, "", "max_step", 1)
    no_adjudication = AsyncMock(return_value={"classification": "request_ambiguity"})
    report = asyncio.run(run_blind_collision("schedule", state(0), state(1), [], solver_fn=solve,
                                             adjudicator_fn=no_adjudication, num_samples=1))
    assert not report.observability_warning and report.stall_count == 1
    no_adjudication.assert_not_awaited()
    report, _ = run([state(0), state(0)], state(0), errors=2)
    assert not report.observability_warning


@pytest.mark.parametrize("positive", [True, False])
async def test_same_state_blind_trace_is_replayed_and_independently_labeled(monkeypatch, positive):
    from src.gen.grade_gen import contrast
    from src.gen.query_gen.run import QueryGen
    from src.gen.query_gen.query import Judge, Task
    from src.tools.tool_parser import ResponsesToolParser

    trajectory = [{"role": "assistant", "tools": [{"name": "read", "arguments": {"page": 2}}]},
                  {"role": "tool", "tools": [{"name": "read", "result": "ok"}]},
                  {"role": "assistant", "content": "Done"}]
    attempt = BlindAttempt(0, trajectory, state(1), "Done", "assistant_final", 0)
    label = "valid_alternative" if positive else "authentic_hard_negative"
    report = await run_blind_collision("schedule", state(0), state(1), [], num_samples=1,
        solver_fn=AsyncMock(return_value=attempt), adjudicator_fn=AsyncMock(return_value={"classification": label}))
    assert report.consensus_count == 0
    task = Task(query="schedule", spec=SimpleNamespace(checks=[SimpleNamespace(id=k) for k in ("a", "b")]))
    samples = report.valid_alternatives if positive else report.hard_negatives
    edit, = QueryGen._blind_edits(task, samples, positive=positive)
    gen = SimpleNamespace(template=SimpleNamespace(tool_parser=ResponsesToolParser()),
                          backward_judge_agent=SimpleNamespace(name="Judge"))
    ctx = SimpleNamespace(id="blind", turns=[], current_turn=SimpleNamespace(init_state=state(0)))
    replay = Mock(return_value="")
    monkeypatch.setattr(contrast.execute, "replay_attempt", replay)
    async def judge(*args, attempt, **kwargs):
        assert attempt.trajectory == trajectory
        attempt.judge = Judge(decision=positive, request_satisfied=positive, check_results={"a": True, "b": positive})
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    case = await contrast.execute_contrast_case(gen, ctx, task, case_id="blind_1", edit=edit,
        provenance="alternative" if positive else "near_miss", target_check_ids=["a", "b"], instruction="")
    replay.assert_called_once()
    assert case["executor"] == "blind_rollout" and case["judge_decision"] is positive
    assert case["target_check_ids"] == (["a", "b"] if positive else ["b"])


def test_blind_edits_drop_adjudicator_check_ids_unknown_to_task():
    from src.gen.query_gen.run import QueryGen
    from src.gen.query_gen.query import Task

    task = Task(query="schedule", spec=SimpleNamespace(checks=[SimpleNamespace(id="known")]))
    sample = {
        "sample_index": 0,
        "executed_trajectory": [{"role": "assistant", "tools": [{"name": "read", "arguments": {}}]}],
        "final_reply": "Done",
        "target_check_ids": ["hallucinated", "known"],
    }
    edit, = QueryGen._blind_edits(task, [sample], positive=False)
    assert edit["target_check_ids"] == ["known"]


def test_blind_positive_edit_covers_declared_route_even_without_target_ids():
    from src.gen.query_gen.run import QueryGen
    from src.gen.query_gen.query import Task

    task = Task(
        query="read the record",
        spec=SimpleNamespace(checks=[SimpleNamespace(id="report")]),
        construction={"evidence": {"report": {"binding": {
            "supported_variations": [{
                "id": "alternate_read",
                "kind": "representation",
                "description": "Read the record another documented way.",
                "sources": [{"kind": "tool", "tool": "read"}],
            }],
        }}}},
    )
    sample = {
        "sample_index": 0,
        "executed_trajectory": [{"role": "assistant", "tools": [{"name": "read", "arguments": {}}]}],
        "final_reply": "Done",
        "target_check_ids": [],
    }
    edit, = QueryGen._blind_edits(task, [sample], positive=True)
    assert edit["covers"] == ["report/alternate_read"]


@pytest.mark.asyncio
async def test_contrast_admits_blind_negative_flipped_to_positive_by_backward_judge(monkeypatch):
    from src.gen.grade_gen import contrast
    from src.gen.query_gen.query import Attempt, Judge, Task
    from src.gen.task_contract import TaskCheck, TaskSpec
    from src.tools.tool_parser import ResponsesToolParser

    ref_traj = [{"role": "assistant", "tools": [{"name": "env_write", "arguments": {"v": 1}}]},
                {"role": "tool", "tools": [{"name": "env_write", "result": "ok"}]},
                {"role": "assistant", "content": "Done"}]
    blind_traj = [{"role": "assistant", "tools": [{"name": "env_write", "arguments": {"v": 2}}]},
                  {"role": "tool", "tools": [{"name": "env_write", "result": "ok"}]},
                  {"role": "assistant", "content": "Done alt"}]
    ref_attempt = Attempt(
        trajectory=ref_traj, final_state=state(1), state_diff="ref",
        termination_reason="assistant_final",
        judge=Judge(decision=True, request_satisfied=True, check_results={"a": True}),
    )
    task = Task(
        query="schedule",
        spec=TaskSpec("schedule", "reason", [], [TaskCheck("a", "subgoal", "done", "state", "miss")]),
        reference=ref_attempt,
        construction={"tool_calls": [{"id": "s1", "tool": "env_write", "arguments": {"v": 1}}],
                      "reference_reply": "Done", "evidence": {}},
    )
    gen = SimpleNamespace(
        template=SimpleNamespace(tool_parser=ResponsesToolParser()),
        backward_judge_agent=SimpleNamespace(name="Judge"),
        contrast_agent=SimpleNamespace(name="Contrast"),
        logger=SimpleNamespace(logger=SimpleNamespace(info=lambda *a: None, warning=lambda *a: None)),
    )
    ctx = SimpleNamespace(id="blind", turns=[], current_turn=SimpleNamespace(init_state=state(0)), assistant_tools=[])
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *a, **k: {"algorithm": "sha256", "digest": "0" * 64})
    monkeypatch.setattr(contrast, "plan_edits", AsyncMock(return_value={"near_misses": {}, "variations": [], "rejected": {}}))
    monkeypatch.setattr(contrast.execute, "replay_attempt", Mock(return_value=""))

    async def judge(*args, attempt, **kwargs):
        attempt.judge = Judge(decision=True, request_satisfied=True, check_results={"a": True})

    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    ext_neg = {
        "claim": "Adjudicator thought this failed",
        "target_check_ids": ["a"],
        "tool_calls": [{"id": "b0", "tool": "env_write", "arguments": {"v": 2}}],
        "reply": "Done alt",
        "blind_sample": {"executed_trajectory": blind_traj, "final_state": state(2), "termination_reason": "assistant_final"},
    }
    await contrast.build_contrast_cases(gen, ctx, task, external_negatives=[ext_neg])
    admitted = [c for c in task.construction["cases"] if c.get("executor") == "blind_rollout"]
    assert len(admitted) == 1
    assert admitted[0]["provenance"] == "alternative"
    assert admitted[0]["judge_decision"] is True and admitted[0]["request_satisfied"] is True
    assert admitted[0]["blind_adjudicator_disagreed"] is True


def test_is_write_tool_call_recognizes_read_verbs_and_case_insensitive_env_prefix():
    from src.gen.query_gen.execute import _is_write_tool_call

    assert _is_write_tool_call("commutecheck_read_commute_time", env_names=["CommuteCheck"]) is False
    assert _is_write_tool_call("desk_fetch_summary", env_names=["Desk"]) is False
    assert _is_write_tool_call("desk_inspect_ledger", env_names=["Desk"]) is False
    assert _is_write_tool_call("desk_create_record", env_names=["Desk"]) is True


def test_blocker_shared_scope():
    turn = SimpleNamespace(init_state=state(0), tasks=[SimpleNamespace(construction={
        'hard_blocks': [{'design': 'specific', 'category': 'unsupported', 'evidence': 'PortfolioBook'}]})])
    record = {}
    blockers = _collect_route_blockers(turn, record)
    assert blockers[0]['evidence']['design'] == 'specific'
    next_record = {'typed_route_blockers': blockers, 'round': 1}
    assert _collect_route_blockers(turn, next_record) == blockers
    assert len(blockers) == 1
