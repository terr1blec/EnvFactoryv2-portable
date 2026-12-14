import asyncio
import json
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.query_gen import design, execute, propose
from src.gen.query_gen.query import Attempt, Event, Phase, Scenario, Task
from src.gen.query_gen.obstructions import extract_obstruction
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.task_contract import TaskCheck, TaskSpec, load_task_spec
from src.utils.decorator import ModelOutputError
from src.utils.hashing import sha256_json


def spec(goal="Finish Alice's request"):
    return TaskSpec(goal=goal, rationale="Discover the matching record and act", checks=[
        TaskCheck(id="finish", kind="subgoal", evidence_kind="state", intent="Finish the correct record",
                  mistake="Finish another record"),
    ], levers=[])


def rejection(evidence="Env_mark cannot finish a locked record", reason="unsupported_transition"):
    return {"rejection": {"reason": reason, "evidence": evidence}}


def packet():
    return {"task": {"request": "Finish Alice's request.", "reference_reply": "Done."},
            "tool_calls": [], "evidence": {"finish": {}}}


@pytest.fixture
def construction(monkeypatch):
    context = QueryGenContext(config=None, id="test", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00Z", state={"Env": {"opening": True}},
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )])
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=0),
        logger=SimpleNamespace(logger=Mock()),
        design_agent=SimpleNamespace(name="Design"), propose_agent=SimpleNamespace(name="Propose"),
        _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    drafts = AsyncMock(side_effect=lambda *args, **kwargs: spec())
    proposals = AsyncMock(side_effect=lambda *args, **kwargs: rejection())
    monkeypatch.setattr(design, "design", drafts)
    monkeypatch.setattr(propose, "propose", proposals)
    monkeypatch.setattr(propose, "proposal_feedback", lambda task, failure: "Failed proposal: " + failure)
    monkeypatch.setattr(execute, "execute_plan", lambda *args: Attempt(termination_reason="assistant_final"))
    monkeypatch.setattr(execute, "crashed_call", lambda task: "")
    monkeypatch.setattr(execute, "underived_identifiers", lambda *args: [])
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={
        "accepted": True, "route": "", "reason": "", "feedback": [],
    }))
    return gen, context, drafts, proposals


def run(gen, context, **kwargs):
    return asyncio.run(QueryGen.construct_task(gen, context, **kwargs))


def test_second_identical_hard_block_closes_only_exact_design(construction):
    gen, context, drafts, proposals = construction
    assert run(gen, context) is None
    assert drafts.await_count == 3
    assert proposals.await_count == 2
    assert gen._discard_turn.call_args.args[2] == "construction_budget_exhausted"
    first, second, skipped = context.current_turn.tasks
    repair = json.loads(proposals.await_args_list[1].kwargs["blocked_routes"])
    block = repair["hard_blocks"][0]
    assert block == {
        "category": "unsupported_transition", "design": sha256_json(asdict(spec())),
        "goal": spec().goal, "evidence": rejection()["rejection"]["evidence"],
        "first_candidate": 0, "last_candidate": 0, "count": 1, "action": "avoid_reexploration",
    }
    assert proposals.await_args_list[1].kwargs["feedback"] == ""
    assert first.construction["hard_blocks"][0]["count"] == 1
    assert second.construction["hard_blocks"][0]["count"] == 2
    event = second.construction["early_route_stops"][0]
    assert event == {
        "event": "early_route_stop", "category": "unsupported_transition",
        "reason": "repeated_hard_block", "count": 2, "candidate": 1,
        "design": block["design"], "scope": "exact_design", "action": "close_exact_design",
    }
    assert skipped.construction["early_route_stops"][0]["action"] == "skip_closed_design"
    messages = [json.loads(call.args[0]) for call in gen.logger.logger.info.call_args_list
                if call.args[0].startswith("{")]
    assert event in messages


