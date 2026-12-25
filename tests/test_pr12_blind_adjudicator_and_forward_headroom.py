import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
import yaml
from agents import ModelSettings

from src.gen.grade_gen.bindings import prune_stale_unbound_fields, stale_unbound_field_conflicts
from src.gen.query_gen.blind_collision import BlindAttempt
from src.gen.query_gen.run import QueryGen, QueryGenConfig


def test_forward_judge_yaml_budget():
    from src.gen import Gen
    config = Path(__file__).resolve().parents[1] / "configs/gen/gen.yaml"
    assert Gen.load_config(QueryGenConfig, config).agent_settings["forward_judge"]["max_tokens"] == 65536


@pytest.mark.parametrize("tier", ["standard", "hard"])
@pytest.mark.parametrize("configured", [8192, 98304])
def test_forward_judge_routing_floor(tier, configured):
    config = QueryGenConfig(enable_tiered_routing=True, difficulty_tier=tier,
                            agent_settings={"forward_judge": {"effort": "none", "max_tokens": configured}})
    assert config.agent_settings["forward_judge"] == {"effort": "low", "max_tokens": max(configured, 65536)}


@pytest.mark.asyncio
async def test_live_blind_adjudicator_contract():
    attempt = BlindAttempt(0, [], {}, "No tickets", "assistant_final", 0)
    gen = NS(config=NS(model_alias=lambda role: role, blind_collision_samples=1),
             _blind_collision_hooks={"solver_fn": AsyncMock(return_value=attempt)},
             _load_model=lambda *args, **kwargs: "test", _load_model_setting=Mock(return_value=ModelSettings()),
             _active_envs=lambda context: ["Mill"],
             _run_agent=AsyncMock(return_value=NS(final_output='{"classification":"unverified"}')))
    spec = NS(checks=[NS(id="ticket", intent="Create a ticket", kind="subgoal", evidence_kind="state", mistake="secret")])
    task = NS(query="Create a ticket", spec=spec, construction={}, reference=NS(trajectory=[], final_state={
        "Mill": {"tickets": [{"id": "LT-1", "status": "loaded"}]}}))
    await QueryGen._run_live_blind_collision(gen, NS(current_turn=NS(init_state={})), task)
    agent, = gen._run_agent.await_args.args
    prompt = json.loads(gen._run_agent.await_args.kwargs["input"])
    assert agent.name == "BlindAdjudicatorAgent"
    gen._load_model_setting.assert_called_once_with(effort="high", max_tokens=32768, provider="review")
    assert agent.model_settings is gen._load_model_setting.return_value
    assert prompt["request"] == task.query and prompt["final_reply"] == attempt.final_reply
    assert json.loads(prompt["checks"])[0]["id"] == "ticket" and "secret" not in prompt["checks"]
    assert set(prompt["classifications"]) == {"valid_alternative", "request_ambiguity", "authentic_hard_negative", "unverified"}
    assert prompt["output"] == {"classification": "", "reason": "", "target_check_ids": []}
    diff, = prompt["divergences"]
    assert diff["kind"] == "missing_record" and diff["blind_value"] is None
    assert diff["reference_value"]["status"] == "loaded"
    for guidance in (agent.instructions, prompt["rules"]):
        assert "reference_value is the verified reference trajectory's final state" in guidance
        assert "blind_value is the blind solver's final state" in guidance
        assert "tool-allocated sequential IDs" in guidance and "different order" in guidance
        assert "valid_alternative, never request_ambiguity" in guidance
        assert "required user-owned choice" in guidance and "authentic_hard_negative" in guidance


@pytest.mark.parametrize("op", ["rows_equal", "rows_include"])
def test_zero_violations_prunes_only_compared_business_fields(op):
    released = "Mill.tickets.released_to_carrier_at"
    ticket_id = "Mill.tickets.time_entry_id"
    assertion = {"id": "invalid_release", "op": op, "expected": [],
                 "fields": ["time_entry_id", "loaded_at", "released_to_carrier_at"],
                 "sources": [{"kind": "state", "env": "Mill", "path": ["tickets"]}]}
    binding = {"assertions": [assertion], "unbound_fields": {released: "may vary", ticket_id: "allocated"}}
    evidence = {"timing": {"binding": binding}}
    expected = [{"check": "timing", "assertion": "invalid_release", "unbound_field": released,
                 "compared_field": "released_to_carrier_at"}] if op == "rows_equal" else []
    assert stale_unbound_field_conflicts(evidence, {}, {}, []) == expected
    assert prune_stale_unbound_fields(evidence, {}, {}, []) == expected
    remaining = {ticket_id: "allocated"} if expected else {released: "may vary", ticket_id: "allocated"}
    assert binding["unbound_fields"] == remaining
