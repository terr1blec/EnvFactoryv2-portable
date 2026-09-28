"""Construction boundaries: one design, disposable exploration, and feedback ownership."""

import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.gen.query_gen.design as design_stage
import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.propose as propose_stage
import src.gen.query_gen.review as review_stage
from src.data.process_data import _gold_tool_calls
from src.gen import GenContextManager
from src.gen.grade_gen import GradeGen, GradeGenContext
from src.gen.grade_gen.grade import grade_spec_from_contract
from src.gen.grade_gen.state import validate_context
from src.data.process_data import _task_and_attempts
from src.gen.query_gen.review import parse_review
from src.gen.query_gen.execute import execute_plan, judge_candidate, run_public_tool_loop
from src.gen.query_gen.propose import render_context
from src.gen.query_gen.query import (
    Attempt,
    Event,
    Judge,
    Phase,
    Scenario,
    Task,
    Turn,
    load_turn,
)
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.task_contract import (
    load_task_spec, parse_proposal, parse_task_spec, validate_check_results,
)
from src.utils.decorator import ModelOutputError, ModelOutputValidationError


def _design():
    return parse_task_spec({
        "goal": "Finish Alice's request",
        "decision": {"rationale": "Confirm the matching record and act on it"},
        "checks": [{
            "id": "finish", "kind": "subgoal", "intent": "Correct record is finished",
            "depends_on": [], "evidence_kind": "state",
        }],
        "required_evidence": [{"fact": "record identity", "source": "public lookup"}],
        "plausible_mistake": "Mark a different record complete",
    })


def _proposal():
    return {
        "task": {"request": "Mark Alice done.", "reference_reply": "Alice is done."},
        "tool_calls": [{
            "id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"},
        }],
        "evidence": {"finish": {
            "task_description": "Mark Alice done", "tool_calls_proof": ["mark"],
        }},
    }


def test_propose_maps_every_design_goal_to_task_and_calls():
    design = _design()
    packet = parse_proposal(_proposal(), design=design, tool_names={"Env_mark"}, max_steps=3)
    assert set(packet) == {"task", "tool_calls", "evidence"}
    assert packet["evidence"]["finish"]["tool_calls_proof"] == ["mark"]
    assert design.checks[0].intent == "Correct record is finished"

    wrong = deepcopy(_proposal())
    wrong["evidence"]["other"] = wrong["evidence"].pop("finish")
    with pytest.raises(ModelOutputValidationError, match="Design goal IDs"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    wrong = deepcopy(_proposal())
    wrong["evidence"]["finish"]["task_description"] = "A hidden requirement"
    with pytest.raises(ModelOutputValidationError, match="quote task.request"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    wrong = deepcopy(_proposal())
    wrong["evidence"]["finish"]["tool_calls_proof"] = ["unknown"]
    with pytest.raises(ModelOutputValidationError, match="unknown IDs"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    wrong = deepcopy(_proposal())
    wrong["task"]["database_paths"] = ["/Env/items/Alice"]
    with pytest.raises(ModelOutputValidationError, match="task needs exactly"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    oversized = deepcopy(_proposal())
    oversized["tool_calls"] *= 4
    with pytest.raises(ModelOutputValidationError, match="1-3 public calls"):
        parse_proposal(oversized, design=design, tool_names={"Env_mark"}, max_steps=3)


def test_evidence_quote_tolerates_request_line_breaks():
    proposal = _proposal()
    proposal["task"]["request"] = "Mark Alice\n\ndone."
    assert parse_proposal(
        proposal, design=_design(), tool_names={"Env_mark"}, max_steps=3,
    )["evidence"]["finish"]["task_description"] == "Mark Alice done"


def test_proposal_normalizes_unambiguous_misnested_calls():
    proposal = _proposal()
    proposal["task"]["tool_calls"] = proposal.pop("tool_calls")
    result = parse_proposal(proposal, design=_design(), tool_names={"Env_mark"}, max_steps=3)
    assert set(result) == {"task", "tool_calls", "evidence"}
    assert set(result["task"]) == {"request", "reference_reply"}

    proposal = _proposal()
    proposal["task"]["tool_calls_note"] = "The calls were verified."
    assert set(parse_proposal(
        proposal, design=_design(), tool_names={"Env_mark"}, max_steps=3,
    )["task"]) == {"request", "reference_reply"}

    proposal["task"]["tool_calls"] = proposal["tool_calls"]
    with pytest.raises(ModelOutputValidationError, match="task needs exactly"):
        parse_proposal(proposal, design=_design(), tool_names={"Env_mark"}, max_steps=3)


def test_proposal_references_only_earlier_tool_results():
    proposal = _proposal()
    proposal["tool_calls"].insert(0, {
        "id": "lookup", "tool": "Env_lookup", "arguments": {"name": "Alice"},
    })
    proposal["tool_calls"][1]["arguments"] = {
        "name": {"$from": {"call": "lookup", "path": ["name"]}},
    }
    proposal["evidence"]["finish"]["tool_calls_proof"] = ["lookup", "mark"]
    assert parse_proposal(
        proposal, design=_design(), tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
    )["tool_calls"][1]["arguments"]["name"]["$from"]["call"] == "lookup"
    proposal["tool_calls"][1]["arguments"]["name"]["$from"]["path"] = []
    assert parse_proposal(
        proposal, design=_design(), tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
    )["tool_calls"][1]["arguments"]["name"]["$from"]["path"] == []
    proposal["tool_calls"][1]["arguments"]["name"]["$from"]["call"] = "mark"
    with pytest.raises(ModelOutputValidationError, match="earlier call"):
        parse_proposal(
            proposal, design=_design(), tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
        )
    proposal["tool_calls"][1]["arguments"] = {
        "payload": {"references": [
            {"url": {"$from": {"call": "mark", "path": ["url"]}}},
        ]},
    }
    with pytest.raises(ModelOutputValidationError, match="earlier call"):
        parse_proposal(
            proposal, design=_design(), tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
        )


def test_propose_parses_the_final_reply_after_forced_finalization(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(description="Start"))],
        )],
        assistant_tools=[{"function": {"name": "Env_mark"}}],
    )
    context.start_turn()
    packet = _proposal()
    trajectory = [
        {"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]},
        {"role": "assistant", "content": f"<proposal>{json.dumps(packet)}</proposal>"},
    ]
    monkeypatch.setattr(
        propose_stage, "run_public_tool_loop",
        AsyncMock(return_value=(trajectory, {}, "assistant_final", {"proposal": "stale tool output"})),
    )
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3),
        context_manager=GenContextManager(),
    )
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert result["task"] == packet["task"]
    assert task.construction["exploration"]["tools"] == ["Env_mark"]


