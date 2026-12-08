"""Construction boundaries: one design, disposable exploration, and feedback ownership."""

import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import src.gen.query_gen.design as design_stage
import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.propose as propose_stage
import src.gen.query_gen.review as review_stage
from src.gen.grade_gen.grade import implementation_digest
from src.gen.grade_gen.bindings import validate_binding_paths
from src.data.process_data import _gold_tool_calls
from src.gen import Gen, GenContextManager
from src.gen.grade_gen import GradeGen, GradeGenContext
from src.gen.grade_gen.grade import grade_spec_from_contract
from src.gen.grade_gen.state import parse_edits, validate_context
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
from src.gen.query_gen.run import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.task_contract import (
    MAX_CHECKS, TaskCheck, TaskSpec, load_task_spec, parse_proposal, parse_task_spec, validate_check_results,
)
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.parser import parse_structured_output
from src.gen.env_gen.checks import is_read_tool
from src.gen.query_gen.complexity import count_tool_calls, reference_profile
from src.gen.query_gen.execute import _parse_judge_verdict
from tests.test_envgen_default_state import _bind_scripted_tools, _scripted_output


_LEVERS = [
    {"lever": "implicit_reference", "realization": "The user names Alice, not her record id"},
    {"lever": "affected_set", "realization": "The solver must find which record is Alice's"},
]


def _design():
    return parse_task_spec({
        "goal": "Finish Alice's request",
        "rationale": "Confirm the matching record and act on it",
        "levers": _LEVERS,
        "checks": [{
            "id": "finish", "kind": "subgoal", "intent": "Correct record is finished",
            "depends_on": [], "evidence_kind": "state", "mistake": "Act on the wrong record",
        }],
        "required_evidence": [{"fact": "record identity", "source": "public lookup"}],
    })


def _proposal():
    return {
        "task": {"request": "Mark Alice done.", "reference_reply": "Alice is done."},
        "tool_calls": [{
            "id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"},
        }],
        "evidence": {"finish": {
            "task_description": "Mark Alice done",
        }},
    }


def _bound_proposal():
    result = _proposal()
    result["evidence"]["finish"]["binding"] = {
        "assertions": [{"id": "done", "op": "rows_equal", "scope": "Alice's record in Env",
                        "fields": ["name", "done"], "expected": [{"name": "Alice", "done": True}],
                        "sources": [{"kind": "request", "quote": "Mark Alice done"}]}],
        "allowed_variation": "Any supported route; generated record ids may vary.",
        "mutations": [{"env": "Env", "collection": "records", "fields": [["done"]],
                       "create": False, "delete": False,
                       "reason": "Requested completion on the observed Alice record; other fields protected"}],
    }
    return result


@pytest.mark.parametrize("nested", [False, True])
def test_proposal_rejects_executable_plan_references_in_binding_literals(nested):
    packet = _bound_proposal()
    ref = {"$from": {"call": "mark", "path": ["id"]}}
    packet["evidence"]["finish"]["binding"]["assertions"][0]["expected"][0]["name"] = (
        {"ordinary": [ref]} if nested else ref
    )
    with pytest.raises(ModelOutputValidationError, match=r"cannot contain \$from"):
        parse_proposal(packet, design=_design(), tool_names={"Env_mark"}, max_steps=3, require_bindings=True)


def test_proposal_accepts_nested_ordinary_binding_literals():
    packet = _bound_proposal()
    expected = [{"name": {"ordinary": ["Alice", {"call": "mark", "path": ["id"]}]}, "done": True}]
    packet["evidence"]["finish"]["binding"]["assertions"][0]["expected"] = expected
    parsed = parse_proposal(packet, design=_design(), tool_names={"Env_mark"}, max_steps=3, require_bindings=True)
    assert parsed["evidence"]["finish"]["binding"]["assertions"][0]["expected"] == expected


@pytest.mark.parametrize("mode", ["repair", "full_packet", "extra_field", "inherited_change", "unsupported", "rejection", "missing_reference"])
def test_binding_only_propose_freezes_host_fields_and_reuses_capture(monkeypatch, mode):
    public_input = "  Use the signed correction, not the draft.\n"
    context = QueryGenContext(config=None, id="binding-only", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00",
        phases=[Phase(id="phase", event=Event(description="Start", public_input=public_input))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    full = _bound_proposal()
    task = Task(query="  Mark Alice done.\n\nPublic input:\n" + public_input, spec=_design(), reference=Attempt(
        termination_reason="assistant_final"), construction={
        "reference_reply": "  Done — ungraded reply.\n", "tool_calls": deepcopy(full["tool_calls"]),
        "original_request": "  Mark Alice done using any supported route.\n\nPublic input:\n" + public_input,
    })
    frozen = (task.query, task.construction["original_request"], task.construction["reference_reply"],
              deepcopy(task.construction["tool_calls"]), deepcopy(task.spec))
    reference = task.reference
    packet = {"evidence": deepcopy(full["evidence"])}
    preserved = {}
    if mode == "full_packet":
        packet = full
    elif mode == "extra_field":
        packet["task"] = full["task"]
    elif mode == "inherited_change":
        preserved = deepcopy(full["evidence"])
        packet["evidence"]["finish"]["binding"]["allowed_variation"] = "Changed inherited predicate"
    elif mode == "unsupported":
        packet["evidence"]["finish"]["binding"]["assertions"][0]["op"] = "invented_operation"
    elif mode == "rejection":
        packet = {"rejection": {"reason": "inaccessible_evidence", "evidence": "No observable relation"}}
    elif mode == "missing_reference":
        task.reference = reference = None
    loop = AsyncMock(return_value=([
        {"role": "assistant", "content": json.dumps(packet)},
    ], {}, "assistant_final", {}))
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    execute_calls = Mock(side_effect=AssertionError("Binding repair must reuse the retained reference"))
    monkeypatch.setattr(execute_stage, "execute_calls", execute_calls)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="ProposeAgent"),
                          config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24), context_manager=GenContextManager())
    run = propose_stage.propose(gen, context, task, sub_id="binding", binding_only=True, preserved_evidence=preserved)
    if mode == "missing_reference":
        with pytest.raises(ValueError, match="requires the retained reference"):
            asyncio.run(run)
        loop.assert_not_awaited()
    elif mode in {"repair", "rejection"}:
        assert asyncio.run(run) == packet
        assert loop.await_count == 1
    else:
        with pytest.raises((ModelOutputError, ModelOutputValidationError)):
            asyncio.run(run)
    assert (task.query, task.construction["original_request"], task.construction["reference_reply"],
            task.construction["tool_calls"], task.spec) == frozen
    assert task.reference is reference
    execute_calls.assert_not_called()


def test_design_requires_known_distinct_levers_and_a_mistake_per_check():
    raw = asdict(_design())
    for levers, message in (
        (raw["levers"] * 3, "0 to 4"),
        ([{"lever": "call_count", "realization": "Many calls"}, *raw["levers"]], "must be one of"),
        ([raw["levers"][0], raw["levers"][0]], "listed twice"),
    ):
        with pytest.raises(ModelOutputValidationError, match=message):
            parse_task_spec({**raw, "levers": levers})
    del raw["checks"][0]["mistake"]
    with pytest.raises(ModelOutputValidationError, match="exactly"):
        parse_task_spec(raw)


def test_zero_lever_routine_design_still_requires_a_state_outcome():
    raw = {"goal": "Mark Alice done", "rationale": "A routine authorized update", "levers": [],
           "checks": [{"id": "finish", "intent": "Alice is done", "evidence_kind": "state",
                       "mistake": "Leave Alice pending"}]}
    spec = parse_task_spec(raw, authoring=True)
    assert spec.levers == [] and spec.checks[0].evidence_kind == "state"
    packet = _review()
    packet["levers"] = []
    result = parse_review(packet, spec, "Mark Alice done.", _bound_proposal()["evidence"])
    assert result["accepted"] and result["items"]["quality"]["family"] == "routine_execution"
    raw["checks"][0]["evidence_kind"] = "preservation"
    with pytest.raises(ModelOutputValidationError):
        parse_task_spec(raw, authoring=True)


def test_review_sentence_inventory_keeps_single_token_structured_facts():
    fields = ["ticket:INC-42", "priority:urgent", '{"approved":true}']
    request = "Close the approved ticket.\n" + "\n".join(f"- {field}" for field in fields)
    sentences = review_stage.request_sentences(request)
    assert sentences[1:] == fields
    assert len(sentences) == 1 + len(fields)


def test_design_inventory_exposes_progress_without_record_identities():
    state = {"Desk": {
        "records": {
            "secret-1": {"id": "secret-1", "status": "pending", "is_returned": False,
                         "facility_state": "TN"},
            "secret-2": {"id": "secret-2", "status": "done", "is_returned": True,
                         "facility_state": "TN"},
        },
        "empty_queue": {},
        "counters": {"records": 3},
    }}
    inventory = json.loads(design_stage.render_opening_inventory(state))
    assert inventory["Desk"]["collections"] == {
        "records": {"rows": 2, "facets": {
            "is_returned": {"true": 1, "observed": 2},
            "status": {"done": 1, "pending": 1},
        }},
        "empty_queue": {"rows": 0},
    }
    assert "secret-1" not in json.dumps(inventory)
    assert "facility_state" not in json.dumps(inventory)
    crowded = {"Desk": {f"queue_{index}": {} for index in range(25)}}
    bounded = json.loads(design_stage.render_opening_inventory(crowded))["Desk"]
    assert len(bounded["collections"]) == 20
    assert bounded["omitted_collections"] == 5


def test_propose_maps_every_design_goal_to_task_and_calls():
    design = _design()
    packet = parse_proposal(_proposal(), design=design, tool_names={"Env_mark"}, max_steps=3)
    assert set(packet) == {"task", "tool_calls", "evidence"}
    assert packet["evidence"]["finish"] == {"task_description": "Mark Alice done"}

    wrong = deepcopy(_proposal())
    wrong["evidence"]["other"] = wrong["evidence"].pop("finish")
    with pytest.raises(ModelOutputValidationError, match="Design goal IDs"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    wrong = deepcopy(_proposal())
    wrong["evidence"]["finish"]["task_description"] = "A hidden requirement"
    with pytest.raises(ModelOutputValidationError, match="quote task.request"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    # A world-determined obligation may rest on a public basis instead of a request quote
    implied = deepcopy(_proposal())
    implied["evidence"]["finish"] = {"basis": "The hold policy requires closing matched records"}
    assert parse_proposal(implied, design=design, tool_names={"Env_mark"}, max_steps=3)["evidence"]["finish"] == {
        "basis": "The hold policy requires closing matched records"}
    for item in ([], {}, {"tool_calls_proof": ["mark"]}, {"basis": " "}):
        wrong = deepcopy(_proposal())
        wrong["evidence"]["finish"] = item
        with pytest.raises(ModelOutputValidationError):
            parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    wrong = deepcopy(_proposal())
    wrong["task"]["database_paths"] = ["/Env/items/Alice"]
    with pytest.raises(ModelOutputValidationError, match="task needs exactly"):
        parse_proposal(wrong, design=design, tool_names={"Env_mark"}, max_steps=3)

    oversized = deepcopy(_proposal())
    oversized["tool_calls"] *= 4
    with pytest.raises(ModelOutputValidationError, match="1-3 public calls"):
        parse_proposal(oversized, design=design, tool_names={"Env_mark"}, max_steps=3)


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


@pytest.mark.parametrize("call", [["lookup"], {"id": "lookup"}, None, 1, True])
def test_proposal_rejects_non_string_tool_reference_with_correctable_error(call):
    proposal = _proposal()
    proposal["tool_calls"].insert(0, {
        "id": "lookup", "tool": "Env_lookup", "arguments": {"name": "Alice"},
    })
    proposal["tool_calls"][1]["arguments"] = {
        "payload": {"references": [{"$from": {"call": call, "path": ["name"]}}]},
    }
    with pytest.raises(ModelOutputValidationError, match="string ID of an earlier call"):
        parse_proposal(
            proposal, design=_design(), tool_names={"Env_lookup", "Env_mark"}, max_steps=3,
        )


def test_proposal_references_only_earlier_tool_results():
    proposal = _proposal()
    proposal["tool_calls"].insert(0, {
        "id": "lookup", "tool": "Env_lookup", "arguments": {"name": "Alice"},
    })
    proposal["tool_calls"][1]["arguments"] = {
        "name": {"$from": {"call": "lookup", "path": ["name"]}},
    }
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


@pytest.mark.parametrize("reason, accepted", [("repeated_failure", True), ("max_step", False)])
def test_propose_keeps_the_packet_forced_by_the_futility_fuse(monkeypatch, reason, accepted):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(description="Start"))],
        )],
        assistant_tools=[{"function": {"name": "Env_mark"}}],
    )
    context.start_turn()
    trajectory = [
        {"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]},
        {"role": "assistant", "content": f"<proposal>{json.dumps(_bound_proposal())}</proposal>"},
    ]
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, reason, {})))
    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", lambda *_args: None)
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24),
        context_manager=GenContextManager(),
    )
    run = propose_stage.propose(gen, context, Task(spec=_design()), sub_id="proposal")
    if accepted:
        assert asyncio.run(run)["task"] == _proposal()["task"]
    else:
        with pytest.raises((ModelOutputError, ModelOutputValidationError), match="max_step"):
            asyncio.run(run)


def test_futility_warning_keeps_the_whole_result():
    counts = {}
    record = json.dumps({"id": "R-1", "notes": "x" * 500, "amount": 42})
    shown = [execute_stage._fused_result(counts, 3, "Env_get", {"id": "R-1"}, record) for _ in range(3)]
    assert shown[:2] == [record, record]
    assert shown[2] != record and shown[2].endswith(record)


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
    packet = _bound_proposal()
    malformed = {**packet, "purpose": "An extra non-contract field"}
    explored = [{"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]},
                {"role": "assistant", "content": f"<proposal>{json.dumps(malformed)}</proposal>"}]
    corrected = [{"role": "assistant", "content": f"<proposal>{json.dumps(packet)}</proposal>"}]
    runs = iter([explored, corrected])

    async def loop(gen, context, agent, prompt, *, sub_id, **_kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        return next(runs), {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", lambda *_args: None)
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24, output_max_retries=1),
        context_manager=GenContextManager(),
    )
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert result["task"] == _proposal()["task"]
    assert result["tool_calls"] == packet["tool_calls"] and result["evidence"] == packet["evidence"]
    assert task.construction["exploration"]["tool_calls"] == 1

    # Neither run explored, so the retry cannot skip exploration
    runs = iter([corrected, corrected])
    with pytest.raises(ModelOutputError, match="exploratory"):
        asyncio.run(propose_stage.propose(gen, context, Task(spec=_design()), sub_id="proposal"))


@pytest.mark.parametrize("retry_kind", ["binding", "output"])
def test_propose_preserves_first_request_before_validation_and_across_saved_retries(monkeypatch, retry_kind):
    context = QueryGenContext(config=None, id="intent-retry", scenarios=[Scenario(
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    turn = context.start_turn()
    original = "Mark Alice done using any supported route."
    invalid = _bound_proposal()
    invalid["task"]["request"] = original
    invalid["extra"] = "Invalid packet shape"
    narrowed = _bound_proposal()
    narrowed["task"]["request"] = "Mark Alice done using only the reference route."
    prompts = []

    async def loop(gen, context, agent, prompt, *, sub_id, reset_note, **_kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        prompts.append((prompt, reset_note))
        trajectory = ([{"role": "assistant", "tools": [{"name": "Env_mark"}]}]
                      if len(prompts) == 1 else [])
        trajectory.append({"role": "assistant", "content": json.dumps(invalid if len(prompts) == 1 else narrowed)})
        return trajectory, {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", lambda *_args: None)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="Propose"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24), context_manager=GenContextManager())
    task = Task(spec=_design())
    if retry_kind == "output":
        task.construction["_binding_retries_used"] = 2
    turn.tasks.append(task)
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    task.query = result["task"]["request"]
    assert len(prompts) == 2 and original in prompts[1][1]
    assert review_stage.original_request(context, task) == original
    restored = load_turn(asdict(turn))
    restored_task = restored.tasks[0]
    assert review_stage.original_request(SimpleNamespace(current_turn=restored), restored_task) == original


def test_propose_corrects_all_opening_paths_in_session_before_reference_execution(monkeypatch):
    opening = {"Env": {"items": {"Alice@1": {"name": "Alice"}}, "holds": {"H1@2": {"status": "open"}}}}
    context = QueryGenContext(config=None, id="test", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state=opening,
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": name}} for name in ("Env_mark", "Env_lookup")])
    context.start_turn()
    packet = _bound_proposal()
    sources = packet["evidence"]["finish"]["binding"]["assertions"][0]["sources"]
    sources.extend([
        {"kind": "initial", "env": "Env", "path": ["items", "Alice@1"], "tool": "Env_lookup"},
        {"kind": "initial", "env": "Env", "path": ["holds", "H1@2"], "tool": "Env_lookup"},
    ])
    invalid = deepcopy(packet)
    invalid_sources = invalid["evidence"]["finish"]["binding"]["assertions"][0]["sources"]
    invalid_sources[1]["path"][-1] = "Alice"
    invalid_sources[2]["path"][-1] = "H1"
    sessions, feedback = [], []
    reference = Attempt(final_state=deepcopy(opening), termination_reason="assistant_final")
    execute_calls = Mock(return_value=(reference, ""))
    monkeypatch.setattr(execute_stage, "execute_calls", execute_calls)

    async def loop(gen, context, agent, prompt, *, sub_id, **_kwargs):
        assert execute_calls.call_count == 0 # Invalid paths never execute their reference plan.
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        sessions.append(gen.context_manager.get_session(context.id, sub_id))
        feedback.append(gen.context_manager.get_prompt(context.id, sub_id))
        first = len(sessions) == 1
        trajectory = [{"role": "assistant", "content": "", "tools": [{"name": "Env_lookup"}]}] if first else []
        trajectory.append({"role": "assistant", "content": json.dumps(invalid if first else packet)})
        return trajectory, {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24), context_manager=GenContextManager())
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert result == packet
    assert len(sessions) == 2 and sessions[0] is sessions[1]
    assert feedback[0] is None
    assert "['items', 'Alice']" in feedback[1] and "Alice@1" in feedback[1]
    assert "['holds', 'H1']" in feedback[1] and "H1@2" in feedback[1]
    assert execute_calls.call_count == 1 and task.reference is reference
    assert task.construction["exploration"]["tool_calls"] == 1


def test_design_evidence_and_judge_share_the_same_goal_ids():
    design = parse_task_spec({
        "goal": "Finish Alice's request without closing Bob's",
        "rationale": "Match the subject before changing status",
        "levers": _LEVERS,
        "checks": [
            {"id": "finish", "kind": "subgoal", "intent": "Alice is finished",
             "depends_on": [], "evidence_kind": "state", "mistake": "Act on the wrong record"},
            {"id": "preserve_bob", "kind": "constraint", "intent": "Bob remains open",
             "depends_on": ["finish"], "evidence_kind": "preservation", "mistake": "Act on the wrong record"},
        ],
    })
    packet = _proposal()
    packet["task"]["request"] = "Mark Alice done and leave Bob open."
    packet["evidence"]["preserve_bob"] = {
        "task_description": "leave Bob open",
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
    # Stored specs keep their kind; depends_on is dropped. Authoring writes neither.
    assert design.checks[1].kind == "constraint" and "depends_on" not in asdict(design.checks[1])
    authored = {**{key: value for key, value in asdict(design).items() if key != "required_evidence"}, "checks": [
        {key: value for key, value in asdict(check).items() if key != "kind"} for check in design.checks
    ]}
    # required_evidence is legacy: stored specs load it, authoring rejects it
    with pytest.raises(ModelOutputValidationError, match="exactly"):
        parse_task_spec({**authored, "required_evidence": []}, authoring=True)
    assert [check.kind for check in parse_task_spec(authored, authoring=True).checks] == ["subgoal", "constraint"]
    with pytest.raises(ModelOutputValidationError, match="must contain exactly"):
        parse_task_spec({**authored, "checks": [{**authored["checks"][0], "depends_on": []}]}, authoring=True)


def test_checkpoint_task_spec_requires_the_current_complete_shape():
    with pytest.raises(ValueError, match="exactly"):
        load_task_spec({})


def test_checkpoint_loader_ignores_retired_fields_but_requires_current_ones():
    payload = asdict(Turn())
    assert load_turn({**payload, "assistant_memory": []}) == Turn()
    with pytest.raises(ValueError, match="must contain"):
        load_turn({key: value for key, value in payload.items() if key != "advance"})


def test_no_argument_reference_calls_are_exportable():
    trajectory = [{
        "role": "assistant",
        "tools": [{"name": "Env_list", "arguments": {}}],
    }]
    assert _gold_tool_calls(trajectory) == [{"name": "Env_list", "arguments": {}}]


def _review(verdict="ok", problem="", leak="", clauses=None, *, request="Mark Alice done."):
    packet = {
        "checks": [{"check_id": "finish", "verdict": verdict, "problem": problem}],
        "levers": [{"lever": "implicit_reference", "leak": leak, "choice_id": ""},
                   {"lever": "affected_set", "leak": "", "choice_id": ""}],
        "quality": {"family": "routine_execution", "presentation": "short_request", "naturalness": "",
                    "intent_drift": "", "decision_delta": "", "choices": [], "goal_narrowing": ""},
        "clauses": clauses if clauses is not None else [
            {"sentence": 1, "kind": "obligation", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
             "mandatory_fields": {"Env.records.name": ["finish", "done", "name"],
                                  "Env.records.done": ["finish", "done", "done"]},
             "why": "done compares Alice's name and completed status on the same row", "problem": "", "violation": ""},
        ],
    }
    for clause in packet["clauses"]:
        clause.setdefault("exceptions", [])
        clause.setdefault("evidence_modes", ["context" if clause["kind"] == "context" else "state"])
        clause.setdefault("satisfiable", "yes")
    return packet


def test_review_derives_acceptance_and_owner_from_items():
    accepted = parse_review(_review(), _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    assert accepted["accepted"] and accepted["feedback"] == []
    rejected = parse_review(_review("design", "Unsupported target"), _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    assert not rejected["accepted"]
    assert [(item["check_id"], item["owner"]) for item in rejected["feedback"]] == [("finish", "design")]
    with pytest.raises(AssertionError):
        parse_review(_review("design"), _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    with pytest.raises(AssertionError):
        parse_review({**_review(), "levers": _review()["levers"][:1]}, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


@pytest.mark.parametrize("mutation", ["missing_decision", "missing_evidence", "duplicate_decision",
                                     "unknown_choice", "leaked_decision", "unrealized_delta", "drift_delta"])
def test_review_rejects_missing_or_contradictory_decision_evidence(mutation):
    packet = _review()
    choice = {"id": "eligible", "kind": "consumer_selected", "decision": "Choose the eligible record",
              "evidence": "Public lookup distinguishes eligibility"}
    packet["quality"]["choices"] = [choice]
    lever = packet["levers"][0]
    lever["choice_id"] = choice["id"]
    if mutation.startswith("missing_"):
        del choice[mutation.removeprefix("missing_")]
    elif mutation == "duplicate_decision":
        lever["decision"] = choice["decision"]  # No second authority, even an exact duplicate.
    elif mutation == "unknown_choice":
        lever["choice_id"] = "not_recorded"
    elif mutation == "leaked_decision":
        lever["leak"] = "Alice"
    else:
        packet["quality"]["decision_delta"] = "Choose a new supported treatment"
        if mutation == "drift_delta":
            packet["quality"]["intent_drift"] = "Repair excludes an originally supported treatment"
        else:
            lever["choice_id"] = ""
    with pytest.raises(AssertionError):
        parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


def test_review_retains_evidenced_decisions_and_unrealized_levers_separately():
    packet = _review()
    packet["levers"][1]["choice_id"] = "eligibility"
    packet["quality"]["choices"] = [{"id": "eligibility", "kind": "consumer_selected",
                                     "decision": "Resolve eligibility using current approval, not the stale status",
                                     "evidence": "Env_list shows stale status; public approval rule and Env_get resolve it"}]
    packet["quality"]["family"] = "adjudication"
    result = parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    assert result["accepted"] and result["items"] == packet
    assert not result["items"]["levers"][0]["choice_id"]


@pytest.mark.parametrize("field,value", [("family", "unsupported"), ("presentation", "unsupported"),
                                        ("naturalness", False), ("intent_drift", []), ("decision_delta", None)])
def test_review_requires_supported_quality_labels_and_text_fields(field, value):
    packet = _review()
    packet["quality"][field] = value
    with pytest.raises(AssertionError):
        parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


_MALFORMED_REVIEWS = [
    pytest.param(json.dumps(_review([])), id="list-verdict"),
    pytest.param(json.dumps(_review({})), id="object-verdict"),
    pytest.param("[]", id="empty-list"),
    pytest.param("{}", id="empty-object"),
    pytest.param("null", id="null"),
    pytest.param(json.dumps(_review(clauses=[{
        **_review()["clauses"][0], "coverage": "unknown",
    }])), id="invalid-coverage"),
]


@pytest.fixture
def review_verifier():
    context = SimpleNamespace(id="review-test", turns=[], current_turn=SimpleNamespace(init_state={}))
    task = Task(
        query="Mark Alice done.", spec=_design(),
        construction={"evidence": _bound_proposal()["evidence"], "tool_calls": []},
        reference=Attempt(judge=Judge(decision=True, evidence="Done", check_results={"finish": True},
                                      request_satisfied=True)),
    )
    gen = SimpleNamespace(
        config=SimpleNamespace(output_max_retries=1, max_sdk_turns=3, max_evidence_item_chars=1000),
        context_manager=GenContextManager(),
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
        _active_envs=lambda _context: [],
        tool_manager=SimpleNamespace(filter_tools=lambda _active: []),
        _run_agent=AsyncMock(),
        log=AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs["output"].final_output)),
    )
    gen._run_stage = QueryGen._run_stage.__get__(gen)
    yield gen, context, task
    gen.context_manager.close_session(context.id)


@pytest.mark.parametrize("payload", _MALFORMED_REVIEWS)
def test_review_retries_malformed_payload_with_a_fresh_session(review_verifier, payload):
    gen, context, task = review_verifier
    gen._run_agent.side_effect = [
        SimpleNamespace(final_output=f"<review>{payload}</review>"),
        SimpleNamespace(final_output=f"<review>{json.dumps(_review())}</review>"),
    ]

    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))

    assert result["accepted"] and result["feedback"] == []
    first, second = gen._run_agent.await_args_list
    assert first.kwargs["session"] is not second.kwargs["session"]
    assert gen.context_manager.get_prompt_contract(context.id, "review") is None


@pytest.mark.parametrize("promote", [False, True])
def test_leak_citation_repair_cannot_upgrade_public_given_difficulty(review_verifier, promote):
    gen, context, task = review_verifier
    rejected = _review(leak="The user already picked Alice")
    rejected["quality"]["choices"] = [{"id": "recipient", "kind": "public_given",
        "decision": "Act on Alice", "evidence": "The request explicitly names Alice"}]
    corrected = deepcopy(rejected)
    corrected["levers"][0]["leak"] = ""
    if promote:
        corrected["quality"]["choices"][0]["kind"] = "consumer_selected"
        corrected["levers"][0]["choice_id"] = "recipient"
    frozen = deepcopy((task.query, task.spec, task.reference, task.construction["evidence"]))
    gen._run_agent.side_effect = [SimpleNamespace(final_output=f"<review>{json.dumps(packet)}</review>")
                                 for packet in (rejected, corrected)]
    if promote:
        with pytest.raises(ModelOutputError, match="Citation repair cannot change quality classifications"):
            asyncio.run(review_stage.review(gen, context, task, sub_id="review"))
        assert task.construction["_review_quote_claims"]["choices"] == {"recipient": "public_given"}
    else:
        result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))
        assert result["accepted"]
        assert result["items"]["quality"]["choices"][0]["kind"] == "public_given"
        assert all(not lever["choice_id"] for lever in result["items"]["levers"])
        assert "_review_quote_claims" not in task.construction
    assert (task.query, task.spec, task.reference, task.construction["evidence"]) == frozen


def _generated_link_review(task):
    task.spec.checks.append(TaskCheck("link", "subgoal", "Keep the source relationship", "state", "Wrong source"))
    task.construction["evidence"]["link"] = {"task_description": "Link Alice's completion", "binding": {
        "assertions": [{"id": "same_reference", "op": "rows_equal", "scope": "Alice and her source",
                        "fields": ["matches"], "expected": [{"matches": True}],
                        "sources": [{"kind": "request", "quote": "Mark Alice done"}]}],
        "allowed_variation": "Generated spelling may vary while the relationship holds"}}
    packet = _review()
    packet["checks"].append({"check_id": "link", "verdict": "ok", "problem": ""})
    packet["clauses"][0]["mandatory_fields"]["Env.records.source_id"] = ["link", "same_reference", "matches"]
    return packet


@pytest.mark.parametrize("defect", ["foreign_assertion", "unprojected_field"])
def test_generated_ledger_retries_review_and_accepts_existing_foreign_link_without_candidate_mutation(
        review_verifier, defect):
    gen, context, task = review_verifier
    incomplete = _generated_link_review(task)
    path = "Env.records.source_id"
    ledger = incomplete["clauses"][0]["mandatory_fields"]
    if defect == "foreign_assertion":
        ledger[path] = ["finish", "same_reference", "matches"]
    elif defect == "unprojected_field":
        ledger[path] = ["link", "same_reference", "invented"]
    corrected = deepcopy(incomplete)
    corrected["clauses"][0]["mandatory_fields"][path] = ["link", "same_reference", "matches"]
    construction, spec, reference = deepcopy((task.construction, task.spec, task.reference))
    gen._run_agent.side_effect = [
        SimpleNamespace(final_output=f"<review>{json.dumps(packet)}</review>")
        for packet in (incomplete, corrected)
    ]

    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))

    assert result["accepted"] and result["feedback"] == []
    assert gen._run_agent.await_count == 2
    first, second = gen._run_agent.await_args_list
    assert first.kwargs["session"] is not second.kwargs["session"]
    assert (task.construction, task.spec, task.reference) == (construction, spec, reference)
    assert gen.context_manager.get_prompt_contract(context.id, "review") is None


def test_generated_relationship_gap_rejects_without_a_format_retry(review_verifier):
    gen, context, task = review_verifier
    packet = _generated_link_review(task)
    # A material relationship with no comparison is a candidate defect, not a formatting retry.
    del task.construction["evidence"]["link"]
    task.spec.checks.pop()
    packet["checks"].pop()
    packet["checks"][0].update(verdict="propose", problem="The required source relationship is not bound")
    packet["clauses"][0]["mandatory_fields"]["Env.records.source_id"] = []
    construction = deepcopy(task.construction)
    gen._run_agent.return_value = SimpleNamespace(final_output=f"<review>{json.dumps(packet)}</review>")

    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))

    assert not result["accepted"] and gen._run_agent.await_count == 1
    assert all(item["owner"] == "propose" for item in result["feedback"])
    assert "required source relationship" in result["feedback"][0]["problem"]
    assert any("no compared-field disposition" in item["problem"] for item in result["feedback"])
    assert task.construction == construction


def test_generated_ledger_exhaustion_is_bounded_infrastructure_not_candidate_repair(monkeypatch, review_verifier):
    gen, context, task = review_verifier
    incomplete = _generated_link_review(task)
    incomplete["clauses"][0]["mandatory_fields"]["Env.records.source_id"] = ["link", "same_reference", "invented"]
    gen._run_agent.return_value = SimpleNamespace(final_output=f"<review>{json.dumps(incomplete)}</review>")
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={
        "decision": True, "evidence": "Publicly derivable",
    }))
    noop = AsyncMock(return_value={"finish": False, "link": False})
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    construction = deepcopy(task.construction)

    result = asyncio.run(judge_candidate(gen, context, task))

    assert not result["accepted"] and result["route"] == "infrastructure" and result["reason"] == "unverified"
    assert [(item["judge"], item["owner"]) for item in result["feedback"]] == [("review", "infrastructure")]
    assert gen._run_agent.await_count == 2
    assert task.construction["evidence"] == construction["evidence"]
    assert gen.context_manager.prompt_contracts == {}
    noop.assert_not_awaited()


