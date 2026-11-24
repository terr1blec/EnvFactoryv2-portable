from collections import Counter
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from scripts.gen.run_gen import parser
from src.gen.query_gen.goal_dependencies import require_goal_dependencies
from src.gen.query_gen.query import Attempt, Phase, Scenario, load_phase, render_ladder
from src.gen.scen_gen import ScenGen, ScenGenConfig, get_plan_agent_instructions
from src.gen.scen_gen.goals import DEFAULT_GOAL_WEIGHTS, GOAL_KINDS, allocate_goals
from src.utils.decorator import ModelOutputValidationError


@pytest.mark.parametrize("count", [0, 1, 2, 4, 5, 7, 100])
def test_quota_is_exact_seeded_and_rounded(count):
    goals = allocate_goals(count, DEFAULT_GOAL_WEIGHTS, 72)
    assert goals == allocate_goals(count, DEFAULT_GOAL_WEIGHTS, 72)
    assert len(goals) == count
    counts = Counter(goals)
    assert all(count // 5 <= counts[kind] <= (count + 4) // 5 for kind in GOAL_KINDS)
    assert allocate_goals(count, DEFAULT_GOAL_WEIGHTS, 72, enabled=False) == [None] * count


def test_weighted_largest_remainder_and_zero_weights():
    weights = dict(zip(GOAL_KINDS, [51, 24, 25, 0, 0]))
    assert Counter(allocate_goals(7, weights, 10)) == {
        "audit_correct": 3, "retrieve_explain": 2, "conditional_decision": 2,
    }
    assert Counter(allocate_goals(100, weights, 10)) == {kind: weight for kind, weight in weights.items() if weight}
    assert allocate_goals(19, weights, 10) != allocate_goals(19, weights, 11)


@pytest.mark.parametrize("weights", [
    {}, dict.fromkeys(GOAL_KINDS, 0), dict.fromkeys(GOAL_KINDS, 21),
    {**DEFAULT_GOAL_WEIGHTS, "audit_correct": -1},
    {**DEFAULT_GOAL_WEIGHTS, "audit_correct": True},
    {**DEFAULT_GOAL_WEIGHTS, "audit_correct": 0.5},
    {**DEFAULT_GOAL_WEIGHTS, "audit_correct": 101},
])
def test_weight_boundaries(weights):
    with pytest.raises(ValueError):
        allocate_goals(1, weights, 0)


@pytest.mark.parametrize("count", [-1, 1.5, True])
def test_invalid_batch_budget(count):
    with pytest.raises(ValueError):
        allocate_goals(count, DEFAULT_GOAL_WEIGHTS, 0)


def scheduled_config(tmp_path):
    return ScenGenConfig(log_folder=tmp_path, goal_schedule={
        "enabled": True, "goal_kind": "retrieve_explain", "seed": 3, "index": 0,
        "count": 1, "weights": dict(DEFAULT_GOAL_WEIGHTS), "policy": "opening_phase",
    })


def raw_phase(**changes):
    return {"at": "2026-08-04T13:00:00Z", "event": "New evidence arrives.",
            "situation": "Public records disagree on the cause.", "envs": ["A", "B", "Old"],
            "goal_kind": "retrieve_explain", "goal_dependencies": {"A": "Dispatch evidence", "B": "Incident evidence"},
            **changes}


def planner(tmp_path):
    gen = object.__new__(ScenGen)
    gen.config = scheduled_config(tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["A", "B", "Old"])
    return gen


def test_fresh_planner_requires_schedule_and_true_subset_metadata(tmp_path):
    gen = planner(tmp_path)
    chain = SimpleNamespace(planning_envs=["A", "B", "Old"])
    phases = gen._load_phases(chain, [raw_phase(), raw_phase(goal_kind="plan_schedule")])
    assert phases[0].goal_kind == "retrieve_explain"
    assert "Old" not in phases[0].goal_dependencies
    assert phases[1].goal_kind == "plan_schedule"
    for changes in [
        {"goal_kind": "audit_correct"}, {"goal_kind": "unknown"},
        {"goal_dependencies": {"A": " "}},
        {"goal_dependencies": {"A": "Evidence", "Outside": "Other evidence"}},
    ]:
        with pytest.raises(AssertionError):
            gen._load_phases(chain, [raw_phase(**changes)])
    old = raw_phase()
    old.pop("goal_kind")
    old.pop("goal_dependencies")
    with pytest.raises(AssertionError, match="requires goal_kind"):
        gen._load_phases(chain, [old])
    gen.config.goal_diversity_enabled = False
    assert gen._load_phases(chain, [old])[0].goal_kind is None


def test_planner_instructions_explain_registry_and_off_switch(tmp_path):
    config = scheduled_config(tmp_path)
    prompt = get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None)
    assert all(kind in prompt for kind in GOAL_KINDS)
    assert "Positive:" in prompt and "Negative:" in prompt
    assert "not an exact task" in prompt
    config.goal_diversity_enabled = False
    prompt = get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None)
    assert "Goal diversity contract" not in prompt