@pytest.mark.parametrize("pivot", ["same", "new_entity", "new_tool", "new_obligation"])
def test_paraphrased_world_obstruction_is_local_to_its_targets(construction, pivot):
    gen, context, drafts, proposals = construction
    context.assistant_tools = [{"function": {"name": n}} for n in ("Frost_preview", "Frost_import")]
    goals = ["Authorize DE-2026-0006 with Frost_preview", "For DE-2026-0006 use Frost_preview to authorize",
             {"same": "Run Frost_preview for authorization of DE-2026-0006",
              "new_entity": "Authorize VINV-2026-0453 with Frost_preview",
              "new_tool": "Use Frost_import on DE-2026-0006",
              "new_obligation": "Correct DE-2026-0006 after Frost_preview"}[pivot]]
    specs = [spec(g) for g in goals]
    if pivot == "new_obligation":
        specs[-1].checks[0] = replace(specs[-1].checks[0], intent="Correct the request rather than authorize it")
    drafts.side_effect = specs
    evidence = iter(["Frost_preview refuses DE-2026-0006; its window is committed.",
                     "The window for DE-2026-0006 is already held, according to Frost_preview.", "different route"])

    async def refuse(gen, context, task, **kwargs):
        task.construction["exploration"] = {"calls": [{"tool": "Frost_preview"}]}
        return rejection(next(evidence), reason="scope_contradiction")

    proposals.side_effect = refuse
    assert run(gen, context) is None
    witness, = drafts.await_args_list[-1].kwargs["world_obstructions"]
    assert witness.count == 2
    assert witness.entities_or_collections == ("DE-2026-0006",)
    assert witness.tools_or_ops == ("Frost_preview",)
    assert proposals.await_count == (2 if pivot == "same" else 3)
    stops = context.current_turn.tasks[-1].construction.get("early_route_stops", [])
    if pivot == "same":
        assert (stops[0]["scope"], stops[0]["action"]) == ("world_obstruction", "skip_repeated_obstruction")
    else:
        assert not stops


def test_machine_refusal_matches_same_target_despite_different_diagnostic_examples():
    state = {"Frost": {"loads": {}, "authorizations": {}}}
    calls = [{"tool": "Frost_preview"}, {"tool": "Frost_list"}, {"tool": "Frost_import"}]
    tools = [c["tool"] for c in calls]
    witnesses = [
        extract_obstruction(spec(goal), rejection(evidence, "scope_contradiction")["rejection"], calls, state, tools)
        for goal, evidence in [
            ("Authorize TANK-02 loads", "Frost_list succeeded. Frost_preview refused WO-123: WINDOW_UNUSABLE."),
            ("Authorize loads for TANK-02", "WINDOW_UNUSABLE on WO-987 in Frost_preview. Supported instead: Frost_import."),
        ]
    ]
    assert witnesses[0].invariant_key == witnesses[1].invariant_key
    assert all(w.tools_or_ops == ("Frost_preview",) for w in witnesses)
    assert "Frost.loads" in witnesses[0].entities_or_collections
    assert extract_obstruction(spec("Authorize loads"), rejection("Frost is blocked")["rejection"],
                               calls, state, tools) is None


def test_whitespace_only_evidence_variants_share_identity(construction):
    gen, context, _, proposals = construction
    proposals.side_effect = [rejection("blocked  route\nSupported instead: none found"),
                             rejection(" blocked route Supported instead: none found ")]
    assert run(gen, context) is None
    assert proposals.await_count == 2
    block = context.current_turn.tasks[1].construction["hard_blocks"][0]
    assert block["count"] == 2
    assert block["evidence"] == "blocked  route\nSupported instead: none found"


@pytest.mark.parametrize("variation", ["evidence", "goal", "rationale", "check", "reason", "punctuation", "case"])
def test_same_category_does_not_collapse_distinct_causes_or_full_specs(construction, variation):
    gen, context, drafts, proposals = construction
    if variation in {"goal", "rationale", "check"}:
        variants = []
        for index in range(3):
            value = spec()
            if variation == "check":
                value.checks[0] = replace(value.checks[0], intent=f"Finish record group {index}")
            else:
                value = replace(value, **{variation: f"different {variation} {index}"})
            variants.append(value)
        drafts.side_effect = variants
    elif variation == "reason":
        proposals.side_effect = [rejection(reason=value) for value in
                                 ["unsupported_transition", "scope_contradiction", "inaccessible_evidence"]]
    else:
        values = {"evidence": ["Tool A refused", "Tool B refused", "Tool C refused"],
                  "punctuation": ["blocked.", "blocked!", "blocked?"],
                  "case": ["Blocked", "BLOCKED", "blocked"]}[variation]
        proposals.side_effect = [rejection(value) for value in values]
    assert run(gen, context) is None
    assert proposals.await_count == 3
    assert not any(task.construction.get("early_route_stops") for task in context.current_turn.tasks)


