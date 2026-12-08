import json
import asyncio
from collections import Counter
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
from src.gen.scen_gen import (
    ScenGen, ScenGenConfig, ScenGenContext, _fix_edits, _seed_proposal, get_plan_agent_instructions,
)
from src.gen.eco_gen.registry import read_prior_storylines, read_quality_coverage
from src.gen.task_contract import REQUEST_STYLES, TASK_FAMILIES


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
    generator.ecosystem = {
        "name": "Office", "facts": "USD", "environments": {"Workspace": "Owns source records."},
        "workflow": "Workspace owns the versioned source; Mail imports it without rewriting earlier receipts.",
        "workflow_grade": {"passed": True},
    }
    generator.context_manager = SimpleNamespace(
        clear_prompt_contract=lambda *_args: None,
    )
    prompts = []
    async def stage(_agent, **kwargs):
        prompts.append(kwargs["build_prompt"]())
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
        Phase(id="phase_2", event=Event(description="A later correction arrives.",
            scheduled_at="2026-08-23T09:00:00", situation="Correction depends on the seeded stable reference."),
            envs=["Workspace", "Mail"]),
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
    assert "Full Lifecycle Requirements" in prompts[0]
    assert "A later correction arrives." in prompts[0]
    assert "Correction depends on the seeded stable reference." in prompts[0]
    assert "Mail" in prompts[0]
    assert generator.ecosystem["workflow"] in prompts[0]
    assert "workflow_grade" not in prompts[0]
    assert "not evidence that an unknown earlier user action happened" in chain.world_prompt


@pytest.mark.asyncio
async def test_seed_retry_keeps_its_session_and_sends_only_the_validation_error(tmp_path):
    from src.gen import GenContextManager

    def validate_state(env, state):
        if "value" not in state:
            raise ValueError(f"{env} needs value")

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
        if len(prompts) == 2:
            assert chain.current_scenario.state == {}
            assert "/Workspace [invariant check]" in prompt
            assert "/Directory [invariant check]" in prompt
            assert "only a <fix>" in prompt
            return {"fix": [{"path": f"/{env}/value", "value": 1}
                            for env in ("Workspace", "Directory")]}
        return {"seed": {"Workspace": {}, "Directory": {}}}

    generator._run_stage = stage
    phase = Phase(id="phase_1", event=_event(), envs=["Workspace", "Directory"])
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        envs=["Workspace", "Directory"],
        scenarios=[Scenario(
            narrative="Opening",
            start_time=phase.event.scheduled_at,
            phases=[phase],
        )],
    )

    await ScenGen.seed(generator, chain)

    assert len(prompts) == 2 and sessions[0] is sessions[1]
    assert chain.current_scenario.state == {"Workspace": {"value": 1}, "Directory": {"value": 1}}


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
    with pytest.raises(AssertionError, match="phase needs at, event, situation, envs"):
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
    (["A", "B"], 8, ["A"], True),
    (["A", "B"], 8, ["A", "B"], True),
    (["A", "B", "C"], 8, ["A", "B", "C"], True),
    (["A", "B", "C", "D"], 8, ["A", "B", "C", "D"], True),
    (["A"], 8, ["A"], True),
    (["A", "B"], 1, ["A"], True),
    (["A", "B"], 1, ["A", "B"], False),
    (["A", "B"], 8, [], False),
])
def test_opening_plan_allows_coherent_single_environment_within_cap(tmp_path, scope, cap, opening, accepted):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario", max_lifecycle_envs=cap)
    generator.tool_manager = SimpleNamespace(servers=scope)
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "query"),
                            id="chain", planning_envs=scope)
    raw = [{"at": "2026-08-22T09:00:00Z", "event": "New records arrive.",
            "situation": "Records need reconciliation across the supplied systems.", "envs": opening}]
    if not accepted:
        with pytest.raises(AssertionError, match="non-empty|at most 1"):
            phases = generator._load_phases(chain, raw)
            generator._validate_ladder(phases, start_time=raw[0]["at"])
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


