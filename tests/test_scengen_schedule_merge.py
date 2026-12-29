"""S2-B host schedule boundaries and examples; no model-quality claims."""
from copy import deepcopy
from dataclasses import asdict, replace
import importlib
import json
import random
from types import SimpleNamespace

import pytest

from scripts.gen import run_gen
from src.gen.query_gen import QueryGen
from src.gen.query_gen.query import Event, Phase, Scenario
from src.gen.query_gen.writing import (
    DEFAULT_WRITING_WEIGHTS, annotate_writing_plan, opening_writing_schedules,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig, get_plan_agent_instructions
from src.gen.scen_gen.goals import DEFAULT_GOAL_WEIGHTS, GOAL_KINDS, allocate_goals
from test_run_gen_artifacts import runner


def _schedule(*, enabled=True, **changes):
    return {"enabled": enabled, "goal_kind": "retrieve_explain" if enabled else None,
            "seed": 17, "index": 2, "count": 7, "weights": dict(DEFAULT_GOAL_WEIGHTS),
            "policy": "opening_phase", **changes}


@pytest.mark.parametrize("schedule", [[], "goal", 1, True, {}])
def test_goal_schedule_requires_complete_object(tmp_path, schedule):
    with pytest.raises(ValueError, match="goal_schedule|goal_weights"):
        ScenGenConfig(log_folder=tmp_path, goal_schedule=schedule)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("field", list(_schedule()))
def test_goal_schedule_rejects_missing_metadata(tmp_path, enabled, field):
    schedule = _schedule(enabled=enabled)
    del schedule[field]
    with pytest.raises(ValueError, match="goal_schedule|goal_weights"):
        ScenGenConfig(log_folder=tmp_path, goal_diversity_enabled=enabled, goal_schedule=schedule)


@pytest.mark.parametrize("changes", [
    {"enabled": 1}, {"enabled": "true"}, {"enabled": False},
    {"goal_kind": None}, {"goal_kind": "unknown"}, {"goal_kind": []},
    {"seed": None}, {"seed": True}, {"seed": "17"}, {"seed": 17.0},
    {"index": -1}, {"index": 7}, {"index": True}, {"index": 2.0}, {"index": "2"},
    {"count": 0}, {"count": -1}, {"count": True}, {"count": 7.0}, {"count": "7"},
    {"weights": {}}, {"weights": {**DEFAULT_GOAL_WEIGHTS, "audit_correct": 19}},
    {"weights": {**DEFAULT_GOAL_WEIGHTS, "audit_correct": 20.0}},
    {"policy": None}, {"policy": "adaptive"},
])
def test_goal_schedule_rejects_invalid_metadata(tmp_path, changes):
    with pytest.raises(ValueError, match="goal_schedule|goal_weights"):
        ScenGenConfig(log_folder=tmp_path, goal_schedule=_schedule(**changes))


def test_schedule_owned_goal_weights_reject_bool_equal_to_config(tmp_path):
    weights = dict(zip(GOAL_KINDS, (1, 19, 20, 20, 20)))
    schedule = _schedule(weights={**weights, "audit_correct": True})
    assert schedule["weights"] == weights
    with pytest.raises(ValueError, match="goal_weights"):
        ScenGenConfig(log_folder=tmp_path, goal_weights=weights, goal_schedule=schedule)


@pytest.mark.parametrize("seed", [True, "17", 17.0])
def test_goal_source_seed_rejects_nonintegers_before_schedule_creation(tmp_path, seed):
    with pytest.raises(ValueError, match="seed"):
        ScenGenConfig(log_folder=tmp_path, seed=seed)


@pytest.mark.parametrize("enabled", [False, True])
def test_valid_schedule_keeps_run_seed_and_explicit_assignment(tmp_path, enabled):
    schedule = _schedule(enabled=enabled)
    config = ScenGenConfig(log_folder=tmp_path, seed=999, goal_diversity_enabled=enabled,
                           goal_schedule=schedule)
    assert config.goal_schedule == schedule
    assert replace(config, seed=1000).goal_schedule == schedule
    if enabled:
        # A custom registered assignment is accepted; metadata validation is not reallocation.
        other = next(kind for kind in GOAL_KINDS if kind != allocate_goals(7, DEFAULT_GOAL_WEIGHTS, 17)[2])
        assert replace(config, goal_schedule={**schedule, "goal_kind": other}).goal_schedule["goal_kind"] == other
    else:
        with pytest.raises(ValueError, match="goal_schedule"):
            replace(config, goal_schedule={**schedule, "goal_kind": "retrieve_explain"})


@pytest.mark.parametrize("bad_weight", [40.0, True])
def test_writing_schedule_rejects_numerically_equal_bad_weights_before_plan(tmp_path, bad_weight):
    weights = deepcopy(DEFAULT_WRITING_WEIGHTS)
    if bad_weight is True:
        weights["length"] = {"short": 1, "medium": 79, "detailed": 20}
    schedule = opening_writing_schedules(1, weights, 29)[0]
    schedule["weights"]["length"]["short"] = bad_weight
    assert schedule["weights"] == weights  # Plain dict equality is insufficient.
    # The old boundary accepted this, then the actual Plan annotation failed even with no suffix.
    with pytest.raises(ValueError, match="writing_weights"):
        annotate_writing_plan([Phase(id="phase_1")], {"phases": [{}]}, schedule)
    with pytest.raises(ValueError, match="writing_weights"):
        ScenGenConfig(log_folder=tmp_path, writing_seed=29, writing_weights=weights,
                      writing_schedule=schedule)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("scheduled", [False, True])
@pytest.mark.parametrize("max_phases", [1, 3])
@pytest.mark.parametrize("cap", [1, 2, 8])
def test_rendered_plan_example_passes_real_phase_and_ladder_validation(
    tmp_path, enabled, scheduled, max_phases, cap,
):
    config = ScenGenConfig(log_folder=tmp_path, goal_diversity_enabled=enabled,
                           goal_schedule=_schedule(enabled=enabled) if scheduled else None,
                           max_phases=max_phases, max_lifecycle_envs=cap)
    original = asdict(config)
    rng_state = random.getstate()
    prompt = get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None)
    example = json.loads(prompt.split("<plan>\n", 1)[1].split("\n</plan>", 1)[0])
    names = ["EnvName", "AnotherEnv", "ThirdEnv"][:cap]
    gen = object.__new__(ScenGen)
    gen.config = config
    gen.tool_manager = SimpleNamespace(servers=names)
    phases = gen._load_phases(SimpleNamespace(planning_envs=names), example["phases"])
    gen._validate_ladder(phases, start_time=phases[0].event.scheduled_at)
    assert len(phases) == (1 if max_phases == 1 else 2)
    for raw in example["phases"]:
        assert set(raw) == {"at", "event", "situation", "envs"} | (
            {"goal_kind", "goal_dependencies"} if enabled else set())
        if enabled:
            assert raw["goal_kind"] in GOAL_KINDS
            assert set(raw["goal_dependencies"]) <= set(raw["envs"])
            assert len(raw["goal_dependencies"]) == min(2, len(raw["envs"]))
    if enabled and scheduled:
        assert phases[0].goal_kind == config.goal_schedule["goal_kind"]
    assert asdict(config) == original
    assert random.getstate() == rng_state
    assert get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None) == prompt


