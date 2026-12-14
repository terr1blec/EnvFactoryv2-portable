import asyncio
import time
from unittest.mock import AsyncMock

import pytest

from src.gen import BATCH_SOFT_DEADLINE
from src.gen.query_gen import design, evolve, execute, review
from src.gen.query_gen.prompts import REVIEW_AGENT_PROMPT
from src.gen.query_gen.run import QueryGen
from src.gen.query_gen.value_grounding import value_grounding_feedback
from src.gen.scen_gen.world_difficulty import assess_world_difficulty
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from test_pr1_propose_review_efficiency import evidence, item
from test_task_evolution import DEPTH, _setup


@pytest.fixture
def deadline():
    token = BATCH_SOFT_DEADLINE.set(None)
    try:
        yield lambda seconds: BATCH_SOFT_DEADLINE.set(time.monotonic() + seconds)
    finally:
        BATCH_SOFT_DEADLINE.reset(token)


@pytest.mark.parametrize("stage", [evolve.evolve, evolve.evolve_round])
async def test_expired_round_skips_design(stage, deadline, monkeypatch):
    gen, context, parent = _setup()
    proposal = AsyncMock()
    monkeypatch.setattr(design, "evolve_design", proposal)
    deadline(-1)
    assert await stage(gen, context, parent) is parent
    assert parent.construction["evolution"]["outcome"] == "skipped_soft_deadline"
    proposal.assert_not_awaited()


@pytest.mark.parametrize("external", [False, True], ids=["soft-timeout", "external-cancel"])
async def test_interrupted_round_restores_parent(deadline, monkeypatch, external):
    gen, context, parent = _setup()
    entered = asyncio.Event()

    async def construct(context, **kwargs):
        if not kwargs:
            return parent
        context.current_turn.best_task = None
        entered.set()
        await asyncio.Future()

    gen.construct_task = construct
    gen._grade_for_commit = AsyncMock(return_value=parent)
    gen._commit_turn = AsyncMock()
    monkeypatch.setattr(design, "evolve_design", AsyncMock(return_value=(parent.spec, DEPTH)))
    deadline(60 if external else 0.05)
    job = asyncio.create_task(QueryGen.construct(gen, context))
    await asyncio.wait_for(entered.wait(), timeout=1)
    if external:
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        gen._grade_for_commit.assert_not_awaited()
        gen._commit_turn.assert_not_awaited()
    else:
        assert await asyncio.wait_for(job, timeout=1) is parent
        assert parent.construction["evolution"]["outcome"] == "soft_deadline_kept_parent"
        gen._grade_for_commit.assert_awaited_once_with(context, parent)
        gen._commit_turn.assert_awaited_once()
    assert context.current_turn.best_task is parent


async def test_fixed_spec_stops_before_proposal(deadline):
    gen, context, parent = _setup()
    gen.config.max_designs = 1
    deadline(-1)
    assert await QueryGen.construct_task(gen, context, spec=parent.spec) is None
    assert context.current_turn.tasks == [parent]


def test_review_prompt_and_negative_index_feedback():
    assert '"rows": "all" | [int]' in REVIEW_AGENT_PROMPT.split("# Output")[-1]
    assert 'NEVER use negative row indexes such as "row": -1' in REVIEW_AGENT_PROMPT
    with pytest.raises(ModelOutputValidationError, match='rows must be "all".*never negative indexes like -1'):
        value_grounding_feedback([item(row=-1)], evidence())


def test_truncated_review_suggests_grouping():
    with pytest.raises(ModelOutputValidationError, match='appears truncated.*"rows": "all".*concise sentence'):
        review.parse_review('{"value_grounding": [{"check_id": "a"', None, "", {})