def test_phase_checkpoint_defaults_and_shared_renderer():
    phase = Phase(id="phase_1", envs=["A"], goal_kind="retrieve_explain", goal_dependencies={"A": "Evidence"})
    assert load_phase(asdict(phase)) == phase
    old = asdict(phase)
    del old["goal_kind"], old["goal_dependencies"]
    loaded = load_phase(old)
    assert loaded.goal_kind is None and loaded.goal_dependencies == {}
    rendered = render_ladder(Scenario(phases=[phase]))
    assert "retrieve_explain" in rendered and "A: Evidence" in rendered


def executed(*tools, reason="assistant_final"):
    trajectory = []
    for name in tools:
        trajectory.extend([{"role": "assistant", "tools": [{"name": name}]},
                           {"role": "tool", "tools": [{"name": name, "result": "{}"}]}])
    return Attempt(trajectory=trajectory, termination_reason=reason)


def test_reference_dependency_check_ignores_unused_cumulative_and_failed_execution():
    manager = SimpleNamespace(_servers={env: {"tool_names": ["read"]} for env in ("A", "A_B", "Old")})
    phase = Phase(envs=["A", "A_B", "Old"], goal_dependencies={"A": "Source", "A_B": "Policy"})
    receipt = require_goal_dependencies(manager, [phase], executed("a_read", "a_b_read"))
    assert receipt == {"declared": ["A", "A_B"], "used": ["A", "A_B"], "missing": []}
    with pytest.raises(ModelOutputValidationError, match="A_B"):
        require_goal_dependencies(manager, [phase], executed("a_read"))
    with pytest.raises(ModelOutputValidationError, match="'A': 'Source'"):
        require_goal_dependencies(manager, [phase], executed("a_b_read"))
    for failed in (executed("a_read", "a_b_read", reason="plan_error"), Attempt()):
        with pytest.raises(ModelOutputValidationError, match="A_B"):
            require_goal_dependencies(manager, [phase], failed)


def test_dependency_requires_successful_matching_tool_result():
    manager = SimpleNamespace(_servers={"A": {"tool_names": ["read"]}})
    phase = Phase(goal_dependencies={"A": "Evidence"})
    attempt = executed("a_read")
    attempt.trajectory[1]["tools"][0]["result"] = "Error calling a_read: unavailable"
    proposed_only = Attempt(
        termination_reason="assistant_final", trajectory=[{"role": "assistant", "tools": [{"name": "a_read"}]}],
    )
    for incomplete in (attempt, proposed_only):
        with pytest.raises(ModelOutputValidationError, match="'A': 'Evidence'"):
            require_goal_dependencies(manager, [phase], incomplete)


def test_dependency_uses_actual_tool_manager_registration(tmp_path):
    from src.tools.tool_manager import ToolManager

    source = tmp_path / "tiny.py"
    source.write_text("""
from pydantic import BaseModel
from src.utils.decorator import tool
class Database(BaseModel):
    value: int = 1
class Tools:
    def __init__(self, config):
        self.config = Database(**config)
    @tool
    def read(self) -> int:
        \"\"\"Read the current value.\"\"\"
        return self.config.value
DATABASE_SCHEMA = [Database]
TOOL_CLASS = Tools
""")
    manager = ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("A", str(source))
        phase = Phase(goal_dependencies={"A": "Evidence"})
        assert require_goal_dependencies(manager, [phase], executed("a_read"))["used"] == ["A"]
        with pytest.raises(ModelOutputValidationError, match="'A': 'Evidence'"):
            require_goal_dependencies(manager, [phase], executed("a_nonexistent"))
    finally:
        manager.shutdown()


def test_cli_off_switch_and_weight_validation():
    args = parser().parse_args(["--no-goal-diversity"])
    assert args.goal_diversity_enabled is False
    with pytest.raises(SystemExit):
        parser().parse_args(["--goal-weights", '{"audit_correct": 100}'])


@pytest.mark.asyncio
async def test_planner_user_prompt_and_saved_plan_include_assigned_kind(tmp_path):
    import json
    gen = planner(tmp_path)
    gen._target_env = None
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen._planning_catalog = lambda chain: "catalog"
    gen._tool_capabilities = lambda envs: "public capabilities"
    gen.query_gen = SimpleNamespace(task_folder=lambda chain: tmp_path)
    prompts = []

    async def stage(agent, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        return {"plan": {"persona": "Dispatcher", "scenario": "Investigate a disruption.",
                         "phases": [raw_phase()]}}

    gen._run_stage = stage
    chain = SimpleNamespace(id="chain", persona="", planning_envs=["A", "B", "Old"], scenarios=[])
    await gen._plan_scenario.__wrapped__(gen, chain, context=SimpleNamespace())
    assert "Scheduled opening goal_kind: retrieve_explain" in prompts[0]
    assert chain.plan["goal_schedule"] == gen.config.goal_schedule
    assert json.loads((tmp_path / "plan.json").read_text())["goal_schedule"] == gen.config.goal_schedule
    assert chain.scenarios[0].phases[0].goal_dependencies == {"A": "Dispatch evidence", "B": "Incident evidence"}
