"""S3/Q4 literal transport and lifecycle boundaries, using offline production paths."""
from copy import deepcopy
from dataclasses import asdict
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import propose, design, execute
from src.gen.query_gen.query import Event, Phase, Scenario, Task, Attempt, load_event
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.lifecycle import LifecycleRuntime
from src.gen.scen_gen import ScenGen
from src.utils.decorator import ModelOutputValidationError
from src.utils.hashing import sha256_json
from test_query_gen_construction import _bound_proposal, _design
from test_lifecycle_events import _generator, _scenario, _state, _committed_scenario, FakeToolManager
from test_scengen_plan_merge import _config, _phase
from test_scengen_scenario import seed_gen
from test_pending_qualification import contract, query

LITERAL = "  Mark Alice done.\r\n\t"


def _input(event, value=LITERAL):
    # Attribute assignment also lets red tests reach the old production transport path.
    event.public_input = value
    return event


def _proposal_context(value=LITERAL):
    context = QueryGenContext(config=None, id="public-input", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state={"Env": {}},
        phases=[Phase(id="phase", envs=["Env"], event=_input(Event(description="Incoming request"), value))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="ProposeAgent"),
                          config=SimpleNamespace(max_plan_calls=3), context_manager=GenContextManager())
    return gen, context, Task(spec=_design(), covered=["phase"])


def _transport(monkeypatch, packet, *, explore=True):
    async def loop(gen, context, agent, prompt, **kwargs):
        value = packet(gen, context, kwargs) if callable(packet) else packet
        steps = [{"role": "assistant", "content": "", "tools": [{"name": "Env_mark"}]}] if explore else []
        steps.append({"role": "assistant", "content": value if isinstance(value, str) else json.dumps(value)})
        return steps, {}, "assistant_final", {}
    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    monkeypatch.setattr(propose, "_require_disposed_choices", lambda *args, **kwargs: kwargs.get("reference"))


@pytest.mark.parametrize("goals", [False, True])
def test_plan_accepts_literal_without_stripping_or_losing_metadata(tmp_path, goals):
    gen = object.__new__(ScenGen)
    gen.config = _config(tmp_path, goals=goals)
    gen.tool_manager = SimpleNamespace(servers=["A", "B", "Old"])
    raw = {**_phase(goals=goals), "public_input": LITERAL}
    before = deepcopy(raw)
    phase = gen._load_phases(SimpleNamespace(planning_envs=["A", "B", "Old"]), [raw])[0]
    assert phase.event.public_input == LITERAL and raw == before
    assert phase.goal_kind == raw.get("goal_kind")
    assert phase.goal_dependencies == raw.get("goal_dependencies", {})
    assert load_event(asdict(phase.event)).public_input == LITERAL


@pytest.mark.parametrize("authored_request", ["", "Mark Alice done.", LITERAL, "Context.\n" + LITERAL])
async def test_real_propose_preserves_literal_after_parser(monkeypatch, authored_request):
    request = authored_request
    gen, context, task = _proposal_context()
    packet = _bound_proposal()
    packet["task"]["request"] = request
    _transport(monkeypatch, packet)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="raw")
    expected = (request if LITERAL in request else request + "\n\nPublic input:\n" + LITERAL) if request.strip() else LITERAL
    assert result["task"]["request"] == expected
    assert LITERAL in propose.render_context(gen, context)


@pytest.mark.parametrize("phase_input", [LITERAL, ""])
async def test_binding_only_exact_raw_request_survives_parser(monkeypatch, phase_input):
    gen, context, task = _proposal_context(phase_input)
    packet = _bound_proposal()
    packet["task"]["request"] = task.query = LITERAL
    task.reference = Attempt(termination_reason="assistant_final")
    task.construction.update(contract_repair={"parent": 0}, reference_reply=packet["task"]["reference_reply"],
                             tool_calls=packet["tool_calls"], evidence=packet["evidence"])
    _transport(monkeypatch, lambda g, c, k: '<proposal_patch>' + json.dumps({
        "base_sha256": sha256_json(c._propose_base_payloads[k["sub_id"]]),
        "set_evidence": packet["evidence"],
    }) + '</proposal_patch>', explore=False)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="binding")
    assert result["task"]["request"] == LITERAL


@pytest.mark.parametrize("phase_input", ["Mark Alice done.", ""])
async def test_binding_only_rejects_raw_whitespace_drift_before_parser(monkeypatch, phase_input):
    gen, context, task = _proposal_context(phase_input)
    packet = _bound_proposal()
    task.query = packet["task"]["request"]
    task.reference = Attempt(termination_reason="assistant_final")
    task.construction.update(contract_repair={"parent": 0}, reference_reply=packet["task"]["reference_reply"],
                             tool_calls=packet["tool_calls"], evidence=packet["evidence"])
    packet["task"]["request"] = " " + task.query
    _transport(monkeypatch, packet, explore=False)
    with pytest.raises(ModelOutputValidationError, match="request"):
        await propose.propose.__wrapped__(gen, context, task, sub_id="drift")


