import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.gen.query_gen import QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import (
    AdvanceRecord,
    Attempt,
    Event,
    Phase,
    Scenario,
    Task,
    Turn,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig, _fix_edits, _seed_proposal
from src.gen.scen_gen.prompts import SEED_AGENT_PROMPT


def _event(scheduled_at="2026-08-23T09:00:00"):
    return Event(
        description="The workspace receives an external update.",
        scheduled_at=scheduled_at,
    )


def test_seed_proposal_uses_the_last_repeated_tag_and_parses_json():
    proposal = {"App": {}}
    assert _seed_proposal([{"stale": True}, json.dumps(proposal)]) == proposal


def test_seed_proposal_repairs_a_lost_comma_and_closer_and_asks_for_a_seed_otherwise():
    # Both defects seen in live Seed output: a comma lost at a line break, and the outer brace never closed
    text = '{"App": {\n  "a": "x"\n  "b": 1\n}\n'
    assert _seed_proposal(text) == {"App": {"a": "x", "b": 1}}
    with pytest.raises(ValueError, match="complete corrected <seed>") as error:
        _seed_proposal('{"App": {"a": "x" "b": 1}}')
    assert '"x" <<HERE>>' in str(error.value)


def test_fix_edits_accept_edits_listed_without_brackets():
    edit = '{"path": "/App/a", "value": 1}'
    assert _fix_edits(f"{edit},\n{edit}\n]") == _fix_edits(f"{edit},\n{edit}") == [json.loads(edit)] * 2
    assert _fix_edits(edit) == [json.loads(edit)]


def test_scenario_owns_phase_state(tmp_path):
    phase = Phase(
        id="phase_1",
        event=_event("2026-08-22T10:00:00"),
        envs=["Workspace"],
        status="done",
    )
    next_phase = Phase(
        id="phase_2",
        event=_event("2026-08-22T10:30:00"),
        envs=["Workspace"],
    )
    attempt = Attempt(final_state={"Workspace": {"status": "done"}})
    task = Task(covered=[phase.id], reference=attempt)
    turn = Turn(
        end_time="2026-08-22T10:30:00",
        final_state={"Workspace": {"status": "done"}},
        next_state={"Workspace": {"status": "reviewed"}},
        advance=AdvanceRecord(
            target_phase_id="phase_2",
            effective_at="2026-08-22T10:30:00",
            calls=[],
            envs=["Workspace"],
        ),
        best_task=task,
    )
    scenario = Scenario(
        narrative="The request is awaiting review.",
        start_time="2026-08-22T10:00:00",
        phases=[phase, next_phase],
        state={"Workspace": {"status": "pending"}},
        turns=[turn],
    )
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        persona="A careful operator.",
        scenarios=[scenario],
    )

    assert scenario.phases == [phase, next_phase]
    assert scenario.final_state == turn.next_state
    assert chain.turns == [turn]


def test_context_manages_turn_lifecycle(tmp_path):
    phase = Phase(
        id="phase_1",
        event=_event("2026-08-22T09:00:00"),
        envs=["Workspace"],
    )
    scenario = Scenario(
        narrative="A request awaits action.",
        start_time="2026-08-22T09:00:00",
        phases=[phase],
        state={"Workspace": {"status": "draft"}},
    )
    context = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        scenarios=[scenario],
    )

    turn = context.start_turn()
    attempt = Attempt(final_state={"Workspace": {"status": "submitted"}})
    turn.best_task = Task(covered=[phase.id], reference=attempt)
    committed = context.commit_turn()

    assert context.current_turn is None
    assert scenario.turns == [committed]
    assert scenario.final_state == attempt.final_state
    assert phase.status == "done"


def test_scenario_blocks_every_pending_phase():
    phases = [
        Phase(id="phase_1", event=_event("2026-08-22T09:00:00"), envs=["Workspace"], status="done"),
        Phase(id="phase_2", event=_event("2026-08-23T09:00:00"), envs=["Workspace"]),
        Phase(id="phase_3", event=_event("2026-08-24T09:00:00"), envs=["Workspace"]),
    ]
    scenario = Scenario(start_time=phases[0].event.scheduled_at, phases=phases)

    blocked = scenario.block_pending("ladder_blocked")

    assert blocked is phases[1]
    assert phases[1].status == phases[2].status == "skipped"
    assert scenario.pending_phases == []