@pytest.mark.parametrize("payload", _MALFORMED_REVIEWS)
def test_real_review_exhaustion_is_infrastructure_not_a_proposal_defect(monkeypatch, review_verifier, payload):
    gen, context, task = review_verifier
    gen._run_agent.return_value = SimpleNamespace(final_output=f"<review>{payload}</review>")
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={
        "decision": True, "evidence": "Publicly derivable",
    }))
    noop = AsyncMock(return_value={"finish": False})
    monkeypatch.setattr(execute_stage, "judge_noop", noop)

    result = asyncio.run(judge_candidate(gen, context, task))

    assert not result["accepted"] and result["route"] == "infrastructure" and result["reason"] == "unverified"
    assert [(item["judge"], item["owner"]) for item in result["feedback"]] == [("review", "infrastructure")]
    assert gen._run_agent.await_count == 2
    assert gen.context_manager.prompt_contracts == {}
    noop.assert_not_awaited()


def test_review_prefers_a_parsed_payload_over_a_later_prose_tag():
    output = parse_structured_output(f"<review>{json.dumps(_review())}</review><review>commentary</review>")
    result = parse_review(output["review"], _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    assert result["accepted"] and result["items"] == _review()


def test_review_leaks_need_exact_quotes_and_response_only_work_routes_to_design():
    request = "Mark Alice (record R-7) done. Send me a rundown."
    clauses = [
        {"sentence": 1, "kind": "obligation", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
         "mandatory_fields": {"Env.records.name": ["finish", "done", "name"],
                              "Env.records.done": ["finish", "done", "done"]},
         "why": "done compares Alice's name and status", "problem": "", "violation": ""},
        {"sentence": 2, "kind": "obligation", "coverage": "unsupported", "assertions": {}, "mandatory_fields": {},
         "why": "The requested rundown is only in the ungraded final reply", "problem": "reply only", "violation": "",
         "evidence_modes": ["reply"], "satisfiable": "yes"},
    ]
    result = parse_review(_review(leak="record R-7", clauses=clauses, request=request), _design(), request, _bound_proposal()["evidence"])
    assert [item["owner"] for item in result["feedback"]] == ["propose", "design"]
    with pytest.raises(ModelOutputValidationError):
        parse_review(_review(leak="record R-9", clauses=clauses, request=request), _design(), request, _bound_proposal()["evidence"])


def test_review_must_map_every_request_sentence_in_order():
    request = "Mark Alice done. Leave Bob as is."
    with pytest.raises(AssertionError, match="every numbered request sentence"):
        parse_review(_review(), _design(), request, _bound_proposal()["evidence"])
    evidence = _bound_proposal()["evidence"]
    assertion = evidence["finish"]["binding"]["assertions"][0]
    assertion.update(op="rows_include", scope="Alice and Bob's records in Env",
                     extras="Other selected records may have any status")
    clauses = [
        {"sentence": 1, "kind": "obligation", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
         "mandatory_fields": {"Env.records.name": ["finish", "done", "name"],
                              "Env.records.done": ["finish", "done", "done"]},
         "why": "done compares Alice's name and status", "problem": "", "violation": ""},
        {"sentence": 2, "kind": "prohibition", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
         "mandatory_fields": {},
         "why": "done selects Alice and Bob but only requires Alice's completed row; Bob's status is unconstrained",
         "problem": "Bob is not protected", "violation": "close Bob too"},
    ]
    result = parse_review(_review(clauses=clauses, request=request), _design(), request, evidence)
    assert "only partly graded" in result["feedback"][0]["problem"] and "close Bob too" in result["feedback"][0]["problem"]
    clauses[1]["violation"] = ""
    result = parse_review(_review(clauses=clauses, request=request), _design(), request, evidence)
    assert not result["accepted"] and "Bob is not protected" in result["feedback"][0]["problem"]


@pytest.mark.parametrize("kind,why,problem,violation,accepted", [
    ("prohibition", "The host rejects changes to Bob, which no assertion selects", "", "", True),
    ("prohibition", "", "", "", False),
    ("prohibition", "The host covers only unselected records", "Bob is selected", "", False),
    ("prohibition", "The host covers only final changes", "", "change Bob then undo it", False),
    ("obligation", "An outcome still needs an assertion", "", "", False),
])
def test_review_accepts_only_explained_host_covered_checkless_prohibitions(kind, why, problem, violation, accepted):
    clauses = [
        {"sentence": 1, "kind": "obligation", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
         "mandatory_fields": {"Env.records.name": ["finish", "done", "name"],
                              "Env.records.done": ["finish", "done", "done"]},
         "why": "done compares Alice's name and status", "problem": "", "violation": ""},
        {"sentence": 2, "kind": kind, "coverage": "covered", "assertions": {}, "mandatory_fields": {},
         "why": why, "problem": problem, "violation": violation},
    ]
    request = "Mark Alice done. Leave Bob as is."
    result = parse_review(_review(clauses=clauses, request=request), _design(), request, _bound_proposal()["evidence"])
    assert result["accepted"] is accepted
    if not accepted:
        assert [(item["owner"], item["check_id"]) for item in result["feedback"]] == [("propose", "task")]


def test_review_refuses_missing_material_value_and_accepts_full_coverage():
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn

    request = "Mark Alice's inspection done for climate zone 5B."
    spec = _design()
    evidence = _bound_proposal()["evidence"]
    evidence["finish"]["task_description"] = request
    binding = evidence["finish"]["binding"]
    binding["mutations"] = [{"env": "Env", "collection": "inspections",
                             "fields": [["done"], ["zone"], ["note"]], "create": False, "delete": False,
                             "reason": "Inspection completion and publicly permitted zone/note edits on Alice"}]
    assertion = binding["assertions"][0]
    assertion["scope"] = "Alice's inspection in Env.inspections"
    assertion["sources"] = [{"kind": "request", "quote": request}]
    opening = {"Env": {"inspections": {"a": {"name": "Alice", "done": False, "zone": "5B", "note": ""}}}}
    wrong = deepcopy(opening)
    wrong["Env"]["inspections"]["a"].update(done=True, zone="4A", note="A permitted optional note")
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "inspections", env="Env").values())
'''
    weak = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer))
    assert weak.evaluate([], opening, wrong).success

    review = _review(request=request)
    clause = review["clauses"][0]
    clause.update(why="done establishes the complete requested inspection",
                  mandatory_fields={"Env.inspections.name": ["finish", "done", "name"],
                                    "Env.inspections.done": ["finish", "done", "done"],
                                    "Env.inspections.zone": []})
    rejected = parse_review(review, spec, request, evidence)
    assert not rejected["accepted"]
    assert "Env.inspections.zone" in rejected["feedback"][0]["problem"]
    assert "no compared-field disposition" in rejected["feedback"][0]["problem"]

    assertion["fields"].append("zone")
    assertion["expected"][0]["zone"] = "5B"
    clause["assertions"]["finish"]["done"].append("zone")
    clause["mandatory_fields"]["Env.inspections.zone"] = ["finish", "done", "zone"]
    clause.update(why="done compares Alice, completed status and requested zone 5B on the same inspection; note is optional",
                  problem="")
    assert parse_review(review, spec, request, evidence)["accepted"]
    faithful = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer))
    assert not faithful.evaluate([], opening, wrong).success
    valid = deepcopy(wrong)
    valid["Env"]["inspections"]["a"]["zone"] = "5B"
    assert faithful.evaluate([], opening, valid).success


def test_review_explicit_undisposed_field_blocks_without_reviewer_warning():
    review = _review()
    review["clauses"][0]["mandatory_fields"]["Env.records.done"] = []
    result = parse_review(review, _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    assert not result["accepted"]
    assert "Env.records.done" in result["feedback"][0]["problem"]
    assert "no compared-field disposition" in result["feedback"][0]["problem"]


@pytest.mark.parametrize("mutation", ["old_schema", "unprojected_field", "unlinked_disposition"])
def test_review_requires_current_schema_and_actual_compared_fields(mutation):
    review = _review()
    clause = review["clauses"][0]
    if mutation == "old_schema":
        clause["checks"] = ["finish"]
        del clause["mandatory_fields"]
        clause["assertions"] = {"finish": ["done"]}
    elif mutation == "unprojected_field":
        clause["assertions"]["finish"]["done"].append("zone")
    else:
        clause["mandatory_fields"]["Env.records.done"] = ["finish", "done", "zone"]
    with pytest.raises((AssertionError, ModelOutputValidationError)):
        parse_review(review, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


@pytest.mark.parametrize("assertion_id", ["not_frozen", "protected"])
def test_review_cannot_claim_coverage_from_a_missing_or_another_checks_assertion(assertion_id):
    spec = _design()
    spec.checks.append(TaskCheck("keep", "constraint", "Keep Bob open", "preservation", "Close Bob"))
    evidence = _bound_proposal()["evidence"]
    evidence["keep"] = {"task_description": "Leave Bob as is", "binding": {
        "assertions": [{"id": "protected", "op": "unchanged", "scope": "Bob's record in Env",
                        "env": "Env", "path": ["inspections", "b"], "shape": "object", "where": {},
                        "ignore_fields": [], "sources": [{"kind": "request", "quote": "Leave Bob as is"}]}],
        "allowed_variation": "Any supported route preserving Bob's entire record"}}
    review = _review()
    review["checks"].append({"check_id": "keep", "verdict": "ok", "problem": ""})
    review["clauses"][0]["assertions"] = {"finish": {assertion_id: ["name", "done"]}}
    review["clauses"].append({"sentence": 2, "kind": "prohibition", "coverage": "covered",
                             "assertions": {"keep": {"protected": ["done"]}}, "mandatory_fields": {},
                             "why": "protected compares Bob's entire record", "problem": "", "violation": "",
                             "exceptions": [], "evidence_modes": ["state"], "satisfiable": "yes"})
    with pytest.raises(ModelOutputValidationError, match="frozen assertion ids"):
        parse_review(review, spec, "Mark Alice done. Leave Bob as is.", evidence)


def test_review_keeps_genuine_courtesy_and_dependent_context_without_an_extra_deliverable():
    request = "Mark Alice done. Payroll tomorrow depends on that confirmed completion. Let me know."
    clauses = [*_review()["clauses"],
               {"sentence": 2, "kind": "context", "coverage": "covered", "assertions": {"finish": {"done": ["name", "done"]}},
                "mandatory_fields": {},
                "why": "Payroll explains why the current completion matters; done compares Alice and status, not new payroll work",
                "problem": "", "violation": ""},
               {"sentence": 3, "kind": "context", "coverage": "covered", "assertions": {}, "mandatory_fields": {},
                "why": "Let me know is courtesy, not a separate deliverable", "problem": "", "violation": ""}]
    assert parse_review(_review(clauses=clauses, request=request), _design(), request, _bound_proposal()["evidence"])["accepted"]


def test_whole_request_completion_remains_unverified_for_explicit_unknown():
    satisfied, gap = execute_stage._parse_request_verdict(
        {"request_satisfied": "unknown"}, "Mark Alice done.", True)
    assert satisfied is None and gap["quote"] == "" and "unverified" in gap["problem"]


@pytest.mark.parametrize("verdict", [None, "perhaps", {"satisfied": True}, 1])
def test_whole_request_completion_rejects_malformed_verdict(verdict):
    with pytest.raises(AssertionError):
        execute_stage._parse_request_verdict({"request_satisfied": verdict}, "Mark Alice done.", True)


def test_whole_request_completion_rejects_missing_verdict():
    with pytest.raises(AssertionError):
        execute_stage._parse_request_verdict({}, "Mark Alice done.", True)


def test_expected_negative_incompletion_is_not_a_contract_gap():
    request = "Mark Alice done."
    payload = {"request_satisfied": False,
               "request_gap": {"quote": "Mark Alice done", "problem": "Alice is still open"}}
    assert execute_stage._parse_request_verdict(payload, request, False) == (False, {})
    assert execute_stage._parse_request_verdict({"request_satisfied": "unknown"}, request, False) == (None, {})
    satisfied, gap = execute_stage._parse_request_verdict(payload, request, True)
    assert satisfied is False and gap == payload["request_gap"]


def test_review_sees_each_reference_call_with_its_executed_result():
    task = Task(query="Mark Alice done.", construction={"tool_calls": _proposal()["tool_calls"]})
    task.reference = Attempt(trajectory=[
        {"role": "user", "content": "Mark Alice done."},
        {"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
        {"role": "tool", "content": "", "tools": [{"name": "Env_mark", "result": '{"due": "2026-11-07"}'}]},
        {"role": "assistant", "content": "Alice is done."},
    ])
    assert review_stage.executed_calls(task, 1000) == [{
        "id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"}, "position": 0, "ok": True,
        "result": '{"due": "2026-11-07"}',
    }]


@pytest.mark.parametrize("query_text,observed,problem", [
    ("Bill Alice's October work.", {"invoice_status": "DRAFT", "line_status": "UNBILLED"},
     "Public issuance accepts September only; drafting does not bill the requested October work"),
    ("Explain Alice's preview before posting.", {"posted": True},
     "Only a final explanation was captured; a preview result is not prior user-visible explanation"),
    ("Record the supplier's ISSUED credit status.", {"supplier_status": "unapplied"},
     "The enum has no faithful ISSUED representation or documented public alias"),
    ("Record the supplied field-varroa observation.", {"field_findings": [], "lab_report": None},
     "The supplied field finding was dropped; no laboratory result may be invented"),
])
def test_review_receives_actual_outcome_and_blocks_detected_unsupported_material_scope(
        monkeypatch, review_verifier, query_text, observed, problem):
    gen, context, task = review_verifier
    task.query = query_text
    task.construction["original_request"] = query_text
    task.construction["tool_calls"] = [{"id": "finish", "tool": "Env_finish", "arguments": {}}]
    task.reference.trajectory = [
        {"role": "user", "content": query_text},
        {"role": "assistant", "content": "", "tools": [{"name": "Env_finish", "arguments": {}}]},
        {"role": "tool", "tools": [{"name": "Env_finish", "result": observed}]},
        {"role": "assistant", "content": "Only the supported portion was completed."},
    ]
    task.reference.final_state = {"Env": {"records": {"a": observed}}}
    packet = _review(request=query_text)
    # Explicit semantic finding, not an English keyword classifier or a check-label override.
    packet["clauses"][0].update(coverage="unsupported", problem=problem)
    captured = []

    async def review_packet(*args, **kwargs):
        supplied = kwargs["context"]
        captured.append(supplied)
        assert supplied.original_request == query_text
        assert json.dumps(observed, separators=(",", ":")) in supplied.reference_records
        dialogue = json.loads(supplied.reference_dialogue)
        assert [message["content"] for message in dialogue if message["role"] == "assistant"] == [
            "", "Only the supported portion was completed.",
        ]
        assert supplied.executed_calls == [{
            "id": "finish", "tool": "Env_finish", "arguments": {}, "position": 0,
            "ok": True, "result": str(observed),
        }]
        return {"review": packet}

    gen._run_stage = review_packet
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "Derivable"}))
    backward, noop = AsyncMock(), AsyncMock()
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    frozen = deepcopy((task.reference, task.spec, task.construction["evidence"]))

    result = asyncio.run(judge_candidate(gen, context, task))

    assert len(captured) == 1 and not result["accepted"] and result["route"] == "design"
    assert all(item["reason"] == "unsupported_contract" for item in result["feedback"])
    assert (task.reference, task.spec, task.construction["evidence"]) == frozen
    backward.assert_not_awaited()
    noop.assert_not_awaited()


@pytest.mark.parametrize("kind", ["obligation", "context"])
@pytest.mark.parametrize("coverage,owner", [("missing", "propose"), ("unsupported", "design")])
def test_compound_coverage_gap_reaches_candidate_router_without_output_retry(
        monkeypatch, review_verifier, kind, coverage, owner):
    gen, context, task = review_verifier
    task.query = "Mark Alice done and preserve all the signed evidence in the completion."
    packet = _review(request=task.query)
    packet["clauses"][0].update(
        kind=kind, coverage=coverage,
        why="Name and done are compared, but the signed source's required explanation is not",
    )
    packet["clauses"][0]["evidence_modes"] = ["context" if kind == "context" else "state"]
    # Valid partial field citations and an ok check must not hide the rest of a compound clause.
    gen._run_agent.return_value = SimpleNamespace(final_output=f"<review>{json.dumps(packet)}</review>")
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={
        "decision": True, "evidence": "Publicly derivable",
    }))
    backward, noop = AsyncMock(), AsyncMock()
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    frozen = deepcopy((task.spec, task.reference, task.construction["evidence"]))

    result = asyncio.run(judge_candidate(gen, context, task))

    assert not result["accepted"] and not result["quality_only"] and result["route"] == owner
    assert [(item["judge"], item["owner"]) for item in result["feedback"]] == [("review", owner)]
    assert gen._run_agent.await_count == 1
    assert (task.spec, task.reference, task.construction["evidence"]) == frozen
    backward.assert_not_awaited()
    noop.assert_not_awaited()


def test_reference_dialogue_preserves_actual_explanation_before_post_without_using_tool_results():
    trajectory = [
        {"role": "user", "content": "Explain the preview before posting."},
        {"role": "assistant", "content": "", "tools": [{"name": "Desk_preview"}]},
        {"role": "tool", "tools": [{"name": "Desk_preview", "result": "INTERNAL_ONLY_PREVIEW"}]},
        {"role": "assistant", "content": "The charge is 12 USD: 10 base plus 2 tax."},
        {"role": "assistant", "content": "", "tools": [{"name": "Desk_post"}]},
        {"role": "assistant", "content": "Posted."},
    ]
    rendered = execute_stage._render_candidate_dialogue(trajectory)
    messages = json.loads(rendered)
    assert messages[2] == {"position": 3, "role": "assistant",
                           "content": "The charge is 12 USD: 10 base plus 2 tax.", "tools": []}
    assert messages[3]["tools"] == ["Desk_post"] and messages[3]["position"] == 4
    assert "INTERNAL_ONLY_PREVIEW" not in rendered
    # A legacy normalized event list cannot prove that no intermediate prose existed.
    assert "unverified" in execute_stage._render_candidate_dialogue([
        {"call_id": 0, "name": "Desk_post", "arguments": {}, "result": {}, "ok": True},
    ])


@pytest.mark.parametrize("padding", ["x", "\"\\\n"])
def test_bounded_dialogue_keeps_pre_post_positions_and_marks_omitted_content(padding):
    explanation = "Charge: 10 USD base plus 2 USD tax."
    trajectory = [
        {"role": "user", "content": padding * 10000},
        {"role": "assistant", "content": "", "tools": [{"name": "Desk_preview"}]},
        {"role": "tool", "tools": [{"name": "Desk_preview", "result": "internal preview"}]},
        {"role": "assistant", "content": explanation},
        {"role": "assistant", "content": "", "tools": [{"name": "Desk_post"}]},
        {"role": "assistant", "content": padding * 10000},
    ]
    original = deepcopy(trajectory)
    rendered = execute_stage._render_candidate_dialogue(trajectory, max_chars=1600)
    messages = json.loads(rendered)
    assert len(rendered) <= 1600
    assert messages[2] == {"position": 3, "role": "assistant", "content": explanation, "tools": []}
    assert messages[3]["position"] == 4 and messages[3]["tools"] == ["Desk_post"]
    assert all("omitted communication is unverified" in messages[index]["content"] for index in (0, 4))
    assert trajectory == original
    # Even when only metadata cannot fit, the renderer must not imply an empty dialogue.
    omitted = execute_stage._render_candidate_dialogue(trajectory * 100, max_chars=1600)
    assert len(omitted) <= 1600 and "500 messages" in omitted and "not proved absent" in omitted


@pytest.mark.parametrize("captured", [[], [("Env_mark", True), ("Env_extra", False)], [("Env_other", False)]])
def test_review_call_handoff_does_not_zip_away_mismatched_execution(captured):
    results = [{"recorded": name} if ok else {"error": "blocked"} for name, ok in captured]
    task = Task(construction={"tool_calls": _proposal()["tool_calls"]}, reference=Attempt(trajectory=[
        {"call_id": position, "name": name, "arguments": {"position": position},
         "result": results[position], "ok": ok} for position, (name, ok) in enumerate(captured)
    ]))
    rows = review_stage.executed_calls(task, 1000)
    assert [row["tool"] for row in rows] == [name for name, _ in captured]
    assert [row["position"] for row in rows] == list(range(len(captured)))
    assert [row["ok"] for row in rows] == [ok for _, ok in captured]
    assert all(row["id"] is None for row in rows)
    assert [row["result"] for row in rows] == [str(result) for result in results]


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
    current.plan["quality_target"] = {"family": "routine_execution", "presentation": "checklist"}
    gen = SimpleNamespace(_active_envs=lambda _context: ["Env"])

    rendered = render_context(gen, current)

    assert "private_record_id" not in rendered
    assert "secret-123" not in rendered
    assert json.dumps(current.plan["quality_target"]) in rendered


def test_original_request_tracks_one_design_not_equal_restarts_or_latest_repair():
    spec = _design()
    earlier_design = Task(query="Earlier unrelated intent", spec=deepcopy(spec))
    failed = Task(spec=spec)
    original = Task(query="Mark Alice done using any supported route.", spec=spec)
    drifted = Task(query="Mark Alice done using only the reference route.", spec=spec)
    current = Task(spec=spec)
    for candidate in (failed, original, drifted, current):
        candidate.construction["design_origin"] = 1
    context = SimpleNamespace(current_turn=SimpleNamespace(tasks=[earlier_design, failed, original, drifted, current]))
    assert review_stage.original_request(context, current) == original.query
    restarted = Task(query="A new explicit Design intent", spec=deepcopy(spec), construction={"design_origin": 5})
    context.current_turn.tasks.append(restarted)
    assert restarted.spec == spec and restarted.spec is not spec
    assert review_stage.original_request(context, restarted) == restarted.query


def test_review_receives_original_intent_and_explicit_evolution_parent(review_verifier):
    gen, context, task = review_verifier
    context.persona = "An operations engineer who naturally uses structured incident reports."
    context.current_scenario = SimpleNamespace(narrative="Resolve a reported deployment failure.")
    parent = Task(candidate_index=1, query="Perform the parent operation.", spec=replace(task.spec, goal="Parent goal"),
                  construction={"tool_calls": [], "judges": {"review": {"items": _review()}}}, reference=Attempt())
    original = Task(candidate_index=2, query="Mark Alice done using any supported route.", spec=task.spec)
    prior_repair = Task(candidate_index=3, query="Mark Alice done using only the reference route.", spec=task.spec)
    task.candidate_index = 4
    task.construction["evolution"] = {"role": "child", "parent": 1}
    for candidate in (original, prior_repair, task):
        candidate.construction["design_origin"] = 2
    context.current_turn.tasks = [parent, original, prior_repair, task]
    gen._run_stage = AsyncMock(return_value={"review": _review()})
    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))
    assert result["accepted"]
    supplied = gen._run_stage.call_args.kwargs["context"]
    assert supplied.original_request == original.query
    assert supplied.parent == {"request": parent.query, "spec": asdict(parent.spec), "executed_calls": [],
                               "review": parent.construction["judges"]["review"]["items"]}
    rendered = review_stage.get_review_agent_instructions(SimpleNamespace(context=supplied), None)
    assert original.query in rendered and parent.query in rendered
    assert context.persona in rendered and context.current_scenario.narrative in rendered
    assert prior_repair.query not in rendered
    task.construction.pop("evolution")
    assert review_stage._evolution_parent(context, task, 1000) is None


@pytest.mark.parametrize("env", ["Author", "Clock", "author", "clock", "Internal"])
def test_propose_rejects_builtin_phase_environments_before_building_tools(env):
    gen = object.__new__(QueryGen)
    gen.tool_manager = SimpleNamespace(builtin_servers=["Internal"], filter_tools=Mock())
    context = QueryGenContext(config=None, id="builtin-phase", envs=["Desk"], scenarios=[
        Scenario(phases=[Phase(id="phase", envs=["Desk", env])]),
    ])

    with pytest.raises(ValueError, match="Propose environments must exclude builtin"):
        gen._prepare_context(context)
    gen.tool_manager.filter_tools.assert_not_called()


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
        "review", "forward",
    }
    judge_backward.assert_not_awaited()
    assert task.construction["judges"]["backward"]["status"] == "skipped"
    assert task.construction["judges"]["backward"]["decision"] is None
    assert task.construction["judges"]["backward"]["check_results"] == {}

    review_contract.return_value = {"accepted": True, "feedback": []}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "propose"
    judge_noop.assert_not_called() # A rejected candidate needs no no-op labels

    task.reference.judge.decision = True
    task.reference.judge.check_results = {"finish": True}
    task.reference.judge.request_satisfied = True
    judge_forward.return_value = {"decision": True, "evidence": "Publicly derivable"}
    review_contract.return_value = {"accepted": True, "feedback": []}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["accepted"] and task.construction["noop_check_results"] == {"finish": False}
    judge_backward.assert_awaited_once()
    assert task.construction["judges"]["backward"]["status"] == "judged"

    # A subgoal the opening state already satisfies tests no work
    judge_noop.return_value = {"finish": True}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "design" and [item["judge"] for item in result["feedback"]] == ["noop"]

    judge_noop.return_value = {"finish": False}
    review_contract.side_effect = ModelOutputError("Review output contract exhausted")
    judge_forward.return_value = {"decision": False, "evidence": "A write uses an undiscovered private id"}
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "propose" and result["reason"] == "defect"
    assert {item["judge"]: item["owner"] for item in result["feedback"]} == {
        "review": "infrastructure", "forward": "propose",
    }

    judge_forward.return_value = {"decision": True, "evidence": "Publicly derivable"}
    import litellm
    review_contract.side_effect = litellm.APIConnectionError("provider unavailable", "deepseek", "m")
    result = asyncio.run(judge_candidate(gen, context, task))
    assert result["route"] == "infrastructure"

    review_contract.side_effect = KeyError("bug") # A code defect is not an unverified candidate
    with pytest.raises(KeyError):
        asyncio.run(judge_candidate(gen, context, task))


@pytest.mark.parametrize("preserved", [False, True])
def test_candidate_preservation_must_hold_on_noop_before_contrast(monkeypatch, preserved):
    from src.gen.task_contract import TaskCheck

    design = _design()
    design.checks.append(TaskCheck("keep", "constraint", "Keep the other record intact",
                                   "preservation", "Change the other record"))
    task = Task(spec=design, reference=Attempt(judge=Judge(
        decision=True, evidence="Both requested outcomes hold", check_results={"finish": True, "keep": True},
        request_satisfied=True,
    )))
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
    )
    review = AsyncMock(return_value={"accepted": True, "feedback": []})
    backward = AsyncMock(return_value=None)
    forward = AsyncMock(return_value={"decision": True, "evidence": "Publicly derivable"})
    noop = AsyncMock(return_value={"finish": False, "keep": preserved})
    monkeypatch.setattr(review_stage, "review", review)
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_forward", forward)
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    original_spec = asdict(task.spec)

    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))

    assert result["accepted"] is preserved
    assert task.construction["noop_check_results"] == {"finish": False, "keep": preserved}
    assert asdict(task.spec) == original_spec and "relabeled_preservation" not in task.construction
    for stage in (review, backward, forward, noop):
        stage.assert_awaited_once()
    if not preserved:
        assert result["route"] == "propose" and not result["quality_only"]
        assert [(item["judge"], item["owner"], item["check_id"]) for item in result["feedback"]] == [
            ("noop", "propose", "keep"),
        ]
    else:
        assert result["feedback"] == []


@pytest.mark.parametrize("stage", ["review", "forward", "backward"])
def test_staged_candidate_cancellation_propagates(monkeypatch, stage):
    task = Task(spec=_design(), reference=Attempt())
    gen = SimpleNamespace(review_agent=SimpleNamespace(name="Review"),
                          forward_judge_agent=SimpleNamespace(name="Forward"),
                          backward_judge_agent=SimpleNamespace(name="Backward"))
    review = AsyncMock(return_value={"accepted": True, "feedback": []})
    forward = AsyncMock(return_value={"decision": True, "evidence": "Derivable"})
    backward = AsyncMock(return_value=None)
    {"review": review, "forward": forward, "backward": backward}[stage].side_effect = asyncio.CancelledError()
    monkeypatch.setattr(review_stage, "review", review)
    monkeypatch.setattr(execute_stage, "judge_forward", forward)
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    if stage != "backward":
        backward.assert_not_awaited()


@pytest.mark.parametrize("failed_stage", ["review", "forward"])
@pytest.mark.parametrize("error", [asyncio.CancelledError(), KeyError("judge bug")])
def test_staged_failure_cancels_and_joins_a_suspended_sibling(monkeypatch, failed_stage, error):
    async def run():
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def suspended(*args, **kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def failed(*args, **kwargs):
            await started.wait()
            raise error

        monkeypatch.setattr(review_stage, "review", failed if failed_stage == "review" else suspended)
        monkeypatch.setattr(execute_stage, "judge_forward", failed if failed_stage == "forward" else suspended)
        backward = AsyncMock()
        monkeypatch.setattr(execute_stage, "judge_backward", backward)
        gen = SimpleNamespace(review_agent=SimpleNamespace(name="Review"),
                              forward_judge_agent=SimpleNamespace(name="Forward"),
                              backward_judge_agent=SimpleNamespace(name="Backward"))
        with pytest.raises(type(error)):
            await asyncio.wait_for(judge_candidate(gen, SimpleNamespace(turns=[]),
                                                  Task(spec=_design(), reference=Attempt())), timeout=1)
        assert stopped.is_set()
        backward.assert_not_awaited()

    asyncio.run(run())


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


@pytest.mark.parametrize("failed_stage", ["review", "backward", "forward", "noop"])
@pytest.mark.parametrize("fixed_child", [False, True])
def test_exhausted_verifier_contract_never_rewrites_the_proposal_or_redesigns(
    monkeypatch, failed_stage, fixed_child,
):
    context = QueryGenContext(config=None, id="unverified", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00",
        phases=[Phase(id="phase", event=Event(description="Start"))],
        state={"Env": {"items": {"Alice": "pending"}}},
    )])
    turn = context.start_turn()
    parent = Task(spec=_design(), query="Original parent request.")
    if fixed_child:
        turn.tasks.append(parent)
        turn.best_task = parent
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=2),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
        _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    design = AsyncMock(return_value=_design())
    proposal = AsyncMock(return_value=_proposal())
    stages = {
        "review": AsyncMock(return_value={"accepted": True, "feedback": []}),
        "backward": AsyncMock(return_value=None),
        "forward": AsyncMock(return_value={"decision": True, "evidence": "Derivable"}),
        "noop": AsyncMock(return_value={"finish": False}),
    }
    stages[failed_stage].side_effect = ModelOutputError("Max output retries reached: malformed verifier contract")
    monkeypatch.setattr(design_stage, "design", design)
    monkeypatch.setattr(propose_stage, "propose", proposal)
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *_args: Attempt(
        termination_reason="assistant_final",
        judge=Judge(decision=True, evidence="Done", check_results={"finish": True}, request_satisfied=True),
    ))
    monkeypatch.setattr(review_stage, "review", stages["review"])
    monkeypatch.setattr(execute_stage, "judge_backward", stages["backward"])
    monkeypatch.setattr(execute_stage, "judge_forward", stages["forward"])
    monkeypatch.setattr(execute_stage, "judge_noop", stages["noop"])

    result = asyncio.run(QueryGen.construct_task(gen, context, spec=_design() if fixed_child else None))
    assert result is None
    proposal.assert_awaited_once()
    assert design.await_count == (0 if fixed_child else 1)
    if fixed_child:
        gen._discard_turn.assert_not_called()
        assert turn.best_task is parent and parent.query == "Original parent request."
    else:
        assert design.call_args.args[2] == []  # No reviewer protocol failure enters Design's rejection list.
        gen._discard_turn.assert_called_once()
        assert gen._discard_turn.call_args.args[2] == "judge_infrastructure_failure"
    rejected = turn.tasks[-1]
    assert rejected.query == _proposal()["task"]["request"] and rejected.validity_status == "unverified"
    verdict = rejected.construction["review"]
    assert not verdict["accepted"] and verdict["route"] == "infrastructure" and verdict["reason"] == "unverified"
    assert verdict["feedback"][0]["owner"] == "infrastructure"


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
        proposal = {**_proposal(), "exploration": {"tool_calls": 1}}
        gen = SimpleNamespace(
            config=SimpleNamespace(max_designs=3, max_repairs=2, max_task_evolve=0),
            logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
            design_agent=SimpleNamespace(name="DesignAgent"),
            propose_agent=SimpleNamespace(name="ProposeAgent"),
            _discard_turn=lambda *args: pytest.fail("Accepted candidate was discarded"),
            _grade_for_commit=AsyncMock(side_effect=lambda _context, task: task),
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
        gen.construct_task = QueryGen.construct_task.__get__(gen)
        gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
        result = asyncio.run(QueryGen.construct(gen, context))
        assert result is context.current_turn.best_task
        assert propose_mock.await_count == 2
        return design_mock, context

    design_mock, context = run_case("design")
    assert design_mock.await_count == 2
    assert context.current_turn.best_task.candidate_index == 1
    assert [task.construction["design_origin"] for task in context.current_turn.tasks] == [0, 1]

    design_mock, context = run_case("propose")
    assert design_mock.await_count == 1
    assert context.current_turn.best_task.candidate_index == 1
    assert [task.construction["design_origin"] for task in context.current_turn.tasks] == [0, 0]


def test_plan_ids_must_come_from_public_evidence():
    from src.gen.query_gen.execute import underived_identifiers

    state = {"Desk": {"reports": {"VR-2026-0039": {"status": "new"}, "VR-2026-0040": {"status": "new"}},
                      "queues": {"1": {"name": "Q1"}}}}
    context = SimpleNamespace(current_turn=SimpleNamespace(init_state=state), turns=[], assistant_tools=[])

    def task(calls, results, query="Handle the new reports."):
        trajectory = [{"call_id": 2 * index, "name": call["tool"], "arguments": call["arguments"], "result": result}
                      for index, (call, result) in enumerate(zip(calls, results))]
        return SimpleNamespace(query=query, construction={"tool_calls": calls},
                               reference=SimpleNamespace(trajectory=trajectory))

    ack = {"id": "ack", "tool": "Desk_ack", "arguments": {"report_id": "VR-2026-0039", "queue": "1"}}
    listing = {"id": "list", "tool": "Desk_list", "arguments": {}}
    # Copied from exploration: no earlier result exposes the id (short keys like "1" are not checked)
    assert underived_identifiers(context, task([ack], ['{"ok": true}'])) == ["ack (Desk_ack) passes 'VR-2026-0039'"]
    # A preceding discovery call, the request or a $from reference all make it derivable
    assert underived_identifiers(context, task([listing, ack], ['["VR-2026-0039"]', "{}"])) == []
    assert underived_identifiers(context, task([ack], ["{}"], query="Acknowledge VR-2026-0039.")) == []
    ref = {"id": "ack", "tool": "Desk_ack", "arguments": {"report_id": {"$from": {"call": "list", "path": [0]}}}}
    assert underived_identifiers(context, task([listing, ref], ['["VR-2026-0039"]', "{}"])) == []


def test_seed_manifest_keeps_claims_with_resolved_values_and_drops_unresolved_ones():
    from src.gen.scen_gen import _seed_manifest

    state = {"Desk": {"reports": {"R1": {"status": "open", "due_by": 1781740800, "cents": 1500000000}},
                      "advisories": [{"advisory_id": "A-7", "date": "x"}]}}
    claims = [{"claim": "stale advisory date", "paths": ["/Desk/advisories/A-7/date", "/Desk/reports/R1/due_by"]}]
    kept, dropped = _seed_manifest(json.dumps(claims), state)
    assert kept[0]["claim"] == "stale advisory date" and dropped == []
    assert kept[0]["resolved"] == ['/Desk/advisories/A-7/date = "x"', "/Desk/reports/R1/due_by = 1781740800 (2026-06-18T00:00:00Z)"]
    # Only a time-named field gets a date beside an epoch-sized integer
    assert _seed_manifest([{"claim": "fee", "paths": ["/Desk/reports/R1/cents"]}], state)[0][0]["resolved"] == ["/Desk/reports/R1/cents = 1500000000"]
    # An unresolved path makes the claim unverifiable, so it is dropped and recorded while the state stays accepted
    missing = {"claim": "missing", "paths": ["/Desk/reports/R9"]}
    kept, dropped = _seed_manifest([missing] + claims, state)
    assert kept[0]["claim"] == "stale advisory date" and dropped == [{"claim": "missing", "problems": ["/Desk/reports/R9 does not resolve"]}]
    assert _seed_manifest([missing], state)[0] == []
    # Malformed items and unreadable manifests are dropped, never rejected
    assert _seed_manifest([{"claim": "nothing cited"}, "junk", {"claim": "bad", "absent": "/Desk/claims"}] + claims, state)[0][0]["claim"] == "stale advisory date"
    for bad in (None, "not json", {"claim": "x"}, [], [{"claim": "x"}]):
        assert _seed_manifest(bad, state) == ([], [])


def test_seed_manifest_absent_is_advisory_and_resolved():
    from src.gen.scen_gen import _seed_manifest

    state = {"Desk": {"claims": {}, "vendors": {"V1": {"name": "ApexBox", "active": True, "note": None}}}}
    undone = [{"claim": "no claim has been filed", "absent": ["/Desk/claims"]},
              {"claim": "V2 is not onboarded", "absent": ["/Desk/vendors/V2"]},
              {"claim": "V1 has no note", "absent": ["/Desk/vendors/V1/note"]}]
    kept, _ = _seed_manifest(undone, state)
    assert [item["resolved"] for item in kept] == [["/Desk/claims = {}"], ["/Desk/vendors/V2 = absent"], ["/Desk/vendors/V1/note = null"]]
    # A record the seed contradicts, or one outside any collection, drops the claim without rejecting the world
    dropped = [{"claim": "ApexBox is not onboarded", "absent": ["/Desk/vendors/V1"]},
               {"claim": "typo", "absent": ["/Desk/claimz/C1"]},
               {"claim": "scalar parent", "absent": ["/Desk/vendors/V1/active/x"]}]
    assert _seed_manifest(dropped, state)[0] == []
    assert _seed_manifest([{"claim": "no label", "absent": ["/Desk/claims/C9/label_id"]}], state)[0][0]["resolved"] == [
        "/Desk/claims/C9/label_id = absent"]


def test_design_sees_the_manifest_of_its_own_phase():
    scenario = Scenario(seed_receipt={"manifest": [{"claim": "seeded", "paths": ["/E/x"]}]})
    context = SimpleNamespace(turns=[], current_scenario=scenario)
    assert design_stage._phase_manifest(context)[0]["claim"] == "seeded"
    later = SimpleNamespace(advance=SimpleNamespace(seed_manifest=[{"claim": "new env", "paths": ["/F/y"]}]))
    context.turns = [later]
    assert design_stage._phase_manifest(context)[0]["claim"] == "new env"
    context.turns = [SimpleNamespace(advance=None)]
    assert design_stage._phase_manifest(context) == []


def test_gradegen_uses_reviewed_reference_as_its_positive_case():
    opening = {"Env": {"items": {"Alice": "pending"}}}
    design = _design()
    proposal = parse_proposal(_proposal(), design=design, tool_names={"Env_mark"}, max_steps=3)

    def case(case_id, provenance, success, state):
        return {
            "id": case_id, "provenance": provenance,
            "trajectory": [{"call_id": 0, "name": "final_reply", "arguments": None,
                            "result": case_id}],
            "final_state": {"Env": {"items": {"Alice": state}}},
            "judge_decision": success, "check_results": {"finish": success}, "request_satisfied": success,
            "target_check_ids": ["finish"], "label_source": "contract_audit",
        }

    context = GradeGenContext(
        id="test", query="Mark Alice done.", spec=design,
        evidence=proposal["evidence"],
        initial_state=opening, review={"accepted": True, "feedback": []},
        trials=[
            case("reference", "reference", True, "done"),
            case("near_miss", "near_miss", False, "pending"),
            case("alternative", "alternative", True, "done-again"),
        ],
        noop_check_results={"finish": False},
        input_identity={"algorithm": "sha256", "digest": "a" * 64},
    )
    validate_context(context)
    context.evidence = {"finish": {"task_description": "not in request"}}
    with pytest.raises(ModelOutputValidationError, match="quote task.request"):
        validate_context(context)
    context.evidence = proposal["evidence"]
    context.review = {"accepted": False, "feedback": []}
    with pytest.raises(ValueError, match="accepted QueryGen Review"):
        validate_context(context)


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

        def validate_config(self, env, state):
            return f"Successfully validate config for {env}."

    tools = Tools()
    outputs = iter(["call", "done"])

    async def run_agent(agent, **kwargs):
        step = next(outputs)
        output, _ = await _scripted_output(
            agent, [("Env_touch", "{}")] if step == "call" else (), final="" if step == "call" else "done",
        )
        return output

    async def log(*args, **kwargs):
        return {"reasoning_content": ""}

    def handle(trajectory, output, reasoning):
        return Gen._handle_agent_output(gen, trajectory, output, reasoning)

    gen = SimpleNamespace(
        tool_manager=tools,
        config=SimpleNamespace(
            max_interaction_steps=3, max_repeated_results=3, max_sdk_turns=3,
            max_tool_result_chars=0, max_history_chars=0,
        ),
        context_manager=SimpleNamespace(get_session=lambda **kwargs: object()),
        logger=SimpleNamespace(
            reset_run=lambda *args: None, flush_run=lambda *args, **kwargs: None,
            logger=logging.getLogger("query-gen-test"),
        ),
        _active_envs=lambda context: ["Env"],
        _run_agent=run_agent, log=log, _handle_agent_output=handle,
        _bind_tools=_bind_scripted_tools, tool_parser=Gen.tool_parser,
    )
    context = SimpleNamespace(
        id="test", current_turn=SimpleNamespace(init_state=opening),
        assistant_tools=[{"type": "function", "function": {
            "name": "Env_touch", "parameters": {"type": "object", "properties": {}},
        }}],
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

        def validate_config(self, env, state):
            return f"Successfully validate config for {env}."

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
    assert "Replay diverged" in task.construction["execution"]["error"]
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

        def validate_config(self, env, state):
            return f"Successfully validate config for {env}."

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


def test_reference_resolves_into_a_list_result_rendered_as_a_python_literal():
    class Tools:
        def __init__(self):
            self.clients = {}

        def resolve_server(self, _name):
            return "Env"

        def get_or_create_client(self, client_id, state):
            self.clients[client_id] = deepcopy(state)

        def call_tool(self, client_id, name, arguments):
            if name == "Env_list":
                return str([{"id": 7, "held": True, "note": None}])
            self.clients[client_id]["opened"] = arguments["package_id"]
            return '{"ok":true}'

        def close_client(self, client_id):
            return self.clients.pop(client_id)

        def validate_config(self, env, state):
            return f"Successfully validate config for {env}."

    task = Task(query="Open it", spec=_design(), construction={"tool_calls": [
        {"id": "list", "tool": "Env_list", "arguments": {}},
        {"id": "open", "tool": "Env_open", "arguments": {
            "package_id": {"$from": {"call": "list", "path": [0, "id"]}},
        }},
    ], "reference_reply": "Opened."})
    gen = SimpleNamespace(
        tool_manager=Tools(), config=SimpleNamespace(max_repeated_results=3),
        _active_envs=lambda _context: ["Env"],
    )
    context = SimpleNamespace(
        id="test", turns=[], current_turn=SimpleNamespace(init_state={"Env": {"opened": None}}),
    )
    attempt = execute_plan(gen, context, task)
    assert attempt.termination_reason == "assistant_final"
    assert attempt.final_state["Env"]["opened"] == 7


@pytest.mark.parametrize("raw", [
    "[{'id': {1, 2}, 'held': True}]",
    "[{'id': b'bytes', 'held': True}]",
    "[{'id': 1j, 'held': True}]",
    "[{1: 'value', 'held': True}]",
    "[{'id': (1, 2), 'held': True}]",
    "[{'id': 1e999, 'held': True}]",
])
def test_non_json_values_in_python_literal_lists_remain_unparsed(raw):
    assert execute_stage._decode_tool_result(raw) == raw


def test_oversized_python_literal_result_does_not_enter_ast_parser(monkeypatch):
    raw = "[True," + " " * execute_stage.MAX_LITERAL_RESULT_CHARS + "]"
    monkeypatch.setattr(execute_stage.ast, "literal_eval",
                        lambda _value: pytest.fail("oversized literal reached AST parsing"))
    assert execute_stage._decode_tool_result(raw) == raw


@pytest.mark.parametrize("error", [ValueError("integer limit"), RecursionError("nesting limit")])
def test_json_decoder_overflow_remains_a_controlled_unparsed_result(monkeypatch, error):
    def overflow(_value):
        raise error
    monkeypatch.setattr(execute_stage.json, "loads", overflow)
    assert execute_stage._decode_tool_result("[1]") == "[1]"


def test_propose_retry_keeps_its_session_and_contract():
    manager = GenContextManager()
    inputs, sessions = [], []

    async def run_agent(_agent, *, input, session, **_kwargs):
        inputs.append(input)
        sessions.append(session)
        return SimpleNamespace(final_output="done")

    async def log(*args, **kwargs):
        return {"reasoning_content": ""}

    def handle(trajectory, output, reasoning):
        return Gen._handle_agent_output(gen, trajectory, output, reasoning)

    gen = SimpleNamespace(
        tool_manager=None,
        config=SimpleNamespace(
            max_interaction_steps=3, max_repeated_results=3, max_sdk_turns=3,
            max_tool_result_chars=0, max_history_chars=0,
        ),
        context_manager=manager,
        logger=SimpleNamespace(
            reset_run=lambda *args: None, flush_run=lambda *args, **kwargs: None,
            logger=logging.getLogger("query-gen-test"),
        ),
        _active_envs=lambda context: ["Env"],
        _run_agent=run_agent, log=log, _handle_agent_output=handle,
        _bind_tools=_bind_scripted_tools, tool_parser=Gen.tool_parser,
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
    assert sessions[0] is sessions[1]
    assert manager.get_prompt_contract("test", "proposal") == "full contract"


def test_contrast_calibrates_every_check_with_its_own_targeted_near_miss(monkeypatch):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    spec = parse_task_spec({
        "goal": "Finish Alice and log it without touching Bob",
        "rationale": "Match the subject first",
        "levers": _LEVERS,
        "checks": [
            {"id": "finish", "intent": "Alice is finished", "evidence_kind": "state",
             "mistake": "Act on the wrong record"},
            {"id": "log", "intent": "The change is logged", "evidence_kind": "state",
             "mistake": "Act on the wrong record"},
            {"id": "keep_bob", "intent": "Bob stays open", "evidence_kind": "preservation",
             "mistake": "Close Bob's request too"},
        ],
    }, authoring=True)
    task = Task(query="Finish Alice, log it, leave Bob.", spec=spec, construction={"tool_calls": [], "evidence": {
        check.id: {"task_description": check.id} for check in spec.checks
    }})
    task.reference = Attempt(
        trajectory=[], termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={check.id: True for check in spec.checks}, request_satisfied=True),
    )
    calls, rounds = [], []

    async def fake_case(gen, context, task, *, case_id, provenance, instruction, target_check_ids,
                        contrast_against=(), baseline=None, edit=None, expected=True):
        calls.append(case_id)
        assert baseline is None and edit is not None
        positive = provenance == "alternative"
        if case_id == "near_miss_finish":
            labels = {check.id: False for check in spec.checks} # Collateral failures are Judge evidence
        elif case_id == "near_miss_log" and len(rounds) == 1:
            labels = {check.id: True for check in spec.checks} # Misses its target: redone once
        else:
            labels = {check.id: positive or check.id not in target_check_ids for check in spec.checks}
        return {
            "id": case_id, "provenance": provenance, "final_state": {}, "state_diff": f"{case_id}{len(rounds)}",
            "trajectory": [{"call_id": 0, "name": "Env_x", "arguments": {}, "result": case_id}],
            "judge_decision": all(labels.values()), "judge_evidence": "", "check_results": labels,
            "request_satisfied": all(labels.values()),
            "label_source": "contract_audit", "target_check_ids": list(target_check_ids),
        }

    async def fake_edits(gen, context, task, reference_case, *, sub_id, failures=None):
        rounds.append(failures)
        edit = {"tool_calls": [], "reply": "Closed Bob too."}
        if failures is None: # "finish" gets no edit in the first round
            variation = {"tool_calls": [], "reply": "Done.", "claim": "a split write"}
            return {"near_misses": {"keep_bob": edit, "log": edit}, "variations": [variation], "rejected": {}}
        return {"near_misses": {check_id: edit for check_id in failures}, "variations": [], "rejected": {}}

    monkeypatch.setattr(contrast_stage, "execute_contrast_case", fake_case)
    monkeypatch.setattr(contrast_stage, "plan_edits", fake_edits)
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: {"digest": "x"})
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        contrast_agent=SimpleNamespace(name="ContrastAgent"),
        logger=SimpleNamespace(logger=logging.getLogger("contrast-test")),
    )
    context = SimpleNamespace(turns=[], current_turn=SimpleNamespace(init_state={}))

    asyncio.run(contrast_stage.build_contrast_cases(gen, context, task))

    cases = task.construction["cases"]
    assert [case["id"] for case in cases] == [
        "near_miss_keep_bob", "variation_1", "near_miss_finish", "near_miss_log",
    ]
    assert set(rounds[1]) == {"finish", "log"} and len(rounds) == 2
    negatives = [case for case in cases if case["judge_decision"] is False]
    assert {tuple(case["target_check_ids"]) for case in negatives} == {("finish",), ("log",), ("keep_bob",)}
    # Every case is an edit of the reference plan; the variation is the one positive and is not redone
    assert calls.count("variation_1") == 1 and cases[1]["variation_claim"] == "a split write"
    assert len(task.construction["contrast_repairs"]) == 1
    assert "failed_case" not in task.construction


@pytest.mark.parametrize("request_satisfied", [False, None])
@pytest.mark.parametrize("decision", [False, True])
def test_incomplete_or_unknown_variation_is_recorded_and_never_admitted(monkeypatch, request_satisfied, decision):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    task = Task(query="Mark Alice done.", spec=_design(), construction={"evidence": {
        "finish": {"task_description": "Mark Alice done"},
    }})
    task.reference = Attempt(
        trajectory=[], termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True),
    )

    async def fake_case(gen, context, task, *, case_id, provenance, target_check_ids, **kwargs):
        # Check polarity cannot admit an incomplete or independently unverified alternative.
        passing = decision if provenance == "alternative" else False
        return {
            "id": case_id, "provenance": provenance, "final_state": {}, "state_diff": "",
            "trajectory": [{"call_id": 0, "name": "Env_x", "arguments": {}, "result": case_id}],
            "judge_decision": passing, "judge_evidence": "", "check_results": {"finish": passing},
            "request_satisfied": request_satisfied if provenance == "alternative" else False,
            "target_check_ids": list(target_check_ids),
        }

    async def edits(*args, failures=None, **kwargs):
        edit = {"tool_calls": [], "reply": "Done."}
        return {"near_misses": {"finish": edit}, "variations": [{**edit, "claim": "void and reissue"}],
                "rejected": {}}

    edits = AsyncMock(side_effect=edits)
    fake_case = AsyncMock(side_effect=fake_case)
    monkeypatch.setattr(contrast_stage, "execute_contrast_case", fake_case)
    monkeypatch.setattr(contrast_stage, "plan_edits", edits)
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: {"digest": "x"})
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        contrast_agent=SimpleNamespace(name="ContrastAgent"),
        logger=SimpleNamespace(logger=logging.getLogger("contrast-test")),
    )
    context = SimpleNamespace(turns=[], current_turn=SimpleNamespace(init_state={}))

    asyncio.run(contrast_stage.build_contrast_cases(gen, context, task))
    assert [case["id"] for case in task.construction["cases"]] == ["near_miss_finish"]
    rejected = task.construction["variation_rejections"]
    assert len(rejected) == 1 and rejected[0]["variation_claim"] == "void and reissue"
    assert rejected[0]["request_satisfied"] is request_satisfied
    assert rejected[0]["judge_decision"] is decision
    assert edits.await_count == 1 and fake_case.await_count == 2


def _audit_test_context():
    spec = _design()
    spec.checks[0].intent = "Publish Alice with the expected version"
    query = "Publish Alice with the expected version."
    opening = {"Env": {"done": False, "version": "2.4.1"}}

    def case(case_id, decision, done, version="2.4.1", provenance="near_miss"):
        return {
            "id": case_id, "provenance": provenance,
            "trajectory": [{"call_id": 0, "name": "Env_publish",
                            "arguments": {"batch": provenance == "alternative"},
                            "result": {"done": done, "version": version}}],
            "final_state": {"Env": {"done": done, "version": version}},
            "state_diff": f"done={done}, version={version}",
            "judge_decision": decision, "check_results": {"finish": decision},
            "request_satisfied": decision,
            "judge_evidence": "Compare the requested assertion with the observed outcome.",
            "target_check_ids": ["finish"], "label_source": "contract_audit",
        }

    context = GradeGenContext(
        id="audit-test", query=query, spec=spec,
        evidence={"finish": {"task_description": query[:-1]}},
        initial_state=opening, review={"accepted": True},
        trials=[
            case("reference", True, True, provenance="reference"),
            case("near_miss", False, False),
            case("alternative", True, True, provenance="alternative"),
        ],
        noop_check_results={"finish": False},
        input_identity={"algorithm": "sha256", "digest": "a" * 64},
    )
    probe = case("probe", False, True, version="999.0.0")
    context.audit_case_runner = AsyncMock(return_value=probe)
    return context


def _test_grade_gen(context):
    gen = object.__new__(GradeGen)
    gen.config = SimpleNamespace(output_max_retries=0, max_repairs=1)
    gen.context_manager = GenContextManager()
    gen.logger = SimpleNamespace(logger=logging.getLogger("grade-test"))
    gen.grade_agent = SimpleNamespace(name="GradeAgent")
    gen.audit_agent = SimpleNamespace(name="AuditAgent")
    gen._run_stage = AsyncMock()
    return gen


def _test_grader(context, expression):
    from src.gen.grade_gen.grade import bind_grade_spec

    return bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), f'''