async def test_input_boundary_seeds_new_env_without_authoring_old_world():
    gen = _generator([])
    scenario = _scenario({"Apps": deepcopy(_state()["Apps"])})
    phase = scenario.phases[1]
    _input(phase.event)
    context = QueryGenContext(config=None, id="boundary", scenarios=[scenario])
    context.start_turn()
    gen._advance_world = AsyncMock(side_effect=AssertionError("input must not author old state"))
    gen.seed_environments = AsyncMock(return_value=({"Mail": deepcopy(_state()["Mail"])}, {"manifest": []}))
    state, record = await gen._advance_after(context, phase, scenario.state, 0)
    expected = gen.lifecycle_runtime.advance_clocks(scenario.state, record.effective_at)
    assert state["Apps"] == expected["Apps"]
    assert record.calls == [] and record.advance_manifest == []
    assert record.envs == ["Apps"] and record.seeded_envs == ["Mail"]
    assert record.seeded_state_sha256 == {"Mail": sha256_json(state["Mail"])}
    gen._advance_world.assert_not_awaited()
    assert gen.seed_environments.await_args.args[2] is phase


def test_replay_rejects_author_calls_even_when_saved_state_matches():
    gen = object.__new__(QueryGen)
    gen.tool_manager = FakeToolManager()
    gen.lifecycle_runtime = LifecycleRuntime(gen.tool_manager)
    gen.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(gen.lifecycle_runtime)
    _input(scenario.phases[1].event)
    with pytest.raises(ValueError, match="[Pp]ublic input|public_input"):
        gen._validate_checkpoint_replay(scenario)


def test_replay_requires_opening_literal_in_committed_selected_request():
    gen = object.__new__(QueryGen)
    gen.tool_manager = FakeToolManager()
    gen.lifecycle_runtime = LifecycleRuntime(gen.tool_manager)
    gen.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(gen.lifecycle_runtime)
    _input(scenario.phases[0].event)
    with pytest.raises(ValueError, match="[Pp]ublic input|public_input"):
        gen._validate_checkpoint_replay(scenario)


@pytest.mark.parametrize("value", [None, 3, False, [], {}, " ", "\r\n\t"])
def test_invalid_public_input_rejected_by_event_and_plan(tmp_path, value):
    with pytest.raises(ValueError, match="public_input"):
        Event(public_input=value)
    gen = object.__new__(ScenGen)
    gen.config = _config(tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["A", "B", "Old"])
    with pytest.raises(AssertionError, match="public_input"):
        gen._load_phases(SimpleNamespace(planning_envs=["A", "B", "Old"]), [{**_phase(), "public_input": value}])


def test_legacy_event_defaults_do_not_mutate_raw_checkpoint():
    raw = {"description": "Incoming", "scheduled_at": "2026-01-01T00:00:00", "situation": "Undone"}
    before = deepcopy(raw)
    event = load_event(raw)
    assert event.public_input == "" and raw == before
    assert Event(public_input="").public_input == ""
    with pytest.raises(ValueError, match="must contain"):
        load_event({"description": "Missing old required fields"})


@pytest.mark.parametrize("covered", [[], ["absent"], ["phase", "next"]])
async def test_input_task_identity_never_falls_back_to_pending(monkeypatch, covered):
    gen, context, task = _proposal_context()
    task.covered = covered
    loop = AsyncMock(side_effect=AssertionError("invalid covered phase must fail before transport"))
    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    with pytest.raises(ValueError, match="covered"):
        await propose.propose.__wrapped__(gen, context, task, sub_id="wrong-phase")
    loop.assert_not_awaited()


async def test_committed_phase_repair_uses_covered_not_pending_input(monkeypatch):
    gen, context, task = _proposal_context()
    context.current_scenario.phases[0].status = "done"
    context.current_scenario.phases.append(Phase(id="next", event=Event(public_input="Do not deliver this phase yet.")))
    packet = _bound_proposal()
    packet["task"]["request"] = task.query = LITERAL
    task.reference = Attempt(termination_reason="assistant_final")
    task.construction.update(contract_repair={"parent": 0}, reference_reply=packet["task"]["reference_reply"],
                             tool_calls=packet["tool_calls"], evidence=packet["evidence"])
    _transport(monkeypatch, packet, explore=False)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="covered")
    assert result["task"]["request"] == LITERAL
    rendered = propose.render_context(gen, context, task)
    assert LITERAL in rendered and "Do not deliver this phase yet." not in rendered