def test_propose_retry_keeps_the_exploration_of_its_earlier_run(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(description="Start"))],
        )],
        assistant_tools=[{"function": {"name": "Env_mark"}}],
    )
    context.start_turn()
    explored = [{"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]},
                {"role": "assistant", "content": "<proposal>{}</proposal>"}]
    corrected = [{"role": "assistant", "content": f"<proposal>{json.dumps(_proposal())}</proposal>"}]
    runs = iter([explored, corrected])

    async def loop(gen, context, agent, prompt, *, sub_id, **_kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        return next(runs), {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_retries=1),
        context_manager=GenContextManager(),
    )
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert result["task"] == _proposal()["task"]
    assert task.construction["exploration"]["tool_calls"] == 1

    # Neither run explored, so the retry cannot skip exploration
    runs = iter([corrected, corrected])
    with pytest.raises(ModelOutputError, match="exploratory"):
        asyncio.run(propose_stage.propose(gen, context, Task(spec=_design()), sub_id="proposal"))


def test_design_evidence_and_judge_share_the_same_goal_ids():
    design = parse_task_spec({
        "goal": "Finish Alice's request without closing Bob's",
        "decision": {"rationale": "Match the subject before changing status"},
        "checks": [
            {"id": "finish", "kind": "subgoal", "intent": "Alice is finished",
             "depends_on": [], "evidence_kind": "state"},
            {"id": "preserve_bob", "kind": "constraint", "intent": "Bob remains open",
             "depends_on": ["finish"], "evidence_kind": "preservation"},
        ],
        "required_evidence": [{"fact": "record identity", "source": "public lookup"}],
        "plausible_mistake": "Finish the wrong record",
    })
    packet = _proposal()
    packet["task"]["request"] = "Mark Alice done and leave Bob open."
    packet["evidence"]["preserve_bob"] = {
        "task_description": "leave Bob open", "tool_calls_proof": [],
    }
    parsed = parse_proposal(packet, design=design, tool_names={"Env_mark"}, max_steps=3)
    grade_spec = grade_spec_from_contract(design, parsed["evidence"])
    assert [check.id for check in grade_spec.subgoals] == ["finish"]
    assert [check.id for check in grade_spec.constraints] == ["preserve_bob"]
    assert grade_spec.constraints[0].description == "leave Bob open"
    with_extra_read = deepcopy(packet)
    with_extra_read["tool_calls"].insert(0, {
        "id": "lookup", "tool": "Env_lookup", "arguments": {"name": "Alice"},
    })
    assert len(parse_proposal(
        with_extra_read, design=design,
        tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
    )["tool_calls"]) == 2
    assert validate_check_results({"finish": True, "preserve_bob": False}, design, False)
    with pytest.raises(ModelOutputValidationError, match="conjunction"):
        validate_check_results({"finish": True, "preserve_bob": False}, design, True)
    with pytest.raises(ModelOutputValidationError, match="earlier check IDs"):
        parse_task_spec({
            **asdict(design),
            "checks": [
                {**asdict(design.checks[0]), "depends_on": ["preserve_bob"]},
                asdict(design.checks[1]),
            ],
        })


def test_checkpoint_task_spec_requires_the_current_complete_shape():
    with pytest.raises(ValueError, match="exactly"):
        load_task_spec({})


def test_checkpoint_loader_rejects_removed_turn_fields():
    payload = asdict(Turn())
    payload["assistant_memory"] = []
    with pytest.raises(ValueError, match="exactly"):
        load_turn(payload)


def test_no_argument_reference_calls_are_exportable():
    trajectory = [{
        "role": "assistant",
        "tools": [{"name": "Env_list", "arguments": {}}],
    }]
    assert _gold_tool_calls(trajectory) == [{"name": "Env_list", "arguments": {}}]


def test_querygen_does_not_reexport_stage_compatibility_methods():
    removed = {
        "design",
        "_propose",
        "_review_contract",
        "_execute_plan",
        "_judge_backward",
        "_judge_forward",
        "_judge_candidate",
        "_execute_witness",
        "_build_contrast_cases",
        "_generate_grader",
        "rollout",
    }
    assert not (removed & set(vars(QueryGen)))


def test_agent_ownership_is_split_between_querygen_and_gradegen(monkeypatch):
    class FakeAgent:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    monkeypatch.setattr("src.gen.query_gen.run.Agent", FakeAgent)
    monkeypatch.setattr("src.gen.grade_gen.Agent", FakeAgent)
    model = object()
    query = SimpleNamespace(
        design_model=model, propose_model=model, review_model=model,
        backward_judge_model=model, forward_judge_model=model, advance_model=model,
        design_model_settings=model, propose_model_settings=model,
        judge_model_settings=model, model_settings=model,
    )
    QueryGen.load_agents(query)
    assert [query.design_agent.name, query.propose_agent.name, query.review_agent.name,
            query.backward_judge_agent.name, query.forward_judge_agent.name] == [
        "DesignAgent", "ProposeAgent", "ReviewAgent", "BackwardJudgeAgent",
        "ForwardJudgeAgent",
    ]
    assert query.advance_agent.name == "AdvanceAgent"
    assert not hasattr(query, "solve_agent")

    grade = SimpleNamespace(
        contrast_model=model, grade_implement_model=model, grade_audit_model=model,
        model_settings=model, non_think_model_settings=model, contrast_model_settings=model,
    )
    GradeGen.load_agents(grade)
    assert [grade.contrast_agent.name, grade.grade_implement_agent.name,
            grade.grade_audit_agent.name] == [
        "ContrastAgent", "GradeImplementAgent", "GradeAuditAgent",
    ]
    assert not hasattr(grade, "review_agent")


def test_design_judge_feedback_has_explicit_owner():
    rejected = {"accepted": False, "feedback": [{
        "check_id": "finish", "problem": "Unsupported target", "suggestion": "Revise intent",
    }]}
    with pytest.raises(AssertionError):
        parse_review(rejected, _design())
    rejected["feedback"][0]["owner"] = "design"
    assert parse_review(rejected, _design())["feedback"][0]["owner"] == "design"


def test_review_instructions_accept_agent_sdk_context_keyword():
    context = SimpleNamespace(
        query="Mark Alice done.", history="", phase_scope="phase",
        initial_state={}, evidence_schema="schema", spec=_design(),
        evidence=_proposal()["evidence"], executed_calls=[], state_diff="## Env\n+ done",
        reference_reply="Alice is done.",
    )
    instructions = review_stage.get_review_agent_instructions(
        context=SimpleNamespace(context=context), agent=None,
    )
    assert "Mark Alice done." in instructions
    assert "# Goal-to-Task Evidence" in instructions
    assert "# Reference State Diff\n## Env\n+ done" in instructions


def test_review_sees_each_reference_call_with_its_executed_result():
    task = Task(query="Mark Alice done.", construction={"tool_calls": _proposal()["tool_calls"]})
    task.reference = Attempt(trajectory=[
        {"role": "user", "content": "Mark Alice done."},
        {"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
        {"role": "tool", "content": "", "tools": [{"name": "Env_mark", "result": '{"due": "2026-11-07"}'}]},
        {"role": "assistant", "content": "Alice is done."},
    ])
    assert review_stage.executed_calls(task, 1000) == [{
        "id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"},
        "result": '{"due": "2026-11-07"}',
    }]


def test_propose_context_does_not_expose_opening_state():
    current = QueryGenContext(
        config=None,
        id="test",
        scenarios=[Scenario(
            narrative="Process the current request.",
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"private_record_id": "secret-123"}},
        )],
    )
    current.start_turn()
    gen = SimpleNamespace(_active_envs=lambda _context: ["Env"])

    rendered = render_context(gen, current)

    assert "private_record_id" not in rendered
    assert "secret-123" not in rendered