def test_planner_distinguishes_replace_from_declared_keyed_upsert():
    generator = object.__new__(ScenGen)
    generator.tool_manager = SimpleNamespace(authoring_policy=lambda _env: {
        "advance": ["/profile", "/faults", "/cases/*/status", "/workspace"],
        "collections": {"/faults": {"key": "id"}, "/workspace/messages": {"key": "id"},
                        "/private": {"key": "id"}},
        "protected": ["/profile/owner"],
    })
    notes = generator._planning_notes(["Desk"])["Desk"]
    assert "/profile: replace existing non-collection paths/subtrees; no keyed upsert here" in notes
    assert "/faults: keyed upsert of complete new or existing records" in notes
    assert "/workspace/messages: declared keyed upsert" in notes
    assert "/cases/*/status: replace existing matching paths/subtrees only" in notes
    assert "/private" not in notes
    assert "protected paths ['/profile/owner']" in notes
    assert "Do not assume an earlier task created records" in notes


def _coverage_generator(root, index=0, seed=41):
    generator = object.__new__(ScenGen)
    generator.batch_folder = root / f"batch_{index:04d}"
    generator.config = ScenGenConfig(log_folder=root / "logs", seed=seed)
    return generator


def _save_quality_plan(folder, target=None, *, env="A", event="A new request arrives.",
                       situation="The requested change remains undone.", outcome="running"):
    folder.mkdir(parents=True, exist_ok=True)
    plan = {"persona": "An authorized operator.", "scenario": "Routine desk work.", "phases": [{
        "at": "2026-08-22T09:00:00Z", "event": event, "situation": situation, "envs": [env],
    }]}
    if target is not None:
        plan["quality_target"] = target
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "status.json").write_text(json.dumps({"outcome": outcome}), encoding="utf-8")
    return plan


def _save_review_quality(folder, quality):
    path = folder / "run.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = json.loads(path.read_text()) if path.exists() else {}
    record.setdefault("quality", {"actual": [], "target": {}, "unassessed": 0})["actual"].append({
        "family": quality.get("family"), "presentation": quality.get("presentation"),
        "count": 1, "qualified": 0,
    })
    path.write_text(json.dumps(record), encoding="utf-8")


@pytest.mark.asyncio
async def test_quality_allocations_are_seeded_and_reserve_before_concurrent_model_work(tmp_path):
    async def allocate(root, index):
        generator = _coverage_generator(root, index, seed=41 + index)
        # Chain UUIDs are deliberately unrelated to the durable batch scheduling id.
        chain = SimpleNamespace(plan={}, id=f"ephemeral-{root.name}-{index}")
        target = generator._reserve_quality_target(chain)
        await asyncio.sleep(0)  # The next model await cannot race the synchronous reservation.
        assert json.loads((generator.batch_folder / "plan.json").read_text())["quality_target"] == target
        return target["family"], target["presentation"]

    from src.gen.task_contract import OPENING_REQUEST_STYLES, SITUATION_ARCHETYPES
    size = len(TASK_FAMILIES) * len(OPENING_REQUEST_STYLES)
    first = await asyncio.gather(*(allocate(tmp_path / "first", index) for index in range(size)))
    replay = await asyncio.gather(*(allocate(tmp_path / "replay", index) for index in range(size)))
    assert first == replay
    assert all(style != "follow_up" for _, style in first)
    assert Counter(family for family, _ in first) == {
        family: len(OPENING_REQUEST_STYLES) for family in TASK_FAMILIES
    }
    assert Counter(style for _, style in first) == {
        style: len(TASK_FAMILIES) for style in OPENING_REQUEST_STYLES
    }
    assert len({family for family, _ in first[:len(TASK_FAMILIES)]}) == len(TASK_FAMILIES)
    assert len({style for _, style in first[:len(OPENING_REQUEST_STYLES)]}) == len(OPENING_REQUEST_STYLES)
    # Archetypes and follow-up presentations are populated and rotated cleanly.
    saved0 = json.loads((tmp_path / "first" / "batch_0000" / "plan.json").read_text())["quality_target"]
    assert saved0["archetype"] in SITUATION_ARCHETYPES
    assert saved0["followup_presentation"] in REQUEST_STYLES and saved0["followup_presentation"] != saved0["presentation"]


