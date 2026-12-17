"""S2-A prompt composition and existing host contracts, not model-adherence tests."""
from copy import deepcopy
from dataclasses import asdict
import json
from types import SimpleNamespace

import pytest

from src.gen.query_gen.goal_dependencies import require_goal_dependencies
from src.gen.query_gen.query import Attempt, load_phase
from src.gen.query_gen.writing import (
    DEFAULT_WRITING_WEIGHTS, opening_writing_schedules,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig, get_plan_agent_instructions
from src.gen.scen_gen.goals import DEFAULT_GOAL_WEIGHTS, GOAL_KINDS
from src.gen.scen_gen.prompts import GOAL_PLANNING_RULES, PLAN_HARD_MODE_ADDENDUM
from src.utils.decorator import ModelOutputValidationError


def _config(tmp_path, *, goals=True, writing=True, **overrides):
    return ScenGenConfig(
        log_folder=tmp_path,
        goal_diversity_enabled=goals,
        goal_schedule={
            "enabled": goals, "goal_kind": "retrieve_explain" if goals else None,
            "seed": 17, "index": 0, "count": 1,
            "weights": dict(DEFAULT_GOAL_WEIGHTS), "policy": "opening_phase",
        },
        writing_diversity_enabled=writing,
        writing_seed=29,
        writing_schedule=opening_writing_schedules(
            1, DEFAULT_WRITING_WEIGHTS, 29, enabled=writing,
        )[0],
        **overrides,
    )


def _instructions(config):
    return get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None)


def _phase(*, goals=True, envs=("A", "B", "Old"), hour=13):
    phase = {
        "at": f"2026-08-04T{hour}:00:00Z",
        "event": "An external policy update is announced.",
        "situation": "Public dispatch and incident records disagree; analysis remains undone.",
        "envs": list(envs),
    }
    if goals:
        phase.update(goal_kind="retrieve_explain", goal_dependencies={
            env: "Public evidence for the finding" for env in envs[:2]
        })
    return phase


@pytest.mark.parametrize("tier", ["standard", "hard"])
@pytest.mark.parametrize("goals", [False, True])
@pytest.mark.parametrize("max_phases", [1, 3])
@pytest.mark.parametrize("cap", [1, 8])
def test_combined_plan_prompt_adds_advice_without_replacing_contracts(
    tmp_path, tier, goals, max_phases, cap,
):
    config = _config(tmp_path, goals=goals, difficulty_tier=tier,
                     max_phases=max_phases, max_lifecycle_envs=cap)
    prompt = _instructions(config)
    text = " ".join(prompt.split())
    for guidance in (
        "guidance below supplements, never replaces",
        "Keep all required record, branch, and environment minimums.",
        "More rows or calls alone do not establish a different decision structure or measured difficulty.",
        "Request presentation is downstream wording, not a change to world facts",
        "Alternatives differing only by ID or spelling are not distinct choices.",
        "Independent repeated actions are not coupling.",
        "Distinguish publicly supplied facts and native-tool computations",
        "discrepancy intended for correction",
        "supported repair or replacement route exists in the current phase",
        "A writable amount does not make a pinned identity editable.",
        "publicly reachable complete source content",
        "newest timestamp alone does not establish content truth or authority",
        "producer export alone is not recipient receipt",
        "jointly feasible with lawful action and release windows at the phase clock",
        "does not prove an unobserved physical act",
        "Private situation prose is not a substitute for missing public evidence.",
    ):
        assert guidance in text
    assert "five or more members" in text
    assert "at least two distinct decision branches" in text
    assert "opening phase must include at least two environments" in text
    assert "Never add writes merely to satisfy a goal category." in text
    assert (GOAL_PLANNING_RULES in prompt) is goals
    if goals:
        assert all(kind in prompt for kind in GOAL_KINDS)
        assert "Opening goal_kind must equal the scheduled kind." in prompt
    assert (PLAN_HARD_MODE_ADDENDUM in prompt) is (tier == "hard")
    if tier == "hard":
        assert "at least eight candidates split among three distinct handling branches" in text
        assert "Avoid padding the workflow with writes" in text
        assert "at least five substantive writes" not in text
    for out_of_scope in (
        "quality_target", "target_pool", "hard_teacher",
        "routine_execution", "Zero residual choices is valid", "Final replies and clarification",
        "Host writing profile:", "{phase_schema}", "{task_families}",
    ):
        assert out_of_scope not in prompt
    # Rendered examples remain strict JSON in the existing model-owned schema.
    example = json.loads(prompt.split("<plan>\n", 1)[1].split("\n</plan>", 1)[0])
    assert set(example) == {"persona", "scenario", "phases"}
    assert len(example["phases"]) == (1 if max_phases == 1 else 2)
    expected_fields = {"at", "event", "situation", "envs"} | (
        {"goal_kind", "goal_dependencies"} if goals else set())
    assert all(expected_fields <= set(phase) <= expected_fields | {"public_input"}
               for phase in example["phases"])
    if goals:
        assert example["phases"][0]["goal_kind"] == config.goal_schedule["goal_kind"]
    assert len(example["phases"][0]["envs"]) == min(2, cap)