def test_three_judge_feedback_routes_to_the_owning_stage(monkeypatch):
    task = Task(
        spec=_design(), reference=Attempt(judge=Judge(
            decision=False, evidence="Wrong record", check_results={"finish": False},
            owner="propose",
        )),
    )
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
    )
    review_contract = AsyncMock(return_value={"accepted": False, "feedback": [{
        "check_id": "finish", "owner": "design",
        "problem": "The check requires an unavailable transition",
        "suggestion": "Choose a reachable outcome",
    }]})
    judge_backward = AsyncMock(return_value=None)
    judge_forward = AsyncMock(return_value={
        "decision": False,
        "evidence": "Private id",
    })
    monkeypatch.setattr(review_stage, "review", review_contract)
    monkeypatch.setattr(execute_stage, "judge_backward", judge_backward)
    monkeypatch.setattr(execute_stage, "judge_forward", judge_forward)
    judge_noop = AsyncMock(return_value={"finish": False})
    monkeypatch.setattr(execute_stage, "judge_noop", judge_noop)
    context = SimpleNamespace(turns=[])
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "design"
    assert {finding["judge"] for finding in result["feedback"]} == {
        "review", "backward", "forward",
    }

    review_contract.return_value = {"accepted": True, "feedback": []}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "propose"

    task.reference.judge.decision = True
    task.reference.judge.check_results = {"finish": True}
    judge_forward.return_value = {"decision": True, "evidence": "Publicly derivable"}
    review_contract.return_value = {"accepted": True, "feedback": []}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["accepted"] and task.construction["noop_check_results"] == {"finish": False}

    # A subgoal the opening state already satisfies tests no work
    judge_noop.return_value = {"finish": True}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "design" and [item["judge"] for item in result["feedback"]] == ["noop"]

    judge_noop.return_value = {"finish": False}
    review_contract.side_effect = RuntimeError("provider unavailable")
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "infrastructure"