def evaluate(trajectory, initial_state, final_state):
    passed = {expression}
    return {{"constraints": [], "subgoals": [{{"id": "finish", "passed": passed,
             "evidence": {{"observed": final_state}}}}]}}
''')


def test_executed_audit_catches_semantic_false_pass_then_rechecks_repair():
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    weak = 'final_state["Env"]["done"]'
    correct = 'final_state["Env"]["done"] and final_state["Env"]["version"] == initial_state["Env"]["version"]'
    gen._implement_grade = AsyncMock(side_effect=[_test_grader(context, weak), _test_grader(context, correct)])
    first_probe = deepcopy(context.audit_case_runner.return_value)
    fresh_probe = deepcopy(first_probe)
    fresh_probe["final_state"]["Env"]["version"] = "998.0.0"
    fresh_probe["state_diff"] = "done=True, version=998.0.0"
    context.audit_case_runner.side_effect = [first_probe, fresh_probe]
    prompts = []

    async def audit_stage(*args, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        if len(prompts) == 1:
            return {"audit": {"accepted": True, "feedback": [], "challenges": [
                {"check_id": "finish", "expect": "fail", "instruction": "Realize another violation of the same requested outcome."},
            ]}}
        assert not context.validation_findings # The host repaired the mismatch without an Audit relay.
        assert context.grade_reports["audit_1"].success is False
        return {"audit": {"challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Publish a different wrong version after repair."},
        ]}}

    gen._run_stage.side_effect = audit_stage
    asyncio.run(gen._generate(context))

    assert context.trustworthy and gen._implement_grade.await_count == 2
    assert context.audit_case_runner.await_count == 2 # Retained regression plus a distinct final-source negative
    assert len(prompts) == 2
    assert json.loads(gen._implement_grade.await_args.kwargs["feedback"]["feedback"][0]["evidence"])["trial_id"] == "audit_1"
    assert context.grade_reports["reference"].success
    assert context.grade_reports["alternative"].success
    assert not context.grade_reports["audit_1"].success
    assert not context.grade_reports["audit_2"].success
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] != implementation_digest(context.grade_fcn)
    assert context.audit_trials[1]["audit_grade_fcn_sha256"] == implementation_digest(context.grade_fcn)


def test_executed_disagreement_uses_remaining_repair_before_failing():
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    gen._implement_grade = AsyncMock(return_value=_test_grader(context, 'final_state["Env"]["done"]'))
    gen._run_stage.side_effect = [
        {"audit": {"accepted": True, "feedback": [], "challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Publish a wrong version."},
        ]}},
        {"audit": {"accepted": True, "feedback": [], "challenges": []}},
    ]
    with pytest.raises(ValueError, match="repair budget"):
        asyncio.run(gen._generate(context))
    assert not context.trustworthy and gen._implement_grade.await_count == 2
    assert gen._run_stage.await_count == 1 # No repeated Audit for the persistent mismatch.
    assert context.grade_reports["alternative"].success


def test_invalid_audit_case_is_recorded_and_review_continues():
    context = _audit_test_context()
    negative = deepcopy(context.audit_case_runner.return_value)
    invalid = deepcopy(negative)
    invalid["judge_decision"] = None # No usable Judge verdict
    positive = deepcopy(context.trials[2])
    positive["trajectory"].insert(0, {
        "call_id": "read", "name": "Env_read_version", "arguments": {},
        "result": {"version": context.initial_state["Env"]["version"]},
    })
    context.audit_case_runner.side_effect = [invalid, negative, positive]
    gen = _test_grade_gen(context)
    correct = 'final_state["Env"]["done"] and final_state["Env"]["version"] == initial_state["Env"]["version"]'
    gen._implement_grade = AsyncMock(return_value=_test_grader(context, correct))
    gen._run_stage.side_effect = [
        {"audit": {"accepted": True, "feedback": [], "challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Publish a wrong version."},
        ]}},
        {"audit": {"challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Publish another wrong version."},
            {"check_id": "finish", "expect": "pass", "instruction": "Publish the right version another way."},
        ]}},
    ]
    asyncio.run(gen._generate(context))
    assert len(context.audit_trials) == 2 and len(context.audit_rejections) == 1
    assert context.audit_rejections[0]["kind"] == "audit_case_invalid"
    assert context.trustworthy and gen._run_stage.await_count == 2
    assert context.audit_case_runner.await_count == 3 and gen._implement_grade.await_count == 1
    assert not context.grade_reports["audit_2"].success and context.grade_reports["audit_3"].success


def test_audit_cannot_accept_on_rejected_cases_only():
    context = _audit_test_context()
    context.audit_case_runner.return_value["judge_decision"] = None
    gen = _test_grade_gen(context)
    gen._implement_grade = AsyncMock(return_value=_test_grader(context, 'final_state["Env"]["done"]'))
    gen._run_stage.side_effect = [
        {"audit": {"accepted": True, "feedback": [], "challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Publish a wrong version."},
        ]}},
        {"audit": {"accepted": True, "feedback": []}},
    ]
    with pytest.raises(AssertionError):
        asyncio.run(gen._generate(context))
    assert not context.trustworthy and not context.audit_trials and len(context.audit_rejections) == 1


def test_grade_adapter_reuses_public_contrast_runner_and_persists_audit_evidence(monkeypatch):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    fixture = _audit_test_context()
    task = Task(query=fixture.query, spec=fixture.spec, validity_status="valid",
                reference=Attempt(trajectory=fixture.trials[0]["trajectory"], final_state=fixture.trials[0]["final_state"],
                                  judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True)),
                construction={"input_identity": fixture.input_identity, "evidence": fixture.evidence,
                              "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {}}], "noop_check_results": fixture.noop_check_results,
                              "judges": {"review": {"accepted": True}}, "cases": [
                                  case for case in fixture.trials[1:]]})
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: fixture.input_identity)
    runner = AsyncMock(return_value=deepcopy(fixture.audit_case_runner.return_value))
    monkeypatch.setattr(contrast_stage, "execute_contrast_case", runner)
    tool_manager = SimpleNamespace(builtin_servers=[], filter_tools=lambda envs: [],
                                   get_config_schema=lambda envs: "")

    async def generate(grade_context):
        case = await grade_context.audit_case_runner({"check_id": "finish", "expect": "fail", "instruction": "Wrong version."}, "audit_1")
        case["id"] = "audit_1"
        grade_context.audit_trials.append(case)

    grade = SimpleNamespace(config=None, gen=generate, context_manager=GenContextManager())
    gen = SimpleNamespace(grade_gen=grade, tool_manager=tool_manager,
                          logger=SimpleNamespace(logger=logging.getLogger("adapter-test")))
    context = SimpleNamespace(id="adapter-test", turns=[], envs=["Env"],
                              assistant_tools=[{"function": {"name": "Env_mark"}}], current_scenario=SimpleNamespace(phases=[]),
                              current_turn=SimpleNamespace(init_state=fixture.initial_state))
    asyncio.run(evidence_stage.generate_grader(gen, context, task))
    assert runner.await_args.kwargs["target_check_ids"] == ["finish"]
    assert runner.await_args.kwargs["baseline"]["provenance"] == "reference"
    assert task.construction["audit_cases"][0]["id"] == "audit_1"
    digest = evidence_stage.qualification_evidence_digest(task)
    task.construction["audit_cases"][0]["judge_evidence"] = "changed"
    assert evidence_stage.qualification_evidence_digest(task) != digest


def test_audit_budget_is_shared_across_reviews_and_challenges_are_scoped():
    from src.gen.grade_gen.state import parse_audit

    valid = {"check_id": "finish", "expect": "fail", "instruction": "Wrong version."}
    for challenges in ([valid] * 3, [{**valid, "check_id": "invented"}], [{**valid, "instruction": ""}]):
        with pytest.raises(AssertionError):
            parse_audit({"challenges": challenges}, check_ids=["finish"], remaining=2)
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    from src.gen.grade_gen.grade import compile_grade_fcn
    from src.gen.grade_gen.state import evaluate_trials
    grader = compile_grade_fcn(_test_grader(context, 'final_state["Env"]["done"]'))
    context.audit_trials = [{**context.audit_case_runner.return_value, "id": f"audit_{n}"} for n in (1, 2, 3)]
    evaluate_trials(context, grader)
    gen._run_stage.return_value = {"audit": {"accepted": True, "feedback": [], "challenges": [valid]}}
    with pytest.raises(AssertionError, match="at most 0"):
        asyncio.run(gen._audit_grade(context, grader, sub_id="audit"))
    context.audit_case_runner.assert_not_awaited()


def test_noop_constraint_disagreement_is_a_dispute_not_a_code_defect():
    from src.gen.grade_gen.grade import compile_grade_fcn
    from src.gen.grade_gen.state import evaluate_trials

    context = _audit_test_context()
    grader = compile_grade_fcn(_test_grader(context, "True"))
    context.spec.checks[0].kind = "constraint"
    context.noop_check_results = {"finish": False} # Judge failed a constraint that holds untouched
    evaluate_trials(context, grader)
    kinds = {finding["kind"] for finding in context.validation_findings if finding.get("trial_id") == "noop"}
    assert kinds == {"noop_dispute"}


def test_grade_runtime_errors_do_not_create_missing_result_label_disputes():
    from src.gen.grade_gen.grade import compile_grade_fcn
    from src.gen.grade_gen.state import evaluate_trials
    from src.gen.task_contract import TaskCheck

    context = _audit_test_context()
    context.spec.checks.append(TaskCheck(
        "preserve", "constraint", "Keep the original version", "preservation", "Change version",
    ))
    context.evidence["preserve"] = {"task_description": "Keep the original version"}
    context.noop_check_results["preserve"] = True
    for trial in context.trials:
        trial["check_results"]["preserve"] = True
    grader = compile_grade_fcn(_test_grader(context, 'final_state["absent"]'))

    evaluate_trials(context, grader)

    assert {(finding["kind"], finding["trial_id"]) for finding in context.validation_findings} == {
        ("evaluation_error", "noop"), ("evaluation_error", "reference"),
        ("evaluation_error", "near_miss"), ("evaluation_error", "alternative"),
    }
    assert len(context.validation_findings) == 4
    assert all("KeyError" in finding["problem"] for finding in context.validation_findings)
    assert all(context.grade_reports[key].error for key in ("noop", "reference", "near_miss", "alternative"))


def test_grade_runtime_error_does_not_hide_evaluated_semantic_disagreement():
    from src.gen.grade_gen.grade import compile_grade_fcn
    from src.gen.grade_gen.state import evaluate_trials

    context = _audit_test_context()
    grader = compile_grade_fcn(_test_grader(context,
        'False if not trajectory else (final_state["absent"] if final_state["Env"]["done"] else True)',
    ))

    evaluate_trials(context, grader)

    assert {(finding["kind"], finding["trial_id"]) for finding in context.validation_findings} == {
        ("evaluation_error", "reference"), ("evaluation_error", "alternative"),
        ("calibration_mismatch", "near_miss"), ("check_mismatch", "near_miss"),
    }
    mismatch = next(finding for finding in context.validation_findings if finding["kind"] == "check_mismatch")
    assert mismatch["check_id"] == "finish" and mismatch["expected"] is False and mismatch["actual"] is True


def test_contrast_edits_resolve_against_the_reference_plan():
    plan = [
        {"id": "find", "tool": "env_find", "arguments": {"name": "Alice"}},
        {"id": "close", "tool": "env_close", "arguments": {"id": {"$from": {"call": "find", "path": ["id"]}}}},
    ]
    kwargs = dict(plan=plan, check_ids=["finish", "report"], tools={"env_find", "env_close"})
    edits = parse_edits({"near_misses": {
        "finish": {"tool_calls": ["find"], "reply": "Found Alice; nothing closed."},
        "report": {"tool_calls": ["find", "close"], "reply": "Closed Bob."},
    }}, **kwargs)
    assert edits["near_misses"]["finish"]["tool_calls"] == plan[:1]
    # A reply-only edit changes nothing a grader reads
    assert set(edits["rejected"]) == {"report"}
    with pytest.raises(AssertionError):
        parse_edits({"near_misses": {"other": {"tool_calls": [], "reply": "x"}}}, **kwargs)
    # An unusable edit is dropped, so only its check is redone
    edits = parse_edits({"near_misses": {
        "finish": {"tool_calls": ["find", "close"], "reply": "Closed Alice."},
        "report": {"tool_calls": [{"id": "x", "tool": "env_hidden", "arguments": {}}], "reply": "x"},
    }}, **kwargs)
    assert edits["near_misses"] == {} and set(edits["rejected"]) == {"finish", "report"}


def test_noop_dispute_feedback_retains_judge_rationale():
    from src.gen.grade_gen.grade import compile_grade_fcn, bind_grade_spec
    from src.gen.task_contract import TaskCheck
    from src.gen.grade_gen.state import evaluate_trials, render_mismatch_rationales
    context = _audit_test_context()
    context.spec.checks.append(TaskCheck("preserve", "constraint", "Preserve", "preservation", "Change"))
    context.evidence["preserve"] = {"task_description": "Preserve"}
    context.noop_check_results["preserve"] = False
    context.noop_evidence = "The original Judge incorrectly required a positive write."
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
def evaluate(trajectory, initial_state, final_state):
    return {"constraints": [{"id": "preserve", "passed": True, "evidence": {}}],
            "subgoals": [{"id": "finish", "passed": final_state["Env"]["done"], "evidence": {}}]}
''')
    evaluate_trials(context, compile_grade_fcn(code))
    assert context.noop_evidence in render_mismatch_rationales(context)