def test_quality_reservation_resumes_without_reallocation_or_rewrite(tmp_path, monkeypatch):
    generator = _coverage_generator(tmp_path)
    target = generator._reserve_quality_target(SimpleNamespace(plan={}))
    other = _coverage_generator(tmp_path, index=1)
    other._reserve_quality_target(SimpleNamespace(plan={}))
    resumed = _coverage_generator(tmp_path, seed=999)
    chain = SimpleNamespace(plan={})
    monkeypatch.setattr("src.gen.scen_gen.save_plan", lambda *_args: pytest.fail("rewrote a durable reservation"))
    assert resumed._reserve_quality_target(chain) == target
    assert chain.plan["quality_target"] == target


def test_quality_history_separates_hints_actual_reviews_and_unfinished_reservations(tmp_path):
    desired = {"family": "adjudication", "presentation": "brief"}
    actual = {"family": "routine_execution", "presentation": "short_request", "decision_delta": ""}
    _save_quality_plan(tmp_path / "pending", desired)
    _save_quality_plan(tmp_path / "reviewed", desired, outcome="completed")
    _save_review_quality(tmp_path / "reviewed", actual)
    _save_quality_plan(tmp_path / "failed", desired, outcome="failed")
    _save_quality_plan(tmp_path / "legacy", outcome="completed")
    _save_review_quality(tmp_path / "legacy", actual)
    _save_quality_plan(tmp_path / "unknown", {"family": ["not a family"], "presentation": "brief"})
    _save_review_quality(tmp_path / "unknown", {"family": "unsupported", "presentation": "brief"})
    _save_quality_plan(tmp_path / "bad_status", desired, outcome=["malformed"])
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "plan.json").write_text("{")

    counts = read_quality_coverage(tmp_path)
    desired_cell = (desired["family"], desired["presentation"])
    actual_cell = (actual["family"], actual["presentation"])
    assert counts["planned"] == {desired_cell: 4}
    assert counts["actual"] == {actual_cell: 2}
    assert counts["pending"] == {desired_cell: 1}
    assert not read_quality_coverage(tmp_path, exclude=tmp_path / "pending")["pending"]


def test_quality_sampler_prefers_actual_coverage_gap_over_a_failed_hint(tmp_path):
    from src.gen.task_contract import OPENING_REQUEST_STYLES, phase_quality_target
    gap = {"family": "diagnosis_recovery", "presentation": "problem_report"}
    history = tmp_path / "history"
    _save_quality_plan(history, gap, outcome="failed")
    for family in TASK_FAMILIES:
        for presentation in OPENING_REQUEST_STYLES:
            quality = {"family": family, "presentation": presentation}
            if quality != gap:
                _save_review_quality(history, quality)
    generator = _coverage_generator(tmp_path)
    reserved = generator._reserve_quality_target(SimpleNamespace(plan={}))
    assert (reserved["family"], reserved["presentation"]) == (gap["family"], gap["presentation"])
    # Phase 0 never receives follow_up; later phases switch to followup_presentation.
    assert phase_quality_target({"quality_target": reserved}, 0)["presentation"] == gap["presentation"]
    assert phase_quality_target({"quality_target": reserved}, 1)["presentation"] == reserved["followup_presentation"]


def test_quality_sampler_prevents_zero_yield_family_starvation(tmp_path):
    # Even if `transformation` is repeatedly planned and produces 0 actuals, damping rotates to other gaps.
    for idx in range(6):
        _save_quality_plan(tmp_path / f"failed_{idx}", {"family": "transformation", "presentation": "checklist"}, outcome="completed")
        _save_review_quality(tmp_path / f"failed_{idx}", {"family": "routine_execution", "presentation": "brief"})
    chosen = []
    for idx in range(6):
        gen = _coverage_generator(tmp_path, index=10 + idx, seed=50 + idx)
        chosen.append(gen._reserve_quality_target(SimpleNamespace(plan={}))["family"])
    assert "transformation" not in chosen[:2]
    assert len(set(chosen)) >= 4


