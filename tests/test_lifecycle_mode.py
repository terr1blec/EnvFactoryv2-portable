import json
import logging
from dataclasses import asdict
from types import MethodType, SimpleNamespace

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.prompts import (
    DESIGN_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT,
    PROPOSE_AGENT_PROMPT,
)
from src.gen.query_gen.query import (
    Attempt,
    Event,
    Phase,
    Scenario,
    Task,
    load_scenario,
    render_ladder,
    validate_scenario_progress,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext
from src.gen.scen_gen import get_plan_agent_instructions
from src.gen.scen_gen.prompts import SEED_AGENT_PROMPT


class FakeToolManager:
    servers = ["EnvA", "EnvB", "EnvC"]
    builtin_servers = []
    _servers = {env: {"path": f"{env}.py", "source_code": f"class {env}: ...\n".encode()} for env in servers}

    @staticmethod
    def default_world(env):
        return {}

    @staticmethod
    def authoring_policy(env):
        return {"seed": [], "advance": ["/events"]}

    @staticmethod
    def filter_tools(envs):
        return [{"name": f"{env}_tool"} for env in envs]

    @staticmethod
    def get_config_schema(envs):
        assert mode == "Python"
        return "\n".join(f"## {env}\nclass {env}Row: ..." for env in envs)


def _phase(id_, envs=None, status="pending", scheduled_at="2026-08-30T09:00:00"):
    return Phase(
        id=id_,
        event=Event(
            description=f"The world is ready for {id_}.",
            scheduled_at=scheduled_at,
        ),
        envs=envs or [],
        status=status,
    )


def _ladder(statuses=("pending", "pending", "pending", "pending")):
    ids = ["research", "order", "receive", "review"]
    event_times = [
        "2026-08-30T09:00:00",
        "2026-08-31T09:00:00",
        "2026-09-01T09:00:00",
        "2026-09-02T09:00:00",
    ]
    phases = [
        _phase(ids[0], ["EnvA"], statuses[0], event_times[0]),
        _phase(ids[1], ["EnvA"], statuses[1], event_times[1]),
        _phase(ids[2], ["EnvA", "EnvB"], statuses[2], event_times[2]),
        _phase(ids[3], ["EnvA", "EnvB", "EnvC"], statuses[3], event_times[3]),
    ]
    return Scenario(
        narrative="The opening moment.",
        start_time="2026-08-30T09:00:00",
        phases=phases,
        state={"EnvA": {}},
    )


def _scen_gen(tmp_path, **config):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario", **config)
    generator.tool_manager = FakeToolManager()
    generator._target_env = None
    generator.logger = SimpleNamespace(logger=logging.getLogger("test_lifecycle"), logs={})
    return generator


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

def test_scenario_round_trips_phase_events():
    scenario = _ladder()
    loaded = load_scenario(asdict(scenario))

    assert [phase.event.scheduled_at for phase in loaded.phases] == [
        "2026-08-30T09:00:00",
        "2026-08-31T09:00:00",
        "2026-09-01T09:00:00",
        "2026-09-02T09:00:00",
    ]


def test_scenario_requires_current_phase_ladder():
    with pytest.raises(ValueError, match="Scenario checkpoint must contain"):
        load_scenario({"narrative": "Old.", "todo_list": [{"id": "a", "goal": "A."}]})


def test_render_ladder_marks_done_now_future():
    scenario = _ladder(statuses=("done", "pending", "pending", "pending"))
    rendered = render_ladder(scenario)
    lines = rendered.splitlines()

    assert lines[0].startswith("[done]    research")
    assert lines[1].startswith(">> NOW    order")
    assert lines[2].startswith("[future]  receive")
    assert lines[3].startswith("[future]  review")


# ---------------------------------------------------------------------------
# ScenGen admission gate
# ---------------------------------------------------------------------------

def test_ladder_validation_accepts_a_valid_ladder(tmp_path):
    scenario = _ladder()
    _scen_gen(tmp_path)._validate_ladder(
        scenario.phases,
        start_time=scenario.start_time,
    )


def test_ladder_validation_accepts_a_single_phase(tmp_path):
    scenario = _ladder()
    scenario.phases = scenario.phases[:1]

    _scen_gen(tmp_path, max_phases=1)._validate_ladder(
        scenario.phases,
        start_time=scenario.start_time,
    )
    validate_scenario_progress(scenario)


def test_ladder_validation_rejects_environment_removal(tmp_path):
    scenario = _ladder()
    scenario.phases[2].envs = ["EnvB"]

    with pytest.raises(AssertionError, match="monotonically"):
        _scen_gen(tmp_path)._validate_ladder(
            scenario.phases,
            start_time=scenario.start_time,
        )


@pytest.mark.parametrize("max_phases", [0, 5])
def test_max_phases_remains_bounded(tmp_path, max_phases):
    with pytest.raises(ValueError, match="1 <= max_phases <= 4"):
        ScenGenConfig(
            log_folder=tmp_path / "scenario",
            max_phases=max_phases,
        )


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda s: [], "1-4 phases"),
    ],
)
def test_ladder_validation_rejects_bad_ladders(tmp_path, mutate, message):
    phases = mutate(_ladder().phases)
    with pytest.raises(AssertionError, match=message):
        _scen_gen(tmp_path)._validate_ladder(phases)