@pytest.mark.parametrize("goals", [False, True])
@pytest.mark.parametrize("writing", [False, True])
async def test_real_plan_path_preserves_schedules_dependencies_and_checkpoint(
    tmp_path, goals, writing,
):
    gen = object.__new__(ScenGen)
    gen.config = _config(tmp_path, goals=goals, writing=writing)
    gen.tool_manager = SimpleNamespace(
        servers=["A", "B", "Old"],
        _servers={env: {"tool_names": ["read"]} for env in ("A", "B", "Old")},
    )
    gen._target_env = None
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen._planning_catalog = lambda chain: "Catalog with public evidence"
    gen._tool_capabilities = lambda envs: "Public read contracts"
    gen.query_gen = SimpleNamespace(task_folder=lambda chain: tmp_path)
    authored = {"persona": "Dispatcher", "scenario": "Investigate policy evidence.",
                "phases": [_phase(goals=goals, hour=hour) for hour in (13, 14, 15)]}
    if goals:
        authored["phases"][1]["goal_kind"] = "plan_schedule"
    original = deepcopy(authored)
    captured = []

    async def stage(agent, **kwargs):
        captured.append((_instructions(gen.config), kwargs["build_prompt"]()))
        return {"plan": authored}

    gen._run_stage = stage
    chain = SimpleNamespace(id="chain", persona="", planning_envs=["A", "B", "Old"], scenarios=[])
    await gen._plan_scenario.__wrapped__(gen, chain, context=SimpleNamespace(config=gen.config))
    saved = json.loads((tmp_path / "plan.json").read_text())
    assert saved.pop("run_id")
    assert saved == chain.plan
    assert authored == original  # Host labels must not mutate the model-owned response.
    assert saved["goal_schedule"] == gen.config.goal_schedule
    assert saved["writing_schedule"]["opening"] == gen.config.writing_schedule["opening"]
    assert saved["writing_schedule"]["suffix_count"] == 2
    assert set(saved) == {"persona", "scenario", "phases", "goal_schedule", "writing_schedule"}
    assert len(captured) == 1
    system, user = captured[0]
    assert ("Scheduled opening goal_kind: retrieve_explain" in user) is goals
    assert "Host writing profile:" not in system + user
    assert "writing_style" not in user and "quality_target" not in user
    phases = chain.scenarios[0].phases
    assert all(load_phase(asdict(phase)) == phase for phase in phases)
    assert [phase.writing_style for phase in phases] == [raw["writing_style"] for raw in saved["phases"]]
    assert all((phase.writing_style is not None) is writing for phase in phases)
    if goals:
        assert [phase.goal_kind for phase in phases] == ["retrieve_explain", "plan_schedule", "retrieve_explain"]
        assert all(set(phase.goal_dependencies) == {"A", "B"} for phase in phases)
        reference = Attempt(termination_reason="assistant_final", trajectory=[
            {"role": "assistant", "tools": [{"name": "a_read"}, {"name": "b_read"}]},
            {"role": "tool", "tools": [{"name": "a_read", "result": "{}"},
                                       {"name": "b_read", "result": "{}"}]},
        ])
        assert require_goal_dependencies(gen.tool_manager, phases[:1], reference) == {
            "declared": ["A", "B"], "used": ["A", "B"], "missing": [],
        }
        reference.trajectory[1]["tools"][1]["result"] = "Error calling b_read: unavailable"
        with pytest.raises(ModelOutputValidationError, match="B"):
            require_goal_dependencies(gen.tool_manager, phases[:1], reference)
    else:
        assert all(phase.goal_kind is None and phase.goal_dependencies == {} for phase in phases)


@pytest.mark.parametrize("changes, message", [
    ({"goal_kind": "audit_correct"}, "Opening goal_kind must match"),
    ({"goal_kind": "unknown"}, "Unknown goal_kind"),
    ({"goal_dependencies": {"A": "Evidence"}}, "at least two true core systems"),
    ({"goal_dependencies": {"A": "Evidence", "B": " "}}, "concrete nonblank reasons"),
    ({"goal_dependencies": {"A": "Evidence", "Outside": "Evidence"}}, "within phase envs"),
    ({"writing_style": None}, "Every phase must contain exactly"),
    ({"envs": ["A", "B", "Outside"]}, "outside its preselected capability"),
])
def test_advice_does_not_relax_model_owned_phase_contract(tmp_path, changes, message):
    gen = object.__new__(ScenGen)
    gen.config = _config(tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["A", "B", "Old", "Outside"])
    chain = SimpleNamespace(planning_envs=["A", "B", "Old"])
    with pytest.raises(AssertionError, match=message):
        gen._load_phases(chain, [{**_phase(), **changes}])
    with pytest.raises(AssertionError, match="requires goal_kind and goal_dependencies"):
        gen._load_phases(chain, [_phase(goals=False)])


@pytest.mark.parametrize("goals", [False, True])
@pytest.mark.parametrize("scope, cap, accepted", [
    (["A", "B"], 8, False), (["A"], 8, True), (["A", "B"], 1, True),
])
def test_single_environment_exception_is_independent_of_goal_toggle(tmp_path, goals, scope, cap, accepted):
    gen = object.__new__(ScenGen)
    gen.config = _config(tmp_path, goals=goals, max_lifecycle_envs=cap)
    gen.tool_manager = SimpleNamespace(servers=scope)
    chain = SimpleNamespace(planning_envs=scope)
    raw = [_phase(goals=goals, envs=("A",))]
    if accepted:
        phases = gen._load_phases(chain, raw)
        gen._validate_ladder(phases, start_time=raw[0]["at"])
        assert phases[0].envs == ["A"]
    else:
        with pytest.raises(AssertionError, match="opening phase must use at least 2"):
            gen._load_phases(chain, raw)