def test_new_design_gets_full_chance_after_exact_route_closes(construction):
    gen, context, drafts, proposals = construction
    drafts.side_effect = [spec(), spec(), spec("Finish Bob's request")]
    proposals.side_effect = [rejection(), rejection(), packet()]
    result = run(gen, context)
    assert result is not None and result.spec.goal == "Finish Bob's request"
    assert proposals.await_count == 3
    repair = json.loads(proposals.await_args.kwargs["blocked_routes"])
    assert repair["hard_blocks"][0]["design"] == sha256_json(asdict(spec()))
    assert repair["hard_blocks"][0]["count"] == 2


@pytest.mark.parametrize("reason", ["non_derivable_plan", "inconsequential_mistake"])
def test_non_hard_explicit_rejection_never_closes_design(construction, reason):
    gen, context, _, proposals = construction
    proposals.side_effect = lambda *args, **kwargs: rejection(reason=reason)
    assert run(gen, context) is None
    assert proposals.await_count == 3
    assert not any("hard_blocks" in task.construction for task in context.current_turn.tasks)


def test_model_output_errors_remain_repairable_and_preserve_hard_history(construction):
    gen, context, _, proposals = construction
    gen.config.max_repairs = 1
    proposals.side_effect = [rejection(), ModelOutputError("Malformed binding packet"), packet()]
    result = run(gen, context)
    assert result is not None and proposals.await_count == 3
    repair = json.loads(proposals.await_args.kwargs["blocked_routes"])
    assert "Malformed binding packet" in proposals.await_args.kwargs["feedback"]
    assert "Failed proposal" in proposals.await_args.kwargs["feedback"]
    assert len(repair["hard_blocks"]) == 1
    assert repair["hard_blocks"][0]["count"] == 1


@pytest.mark.parametrize("failure_kind", ["mechanical", "judge", "derivability"])
def test_fixable_failures_keep_extra_repair_without_hard_closure(construction, monkeypatch, failure_kind):
    gen, context, drafts, proposals = construction
    gen.config.max_designs = 1
    proposals.side_effect = [packet(), packet()]
    if failure_kind == "mechanical":
        outcomes = iter(["max_step", "assistant_final"])

        def failed_execution(_gen, _context, task):
            task.construction["execution"] = {"error": "call failed"}
            return Attempt(termination_reason=next(outcomes))

        monkeypatch.setattr(execute, "execute_plan", failed_execution)
    elif failure_kind == "derivability":
        outcomes = iter([["missing record id"], []])
        monkeypatch.setattr(execute, "underived_identifiers", lambda *args: next(outcomes))
        monkeypatch.setattr(execute, "insert_missing_reads", lambda *args: False)
    else:
        monkeypatch.setattr(execute, "judge_candidate", AsyncMock(side_effect=[
            {"accepted": False, "route": "propose", "reason": "defect",
             "feedback": [{"owner": "propose", "evidence": "missing binding"}]},
            {"accepted": True, "route": "", "reason": "", "feedback": []},
        ]))
    result = run(gen, context)
    assert result is not None and proposals.await_count == 2 and drafts.await_count == 1
    assert not any("hard_blocks" in task.construction for task in context.current_turn.tasks)


def test_judge_design_defect_does_not_create_hard_block(construction, monkeypatch):
    gen, context, _, proposals = construction
    proposals.side_effect = lambda *args, **kwargs: packet()
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={
        "accepted": False, "route": "design", "reason": "defect",
        "feedback": [{"owner": "design", "evidence": "unobservable outcome"}],
    }))
    assert run(gen, context) is None and proposals.await_count == 3
    assert not any("hard_blocks" in task.construction for task in context.current_turn.tasks)