def test_judge_cancellation_is_not_converted_to_infrastructure(monkeypatch):
    task = Task(spec=_design(), reference=Attempt())
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
    )

    async def cancel(*_args, **_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(review_stage, "review", cancel)
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(
        execute_stage,
        "judge_forward",
        AsyncMock(return_value={"decision": True, "evidence": "ok"}),
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))


def test_construct_redesigns_only_for_design_owned_failures(monkeypatch):
    def run_case(first_route):
        context = QueryGenContext(
            config=None, id="test",
            scenarios=[Scenario(
                start_time="2026-01-01T00:00:00",
                phases=[Phase(id="phase", event=Event(description="Start"))],
                state={"Env": {"items": {"Alice": "pending"}}},
            )],
        )
        first, second = _design(), _design()
        second.goal = "A revised reachable goal"
        proposal = {**_proposal(), "exploration": {"tool_calls": 1}}
        gen = SimpleNamespace(
            config=SimpleNamespace(max_candidates=3, max_repairs=2),
            logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
            design_agent=SimpleNamespace(name="DesignAgent"),
            propose_agent=SimpleNamespace(name="ProposeAgent"),
            _discard_turn=lambda *args: pytest.fail("Accepted candidate was discarded"),
            _grade_for_commit=AsyncMock(),
            _commit_turn=AsyncMock(),
        )
        design_mock = AsyncMock(side_effect=[first, second])
        propose_mock = AsyncMock(return_value=proposal)
        judge_mock = AsyncMock(side_effect=[
            {"accepted": False, "route": first_route, "reason": "defect", "feedback": [{
                "judge": "design", "owner": first_route, "check_id": "finish",
                "evidence": "Fix the owned field",
            }]},
            {"accepted": True, "route": "", "reason": "", "feedback": []},
        ])
        monkeypatch.setattr(design_stage, "design", design_mock)
        monkeypatch.setattr(propose_stage, "propose", propose_mock)
        monkeypatch.setattr(
            execute_stage,
            "execute_plan",
            lambda _gen, _context, _task: Attempt(
                termination_reason="assistant_final"
            ),
        )
        monkeypatch.setattr(execute_stage, "judge_candidate", judge_mock)
        monkeypatch.setattr(
            propose_stage,
            "proposal_feedback",
            lambda task, failure: failure,
        )
        gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
        result = asyncio.run(QueryGen.construct(gen, context))
        assert result is context.current_turn.best_task
        assert propose_mock.await_count == 2
        return design_mock, context

    design_mock, context = run_case("design")
    assert design_mock.await_count == 2
    assert context.current_turn.best_task.candidate_index == 1

    design_mock, context = run_case("propose")
    assert design_mock.await_count == 1
    assert context.current_turn.best_task.candidate_index == 1


