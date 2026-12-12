"""Seed-only H/S integration: deterministic correctness without contract migration."""
import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from agents.tool_context import ToolContext
from pydantic import BaseModel

import src.gen.scen_gen as scen
from src.gen.scen_gen.prompts import (
    GOAL_PLANNING_RULES, PLAN_AGENT_PROMPT, PLAN_HARD_MODE_ADDENDUM,
    SEED_AGENT_PROMPT, SEED_HARD_MODE_ADDENDUM,
)
from src.tools.world_author import materialize_seed_states
from src.utils.decorator import ModelOutputValidationError


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [False, True])
async def test_seed_hash_calculators_use_exact_sdk_arguments_and_utf8(ensure_ascii):
    json_tool = getattr(scen, "hash_seed_json", None)
    text_tool = getattr(scen, "hash_seed_text", None)
    assert json_tool is not None and text_tool is not None
    value = {"z": "é@example.org", "a": [2, 1]}
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=ensure_ascii)
    arguments = json.dumps({"json_text": json.dumps(value, indent=2), "ensure_ascii": ensure_ascii})
    digest = await json_tool.on_invoke_tool(ToolContext(
        context=None, tool_name=json_tool.name, tool_call_id="json", tool_arguments=arguments), arguments)
    assert digest == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    text = "é@example.org\n"
    arguments = json.dumps({"text": text})
    receipt = await text_tool.on_invoke_tool(ToolContext(
        context=None, tool_name=text_tool.name, tool_call_id="text", tool_arguments=arguments), arguments)
    assert receipt == {"text": text, "encoding": "utf-8", "byte_size": 15,
                       "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    assert receipt["sha256"] != hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def test_seed_agent_registers_only_pure_calculators(monkeypatch):
    generator = object.__new__(scen.ScenGen)
    generator.plan_model = generator.seed_model = "unused-model"
    generator.agent_model_settings = lambda _name: None
    monkeypatch.setattr(scen, "Agent", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(scen, "web_tools", lambda *_args: [])
    generator.load_agents()
    assert [tool.name for tool in getattr(generator.seed_agent, "tools", [])] == [
        "hash_seed_json", "hash_seed_text",
    ]
    assert generator.seed_agent.instructions is scen.get_world_agent_instructions


@pytest.mark.parametrize("pointer", ["/E/rows/1", "/E/rows/-1", "/E/rows/0/value/child"])
def test_manifest_invalid_or_ambiguous_pointer_is_not_absence(pointer):
    state = {"E": {"rows": [{"id": "1", "value": 7}, {"id": "2", "value": 8}]}}
    before = deepcopy(state)
    kept, dropped = scen._seed_manifest([{"claim": "missing", "absent": [pointer]}], state)
    assert kept == []
    assert len(dropped) == 1 and dropped[0]["problems"]
    assert state == before


def test_manifest_keeps_true_absence_and_refreshes_values_without_trusting_prose():
    state = {"E": {"rows": [{"id": "R1", "status": "current"}], "receipts": {}}}
    before = deepcopy(state)
    kept, dropped = scen._seed_manifest([
        {"claim": "unverified private label", "paths": ["/E/rows/R1/status"],
         "resolved": ['stale saved value']},
        {"claim": "no receipt", "absent": ["/E/receipts/new/source_id"]},
        {"claim": "no later row", "absent": ["/E/rows/R2", "/E/rows/5"]},
    ], state)
    assert dropped == []
    assert kept[0]["resolved"] == ['/E/rows/R1/status = "current"']
    assert kept[1]["resolved"] == ["/E/receipts/new/source_id = absent"]
    assert kept[2]["resolved"] == ["/E/rows/R2 = absent", "/E/rows/5 = absent"]
    assert state == before


def test_seed_aggregates_independent_collections_and_domains_atomically():
    states = {
        "Good": {"rows": [{"id": "R1"}], "seq": 0},
        "Collections": {"rows": [{"id": "R1"}, {"id": "R1"}],
                        "other": [{"id": "S1"}, {"id": "S1"}], "seq": 0},
        "Domain": {"rows": [], "seq": 0, "count": 9},
    }
    original = deepcopy(states)
    validated = []

    def validate(env, state):
        validated.append(env)
        if env == "Domain":
            raise ValueError("/count membership-count mismatch: declared 9, observed 0")

    def policy(env):
        collections = {"/rows": {"key": "id", "counter": "/seq"}}
        if env == "Collections":
            collections["/other"] = {"key": "id"}
        return {"collections": collections}

    manager = SimpleNamespace(
        canonicalize_config=lambda _env, state: state,
        advance_state=lambda _env, state, _time: state,
        authoring_policy=policy, validate_state=validate,
    )
    with pytest.raises(ValueError) as caught:
        materialize_seed_states(manager, states, list(states), "2026-08-23T09:00:00Z")
    message = str(caught.value)
    assert "no states loaded" in message
    assert "/Collections/rows [collection/counter validation]" in message
    assert "/Collections/other [collection/counter validation]" in message
    assert "/Domain [invariant check]" in message and "declared 9, observed 0" in message
    assert validated == ["Good", "Domain"]
    assert states == original


def test_seed_schema_diagnostics_are_path_addressed_and_skip_dependent_hooks():
    class State(BaseModel):
        count: int
        revision: int

    calls = []
    manager = SimpleNamespace(
        canonicalize_config=lambda _env, state: State.model_validate(state).model_dump(),
        advance_state=lambda env, state, _time: calls.append(env),
    )
    with pytest.raises(ValueError) as caught:
        materialize_seed_states(manager, {"A/B": {"count": "bad", "revision": "bad"},
                                          "Other": {}}, ["A/B", "Other"], "now")
    message = str(caught.value)
    for path in ("/A~1B/count", "/A~1B/revision", "/Other/count", "/Other/revision"):
        assert path + " [schema validation]" in message
    assert "input_value" not in message
    assert calls == []


@pytest.mark.parametrize("stage", ["schema validation", "invariant check"])
def test_seed_exception_without_structured_details_still_rejects(stage):
    from pydantic import ValidationError

    def reject():
        raise ValidationError.from_exception_data("RejectedSeed", [])

    def canonicalize(_env, state):
        if stage == "schema validation":
            reject()
        return deepcopy(state)

    manager = SimpleNamespace(
        canonicalize_config=canonicalize,
        advance_state=lambda _env, state, _time: state,
        authoring_policy=lambda _env: {"collections": {}},
        validate_state=lambda *_: reject(),
    )
    states = {"Desk": {"value": 1}}
    original = deepcopy(states)
    with pytest.raises(ValueError) as caught:
        materialize_seed_states(manager, states, ["Desk"], "now")
    assert f"/Desk [{stage}]" in str(caught.value)
    assert "no states loaded" in str(caught.value)
    assert states == original


def test_seed_clock_failure_skips_only_its_dependents_without_loading_clients():
    calls = []
    states = {"Clock": {"value": 1}, "Good": {"value": 2}}
    before = deepcopy(states)

    def advance(env, state, _time):
        calls.append((env, "clock"))
        if env == "Clock":
            raise ValueError("invalid phase time")
        return state

    def policy(env):
        calls.append((env, "policy"))
        return {"collections": {}}

    def forbidden(*_args, **_kwargs):
        pytest.fail("Seed validation must not create or load solver clients")

    manager = SimpleNamespace(
        canonicalize_config=lambda _env, state: state,
        advance_state=advance, authoring_policy=policy,
        validate_state=lambda env, _state: calls.append((env, "domain")),
        get_or_create_client=forbidden, load_state=forbidden,
    )
    with pytest.raises(ValueError, match=r"/Clock \[clock advance\]"):
        materialize_seed_states(manager, states, list(states), "invalid")
    assert calls == [("Clock", "clock"), ("Good", "clock"), ("Good", "policy"), ("Good", "domain")]
    assert states == before


def test_seed_reference_and_domain_failures_remain_enforced_together():
    validated = []

    def validate(env, _state):
        validated.append(env)
        raise ValueError("snapshot identity malformed")

    manager = SimpleNamespace(
        canonicalize_config=lambda _env, state: state,
        advance_state=lambda _env, state, _time: state,
        authoring_policy=lambda _env: {"collections": {"/rows": {"key": "id"}}},
        validate_state=validate,
    )
    state = {"Desk": {"rows": [{"id": "Unit-1"}], "owner_id": "Unit-2"},
             "Snapshot": {"rows": []}}
    before = deepcopy(state)
    with pytest.raises(ValueError) as caught:
        materialize_seed_states(manager, state, list(state), "now")
    assert "references records that do not exist" in str(caught.value)
    assert "snapshot identity malformed" in str(caught.value)
    assert state == before
    assert validated == ["Snapshot"]


def test_many_missing_references_bound_feedback_not_validation():
    checked = []
    manager = SimpleNamespace(
        canonicalize_config=lambda _env, state: state,
        advance_state=lambda _env, state, _time: state,
        authoring_policy=lambda _env: {"collections": {"/rows": {"key": "id"}}},
        validate_state=lambda env, state: checked.append(env),
    )
    state = {"Desk": {"rows": [{"id": "Unit-1"}],
                      "links": [{"row_id": f"Unit-{i}"} for i in range(2, 52)]}}
    original = deepcopy(state)
    with pytest.raises(ValueError) as caught:
        materialize_seed_states(manager, state, ["Desk"], "now")
    message = str(caught.value)
    assert "50 missing references" in message and "42 more omitted" in message
    assert "/links/0/row_id" in message and "/links/49/row_id" not in message
    assert state == original and checked == []
    for row in state["Desk"]["links"][:8]:
        row["row_id"] = "Unit-1"
    with pytest.raises(ValueError, match="42 missing references"):
        materialize_seed_states(manager, state, ["Desk"], "now")
    for row in state["Desk"]["links"]:
        row["row_id"] = "Unit-1"
    result, receipt = materialize_seed_states(manager, state, ["Desk"], "now")
    assert result == state and receipt["status"] == "seeded" and checked == ["Desk"]


def test_seed_prompt_adds_source_and_hash_honesty_without_changing_hard_contract():
    assert "hash_seed_json" in SEED_AGENT_PROMPT and "hash_seed_text" in SEED_AGENT_PROMPT
    assert "immutable receiver copy" in SEED_AGENT_PROMPT
    assert "signed-in identity" in SEED_AGENT_PROMPT
    assert "not the claim's meaning or its public" in SEED_AGENT_PROMPT
    assert "aggregates independent failures" in SEED_AGENT_PROMPT
    assert "Emit no tool" not in SEED_AGENT_PROMPT
    # S1 does not migrate hard's goal/readonly contract, quotas or optional difficulty policy.
    assert "retrieve_explain" in GOAL_PLANNING_RULES
    assert "writes are not required" in GOAL_PLANNING_RULES
    assert "read-only explanation" in PLAN_AGENT_PROMPT
    assert "Hard opening" in PLAN_HARD_MODE_ADDENDUM
    assert "8-14" in SEED_HARD_MODE_ADDENDUM
    assert "Final replies and clarification" not in PLAN_AGENT_PROMPT
    assert "problem_witness" not in SEED_AGENT_PROMPT


@pytest.mark.asyncio
@pytest.mark.parametrize("frozen", ["state", "turns", "current_turn", "seed_receipt"])
async def test_opening_seed_never_overwrites_existing_or_committed_world(frozen):
    scenario = SimpleNamespace(state={}, turns=[], seed_receipt={}, phases=[SimpleNamespace(id="phase_1", envs=["Desk"])],
                               start_time="2026-08-23T09:00:00Z")
    chain = SimpleNamespace(current_scenario=scenario, current_turn=None)
    if frozen == "current_turn":
        chain.current_turn = object()
    else:
        setattr(scenario, frozen, {"keep": True} if frozen != "turns" else ["committed"])
    before = deepcopy(vars(scenario))
    generator = object.__new__(scen.ScenGen)

    async def forbidden(*_args, **_kwargs):
        pytest.fail("Frozen opening reached Seed provider")

    generator._seed_environment_states = forbidden
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    with pytest.raises(ValueError, match="new, unfrozen opening"):
        await generator.seed(chain)
    assert vars(scenario) == before


@pytest.mark.asyncio
async def test_strict_world_validation_keeps_draft_for_fix_and_retains_hard_receipts(monkeypatch):
    import src.gen.world_validation as wv

    generator = object.__new__(scen.ScenGen)
    generator.config = SimpleNamespace(difficulty_tier="hard", world_validation_mode="strict",
                                       world_validation_options={"check_consistency": True})
    generator._seed_drafts = {}
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_: None, warning=lambda *_: None))
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, _time: deepcopy(state),
        get_config_schema=lambda _envs: "schema", seed_context=lambda _envs: "",
        filter_tools=lambda _envs: [], authoring_policy=lambda _env: {"collections": {}},
        canonicalize_config=lambda _env, state: deepcopy(state), validate_state=lambda *_: None,
    )
    phase = SimpleNamespace(id="phase_2", envs=["Desk"], status="pending", event=SimpleNamespace(
        scheduled_at="2026-08-23T09:00:00Z", description="New desk joins", situation="Work remains undone"))
    scenario = SimpleNamespace(narrative="Opening", phases=[phase])
    chain = SimpleNamespace(id="chain", current_scenario=scenario, persona="Operator")
    outputs = iter([
        {"seed": {"Desk": {"value": 0}}, "manifest": [{"claim": "value", "paths": ["/Desk/value"]}]},
        {"fix": [{"path": "/Desk/value", "value": 1}]},
    ])
    prompts, validations = [], []

    async def stage(_agent, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        return next(outputs)

    def validate(_manager, state, **kwargs):
        validations.append((deepcopy(state), kwargs))
        if not state["Desk"]["value"]:
            raise wv.WorldValidationError(SimpleNamespace(issues=["strict consistency failure"]))
        return SimpleNamespace(consistency_findings=[], to_dict=lambda: {"mode": "strict", "passed": True})

    generator._run_stage = stage
    monkeypatch.setattr(wv, "validate_world", validate)
    seed = scen.ScenGen._seed_environment_states.__wrapped__
    existing = {"Old": {"unchanged": True}}
    with pytest.raises(ModelOutputValidationError, match="only a <fix>"):
        await seed(generator, chain, ["Desk"], phase, phase.event.scheduled_at,
                   existing_state=existing, sub_id="seed")
    assert generator._seed_drafts["seed"]["seed"] == {"Desk": {"value": 0}}
    state, receipt = await seed(generator, chain, ["Desk"], phase, phase.event.scheduled_at,
                                existing_state=existing, sub_id="seed")
    assert state == {"Desk": {"value": 1}} and existing == {"Old": {"unchanged": True}}
    assert validations[-1] == ({**existing, **state}, {"mode": "strict", "check_consistency": True})
    assert receipt["world_validation"] == {"mode": "strict", "passed": True}
    assert "world_difficulty" in receipt
    assert receipt["manifest"][0]["resolved"] == ["/Desk/value = 1"]
    assert generator._seed_drafts == {}
    assert SEED_HARD_MODE_ADDENDUM in chain.world_prompt
    assert len(prompts) == 2