def test_historical_plan_survives_target_allocation_without_becoming_actual_coverage(tmp_path):
    generator = _coverage_generator(tmp_path)
    old = _save_quality_plan(generator.batch_folder)
    chain = SimpleNamespace(plan={})
    target = generator._reserve_quality_target(chain)
    saved = json.loads((generator.batch_folder / "plan.json").read_text())
    assert all(saved[key] == value for key, value in old.items())
    assert saved["quality_target"] == target
    assert not read_quality_coverage(tmp_path)["actual"]


def test_prior_storylines_include_real_decisions_and_recent_other_ecosystems(tmp_path):
    import os

    desired = {"family": "adjudication", "presentation": "brief"}
    _save_quality_plan(tmp_path / "target", desired,
                       situation="The signed amendment changes which effective date governs the update.")
    _save_review_quality(tmp_path / "target", {
        "family": "reconciliation", "presentation": "forwarded_message",
    })
    _save_quality_plan(tmp_path / "other", env="B", event="A failed transfer is reported.",
                       situation="A retry would duplicate the already posted side of the transfer.")
    _save_quality_plan(tmp_path / "self", env="A", event="Must not be repeated.")
    _save_quality_plan(tmp_path / "malformed")
    (tmp_path / "malformed" / "plan.json").write_text(json.dumps({"phases": [None]}))
    os.utime(tmp_path / "target" / "plan.json", (1, 1))
    os.utime(tmp_path / "other" / "plan.json", (2, 2))

    lines = read_prior_storylines(tmp_path, "A", tmp_path / "self", limit=2, include_recent=True)
    assert len(lines) == 2
    assert "failed transfer" in lines[0] and "already posted" in lines[0]
    assert "Requested only: adjudication/brief" in lines[1]
    assert "Review actual: reconciliation/forwarded_message" in lines[1]
    assert "signed amendment" in lines[1]
    assert "Must not be repeated" not in "\n".join(lines)
    assert len(read_prior_storylines(tmp_path, "A", tmp_path / "self")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("model_adds_hint", [False, True])
async def test_plan_persists_host_target_but_keeps_model_schema_strict(tmp_path, model_adds_hint):
    generator = _coverage_generator(tmp_path)
    generator.plan_agent = SimpleNamespace(name="PlanAgent")
    generator.tool_manager = SimpleNamespace(servers=["A", "B"], filter_tools=lambda _envs: [])
    generator._target_env = "A"
    generator._planning_catalog = lambda _chain: "Only supported desk tools are available."
    generator.query_gen = SimpleNamespace(task_folder=lambda _chain: generator.batch_folder)
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path), id="chain", planning_envs=["A", "B"])
    _save_quality_plan(tmp_path / "earlier", env="B", situation="A conflicting total needs reconciliation.")
    authored = {"persona": "An authorized operator.", "scenario": "Routine desk work.", "phases": [{
        "at": "2026-08-22T09:00:00Z", "event": "A new request arrives.",
        "situation": "The requested change remains undone.", "envs": ["A"],
    }]}
    prompts = []

    async def stage(*_args, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        persisted = json.loads((generator.batch_folder / "plan.json").read_text())
        assert persisted["quality_target"] == chain.plan["quality_target"]
        assert "phases" not in persisted  # Reservation preceded model-authored lifecycle work.
        result = deepcopy(authored)
        if model_adds_hint:
            result["quality_target"] = dict(chain.plan["quality_target"])
        return {"plan": result}

    generator._run_stage = stage
    call = ScenGen._plan_scenario.__wrapped__
    context = ScenGenContext(generator.config, "batch")
    if model_adds_hint:
        with pytest.raises(AssertionError, match="exactly persona, scenario, and phases"):
            await call(generator, chain, context=context)
        assert not chain.scenarios
    else:
        await call(generator, chain, context=context)
        saved = json.loads((generator.batch_folder / "plan.json").read_text())
        assert set(chain.plan) == {"persona", "scenario", "phases", "quality_target"}
        assert saved["quality_target"] == chain.plan["quality_target"]
        assert chain.plan["phases"] == authored["phases"]
        assert chain.envs == ["A"]
    assert json.dumps(chain.plan["quality_target"]) in prompts[0]
    assert "other ecosystems" in prompts[0] and "conflicting total" in prompts[0]
    assert "not merely different names or employers" in prompts[0]
    assert "Do not force an unsupported family" in prompts[0]


def test_quality_history_reads_only_32_newest_small_summaries(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    quality = {"family": "routine_execution", "presentation": "short_request"}
    for index in range(35):
        folder = tmp_path / f"batch_{index:04d}"
        _save_quality_plan(folder, quality, outcome="completed")
        _save_review_quality(folder, quality)
        os.utime(folder / "run.json", (index, index))
    # Old large artifacts are not a fallback for missing compact assessment summaries.
    legacy = tmp_path / "legacy"
    _save_quality_plan(legacy, quality, outcome="completed")
    (legacy / "phase_1").mkdir()
    (legacy / "phase_1" / "construction.json").write_text(json.dumps({
        "construction": {"judges": {"review": {"items": {"quality": quality}}}},
    }))
    (legacy / "lifecycle.json").write_text("not needed")
    read_text = Path.read_text
    summaries = []

    def bounded_read(path, *args, **kwargs):
        assert path.name not in {"construction.json", "task.json", "lifecycle.json"}
        if path.name == "run.json":
            summaries.append(path.parent.name)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", bounded_read)
    counts = read_quality_coverage(tmp_path)
    cell = (quality["family"], quality["presentation"])
    assert counts["planned"] == {cell: 36}
    assert counts["actual"] == {cell: 32}
    assert not counts["pending"]
    assert set(summaries) == {f"batch_{index:04d}" for index in range(3, 35)}
    assert len(summaries) == 32


def test_quality_sampler_balances_marginals_before_unused_pairs(tmp_path):
    family = next(iter(TASK_FAMILIES))
    presentation = next(iter(REQUEST_STYLES))
    history = tmp_path / "history"
    history.mkdir()
    # One heavily represented family has unused pairs. Filling those pairs would
    # worsen its marginal despite every other family's modest actual coverage.
    actual = [{"family": family, "presentation": presentation, "count": 100}]
    actual += [
        {"family": other, "presentation": style, "count": 1}
        for other in TASK_FAMILIES if other != family for style in REQUEST_STYLES
    ]
    (history / "run.json").write_text(json.dumps({"quality": {"actual": actual}}))

    generator = _coverage_generator(tmp_path)
    target = generator._reserve_quality_target(SimpleNamespace(plan={}))

    assert target["family"] != family
    assert target["presentation"] != presentation
    assert json.loads((generator.batch_folder / "plan.json").read_text())["quality_target"] == target


@pytest.mark.asyncio
async def test_production_interruption_releases_coverage_and_restart_reuses_target(tmp_path, monkeypatch):
    generator = _coverage_generator(tmp_path / "isolated")
    query_config = QueryGenConfig(save_folder=generator.batch_folder.parent, log_folder=tmp_path / "query_logs")

    async def no_logs():
        pass

    generator.query_gen = SimpleNamespace(
        config=query_config, _task_folders={}, dump_pending_logs=no_logs,
        grade_gen=SimpleNamespace(config=SimpleNamespace(log_folder=tmp_path / "grade_logs"),
                                  dump_pending_logs=no_logs),
    )
    generator.query_gen.use_task_folder = lambda chain_id, folder: generator.query_gen._task_folders.update({chain_id: folder})
    generator.logger = SimpleNamespace(task_logs={}, logger=SimpleNamespace(info=lambda *_args: None))
    generator.context_manager = SimpleNamespace(close_session=lambda _id: None)
    generator.tool_manager = SimpleNamespace(builtin_servers=[])
    generator.dump_pending_logs = no_logs
    generator._validate_setup = lambda: None
    monkeypatch.setattr("src.gen.scen_gen.load_ecosystems", lambda _path: {})
    monkeypatch.setattr("src.gen.scen_gen.save_environment_snapshots", lambda *_args: {})

    async def prepare(_context, _registry):
        generator.ecosystem = {"environments": ["A"]}
        generator._first_target = "A"

    generator._prepare_ecosystem = prepare
    targets = []

    async def interrupt(_context, chain):
        target = chain.plan["quality_target"]
        targets.append(target)
        assert json.loads((generator.batch_folder / "plan.json").read_text())["quality_target"] == target
        assert read_quality_coverage(generator.batch_folder.parent)["pending"] == {
            (target["family"], target["presentation"]): 1,
        }
        raise asyncio.CancelledError

    generator._run_batch = interrupt
    for _ in range(2):
        with pytest.raises(asyncio.CancelledError):
            await generator.gen()
        assert json.loads((generator.batch_folder / "status.json").read_text())["outcome"] == "interrupted"
        coverage = read_quality_coverage(generator.batch_folder.parent)
        assert not coverage["actual"] and not coverage["pending"]
        assert sum(coverage["planned"].values()) == 1
    assert targets[0] == targets[1]


def test_prior_storylines_parse_only_recent_plans_and_keep_target_mix(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    for index in range(40):
        folder = tmp_path / f"batch_{index:04d}"
        _save_quality_plan(folder, env="A" if index % 2 else "B", event=f"Distinct event {index}.")
        os.utime(folder / "plan.json", (index + 1, index + 1))
    read_text = Path.read_text
    plans = []

    def bounded_read(path, *args, **kwargs):
        if path.name == "plan.json":
            assert int(path.parent.name.removeprefix("batch_")) >= 8
            plans.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", bounded_read)
    lines = read_prior_storylines(tmp_path, "A", tmp_path / "current", include_recent=True)

    assert len(plans) == 32
    assert len(lines) == 8
    assert sum("Environments: A" in line for line in lines) == 4
    assert sum("Environments: B" in line for line in lines) == 4
    assert "Distinct event 39." in lines[0]


@pytest.mark.parametrize("pointer", ["/E/rows/1", "/E/rows/-1", "/E/rows/0/value/child"])
def test_manifest_pointer_errors_do_not_establish_absent_records(pointer):
    from src.gen.scen_gen import _seed_manifest

    state = {"E": {"rows": [{"id": "1", "value": 7}, {"id": "2", "value": 8}]}}
    before = deepcopy(state)
    kept, dropped = _seed_manifest([{"claim": "The record is missing", "absent": [pointer]}], state)

    assert kept == []
    assert len(dropped) == 1 and dropped[0]["problems"]
    assert state == before


def test_manifest_retains_real_absence_and_refreshes_saved_readback():
    from src.gen.scen_gen import _seed_manifest

    state = {"E": {"rows": [{"id": "R1", "status": "current"}], "receipts": {}}}
    kept, dropped = _seed_manifest([
        {"claim": "A stale private label", "paths": ["/E/rows/R1/status"],
         "resolved": ['/E/rows/R1/status = "superseded"']},
        {"claim": "A receipt is not imported", "absent": ["/E/receipts/new/source_id"]},
        {"claim": "No later row", "absent": ["/E/rows/R2", "/E/rows/5"]},
    ], state)

    assert dropped == []
    assert kept[0]["resolved"] == ['/E/rows/R1/status = "current"']
    assert kept[1]["resolved"] == ["/E/receipts/new/source_id = absent"]
    assert kept[2]["resolved"] == ["/E/rows/R2 = absent", "/E/rows/5 = absent"]


def test_quality_coverage_keeps_qualified_subset_separate_and_unknown_uncredited(tmp_path):
    target = {"family": "diagnosis_recovery", "presentation": "problem_report"}
    actual = {"family": "routine_execution", "presentation": "brief"}
    folder = tmp_path / "completed"
    _save_quality_plan(folder, target, outcome="completed")
    rows = [{**actual, "count": 3, "qualified": 1}]
    rows += [{**actual, "count": 1, "qualified": invalid} for invalid in (None, True, -1, 2, "1")]
    rows.append({**actual, "count": 1})  # Legacy summaries do not imply qualification.
    (folder / "run.json").write_text(json.dumps({"quality": {"actual": rows}}))

    counts = read_quality_coverage(tmp_path)

    assert counts["planned"] == {(target["family"], target["presentation"]): 1}
    assert counts["actual"] == {(actual["family"], actual["presentation"]): 9}
    assert counts["qualified"] == {(actual["family"], actual["presentation"]): 1}
    assert not counts["pending"]


@pytest.mark.parametrize("older_summary", [False, True])
def test_prior_examples_prefer_related_capabilities_and_show_evidenced_selected_work(tmp_path, older_summary):
    import os

    for name, env, modified in (("target", "A", 1), ("related", "B", 2), ("unrelated", "C", 3)):
        folder = tmp_path / name
        _save_quality_plan(folder, env=env, event=f"{name} event", outcome="completed")
        os.utime(folder / "plan.json", (modified, modified))
    quality = {"family": "planning_allocation", "presentation": "brief"}
    (tmp_path / "related" / "run.json").write_text(json.dumps({"quality": {
        "actual": [{**quality, "count": 2, "qualified": 1}],
        "examples": [{**quality, "goal": "Reallocate eligible stock after quarantine", "qualified": False,
                      "decisions": [{"decision": "Reserve the longer-lived lot for the later deadline",
                                     "evidence": "Public required-by dates and lot expiry; allocation call used the eligible lot"}]}],
    }}))
    if older_summary:
        # A relevant selected plan keeps its actual work even when other run summaries are newer.
        os.utime(tmp_path / "related" / "run.json", (1, 1))
        for index in range(32):
            folder = tmp_path / f"newer_summary_{index}"
            folder.mkdir()
            (folder / "run.json").write_text("{}")

    lines = read_prior_storylines(tmp_path, "A", tmp_path / "self", limit=2,
                                 include_recent=True, related_envs=["A", "B"])
    report = "\n".join(lines)

    assert "target event" in report and "related event" in report and "unrelated event" not in report
    assert "Reallocate eligible stock after quarantine" in report
    assert "Reserve the longer-lived lot" in report and "Public required-by dates" in report
    assert "2 phases; 1 grader-qualified" in report and "not grader-qualified" in report


@pytest.mark.parametrize("decisions", [
    None,
    [{"decision": "Unsupported selection", "evidence": ""}],
    [{"decision": "Unsupported selection", "evidence": "   "}],
    [{"decision": "Unsupported selection", "evidence": "public result", "leak": "supplied answer"}],
    [{"decision": "", "evidence": "public result"}],
])
def test_prior_examples_do_not_credit_missing_or_leaked_decision_evidence(tmp_path, decisions):
    folder = tmp_path / "routine"
    _save_quality_plan(folder, outcome="completed")
    quality = {"family": "routine_execution", "presentation": "short_request"}
    (folder / "run.json").write_text(json.dumps({"quality": {
        "actual": [{**quality, "count": 1, "qualified": 1}],
        "examples": [{**quality, "goal": "Record the supplied expert observation", "qualified": True,
                      "decisions": decisions}],
    }}))

    report = "\n".join(read_prior_storylines(tmp_path, "A", tmp_path / "self", include_recent=True))

    assert "Record the supplied expert observation" in report
    assert "Unsupported selection" not in report
    assert "No evidenced residual decision recorded" in report
    assert read_quality_coverage(tmp_path)["qualified"] == {("routine_execution", "short_request"): 1}


@pytest.mark.parametrize("record", [[], None, {"quality": []}, {"quality": {"actual": [None, []]}}])
def test_malformed_compact_coverage_does_not_invent_reviewed_work(tmp_path, record):
    folder = tmp_path / "malformed_summary"
    _save_quality_plan(folder, outcome="completed")
    (folder / "run.json").write_text(json.dumps(record))

    coverage = read_quality_coverage(tmp_path)

    assert not coverage["actual"] and not coverage["qualified"]


def test_reserve_quality_target_damps_followup_presentation_across_sibling_plans(tmp_path):
    """Repeated sibling plans reserving follow_up must damp followup_presentation so phase 2+ voices rotate."""
    from src.gen.scen_gen import ScenGen, ScenGenConfig

    for idx in range(4):
        sibling = tmp_path / f"batch_{idx:04d}"
        sibling.mkdir()
        (sibling / "plan.json").write_text(json.dumps({
            "quality_target": {
                "family": "adjudication", "presentation": "brief",
                "followup_presentation": "follow_up", "archetype": "policy_triage",
            }
        }))
    target_dir = tmp_path / "batch_0004"
    target_dir.mkdir()
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(seed=303)
    gen.batch_folder = target_dir
    chain = SimpleNamespace(plan={})
    qt = gen._reserve_quality_target(chain)
    assert qt["presentation"] != "follow_up"
    assert qt["followup_presentation"] != "follow_up"
    assert qt["followup_presentation"] != qt["presentation"]


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [False, True])
async def test_seed_hash_calculators_preserve_exact_utf8_and_canonical_json(ensure_ascii):
    import hashlib
    from agents.tool_context import ToolContext
    from src.gen.scen_gen import hash_seed_json, hash_seed_text

    value = {"z": "é@example.org", "a": [2, 1]}
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=ensure_ascii)
    arguments = json.dumps({"json_text": json.dumps(value, indent=2), "ensure_ascii": ensure_ascii})
    digest = await hash_seed_json.on_invoke_tool(ToolContext(
        context=None, tool_name=hash_seed_json.name, tool_call_id="json", tool_arguments=arguments), arguments)
    assert digest == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    text = "é@example.org\n"
    arguments = json.dumps({"text": text})
    receipt = await hash_seed_text.on_invoke_tool(ToolContext(
        context=None, tool_name=hash_seed_text.name, tool_call_id="text", tool_arguments=arguments), arguments)
    assert receipt == {"text": text, "encoding": "utf-8", "byte_size": 15,
                       "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    assert receipt["sha256"] != hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def test_plan_preserves_literal_public_input_without_claiming_state_changes(tmp_path):
    from dataclasses import asdict
    from src.gen.query_gen.query import load_phase

    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path)
    generator.tool_manager = SimpleNamespace(servers=["TableBook"])
    chain = SimpleNamespace(planning_envs=["TableBook"])
    message = "Our party is now nine, not six. Contact: DeeAnne Avery.\nKeep the 20:45 seating.\n"
    phases = generator._load_phases(chain, [{
        "at": "2026-07-22T15:30:00Z", "event": "The organizer supplies a correction.",
        "situation": "The desk still holds the actual preceding outcome; nothing in this message is processed.",
        "envs": ["TableBook"], "public_input": message,
    }])
    assert phases[0].event.public_input == message
    assert load_phase(asdict(phases[0])).event.public_input == message


@pytest.mark.parametrize("public_input", [None, True, [], {}, " \n"])
def test_plan_rejects_unusable_public_input_as_a_correctable_output_error(tmp_path, public_input):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path)
    generator.tool_manager = SimpleNamespace(servers=["A"])
    with pytest.raises(AssertionError, match="public_input"):
        generator._load_phases(SimpleNamespace(planning_envs=["A"]), [{
            "at": "2026-07-22T15:30:00Z", "event": "A correction arrives.",
            "situation": "No work completed.", "envs": ["A"], "public_input": public_input,
        }])