def test_provider_failure_is_not_a_case_or_grader_defect():
    import litellm
    from src.utils.decorator import provider_failure_kind
    provider = litellm.BadRequestError("Insufficient Balance", model="test", llm_provider="test")
    wrapped = ValueError("Case could not complete")
    wrapped.__cause__ = provider
    assert provider_failure_kind(wrapped) == "balance"
    assert not provider_failure_kind(IndexError("no such group"))
    # A cancellation that lands in a retry's backoff sleep carries the provider error as its context
    cancelled = asyncio.CancelledError()
    cancelled.__context__ = provider
    assert provider_failure_kind(cancelled) == ""
    with pytest.raises(asyncio.CancelledError):
        execute_stage._raise_unless_unverified(cancelled)


@pytest.mark.parametrize("previously_matching", [True, False])
def test_repair_regressions_compare_retained_audit_cases(previously_matching):
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    weak = 'final_state["Env"]["done"]'
    correct = weak + ' and final_state["Env"]["version"] == initial_state["Env"]["version"]'
    gen._implement_grade = AsyncMock(side_effect=[
        _test_grader(context, correct if previously_matching else weak), _test_grader(context, weak)])
    wrong_version = deepcopy(context.audit_case_runner.return_value)
    # A Judge-failed case the version-only code still passes keeps the repair loop open
    misreported = deepcopy(wrong_version)
    misreported["final_state"]["Env"]["version"] = "2.4.1"
    misreported["final_state"]["Env"]["account"] = "wrong-account"
    context.audit_case_runner.side_effect = [wrong_version, misreported]
    gen._run_stage.return_value = {"audit": {"challenges": [
        {"check_id": "finish", "expect": "fail", "instruction": "Publish wrong version."},
        {"check_id": "finish", "expect": "fail", "instruction": "Publish under the wrong account."}]}}
    with pytest.raises(ValueError, match="repair budget"):
        asyncio.run(gen._generate(context))
    assert gen._run_stage.await_count == 1 and context.audit_case_runner.await_count == 2
    findings = [f for f in context.validation_findings
                if f.get("trial_id") == "audit_1" and f["kind"] == "check_mismatch"]
    assert len(findings) == 1 and "regression" not in findings[0]


def test_audit_provider_failure_does_not_spend_counterexample_budget():
    from litellm import BadRequestError
    from src.gen.grade_gen.contrast import ContrastCaseError
    from src.utils.decorator import provider_failure_kind
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    error = ContrastCaseError("Judge failed", {"judge_decision": None})
    error.__cause__ = BadRequestError(message="Insufficient Balance", model="test", llm_provider="deepseek")
    context.audit_case_runner.side_effect = error
    gen._implement_grade = AsyncMock(return_value=_test_grader(context, 'final_state["Env"]["done"]'))
    gen._run_stage.return_value = {"audit": {"accepted": True, "feedback": [], "challenges": [
        {"check_id": "finish", "expect": "fail", "instruction": "Publish wrong version."}]}}
    with pytest.raises(ContrastCaseError) as caught:
        asyncio.run(gen._generate(context))
    assert provider_failure_kind(caught.value) == "balance"
    assert not context.audit_rejections and not context.audit_trials


def test_runtime_regression_on_previously_evaluated_cases_is_retained():
    from src.gen.grade_gen.grade import bind_grade_spec
    context = _audit_test_context()
    gen = _test_grade_gen(context)
    correct = _test_grader(context, 'final_state["Env"]["done"] and final_state["Env"]["version"] == initial_state["Env"]["version"]')
    broken = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
