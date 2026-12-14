"""Independent adjudication at the actual qualification and judge boundaries."""
from copy import deepcopy
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.grade_gen.evidence import ADJUDICATION_NOTE, adjudicate_trial_labels
from src.gen.grade_gen.grade import bind_grade_spec, grade_spec_from_contract, implementation_digest
from src.gen.grade_gen.state import validate_context
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Task
from src.gen.task_contract import TaskCheck
from src.utils.decorator import ModelOutputError
from test_gradegen_qualification_gates import (
    STAFFED, _challenge, _generator, _staffed_negative, _staffing_context,
)

pytestmark = pytest.mark.asyncio
ERROR = "Grade qualification needs QueryGen label adjudication for non-target subgoals"


def setup_trial(*, audit=False):
    ctx = _staffing_context(staffed_on_negative=True)
    if audit:
        source = bind_grade_spec(grade_spec_from_contract(ctx.spec, ctx.evidence), STAFFED)
        trial = _staffed_negative("audit_5")
        trial.update(audit_expect="fail", audit_grade_fcn_sha256=implementation_digest(source))
        ctx.audit_trials.append(trial)
    else:
        trial = ctx.trials[2]
    trial["check_results"]["staffing"] = False
    return ctx, trial


def wire(monkeypatch, ctx, trial, *, changes=None, decision=False, error=None):
    query = SimpleNamespace(id=ctx.id, turns=[], current_turn=SimpleNamespace(
        init_state={**ctx.initial_state, "Outside": {"untouched": True}},
    ))
    task = Task(spec=ctx.spec)
    gen = SimpleNamespace(backward_judge_agent=SimpleNamespace(name="BackwardJudge"),
                          context_manager=Mock())
    sub_id = f"BackwardJudge:0:0:adjudicate:{trial['id']}"

    async def verdict(_gen, _ctx, **kwargs):
        gen.context_manager.close_session.assert_called_once_with(ctx.id, sub_id)
        assert kwargs["effort_override"] == "high" and kwargs["sub_id"] == sub_id
        assert kwargs["adjudication_note"] == ADJUDICATION_NOTE
        attempt = kwargs["attempt"]
        assert attempt.final_state == {**query.current_turn.init_state, **trial["final_state"]}
        assert attempt.trajectory == trial["trajectory"] and attempt.trajectory is not trial["trajectory"]
        if error:
            raise error
        attempt.judge.decision = decision
        attempt.judge.check_results = {**trial["check_results"], **(changes or {})}
        attempt.judge.evidence = "Checked each frozen binding."

    judge = AsyncMock(side_effect=verdict)
    monkeypatch.setattr(execute, "judge_backward", judge)
    ctx.label_adjudicator = partial(adjudicate_trial_labels, gen, query, task, ctx)
    return judge, gen.context_manager.close_session


async def test_unwired_dispute_preserves_evidence():
    ctx, _ = setup_trial()
    validate_context(ctx)
    trials, evidence = deepcopy(ctx.trials), deepcopy(ctx.evidence)
    gen, seen = _generator(ctx, implementations=(STAFFED,), rounds=[], cases={})
    with pytest.raises(ValueError, match=ERROR):
        await gen._generate(ctx)
    assert ctx.trials == trials and ctx.evidence == evidence and not seen.stages
    assert ctx.grade_feedback["feedback"][0]["owner"] == "query_gen"


@pytest.mark.parametrize("audit", [False, True])
async def test_resolution_without_reimplementation(monkeypatch, audit):
    ctx, trial = setup_trial(audit=audit)
    judge, close = wire(monkeypatch, ctx, trial, changes={"staffing": True})
    gen, seen = _generator(ctx, implementations=(STAFFED,), rounds=[[_challenge("fresh")]],
                           cases={"fresh": _staffed_negative("fresh")})
    await gen._generate(ctx)
    assert ctx.trustworthy and len(seen.implementations) == 1
    assert len(seen.stages) == len(seen.executions) == int(not audit)
    judge.assert_awaited_once()
    assert close.call_args_list == [close.call_args] * 2
    assert trial["check_results"] == {"finish": False, "staffing": True}
    assert trial["label_adjudication"] == {
        "status": "resolved", "adjudicated_effort": "high", "disputed_checks": ["staffing"],
        "updated_checks": ["staffing"], "confirmed_checks": [],
        "previous_check_results": {"finish": False, "staffing": False},
        "adjudicated_check_results": trial["check_results"],
    }
    assert "Checked each frozen binding" in trial["judge_evidence"]