async def test_format_patch_reattaches_literal_and_uses_composed_base_digest(monkeypatch):
    gen, context, task = _proposal_context()
    seen = []

    def response(g, c, kwargs):
        sub_id = kwargs["sub_id"]
        g.context_manager.remember_prompt_contract(c.id, sub_id, "transport contract")
        if not seen:
            seen.append("first")
            # A parseable packet with invalid evidence establishes a host-held patch base.
            invalid = deepcopy(_bound_proposal())
            invalid["evidence"] = {}
            return invalid
        base = c._propose_base_payloads[sub_id]
        assert LITERAL in base["task"]["request"]
        seen.append(deepcopy(base))
        return '<proposal_patch>' + json.dumps({"base_sha256": sha256_json(base),
            "set_task": {"request": "Mark Alice done."}, "set_evidence": _bound_proposal()["evidence"]}) + '</proposal_patch>'

    _transport(monkeypatch, response)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="patch")
    assert result["task"]["request"] == "Mark Alice done.\n\nPublic input:\n" + LITERAL
    assert len(seen) == 2 and task.construction["_binding_retries_used"] == 1
    assert propose._with_public_input(result["task"]["request"], LITERAL) == result["task"]["request"]
    with pytest.raises(ModelOutputValidationError, match="base_sha256"):
        propose.apply_proposal_patch(seen[-1], {"base_sha256": "stale", "set_task": {"request": LITERAL}})


async def test_opening_seed_and_design_share_unprocessed_literal(seed_gen):
    _, context, _ = _proposal_context()
    context.current_scenario.state = {}
    context.current_turn = None
    phase = context.phases[0]
    phase.event.scheduled_at = context.current_scenario.start_time
    captured = []

    async def stage(agent, **kwargs):
        captured.append(kwargs["build_prompt"]())
        return {"seed": {"Env": {"current_time": "old", "rows": {}}}, "manifest": []}

    seed_gen._run_stage = stage
    seed_gen.tool_manager.advance_state = lambda _env, state, at: {**state, "current_time": at}
    await seed_gen.seed(context)
    assert LITERAL in captured[0] and "do not perform its requested work" in captured[0]
    assert context.init_state["Env"]["current_time"] == phase.event.scheduled_at
    context.start_turn()
    gen = SimpleNamespace(_active_envs=lambda c: ["Env"], config=SimpleNamespace(max_plan_calls=3))
    fields = design._context_fields(gen, context, "None")
    from src.gen.query_gen.prompts import DESIGN_CONTEXT_USER_PROMPT
    assert fields["public_input"] == LITERAL
    assert LITERAL in DESIGN_CONTEXT_USER_PROMPT.format(**fields)


@pytest.mark.parametrize("old_envs,new_envs,clock_only", [(["Apps"], [], False), (["Apps"], [], True),
    (["Apps"], ["Mail"], False), ([], ["Mail"], False)])
async def test_boundary_matrix_uses_clocks_and_new_seed_only(old_envs, new_envs, clock_only):
    gen = _generator([])
    source = {env: deepcopy(_state()[env]) for env in old_envs}
    if source:
        source["Apps"]["current_time"] = "2027-03-15T09:00:00-04:00" # Solver ran past planned entry.
    before = deepcopy(source)
    phase = Phase(id="input", envs=old_envs + new_envs, event=Event(
        description="Incoming work", scheduled_at="2027-03-12T09:00:00-04:00", public_input=LITERAL))
    gen._clock_only = lambda _env: clock_only
    gen._advance_world = AsyncMock(side_effect=AssertionError("unexpected author"))
    seed_calls = []

    async def seed(context, envs, target, at, existing_state, sub_id):
        seed_calls.append((envs, target, at, deepcopy(existing_state)))
        return {env: deepcopy(_state(at)[env]) for env in envs}, {"manifest": []}

    gen.seed_environments = seed
    state, record = await gen._advance_after(SimpleNamespace(), phase, source, 0)
    assert source == before
    assert record.calls == [] and record.advance_manifest == []
    assert record.effective_at == (source["Apps"]["current_time"] if source else phase.event.scheduled_at)
    expected = gen.lifecycle_runtime.advance_clocks(source, record.effective_at)
    assert {env: state[env] for env in old_envs} == expected
    assert bool(seed_calls) == bool(new_envs)
    if new_envs:
        assert seed_calls == [(new_envs, phase, record.effective_at, expected)]
        assert state["Mail"]["current_time"] == record.effective_at
    gen._advance_world.assert_not_awaited()


