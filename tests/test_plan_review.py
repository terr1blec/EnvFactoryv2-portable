"""Regressions for capability-first planning and the short-persona boundary."""

import json
from types import SimpleNamespace

import pytest

from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.scen_gen import get_plan_agent_instructions


def _phase():
    return {
        "at": "2026-08-04T09:00:00",
        "event": "Booking is open",
        "situation": "Nothing is booked yet.",
        "envs": ["Coding"],
    }


@pytest.mark.parametrize("raw", [None, {}, [None], ["phase"],
    [{**_phase(), "envs": "Coding"}], [{**_phase(), "envs": [{}]}],
    [{**_phase(), "envs": ["Coding", "Coding"]}],
    [{**_phase(), "event": {"description": "opened"}}],
    [{**_phase(), "at": None}],
])
def test_bad_phase_shapes_are_model_correctable_assertions(tmp_path, raw):
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(log_folder=tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["Coding"])
    chain = SimpleNamespace(planning_envs=["Coding"])
    with pytest.raises(AssertionError):
        gen._load_phases(chain, raw)


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("persona", None), ("scenario", None)])
async def test_invalid_plan_scalars_are_not_coerced_into_scenario_facts(tmp_path, field, value):
    gen = object.__new__(ScenGen)
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    payload = {"persona": "A careful operator.", "scenario": "Opening", "phases": [_phase()]}
    payload[field] = value

    async def stage(*args, **kwargs):
        return {"plan": payload}

    gen._run_stage = stage
    chain = SimpleNamespace(id="chain", scenarios=[])
    with pytest.raises(AssertionError, match="non-empty string"):
        await ScenGen._plan_scenario.__wrapped__(gen, chain, context=None)
    assert not chain.scenarios


def test_prompt_plan_example_is_valid_json(tmp_path):
    config = ScenGenConfig(log_folder=tmp_path)
    prompt = get_plan_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config)), None)
    example = prompt.split("<plan>\n", 1)[1].split("</plan>", 1)[0]
    assert isinstance(json.loads(example)["phases"], list)