def evaluate(trajectory, initial_state, final_state):
    raise IndexError("no such group")
''')
    gen._implement_grade = AsyncMock(side_effect=[correct, broken])
    context.audit_case_runner.return_value.update(judge_decision=True, check_results={"finish": True}, request_satisfied=True)
    gen._run_stage.return_value = {"audit": {"challenges": [
        {"check_id": "finish", "expect": "pass", "instruction": "Publish via another path."}]}}
    with pytest.raises(ValueError, match="repair budget"):
        asyncio.run(gen._generate(context))
    errors = [f for f in context.validation_findings if f["kind"] == "evaluation_error"]
    assert {f["trial_id"] for f in errors} == {"noop", "reference", "near_miss", "alternative", "audit_1"}
    assert all("IndexError" in f["problem"] for f in errors)


def test_grader_crash_on_visible_evidence_is_retried_in_session_without_a_repair():
    context = _audit_test_context()
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    gen = _test_grade_gen(context)
    gen.config.output_max_retries = 1
    crashing = '''
def evaluate(trajectory, initial_state, final_state):
    return {"constraints": [], "subgoals": [{"id": "finish", "passed": _missing_helper(final_state), "evidence": {}}]}
'''
    fixed = '''
def evaluate(trajectory, initial_state, final_state):
    return {"constraints": [], "subgoals": [{"id": "finish", "passed": final_state["Env"]["done"], "evidence": {}}]}