def test_legacy_schema_only_helper_without_schedule_remains_supported(tmp_path):
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(log_folder=tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["A", "B"])
    raw = {"at": "2026-08-04T13:00:00Z", "event": "New evidence arrives.",
           "situation": "Public records disagree.", "envs": ["A", "B"]}
    phases = gen._load_phases(SimpleNamespace(planning_envs=["A", "B"]), [raw])
    assert phases[0].goal_kind is None and phases[0].goal_dependencies == {}


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("seed", [17, -17, None])
def test_direct_scengen_generated_schedule_survives_config_revalidation(tmp_path, monkeypatch, enabled, seed):
    module = importlib.import_module("src.gen.scen_gen")
    monkeypatch.setattr(module, "ToolManager", lambda *args: object())
    monkeypatch.setattr(module, "QueryGen", lambda *args, **kwargs: SimpleNamespace(
        logger=SimpleNamespace(task_logs={})))

    def initialize(gen, config):
        gen.config = config
        gen.logger = SimpleNamespace(task_logs={})

    monkeypatch.setattr(module.Gen, "__init__", initialize)
    config = ScenGenConfig(log_folder=tmp_path, seed=seed, writing_seed=29,
                           goal_diversity_enabled=enabled)
    ScenGen(config, None, None, batch_folder=tmp_path)
    resolved_seed = config.goal_schedule["seed"]
    assert type(resolved_seed) is int
    assert seed is None or resolved_seed == seed
    assert config.goal_schedule == _schedule(enabled=enabled, seed=resolved_seed, index=0, count=1,
        goal_kind=allocate_goals(1, DEFAULT_GOAL_WEIGHTS, resolved_seed, enabled=enabled)[0])
    assert replace(config, seed=18).goal_schedule == config.goal_schedule


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("concurrency", [1, 3])
async def test_runner_injects_seven_frozen_goal_and_writing_slots(runner, enabled, concurrency):
    runner.args.num_batches = 7
    runner.args.concurrency = concurrency
    runner.args.seed = 72
    runner.args.writing_seed = 29
    runner.args.goal_diversity_enabled = enabled
    runner.args.writing_diversity_enabled = enabled
    await run_gen.run_scengen(runner.args)
    configs = sorted((gen.config for gen in runner.created), key=lambda config: config.goal_schedule["index"])
    assert len(configs) == 7
    assert [config.seed for config in configs] == [run_gen._batch_seed(72, i) for i in range(7)]
    assert [config.goal_schedule["goal_kind"] for config in configs] == allocate_goals(
        7, DEFAULT_GOAL_WEIGHTS, 72, enabled=enabled)
    assert [config.writing_schedule for config in configs] == opening_writing_schedules(
        7, DEFAULT_WRITING_WEIGHTS, 29, enabled=enabled)
    for gen in runner.created:
        saved = json.loads((gen.folder / "run.json").read_text())["configs"]["ScenGenConfig"]
        assert saved["goal_schedule"] == gen.config.goal_schedule
        assert saved["writing_schedule"] == gen.config.writing_schedule
        assert gen.config.goal_schedule["seed"] == 72
        assert gen.config.goal_schedule["count"] == 7