@pytest.mark.asyncio
async def test_seed_builds_complete_first_phase_states_without_audit(tmp_path):
    generator = object.__new__(ScenGen)
    generator._seed_drafts = {}
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, time: {
            **deepcopy(state),
            "current_time": time,
        },
        get_config_schema=lambda envs: '{"type":"object"}',
        seed_context=lambda envs: "",
        filter_tools=lambda envs: [],
        authoring_policy=lambda _env: {
            "collections": {"/records": {"key": "id"}},
        },
        canonicalize_config=lambda _env, state: deepcopy(state),
        validate_state=lambda _env, _state: None,
    )
    generator.logger = SimpleNamespace(
        logger=SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None),
    )
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    generator.context_manager = SimpleNamespace(
        clear_prompt_contract=lambda *_args: None,
    )
    prompts = []

    async def stage(_agent, **kwargs):
        prompt = kwargs["build_prompt"]()
        prompts.append(prompt)
        return {
            "seed": {
                "Workspace": {
                    "current_time": "2026-08-22T09:00:00",
                    "records": {"r1": {"id": "r1"}},
                },
            },
            "manifest": [{"claim": "the record lacking approval", "paths": ["/Workspace/records/r1"]}],
        }

    generator._run_stage = stage
    phases = [
        Phase(id="phase_1", event=Event(
            description="The workspace receives an external update.",
            scheduled_at="2026-08-22T09:00:00",
            situation="Two records arrived; one lacks its approval.",
        ), envs=["Workspace"]),
        Phase(id="phase_2", event=_event("2026-08-23T09:00:00"), envs=["Workspace", "Mail"]),
    ]
    scenario = Scenario(
        narrative="Opening",
        start_time=phases[0].event.scheduled_at,
        phases=phases,
    )
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        envs=["Workspace", "Mail"],
        scenarios=[scenario],
        persona="A careful operator.",
    )

    await ScenGen.seed(generator, chain)

    assert set(scenario.state) == {"Workspace"}
    assert scenario.seed_receipt["status"] == "seeded"
    assert scenario.seed_receipt["envs"] == ["Workspace"]
    assert scenario.seed_receipt["state_sha256"]
    assert "# Environments to initialize\n[\"Workspace\"]" in prompts[0]
    assert "Two records arrived; one lacks its approval." in prompts[0]
    assert chain.world_prompt is SEED_AGENT_PROMPT