'''
    prompts = []

    async def stage(*args, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        gen.context_manager.remember_prompt_contract(context.id, kwargs["sub_id"], prompts[-1])
        return {"grade": crashing if len(prompts) == 1 else fixed}

    gen._run_stage.side_effect = stage
    code = asyncio.run(gen._implement_grade(context, sub_id="grade"))
    from src.gen.grade_gen.grade import compile_grade_fcn

    assert len(prompts) == 2
    grader = compile_grade_fcn(code)
    assert grader.evaluate([], context.initial_state, {"Env": {"done": True}}).success
    assert not grader.evaluate([], context.initial_state, {"Env": {"done": False}}).success


def test_cases_gate_every_check_and_negative_non_target_subgoals_are_label_disputes():
    from src.gen.grade_gen.grade import GradeReport
    from src.gen.grade_gen.state import _check_mismatches

    report = GradeReport(subgoals=[{"id": "finish", "passed": False}, {"id": "report", "passed": False}])
    labels = {"finish": False, "report": True}
    negative = {"judge_decision": False, "check_results": labels, "target_check_ids": ["finish"]}
    positive = {"judge_decision": True, "check_results": {"finish": True, "report": True}, "request_satisfied": True}
    mismatch = _check_mismatches(negative, report, "near_miss")
    assert [(f["check_id"], f["kind"], f["expected"], f["actual"]) for f in mismatch] == [
        ("report", "label_dispute", True, False),
    ]
    assert {(f["check_id"], f["kind"]) for f in _check_mismatches(positive, report, "alt")} == {
        ("finish", "check_mismatch"), ("report", "check_mismatch"),
    }
    wrong_target = GradeReport(subgoals=[{"id": "finish", "passed": True}, {"id": "report", "passed": True}])
    assert [(f["check_id"], f["kind"]) for f in _check_mismatches(negative, wrong_target, "near_miss")] == [
        ("finish", "check_mismatch"),
    ]
    # A constraint the grader fails zeroes the reward, so a negative's non-target constraint label still gates
    report = GradeReport(constraints=[{"id": "preserve", "passed": False}],
                         subgoals=[{"id": "finish", "passed": False}, {"id": "report", "passed": False}])
    negative = {"judge_decision": False, "target_check_ids": ["finish"],
                "check_results": {"preserve": True, "finish": False, "report": True}}
    assert [(f["check_id"], f["kind"]) for f in _check_mismatches(negative, report, "near_miss")] == [
        ("preserve", "check_mismatch"), ("report", "label_dispute"),
    ]


def test_authoring_bounds_check_count_and_report_checks_but_stored_specs_load():
    from src.utils.decorator import ModelOutputValidationError

    raw = {key: value for key, value in asdict(_design()).items() if key != "required_evidence"}
    check = {key: value for key, value in raw["checks"][0].items() if key != "kind"}
    raw["checks"] = [{**check, "id": f"c{index}"} for index in range(MAX_CHECKS + 1)]
    assert len(parse_task_spec(raw).checks) == MAX_CHECKS + 1
    with pytest.raises(ModelOutputValidationError, match="checks"):
        parse_task_spec(raw, authoring=True)
    # Graders never read the reply, so Design cannot author a report check; stored ones still load
    raw["checks"] = [{**check, "id": "r0", "evidence_kind": "report"}, {**check, "id": "act"}]
    with pytest.raises(ModelOutputValidationError, match="not graded"):
        parse_task_spec(raw, authoring=True)
    assert [c.evidence_kind for c in parse_task_spec(raw).checks] == ["report", "state"]
    raw["checks"] = [{**check, "id": "keep", "evidence_kind": "preservation"}]
    with pytest.raises(ModelOutputValidationError, match="state check"):
        parse_task_spec(raw, authoring=True)


def test_saved_probe_outcomes_of_older_folders_still_classify():
    assert execute_stage.probe_outcome({"solved": True}) == "solved"
    assert execute_stage.probe_outcome({"solved": False, "termination": "assistant_final"}) == "failed"
    assert execute_stage.probe_outcome({"solved": False, "termination": "max_step"}) == "inconclusive"
    assert execute_stage.probe_outcome({"error": "APIConnectionError"}) == execute_stage.probe_outcome(None) == "missing"


def _saving_gen(tmp_path):
    from src.gen import GenLogger

    gen = object.__new__(QueryGen)
    gen.config = QueryGenConfig(save_folder=tmp_path / "task", environment_config_path="configs/v5.json")
    gen.logger = GenLogger(tmp_path / "log", stage="QueryGen")
    gen._task_folders = {}
    gen.tool_manager = SimpleNamespace(builtin_servers=["Clock"], _servers={
        "Requests": {"path": "envs/tools/Requests.py", "source_code": b"class Requests: ...\n"},
        "Clock": {"path": "src/tools/clock.py", "source_code": b"class Clock: ...\n"},
        "Unused": {"path": "envs/tools/Unused.py", "source_code": b""},
    })
    return gen


def _saved_lifecycle():
    def turn(phase, step):
        best = Task(query=f"Handle {phase}\r\n", candidate_index=1, covered=[phase], validity_status="valid",
                    grade_fcn="def grade_fcn(*_):\r\n    return {}\n", construction={"cases": [step]})
        return Turn(start_time=f"2026-10-0{step + 1}T09:00:00", init_state={"Requests": {"n": step}},
                    final_state={"Requests": {"n": step + 1}}, next_state={"Requests": {"n": step + 1}},
                    tasks=[Task(query="rejected", covered=[phase]), best], best_task=best)

    plan = {"persona": "Ops lead", "scenario": "Requests pile up.", "phases": []}
    scenario = Scenario(
        narrative="Requests pile up.", start_time="2026-10-01T09:00:00",
        phases=[Phase(id=f"p{i}", status=status, envs=["Requests"],
                      event=Event(f"Event {i}", f"2026-10-0{i + 1}T09:00:00"))
                for i, status in enumerate(["done", "done", "skipped"])],
        state={"Requests": {"n": 0}}, seed_receipt={"manifest": []},
        turns=[turn("p0", 0), turn("p1", 1)],
    )
    return QueryGenContext(config=None, id="abcdef0123456789", envs=["Requests"],
                           persona="Ops lead", plan=plan, scenarios=[scenario])


def test_task_folder_holds_one_snapshot_and_runnable_phases_that_load_back(tmp_path):
    from src.utils.query_sample import load_environment_registry, load_query_sample, query_sample_paths
    from src.gen.query_gen.query import load_turn

    gen, context = _saving_gen(tmp_path), _saved_lifecycle()
    gen._save_sample(context, status="finalized", outcome="succeeded")
    folder = gen.task_folder(context)
    sample = load_query_sample(folder)
    assert folder == tmp_path / "task" / f"requests_{folder.name.split('_')[1]}_abcdef01"
    assert sorted(path.name for path in folder.iterdir()) == ["envs", "lifecycle.json", "phase_0", "phase_1", "plan.json", "run.json", "status.json"]
    assert sorted(path.name for path in (folder / "envs").iterdir()) == ["Clock.py", "Requests.py"]
    assert json.loads((folder / "plan.json").read_text()) == {**context.plan, "run_id": json.loads((folder / "status.json").read_text())["run_id"]}
    # Runnable material is split from diagnostics; text keeps its exact line endings
    assert (folder / "phase_1" / "task.md").read_bytes() == b"Handle p1\r\n"
    assert sorted(json.loads((folder / "phase_1" / "state.json").read_text())) == ["final_state", "init_state", "next_state"]
    record = json.loads((folder / "phase_1" / "task.json").read_text())
    assert (record["phase"], record["previous_phase"]) == ("phase_1", "phase_0")
    assert not {"query", "grade_fcn", "construction"} & set(record["best_task"])
    assert [task["query"] for task in json.loads((folder / "phase_1" / "construction.json").read_text())["candidates"]] == ["rejected"]

    for saved, original in zip(sample["scenarios"], context.scenarios, strict=True):
        assert [load_turn(turn) for turn in saved["turns"]] == original.turns
    assert sample["plan"] == {**context.plan, "run_id": json.loads((folder / "status.json").read_text())["run_id"]} and sample["environment_config_path"] == str((folder / "lifecycle.json").resolve())
    assert load_environment_registry(folder / "lifecycle.json")["Requests"]["path"] == str((folder / "envs/Requests.py").resolve())
    phase = load_query_sample(folder / "phase_0")
    assert phase["task_selection"] == {"scenario": 0, "turn": 0} and len(phase["scenarios"][0]["turns"]) == 1
    assert [item["status"] for item in phase["scenarios"][0]["phases"]] == ["done", "pending", "skipped"]

    (tmp_path / "task" / "planned_only").mkdir()
    (tmp_path / "task" / "planned_only" / "plan.json").write_text("{}")
    assert query_sample_paths(tmp_path / "task") == [folder]
    assert query_sample_paths(tmp_path / "task" / "planned_only") == []
    gen.tool_manager._servers["Requests"]["source_code"] = b"class Requests: changed\n"
    with pytest.raises(ValueError, match="changed within lifecycle"):
        gen._save_sample(context, status="finalized", outcome="succeeded")


def test_saved_quality_separates_consumer_choices_from_computed_answers_and_goal_narrowing(tmp_path):
    gen, context = _saving_gen(tmp_path), _saved_lifecycle()
    task = context.scenarios[0].turns[0].best_task
    task.construction["judges"] = {"review": {"items": {
        "levers": [{"decision": "Inflated legacy arithmetic claim", "evidence": "Preview", "leak": ""}],
        "quality": {"family": "routine_execution", "presentation": "short_request",
                    "goal_narrowing": "Publication narrowed to an observable correction request.",
                    "choices": [
                        {"id": "authority", "kind": "consumer_selected", "decision": "Choose the current authority",
                         "evidence": "Public sources conflict; the latest signed version governs."},
                        {"id": "amount", "kind": "tool_computed", "decision": "Calculate the total", "evidence": "Preview supplies it."},
                        {"id": "hold", "kind": "public_given", "decision": "Hold publication", "evidence": "The request says to hold."},
                    ]},
    }}}
    gen._save_sample(context, status="finalized", outcome="succeeded")
    quality = json.loads((gen.task_folder(context) / "run.json").read_text())["quality"]
    assert quality["examples"][0]["decisions"] == [{
        "decision": "Choose the current authority", "evidence": "Public sources conflict; the latest signed version governs."}]
    assert quality["examples"][0]["choice_counts"] == {"consumer_selected": 1, "tool_computed": 1, "public_given": 1}
    assert quality["examples"][0]["goal_narrowing"] == "Publication narrowed to an observable correction request."

@pytest.mark.asyncio
async def test_lifecycle_logs_move_into_its_task_folder(tmp_path):
    from src.gen import Gen, GenLogger

    logger = GenLogger(tmp_path / "log", stage="QueryGen")
    logger.add_log("abc", "PlanAgent", {"output": "plan"})
    logger.save_progress("abc")
    assert (tmp_path / "log" / "in_progress" / "abc.json").is_file()
    logger.task_logs["abc"] = tmp_path / "task" / "t" / "logs"
    logger.save_progress("abc")
    assert (tmp_path / "task/t/logs/QueryGen/in_progress/abc.json").is_file()

    name = await Gen.dump_log(SimpleNamespace(logger=logger), "abc", "design")
    assert name.endswith("_design.json")
    assert await Gen.dump_log(SimpleNamespace(logger=logger), "abc", "design") is None
    assert json.loads((tmp_path / "task/t/logs/QueryGen" / name).read_text())["PlanAgent"] == [{"output": "plan"}]
    assert not list(tmp_path.rglob("in_progress/*.json"))


def test_phase_times_are_normalized_to_utc():
    from src.utils.parser import utc_time

    # Env clocks parse `Z`; a Plan offset written verbatim broke every Parcel date parser
    assert utc_time("2026-08-04T09:00:00-04:00") == "2026-08-04T13:00:00Z"
    assert utc_time("2026-08-04T09:00:00") == "2026-08-04T09:00:00Z"
    assert utc_time("not a time") is None


def test_a_mechanical_plan_failure_gets_one_repair_without_a_redesign(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00",
            phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"items": {"Alice": "pending"}}},
        )],
    )
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=0, max_task_evolve=0),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"),
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=lambda *args: pytest.fail("A repairable plan was discarded"),
        _grade_for_commit=AsyncMock(side_effect=lambda _context, task: task),
        _commit_turn=AsyncMock(),
    )
    design_mock = AsyncMock(side_effect=lambda *a, **k: _design())
    monkeypatch.setattr(design_stage, "design", design_mock)
    propose_mock = AsyncMock(return_value=_proposal())
    monkeypatch.setattr(propose_stage, "propose", propose_mock)
    monkeypatch.setattr(propose_stage, "proposal_feedback", lambda task, failure: failure)
    outcomes = iter(["max_step", "assistant_final"])

    def execute(_gen, _context, task):
        reason = next(outcomes)
        task.construction["execution"] = {"error": "call 2 failed"}
        return Attempt(termination_reason=reason)

    monkeypatch.setattr(execute_stage, "execute_plan", execute)
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *_: [])
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(
        return_value={"accepted": True, "route": "", "reason": "", "feedback": []}))
    gen.construct_task = QueryGen.construct_task.__get__(gen)
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    result = asyncio.run(QueryGen.construct(gen, context))
    assert result.candidate_index == 1 and design_mock.await_count == 1 and propose_mock.await_count == 2


def test_propose_packet_survives_prose_fences_and_quoted_tags():
    from src.gen.query_gen.propose import _proposal_payload

    packet = {"rejection": {"reason": "unsupported_transition", "evidence": "x"}}
    fenced = "The plan cannot work.\n```json\n" + json.dumps(packet) + "\n```"
    quoted = "I return a <proposal> packet as asked.\n<proposal>" + json.dumps(packet) + "</proposal>"
    assert _proposal_payload(fenced) == packet
    assert _proposal_payload(quoted) == packet
    with pytest.raises(ModelOutputValidationError, match="no <proposal> block"):
        _proposal_payload("no packet here")
    with pytest.raises(ModelOutputValidationError, match=r"valid JSON object: .* at .*<<HERE>>"):
        _proposal_payload('<proposal>{"task": {"request": "say "hi" now"}}</proposal>')
    assert _proposal_payload(json.dumps(packet)) == packet


class _DeskTools:
    """Env with a read-only list, a state-changing ack, and an ack that rejects unknown ids."""

    def __init__(self):
        self.clients = {}

    def resolve_server(self, _name):
        return "Desk"

    def get_or_create_client(self, client_id, state):
        self.clients[client_id] = deepcopy(state)

    def call_tool(self, client_id, name, arguments):
        state = self.clients[client_id]
        if name == "Desk_list":
            return json.dumps(list(state["reports"]))
        if arguments["report_id"] not in state["reports"]:
            return json.dumps({"error": "NOT_FOUND"})
        state["acked"].append(arguments["report_id"])
        return json.dumps({"ok": True})

    def close_client(self, client_id):
        return self.clients.pop(client_id)

    def validate_config(self, env, state):
        return f"Successfully validate config for {env}."


def _desk_case(explored, max_plan_calls=4):
    opening = {"Desk": {"reports": {"VR-2026-0039": {"status": "new"}}, "acked": []}}
    gen = SimpleNamespace(
        tool_manager=_DeskTools(), logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        config=SimpleNamespace(max_repeated_results=3, max_plan_calls=max_plan_calls),
        _active_envs=lambda _context: ["Desk"],
    )
    context = SimpleNamespace(
        id="test", turns=[], assistant_tools=[], current_turn=SimpleNamespace(init_state=opening),
    )
    ack = {"id": "ack", "tool": "Desk_ack", "arguments": {"report_id": "VR-2026-0039"}}
    task = Task(
        query="Handle the new report.", spec=_design(), candidate_index=0,
        construction={"tool_calls": [ack], "reference_reply": "Done.", "exploration": {"calls": explored}},
    )
    task.reference = execute_plan(gen, context, task)
    return gen, context, task, ack


def test_reference_records_observed_effects_without_extra_public_calls():
    class ObservedDesk(_DeskTools):
        def get_config(self, client_id):
            return deepcopy(self.clients[client_id])

    gen, context, _, ack = _desk_case([])
    gen.tool_manager = ObservedDesk()
    gen.tool_manager.call_tool = Mock(wraps=gen.tool_manager.call_tool)
    reference, error = execute_stage.execute_calls(
        gen, context, "Handle the report.", [{"id": "list", "tool": "Desk_list", "arguments": {}}, ack],
        "Done.", "observed-effects",
    )
    assert not error
    calls = [call for step in reference.trajectory if step["role"] == "assistant" for call in step.get("tools", [])]
    assert [call["state_changed"] for call in calls] == [False, True]
    assert gen.tool_manager.call_tool.call_count == 4 # Original two calls plus the existing replay only
    profile = reference_profile(reference.trajectory)
    assert profile["observed_writes"] == profile["writes"] == 1
    assert profile["observed_noops"] == 1 and profile["unknown_effects"] == 0


def test_host_prepends_the_exploration_read_that_exposed_an_underived_id():
    mutating = {"tool": "Desk_ack", "arguments": {"report_id": "VR-2026-0039"}}
    listing = {"tool": "Desk_list", "arguments": {}}
    gen, context, task, ack = _desk_case([mutating, listing])
    assert execute_stage.underived_identifiers(context, task)
    assert execute_stage.insert_missing_reads(gen, context, task)
    assert task.construction["tool_calls"] == [{"id": "read_1", **listing}, ack]
    assert task.reference.termination_reason == "assistant_final" and not execute_stage.underived_identifiers(context, task)
    assert context.current_turn.init_state["Desk"]["acked"] == []


def test_host_leaves_the_plan_alone_without_a_read_only_source_or_room():
    mutating = {"tool": "Desk_ack", "arguments": {"report_id": "VR-2026-0039"}}
    gen, context, task, ack = _desk_case([mutating])
    reference = task.reference
    assert not execute_stage.insert_missing_reads(gen, context, task)
    assert task.construction["tool_calls"] == [ack] and task.reference is reference

    gen, context, task, ack = _desk_case([{"tool": "Desk_list", "arguments": {}}], max_plan_calls=1)
    assert not execute_stage.insert_missing_reads(gen, context, task)
    assert task.construction["tool_calls"] == [ack]


def test_propose_records_the_distinct_exploration_calls(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))])],
        assistant_tools=[{"function": {"name": "Env_mark"}}],
    )
    context.start_turn()
    call = {"name": "Env_mark", "arguments": {"name": "Alice"}}
    trace = [{"role": "assistant", "content": "", "tools": [call]}, {"role": "assistant", "content": "", "tools": [call]},
             {"role": "assistant", "content": f"<proposal>{json.dumps(_bound_proposal())}</proposal>"}]

    async def loop(gen, context, agent, prompt, *, sub_id, **_kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        return trace, {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", lambda *_args: None)
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24, output_max_retries=1), context_manager=GenContextManager(),
    )
    task = Task(spec=_design())
    asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert task.construction["exploration"]["calls"] == [{"tool": "Env_mark", "arguments": {"name": "Alice"}}]


def test_construct_tries_every_design_when_each_is_blocked(monkeypatch):
    # Two Designs blocked for the same category may still be blocked by different tools
    reasons = ["unsupported_transition", "unsupported_transition", "unsupported_transition"]
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"items": {"Alice": "pending"}}},
        )],
    )
    discarded = []
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=2),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=lambda _context, _task, reason, evidence="": discarded.append((reason, evidence)),
    )
    design_mock = AsyncMock(side_effect=lambda *a, **k: _design())
    reasons = iter(reasons)
    propose_mock = AsyncMock(side_effect=lambda *a, **k: {"rejection": {"reason": next(reasons), "evidence": "some evidence"}})
    monkeypatch.setattr(design_stage, "design", design_mock)
    monkeypatch.setattr(propose_stage, "propose", propose_mock)
    gen.construct_task = QueryGen.construct_task.__get__(gen)
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    assert asyncio.run(QueryGen.construct(gen, context)) is None
    assert design_mock.await_count == 3
    assert discarded[0][0] == "construction_budget_exhausted"


@pytest.mark.parametrize("reason", ["naturalness", "lever_leak", "intent_drift"])
@pytest.mark.parametrize("max_repairs", [0, 1])
def test_bounded_quality_acceptance_preserves_raw_review_and_never_waives_drift(monkeypatch, reason, max_repairs):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"items": {"Alice": "pending"}}},
        )],
    )
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=max_repairs),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        review_agent=SimpleNamespace(name="ReviewAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
    )
    packet = _review(leak="Alice" if reason == "lever_leak" else "")
    if reason == "naturalness":
        packet["quality"]["naturalness"] = "Unnecessary procedural narration"
    elif reason == "intent_drift":
        packet["quality"].update(naturalness="Unnecessary procedural narration",
                                 intent_drift="Repair invents an exclusive route preference")
    raw_review = parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


    monkeypatch.setattr(design_stage, "design", AsyncMock(side_effect=lambda *a, **k: _design()))
    proposals = AsyncMock(return_value=_proposal())
    monkeypatch.setattr(propose_stage, "propose", proposals)
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *a: Attempt(
        termination_reason="assistant_final", judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True)))
    monkeypatch.setattr(execute_stage, "crashed_call", lambda task: "")
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda context, task: [])
    monkeypatch.setattr(review_stage, "review", AsyncMock(return_value=raw_review))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "Public"}))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute_stage, "judge_noop", AsyncMock(return_value={"finish": False}))
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    discarded = []
    gen._discard_turn = lambda *args, **kwargs: discarded.append((args, kwargs))
    task = asyncio.run(QueryGen.construct_task(gen, context))
    if reason == "intent_drift":
        assert task is None and len(discarded) == 1
        assert all(candidate.validity_status != "valid" for candidate in context.current_turn.tasks)
        assert all(not candidate.construction["review"]["quality_only"] for candidate in context.current_turn.tasks)
        assert proposals.await_count == max_repairs + 2 # Existing final material repair is not a waiver
    else:
        assert task.validity_status == "valid"
        assert task.construction["judges"]["review"] == raw_review
        assert task.construction["review"]["quality_only"]
        assert "lever_leaks" not in task.construction and "quality_issues" not in task.construction
        assert task.construction["quality_acceptance"] == {
            "status": "waived", "source": "review", "reasons": [reason], "repair_count": max_repairs}
        assert task.construction["difficulty_profile"]["empirical"]["status"] == "unmeasured"
        assert proposals.await_count == max_repairs + 1


def test_construct_preserves_original_request_after_noop_relabel(monkeypatch):
    context = QueryGenContext(config=None, id="intent-relabel", scenarios=[Scenario(
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )])
    spec = _design()
    spec.checks.append(TaskCheck("preserve", "subgoal", "Keep Bob open", "state", "Close Bob"))
    original = "Mark Alice done using any supported route and keep Bob open."
    prompts = []

    async def propose(_gen, context, task, **_kwargs):
        prompts.append(review_stage.original_request(context, task))
        packet = _proposal()
        packet["task"]["request"] = original if len(prompts) == 1 else "Mark Alice done and keep Bob open."
        return packet

    async def judge(_gen, _context, task):
        if len(prompts) == 1:
            # judge_candidate replaces TaskSpec when no-op labeling discovers an already-satisfied subgoal.
            task.spec = replace(task.spec, checks=[task.spec.checks[0],
                replace(task.spec.checks[1], kind="constraint", evidence_kind="preservation")])
            task.construction["judges"] = {"review": {"feedback": [{"problem": "Stilted wording"}]}}
            return {"accepted": False, "quality_only": True, "route": "propose", "reason": "defect",
                    "feedback": [{"owner": "propose", "reason": "naturalness", "problem": "Stilted wording"}]}
        return {"accepted": True}

    gen = SimpleNamespace(config=SimpleNamespace(max_designs=1, max_repairs=1),
        logger=SimpleNamespace(logger=logging.getLogger("intent-relabel-test")),
        design_agent=SimpleNamespace(name="Design"), propose_agent=SimpleNamespace(name="Propose"))
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    monkeypatch.setattr(design_stage, "design", AsyncMock(return_value=spec))
    monkeypatch.setattr(propose_stage, "propose", propose)
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *_args: Attempt(termination_reason="assistant_final"))
    monkeypatch.setattr(execute_stage, "crashed_call", lambda _task: "")
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *_args: [])
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    task = asyncio.run(QueryGen.construct_task(gen, context))
    assert task is not None and prompts == ["", original]
    assert review_stage.original_request(context, task) == original
    assert [candidate.construction["design_origin"] for candidate in context.current_turn.tasks] == [0, 0]
    restored = load_turn(asdict(context.current_turn))
    assert review_stage.previous_findings(SimpleNamespace(current_turn=restored), restored.tasks[-1]) == ["Stilted wording"]


@pytest.mark.parametrize("reason", ["naturalness", "lever_leak", "intent_drift"])
def test_binding_repair_uses_bounded_quality_acceptance_without_losing_original_intent(monkeypatch, reason):
    from src.gen.query_gen import run as run_stage

    packet = _bound_proposal()
    task = Task(query=packet["task"]["request"], spec=_design(), reference=Attempt(), construction={
        "original_request": "Mark Alice done using any supported route.",
        "design_origin": 0,
        "tool_calls": packet["tool_calls"], "reference_reply": packet["task"]["reference_reply"],
        "evidence": {"finish": {"task_description": "Mark Alice done"}},
        "grade_feedback": {"feedback": [{"owner": "query_gen", "kind": "contract_defect", "problem": "Missing binding"}]},
    })
    turn = Turn(tasks=[task], best_task=task)
    context = SimpleNamespace(current_turn=turn, turns=[])
    gen = SimpleNamespace(config=SimpleNamespace(max_repairs=1),
        propose_agent=SimpleNamespace(name="Propose"), logger=SimpleNamespace(logger=logging.getLogger("repair-test")))
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    seen = []

    async def propose(_gen, context, candidate, **_kwargs):
        seen.append(review_stage.original_request(context, candidate))
        assert _kwargs["binding_only"] is True
        return {"evidence": packet["evidence"]}

    raw = _review(leak="Alice" if reason == "lever_leak" else "")
    if reason != "lever_leak":
        raw["quality"][reason] = "The request needs correction"
    parsed = parse_review(raw, task.spec, task.query, packet["evidence"])

    async def judge(_gen, _context, candidate):
        candidate.construction["judges"] = {"review": parsed}
        return {"accepted": False, "quality_only": reason != "intent_drift", "reason": "defect",
                "route": "propose", "feedback": parsed["feedback"]}

    async def qualify(_context, candidate, *, reuse_contrast=False):
        candidate.grade_trustworthy = True

    gen._qualify_grade = AsyncMock(side_effect=qualify)
    monkeypatch.setattr(propose_stage, "propose", propose)
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    monkeypatch.setattr(run_stage.evidence, "inherit_repair_bank", AsyncMock())
    monkeypatch.setattr(run_stage.evolve, "repaired_witness", lambda *_args: True)
    repaired = asyncio.run(QueryGen._repair_grade_contract(gen, context, task))
    assert seen == [task.construction["original_request"]]
    assert gen._qualify_grade.await_count == (reason != "intent_drift")
    assert (repaired is task) == (reason == "intent_drift")
    assert repaired.query == task.query
    assert repaired.spec == task.spec
    assert repaired.construction["reference_reply"] == task.construction["reference_reply"]
    assert repaired.construction["tool_calls"] == task.construction["tool_calls"]
    inherited_bank = run_stage.evidence.inherit_repair_bank
    assert inherited_bank.await_count == (reason != "intent_drift")
    assert turn.tasks[-1].construction["judges"]["review"] == parsed
    assert turn.tasks[-1].construction["design_origin"] == 0


def test_a_propose_owned_judge_finding_earns_one_extra_repair(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"items": {"Alice": "pending"}}},
        )],
    )
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=0),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=lambda *a, **k: None,
    )
    verdicts = iter([
        {"accepted": False, "route": "propose", "reason": "defect",
         "feedback": [{"judge": "forward", "owner": "propose", "check_id": "tool_calls", "evidence": "x"}]},
        {"accepted": True, "route": "", "reason": "", "feedback": []},
    ])

    async def judge(_gen, _context, task):
        task.construction["judges"] = {"review": {"accepted": True}}
        return next(verdicts)

    propose_mock = AsyncMock(return_value=_proposal())
    monkeypatch.setattr(design_stage, "design", AsyncMock(side_effect=lambda *a, **k: _design()))
    monkeypatch.setattr(propose_stage, "propose", propose_mock)
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *a: Attempt(termination_reason="assistant_final"))
    monkeypatch.setattr(execute_stage, "crashed_call", lambda task: "")
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda context, task: [])
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    task = asyncio.run(QueryGen.construct_task(gen, context))
    assert task is not None and task.validity_status == "valid" and propose_mock.await_count == 2


def test_advance_agent_is_skipped_only_for_clock_only_policies():
    class Hooked:
        AUTHORING_POLICY = {"advance": ["/current_time", "/profile/today"]}

        @staticmethod
        def advance(state, new_time):
            return state

    modules = {"Hooked": Hooked, "Plain": SimpleNamespace(AUTHORING_POLICY={"advance": ["/profile/today"]}),
               "Empty": SimpleNamespace(AUTHORING_POLICY={"advance": []}),
               "Writes": SimpleNamespace(AUTHORING_POLICY={"advance": ["/current_time", "/events"]})}
    manager = SimpleNamespace(
        _servers={name: {"module": module} for name, module in modules.items()},
        authoring_policy=lambda env: modules[env].AUTHORING_POLICY,
    )
    gen = SimpleNamespace(tool_manager=manager)
    assert [QueryGen._clock_only(gen, env) for env in modules] == [True, False, True, False]


def test_quote_check_allows_case_and_ellipsis_spans_and_names_every_miss():
    from src.gen.task_contract import quotes_request, validate_evidence

    request = "Please  put all four travelers\non one order, then settle it with the corporate Visa before the offer expires."
    assert quotes_request("Put all four travelers on one order", request)
    assert quotes_request("put all four travelers ... settle it with the corporate visa", request)
    assert quotes_request("put all four travelers… before the offer expires.", request)
    assert not quotes_request("settle it ... put all four travelers", request)  # spans keep their order
    assert not quotes_request("book it for Luca", request) and not quotes_request("...", request)

    design = parse_task_spec({
        "goal": "g", "rationale": "r", "levers": _LEVERS,
        "checks": [{"id": cid, "evidence_kind": "state", "intent": "i", "mistake": "m"} for cid in ("first", "second", "third")],
    })
    evidence = {
        "first": {"task_description": "carry it through"},
        "second": {"task_description": "put all four travelers ... corporate Visa"},
        "third": {"task_description": "his ticket is issued today", "basis": "policy"},
    }
    with pytest.raises(ModelOutputValidationError) as caught:
        validate_evidence(evidence, design, request)
    message = str(caught.value)
    assert "evidence.first" in message and "evidence.third" in message and "evidence.second" not in message


def test_binding_paths_reject_keys_on_lists_and_missing_object_keys():
    from src.gen.task_contract import resolve_path

    with pytest.raises(ModelOutputValidationError):
        resolve_path({"data": [{"id": 1}, {"id": 2}]}, ["data", "id"])
    with pytest.raises(ModelOutputValidationError):
        resolve_path({"accounts": []}, ["statements"])


def test_trajectory_arguments_reach_graders_and_exploration_as_objects():
    from src.utils.parser import json_object
    from src.utils.trajectory import normalize_trajectory

    assert json_object('{"account_id": "A1"}') == {"account_id": "A1"}
    assert json_object({"account_id": "A1"}) == {"account_id": "A1"}
    assert json_object("not json") == "not json" and json_object("[1]") == "[1]"

    trajectory = [
        {"role": "assistant", "content": "", "tools": [
            {"name": "Env_a", "arguments": '{"account_id": "A1"}'}, {"name": "Env_b", "arguments": "oops"},
        ]},
        {"role": "tool", "content": "", "tools": [{"name": "Env_a", "result": "{}"}, {"name": "Env_b", "result": "{}"}]},
    ]
    events = normalize_trajectory(trajectory)
    assert [event["arguments"] for event in events] == [{"account_id": "A1"}, {"_raw": "oops"}]
    assert normalize_trajectory(events)[0]["arguments"] == {"account_id": "A1"}


class _ChainTools:
    """list -> get -> act: the act call's id is only exposed by a get call whose own id comes from the list."""

    def __init__(self, broken=False):
        self.clients = {}
        self.broken = broken

    def resolve_server(self, _name):
        return "Desk"

    def get_or_create_client(self, client_id, state):
        self.clients[client_id] = deepcopy(state)

    def validate_config(self, env, state):
        bad = self.broken and state["acted"]
        return f"Fail to validate config for {env}: acted must be empty." if bad else f"Successfully validate config for {env}."

    def call_tool(self, client_id, name, arguments):
        state = self.clients[client_id]
        if name == "Desk_list":
            return json.dumps(["LC-0001"])
        if name == "Desk_get":
            return json.dumps({"presentations": ["pres_0042"]} if arguments["lc"] == "LC-0001" else {"error": "not_found"})
        state["acted"].append(arguments["presentation"])
        return json.dumps({"ok": True})

    def close_client(self, client_id):
        return self.clients.pop(client_id)


def _chain_case(explored, broken=False):
    gen = SimpleNamespace(
        tool_manager=_ChainTools(broken), logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        config=SimpleNamespace(max_repeated_results=3, max_plan_calls=6), _active_envs=lambda _context: ["Desk"],
    )
    context = SimpleNamespace(
        id="test", turns=[], assistant_tools=[],
        current_turn=SimpleNamespace(init_state={"Desk": {
            "credits": {"LC-0001": {"s": 1}}, "presentations": {"pres_0042": {"s": 1}}, "acted": [],
        }}),
    )
    act = {"id": "act", "tool": "Desk_act", "arguments": {"presentation": "pres_0042"}}
    task = Task(
        query="Handle the new presentation.", spec=_design(), candidate_index=0,
        construction={"tool_calls": [act], "reference_reply": "Done.", "exploration": {"calls": explored}},
    )
    return gen, context, task, act


def test_host_prepends_the_whole_chain_of_reads_behind_an_underived_id():
    get = {"tool": "Desk_get", "arguments": {"lc": "LC-0001"}}
    listing = {"tool": "Desk_list", "arguments": {}}
    gen, context, task, act = _chain_case([get, listing])
    task.reference = execute_plan(gen, context, task)
    assert execute_stage.underived_identifiers(context, task)
    assert execute_stage.insert_missing_reads(gen, context, task)
    assert [step["tool"] for step in task.construction["tool_calls"]] == ["Desk_list", "Desk_get", "Desk_act"]
    assert not execute_stage.underived_identifiers(context, task)

    # Without the list call in the exploration nothing exposes the get call's id: the plan is left alone
    gen, context, task, act = _chain_case([get])
    task.reference = execute_plan(gen, context, task)
    assert not execute_stage.insert_missing_reads(gen, context, task)
    assert task.construction["tool_calls"] == [act]


def test_a_plan_leaving_a_world_the_environment_cannot_reopen_is_a_plan_error():
    gen, context, task, _ = _chain_case([], broken=True)
    attempt = execute_plan(gen, context, task)
    assert attempt.termination_reason == "plan_error"
    assert "cannot reopen" in task.construction["execution"]["error"] and "acted must be empty" in task.construction["execution"]["error"]
    assert context.current_turn.init_state["Desk"]["acted"] == []

    gen, context, task, _ = _chain_case([])
    assert execute_plan(gen, context, task).termination_reason == "assistant_final"


def test_crashed_call_reads_only_exceptions_raised_inside_a_tool():
    crashed = Task(construction={"execution": {"error": "close (Desk_close) failed: Error calling Desk_close: ''"}})
    refused = Task(construction={"execution": {"error": 'close (Desk_close) failed: {"error": {"code": "invalid"}}'}})
    assert execute_stage.crashed_call(crashed) == "Error calling Desk_close: ''"
    assert execute_stage.crashed_call(refused) == "" and execute_stage.crashed_call(Task()) == ""


def test_construct_stops_when_two_plans_die_on_the_same_tool_exception(monkeypatch):
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(
            start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
            state={"Env": {"items": {}}},
        )],
    )
    discarded = []
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=2),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=lambda _context, _task, reason, evidence="": discarded.append((reason, evidence)),
    )
    feedback = []

    async def propose(_gen, _context, _task, *, sub_id, feedback="", start_plan="", preserved_evidence=None):
        feedbacks.append(feedback)
        return _proposal()

    feedbacks = feedback
    crash = "close (Env_mark) failed: Error calling Env_mark: ''"

    def execute(_gen, _context, task):
        task.construction["execution"] = {"termination_reason": "plan_error", "error": crash}
        return Attempt(termination_reason="plan_error")

    monkeypatch.setattr(design_stage, "design", AsyncMock(side_effect=lambda *a, **k: _design()))
    monkeypatch.setattr(propose_stage, "propose", propose)
    monkeypatch.setattr(execute_stage, "execute_plan", execute)
    gen.construct_task = QueryGen.construct_task.__get__(gen)
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    assert asyncio.run(QueryGen.construct(gen, context)) is None
    assert len(feedbacks) == 2
    assert discarded[0][0] == "repeated_world_block"


def test_unclosed_tag_leaves_no_dangling_fence_in_the_grader_source():
    from src.gen.grade_gen.state import unwrap_payload

    code = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})"
    assert unwrap_payload(code + "\n```") == code
    assert unwrap_payload(f"```python\n{code}\n```") == code
    assert unwrap_payload(code) == code


@pytest.mark.parametrize("reason", ["lever_leak", "naturalness", "intent_drift"])
def test_quality_routing_keeps_full_judging_but_never_waives_intent_drift(monkeypatch, reason):
    task = Task(spec=_design(), reference=Attempt(judge=Judge(
        decision=True, evidence="Done", check_results={"finish": True}, request_satisfied=True,
    )))
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
    )
    packet = _review(leak="Alice" if reason == "lever_leak" else "")
    if reason != "lever_leak":
        packet["quality"][reason] = "Repair changed the required user preference" if reason == "intent_drift" else "Stilted dictation"
    parsed = parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])
    monkeypatch.setattr(review_stage, "review", AsyncMock(return_value=parsed))
    backward = AsyncMock(return_value=None)
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "ok"}))
    noop = AsyncMock(return_value={"finish": False})
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert not result["accepted"] and result["route"] == "propose"
    assert result["quality_only"] is (reason != "intent_drift")
    assert result["feedback"][0]["reason"] == reason
    assert backward.await_count == noop.await_count == (reason != "intent_drift")
    assert task.construction["judges"]["review"] == parsed


def test_a_malformed_call_is_the_solvers_mistake_not_a_tool_crash():
    from src.utils.tool_result import is_tool_crash
    assert not is_tool_crash("Error calling desk_get: unknown tool for environment desk. Available tools: []")
    assert not is_tool_crash("Error calling desk_list: Desk.list() got an unexpected keyword argument 'when'")
    assert is_tool_crash("Error calling desk_quote: could not convert string to float: 'txn_1'")
    assert not is_tool_crash('{"error": "not found"}')


def test_a_repaired_candidate_is_reviewed_against_its_predecessor_findings():
    design = _design()
    old = Task(query="Mark Alice done.", spec=design, construction={"judges": {"review": {
        "feedback": [{"problem": "Bob is not protected"}]}}})
    other = Task(query="Other", spec=replace(design, goal="Different goal"))
    new = Task(query="Mark Alice done.", spec=design)
    for candidate in (old, new):
        candidate.construction["design_origin"] = 1
    context = SimpleNamespace(current_turn=SimpleNamespace(tasks=[other, old, new]))
    assert review_stage.previous_findings(context, new) == ["Bob is not protected"]
    fresh = Task(query="Other", spec=replace(design, goal="Third goal"))
    assert review_stage.previous_findings(SimpleNamespace(current_turn=SimpleNamespace(tasks=[old, fresh])), fresh) == []


def test_review_repair_history_keeps_missing_meaning_and_overrestriction_findings():
    design = _design()
    missing = "The required determination is missing from the source reason"
    overfixed = "The reference reason wording is not required"
    old = Task(spec=design, construction={"judges": {"review": {"feedback": [{"problem": missing}]}}})
    repair = Task(spec=design, construction={"judges": {"review": {
        "feedback": [{"problem": missing}, {"problem": overfixed}]}}})
    reviewed = Task(spec=design, construction={"judges": {"review": {"feedback": None}}})
    current = Task(spec=design)
    later = Task(spec=design, construction={"judges": {"review": {
        "feedback": [{"problem": "A later candidate is not this candidate's history"}]}}})
    for candidate in (old, repair, reviewed, current, later):
        candidate.construction["design_origin"] = 0
    context = SimpleNamespace(current_turn=SimpleNamespace(tasks=[old, repair, reviewed, current, later]))
    assert review_stage.previous_findings(context, current) == [missing, overfixed]
    context.current_turn.tasks = [old, repair]
    assert review_stage.previous_findings(context, current) == [missing, overfixed]
    restarted = Task(spec=replace(design), construction={"design_origin": 5})
    context.current_turn.tasks = [old, repair, restarted]
    assert review_stage.previous_findings(context, restarted) == []


@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("spec_replaced", [False, True])
def test_binding_repair_review_keeps_copied_spec_ancestry_and_rejected_sibling_findings(
        review_verifier, restored, spec_replaced):
    gen, context, task = review_verifier
    missing = "Required reason is not established by two caller-authored copies"
    overfixed = "Reference wording wrongly excludes a supported paraphrase"
    first = Task(candidate_index=0, query=task.query, spec=task.spec, construction={
        "design_origin": 0, "judges": {"review": {"feedback": [{"problem": missing}]}},
    })
    parent = Task(candidate_index=1, query=task.query, spec=task.spec, construction={"design_origin": 0})
    if spec_replaced:
        # No-op judging replaces the TaskSpec without starting a new Design.
        parent.spec = replace(parent.spec)
    rejected = Task(candidate_index=2, query=task.query, spec=deepcopy(task.spec), construction={
        "design_origin": 0, "contract_repair": {"parent": 1},
        "judges": {"review": {"feedback": [{"problem": overfixed}]}},
    })
    accepted = Task(candidate_index=3, query=task.query, spec=deepcopy(task.spec), construction={
        "design_origin": 0, "contract_repair": {"parent": 1}, "judges": {"review": {"feedback": []}},
    })
    child = Task(candidate_index=4, query="A distinct evolved request", spec=deepcopy(task.spec), construction={
        "design_origin": 4, "evolution": {"role": "child", "parent": 3},
        "judges": {"review": {"feedback": [{"problem": "The rejected child needs unrelated work"}]}},
    })
    task.candidate_index = 5
    task.construction.update(design_origin=0, contract_repair={"parent": 3})
    turn = Turn(tasks=[first, parent, rejected, accepted, child, task])
    if restored:
        turn = load_turn(asdict(turn))
        task = turn.tasks[-1]
    context.current_turn = turn
    gen._run_stage = AsyncMock(return_value={"review": _review()})
    result = asyncio.run(review_stage.review(gen, context, task, sub_id="binding-review"))
    assert result["accepted"]
    assert gen._run_stage.call_args.kwargs["context"].previous == [missing, overfixed]
    restarted = Task(candidate_index=6, query=task.query, spec=deepcopy(task.spec), construction={"design_origin": 6})
    turn.tasks.append(restarted)
    assert review_stage.previous_findings(context, restarted) == []


def _trajectory(results):
    steps = [{"role": "user", "content": "Do the work."}]
    for index, result in enumerate(results):
        steps.extend([
            {
                "role": "assistant",
                "content": "",
                "tools": [{
                    "name": "app_lookup",
                    "arguments": json.dumps({"id": index}),
                }],
            },
            {
                "role": "tool",
                "content": "",
                "tools": [{"name": "app_lookup", "result": result}],
            },
        ])
    steps.append({"role": "assistant", "content": "Done.", "tools": []})
    return steps


def test_tool_calls_count_every_assistant_call():
    assert count_tool_calls(_trajectory(["ok", "ok", "Error calling app_lookup: unknown tool."])) == 3
    assert count_tool_calls(_trajectory([])) == 0


def test_a_completed_reference_is_solvability_evidence():
    reference = Attempt(termination_reason="assistant_final", judge=Judge(decision=True, request_satisfied=True))
    assert Task(reference=reference, validity_status="valid").solvable
    assert not Task(reference=reference, validity_status="defect").solvable
    assert not Task(validity_status="valid").solvable


@pytest.mark.parametrize("serialized", [False, True])
def test_profile_uses_explicit_effects_not_endpoint_names(serialized):
    calls = [
        ("accounts_get", {"item_id": "item-123"}),
        ("get_balance", {"item_id": "item-123", "live": False}),
        ("transactions_sync", {"item_id": "item-123", "count": 100}),
        ("refresh_balance", {"item_id": "item-123", "account_ids": ["acct-123"]}),
        ("verify_micro_deposits", {"verification_id": "verification-123", "amounts": ["0.07", "0.15"]}),
    ]
    trajectory = [{"role": "assistant", "tools": [
        {"name": f"plaidopenbankingdesk_{name}", "arguments": json.dumps(arguments) if serialized else arguments}
        for name, arguments in calls
    ]}]

    unknown = reference_profile(trajectory)
    assert unknown["unknown_effects"] == 5 and unknown["writes"] == 0
    for index, call in enumerate(trajectory[0]["tools"]):
        call["state_changed"] = index >= 2
    assert reference_profile(trajectory) == {
        "calls": 5, "writes": 3, "write_values": 7,
        "capped_write_values": 7, "unique_write_tools": 3, "write_envs": 1,
        "unknown_effects": 0, "observed_writes": 3, "observed_noops": 2,
        "source": "structure", "calibration": "unmeasured",
    }


def test_cached_endpoint_exception_keeps_declared_writer_override_and_other_operations():
    assert is_read_tool("accounts_get")
    assert not is_read_tool("accounts_get", frozenset({"accounts_get"}))
    for name in ("transactions_sync", "refresh_balance", "accounts_update", "check_in"):
        assert not is_read_tool(name)


def _spec():
    return TaskSpec(
        goal="Finish Alice and preserve Bob", rationale="Separate requested outcomes", levers=[],
        checks=[
            TaskCheck("finish", "subgoal", "Alice is done", "state", "Leave Alice pending"),
            TaskCheck("preserve", "constraint", "Bob stays open", "preservation", "Close Bob"),
        ],
        required_evidence=[],
    )


def test_ordinary_judge_rejects_global_decision_that_contradicts_check_map():
    payload = {
        "decision": "true", "evidence": "The disputed check passes.",
        "check_results": {"finish": True, "preserve": False},
    }
    decision, _ = _parse_judge_verdict(payload)
    with pytest.raises(ModelOutputValidationError, match="conjunction"):
        validate_check_results(payload["check_results"], _spec(), decision)


def test_ordinary_judge_requires_boolean_summary():
    with pytest.raises(AssertionError, match="decision"):
        _parse_judge_verdict({"evidence": "Recorded facts.", "check_results": {"finish": True, "preserve": False}})


def test_reference_changes_no_row_claims_are_retried_in_session_without_a_repair():
    context = _audit_test_context()
    opening = {"Env": {"orders": {"o1": {"id": "o1", "done": False}}}}
    reference = {**context.trials[0], "final_state": {"Env": {"orders": {"o1": {"id": "o1", "done": True}}}}}
    context.initial_state, context.trials = opening, [reference]
    context.evidence = {"finish": {"task_description": "Publish Alice with the expected version", "binding": {
        "assertions": [{"id": "done", "op": "rows_equal", "scope": "order o1", "fields": ["done"],
                        "expected": [{"done": True}], "sources": [{"kind": "request", "quote": "Publish Alice"}]}],
        "allowed_variation": "any route", "mutations": [
            {"env": "Env", "collection": "orders", "fields": [["done"]], "create": False, "delete": False,
             "reason": "Requested completion on the observed order"}]}}}
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    gen = _test_grade_gen(context)
    gen.config.output_max_retries = 1
    unclaimed = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"done": row["done"]} for row in table(final_state, "orders", env="Env").values()]
'''
    claimed = unclaimed.replace('{"done": row["done"]}', 'row')
    prompts = []

    async def stage(*args, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        gen.context_manager.remember_prompt_contract(context.id, kwargs["sub_id"], prompts[-1])
        return {"grade": unclaimed if len(prompts) == 1 else claimed}

    gen._run_stage.side_effect = stage
    code = asyncio.run(gen._implement_grade(context, sub_id="grade"))
    from src.gen.grade_gen.grade import compile_grade_fcn

    assert len(prompts) == 2
    grader = compile_grade_fcn(code)
    assert grader.evaluate([], opening, reference["final_state"]).success
    extra = deepcopy(reference["final_state"])
    extra["Env"]["orders"]["o2"] = {"id": "o2", "done": True}
    assert not grader.evaluate([], opening, extra).success # rows_equal sees the extra order too


def test_a_variation_the_judge_finds_harmful_is_recorded_not_admitted(monkeypatch):
    import src.gen.grade_gen.contrast as contrast_stage
    import src.gen.grade_gen.evidence as evidence_stage

    task = Task(query="Mark Alice done.", spec=_design(), construction={"evidence": {
        "finish": {"task_description": "Mark Alice done"},
    }})
    task.reference = Attempt(trajectory=[], termination_reason="assistant_final",
                             judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True))

    async def fake_case(gen, context, task, *, case_id, provenance, target_check_ids, **kwargs):
        return {
            "id": case_id, "provenance": provenance, "final_state": {}, "state_diff": "",
            "trajectory": [{"call_id": 0, "name": "Env_x", "arguments": {}, "result": case_id}],
            "judge_decision": True, "judge_evidence": "", "check_results": {"finish": True},
            "request_satisfied": False, "request_gap": {"quote": "Mark Alice done", "problem": "cancelled an external request"},
            "target_check_ids": list(target_check_ids),
        }

    async def edits(*args, failures=None, **kwargs):
        variations = [] if failures else [{"tool_calls": [], "reply": "Done.", "claim": "cancel and reissue"}]
        return {"near_misses": {}, "variations": variations, "rejected": {}}

    monkeypatch.setattr(contrast_stage, "execute_contrast_case", fake_case)
    monkeypatch.setattr(contrast_stage, "plan_edits", edits)
    monkeypatch.setattr(evidence_stage, "input_identity", lambda *args: {"digest": "x"})
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        contrast_agent=SimpleNamespace(name="ContrastAgent"),
        logger=SimpleNamespace(logger=logging.getLogger("contrast-test")),
    )
    context = SimpleNamespace(turns=[], current_turn=SimpleNamespace(init_state={}))
    asyncio.run(contrast_stage.build_contrast_cases(gen, context, task))
    assert task.construction["cases"] == []
    assert len(task.construction["variation_rejections"]) == 1