def test_reference_is_the_only_committed_solution():
    opening = {"Env": {"items": {"Alice": "pending"}}}
    finished = {"Env": {"items": {"Alice": "done"}}}
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(scheduled_at="2026-01-01T00:00:00"))],
            state=opening,
        )],
    )
    turn = context.start_turn()
    task = Task(
        query="Mark Alice done", covered=["phase"], validity_status="valid",
        reference=Attempt(final_state=finished, judge=Judge(decision=True)),
    )
    turn.tasks.append(task)
    turn.best_task = task

    committed = context.commit_turn()

    assert committed.final_state == finished
    assert context.final_state == finished
    assert context.current_scenario.phases[0].status == "done"
    assert "witness" not in asdict(task)


def test_gradegen_uses_reviewed_reference_as_its_positive_case():
    opening = {"Env": {"items": {"Alice": "pending"}}}
    design = _design()
    proposal = parse_proposal(_proposal(), design=design, tool_names={"Env_mark"}, max_steps=3)

    def case(case_id, provenance, success, split, state):
        return {
            "id": case_id, "provenance": provenance,
            "trajectory": [{"call_id": 0, "name": "final_reply", "arguments": None,
                            "result": case_id}],
            "final_state": {"Env": {"items": {"Alice": state}}},
            "judge_decision": success, "check_results": {"finish": success},
            "target_check_ids": ["finish"], "label_source": "contract_audit",
            "split": split,
        }

    context = GradeGenContext(
        config=None, id="test", query="Mark Alice done.", spec=design,
        evidence=proposal["evidence"], tool_calls=proposal["tool_calls"],
        initial_state=opening, review={"accepted": True, "feedback": []},
        trials=[
            case("reference", "reference", True, "development", "done"),
            case("near_miss", "near_miss", False, "development", "pending"),
            case("heldout_alternative", "alternative", True, "heldout", "done-again"),
            case("heldout_negative", "near_miss", False, "heldout", "wrong"),
        ],
        calibration_indices=[0, 1], heldout_indices=[2, 3],
        noop_check_results={"finish": False},
        input_identity={"algorithm": "sha256", "digest": "a" * 64},
    )
    validate_context(context)
    context.evidence = {"finish": {"task_description": "not in request", "tool_calls_proof": ["mark"]}}
    with pytest.raises(ModelOutputValidationError, match="quote task.request"):
        validate_context(context)
    context.evidence = proposal["evidence"]
    context.review = {"accepted": False, "feedback": []}
    with pytest.raises(ValueError, match="accepted QueryGen Review"):
        validate_context(context)


def test_training_export_uses_the_judged_reference():
    reference = {"trajectory": [{"role": "assistant", "content": "Done."}],
                 "judge": {"decision": True}}
    task = {"validity_status": "valid", "reference": reference}

    assert _task_and_attempts({"best_task": task}, require_trust=False) == (
        task, [reference],
    )