async def test_confirmation_requires_repair_then_audit(monkeypatch):
    ctx, trial = setup_trial()
    trial["final_state"]["Env"]["blocked"] = True
    judge, _ = wire(monkeypatch, ctx, trial)
    repaired = STAFFED.replace('row["staffed"]', 'row["staffed"] and not row["blocked"]')
    gen, seen = _generator(ctx, implementations=(STAFFED, repaired), rounds=[[_challenge("fresh")]],
                           cases={"fresh": _staffed_negative("fresh")})
    await gen._generate(ctx)
    assert ctx.trustworthy and len(seen.implementations) == 2 and len(seen.stages) == 1
    assert ctx.confirmed_label_disputes == {(trial["id"], "staffing")}
    assert trial["label_adjudication"]["status"] == "confirmed_mismatch"
    assert seen.feedback[1]["feedback"][0]["check_id"] == "staffing"
    judge.assert_awaited_once()


@pytest.mark.parametrize("decision,changes,error,status", [
    (True, {}, None, "rejected_invalid"), (False, {"finish": True}, None, "rejected_invalid"),
    (False, {"keep": False}, None, "rejected_invalid"), (False, {"staffing": 1}, None, "rejected_invalid"),
    (False, {"unknown": False}, None, "rejected_invalid"),
    (False, {}, ModelOutputError("bad verdict"), "error"),
])
async def test_invalid_verdict_fails_closed(monkeypatch, decision, changes, error, status):
    ctx, trial = setup_trial()
    ctx.spec.checks.append(TaskCheck("keep", "constraint", "Preserve row", "preservation", "Delete row"))
    ctx.evidence["keep"] = {"task_description": ctx.query}
    ctx.noop_check_results["keep"] = True
    for case in ctx.trials:
        case["check_results"]["keep"] = True
    previous = dict(trial["check_results"])
    judge, close = wire(monkeypatch, ctx, trial, changes=changes, decision=decision, error=error)
    source = STAFFED.replace('"finish":', '"keep": True, "finish":')
    gen, _ = _generator(ctx, implementations=(source,), rounds=[], cases={})
    with pytest.raises(ValueError, match=ERROR):
        await gen._generate(ctx)
    assert trial["label_adjudication"]["status"] == status
    assert trial["check_results"] == previous and not ctx.confirmed_label_disputes and not ctx.trustworthy
    assert await ctx.label_adjudicator(ctx.validation_findings) == {"updated": [], "confirmed": []}
    judge.assert_awaited_once()
    assert close.call_count == 2


async def test_callback_reporting_progress_without_mutation_is_bounded():
    ctx, _ = setup_trial()
    ctx.label_adjudicator = AsyncMock(return_value={"updated": True})
    gen, _ = _generator(ctx, implementations=(STAFFED,), rounds=[], cases={})
    with pytest.raises(ValueError, match=ERROR):
        await gen._generate(ctx)
    ctx.label_adjudicator.assert_awaited_once()


async def test_grouped_disputes_apply_only_requested_checks(monkeypatch):
    ctx, trial = setup_trial()
    for cid in ("another", "undisputed"):
        ctx.spec.checks.append(TaskCheck(cid, "subgoal", "Verify row", "state", "Skip row"))
        trial["check_results"][cid] = False
    judge, _ = wire(monkeypatch, ctx, trial, changes={"staffing": True, "undisputed": True})
    findings = [{"kind": "label_dispute", "trial_id": trial["id"], "check_id": cid}
                for cid in ("staffing", "another", "staffing")]
    assert await ctx.label_adjudicator(findings) == {
        "updated": [(trial["id"], "staffing")], "confirmed": [(trial["id"], "another")],
    }
    assert trial["label_adjudication"]["status"] == "mixed"
    assert trial["check_results"]["undisputed"] is False
    judge.assert_awaited_once()