@pytest.mark.parametrize("legacy", [False, True])
def test_resume_restores_phase_labels_without_rescheduling(legacy):
    phase = Phase(id="phase_1", envs=["A"], event=Event(
        scheduled_at="2026-08-04T13:00:00Z", description="New evidence arrives."),
        goal_kind="retrieve_explain", goal_dependencies={"A": "Public evidence"})
    plan = {"phases": [{"envs": ["A"]}], "goal_schedule": _schedule()}
    annotate_writing_plan([phase], plan, opening_writing_schedules(7, DEFAULT_WRITING_WEIGHTS, 29)[2])
    scenario = asdict(Scenario(phases=[phase], start_time=phase.event.scheduled_at,
                              state={"A": {}}, seed_receipt={"status": "seeded"}))
    if legacy:
        plan = {"phases": [{"envs": ["A"]}]}
        for name in ("goal_kind", "goal_dependencies", "writing_style"):
            scenario["phases"][0].pop(name)
    checkpoint = {"envs": ["A"], "plan": plan, "scenarios": [scenario]}
    original = deepcopy(checkpoint)
    gen, context = object.__new__(QueryGen), SimpleNamespace()
    gen._restore_checkpoint(context, checkpoint, None)
    restored = context.scenarios[0].phases[0]
    assert context.plan == plan and checkpoint == original
    assert restored.goal_kind == (None if legacy else phase.goal_kind)
    assert restored.goal_dependencies == ({} if legacy else phase.goal_dependencies)
    assert restored.writing_style == (None if legacy else phase.writing_style)