def test_public_tool_exploration_uses_disposable_state():
    opening = {"Env": {"count": 0}}

    class Tools:
        def __init__(self):
            self.clients = {}

        def resolve_server(self, name):
            assert name == "Env_touch"
            return "Env"

        def get_or_create_client(self, client_id, state):
            self.clients[client_id] = deepcopy(state)

        def call_tool(self, client_id, name, arguments):
            self.clients[client_id]["count"] += 1
            return json.dumps(self.clients[client_id])

        def close_client(self, client_id):
            return self.clients.pop(client_id)

    tools = Tools()
    outputs = iter(["call", "done"])

    async def run_agent(*args, **kwargs):
        return SimpleNamespace(final_output=next(outputs))

    async def log(*args, **kwargs):
        return {"reasoning_content": ""}

    def handle(trajectory, output, reasoning, call_tool):
        if output == "call":
            call = SimpleNamespace(name="Env_touch", arguments={})
            result = call_tool(call)
            trajectory.extend([
                {"role": "assistant", "tools": [{"name": call.name, "arguments": {}}]},
                {"role": "tool", "tools": [{"name": call.name, "result": result}]},
            ])
            return result, None
        trajectory.append({"role": "assistant", "content": "done", "tools": []})
        return None, "assistant_final"

    gen = SimpleNamespace(
        tool_manager=tools,
        config=SimpleNamespace(max_interaction_steps=3, max_repeated_results=3, max_agent_turns=3),
        context_manager=SimpleNamespace(get_session=lambda **kwargs: object()),
        logger=SimpleNamespace(
            reset_run=lambda *args: None, flush_run=lambda *args: None,
            logger=logging.getLogger("query-gen-test"),
        ),
        _active_envs=lambda context: ["Env"],
        _run_agent=run_agent, log=log, _handle_agent_output=handle,
    )
    context = SimpleNamespace(
        id="test", current_turn=SimpleNamespace(init_state=opening),
    )
    trace, scratch, reason, _ = asyncio.run(run_public_tool_loop(
        gen, context, SimpleNamespace(name="ProposeAgent"), "inspect", sub_id="proposal",
    ))
    assert reason == "assistant_final"
    assert scratch == {"Env": {"count": 1}}
    assert opening == {"Env": {"count": 0}}
    assert len([step for step in trace if step.get("role") == "tool"]) == 1
    assert tools.clients == {}


def test_reference_plan_must_replay_from_the_frozen_opening():
    class NondeterministicTools:
        def __init__(self):
            self.clients = {}
            self.serial = 0

        def resolve_server(self, name):
            return "Env"

        def get_or_create_client(self, client_id, state):
            self.clients[client_id] = deepcopy(state)

        def call_tool(self, client_id, name, arguments):
            self.serial += 1
            self.clients[client_id]["count"] += 1
            return json.dumps({"serial": self.serial})

        def close_client(self, client_id):
            return self.clients.pop(client_id)

    tools = NondeterministicTools()
    task = Task(
        query="Advance the count", spec=_design(),
        construction={"tool_calls": [{
            "id": "increment", "tool": "Env_increment", "arguments": {},
        }], "reference_reply": "Done"},
    )
    gen = SimpleNamespace(
        tool_manager=tools, config=SimpleNamespace(max_repeated_results=3),
        _active_envs=lambda context: ["Env"],
    )
    context = SimpleNamespace(
        id="test", turns=[], current_turn=SimpleNamespace(init_state={"Env": {"count": 0}}),
    )
    attempt = execute_plan(gen, context, task)
    assert attempt.termination_reason == "replay_error"
    assert "Reference replay diverged" in task.construction["execution"]["error"]
    assert context.current_turn.init_state == {"Env": {"count": 0}}


def test_reference_resolves_nested_result_values_and_stops_on_tool_errors():
    class Tools:
        def __init__(self, *, fail=False):
            self.clients = {}
            self.fail = fail

        def resolve_server(self, _name):
            return "Env"

        def get_or_create_client(self, client_id, state):
            self.clients[client_id] = deepcopy(state)

        def call_tool(self, client_id, name, arguments):
            if name == "Env_lookup":
                return '{"url":"https://example.test/advisory"}'
            assert arguments == {"payload": {"references": [{
                "url": "https://example.test/advisory",
            }]}}
            if self.fail:
                return '{"error":"SCHEMA_VALIDATION_FAILED","message":"bad payload"}'
            self.clients[client_id]["published"] = True
            return '{"ok":true}'

        def close_client(self, client_id):
            return self.clients.pop(client_id)

    calls = [
        {"id": "lookup", "tool": "Env_lookup", "arguments": {}},
        {"id": "publish", "tool": "Env_publish", "arguments": {
            "payload": {"references": [{"url": {
                "$from": {"call": "lookup", "path": ["url"]},
            }}]},
        }},
    ]
    context = SimpleNamespace(
        id="test", turns=[], current_turn=SimpleNamespace(init_state={"Env": {"published": False}}),
    )
    for fail, expected in ((False, "assistant_final"), (True, "plan_error")):
        task = Task(query="Publish it", spec=_design(), construction={
            "tool_calls": calls, "reference_reply": "Published.",
        })
        gen = SimpleNamespace(
            tool_manager=Tools(fail=fail),
            config=SimpleNamespace(max_repeated_results=3),
            _active_envs=lambda _context: ["Env"],
        )
        attempt = execute_plan(gen, context, task)
        assert attempt.termination_reason == expected
        if fail:
            assert "SCHEMA_VALIDATION_FAILED" in task.construction["execution"]["error"]
        else:
            assert attempt.final_state["Env"]["published"] is True


