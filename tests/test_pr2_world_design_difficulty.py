from importlib import import_module
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from scripts.gen import run_gen
from src.gen.query_gen import QueryGenConfig
from src.gen.query_gen.prompts import DESIGN_HARD_MODE_ADDENDUM
from src.gen.scen_gen import ScenGen, ScenGenConfig, get_plan_agent_instructions
from src.gen.scen_gen.prompts import PLAN_HARD_MODE_ADDENDUM, SEED_HARD_MODE_ADDENDUM
from src.gen.scen_gen.world_difficulty import assess_world_difficulty
from src.gen.task_contract import REQUEST_LEVERS, WORLD_LEVERS, parse_task_spec
from src.utils.decorator import ModelOutputValidationError
from test_run_gen_artifacts import runner


def test_tier_options():
    for cls in (ScenGenConfig, QueryGenConfig):
        assert cls().difficulty_tier == "standard"
        with pytest.raises(ValueError, match="difficulty_tier"):
            cls(difficulty_tier="Hard")
    assert run_gen.parser().parse_args([]).difficulty_tier is None  # No CLI override of the selected YAML tier.
    with pytest.raises(SystemExit):
        run_gen.parser().parse_args(["--difficulty-tier", "medium"])


@pytest.mark.asyncio
async def test_generation_and_resume(runner, monkeypatch):
    runner.args.difficulty_tier = run_gen.parser().parse_args(["--difficulty-tier", "hard"]).difficulty_tier
    await run_gen.run_scengen(runner.args)
    scene, = runner.created
    assert scene.config.difficulty_tier == scene.query_config.difficulty_tier == "hard"
    query = Mock(return_value=NS(gen=AsyncMock(return_value=NS(turns=[], outcome="succeeded", error=None))))
    monkeypatch.setattr(run_gen, "QueryGen", query)
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _: {"environment_config_path": "registry.json"})
    runner.args.resume = [scene.folder]
    await run_gen.run_querygen(runner.args)
    assert query.call_args.args[0].difficulty_tier == "hard"


def test_world_metrics():
    sparse = {"a": {"items": [{} for _ in range(5)]}}
    metrics = assess_world_difficulty(sparse)
    assert metrics["total_records"] == 5 and len(metrics["hard_tier_warnings"]) == 2
    a = {"x": [{"status": "open"}, {"state": "closed"}], **{str(i): {} for i in range(6)}}
    b = [{"id": key, "stage": "draft"} for key in ["x", "z#v1", "z@v2", *"ABCDEFG"]]
    rich = {"a": {"items": a}, "b": {"items": b}}
    expected = dict(env_count=2, total_records=18, max_collection_size=10, collections_ge_8=2,
                    distinct_status_values=3, versioned_entities=2, cross_env_shared_keys=1, hard_tier_warnings=[])
    assert assess_world_difficulty(rich) == expected
    assert assess_world_difficulty({"b": {"items": b[::-1]}, "a": {"items": dict(reversed(a.items()))}}) == expected
    assert len(assess_world_difficulty({**sparse, "b": {}})["hard_tier_warnings"]) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", ["hard", "standard"])
async def test_world_prompts(tier):
    config = ScenGenConfig(difficulty_tier=tier)
    chain = NS(config=config, current_scenario=NS(), id="seed")
    assert (PLAN_HARD_MODE_ADDENDUM in get_plan_agent_instructions(NS(context=chain), None)) == (tier == "hard")

    class Captured(Exception):
        pass

    async def stage(*args, context, **kwargs):
        assert (SEED_HARD_MODE_ADDENDUM in context.world_prompt) == (tier == "hard")
        raise Captured

    gen = NS(config=config, _seed_drafts={}, seed_agent=None, _run_stage=stage)
    with pytest.raises(Captured):
        await ScenGen._seed_environment_states.__wrapped__(gen, chain, ["a"], None, "", sub_id="s")


MIX = (*WORLD_LEVERS[:2], REQUEST_LEVERS[0])


def test_only_hard_retrieval_opening_uses_readonly_path():
    from src.gen.query_gen.execute import is_readonly_variant
    from src.gen.query_gen.query import Phase, Scenario
    from src.gen.scen_gen.goals import GOAL_KINDS
    from src.gen.scen_gen.prompts import goal_hard_mode_addendum

    assert len({goal_hard_mode_addendum(kind) for kind in GOAL_KINDS}) == len(GOAL_KINDS)
    phase = Phase(goal_kind="retrieve_explain")
    ctx = NS(config=NS(difficulty_tier="hard"), current_scenario=Scenario(phases=[phase]))
    assert is_readonly_variant(ctx)
    ctx.family = {"expected_action_mode": "mutate"}
    assert not is_readonly_variant(ctx)
    ctx.family = None
    ctx.config.difficulty_tier = "standard"
    assert not is_readonly_variant(ctx)
    ctx.config.difficulty_tier = "hard"
    ctx.current_scenario.turns.append(object())
    assert not is_readonly_variant(ctx)


def spec(names=MIX, states=2, preserved=1):
    return dict(goal="Resolve the exceptions", rationale="Distinct branches require separate handling",
                levers=[dict(lever=n, realization="Trace the active rule") for n in names],
                checks=[dict(id=f"check_{i}", intent="Resolve this branch", mistake="Used stale rule",
                             evidence_kind=k) for i, k in enumerate(["state"] * states + ["preservation"] * preserved)])


@pytest.mark.parametrize("raw", [spec(MIX[:2]), spec(REQUEST_LEVERS[:3]), spec(WORLD_LEVERS[:3]),
                                 spec(states=2, preserved=0), spec(states=1, preserved=2)])
def test_hard_rejects(raw):
    with pytest.raises(ModelOutputValidationError):
        parse_task_spec(raw, authoring=True, difficulty_tier="hard")


@pytest.mark.parametrize("count", range(3, 7))
def test_accepted_contracts(count):
    assert len(parse_task_spec(spec(states=count-1), authoring=True, difficulty_tier="hard").checks) == count
    assert len(parse_task_spec(spec(MIX[:2], 1, 0), authoring=True, difficulty_tier="standard").checks) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("tier,count", [("hard", 1), ("hard", 3), ("hard", 4), ("hard", 5), ("standard", 1)])
async def test_design_contract(monkeypatch, tier, count):
    module = import_module("src.gen.query_gen.design")
    context = NS(id="test", start_turn=Mock(), turns=[], current_scenario=NS(seed_receipt={}, pending_phases=[1]))
    monkeypatch.setattr(module, "_context_fields", lambda *a: dict.fromkeys(
        ("scenario persona ladder clock event public_input situation tools history difficulty inventory manifest max_plan_calls").split(), ""))
    async def stage(*a, build_prompt, **kw):
        assert (DESIGN_HARD_MODE_ADDENDUM in build_prompt()) == (tier == "hard")
        return {"spec": spec(MIX if count > 1 else MIX[:2], count, 0)}
    gen = NS(config=NS(difficulty_tier=tier), _prepare_context=Mock(), _run_stage=stage, design_agent=None, logger=Mock())
    call = module.design.__wrapped__(gen, context, sub_id="design")
    if tier == "hard" and count not in range(3, 5):
        with pytest.raises(ModelOutputValidationError):
            await call
    else:
        assert len((await call).checks) == count