_BINDING_REQUEST = "Finish Alice's request."
_BINDING_SPEC = TaskSpec("Finish Alice", "Complete the requested work", [
    {"lever": "implicit_reference", "realization": "Identify Alice"},
    {"lever": "derivation", "realization": "Determine the required outcome"},
], [TaskCheck("finish", "subgoal", _BINDING_REQUEST, "state", "Leave Alice pending")])
_BINDING = {"assertions": [{
    "id": "completion", "op": "rows_equal", "scope": "Alice's request",
    "fields": ["subject", "done"], "expected": [{"subject": "Alice", "done": True}],
    "sources": [{"kind": "request", "quote": _BINDING_REQUEST}],
}], "allowed_variation": "Generated ids and unrelated fields may vary.", "mutations": [
    {"env": "Env", "collection": "records", "fields": [["done"]], "create": False, "delete": False,
     "reason": "Requested completion on the identified Alice record"}]}


def _binding_packet():
    return {"task": {"request": _BINDING_REQUEST, "reference_reply": "Completed."},
            "tool_calls": [{"id": "finish_alice", "tool": "env_finish", "arguments": {"name": "Alice"}}],
            "evidence": {"finish": {"task_description": _BINDING_REQUEST, "binding": deepcopy(_BINDING)}}}


def test_flat_binding_is_rejected_without_mutating_or_silently_repairing_the_proposal():
    packet = _binding_packet()
    entry = packet["evidence"]["finish"]
    entry["basis"] = "Public finish tool documents the requested state transition."
    entry.update(entry.pop("binding"))
    original = deepcopy(packet)
    with pytest.raises(ModelOutputValidationError):
        parse_proposal(packet, design=_BINDING_SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert packet == original

    entry["binding"] = {key: entry.pop(key) for key in ("assertions", "allowed_variation", "mutations")}
    assert parse_proposal(packet, design=_BINDING_SPEC, tool_names={"env_finish"}, max_steps=3,
                          require_bindings=True) == packet


def test_row_assertion_extra_and_missing_keys_are_rejected_without_coercion():
    packet = _binding_packet()
    assertion = packet["evidence"]["finish"]["binding"]["assertions"][0]
    assertion["env"] = "Env"
    original = deepcopy(packet)
    with pytest.raises(ModelOutputValidationError):
        parse_proposal(packet, design=_BINDING_SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert packet == original

    scope = assertion.pop("scope")
    original = deepcopy(packet)
    with pytest.raises(ModelOutputValidationError):
        parse_proposal(packet, design=_BINDING_SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert packet == original
    assertion["scope"] = scope
    del assertion["env"]
    assert parse_proposal(packet, design=_BINDING_SPEC, tool_names={"env_finish"}, max_steps=3,
                          require_bindings=True) == packet


@pytest.mark.parametrize("where", ["initial_source", "preservation"])
def test_lowercase_tool_prefix_is_rejected_without_aliasing(where):
    assertion = deepcopy(_BINDING["assertions"][0])
    source = {"kind": "initial", "env": "receivablescollectiondesk", "path": ["invoices"],
              "tool": "receivablescollectiondesk_list_invoices"}
    if where == "initial_source":
        assertion["sources"] = [source]
    else:
        assertion = {"id": "protected", "op": "unchanged", "scope": "Protected invoices",
                     "env": source["env"], "path": ["invoices"], "shape": "collection",
                     "where": {}, "ignore_fields": [], "sources": [{"kind": "request", "quote": _BINDING_REQUEST}]}
    evidence = {"finish": {"binding": {"assertions": [assertion], "allowed_variation": "None"}}}
    initial = {"ReceivablesCollectionDesk": {"invoices": {}}}
    with pytest.raises(ModelOutputValidationError):
        validate_binding_paths(evidence, initial)
    assert (assertion["sources"][0] if where == "initial_source" else assertion)["env"] == source["env"]
    (assertion["sources"][0] if where == "initial_source" else assertion)["env"] = "ReceivablesCollectionDesk"
    validate_binding_paths(evidence, initial)


@pytest.mark.parametrize("leak", [False, True])
def test_backward_runs_only_after_successful_forward_and_viable_review(monkeypatch, leak):
    finished = set()
    gen = SimpleNamespace(review_agent=SimpleNamespace(name="Review"),
                          forward_judge_agent=SimpleNamespace(name="Forward"),
                          backward_judge_agent=SimpleNamespace(name="Backward"))
    task = Task(spec=_design(), reference=Attempt())

    async def review(*args, **kwargs):
        await asyncio.sleep(0)
        finished.add("review")
        return {"accepted": not leak, "feedback": [{
            "owner": "propose", "check_id": "task", "problem": "Names the record id",
            "suggestion": "Describe the record", "lever": "implicit_reference", "reason": "lever_leak",
        }] if leak else []}

    async def forward(*args, **kwargs):
        await asyncio.sleep(0)
        finished.add("forward")
        return {"decision": True, "evidence": "Derivable"}

    async def backward(gen, context, *, task, attempt, **kwargs):
        assert finished == {"review", "forward"}
        attempt.judge = Judge(decision=True, evidence="Done", check_results={"finish": True}, request_satisfied=True)

    noop = AsyncMock(return_value={"finish": False})
    monkeypatch.setattr(review_stage, "review", review)
    monkeypatch.setattr(execute_stage, "judge_forward", forward)
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_noop", noop)
    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["accepted"] is not leak
    assert result["quality_only"] is leak
    assert task.construction["judges"]["backward"]["status"] == "judged"
    noop.assert_awaited_once()


def test_staged_provider_failure_keeps_classification_with_an_independent_defect(monkeypatch):
    import litellm

    task = Task(spec=_design(), reference=Attempt())
    gen = SimpleNamespace(review_agent=SimpleNamespace(name="Review"),
                          forward_judge_agent=SimpleNamespace(name="Forward"),
                          backward_judge_agent=SimpleNamespace(name="Backward"))
    error = litellm.APIConnectionError("provider unavailable", "deepseek", "m")
    monkeypatch.setattr(review_stage, "review", AsyncMock(side_effect=error))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": False, "evidence": "Private id"}))
    backward = AsyncMock()
    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["route"] == "propose" and not result["accepted"]
    assert result["failure_kind"] == execute_stage.provider_failure_kind(error)
    assert {item["judge"] for item in result["feedback"]} == {"review", "forward"}
    backward.assert_not_awaited()


def test_propose_binding_only_retry_recovers_after_json_retry_without_reexploring(monkeypatch):
    opening = {"Env": {"reviews": {}}}
    final = {"Env": {"reviews": {"R1": {"id": "R1", "review_version": 1, "status": "issued", "note": "ok"}}}}
    context = QueryGenContext(config=None, id="test_binding_retry", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state=opening,
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    valid = _bound_proposal()
    valid["evidence"]["finish"]["binding"]["assertions"][0]["fields"] = ["status"]
    valid["evidence"]["finish"]["binding"]["assertions"][0]["expected"] = [{"status": "issued"}]
    valid["evidence"]["finish"]["binding"]["mutations"] = [{
        "env": "Env", "collection": "reviews", "fields": [], "create": True, "delete": False,
        "reason": "Create the requested review record",
    }]
    pinned = deepcopy(valid)
    pinned["evidence"]["finish"]["binding"]["mutations"] = []

    reference = Attempt(
        final_state=final, termination_reason="assistant_final",
        trajectory=[{"role": "assistant", "tools": [{"name": "Env_mark", "arguments": {"status": "issued", "note": "ok"}}]}],
    )
    monkeypatch.setattr(execute_stage, "execute_calls", Mock(return_value=(reference, "")))

    # Attempt 1: malformed JSON; attempt 2: valid JSON missing required creation permission.
    # Attempt 3 fixes only the binding, preserving the captured reference.
    replies = iter([
        [{"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]},
         {"role": "assistant", "content": "<proposal>{bad json</proposal>"}],
        [{"role": "assistant", "content": f"<proposal>{json.dumps(pinned)}</proposal>"}],
        [{"role": "assistant", "content": f"<proposal>{json.dumps(valid)}</proposal>"}],
    ])
    prompts_seen = []
    reset_notes_seen = []

    async def loop(gen, context, agent, prompt, *, sub_id, reset_note="", **_kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        prompts_seen.append(gen.context_manager.get_prompt(context.id, sub_id))
        reset_notes_seen.append(reset_note)
        return next(replies), {}, "assistant_final", {}

    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    gen = SimpleNamespace(
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24),
        context_manager=GenContextManager(),
    )
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose(gen, context, task, sub_id="proposal"))
    assert result["evidence"] == valid["evidence"]
    assert len(prompts_seen) == 3
    assert "Format/binding fix only" in reset_notes_seen[1]
    assert "Format/binding fix only" in reset_notes_seen[2]
    assert "mutations" in prompts_seen[2]


def test_backward_records_renders_authoritative_opening_and_executed_changes_with_cap():
    opening = {"Env": {
        "orders": {"o1": {"id": "o1", "status": "open", "amount": 100},
                   "o2": {"id": "o2", "status": "open", "amount": 50},
                   "removed": {"id": "removed", "status": "draft"}},
        "policies": {"p1": {"rule": "Any current authorized version is valid"}},
    }}
    final = {"Env": {
        "orders": {"o1": {"id": "o1", "status": "approved", "amount": 100, "approved_by": "CFO"},
                   "o2": {"id": "o2", "status": "open", "amount": 50},
                   "o3": {"id": "o3", "status": "draft", "amount": 75}},
        "policies": opening["Env"]["policies"],
    }}
    rendered = execute_stage._render_backward_records(opening, final, max_chars=2000)
    assert "# Authoritative Opening State (initial_state)" in rendered
    assert "# Executed Changed Records (opening and final)" in rendered
    assert '"approved_by":"CFO"' in rendered and '"o3"' in rendered
    assert '"o2"' in rendered and '"policies"' in rendered # Not selected by a binding
    assert '"removed":{"opening":{"id":"removed","status":"draft"},"final":"<absent>"}' in rendered
    assert '"opening":"<absent>"' in rendered
    capped = execute_stage._render_backward_records(opening, final, max_chars=40)
    assert "...[truncated " in capped and "omitted facts are unverified" in capped
    assert len(capped) < 40 + 250


def test_review_corrects_missing_material_ledger_without_repairing_valid_candidate(review_verifier):
    gen, context, task = review_verifier
    incomplete = _review()
    incomplete["clauses"][0]["mandatory_fields"] = {}
    with pytest.raises(ModelOutputValidationError, match="material-field ledger"):
        parse_review(deepcopy(incomplete), task.spec, task.query, task.construction["evidence"])
    frozen = deepcopy((task.spec, task.construction, task.reference))
    gen._run_agent.side_effect = [
        SimpleNamespace(final_output=f"<review>{json.dumps(packet)}</review>")
        for packet in (incomplete, _review())
    ]
    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))
    assert result["accepted"] and result["feedback"] == []
    assert gen._run_agent.await_count == 2
    assert (task.spec, task.construction, task.reference) == frozen


def test_review_keeps_event_only_process_evidence_without_artificial_stored_fields():
    evidence = _bound_proposal()["evidence"]
    assertion = evidence["finish"]["binding"]["assertions"][0]
    assertion.update(trajectory=True, fields=["subject", "source_revision", "observed_before_action"],
                     expected=[{"subject": "Alice", "source_revision": 2, "observed_before_action": True}])
    packet = _review(request="Read Alice's current authorization before acting.")
    packet["clauses"][0]["evidence_modes"] = ["event"]
    clause = packet["clauses"][0]
    clause.update(assertions={"finish": {"done": assertion["fields"]}}, mandatory_fields={},
                  why="Alice's authoritative revision 2 observation precedes her first action in executed events")
    assert parse_review(packet, _design(), "Read Alice's current authorization before acting.", evidence)["accepted"]


def test_review_reports_required_unobservable_prose_as_unsupported_contract_not_a_waiver():
    request = "Record that Alice's internal foam was crushed."
    evidence = _bound_proposal()["evidence"]
    evidence["finish"]["task_description"] = request
    packet = _review("design", "Required condition is available only in unauthoritative free prose", request=request)
    clause = packet["clauses"][0]
    clause.update(mandatory_fields={"Env.records.note": []},
                  why="Name and status do not establish the required crushed-foam condition on Alice's artifact",
                  coverage="unsupported", problem="No independent structured condition or authoritative public template")
    result = parse_review(packet, _design(), request, evidence)
    assert not result["accepted"]
    assert all(item["owner"] == "design" and item["reason"] == "unsupported_contract" for item in result["feedback"])
    assert "Env.records.note" in result["feedback"][-1]["problem"]


def test_new_proposal_requires_explicit_mutations_even_for_read_only_bindings():
    packet = _bound_proposal()
    del packet["evidence"]["finish"]["binding"]["mutations"]
    with pytest.raises(ModelOutputValidationError, match="mutations"):
        parse_proposal(packet, design=_design(), tool_names={"Env_mark"}, max_steps=3, require_bindings=True)
    packet["evidence"]["finish"]["binding"]["mutations"] = []
    assert parse_proposal(packet, design=_design(), tool_names={"Env_mark"}, max_steps=3,
                          require_bindings=True)["evidence"]["finish"]["binding"]["mutations"] == []


@pytest.mark.parametrize("request_satisfied", [True, False])
def test_backward_constructs_binding_blind_authoritative_prompt_and_parses_independent_verdict(request_satisfied):
    opening = {"Env": {
        "records": {"alice": {"name": "Alice", "done": False, "case_number": "PUBLIC-CASE"}},
        "policy": {"p1": {"rule": "Any authorized current version, not only a direct predecessor"}},
    }}
    final = deepcopy(opening)
    final["Env"]["records"]["alice"].update(done=True,
        case_number="PUBLIC-CASE" if request_satisfied else "WRONG-CASE")
    request = "Mark Alice done and preserve her case number."
    evidence = _bound_proposal()["evidence"]
    evidence["finish"]["basis"] = "PRIVATE_BINDING_NORMATIVE_RESTRICTION"
    binding = evidence["finish"]["binding"]
    binding["assertions"][0].update(scope="PRIVATE_DIRECT_PREDECESSOR_PIN",
                                  expected=[{"name": "PRIVATE_FROZEN_EXPECTED_ROW", "done": True}])
    binding["allowed_variation"] = "PRIVATE_REFERENCE_PREFERRED_PATH"
    task = Task(query=request, spec=_design(), construction={
        "evidence": evidence, "reference_reply": "PRIVATE_REFERENCE_REPLY",
        "tool_calls": [{"id": "PRIVATE_REFERENCE_CALL", "tool": "Env_preferred", "arguments": {}}],
    })
    attempt = Attempt(final_state=final, state_diff=execute_stage.render_state_diff(opening, final),
        trajectory=[{"call_id": 0, "name": "Env_mark", "arguments": {"name": "Alice"},
                     "result": {"name": "Alice", "done": True}, "ok": True}])
    context = SimpleNamespace(id="blind-judge", current_time="2026-11-24T10:00:00Z", turns=[],
                              current_turn=SimpleNamespace(init_state=opening), assistant_tools=[])
    response = {"decision": True, "evidence": "Alice is done; preservation checked independently",
                "check_results": {"finish": True}, "request_satisfied": request_satisfied,
                "request_gap": {"quote": "preserve her case number", "problem": "Case number was changed"},
                "reasoning_content": ""}
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        context_manager=GenContextManager(),
        config=SimpleNamespace(output_max_retries=0, max_interaction_steps=1, max_sdk_turns=1,
                               max_tool_result_chars=1000, max_evidence_item_chars=1000),
        _active_envs=lambda _context: [], tool_manager=SimpleNamespace(),
        _bind_tools=lambda agent, tools, call_tool: agent,
        logger=SimpleNamespace(reset_run=Mock(), flush_run=Mock(), logger=logging.getLogger("blind-judge")),
        _run_agent=AsyncMock(return_value=SimpleNamespace(final_output="verdict")),
        log=AsyncMock(return_value=response), _handle_agent_output=Mock(return_value=(None, "assistant_final")),
    )
    try:
        asyncio.run(execute_stage.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt))
        prompt = gen._run_agent.await_args.kwargs["input"]
        assert request in prompt and '"case_number":"PUBLIC-CASE"' in prompt
        assert opening["Env"]["policy"]["p1"]["rule"] in prompt
        assert '"name": "Env_mark"' in prompt and '"name": "Alice"' in prompt
        assert "# Authoritative Opening State" in prompt and "# Executed Changed Records" in prompt
        assert "PRIVATE_" not in prompt and '"binding"' not in prompt and '"expected"' not in prompt
        assert '"mistake"' not in prompt and "# Materialized Phase Boundary" not in prompt
        assert attempt.judge.decision is True and attempt.judge.check_results == {"finish": True}
        assert attempt.judge.request_satisfied is request_satisfied
        assert attempt.judge.request_gap == ({} if request_satisfied else response["request_gap"])
    finally:
        gen.context_manager.close_session(context.id)


def test_loads_lenient_closes_deep_eof_stack_and_validate_check_results_names_typo():
    from src.utils.parser import loads_lenient
    from src.gen.task_contract import validate_check_results

    # 4-level unclosed object at EOF (Propose <proposal> truncation pattern) closes cleanly.
    deep = '{"a": {"b": {"c": {"d": "ok"'
    assert loads_lenient(deep) == {"a": {"b": {"c": {"d": "ok"}}}}
    # Unclosed string at EOF is NOT silently fabricated.
    with pytest.raises(json.JSONDecodeError):
        loads_lenient('{"a": "unterminated')

    # Missing 4th `}` after `$from` object inside a tool_calls array before `]`, `,"id"`, or `,{...}`:
    before_bracket = '{"tool_calls":[{"id":"c1","tool":"t","arguments":{"s":{"$from":{"call":"p","path":["s"]}}}],"reply":"ok"}'
    before_str = '{"tool_calls":[{"id":"c1","tool":"t","arguments":{"s":{"$from":{"call":"p","path":["s"]}}},"c2"],"reply":"ok"}'
    before_obj = '{"tool_calls":[{"id":"c1","tool":"t","arguments":{"s":{"$from":{"call":"p","path":["s"]}}},{"id":"c2"}],"reply":"ok"}'
    assert loads_lenient(before_bracket)["tool_calls"][0]["id"] == "c1"
    assert loads_lenient(before_str)["tool_calls"][1] == "c2"
    assert loads_lenient(before_obj)["tool_calls"][1] == {"id": "c2"}
    # Truly broken JSON outside an array-object boundary still fails.
    with pytest.raises(json.JSONDecodeError):
        loads_lenient('{"a":{"b":1,"c"}')

    # Check ID typo reports exact missing and unexpected keys for fresh-session retry.
    spec = _design()
    with pytest.raises(ModelOutputValidationError) as exc:
        validate_check_results({"finsh": True}, spec, True)
    assert "missing=['finish']" in str(exc.value) and "unexpected=['finsh']" in str(exc.value)


def test_construct_task_contains_gateway_content_rejection_to_candidate(monkeypatch):
    import litellm
    from src.gen.query_gen import design as design_stage
    from src.gen.query_gen import propose as propose_stage

    context = QueryGenContext(config=None, id="content-reject", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00",
        phases=[Phase(id="phase", event=Event(description="Start"))],
        state={"Env": {"items": {"Alice": "pending"}}},
    )])
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=0),
        logger=SimpleNamespace(logger=logging.getLogger("query-gen-test")),
        design_agent=SimpleNamespace(name="DesignAgent"),
        propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    monkeypatch.setattr(design_stage, "design", AsyncMock(return_value=_design()))
    monkeypatch.setattr(
        propose_stage, "propose",
        AsyncMock(side_effect=litellm.APIError(
            403, '{"code":"4003","result":"unauthorized_access_rejected: "}',
            model="m", llm_provider="deepseek",
        )),
    )
    assert asyncio.run(QueryGen.construct_task(gen, context)) is None
    turn = context.current_turn
    assert len(turn.tasks) == 1
    assert turn.tasks[0].validity_status == "unverified"
    assert "gateway content policy" in turn.tasks[0].validity_evidence


def test_binding_only_proposal_checks_permissions_without_reexecuting_its_reference(monkeypatch):
    import src.gen.grade_gen.bindings as bindings

    packet = _bound_proposal()
    packet["evidence"]["finish"]["binding"]["mutations"][0]["collection"] = "items"
    opening = {"Env": {"items": {"Alice": {"name": "Alice", "done": False}}}}
    context = QueryGenContext(config=None, id="binding-reuse", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state=opening,
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    reference = Attempt(
        trajectory=[{"role": "user", "content": packet["task"]["request"]},
                    {"role": "assistant", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
                    {"role": "tool", "tools": [{"name": "Env_mark", "result": "done"}]},
                    {"role": "assistant", "content": packet["task"]["reference_reply"]}],
        final_state={"Env": {"items": {"Alice": {"name": "Alice", "done": True}}}},
        termination_reason="assistant_final", judge=Judge(decision=True, request_satisfied=True),
    )
    task = Task(query=packet["task"]["request"], spec=_design(), reference=reference, construction={
        "tool_calls": deepcopy(packet["tool_calls"]), "reference_reply": packet["task"]["reference_reply"],
        "contract_repair": {"parent": 0},
    })
    frozen = asdict(reference)
    trajectory = [{"role": "assistant", "content": json.dumps({"evidence": packet["evidence"]})}]
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, "assistant_final", {})))
    execute = Mock(side_effect=AssertionError("A binding repair must reuse the judged execution"))
    monkeypatch.setattr(execute_stage, "execute_calls", execute)
    choices = Mock(return_value=[])
    monkeypatch.setattr(bindings, "unpermitted_reference_changes", choices)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="Propose"), config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24))

    result = asyncio.run(propose_stage.propose.__wrapped__(gen, context, task, sub_id="binding", binding_only=True))
    assert task.reference is reference and asdict(reference) == frozen
    choices.assert_called_once_with(result["evidence"], opening, reference.final_state)
    execute.assert_not_called()


def test_review_rejects_retired_top_level_waiver_schema():
    packet = _review()
    packet["waivers"] = []
    with pytest.raises(AssertionError, match="exactly checks, levers, clauses and quality"):
        parse_review(packet, _design(), "Mark Alice done.", _bound_proposal()["evidence"])


def test_required_source_note_gap_blocks_without_disposition_bookkeeping():
    evidence = _bound_proposal()["evidence"]
    packet = _review()
    packet["clauses"][0]["mandatory_fields"]["Env.records.note"] = []
    result = parse_review(packet, _design(), "Mark Alice done.", evidence)
    assert not result["accepted"]
    assert result["feedback"][0]["owner"] == "propose"


@pytest.mark.parametrize("representation", ["mismatch", "equality"])
def test_generated_identity_review_accepts_relationships_not_missing_joins(representation):
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn

    evidence = _bound_proposal()["evidence"]
    binding = evidence["finish"]["binding"]
    binding["mutations"][0]["fields"].append(["source_id"])
    binding["assertions"].append({
        "id": "source_link", "op": "rows_equal", "scope": "Alice's completion references the current source",
        "fields": ["linked"], "expected": [] if representation == "mismatch" else [{"linked": True}],
        "sources": [{"kind": "request", "quote": "Mark Alice done"}],
    })
    packet = _review()
    clause = packet["clauses"][0]
    clause["mandatory_fields"]["Env.records.source_id"] = ["finish", "source_link", "linked"]
    assert parse_review(deepcopy(packet), _design(), "Mark Alice done.", evidence)["accepted"]
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [row for row in table(final_state, "records", env="Env").values() if row["name"] == "Alice"]
    if assertion_id == "done":
        return rows
    source_id = final_state["Env"]["sources"]["current"]["id"]
    facts = [{"linked": bool(row.get("source_id")) and row.get("source_id") == source_id} for row in rows]