def test_forward_difficulty_is_a_required_three_level_rating():
    parsed = execute_stage._parse_difficulty({"difficulty": " High ", "difficulty_reason": "SLA derivation"})
    assert parsed == {"difficulty": "high", "difficulty_reason": "SLA derivation"}
    with pytest.raises(ModelOutputValidationError, match="low, medium, high"):
        execute_stage._parse_difficulty({"difficulty": "hard", "difficulty_reason": "x"})
    with pytest.raises(ModelOutputValidationError, match="difficulty_reason"):
        execute_stage._parse_difficulty({"difficulty": "low", "difficulty_reason": " "})


def test_separation_uses_every_scored_trial_including_heldout():
    from src.gen.grade_gen.grade import GradeReport
    from src.gen.grade_gen.state import separation

    context = SimpleNamespace(
        trials=[
            {"id": "reference", "judge_decision": True},
            {"id": "near_miss", "judge_decision": False},
            {"id": "heldout_alternative", "judge_decision": True},
            {"id": "heldout_negative", "judge_decision": False},
        ],
        grade_reports={
            "noop": GradeReport(reward=0.0),
            "reference": GradeReport(reward=1.0),
            "near_miss": GradeReport(reward=0.0),
            "heldout_alternative": GradeReport(reward=1.0),
            "heldout_negative": GradeReport(reward=0.5),
        },
    )
    assert separation(context) == pytest.approx(0.75)
    del context.grade_reports["heldout_negative"]
    assert separation(context) == pytest.approx(1.0)


def test_propose_retry_keeps_its_session_and_is_told_the_world_was_reset():
    manager = GenContextManager()
    inputs, sessions = [], []

    async def run_agent(_agent, *, input, session, **_kwargs):
        inputs.append(input)
        sessions.append(session)
        return SimpleNamespace(final_output="done")

    async def log(*args, **kwargs):
        return {"reasoning_content": ""}

    def handle(trajectory, output, reasoning, call_tool):
        trajectory.append({"role": "assistant", "content": output, "tools": []})
        return None, "assistant_final"

    gen = SimpleNamespace(
        tool_manager=None,
        config=SimpleNamespace(max_interaction_steps=3, max_repeated_results=3, max_agent_turns=3),
        context_manager=manager,
        logger=SimpleNamespace(
            reset_run=lambda *args: None, flush_run=lambda *args: None,
            logger=logging.getLogger("query-gen-test"),
        ),
        _active_envs=lambda context: ["Env"],
        _run_agent=run_agent, log=log, _handle_agent_output=handle,
    )
    context = SimpleNamespace(id="test", current_turn=SimpleNamespace(init_state={"Env": {}}))
    agent = SimpleNamespace(name="ProposeAgent")

    def loop():
        return asyncio.run(run_public_tool_loop(
            gen, context, agent, "full contract", sub_id="proposal", use_mailbox=True,
        ))

    loop()
    manager.set_prompt("test", "proposal", "evidence.finish quote is not a span")
    loop()

    assert inputs[0] == "full contract"
    assert inputs[1].startswith(execute_stage.WORLD_RESET_NOTE)
    assert "not a span" in inputs[1] and "full contract" not in inputs[1]
    assert sessions[0] is sessions[1]
    assert manager.get_prompt_contract("test", "proposal") == "full contract"