@pytest.mark.parametrize("world_crash", [False, True])
def test_fixed_child_failure_leaves_parent_and_opening_unchanged(construction, monkeypatch, world_crash):
    gen, context, drafts, proposals = construction
    turn = context.start_turn()
    parent = Task(candidate_index=0, query="Keep the judged parent", spec=spec(),
                  construction={"parent": {"untouched": True}})
    turn.tasks.append(parent)
    turn.best_task = parent
    original = deepcopy(asdict(parent))
    opening = deepcopy(turn.init_state)
    if world_crash:
        proposals.side_effect = lambda *args, **kwargs: packet()
        gen.config.max_repairs = 1

        def crash(_gen, _context, task):
            task.construction["execution"] = {"error": "RuntimeError: broken tool"}
            return Attempt(termination_reason="error")

        monkeypatch.setattr(execute, "execute_plan", crash)
        monkeypatch.setattr(execute, "crashed_call", lambda task: "Env_mark RuntimeError: broken tool")
    assert run(gen, context, spec=spec("Child work")) is None
    assert drafts.await_count == 0
    assert asdict(parent) == original and turn.best_task is parent and turn.init_state == opening
    gen._discard_turn.assert_not_called()
    if world_crash:
        assert proposals.await_count == 2
        event = turn.tasks[-1].construction["early_route_stops"][0]
        assert event["reason"] == "repeated_world_block" and event["scope"] == "construction"


def test_repeated_world_crash_keeps_existing_phase_stop_reason(construction, monkeypatch):
    gen, context, _, proposals = construction
    gen.config.max_repairs = 2
    proposals.side_effect = lambda *args, **kwargs: packet()

    def crash(_gen, _context, task):
        task.construction["execution"] = {"error": "RuntimeError: broken tool"}
        return Attempt(termination_reason="error")

    monkeypatch.setattr(execute, "execute_plan", crash)
    monkeypatch.setattr(execute, "crashed_call", lambda task: "Env_mark RuntimeError: broken tool")
    assert run(gen, context) is None and proposals.await_count == 2
    assert gen._discard_turn.call_args.args[2] == "repeated_world_block"
    event = context.current_turn.tasks[-1].construction["early_route_stops"][0]
    assert event["count"] == 2 and event["action"] == "stop_construction"
    assert any(call.args[0] == json.dumps(event, ensure_ascii=False, sort_keys=True)
               for call in gen.logger.logger.info.call_args_list)


_REAL_PROPOSE = propose.propose


def replay_rejections(monkeypatch, sequence, query_gen=QueryGen):
    """Simplified one-request-per-Propose replay, not an SDK-cost or lifecycle replay."""
    context = QueryGenContext(config=None, id="replay", scenarios=[Scenario(
        narrative="Process the current desk work", start_time="2026-01-01T00:00:00Z",
        state={"Env": {}}, phases=[Phase(id="phase", event=Event(description="Start"))],
    )])
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=len(sequence), max_repairs=0, max_plan_calls=28,
                               max_evidence_item_chars=128),
        logger=SimpleNamespace(logger=Mock()), context_manager=Mock(),
        design_agent=SimpleNamespace(name="Design"), propose_agent=SimpleNamespace(name="Propose"),
        _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: query_gen._reject(gen, task, reason, evidence)
    drafts = AsyncMock(side_effect=[deepcopy(item["spec"]) for item in sequence])
    model_request = AsyncMock(side_effect=[{"rejection": item["rejection"]} for item in sequence])

    async def public_loop(_gen, _context, _agent, prompt, **kwargs):
        response = await model_request(prompt)
        trajectory = [{"role": "assistant", "content": "<proposal>" + json.dumps(response) + "</proposal>"}]
        return trajectory, {}, "assistant_final", {}

    monkeypatch.setattr(design, "design", drafts)
    monkeypatch.setattr(propose, "propose", _REAL_PROPOSE)
    monkeypatch.setattr(propose, "run_public_tool_loop", public_loop)
    assert asyncio.run(query_gen.construct_task(gen, context)) is None
    return gen, context, drafts, model_request