def test_ladder_validation_rejects_missing_event_description(tmp_path):
    scenario = _ladder()
    scenario.phases[1].event.description = ""
    with pytest.raises(AssertionError, match="Event description"):
        _scen_gen(tmp_path)._validate_ladder(
            scenario.phases,
            start_time=scenario.start_time,
        )


def test_ladder_validation_orders_event_time_by_phase(tmp_path):
    scenario = _ladder()
    scenario.phases[1].event.scheduled_at = "2026-09-02T09:00:00"
    scenario.phases[2].event.scheduled_at = "2026-09-01T09:00:00"

    with pytest.raises(AssertionError, match="later than"):
        _scen_gen(tmp_path)._validate_ladder(
            scenario.phases,
            start_time=scenario.start_time,
        )
    with pytest.raises(ValueError, match="later than"):
        load_scenario(asdict(scenario))


def test_ladder_validation_enforces_env_union_cap(tmp_path):
    generator = _scen_gen(tmp_path, max_lifecycle_envs=2)
    with pytest.raises(AssertionError, match="distinct environments"):
        generator._validate_ladder(_ladder().phases)


@pytest.mark.asyncio
async def test_plan_sets_cumulative_boundary_events(tmp_path, monkeypatch):
    generator = _scen_gen(
        tmp_path,
        environment_config_path=tmp_path / "envs.json",
        sketch_folder=tmp_path,
    )
    generator.context_manager = GenContextManager()
    generator.plan_agent = SimpleNamespace(name="PlanAgent")
    generator.tool_manager = FakeToolManager()
    generator.tool_manager.servers = ["EnvA", "EnvB"]
    generator.query_gen = SimpleNamespace(task_folder=lambda chain: tmp_path)
    captured = {}

    async def fake_run_agent(self, agent, *, input, session, **kwargs):
        captured["prompt"] = input
        return object()

    async def fake_log(self, **kwargs):
        return {
            "plan": {
                "persona": "An operator ordering a sample.",
                "scenario": "The opening moment.",
                "phases": [
                    {
                        "at": "2026-08-30T09:00:00",
                        "envs": ["EnvA"],
                        "event": "Research can begin.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-08-31T09:00:00",
                        "envs": ["EnvA"],
                        "event": "The shortlist is ready.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-09-01T09:00:00",
                        "envs": ["EnvA", "EnvB"],
                        "event": "The ordered sample arrives.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-09-02T09:00:00",
                        "envs": ["EnvA", "EnvB"],
                        "event": "The received sample is ready for review.",
                        "situation": "Nothing is processed yet.",
                    },
                ],
            },
        }

    generator._run_agent = MethodType(fake_run_agent, generator)
    generator.log = MethodType(fake_log, generator)
    monkeypatch.setattr(
        "src.gen.scen_gen.load_sketches_from_config",
        lambda *_args, **_kwargs: "EnvA, EnvB",
    )

    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        persona="A careful operator.",
        planning_envs=["EnvA", "EnvB"],
    )
    await generator._plan_scenario(chain, context=ScenGenContext(config=generator.config, id="batch"))

    scenario = chain.current_scenario
    assert scenario.phases[2].event.description == "The ordered sample arrives."
    assert [phase.id for phase in scenario.phases] == [
        "phase_1", "phase_2", "phase_3", "phase_4",
    ]
    assert chain.envs == ["EnvA", "EnvB"]
    assert "Design a realistic persona and lifecycle" in captured["prompt"]
    assert chain.persona == "An operator ordering a sample."
    assert "# Available Boundary Events" not in captured["prompt"]


def test_agent_contracts_are_phase_scoped(tmp_path):
    config = ScenGenConfig(log_folder=tmp_path / "a")
    wrap = SimpleNamespace(context=SimpleNamespace(config=config))

    plan_prompt = get_plan_agent_instructions(wrap, None)
    assert "<plan>" in plan_prompt
    assert '"phases"' in plan_prompt and '"objective"' not in plan_prompt
    assert "<events>" not in plan_prompt
    assert '"event"' in plan_prompt
    assert "Use 1-4 phases" in plan_prompt
    assert "Prefer one phase" in plan_prompt
    assert "8 distinct environments overall" in plan_prompt
    assert "<todo_list>" not in plan_prompt

    assert "complete database states" in SEED_AGENT_PROMPT
    assert "You have no tools" in SEED_AGENT_PROMPT
    assert "do not preserve or patch a default fixture" in SEED_AGENT_PROMPT
    assert "materialize a later phase event" in SEED_AGENT_PROMPT
    assert "<schema>" not in SEED_AGENT_PROMPT

    assert "CURRENT phase" in DESIGN_AGENT_PROMPT
    assert "<query>" not in DESIGN_AGENT_PROMPT
    assert "<proposal>" in PROPOSE_AGENT_PROMPT
    assert "Design fields are immutable" in PROPOSE_AGENT_PROMPT