def test_contrast_calibrates_every_check_with_its_own_targeted_near_miss(monkeypatch):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    spec = parse_task_spec({
        "goal": "Finish Alice and log it without touching Bob",
        "decision": {"rationale": "Match the subject first"},
        "checks": [
            {"id": "finish", "kind": "subgoal", "intent": "Alice is finished",
             "depends_on": [], "evidence_kind": "state"},
            {"id": "log", "kind": "subgoal", "intent": "The change is logged",
             "depends_on": ["finish"], "evidence_kind": "state"},
            {"id": "keep_bob", "kind": "constraint", "intent": "Bob stays open",
             "depends_on": [], "evidence_kind": "preservation"},
        ],
        "required_evidence": [{"fact": "record identity", "source": "public lookup"}],
        "plausible_mistake": "Finish the wrong record",
    })
    task = Task(query="Finish Alice, log it, leave Bob.", spec=spec, construction={"evidence": {
        check.id: {"task_description": check.id, "tool_calls_proof": []} for check in spec.checks
    }})
    task.reference = Attempt(
        trajectory=[], termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={check.id: True for check in spec.checks}),
    )
    calls = []

    async def fake_case(gen, context, task, *, case_id, provenance, instruction, target_check_ids,
                        contrast_against=(), repair_attempt=0, repair_feedback=""):
        calls.append((case_id, repair_attempt, bool(repair_feedback)))
        positive = provenance == "alternative"
        if case_id == "near_miss":
            labels = {check.id: False for check in spec.checks} # A broad miss fails every check
        elif case_id == "near_miss_log" and repair_attempt == 0:
            labels = {check.id: True for check in spec.checks} # Misses its target: repaired once
        else:
            labels = {check.id: positive or check.id not in target_check_ids for check in spec.checks}
        return {
            "id": case_id, "provenance": provenance, "final_state": {}, "state_diff": case_id,
            "trajectory": [{"call_id": 0, "name": "Env_x", "arguments": {}, "result": case_id}],
            "judge_decision": all(labels.values()), "judge_evidence": "", "check_results": labels,
            "label_source": "contract_audit", "target_check_ids": list(target_check_ids),
        }

    async def fake_judge(gen, context, *, sub_id, task, attempt):
        attempt.judge.check_results = {check.id: check.kind == "constraint" for check in spec.checks}

    monkeypatch.setattr(contrast_stage, "execute_contrast_case", fake_case)
    monkeypatch.setattr(contrast_stage.execute, "judge_backward", fake_judge)
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: {"digest": "x"})
    gen = SimpleNamespace(backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"))
    context = SimpleNamespace(turns=[], current_turn=SimpleNamespace(init_state={}))

    asyncio.run(contrast_stage.build_contrast_cases(gen, context, task))

    cases = task.construction["cases"]
    assert [case["id"] for case in cases] == [
        "near_miss", "near_miss_log", "near_miss_keep_bob", "heldout_alternative", "heldout_negative",
    ]
    negatives = [case for case in cases if case["judge_decision"] is False]
    assert {tuple(case["target_check_ids"]) for case in negatives} == {
        ("finish",), ("log",), ("keep_bob",),
    }
    assert ("near_miss_log", 1, True) in calls and len(task.construction["contrast_repairs"]) == 1
    assert "failed_case" not in task.construction


def test_contrast_failure_raises_the_case_error_and_keeps_admitted_cases(monkeypatch):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    task = Task(query="Mark Alice done.", spec=_design(), construction={"evidence": {
        "finish": {"task_description": "Mark Alice done", "tool_calls_proof": []},
    }})
    task.reference = Attempt(
        trajectory=[], termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}),
    )

    runs = []

    async def fake_case(gen, context, task, *, case_id, provenance, target_check_ids, **kwargs):
        runs.append(case_id)
        if case_id == "heldout_alternative":
            await asyncio.sleep(0) # Let the near-miss finish first
            raise contrast_stage.ContrastCaseError(
                "ValueError: no final reply", {"id": case_id, "judge_decision": None}, repairable=True,
            )
        return {
            "id": case_id, "provenance": provenance, "final_state": {}, "state_diff": "",
            "trajectory": [{"call_id": 0, "name": "Env_x", "arguments": {}, "result": case_id}],
            "judge_decision": False, "judge_evidence": "",
            "check_results": {"finish": False}, "label_source": "contract_audit",
            "target_check_ids": list(target_check_ids),
        }

    async def fake_judge(gen, context, *, sub_id, task, attempt):
        attempt.judge.check_results = {"finish": False}

    monkeypatch.setattr(contrast_stage, "execute_contrast_case", fake_case)
    monkeypatch.setattr(contrast_stage.execute, "judge_backward", fake_judge)
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: {"digest": "x"})
    gen = SimpleNamespace(backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"))
    context = SimpleNamespace(turns=[], current_turn=SimpleNamespace(init_state={}))

    with pytest.raises(contrast_stage.ContrastCaseError, match="no final reply"):
        asyncio.run(contrast_stage.build_contrast_cases(gen, context, task))
    assert task.construction["failed_case"]["id"] == "heldout_alternative"
    # An unfinished rollout is repaired once before the packet fails
    assert runs.count("heldout_alternative") == 2
    admitted = [case["id"] for case in task.construction["cases"]]
    assert admitted[0] == "near_miss" and "heldout_alternative" not in admitted