@pytest.mark.asyncio
async def test_seed_retry_keeps_its_session_and_sends_only_the_validation_error(tmp_path):
    from src.gen import GenContextManager

    def validate_state(_env, state):
        if "value" not in state:
            raise ValueError("Workspace needs value")

    generator = object.__new__(ScenGen)
    generator._seed_drafts = {}
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, _time: deepcopy(state),
        get_config_schema=lambda envs: "class Workspace(BaseModel): ...",
        seed_context=lambda envs: "",
        filter_tools=lambda envs: [],
        authoring_policy=lambda _env: {"collections": {}},
        canonicalize_config=lambda _env, state: deepcopy(state),
        validate_state=validate_state,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    generator.context_manager = manager = GenContextManager()
    prompts, sessions = [], []

    async def stage(_agent, *, id, sub_id, build_prompt, **_kwargs):
        prompt = manager.get_prompt(id, sub_id) or build_prompt()
        manager.remember_prompt_contract(id, sub_id, prompt)
        prompts.append(prompt)
        sessions.append(manager.get_session(id=id, sub_id=sub_id))
        return {"seed": {"Workspace": {} if len(prompts) == 1 else {"value": 1}}}

    generator._run_stage = stage
    phase = Phase(id="phase_1", event=_event(), envs=["Workspace"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        envs=["Workspace"],
        scenarios=[Scenario(
            narrative="Opening",
            start_time=phase.event.scheduled_at,
            phases=[phase],
        )],
    )

    await ScenGen.seed(generator, chain)

    assert len(prompts) == 2 and sessions[0] is sessions[1]
    assert "Workspace needs value" in prompts[1] and "# Scenario" not in prompts[1]
    assert chain.current_scenario.state == {"Workspace": {"value": 1}}


@pytest.mark.asyncio
async def test_seed_rejection_is_answered_with_a_patch_not_a_resend(tmp_path):
    from src.gen import GenContextManager

    def validate_state(_env, state):
        if state["rate"] != 1.5:
            raise ValueError(f"rate {state['rate']} != 1.5")

    generator = object.__new__(ScenGen)
    generator._seed_drafts = {}
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, _time: deepcopy(state),
        get_config_schema=lambda envs: "schema",
        seed_context=lambda envs: "## Workspace\nrate is 1.5",
        filter_tools=lambda envs: [],
        authoring_policy=lambda _env: {"collections": {}},
        canonicalize_config=lambda _env, state: deepcopy(state),
        validate_state=validate_state,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    generator.context_manager = manager = GenContextManager()
    prompts, replies = [], [
        {"seed": {"Workspace": {"rate": 2, "rows": [{"row_id": "a", "n": 1}]}},
         "manifest": [{"claim": "row a", "paths": ["/Workspace/rows/a/n"]}]},
        {"fix": [{"path": "/Workspace/rows/a/n", "value": 9}]},  # applies, but the rate is still wrong
        {"fix": [{"path": "/Workspace/nope/x", "value": 1}]},  # does not apply
        {"fix": '[{"path": "/Workspace/rate", "value": 1.5}, {"path": "/Workspace/rows/-", "value": {"row_id": "b", "n": 2}}]'},
    ]

    async def stage(_agent, *, id, sub_id, build_prompt, **_kwargs):
        prompt = manager.get_prompt(id, sub_id) or build_prompt()
        manager.remember_prompt_contract(id, sub_id, prompt)
        prompts.append(prompt)
        return replies[len(prompts) - 1]

    generator._run_stage = stage
    phase = Phase(id="phase_1", event=Event(description="E", scheduled_at="2026-08-04T13:00:00Z", situation="S"), envs=["Workspace"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"), id="chain", envs=["Workspace"],
        scenarios=[Scenario(narrative="Opening", start_time=phase.event.scheduled_at, phases=[phase])],
    )

    await ScenGen.seed(generator, chain)

    state = chain.current_scenario.state["Workspace"]
    assert state["rate"] == 1.5 and [row["row_id"] for row in state["rows"]] == ["a", "b"] and state["rows"][0]["n"] == 9
    assert chain.current_scenario.seed_receipt["manifest"][0]["resolved"] == ["/Workspace/rows/a/n = 9"]
    assert "Unix epoch seconds now: 1785848400" in prompts[0] and "rate is 1.5" in prompts[0]
    assert "<fix>" in prompts[1] and "rate 2 != 1.5" in prompts[1]
    assert "could not be applied" in prompts[3] and "/Workspace/nope/x" in prompts[3]
    assert generator._seed_drafts == {}


@pytest.mark.asyncio
async def test_a_fix_before_any_seed_parsed_asks_for_the_complete_seed(tmp_path):
    from src.gen import GenContextManager

    generator = object.__new__(ScenGen)
    generator._seed_drafts = {}
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, _time: deepcopy(state),
        get_config_schema=lambda envs: "schema", seed_context=lambda envs: "", filter_tools=lambda envs: [],
        authoring_policy=lambda _env: {"collections": {}},
        canonicalize_config=lambda _env, state: deepcopy(state), validate_state=lambda *_a: None,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    generator.context_manager = manager = GenContextManager()
    prompts, replies = [], [
        {"seed": '{"Workspace": {"rate": 1 "n": 2}}'},  # unrepairable: no line break where the comma was lost
        {"fix": [{"path": "/Workspace/rate", "value": 1}]},
        {"seed": {"Workspace": {"rate": 1, "n": 2}}},
    ]

    async def stage(_agent, *, id, sub_id, build_prompt, **_kwargs):
        prompt = manager.get_prompt(id, sub_id) or build_prompt()
        manager.remember_prompt_contract(id, sub_id, prompt)
        prompts.append(prompt)
        return replies[len(prompts) - 1]

    generator._run_stage = stage
    phase = Phase(id="phase_1", event=Event(description="E", scheduled_at="2026-08-04T13:00:00Z", situation="S"), envs=["Workspace"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"), id="chain", envs=["Workspace"],
        scenarios=[Scenario(narrative="Opening", start_time=phase.event.scheduled_at, phases=[phase])],
    )

    await ScenGen.seed(generator, chain)

    assert chain.current_scenario.state["Workspace"] == {"rate": 1, "n": 2}
    assert prompts[1].startswith("<seed> must contain valid JSON") and "complete corrected <seed>" in prompts[1]
    assert "nothing to edit" in prompts[2] and "complete corrected <seed>" in prompts[2]


@pytest.mark.asyncio
async def test_seed_with_unreadable_manifest_is_accepted_with_an_empty_manifest(tmp_path):
    generator = object.__new__(ScenGen)
    generator._seed_drafts = {}
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(
        advance_state=lambda _env, state, _time: deepcopy(state),
        get_config_schema=lambda envs: "schema", seed_context=lambda envs: "", filter_tools=lambda envs: [],
        authoring_policy=lambda _env: {"collections": {}},
        canonicalize_config=lambda _env, state: deepcopy(state), validate_state=lambda *_a: None,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
    generator.seed_agent = SimpleNamespace(name="SeedAgent")
    from src.gen import GenContextManager
    generator.context_manager = manager = GenContextManager()
    prompts = []

    async def stage(_agent, *, id, sub_id, build_prompt, **_kwargs):
        prompts.append(manager.get_prompt(id, sub_id) or build_prompt())
        return {"seed": {"Workspace": {"x": 1}}, "manifest": "not json"}

    generator._run_stage = stage
    phase = Phase(id="phase_1", event=Event(description="E", scheduled_at="2026-08-04T13:00:00Z", situation="S"), envs=["Workspace"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"), id="chain", envs=["Workspace"],
        scenarios=[Scenario(narrative="Opening", start_time=phase.event.scheduled_at, phases=[phase])],
    )
    await ScenGen.seed(generator, chain)
    receipt = chain.current_scenario.seed_receipt
    assert len(prompts) == 1 and receipt["manifest"] == [] and receipt["manifest_dropped"] == []


def test_apply_edits_sets_adds_removes_and_rejects_bad_paths():
    from src.tools.world_author import apply_edits

    state = {"E": {"rows": [{"row_id": "a", "n": 1}, {"row_id": "b", "n": 2}], "cfg": {"k": 1}}}
    edited = apply_edits(state, [
        {"path": "/E/rows/b/n", "value": 5}, {"path": "/E/cfg/new", "value": [1]},
        {"path": "/E/rows/a", "remove": True}, {"path": "/E/rows/-", "value": {"row_id": "c", "n": 3}},
    ])
    assert edited == {"E": {"rows": [{"row_id": "b", "n": 5}, {"row_id": "c", "n": 3}], "cfg": {"k": 1, "new": [1]}}}
    assert state["E"]["rows"][0]["n"] == 1
    for bad in ([], [{"path": "/E/gone/x", "value": 1}], [{"path": "/E/rows/z/n", "remove": True}],
                [{"path": "/E/cfg", "value": 1, "remove": True}], [{"path": "", "value": 1}],
                [{"path": "/E/rows/9", "value": 1}], [{"path": "/E/cfg/k/x", "value": 1}],
                [{"path": "/E//k", "value": 1}], [{"path": "/E/cfg/-", "value": 1}],
                [{"path": "/E/rows/-1/n", "value": 1}], [{"path": "/E/rows/-1", "remove": True}]):
        with pytest.raises(ValueError):
            apply_edits(state, bad)


def test_list_row_token_matching_an_id_and_another_index_is_ambiguous():
    from src.tools.world_author import apply_edits, resolve_pointer

    state = {"E": {"lines": [{"line_id": "1", "amount": 5}, {"line_id": "2", "amount": 6}, {"line_id": "3", "amount": 7}]}}
    with pytest.raises(ValueError, match=r"/1 is ambiguous: row id '1' is index 0 while index 1 is id '2'"):
        apply_edits(state, [{"path": "/E/lines/1/amount", "value": 9}])
    with pytest.raises(ValueError, match="ambiguous"):
        resolve_pointer(state, "/E/lines/1")
    with pytest.raises(ValueError, match="ambiguous"):
        apply_edits(state, [{"path": "/E/lines/2", "remove": True}])
    # 3 names the last row by id and is no valid index, so it is unambiguous; 0-based ids agree with positions
    assert apply_edits(state, [{"path": "/E/lines/3/amount", "value": 9}])["E"]["lines"][2]["amount"] == 9
    zero = {"E": {"rows": [{"row_id": "0", "n": 1}, {"row_id": "1", "n": 2}]}}
    assert resolve_pointer(zero, "/E/rows/1")["n"] == 2


def test_tool_capabilities_show_parameter_names_and_optionality(tmp_path):
    generator = object.__new__(ScenGen)
    generator.tool_manager = SimpleNamespace(filter_tools=lambda envs: [{"function": {
        "name": "Desk_ship", "description": "Create a shipment. Extra detail.",
        "parameters": {"properties": {"order_id": {"type": "string"}, "speed": {"enum": ["std", "fast"]}, "note": {}},
                       "required": ["order_id", "speed"]}}}])
    assert generator._tool_capabilities(["Desk"]) == "- Desk_ship(order_id, speed, note?): Create a shipment"


def test_later_phase_may_not_lean_on_earlier_user_work(tmp_path):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(servers=["A"])
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "query"), id="chain", planning_envs=["A"])

    def ladder(situation):
        return generator._load_phases(chain, [
            {"at": "2026-08-22T09:00:00", "event": "A arrives.", "situation": "Earlier work is irrelevant here.", "envs": ["A"]},
            {"at": "2026-08-23T09:00:00", "event": "The bank posts a return.", "situation": situation, "envs": ["A"]},
        ])

    for fine in ("The bank already posted a return; the queue needs review.", "The carrier's previously filed claim was denied.",
                 "The previous session's close left a gap.", "The first session of the new quarter opens.",
                 "A prior phase-in of the rule applies.", "The previous turn-around time was five days.",
                 "The earlier work order was closed by the vendor."):
        generator._validate_ladder(ladder(fine), start_time="2026-08-22T09:00:00")
    for claim in ("As of Maya's earlier work the claim is filed.", "The label was bought after the first phase.",
                  "What happened in the prior turn is unknown."):
        with pytest.raises(AssertionError, match="earlier work"):
            generator._validate_ladder(ladder(claim), start_time="2026-08-22T09:00:00")


def test_seed_context_shows_hook_helpers_and_reference_rows(tmp_path):
    from src.tools.tool_manager import ToolManager

    source = (
        "from pydantic import BaseModel\n"
        "RATE = 1.5\n"
        "def _per_acre(y):\n    return RATE if y <= 5 else 2.0\n"
        "def _unused():\n    pass\n"
        "def validate_authoring(before, after, mode):\n    assert _per_acre(1)\n"
    )
    manager = ToolManager(None, builtin_config_path=None)
    manager._servers["Desk"] = {"source_code": source.encode(), "module": None, "tool_class": lambda cfg: SimpleNamespace(
        config={"references": {"tax|oil": {"code": "oil", "rate": 4.6, "text": ""}, **{f"d|{i}": {"code": i} for i in range(9)}},
                "claims": {"c1": {"id": "c1"}}})}
    manager.default_world = lambda name: manager._servers[name]["tool_class"]({}).config
    context = manager.seed_context(["Desk"])
    assert "def _per_acre" in context and "RATE = 1.5" in context and "_unused" not in context
    assert '/references/tax|oil = {"code":"oil","rate":4.6}' in context and "more rows of the same shape" in context
    assert "claims" not in context


def test_load_phases_derives_ids_and_requires_monotonic_envs(tmp_path):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(servers=["A", "B"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        planning_envs=["A", "B"],
    )
    phases = generator._load_phases(chain, [
        {"at": "2026-08-22T09:00:00", "event": "A arrives.", "situation": "Nothing is processed yet.", "envs": ["A", "B"]},
        {"at": "2026-08-23T09:00:00", "event": "B responds.", "situation": "Nothing is processed yet.", "envs": ["A", "B"]},
    ])
    generator._validate_ladder(phases, start_time=phases[0].event.scheduled_at)

    assert [phase.id for phase in phases] == ["phase_1", "phase_2"]
    assert phases[-1].envs == ["A", "B"]
    assert phases[0].event.situation == "Nothing is processed yet."
    with pytest.raises(AssertionError, match="exactly at, event, situation, and envs"):
        generator._load_phases(chain, [{"at": "2026-08-22T09:00:00", "event": "A arrives.", "envs": ["A"]}])

    invalid = [
        {"at": "2026-08-22T09:00:00", "event": "A arrives.", "situation": "Nothing is processed yet.", "envs": ["A", "B"]},
        {"at": "2026-08-23T09:00:00", "event": "B vanishes.", "situation": "Nothing is processed yet.", "envs": ["B"]},
    ]
    with pytest.raises(AssertionError, match="monotonically"):
        generator._validate_ladder(
            generator._load_phases(chain, invalid),
            start_time=invalid[0]["at"],
        )


@pytest.mark.parametrize("raw", [
    None, {}, [None], ["phase"],
    *[[{"at": "2026-08-04T09:00:00", "event": "Booking is open",
      "situation": "Nothing is booked yet.", "envs": envs}
      ] for envs in ("Coding", [{}], ["Coding", "Coding"])],
    [{"at": "2026-08-04T09:00:00", "event": {"description": "opened"},
      "situation": "Nothing is booked yet.", "envs": ["Coding"]}],
    [{"at": None, "event": "Booking is open", "situation": "Nothing is booked yet.", "envs": ["Coding"]}],
])
def test_bad_phase_shapes_are_model_correctable_assertions(tmp_path, raw):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path)
    generator.tool_manager = SimpleNamespace(servers=["Coding"])
    chain = SimpleNamespace(planning_envs=["Coding"])
    with pytest.raises(AssertionError):
        generator._load_phases(chain, raw)


@pytest.mark.parametrize("scope, cap, opening, accepted", [
    (["A", "B"], 8, ["A"], False),
    (["A", "B"], 8, ["A", "B"], True),
    (["A", "B", "C"], 8, ["A", "B", "C"], True),
    (["A", "B", "C", "D"], 8, ["A", "B", "C", "D"], True),
    (["A"], 8, ["A"], True),
    (["A", "B"], 1, ["A"], True),
])
def test_opening_plan_requires_two_envs_when_scope_and_cap_allow(tmp_path, scope, cap, opening, accepted):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario", max_lifecycle_envs=cap)
    generator.tool_manager = SimpleNamespace(servers=scope)
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "query"),
                            id="chain", planning_envs=scope)
    raw = [{"at": "2026-08-22T09:00:00Z", "event": "New records arrive.",
            "situation": "Records need reconciliation across the supplied systems.", "envs": opening}]
    if not accepted:
        with pytest.raises(AssertionError, match="opening phase must use at least 2"):
            generator._load_phases(chain, raw)
    else:
        phases = generator._load_phases(chain, raw)
        generator._validate_ladder(phases, start_time=raw[0]["at"])
        assert phases[0].envs == opening


@pytest.mark.parametrize("added, accepted", [([], True), (["C"], True), (["C", "D"], False)])
def test_later_plan_can_reuse_envs_or_add_one_but_not_two(tmp_path, added, accepted):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(servers=["A", "B", "C", "D"])
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "query"),
                            id="chain", planning_envs=["A", "B", "C", "D"])
    phases = generator._load_phases(chain, [
        {"at": "2026-08-22T09:00:00Z", "event": "New records arrive.",
         "situation": "A supplies evidence for work in B.", "envs": ["A", "B"]},
        {"at": "2026-08-23T09:00:00Z", "event": "A correction arrives.",
         "situation": "The new correction needs different handling.", "envs": ["A", "B", *added]},
    ])
    if not accepted:
        with pytest.raises(AssertionError, match="at most one new environment"):
            generator._validate_ladder(phases, start_time=phases[0].event.scheduled_at)
    else:
        generator._validate_ladder(phases, start_time=phases[0].event.scheduled_at)
        assert phases[1].envs == ["A", "B", *added]


def test_fixed_plan_rejects_environment_outside_preselected_scope(tmp_path):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario")
    generator.tool_manager = SimpleNamespace(servers=["Anchor", "Other"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        planning_envs=["Anchor"],
    )

    with pytest.raises(AssertionError, match="outside its preselected capability"):
        generator._load_phases(chain, [{
            "at": "2026-08-22T09:00:00",
            "event": "An external update arrives.",
            "situation": "Nothing is processed yet.",
            "envs": ["Other"],
        }])


def test_fail_records_the_stage_failure(tmp_path):
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "query"), id="chain1")
    generator = object.__new__(ScenGen)
    generator.query_gen = SimpleNamespace(_task_folders={})
    generator.batch_folder = tmp_path
    generator.logger = SimpleNamespace(
        logger=SimpleNamespace(warning=lambda *_a, **_k: None),
    )

    generator._fail(chain, "seeding", ValueError("boom"))

    assert "ValueError: boom" in chain.error
    status = json.loads((tmp_path / "status.json").read_text())
    assert status["stage"] == "seed" and status["reason_code"] == "seeding_failed"