async def test_boundary_preserves_time_hook_effects_without_extra_authoring():
    from src.tools.tool_manager import ToolManager
    gen = _generator([])
    source = {"Apps": deepcopy(_state()["Apps"])}
    before = deepcopy(source)

    def expiry(state, at):
        state["current_time"] = at
        state["applications"]["APP-1"]["status"] = "expired"
        return state

    gen.tool_manager._servers["Apps"]["module"].advance = expiry
    gen.tool_manager.advance_state = ToolManager.advance_state.__get__(gen.tool_manager)
    phase = Phase(id="input", envs=["Apps"], event=Event(description="Incoming work",
        scheduled_at="2027-03-12T09:00:00-04:00", public_input=LITERAL))
    gen._advance_world = AsyncMock(side_effect=AssertionError("unexpected author"))
    state, record = await gen._advance_after(SimpleNamespace(), phase, source, 0)
    assert state["Apps"]["applications"]["APP-1"]["status"] == "expired"
    assert record.calls == [] and source == before
    gen._advance_world.assert_not_awaited()


async def test_boundary_seed_cannot_overlay_existing_env():
    gen = _generator([])
    source = {"Apps": deepcopy(_state()["Apps"])}
    phase = Phase(id="input", envs=["Apps", "Mail"], event=Event(description="Incoming work",
        scheduled_at="2027-03-12T09:00:00-04:00", public_input=LITERAL))
    gen.seed_environments = AsyncMock(return_value=(_state(), {}))
    with pytest.raises(ValueError, match="exactly the new environments"):
        await gen._advance_after(SimpleNamespace(), phase, source, 0)


def test_multiphase_literal_roundtrip_and_real_task_text_bytes(tmp_path):
    from src.gen.query_gen.query import load_scenario
    from src.data.task_bundle import _save_phase
    from src.utils.query_sample import _load_phase
    gen = object.__new__(QueryGen)
    gen.tool_manager = FakeToolManager()
    gen.lifecycle_runtime = LifecycleRuntime(gen.tool_manager)
    gen.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(gen.lifecycle_runtime)
    _input(scenario.phases[0].event)
    _input(scenario.phases[1].event, "Second request.\r\n")
    turn = scenario.turns[0]
    turn.best_task.query = LITERAL
    turn.advance.calls = []
    turn.next_state["Apps"] = gen.lifecycle_runtime.advance_clocks(turn.final_state, turn.advance.effective_at)["Apps"]
    raw = asdict(scenario)
    loaded = load_scenario(deepcopy(raw))
    gen._validate_checkpoint_replay(loaded)
    assert asdict(loaded) == raw
    _save_phase(tmp_path, asdict(turn), task_id="literal", previous=None)
    assert (tmp_path / "task.md").read_bytes() == LITERAL.encode("utf-8")
    assert _load_phase(tmp_path)["best_task"]["query"] == LITERAL
    loaded.turns[0].best_task.query = LITERAL.strip()
    with pytest.raises(ValueError, match="public input"):
        gen._validate_checkpoint_replay(loaded)


async def test_variants_inherit_literal_without_weakening_permissions(query, tmp_path):
    from test_pr6_timeout_and_contrastive_family import seed_context
    from src.gen.query_gen.run import _plan_of
    ctx = seed_context(query.config)
    _input(ctx.phases[0].event, LITERAL)
    before = asdict(ctx.phases[0])
    seen = []

    async def reject_incompatible(*, context):
        seen.append(context)
        assert context.phases[0].event.public_input == LITERAL
        context.current_scenario.block_pending("fixture: incompatible request remains unsupported")
        return context

    query.gen = reject_incompatible
    result = await query.gen_contrastive_family(ctx, forbidden_env="HR", family_folder=tmp_path)
    assert len(seen) == 3 and result["valid_tasks"] == 0
    assert asdict(ctx.phases[0]) == before
    for item in seen:
        mode = item.family["expected_action_mode"]
        assert item.phases[0].envs == ["HR"]
        assert item.phases[0].goal_kind == ("create_build" if mode == "mutate" else None)
        assert item.phases[0].goal_dependencies == ({"HR": "request"} if mode == "mutate" else {})
    rebuilt = _plan_of({"persona": ctx.persona, "scenarios": [asdict(ctx.current_scenario)]})
    assert rebuilt["phases"][0]["public_input"] == LITERAL


