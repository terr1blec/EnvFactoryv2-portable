"""Prompt scope and per-audit malformed-output correction budgets, without model calls."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import src.gen.env_gen as module
from src.gen.env_gen import EnvGen, EnvGenContext, EnvGenMode
from src.gen.env_gen.instructions import draft_tool_limit, get_draft_agent_instructions
from tests.test_envgen_default_state import _FakeContextManager, _FakeToolManager


def _audit(outputs, *, steps=12, final_output=None, final_outputs=None):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=steps, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = _FakeToolManager({})
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(reset_run=lambda *_: None, flush_run=lambda *_: None,
                                 logger=SimpleNamespace(warning=lambda *_: None))
    seen = []

    async def run(*_, input, **kwargs):
        seen.append(input)
        return SimpleNamespace(final_output="")

    async def log(**kwargs):
        return {"reasoning_content": "", **deepcopy(outputs[min(len(seen) - 1, len(outputs) - 1)])}

    env._run_agent, env.log = run, log
    env._handle_agent_output = lambda *_a, **_k: (None, "final")
    env._finalize = AsyncMock(side_effect=final_outputs, return_value=final_output or outputs[-1])
    context = EnvGenContext(config=env.config, id="p07b", env_name="Example", code="class Example: pass")
    verdict = asyncio.run(env._judge_one(context, state={}, sub_id="JudgeAgent:r1", expected_tools=[]))
    return verdict, seen, env._finalize, context


def test_p07b_repeated_malformed_results_stop_without_finalization_bypass():
    verdict, seen, finalize, context = _audit([{"results": "legacy malformed results"}])
    assert len(seen) == module.EVIDENCE_RETRIES + 1
    finalize.assert_not_awaited()
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert not context.judge_attempts[-1]["accepted"]
    assert "format-correction budget exhausted" in verdict.feedback
    assert "format-correction budget exhausted" in context.judge_attempts[-1]["error"]


@pytest.mark.parametrize("steps", [0, 1, 2, 3, 12])
def test_mixed_malformed_branches_share_budget_with_finalization(steps):
    outputs = [{}, {"results": {}}, {"results": [{"id": "S1", "decision": "PASS"}]}]
    verdict, seen, finalize, _ = _audit(outputs, steps=steps, final_output=outputs[-1])
    assert len(seen) + finalize.await_count == module.EVIDENCE_RETRIES + 1
    assert verdict.incomplete and not verdict.decision and not verdict.items


@pytest.mark.parametrize("bad", [
    {}, {"results": "legacy"}, {"results": {}}, {"results": []},
    {"results": [{"id": "S1", "decision": True, "evidence": "Reused: nonexistent prior PASS"}]},
    {"results": [{"id": "L1", "decision": True, "evidence": "Fresh+Reused: nonexistent prior PASS"}]},
])
def test_all_malformed_validation_branches_use_the_same_cap(bad):
    verdict, seen, finalize, _ = _audit([bad])
    assert len(seen) == module.EVIDENCE_RETRIES + 1
    finalize.assert_not_awaited()
    assert verdict.incomplete and not verdict.decision


@pytest.mark.parametrize("steps", [0, 1, 2, 12])
def test_valid_fail_on_last_format_correction_is_preserved(steps):
    results = [{"id": key, "decision": False, "evidence": "Observed a defect", "feedback": "Fix it"}
               for key in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")]
    outputs = [{}, {"results": "legacy"}, {"results": results}]
    verdict, seen, finalize, _ = _audit(outputs, steps=steps, final_outputs=outputs[steps:])
    assert len(seen) + finalize.await_count == module.EVIDENCE_RETRIES + 1
    assert not verdict.incomplete and not verdict.decision
    assert verdict.items["L2"]["feedback"] == "Fix it"
    if steps == 12:
        finalize.assert_not_awaited()


@pytest.mark.parametrize("mode", list(EnvGenMode))
def test_draft_count_follows_business_needs_with_ceilings(mode):
    config = SimpleNamespace(mode=mode, max_tools=30, max_entities=10, max_guidelines=8)
    context = SimpleNamespace(config=config, env_name="Example")
    prompt = get_draft_agent_instructions(SimpleNamespace(context=context), None)
    assert "12 to 18" not in prompt and "5-9" not in prompt
    assert "business needs" in prompt.lower()
    assert "AT MOST 30 tools and 10 entities" in prompt
    assert "ceilings, not targets" in prompt


def test_draft_retains_mandatory_wire_endpoints_above_configured_ceiling():
    contracts = tuple({"producer": "Example", "recipient": "Peer", "produce_tool": f"export_{i}",
                       "receive_tool": "receive"} for i in range(4))
    config = SimpleNamespace(mode=EnvGenMode.Real, max_tools=2, max_entities=3, max_guidelines=2,
                             handoff_contracts=contracts, expected_name="Example")
    assert draft_tool_limit(config, "Example") == 10
    prompt = get_draft_agent_instructions(SimpleNamespace(context=SimpleNamespace(config=config, env_name="Example")), None)
    assert "AT MOST 10 tools" in prompt
    assert "Structured handoffs fix operation names, wire keys and payload_path" in prompt


@pytest.mark.parametrize("short", [False, True])
def test_both_initial_code_builders_send_compact_sketch_json(tmp_path, short):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(temp_folder=tmp_path)
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env._named_hpc4_stage = lambda stage: short
    sketch = {"name": "Example", "entities": [{"name": "Record", "fields": [{"name": "id", "type": "string"}]}]}
    context = EnvGenContext(config=env.config, id="compact-code", env_name="Example", sketch=sketch,
                            research_report="Necessary source details")
    captured = []

    class CapturedPrompt(Exception):
        pass

    async def stage(*_, build_prompt, **kwargs):
        captured.append(build_prompt())
        raise CapturedPrompt

    env._run_stage = stage
    with pytest.raises(CapturedPrompt):
        asyncio.run(EnvGen.code.__wrapped__(env, context))
    assert json.dumps(sketch, ensure_ascii=False) in captured[0]
    assert json.dumps(sketch, ensure_ascii=False, indent=2) not in captured[0]
    assert "Necessary source details" in captured[0]


@pytest.mark.parametrize("member", [False, True])
def test_research_member_skips_catalog_but_keeps_supplied_guidance(monkeypatch, member):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(expected_name="Example" if member else None,
        environment_guidance="Fixed shared workflow and wire contract", research_guidance="Verify consequential source rules",
        environment_config_path="unused.json", sketch_folder="unused", mode=EnvGenMode.Real)
    env.research_agent = SimpleNamespace(name="ResearchAgent")
    monkeypatch.setattr(module, "web_enabled", lambda: True)
    catalog = Mock(return_value="FULL CATALOG SENTINEL")
    monkeypatch.setattr(module, "load_sketches_from_config", catalog)
    captured = []

    async def stage(*_, build_prompt, **kwargs):
        captured.append(build_prompt())
        return {"research_report": "\n".join(f"## {name}\nRelevant business fact." for name in module.REPORT_SECTIONS[EnvGenMode.Real])}

    env._run_stage = stage
    context = EnvGenContext(config=env.config, id="research")
    asyncio.run(EnvGen.research.__wrapped__(env, context))
    prompt = captured[0]
    assert "Fixed shared workflow and wire contract" in prompt
    assert "Verify consequential source rules" in prompt
    if member:
        catalog.assert_not_called()
        assert "FULL CATALOG SENTINEL" not in prompt
        assert "# Existing Environments" not in prompt and "# Available Domains" not in prompt
        assert "Example" in prompt
    else:
        catalog.assert_called_once()
        assert "FULL CATALOG SENTINEL" in prompt and "# Available Domains" in prompt