@pytest.mark.parametrize("situation", [
    "A routine exact source transformation is pending; no residual choice is needed.",
    "Two feasible staffing schedules compete under a public capacity and deadline rule.",
    "New archivist evidence resolves a previously ambiguous source identity; correction is pending.",
])
def test_existing_plan_parser_preserves_literal_public_input_and_has_no_topology_quota(situation):
    generator = object.__new__(ScenGen)
    generator.config = SimpleNamespace(max_phases=3, max_lifecycle_envs=8)
    generator.tool_manager = SimpleNamespace(servers=["Workspace"])
    chain = SimpleNamespace(planning_envs=["Workspace"], plan={"quality_target": {"family": "adjudication"}})
    literal = "  Signed source for Zoë\r\nExact body: e\u0301,東京\nRecord the outcome and deliver it to the named recipient.\n"
    phases = generator._load_phases(chain, [{
        "at": "2026-07-20T22:00:00Z", "event": "A complete attributed source arrives.",
        "situation": situation, "envs": ["Workspace"], "public_input": literal,
    }])
    generator._validate_ladder(phases, start_time=phases[0].event.scheduled_at)
    # Structural parsing is not a claim that Workspace can deliver this request.
    assert phases[0].event.public_input == literal
    assert phases[0].event.situation == situation
    assert phases[0].envs == ["Workspace"]