async def test_legacy_pending_phase_hash_fails_closed_without_resigning(contract, query, tmp_path, caplog):
    from src.gen.query_gen import evidence as pending
    from src.gen.query_gen.query import AdvanceRecord, Judge, Turn
    ctx, task, _ = contract
    scenario = ctx.current_scenario
    opening = deepcopy(scenario.state)
    current_time = scenario.start_time
    prior_time = "2026-10-09T08:00:00Z"
    prior_task = Task(query="Previously committed request.\r\n", covered=["prior"], validity_status="valid",
        spec=deepcopy(task.spec), reference=Attempt(termination_reason="assistant_final", final_state=deepcopy(opening),
            trajectory=[{"role": "assistant", "content": "Previously completed."}],
            judge=Judge(decision=True, request_satisfied=True)),
        construction={"historical_receipt": {"opaque_digest": "must-not-be-re-signed"}})
    prior_turn = Turn(start_time=prior_time, end_time=current_time, init_state=deepcopy(opening),
        final_state=deepcopy(opening), next_state=deepcopy(opening), tasks=[prior_task], best_task=prior_task,
        advance=AdvanceRecord(target_phase_id="opening", effective_at=current_time, envs=["Env"]))
    scenario.phases.insert(0, Phase(id="prior", envs=["Env"], status="done",
        event=Event(description="Previous event", scheduled_at=prior_time)))
    scenario.start_time = prior_time
    scenario.turns.append(prior_turn)
    query.tool_manager.advance_state = lambda _env, state, at: deepcopy(state)
    query.tool_manager.authoring_policy = lambda _env: {}
    query.tool_manager.validate_authoring = lambda *args: None
    query.lifecycle_runtime = LifecycleRuntime(query.tool_manager)
    committed_before = asdict(prior_turn)
    saved = pending.snapshot(query, ctx, task, "contract_accepted")
    raw_phase = asdict(scenario.pending_phases[0])
    del raw_phase["event"]["public_input"]
    # Construct the pre-feature fixture, not a runtime migration of an old receipt.
    saved["metadata"]["phase_sha256"] = sha256_json(raw_phase)
    saved["sha256"] = sha256_json(saved["metadata"])
    before = deepcopy(saved)
    with pytest.raises(ValueError, match="provenance changed"):
        pending.restore(query, ctx, {k: v for k, v in saved.items() if k != "turn"}, saved["turn"])
    assert saved == before
    query._save_qualification(ctx, task, "contract_accepted")
    path = tmp_path / "lifecycle.json"
    raw = json.loads(path.read_text())
    for phase in raw["scenarios"][0]["phases"]:
        del phase["event"]["public_input"]
    raw["qualification_checkpoint"] = {k: v for k, v in saved.items() if k != "turn"}
    path.write_text(json.dumps(raw))

    async def fresh(context):
        assert context.current_turn is None and context.qualification_checkpoint is None
        context.current_scenario.block_pending("fixture regeneration")

    query.construct.side_effect = fresh
    result = await query.gen(ckpt_path=tmp_path)
    assert not result.error and "Ignoring stale qualification checkpoint" in caplog.text
    query.construct.assert_awaited_once()
    assert asdict(result.turns[0]) == committed_before
    assert result.current_scenario.state == opening
    assert (tmp_path / "phase_0" / "task.md").read_bytes() == prior_task.query.encode("utf-8")
    assert saved == before


def test_new_pending_literal_hash_roundtrips_and_detects_changed_phase(contract, query):
    from src.gen.query_gen import evidence as pending
    ctx, task, _ = contract
    _input(ctx.phases[0].event)
    task.query += "\n\nPublic input:\n" + LITERAL
    snapshot = pending.snapshot(query, ctx, task, "contract_accepted")
    metadata = {k: v for k, v in snapshot.items() if k != "turn"}
    pending.restore(query, ctx, metadata, snapshot["turn"])
    assert ctx.current_turn.best_task.query.endswith(LITERAL)
    ctx.phases[0].event.public_input += "Changed"
    with pytest.raises(ValueError, match="provenance changed"):
        pending.restore(query, ctx, metadata, snapshot["turn"])