# ---------------------------------------------------------------------------
# QueryGen adapter
# ---------------------------------------------------------------------------

def _query_gen(tmp_path):
    generator = object.__new__(QueryGen)
    generator.config = QueryGenConfig(save_folder=tmp_path / "query")
    generator.batch_folder = None
    generator._task_folders = {}
    generator.tool_manager = FakeToolManager()
    generator.template = SimpleNamespace(build_system=lambda prompt, tools: prompt)
    generator.logger = SimpleNamespace(logger=logging.getLogger("test_lifecycle"), logs={}, task_logs={})
    generator.context_manager = SimpleNamespace(close_session=lambda id: None)
    generator.lifecycle_runtime = SimpleNamespace(
        validate_event=lambda _event: None,
    )

    async def _no_pending_logs(*_args, **_kwargs):
        return None

    generator.grade_gen = SimpleNamespace(
        dump_log=_no_pending_logs,
        dump_pending_logs=_no_pending_logs,
    )
    return generator


def _lifecycle_context(tmp_path, scenario=None):
    return QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        envs=["EnvA", "EnvB", "EnvC"],
        scenarios=[scenario or _ladder()],
    )


def test_active_envs_unlock_progressively(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path, _ladder(statuses=("done", "done", "pending", "pending")))

    # Unlocked = union of phases[0..current]; the future phase's EnvC stays locked
    assert generator._active_envs(context) == ["EnvA", "EnvB"]

    for item in context.current_scenario.phases:
        item.status = "done"
    assert generator._active_envs(context) == ["EnvA", "EnvB", "EnvC"]

    # Without a planned ladder there is nothing to lock
    bare_context = _lifecycle_context(tmp_path, Scenario())
    assert generator._active_envs(bare_context) == bare_context.envs


@pytest.mark.asyncio
async def test_querygen_enters_only_the_decision_first_controller(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    calls = []

    async def construct(current):
        calls.append("construct")
        current.current_scenario.block_pending("test complete")

    async def terminate(*_args, **_kwargs):
        calls.append("terminate")

    generator.construct = construct
    generator.terminate = terminate

    await generator.gen(context=context)

    assert calls == ["construct", "terminate"]


def test_discard_blocks_the_whole_ladder(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path, _ladder(statuses=("done", "pending", "pending", "pending")))
    context.start_turn()
    task = Task(query="Stuck request.", covered=["order"])
    context.current_turn.tasks.append(task)

    state = generator._discard_turn(context, task, "repair_exhausted")

    scenario = context.current_scenario
    assert state is None
    assert [item.status for item in scenario.phases] == ["done", "skipped", "skipped", "skipped"]
    assert all(
        item.skip_reason.startswith("ladder_blocked:repair_exhausted")
        for item in scenario.phases if item.status == "skipped"
    )
    assert context.current_turn is None


def test_checkpoint_validation_requires_every_phase_entry_event(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    context.current_scenario.phases[1].event.description = ""

    with pytest.raises(ValueError, match="Event description"):
        generator._validate_checkpoint_replay(context.current_scenario)

    context.scenarios[-1] = _ladder()
    generator._validate_checkpoint_replay(context.current_scenario)


def test_committed_turn_advances_ladder_regardless_of_grade_trust(tmp_path):
    scenario = _ladder()
    context = _lifecycle_context(tmp_path, scenario)
    turn = context.start_turn()
    attempt = Attempt(final_state={"EnvA": {"ordered": True}})
    turn.best_task = Task(
        covered=["research"], reference=attempt,
        grade_trustworthy=False,
    )

    committed = context.commit_turn()

    assert committed.best_task.grade_trustworthy is False
    assert scenario.phases[0].status == "done"
    assert scenario.pending_phases[0].id == "order"


# ---------------------------------------------------------------------------
# Resolved lifecycle persistence
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_resolved_context_persists_without_reproposing(tmp_path):
    generator = _query_gen(tmp_path)

    async def fake_dump_log(_id, *_tags):
        return "resolved.json"

    async def fail_construct(_context):
        raise AssertionError("A resolved ladder must never start construction.")

    generator.dump_log = fake_dump_log
    generator.construct = fail_construct

    context = _lifecycle_context(
        tmp_path,
        _ladder(statuses=("skipped", "skipped", "skipped", "skipped")),
    )

    result = await generator.gen(context=context)

    assert result.status == "finalized"
    assert result.outcome == "blocked"
    assert result.error is None
    folder = generator.task_folder(context)
    assert not (tmp_path / "query" / "resolved.json").exists()
    saved = json.loads((folder / "lifecycle.json").read_text(encoding="utf-8"))
    assert saved["status"] == "finalized"
    assert saved["outcome"] == "blocked"
    assert saved["metrics"]["phases_done"] == 0
    assert saved["metrics"]["phases_skipped"] == 4


def test_ladder_validation_rejects_missing_environment(tmp_path):
    phases = _ladder().phases
    phases[1].envs = []
    with pytest.raises(AssertionError, match="grow monotonically"):
        _scen_gen(tmp_path)._validate_ladder(phases)