async def test_only_eligible_negative_non_targets_can_be_rejudged(monkeypatch):
    ctx, trial = setup_trial()
    before = deepcopy(ctx.trials)
    judge, _ = wire(monkeypatch, ctx, trial)
    findings = [{"kind": "label_dispute", "trial_id": key, "check_id": cid}
                for key, cid in (("missing", "staffing"), ("reference", "staffing"),
                                 ("alternative", "staffing"), (trial["id"], "finish"))]
    assert await ctx.label_adjudicator(findings) == {"updated": [], "confirmed": []}
    assert ctx.trials == before
    judge.assert_not_awaited()


@pytest.mark.parametrize("provider", [False, True])
async def test_bugs_and_infrastructure_propagate(monkeypatch, provider):
    import httpx
    from openai import APIConnectionError

    ctx, trial = setup_trial()
    error = ValueError("provider wrapper") if provider else KeyError("bug")
    if provider:
        error.__cause__ = APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))
    judge, close = wire(monkeypatch, ctx, trial, error=error)
    gen, _ = _generator(ctx, implementations=(STAFFED,), rounds=[], cases={})
    with pytest.raises(type(error)) as caught:
        await gen._generate(ctx)
    assert caught.value is error and close.call_count == 2 and "label_adjudication" not in trial
    judge.assert_awaited_once()


async def test_override_clones_only_for_one_call_and_remembers_neutral_prompt():
    from test_lifecycle_events import _generator as query_generator, _scenario, _state
    from src.gen.query_gen.run import QueryGenContext

    gen = query_generator([None, None])
    original = gen.backward_judge_agent = Mock(model_settings={"effort": "none", "max_tokens": 16384})
    gen.config.max_tokens = 65536
    gen.config.model_alias = Mock(return_value="judge-provider")
    gen._load_model_setting = Mock(return_value={"effort": "high", "max_tokens": 65536})
    gen.context_manager.get_prompt = Mock(return_value=None)
    remember = gen.context_manager.remember_prompt_contract = Mock()
    gen._run_agent = AsyncMock(wraps=gen._run_agent)
    gen.log = AsyncMock(return_value={"decision": True, "evidence": "verified", "request_satisfied": True,
                                      "check_results": {"finish": True}, "reasoning_content": ""})
    ctx = QueryGenContext(config=None, id="judge", envs=["Apps"], scenarios=[_scenario(_state())])
    ctx.start_turn()
    task = Task(query="Finish it.", spec=_staffing_context(staffed_on_negative=True).spec)
    task.spec.checks = task.spec.checks[:1]
    for options in ({}, {"effort_override": "high", "adjudication_note": "  " + ADJUDICATION_NOTE + "  "}):
        await execute.judge_backward.__wrapped__(gen, ctx, sub_id="judge", task=task,
                                                 attempt=Attempt(), **options)
    base, upgraded = (c.args[2] for c in remember.call_args_list)
    assert upgraded == base + "\n" + ADJUDICATION_NOTE + "\n"
    gen.config.model_alias.assert_called_once_with("backward_judge")
    gen._load_model_setting.assert_called_once_with(effort="high", max_tokens=65536, provider="judge-provider")
    original.clone.assert_called_once_with(model_settings=gen._load_model_setting.return_value)
    assert [c.args[0] for c in gen._run_agent.await_args_list] == [original, original.clone.return_value]
    assert gen.backward_judge_agent is original and original.model_settings["max_tokens"] == 16384
    gen._load_model_setting.return_value = SimpleNamespace(extra_body={"reasoning_effort": "low"})
    with pytest.raises(ValueError, match="cannot provide high-effort"):
        await execute.judge_backward.__wrapped__(
            gen, ctx, sub_id="judge", task=task, attempt=Attempt(),
            effort_override="high", adjudication_note=ADJUDICATION_NOTE,
        )
    assert gen._run_agent.await_count == 2