@pytest.mark.parametrize("child", [False, True])
async def test_real_construction_review_rewrite_and_child_acceptance_retain_literal(monkeypatch, child):
    from src.gen.query_gen import review
    from src.gen.query_gen.query import Judge
    from src.gen.query_gen.value_grounding import frozen_value_targets
    from test_task_evolution import _construct_gen
    _, context, parent = _proposal_context()
    parent.query = LITERAL
    parent.construction.update(evidence=deepcopy(_bound_proposal()["evidence"]))
    context.current_turn.tasks.append(parent)
    context.current_turn.best_task = parent
    gen = _construct_gen(context)
    gen.context_manager = GenContextManager()
    gen.config.max_plan_calls = 3
    gen.config.max_evidence_item_chars = 1000
    gen.review_agent = SimpleNamespace(name="ReviewAgent")
    gen.backward_judge_agent = SimpleNamespace(name="BackwardJudgeAgent")
    gen.forward_judge_agent = SimpleNamespace(name="ForwardJudgeAgent")
    gen._active_envs = lambda c: ["Env"]
    gen.tool_manager = SimpleNamespace(filter_tools=lambda *a, **kw: [])
    authored, reviewed = [], []

    def packet(*args):
        value = _bound_proposal()
        # Both the initial and Review-rewritten proposal omit the actual raw literal.
        value["task"]["request"] = "" if not authored else "Mark Alice done."
        authored.append(deepcopy(value))
        return value

    _transport(monkeypatch, packet)
    monkeypatch.setattr(propose, "propose", propose.propose.__wrapped__)
    monkeypatch.setattr(design, "design", AsyncMock(return_value=_design()))
    monkeypatch.setattr(propose, "_require_disposed_choices", lambda *args, **kwargs: Attempt(
        termination_reason="assistant_final", final_state=deepcopy(context.current_turn.init_state),
        trajectory=[{"role": "assistant", "content": "Alice is done."}]))
    monkeypatch.setattr(execute, "underived_identifiers", lambda *args: [])
    monkeypatch.setattr(review, "review", review.review.__wrapped__)

    async def run_review(agent, *, context, **kwargs):
        reviewed.append(context.query)
        assert LITERAL in context.query
        rows = []
        for i, sentence in enumerate(review.request_sentences(context.query), 1):
            label = sentence == "Public input:"
            rows.append({"sentence": i, "kind": "context" if label else "obligation",
                "assertions": {} if label else {"finish": {"done": ["name", "done"]}},
                "mandatory_fields": {}, "answer_fields": {}, "reply_obligations": [],
                "why": "Context label" if label else "Name and status establish the requested update.",
                "problem": "", "violation": ""})
        return {"review": {"checks": [{"check_id": "finish", "verdict": "propose" if len(reviewed) == 1 else "ok",
            "problem": "Clarify the wrapper without dropping the input." if len(reviewed) == 1 else ""}],
            "levers": [{"lever": v["lever"], "leak": ""} for v in context.spec.levers],
            "clauses": rows, "query_writing": {"decisions": [], "omissions": []},
            "value_grounding": [{**target, "classification": "unique_derivation", "sources": [0],
                "alternatives": [], "reason": "Named public request fixes the selected outcome."}
                for target in frozen_value_targets(context.evidence, context.preserved_check_ids)]}}

    gen._run_stage = run_review
    monkeypatch.setattr(execute, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "Public"}))
    async def backward(g, c, *, attempt, **kwargs):
        attempt.judge = Judge(decision=True, check_results={"finish": True}, request_satisfied=True)
    monkeypatch.setattr(execute, "judge_backward", backward)
    monkeypatch.setattr(execute, "judge_noop", AsyncMock(return_value={"finish": False}))
    accepted = await gen.construct_task(context, **({"spec": _design(),
        "preserved_evidence": deepcopy(parent.construction["evidence"])} if child else {}))
    assert accepted is context.current_turn.best_task and accepted.validity_status == "valid"
    assert len(authored) == len(reviewed) == 2
    assert accepted.query == "Mark Alice done.\n\nPublic input:\n" + LITERAL
    assert parent.query == LITERAL
    if child:
        assert accepted.construction["evolution"]["role"] == "child"
        assert accepted.construction["evidence"] == parent.construction["evidence"]


def test_noinput_legacy_lookup_is_unchanged_but_other_phase_input_is_strict():
    from src.gen.query_gen.query import phase_public_input
    gen, context, task = _proposal_context("")
    task.covered = ["legacy-unmatched"]
    assert phase_public_input(context.current_scenario, task) == ""
    assert "Incoming request" in propose.render_context(gen, context, task)
    context.current_scenario.phases.append(Phase(id="future", event=Event(public_input="Future-only input")))
    with pytest.raises(ValueError, match="covered"):
        phase_public_input(context.current_scenario, task)