def historical_sequence():
    rows = [
        (
            "ProposeAgent:1:0",
            "Settle Friday's partly filled BTC-USD order and apply it to PortfolioBook.",
            "PortfolioBook cannot accept the settlement application because portfoliobook_get_instruction(INS-0001) "
            "and portfoliobook_record_settlement(STL-0001) both fail with invalid_instant on seeded valid_until, "
            "leaving the dated statement cash and position effect unreachable.",
        ),
        (
            "ProposeAgent:1:3",
            "Carry Friday's digital-asset partial fill end to end across SettlementDesk and PortfolioBook.",
            "Design check book_of_record_settlement_application fails: portfoliobook_list_instructions and "
            "portfoliobook_get_statement(2026-07-17) return invalid_instant on valid_until before arguments are "
            "checked, so no public tool route can observe or write the cash outflow.",
        ),
        (
            "ProposeAgent:1:5",
            "Square last week's BTC and ETH fills at SettlementDesk and record the BTC fill in PortfolioBook.",
            "Failing check book_of_record_settlement_application: portfoliobook_record_settlement refused STL-0001 "
            "on both 2026-07-17 and 2026-07-20 with invalid_instant because pre-existing APR-0002 stores a date-only "
            "valid_until that no public tool can repair.",
        ),
    ]
    return [
        {
            "source_bucket": bucket,
            "spec": spec(goal=goal),
            "rejection": {"reason": "unsupported_transition", "evidence": evidence},
            "expected_exact_memory_match_to_previous": False,
        }
        for bucket, goal, evidence in rows
    ]


def test_real_propose_prompt_receives_structured_history_and_skips_exact_third_request(monkeypatch):
    sequence = [{"spec": spec(), "rejection": rejection()["rejection"]}] * 3
    _, context, drafts, requests = replay_rejections(monkeypatch, sequence)
    assert drafts.await_count == 3 and requests.await_count == 2
    first_prompt, second_prompt = [call.args[0] for call in requests.await_args_list]
    assert "# Rejected prior Design routes" not in first_prompt
    assert "# Prior Proposal or Judge Failure" not in second_prompt
    assert "# Rejected prior Design routes" in second_prompt
    history = json.loads(second_prompt.split("# Rejected prior Design routes", 1)[1].splitlines()[-1])
    assert history["hard_blocks"][0]["count"] == 1
    assert history["hard_blocks"][0]["evidence"] == rejection()["rejection"]["evidence"]
    assert context.current_turn.tasks[-1].construction["early_route_stops"][0]["action"] == "skip_closed_design"


def test_historical_distinct_routes_keep_all_real_propose_requests(monkeypatch):
    sequence = historical_sequence()
    assert len({sha256_json(asdict(item["spec"])) for item in sequence}) == 3
    assert all(not item["expected_exact_memory_match_to_previous"] for item in sequence)
    assert [item["source_bucket"] for item in sequence] == [
        "ProposeAgent:1:0", "ProposeAgent:1:3", "ProposeAgent:1:5",
    ]
    _, context, drafts, requests = replay_rejections(monkeypatch, sequence)
    assert drafts.await_count == 3 and requests.await_count == 3
    assert not any(task.construction.get("early_route_stops") for task in context.current_turn.tasks)
    last_prompt = requests.await_args.args[0]
    history = json.loads(last_prompt.split("# Rejected prior Design routes", 1)[1].splitlines()[-1])
    assert len(history["hard_blocks"]) == 2
    assert all(len(block["evidence"]) <= 160 for block in history["hard_blocks"])
    assert context.current_turn.tasks[0].construction["hard_blocks"][0]["evidence"] == sequence[0]["rejection"]["evidence"]


def test_same_design_failure_stays_plain_beside_separate_structured_history(monkeypatch):
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00Z", phases=[Phase(id="phase", event=Event(description="Start"))],
    )])
    gen = SimpleNamespace(config=SimpleNamespace(max_plan_calls=28),
                          context_manager=Mock(), propose_agent=SimpleNamespace(name="Propose"))
    model_request = AsyncMock(return_value=rejection())

    async def public_loop(_gen, _context, _agent, prompt, **kwargs):
        response = await model_request(prompt)
        return [{"role": "assistant", "content": json.dumps(response)}], {}, "assistant_final", {}

    monkeypatch.setattr(propose, "run_public_tool_loop", public_loop)
    failure = 'Missing binding: {"request": "Keep this complete packet"}'
    history = json.dumps({"hard_blocks": [{"category": "scope_contradiction", "count": 1}]})
    asyncio.run(_REAL_PROPOSE(gen, context, Task(spec=spec()), sub_id="repair", feedback=failure,
                              blocked_routes=history))
    prompt = model_request.await_args.args[0]
    assert failure in prompt and history in prompt
    assert prompt.index("# Prior Proposal or Judge Failure") < prompt.index("# Rejected prior Design routes")