'''
    observer += ("    return [row for row in facts if not row['linked']]\n" if representation == "mismatch"
                 else "    return facts\n")
    grader = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(_design(), evidence), observer))
    for identity in ("minted-A", "minted-Z"):
        opening = {"Env": {"records": {"a": {"name": "Alice", "done": False}},
                           "sources": {"current": {"id": identity}}}}
        final = deepcopy(opening)
        final["Env"]["records"]["a"].update(done=True, source_id=identity)
        assert grader.evaluate([], opening, final).success
        final["Env"]["records"]["a"]["source_id"] = "unrelated"
        assert not grader.evaluate([], opening, final).success
        del final["Env"]["records"]["a"]["source_id"]
        assert not grader.evaluate([], opening, final).success
    clause["mandatory_fields"]["Env.records.source_id"] = []
    result = parse_review(packet, _design(), "Mark Alice done.", evidence)
    assert not result["accepted"] and "source_id" in result["feedback"][0]["problem"]


def test_review_vocabulary_preserves_citations_and_nonblocking_caller_values():
    from src.gen.grade_gen.bindings import reference_choices, resolved_binding_sources

    evidence = _bound_proposal()["evidence"]
    binding = evidence["finish"]["binding"]
    binding["assertions"].extend([
        {"id": "preserve", "op": "unchanged", "scope": "The current source",
         "env": "Env", "path": ["sources"], "shape": "collection", "where": {},
         "ignore_fields": ["updated_at"], "sources": []},
        {"id": "no_wrong_subject", "op": "rows_equal", "scope": "Bob completions",
         "fields": ["name", "done"], "expected": [], "sources": [], "trajectory": True},
    ])
    opening = {"Env": {"records": {"a": {"name": "Alice", "done": False, "note": ""}},
                       "sources": {"s": {"text": "Authoritative source", "updated_at": "yesterday"}}}}
    final = deepcopy(opening)
    final["Env"]["records"]["a"].update(done=True, note="Caller replacement")
    trajectory = [{"call_id": 0, "name": "Env_mark", "arguments": {"note": "Caller replacement"},
                   "result": {}, "ok": True}]
    facts = resolved_binding_sources(evidence, opening)
    supplement = review_stage._render_citation_inventory(evidence, facts)
    assert supplement == '- finish / preserve: fields=["text"]'
    choices = reference_choices(opening, final, trajectory)
    assert choices == {"choices": [{"record": "a", "field": "Env.records.note", "value": "Caller replacement"}],
                       "omitted": 0}
    ctx = review_stage.ReviewContext(id="review", query="Mark Alice done.", spec=_design(), evidence=evidence,
                                    executed_calls=[], history="", tools="", source_facts=facts,
                                    caller_choices=choices)
    prompt = review_stage.get_review_agent_instructions(SimpleNamespace(context=ctx), None)
    assert prompt.count(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))) == 1
    assert json.dumps(choices, ensure_ascii=False, separators=(",", ":")) in prompt


def test_unsupported_clause_keeps_missing_material_content_with_design_owner():
    evidence = _bound_proposal()["evidence"]
    packet = _review()
    packet["clauses"][0]["mandatory_fields"]["Env.records.note"] = []
    packet["clauses"][0].update(coverage="unsupported", problem="Required authorization is not publicly observable")
    result = parse_review(packet, _design(), "Mark Alice done.", evidence)
    assert not result["accepted"]
    assert all(item["owner"] == "design" and item["reason"] == "unsupported_contract"
               for item in result["feedback"])


def test_required_literal_gap_retains_independent_check_and_clause_findings():
    evidence = _bound_proposal()["evidence"]
    packet = _review("propose", "The completion status must not be arbitrary")
    packet["clauses"][0]["mandatory_fields"]["Env.records.done"] = []
    result = parse_review(packet, _design(), "Mark Alice done.", evidence)
    assert not result["accepted"]
    assert len(result["feedback"]) == 2
    check, clause = result["feedback"]
    assert check["owner"] == clause["owner"] == "propose"
    assert "The completion status must not be arbitrary" in check["problem"]
    assert "Mandatory field Env.records.done" in clause["problem"]


def test_review_caller_metadata_does_not_invent_public_obligations(review_verifier):
    gen, context, task = review_verifier
    context.current_turn.init_state = {"Env": {"records": {"a": {"name": "Alice", "done": False, "note": ""}}}}
    task.reference.final_state = {"Env": {"records": {"a": {"name": "Alice", "done": True, "note": "incidental"}}}}
    task.reference.trajectory = [{"call_id": 0, "name": "Env_mark", "arguments": {"note": "incidental"},
                                  "result": {}, "ok": True}]
    frozen = deepcopy(task.construction)
    gen._run_agent.return_value = SimpleNamespace(final_output=f"<review>{json.dumps(_review())}</review>")
    result = asyncio.run(review_stage.review(gen, context, task, sub_id="review"))
    assert result["accepted"] and gen._run_agent.await_count == 1
    assert task.construction == frozen


def test_construct_consumes_failed_permission_capture_without_reexecuting_plan(monkeypatch):
    import src.gen.grade_gen.bindings as bindings

    packet = _bound_proposal()
    context = QueryGenContext(config=None, id="failed-plan-handoff", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state={"Env": {"records": {}}},
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    failed = Attempt(termination_reason="plan_error", final_state={"Env": {"records": {}}},
                     trajectory=[{"role": "user", "content": packet["task"]["request"]}])
    error = "mark (Env_mark) failed: unknown target Alice"
    execute = Mock(return_value=(failed, error))
    monkeypatch.setattr(execute_stage, "execute_calls", execute)
    monkeypatch.setattr(execute_stage, "execute_plan", Mock(side_effect=AssertionError("Already captured this plan")))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(side_effect=AssertionError("Failed plans are not judged")))
    choices = Mock(side_effect=AssertionError("Failed execution has no permission audit"))
    monkeypatch.setattr(bindings, "unpermitted_reference_changes", choices)
    rejection = {"rejection": {"reason": "unsupported_transition", "evidence": "No public completion route"}}
    outputs = [
        [{"role": "assistant", "tools": [{"name": "Env_mark", "arguments": {}}]},
         {"role": "assistant", "content": json.dumps(packet)}],
        [{"role": "assistant", "content": json.dumps(rejection)}],
    ]
    loop = AsyncMock(side_effect=[(steps, {}, "assistant_final", {}) for steps in outputs])
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=0, max_plan_calls=3, max_propose_steps=24),
        context_manager=GenContextManager(), propose_agent=SimpleNamespace(name="ProposeAgent"),
        logger=SimpleNamespace(logger=logging.getLogger("failed-plan-handoff")), _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    assert asyncio.run(QueryGen.construct_task(gen, context, spec=_design())) is None
    first = context.current_turn.tasks[0]
    assert first.reference is failed
    assert first.construction["execution"] == {"termination_reason": "plan_error", "error": error}
    assert error in first.validity_evidence
    execute.assert_called_once()
    choices.assert_not_called()


def test_binding_repair_reuses_parent_forward_backward_and_noop_when_non_evidence_unchanged(monkeypatch):
    """binding_only contract repair skips redundant Forward/Backward/Noop LLM calls when only evidence changed."""
    from src.gen.query_gen.query import Judge

    packet = _bound_proposal()
    spec = _design()
    ref = Attempt(
        termination_reason="assistant_final",
        trajectory=[{"role": "user", "content": packet["task"]["request"]}],
        final_state={"Env": {"records": {"Alice": {"done": True}}}},
        judge=Judge(decision=True, evidence="ok", check_results={"finish": True}, request_satisfied=True),
    )
    parent = Task(
        candidate_index=0, query=packet["task"]["request"], spec=spec, reference=deepcopy(ref),
        covered=["phase"], construction={
            "design_origin": 0, "tool_calls": deepcopy(packet["tool_calls"]),
            "reference_reply": packet["task"]["reference_reply"],
            "evidence": deepcopy(packet["evidence"]),
            "judges": {
                "forward": {"decision": True, "evidence": "derivable"},
                "backward": {"status": "judged", "decision": True, "evidence": "ok",
                             "check_results": {"finish": True}, "request_satisfied": True, "request_gap": {}},
            },
            "noop_check_results": {"finish": False},
            "noop_evidence": "noop unchanged",
        },
    )
    candidate = Task(
        candidate_index=1, query=packet["task"]["request"], spec=deepcopy(spec), reference=deepcopy(ref),
        covered=["phase"], construction={
            "design_origin": 0, "tool_calls": deepcopy(packet["tool_calls"]),
            "reference_reply": packet["task"]["reference_reply"],
            "evidence": deepcopy(packet["evidence"]),
            "contract_repair": {"parent": 0, "round": 1, "feedback": []},
        },
    )
    context = QueryGenContext(config=None, id="reuse-judges", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state={"Env": {"records": {"Alice": {"done": False}}}},
        phases=[Phase(id="phase", event=Event(description="Start"))],
    )])
    context.current_turn = Turn(tasks=[parent, candidate], best_task=parent, init_state={"Env": {"records": {"Alice": {"done": False}}}})
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="Review"),
        forward_judge_agent=SimpleNamespace(name="Forward"),
        backward_judge_agent=SimpleNamespace(name="Backward"),
        logger=SimpleNamespace(logger=logging.getLogger("reuse-judges")),
    )
    monkeypatch.setattr(review_stage, "review", AsyncMock(return_value={"accepted": True, "feedback": [], "items": {}}))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(side_effect=AssertionError("Forward must not re-run")))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(side_effect=AssertionError("Backward must not re-run")))
    monkeypatch.setattr(execute_stage, "judge_noop", AsyncMock(side_effect=AssertionError("Noop must not re-run")))
    result = asyncio.run(execute_stage.judge_candidate(gen, context, candidate))
    assert result["accepted"] is True
    assert candidate.construction["noop_check_results"] == {"finish": False}
    assert candidate.construction["judges"]["forward"]["decision"] is True
    assert candidate.construction["judges"]["backward"]["request_satisfied"] is True


def test_binding_repair_earns_one_in_place_review_retry_and_accepts_quality_only(monkeypatch):
    """A propose-owned binding defect during contract_repair earns one cheap in-place retry; quality_only accepts immediately."""
    from src.gen.query_gen import run as run_stage

    packet = _bound_proposal()
    spec = _design()
    task = Task(
        candidate_index=0, query="Mark Alice done", spec=spec,
        reference=Attempt(termination_reason="assistant_final", final_state={"Env": {"records": {"Alice": {"done": True}}}}),
        covered=["phase"], grade_status="failed", grade_trustworthy=False,
        construction={
            "design_origin": 0, "original_request": "Mark Alice done",
            "tool_calls": deepcopy(packet["tool_calls"]), "reference_reply": "Done.",
            "evidence": {"finish": {"task_description": "Mark Alice done"}},
            "grade_feedback": {"feedback": [{"owner": "query_gen", "kind": "contract_defect", "problem": "Missing field"}]},
        },
    )
    turn = Turn(tasks=[task], best_task=task)
    context = SimpleNamespace(current_turn=turn, turns=[])
    gen = SimpleNamespace(
        config=SimpleNamespace(max_repairs=1),
        propose_agent=SimpleNamespace(name="Propose"),
        logger=SimpleNamespace(logger=logging.getLogger("rebind-retry")),
    )
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    ev1 = deepcopy(packet["evidence"])
    ev2 = deepcopy(packet["evidence"])
    ev2["finish"]["binding"]["allowed_variation"] = "Retry fixed adjacent field."
    propose_calls = AsyncMock(side_effect=[{"evidence": ev1}, {"evidence": ev2}])
    judge_calls = AsyncMock(side_effect=[
        {"accepted": False, "quality_only": False, "route": "propose", "reason": "defect",
         "feedback": [{"judge": "review", "owner": "propose", "check_id": "finish", "evidence": "Missed adjacent field"}]},
        {"accepted": False, "quality_only": True, "route": "propose", "reason": "defect",
         "feedback": [{"judge": "review", "owner": "propose", "check_id": "task", "reason": "lever_leak", "evidence": "Frozen request leak"}]},
    ])

    async def qualify(_context, candidate, *, reuse_contrast=False):
        candidate.grade_trustworthy = True

    gen._qualify_grade = AsyncMock(side_effect=qualify)
    monkeypatch.setattr(propose_stage, "propose", propose_calls)
    monkeypatch.setattr(execute_stage, "judge_candidate", judge_calls)
    monkeypatch.setattr(run_stage.evidence, "inherit_repair_bank", AsyncMock())
    monkeypatch.setattr(run_stage.evolve, "repaired_witness", lambda *_args: True)

    repaired = asyncio.run(QueryGen._repair_grade_contract(gen, context, task))
    assert propose_calls.await_count == 2
    assert judge_calls.await_count == 2
    assert gen._qualify_grade.await_count == 1
    assert repaired is not task and repaired.grade_trustworthy is True
    assert "Binding-Only Contract Repair" in review_stage.get_review_agent_instructions(
        SimpleNamespace(context=review_stage.ReviewContext(
            id="x", query="q", spec=spec, evidence=ev2, executed_calls=[], history="", tools="", binding_repair=True,
        )),
        None,
    )


def test_query_gen_config_validates_and_caps_max_advance_steps():
    from src.gen.query_gen import run as run_stage

    cfg = run_stage.QueryGenConfig()
    assert cfg.max_advance_steps == 16
    assert cfg.max_propose_steps == 24
    with pytest.raises(ValueError, match="max_advance_steps"):
        run_stage.QueryGenConfig(max_advance_steps=0)
    with pytest.raises(ValueError, match="max_propose_steps"):
        run_stage.QueryGenConfig(max_propose_steps=0)


def test_repair_grade_contract_runs_cheap_label_adjudication_after_binding_repair(monkeypatch):
    """A post-rebind label_dispute still receives its dedicated label_only adjudication round."""
    from src.gen.query_gen import execute as execute_stage, propose as propose_stage, run as run_stage

    packet = _bound_proposal()
    spec = _design()
    ref = Attempt(
        trajectory=[{"role": "assistant", "content": "Done.", "tools": []}],
        final_state={"Env": {"records": {"Alice": {"done": True}}}},
        state_diff="Alice done",
        termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True,
                    evidence="ok", termination_reason="assistant_final"),
    )
    task = Task(
        query=packet["task"]["request"], candidate_index=0, covered=["p1"], spec=spec,
        reference=ref,
        construction={
            "tool_calls": packet["tool_calls"], "reference_reply": packet["task"]["reference_reply"],
            "evidence": deepcopy(packet["evidence"]),
            "noop_check_results": {"finish": False}, "noop_evidence": "untouched",
            "grade_feedback": {"accepted": False, "feedback": [
                {"kind": "contract_defect", "owner": "query_gen", "check_id": "finish", "problem": "Scope narrow"},
            ]},
        },
        validity_status="valid", grade_trustworthy=False,
    )
    turn = SimpleNamespace(tasks=[task], best_task=task, init_state={"Env": {"records": {"Alice": {"done": False}}}})
    context = SimpleNamespace(id="c", turns=[turn], current_turn=turn)
    gen = SimpleNamespace(
        config=SimpleNamespace(max_repairs=1),
        propose_agent=SimpleNamespace(name="Propose"),
        logger=SimpleNamespace(logger=logging.getLogger("rebind-then-label")),
    )
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    rebound_ev = deepcopy(packet["evidence"])
    rebound_ev["finish"]["binding"]["allowed_variation"] = "Expanded scope."
    propose_calls = AsyncMock(return_value={"evidence": rebound_ev})
    judge_calls = AsyncMock(return_value={"accepted": True, "quality_only": False, "route": "ok", "feedback": []})
    qualify_modes = []

    async def qualify(_context, candidate, *, reuse_contrast=False):
        qualify_modes.append(reuse_contrast)
        if any(item["kind"] == "contract_defect" for item in candidate.construction["contract_repair"]["feedback"]):
            candidate.grade_trustworthy = False
            candidate.construction["grade_feedback"] = {"accepted": False, "feedback": [
                {"kind": "label_dispute", "owner": "query_gen", "trial_id": "audit_1", "check_ids": ["finish"]},
            ]}
        else:
            candidate.grade_trustworthy = True

    gen._qualify_grade = AsyncMock(side_effect=qualify)
    monkeypatch.setattr(propose_stage, "propose", propose_calls)
    monkeypatch.setattr(execute_stage, "judge_candidate", judge_calls)
    monkeypatch.setattr(run_stage.evidence, "inherit_repair_bank", AsyncMock())
    monkeypatch.setattr(run_stage.evolve, "repaired_witness", lambda *_args: True)

    final_task = asyncio.run(QueryGen._repair_grade_contract(gen, context, task))
    assert propose_calls.await_count == 1
    assert qualify_modes == [True, True]
    assert final_task.grade_trustworthy is True


def test_repair_feedback_preserves_captured_facts_without_reusing_postwrite_state_as_opening():
    calls = [
        ("Env_read", {"name": "Alice"}, False, '{"id":"A","done":false}'),
        ("Env_mark", {"name": "Alice"}, True, '{"id":"A","done":true}'),
        ("Env_read", {"name": "Alice"}, False, '{"id":"A","done":true}'),
    ]
    trajectory = []
    for name, arguments, changed, result in calls:
        trajectory.extend([
            {"role": "assistant", "tools": [{"name": name, "arguments": arguments, "state_changed": changed}]},
            {"role": "tool", "tools": [{"name": name, "result": result}]},
        ])
    task = Task(query="Mark Alice done.", spec=_design(), reference=Attempt(
        trajectory=trajectory, final_state={"Env": {"done": True}}))
    frozen = deepcopy(task)
    feedback = propose_stage.proposal_feedback(task, "The binding names the wrong record")
    facts = json.loads(feedback.split("# Captured reference facts\n", 1)[1])
    assert [fact["scope"] for fact in facts["facts"]] == ["opening_read", "captured_execution", "captured_execution"]
    assert facts["facts"][0]["arguments"] == {"name": "Alice"}
    assert facts["facts"][0]["result"] == calls[0][3]
    assert task == frozen
    task.reference.trajectory[1]["tools"][0]["result"] = '{"id":"B","done":false}'
    assert propose_stage._repair_facts(task)["capture_sha256"] != facts["capture_sha256"]


def test_repair_facts_omit_oversized_results_instead_of_fabricating_truncated_evidence():
    task = Task(reference=Attempt(trajectory=[
        {"call_id": 0, "name": "Env_large", "arguments": {}, "result": "x" * 1000, "state_changed": False},
        {"call_id": 2, "name": "Env_small", "arguments": {}, "result": "exact", "state_changed": False},
    ]))
    facts = propose_stage._repair_facts(task, max_chars=220)
    assert facts["omitted"] == [{"event_index": 0, "call_id": 0, "name": "Env_large"}]
    assert [(fact["name"], fact["result"], fact["scope"]) for fact in facts["facts"]] == [
        ("Env_small", "exact", "opening_read")]


@pytest.mark.parametrize("authored,expected", [
    ("Mark Alice done.", "Mark Alice done.\n\nPublic input:\n  Use 54 miles, not 687.\n"),
    ("  Use 54 miles, not 687.\n", "  Use 54 miles, not 687.\n"),
    ("Message:\n  Use 54 miles, not 687.\nKeep the history.",
     "Message:\n  Use 54 miles, not 687.\nKeep the history."),
    ("Mark Alice done.\n\nPublic input:\n  Use 54 miles, not 687.\n",
     "Mark Alice done.\n\nPublic input:\n  Use 54 miles, not 687.\n"),
    ("The caller mentioned 54 miles; mark Alice done.",
     "The caller mentioned 54 miles; mark Alice done.\n\nPublic input:\n  Use 54 miles, not 687.\n"),
    ("Use 54 miles, not 687.", "Use 54 miles, not 687.\n\nPublic input:\n  Use 54 miles, not 687.\n"),
])
def test_public_input_preserves_exact_message_without_duplicating_an_inline_copy(authored, expected):
    literal = "  Use 54 miles, not 687.\n"
    assert propose_stage._with_public_input(authored, literal) == expected
    assert propose_stage._with_public_input(expected, literal) == expected
    assert propose_stage._with_public_input(authored, "") == authored


@pytest.mark.parametrize("placement", ["omitted", "appendix", "inline"])
def test_propose_preserves_literal_public_input_before_citation_validation_and_reference_handoff(monkeypatch, placement):
    literal = "  The signed correction names Alice, not Alicia.\nKeep the supplied identity exactly.\t\n"
    appendix = "\n\nPublic input:\n" + literal
    context = QueryGenContext(config=None, id="literal-public-input", scenarios=[Scenario(
        narrative="Private planning context is not an additional user instruction",
        start_time="2026-01-01T00:00:00",
        state={"Env": {"records": {"a": {"name": "Alice", "done": False}}}},
        phases=[Phase(id="phase", event=Event(description="The caller supplied a correction", public_input=literal))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    opening = deepcopy(context.current_turn.init_state)
    packet = _bound_proposal()
    expected = packet["task"]["request"] + appendix
    if placement == "appendix":
        packet["task"]["request"] = expected
    elif placement == "inline":
        expected = "Message:\n" + literal + "\n" + packet["task"]["request"]
        packet["task"]["request"] = expected
    # This public citation exists only in the host-supplied appendix, never private Design prose.
    packet["evidence"]["finish"]["binding"]["assertions"][0]["sources"].append({
        "kind": "request", "quote": "The signed correction names Alice, not Alicia.",
    })
    trajectory = [{"role": "assistant", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
                  {"role": "assistant", "content": json.dumps(packet)}]
    loop = AsyncMock(return_value=(trajectory, {}, "assistant_final", {}))
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    handed_off = []

    def permissions(gen, context, proposal, sub_id, task):
        handed_off.append(proposal["task"]["request"])
        assert proposal["task"]["request"] == expected
        assert task.construction["original_request"] == expected
        return Attempt(termination_reason="assistant_final", final_state=deepcopy(opening))

    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", permissions)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="ProposeAgent"),
                          config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24))
    task = Task(spec=_design())
    result = asyncio.run(propose_stage.propose.__wrapped__(gen, context, task, sub_id="proposal"))
    assert result["task"]["request"] == expected
    assert result["task"]["request"].count(literal) == 1
    assert task.construction["original_request"] == expected and handed_off == [expected]
    prompt = loop.await_args.args[3]
    assert "# Literal public input for the next request (not persisted world state)\n" + literal in prompt
    assert context.current_turn.init_state == opening


def test_construct_keeps_exact_public_input_through_format_retry_and_task_acceptance(monkeypatch):
    literal = "  Use Alice's signed correction, not Alicia's draft.\n"
    appendix = "\n\nPublic input:\n" + literal
    context = QueryGenContext(config=None, id="public-input-retry", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00",
        state={"Env": {"records": {"a": {"name": "Alice", "done": False}}}},
        phases=[Phase(id="phase", event=Event(description="A user message arrived", public_input=literal))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    packet = _bound_proposal()
    expected = packet["task"]["request"] + appendix
    packet["evidence"]["finish"]["binding"]["assertions"][0]["sources"].append({
        "kind": "request", "quote": "Use Alice's signed correction, not Alicia's draft.",
    })
    malformed = {**deepcopy(packet), "extra": "format defect"}
    corrected = deepcopy(packet)
    corrected["task"]["request"] = expected
    responses = iter([
        [{"role": "assistant", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
         {"role": "assistant", "content": json.dumps(malformed)}],
        [{"role": "assistant", "content": json.dumps(corrected)}],
    ])
    prompts = []

    async def loop(gen, context, agent, prompt, *, sub_id, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        prompts.append(kwargs["reset_note"])
        return next(responses), {}, "assistant_final", {}

    def permissions(gen, context, proposal, sub_id, task):
        assert proposal["task"]["request"] == task.construction["original_request"] == expected
        return Attempt(termination_reason="assistant_final", final_state={
            "Env": {"records": {"a": {"name": "Alice", "done": True}}}})

    async def judge(gen, context, task):
        assert task.query == task.construction["original_request"] == expected
        assert task.query.count(appendix) == 1
        return {"accepted": True}

    monkeypatch.setattr(propose_stage, "propose", propose_stage.propose.__wrapped__)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", loop)
    monkeypatch.setattr(propose_stage, "_validate_reference_permissions", permissions)
    monkeypatch.setattr(execute_stage, "execute_plan", Mock(side_effect=AssertionError("Reference is already captured")))
    monkeypatch.setattr(execute_stage, "crashed_call", lambda _task: "")
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *_args: [])
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    gen = SimpleNamespace(config=SimpleNamespace(max_designs=1, max_repairs=0, max_plan_calls=3, max_propose_steps=24),
                          context_manager=GenContextManager(), propose_agent=SimpleNamespace(name="ProposeAgent"),
                          logger=SimpleNamespace(logger=logging.getLogger("public-input-retry")))
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    task = asyncio.run(QueryGen.construct_task(gen, context, spec=_design()))
    assert task is context.current_turn.best_task and task.validity_status == "valid"
    assert task.query == task.construction["original_request"] == expected
    assert len(prompts) == 2 and "Format/binding fix only" in prompts[1]
    assert len(context.current_turn.tasks) == 1


@pytest.mark.parametrize("source_contains_reply", [False, True])
@pytest.mark.parametrize("fixed_child", [False, True])
def test_immutable_reply_failure_stops_without_erasing_input_or_discarding_a_parent(
        monkeypatch, source_contains_reply, fixed_child):
    reply_duty = "Tell me the issued reference."
    public_input = reply_duty if source_contains_reply else "Mark Alice done."
    context = QueryGenContext(config=None, id="immutable-reply", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state={"Env": {"records": {}}},
        phases=[Phase(id="phase", event=Event(description="New input", public_input=public_input))],
    )])
    turn = context.start_turn()
    parent = Task(spec=_design(), query="An already accepted parent.")
    if fixed_child:
        turn.tasks.append(parent)
        turn.best_task = parent
    gen = SimpleNamespace(config=SimpleNamespace(max_designs=2, max_repairs=0),
        logger=SimpleNamespace(logger=logging.getLogger("immutable-reply")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=Mock())
    gen._reject = lambda *args: QueryGen._reject(gen, *args)
    monkeypatch.setattr(design_stage, "design", AsyncMock(side_effect=lambda *args, **kwargs: _design()))
    proposal = _proposal()
    proposal["task"]["request"] = "Mark Alice done.\n" + reply_duty
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=proposal))
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *args: Attempt(termination_reason="assistant_final"))
    monkeypatch.setattr(execute_stage, "crashed_call", lambda *args: "")
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *args: [])

    async def judge(gen, context, task):
        task.construction["judges"] = {"review": {"items": {"clauses": [
            {"sentence": 1, "evidence_modes": ["state"]},
            {"sentence": 2, "evidence_modes": ["reply"]},
        ]}}}
        return {"accepted": False, "route": "design", "reason": "defect", "feedback": [{
            "owner": "design", "reason": "unsupported_contract", "evidence": reply_duty,
        }]}

    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    result = asyncio.run(QueryGen.construct_task(gen, context, spec=_design() if fixed_child else None))
    assert result is None and context.current_scenario.pending_phases[0].event.public_input == public_input
    attempts = [task for task in turn.tasks if task is not parent]
    assert len(attempts) == (1 if source_contains_reply or fixed_child else 2)
    assert all(task.validity_status == "defect" and reply_duty in task.validity_evidence for task in attempts)
    if fixed_child:
        assert turn.best_task is parent
        gen._discard_turn.assert_not_called()
    else:
        expected_reason = "unsupported_public_input" if source_contains_reply else "construction_budget_exhausted"
        assert gen._discard_turn.call_args.args[2] == expected_reason