@pytest.mark.parametrize("delivers", [True, False])
async def test_literal_reference_executes_and_enforces_real_typed_delivery(monkeypatch, delivers):
    from test_answer_delivery import INITIAL, FINAL, REQUEST, SPEC, TABLE, TOOLS, CALLS, raw_evidence
    literal = "  " + REQUEST + "\r\n\t"
    gen, context, task = _proposal_context(literal)
    context.current_scenario.phases[0].envs = ["SyntheticDesk"]
    context.current_turn.init_state = deepcopy(INITIAL)
    context.assistant_tools = [{"function": {"name": name}} for name in TOOLS]
    task.spec = deepcopy(SPEC)
    gen.config.max_repeated_results = 3
    gen._active_envs = lambda c: ["SyntheticDesk"]
    executed = []

    class Desk(FakeToolManager):
        def validate_config(self, env, state):
            assert env == "SyntheticDesk" and "orders" in state
            return "Successfully validated"

        def resolve_server(self, name):
            if name not in TOOLS:
                raise KeyError(name)
            return "SyntheticDesk"

        def call_tool(self, client_id, name, args):
            executed.append(name)
            if name == "syntheticdesk_correct_order":
                self.clients[client_id]["orders"][args["order_reference"]]["household_reference"] = args["household_reference"]
                return json.dumps({"ok": True})
            return json.dumps(CALLS[1][2])

    gen.tool_manager = Desk()
    packet = {"task": {"request": "", "reference_reply": TABLE if delivers else "Done."},
        "tool_calls": [{"id": f"c{i}", "tool": name, "arguments": args} for i, (name, args, _) in enumerate(CALLS)],
        "evidence": raw_evidence()}
    async def loop(*args, **kwargs):
        return [{"role": "assistant", "tools": [{"name": CALLS[1][0]}]},
                {"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}
    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    if not delivers:
        with pytest.raises(ModelOutputValidationError, match="answer facts"):
            await propose.propose.__wrapped__(gen, context, task, sub_id="typed")
    else:
        result = await propose.propose.__wrapped__(gen, context, task, sub_id="typed")
        assert result["task"]["request"] == literal
        assert task.reference.trajectory[0]["content"] == literal
        assert task.reference.final_state == FINAL
        execute.require_reference_delivery(result["evidence"], task.reference.trajectory)
    assert executed == [name for name, _, _ in CALLS] * 2 # Reference and deterministic replay.
    assert context.current_turn.init_state == INITIAL


@pytest.mark.parametrize("drift", [False, True])
async def test_real_grade_contract_repair_preserves_raw_parent_and_reference(monkeypatch, drift):
    original_gen, context, task = _proposal_context()
    gen = object.__new__(QueryGen)
    gen.__dict__.update(vars(original_gen))
    gen.config.max_repairs = 1
    import logging
    gen.logger = SimpleNamespace(logger=logging.getLogger("literal-binding"))
    packet = _bound_proposal()
    task.query = packet["task"]["request"] = LITERAL
    task.validity_status = "valid"
    task.reference = Attempt(termination_reason="assistant_final", final_state=deepcopy(context.current_turn.init_state),
        trajectory=[{"role": "user", "content": LITERAL}, {"role": "assistant", "content": "Alice is done."}])
    task.construction.update(tool_calls=deepcopy(packet["tool_calls"]), reference_reply=packet["task"]["reference_reply"],
        evidence=deepcopy(packet["evidence"]), grade_feedback={"feedback": [{"kind": "contract_defect",
            "owner": "query_gen", "problem": "Correct an evidence binding"}]})
    context.current_turn.tasks.append(task)
    context.current_turn.best_task = task
    task.grade_trustworthy = False
    task.grade_status = "failed"
    packet["evidence"]["finish"]["binding"]["allowed_variation"] = "Equivalent lawful update routes."
    if drift:
        packet["task"]["request"] = LITERAL.strip()
    frozen = asdict(task.reference)
    real_choices = propose._require_disposed_choices
    _transport(monkeypatch, packet, explore=False)
    monkeypatch.setattr(propose, "_require_disposed_choices", real_choices)
    monkeypatch.setattr(propose, "propose", propose.propose.__wrapped__)
    judge = AsyncMock(return_value={"accepted": True})
    monkeypatch.setattr(execute, "judge_candidate", judge)
    async def qualify(c, candidate):
        candidate.grade_trustworthy = True
        candidate.grade_status = "successful"
    gen._qualify_grade = qualify
    chosen = await gen._repair_grade_contract(context, task)
    assert task.query == LITERAL and asdict(task.reference) == frozen
    if drift:
        assert chosen is task and context.current_turn.best_task is task
        judge.assert_not_awaited()
    else:
        assert chosen is not task and chosen.query == LITERAL and asdict(chosen.reference) == frozen
        assert chosen.grade_trustworthy is True
        judge.assert_awaited_once()


@pytest.mark.parametrize("supported", [True, False])
async def test_evolution_witness_selection_retains_literal_on_child_or_parent(monkeypatch, supported):
    from src.gen.query_gen import evolve
    from test_task_evolution import _setup, _child, DEPTH, _labels
    gen, context, parent = _setup()
    literal = parent.query + "\r\n\t"
    _input(context.phases[0].event, literal)
    parent.query = literal
    child = _child()
    child.query += "\n\nPublic input:\n" + literal
    monkeypatch.setattr(design, "evolve_design", AsyncMock(return_value=(child.spec, DEPTH)))
    gen.construct_task = AsyncMock(return_value=child)
    # Construction transport/review is tested above; here run the actual W3/W2 selection/fallback.
    monkeypatch.setattr(execute, "execute_calls", lambda *a, **kw: (deepcopy(parent.reference), ""))
    judge, _ = _labels({"refund": True, "notify": not supported})
    monkeypatch.setattr(execute, "judge_backward", judge)
    selected = await evolve.evolve_round(gen, context, parent)
    assert selected is (child if supported else parent)
    assert literal in selected.query and context.current_turn.best_task is selected
    assert child.construction["evolution"]["witness"]["W3"] is True


@pytest.mark.parametrize("parent_input", [LITERAL, ""])
async def test_real_evolve_design_context_uses_parent_covered_phase(parent_input):
    gen, context, parent = _proposal_context(parent_input)
    context.current_scenario.phases[0].status = "done"
    future = "A different future literal.\r\n"
    context.current_scenario.phases.append(Phase(id="next", event=Event(description="Future event", public_input=future)))
    parent.query = parent_input or "Original input-free request."
    parent.reference = Attempt(trajectory=[])
    gen._active_envs = lambda c: ["Env"]
    gen.design_agent = SimpleNamespace(clone=lambda **kwargs: SimpleNamespace(name="EvolveDesign"))
    gen.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *args: None))
    captured = []
    async def stage(agent, **kwargs):
        captured.append(kwargs["build_prompt"]())
        return {"no_change": "No supported extension"}
    gen._run_stage = stage
    assert await design.evolve_design.__wrapped__(gen, context, parent, headroom="3", sub_id="evolve") is None
    assert future not in captured[0]
    assert (parent_input or "None: use public world evidence.") in captured[0]
    assert "# Phase Entry Event\nIncoming request" in captured[0]