@pytest.fixture
def judges(monkeypatch):
    gen, context, task = _setup()
    gen.review_agent = gen.design_agent
    gen.forward_judge_agent = gen.design_agent
    gen.config.enable_tiered_routing = True
    task.reference.judge.decision = task.reference.judge.request_satisfied = True
    task.reference.judge.check_results = {"refund": True}
    review_job = AsyncMock(return_value={"accepted": True, "feedback": []})
    forward = AsyncMock(return_value={"decision": True, "evidence": "public"})
    backward = AsyncMock()
    noop = AsyncMock(return_value={"refund": False})
    for module, name, job in [(review, "review", review_job), (execute, "judge_forward", forward),
                              (execute, "judge_backward", backward), (execute, "judge_noop", noop)]:
        monkeypatch.setattr(module, name, job)
    return gen, context, task, review_job, forward, backward, noop


async def test_forward_rejection_skips_remaining_judges(judges):
    gen, context, task, review_job, forward, backward, noop = judges
    forward.return_value = {"decision": False, "evidence": "private input"}
    result = await execute.judge_candidate(gen, context, task)
    assert (result["route"], result["reason"]) == ("propose", "defect")
    assert result["feedback"] == [dict(judge="forward", owner="propose", check_id="tool_calls", evidence="private input")]
    assert task.construction["judges"]["review"] == {"status": "skipped", "accepted": False, "feedback": []}
    for job in (review_job, backward, noop):
        job.assert_not_awaited()


async def test_forward_pass_requires_all_judges(judges):
    gen, context, task, review_job, forward, backward, noop = judges
    order = []

    async def check_forward(*args, **kwargs):
        await asyncio.sleep(0)
        order.append("forward finished")
        return forward.return_value

    async def check_review(*args, **kwargs):
        order.append("review started")
        return review_job.return_value

    forward.side_effect, review_job.side_effect = check_forward, check_review
    assert (await execute.judge_candidate(gen, context, task))["accepted"]
    assert order == ["forward finished", "review started"]
    for job in (forward, review_job, backward, noop):
        job.assert_awaited_once()


async def test_unverified_forward_does_not_mask_review(judges):
    gen, context, task, review_job, forward, backward, noop = judges
    forward.side_effect = ModelOutputError("unverified")
    review_job.return_value = {"accepted": False, "feedback": [
        dict(owner="design", check_id="refund", problem="unreachable", suggestion="replace")]}
    result = await execute.judge_candidate(gen, context, task)
    assert result["route"] == "design"
    assert {f["owner"] for f in result["feedback"]} == {"design", "infrastructure"}
    backward.assert_not_awaited()
    noop.assert_not_awaited()


async def test_default_gate_keeps_sibling_concurrency(judges):
    gen, context, task, review_job, forward, _, _ = judges
    gen.config.enable_tiered_routing = False
    started, rejected = asyncio.Event(), asyncio.Event()

    async def slow_review(*args, **kwargs):
        started.set()
        await rejected.wait()
        return review_job.return_value

    async def reject(*args, **kwargs):
        await started.wait()
        rejected.set()
        return {"decision": False, "evidence": "private input"}

    forward.side_effect, review_job.side_effect = reject, slow_review
    result = await asyncio.wait_for(execute.judge_candidate(gen, context, task), timeout=1)
    assert result["route"] == "propose"


def test_optional_version_prefix_and_embedded_history():
    metrics = assess_world_difficulty({
        "EnvA": {"events": {"DE-2026-0006": {"versions": [{"status": "draft"}, {"stage": "accepted"}]}}},
        "EnvB": {"received": {"DE-2026-0006#1": {}}},
    })
    assert (metrics["cross_env_shared_keys"], metrics["versioned_entities"], metrics["distinct_status_values"]) == (1, 1, 2)


def test_cross_env_foreign_keys_require_a_primary_and_an_id_field():
    metrics = assess_world_difficulty({
        "A": {"airports": {"row1": {"id": "XYZ", "client_id": "unowned"}, "row2": {"id": "ABC"}}},
        "B": {"events": [{"event_id": "E1", "airport_id": "XYZ@v2", "client_id": "unowned", "note": "ABC"}]},
    })
    assert metrics["cross_env_shared_keys"] == 1
