from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from fractions import Fraction
from types import SimpleNamespace
import importlib
import json
import random

import pytest

from scripts.gen.run_gen import parser
from src.gen.query_gen.instructions import get_propose_agent_instructions
from src.gen.query_gen.prompts import PROPOSE_AGENT_PROMPT
from src.gen.query_gen.query import Phase, Scenario, Task, load_phase
from src.gen.query_gen.writing import (
    DEFAULT_WRITING_WEIGHTS, ORIGINAL_WRITING_RULE, WRITING_VALUES,
    allocate_writing, annotate_writing_plan, opening_writing_schedules,
    phase_writing_style, render_writing_rules,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.scen_gen.goals import DEFAULT_GOAL_WEIGHTS, allocate_goals


@pytest.mark.parametrize("count", [0, 1, 2, 3, 7, 19, 100])
def test_exact_deterministic_marginal_quotas(count):
    profiles = allocate_writing(count, DEFAULT_WRITING_WEIGHTS, 72)
    assert profiles == allocate_writing(count, DEFAULT_WRITING_WEIGHTS, 72)
    assert len(profiles) == count
    for axis, weights in DEFAULT_WRITING_WEIGHTS.items():
        counts = Counter(profile[axis] for profile in profiles)
        for value, weight in weights.items():
            share = Fraction(count * weight, sum(weights.values()))
            assert counts[value] in {int(share), -(-share.numerator // share.denominator)}
        if count == 100:
            assert counts == weights
    assert allocate_writing(count, DEFAULT_WRITING_WEIGHTS, 72, enabled=False) == [None] * count


def test_two_batch_workers_can_schedule_every_style():
    profiles = [profile for seed in range(100) for profile in allocate_writing(2, DEFAULT_WRITING_WEIGHTS, seed)]
    for axis, weights in DEFAULT_WRITING_WEIGHTS.items():
        assert {profile[axis] for profile in profiles} == set(weights)
    weights = {**DEFAULT_WRITING_WEIGHTS, "form": {"casual": 0, "ticket": 0, "bullets": 0, "forwarded": 100}}
    assert [p["form"] for p in allocate_writing(2, weights, 7)] == ["forwarded", "forwarded"]


def test_axes_goals_and_global_rng_are_independent():
    state = random.getstate()
    goals = allocate_goals(100, DEFAULT_GOAL_WEIGHTS, 19)
    original = allocate_writing(100, DEFAULT_WRITING_WEIGHTS, 72)
    weights = deepcopy(DEFAULT_WRITING_WEIGHTS)
    weights["length"] = {"short": 100, "medium": 0, "detailed": 0}
    changed = allocate_writing(100, weights, 72)
    assert all(profile["length"] == "short" for profile in changed)
    for axis in ("form", "organization", "protection"):
        assert [p[axis] for p in original] == [p[axis] for p in changed]
    assert goals == allocate_goals(100, DEFAULT_GOAL_WEIGHTS, 19)
    assert state == random.getstate()
    assert original != allocate_writing(100, DEFAULT_WRITING_WEIGHTS, 73)
    assert original != allocate_writing(100, DEFAULT_WRITING_WEIGHTS, 72, namespace="batch:0:suffix")


@pytest.mark.parametrize("bad", [-1, 101, True, 0.5, "40"])
def test_invalid_weights_at_config_boundary(tmp_path, bad):
    weights = deepcopy(DEFAULT_WRITING_WEIGHTS)
    weights["length"]["short"] = bad
    with pytest.raises(ValueError, match="writing_weights"):
        ScenGenConfig(log_folder=tmp_path, writing_weights=weights)


@pytest.mark.parametrize("weights", [{}, {**DEFAULT_WRITING_WEIGHTS, "extra": {}},
    {**DEFAULT_WRITING_WEIGHTS, "length": {"short": 0, "medium": 0, "detailed": 0}},
    {**DEFAULT_WRITING_WEIGHTS, "length": {"short": 80, "medium": 40, "detailed": 0}},
    {**DEFAULT_WRITING_WEIGHTS, "length": {"short": 100}}])
def test_invalid_weight_shape(tmp_path, weights):
    with pytest.raises(ValueError):
        ScenGenConfig(log_folder=tmp_path, writing_weights=weights)


@pytest.mark.parametrize("overrides", [{"writing_seed": True}, {"writing_seed": "3"},
    {"writing_diversity_enabled": 1}, {"writing_schedule": {}},
    {"writing_schedule": {"enabled": True, "seed": 3, "index": 1, "count": 1}}])
def test_invalid_config(tmp_path, overrides):
    with pytest.raises(ValueError):
        ScenGenConfig(log_folder=tmp_path, **overrides)


@pytest.mark.parametrize("count", [-1, True, 1.5])
def test_invalid_schedule_count(count):
    with pytest.raises(ValueError):
        allocate_writing(count, DEFAULT_WRITING_WEIGHTS, 1)


def test_phase_load_old_new_and_repair_identity():
    style = allocate_writing(1, DEFAULT_WRITING_WEIGHTS, 3)[0]
    phase = Phase(id="one", status="done", writing_style=style)
    assert load_phase(asdict(phase)) == phase
    old = asdict(phase)
    del old["writing_style"]
    assert load_phase(old).writing_style is None
    other = Phase(id="two", writing_style=allocate_writing(1, DEFAULT_WRITING_WEIGHTS, 4)[0])
    context = SimpleNamespace(current_scenario=Scenario(phases=[phase, other]))
    assert phase_writing_style(context, Task(covered=["one"])) == style
    assert phase_writing_style(context, Task(covered=["two"])) == other.writing_style
    assert phase_writing_style(context) == other.writing_style
    with pytest.raises(ValueError, match="Unknown covered"):
        phase_writing_style(context, Task(covered=["missing"]))


def test_unlabeled_legacy_context_does_not_add_phase_identity_requirements():
    context = SimpleNamespace(current_scenario=Scenario(phases=[Phase(id="legacy")]))
    assert phase_writing_style(context, Task(covered=["historical_id"])) is None
    assert phase_writing_style(context, Task(covered=["one", "two"])) is None


def test_plan_suffix_uses_actual_count_and_batch_namespace():
    schedules = opening_writing_schedules(100, DEFAULT_WRITING_WEIGHTS, 3)
    for index in (0, 1):
        phases = [Phase(id=str(i)) for i in range(4)]
        plan = {"phases": [{} for _ in phases]}
        annotate_writing_plan(phases, plan, schedules[index])
        expected = [schedules[index]["opening"], *allocate_writing(
            3, DEFAULT_WRITING_WEIGHTS, 3, namespace=f"batch:{index}:suffix")]
        assert [phase.writing_style for phase in phases] == expected
        assert [raw["writing_style"] for raw in plan["phases"]] == expected
        assert plan["writing_schedule"]["suffix_count"] == 3
        assert plan["writing_schedule"]["phases"] == dict(zip((p.id for p in phases), expected))
        assert json.loads(json.dumps(plan)) == plan
        phases[0].writing_style["length"] = "modified"
        assert plan["phases"][0]["writing_style"] == expected[0]


@pytest.mark.parametrize("family", ["Qwen3", "Qwen3.5", "Native", "DeepSeek-V4"])
def test_real_prepared_prompt_callback(family):
    from src.gen.query_gen import QueryGen
    from src.tools.tool_template import get_template

    gen = object.__new__(QueryGen)
    gen.template = get_template(family)
    gen.tool_manager = SimpleNamespace(builtin_servers=[], filter_tools=lambda envs: [],
                                       get_config_schema=lambda envs: "PUBLIC SCHEMA")
    context = SimpleNamespace(current_scenario=Scenario(phases=[Phase(envs=["A"])]))
    gen._prepare_context(context)
    original = context.propose_prompt
    assert original.count(ORIGINAL_WRITING_RULE) == 1
    style = allocate_writing(1, DEFAULT_WRITING_WEIGHTS, 3)[0]
    context._propose_writing_style = style
    actual = get_propose_agent_instructions(SimpleNamespace(context=context), None)
    assert actual == original.replace(ORIGINAL_WRITING_RULE, render_writing_rules(style), 1)
    assert "never a checklist" not in actual
    context._propose_writing_style = None
    assert get_propose_agent_instructions(SimpleNamespace(context=context), None) == original


def test_exact_original_system_prompt_and_selected_profile():
    assert PROPOSE_AGENT_PROMPT.count(ORIGINAL_WRITING_RULE) == 1
    context = SimpleNamespace(propose_prompt=PROPOSE_AGENT_PROMPT)
    wrapped = SimpleNamespace(context=context)
    assert get_propose_agent_instructions(wrapped, None) == PROPOSE_AGENT_PROMPT
    style = {"length": "short", "form": "bullets", "organization": "background_first", "protection": "omitted"}
    context._propose_writing_style = style
    actual = get_propose_agent_instructions(wrapped, None)
    assert actual == PROPOSE_AGENT_PROMPT.replace(ORIGINAL_WRITING_RULE, render_writing_rules(style), 1)
    assert ORIGINAL_WRITING_RULE not in actual
    assert "length=short; form=bullets; organization=background_first; protection=omitted" in actual
    assert "user-only restriction" in actual and "irreversible no-touch" in actual
    context._propose_writing_style = None
    assert get_propose_agent_instructions(wrapped, None) == PROPOSE_AGENT_PROMPT


@pytest.mark.asyncio
async def test_propose_entry_copies_repair_phase_and_resets_callback_without_changing_user_prompt(monkeypatch):
    module = importlib.import_module("src.gen.query_gen.propose")
    monkeypatch.setattr(module, "render_context", lambda *args: "PUBLIC CONTEXT")
    monkeypatch.setattr(module, "render_design_brief", lambda *args: "DESIGN")
    style = {"length": "short", "form": "ticket", "organization": "distributed", "protection": "summary"}
    phase = Phase(id="old", status="done", writing_style=style)
    context = SimpleNamespace(current_scenario=Scenario(phases=[phase, Phase(id="next")]),
                              propose_prompt=PROPOSE_AGENT_PROMPT)
    gen = SimpleNamespace(propose_agent=SimpleNamespace(), config=SimpleNamespace(max_plan_calls=4))
    captured = []

    class StopBeforeModel(Exception):
        pass

    async def loop(gen, context, agent, prompt, **kwargs):
        captured.append((get_propose_agent_instructions(SimpleNamespace(context=context), agent), prompt))
        raise StopBeforeModel

    monkeypatch.setattr(module, "run_public_tool_loop", loop)
    repair = Task(covered=["old"])
    for task in (repair, Task(covered=["next"])):
        with pytest.raises(StopBeforeModel):
            await module.propose(gen, context, task, sub_id="propose")
    assert repair.construction["writing_style"] == style
    assert repair.construction["writing_style"] is not style
    assert render_writing_rules(style) in captured[0][0]
    assert captured[1][0] == PROPOSE_AGENT_PROMPT
    assert captured[0][1] == captured[1][1]
    assert "writing profile" not in captured[1][1]


@pytest.mark.asyncio
async def test_real_plan_integration_persists_host_labels_without_prompting_planner(tmp_path):
    schedule = opening_writing_schedules(7, DEFAULT_WRITING_WEIGHTS, 25)[2]
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(log_folder=tmp_path, goal_diversity_enabled=False,
                              writing_seed=25, writing_schedule=schedule)
    gen.tool_manager = SimpleNamespace(servers=["A", "B"])
    gen._target_env = None
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen._planning_catalog = lambda chain: "catalog"
    gen._tool_capabilities = lambda envs: "public capabilities"
    gen.query_gen = SimpleNamespace(task_folder=lambda chain: tmp_path)
    prompts = []

    async def stage(agent, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        return {"plan": {"persona": "Dispatcher", "scenario": "New incident.", "phases": [
            {"at": f"2026-08-04T{hour}:00:00Z", "event": "New evidence arrives.",
             "situation": "Records disagree.", "envs": ["A", "B"]} for hour in ("13", "14", "15")]}}

    gen._run_stage = stage
    chain = SimpleNamespace(id="chain", persona="", planning_envs=["A", "B"], scenarios=[])
    await gen._plan_scenario.__wrapped__(gen, chain, context=SimpleNamespace())
    saved = json.loads((tmp_path / "plan.json").read_text())
    assert {key: value for key, value in saved.items() if key != "run_id"} == chain.plan
    assert saved["run_id"]
    assert "writing" not in prompts[0]
    assert saved["writing_schedule"]["opening"] == schedule["opening"]
    assert saved["writing_schedule"]["suffix_count"] == 2
    assert [p.writing_style for p in chain.scenarios[0].phases] == [raw["writing_style"] for raw in saved["phases"]]
    assert all(load_phase(asdict(phase)) == phase for phase in chain.scenarios[0].phases)


def test_direct_scengen_resolves_and_retains_own_seed(tmp_path, monkeypatch):
    module = importlib.import_module("src.gen.scen_gen")
    monkeypatch.setattr(module, "ToolManager", lambda *args: object())
    monkeypatch.setattr(module, "QueryGen", lambda *args, **kwargs: SimpleNamespace(
        logger=SimpleNamespace(task_logs={})))

    def initialize(gen, config):
        gen.config = config
        gen.logger = SimpleNamespace(task_logs={})

    monkeypatch.setattr(module.Gen, "__init__", initialize)
    config = ScenGenConfig(log_folder=tmp_path, seed=17)
    gen = ScenGen(config, None, None, batch_folder=tmp_path)
    assert type(config.writing_seed) is int
    assert config.writing_schedule == opening_writing_schedules(
        1, config.writing_weights, config.writing_seed)[0]
    first_schedule = deepcopy(config.writing_schedule)
    ScenGen(config, None, None, batch_folder=tmp_path)
    assert config.writing_schedule == first_schedule
    assert gen._rng.random() == random.Random(17).random()


def test_cli_and_disabled_schedule(tmp_path):
    args = parser().parse_args(["--no-writing-diversity", "--writing-seed", "42",
                               "--writing-weights", json.dumps(DEFAULT_WRITING_WEIGHTS)])
    assert args.writing_diversity_enabled is False and args.writing_seed == 42
    assert args.writing_weights == DEFAULT_WRITING_WEIGHTS
    with pytest.raises(SystemExit):
        parser().parse_args(["--writing-weights", "{}"])
    schedule = opening_writing_schedules(3, DEFAULT_WRITING_WEIGHTS, 42, enabled=False)[0]
    config = ScenGenConfig(log_folder=tmp_path, writing_diversity_enabled=False,
                          writing_seed=42, writing_schedule=schedule)
    assert replace(config, seed=999).writing_schedule == schedule
    phases = [Phase(id="one"), Phase(id="two")]
    plan = {"phases": [{}, {}]}
    annotate_writing_plan(phases, plan, schedule)
    assert all(phase.writing_style is None for phase in phases)