async def test_ordinary_noinput_parser_retains_legacy_trim_behavior(monkeypatch):
    gen, context, task = _proposal_context("")
    packet = _bound_proposal()
    packet["task"]["request"] = LITERAL
    _transport(monkeypatch, packet)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="legacy")
    assert result["task"]["request"] == LITERAL.strip()


@pytest.mark.parametrize("interrupt", [False, True])
async def test_input_boundary_seed_failure_keeps_committed_parent_before_exit(interrupt):
    import asyncio
    from src.gen.query_gen.query import Turn
    from test_lifecycle_events import _valid_attempt
    gen = _generator([])
    scenario = _scenario({"Apps": deepcopy(_state()["Apps"])})
    _input(scenario.phases[1].event)
    attempt = _valid_attempt(deepcopy(scenario.state))
    task = Task(query="Previously completed.", covered=["submit"], reference=attempt, validity_status="valid")
    context = QueryGenContext(config=None, id="seed-failed", scenarios=[scenario], current_turn=Turn(
        start_time=scenario.start_time, init_state=deepcopy(scenario.state), best_task=task))
    error = asyncio.CancelledError() if interrupt else ValueError("invalid new baseline")
    gen.seed_environments = AsyncMock(side_effect=error)
    gen._advance_world = AsyncMock(side_effect=AssertionError("must not author"))
    if interrupt:
        with pytest.raises(asyncio.CancelledError):
            await gen._commit_turn(context, 0)
    else:
        await gen._commit_turn(context, 0)
    assert scenario.turns[0].best_task is task and scenario.turns[0].advance is None
    assert scenario.turns[0].next_state == attempt.final_state
    assert [phase.status for phase in scenario.phases] == ["done", "skipped"]
    assert gen.seed_environments.await_count == (1 if interrupt else 2)
    gen._advance_world.assert_not_awaited()
    gen._validate_checkpoint_replay(scenario)


async def test_literal_unicode_and_raw_line_endings_survive_real_propose(monkeypatch):
    literal = "\tMark Alice done.\r\n中文 é é 📨\t "
    gen, context, task = _proposal_context(literal)
    packet = _bound_proposal()
    packet["task"]["request"] = ""
    _transport(monkeypatch, packet)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="unicode")
    assert result["task"]["request"].encode("utf-8") == literal.encode("utf-8")


@pytest.mark.parametrize("literal", [LITERAL, ""])
def test_aligned_design_task_context_matches_pretask_context(literal):
    gen, context, parent = _proposal_context(literal)
    gen._active_envs = lambda c: ["Env"]
    assert design._context_fields(gen, context, "None", task=parent) == design._context_fields(gen, context, "None")
