import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from scripts.gen import run_gen
from src.gen import Gen, GenContextManager
from src.gen.grade_gen import GradeGenConfig
from src.gen.grade_gen.state import parse_edits
from src.gen.query_gen import execute, propose
from src.gen.query_gen.prompts import PROPOSE_HARD_MODE_ADDENDUM
from src.gen.query_gen.query import Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenContext
from test_query_gen_construction import _bound_proposal, _design


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", [None, "request", "reference_reply", "tool_calls"])
async def test_binding_repair_reuses_reference_without_tools(monkeypatch, drift):
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    context.current_turn.init_state = {"Env": {"people": {"p1": {"name": "Alice", "done": False}}}}
    final = deepcopy(context.current_turn.init_state)
    final["Env"]["people"]["p1"]["done"] = True
    reference = NS(final_state=final, trajectory=[], termination_reason="assistant_final")
    parent = _bound_proposal()
    task = Task(query=parent["task"]["request"], spec=_design(), reference=reference, construction={
        "contract_repair": {"round": 1}, "tool_calls": parent["tool_calls"],
        "reference_reply": parent["task"]["reference_reply"],
    })
    cm = GenContextManager()
    gen = NS(propose_agent=NS(), config=NS(max_plan_calls=3), context_manager=cm)
    monkeypatch.setattr(execute, "execute_calls", lambda *a, **kw: pytest.fail("Replayed a frozen plan"))
    modes = []

    async def loop(gen, context, agent, prompt, *, sub_id, allow_tools=True, reset_note, **kwargs):
        modes.append(allow_tools)
        assert "Format/binding fix only" in reset_note
        packet = deepcopy(parent)
        if len(modes) == 1:
            assert "# Binding-Only Contract Repair (Tools Disabled)" in prompt
            assert '"Env.people[p1]"' in prompt and '"done":{"val":true' in prompt
            cm.remember_prompt_contract(context.id, sub_id, prompt)
            if drift == "tool_calls":
                packet["tool_calls"][0]["arguments"]["name"] = "Bob"
            elif drift:
                packet["task"][drift] += " Thanks."
        else:
            assert "tool_calls exactly unchanged from the parent proposal" in cm.get_prompt(context.id, sub_id)
        return [{"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}

    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="binding")
    assert modes == ([False, False] if drift else [False])
    assert result["task"] == parent["task"] and result["tool_calls"] == parent["tool_calls"]
    assert task.reference is reference
    assert task.construction["exploration"]["tool_calls"] == 0


@pytest.mark.parametrize("delivery_backed", [False, True])
def test_unpin_generated_prior_version_unless_delivery_backed(delivery_backed):
    path = "Env.exports.prior_version"
    draft = NS(mutations=[NS(field="prior_version", after=1, value_origin="tool_generated",
                             op="add", source_handle={"path": path})])
    assertion = {"id": "export", "op": "rows_include", "fields": ["status", "prior_version"],
                 "expected": [{"status": "CORRECTED", "prior_version": 1}]}
    binding = {"assertions": [assertion]}
    if delivery_backed:
        binding["answer_facts"] = [{"assertion": "export", "fields": {"prior_version": "version"}}]
    before = deepcopy(binding)
    changes = propose._auto_unpin_generated_ids({"finish": {"binding": binding}}, draft)
    if delivery_backed:
        assert not changes and binding == before
    else:
        assert changes and path in binding["unbound_fields"]
        assert assertion["fields"] == ["status"] and assertion["expected"] == [{"status": "CORRECTED"}]


def test_audit_headroom():
    config = Gen.load_config(GradeGenConfig, run_gen.CONFIG_FOLDER / "grade_gen.yaml")
    assert config.agent_settings["audit"]["max_tokens"] == 98304


def test_unknown_check_lists_valid_ids():
    with pytest.raises(AssertionError) as exc:
        parse_edits({"near_misses": {"typo": {}}}, plan=[], check_ids=["start", "finish"], tools=set())
    assert "unknown checks: ['typo']. Valid check IDs are: ['finish', 'start']." in str(exc.value)


def test_hard_mode_warns_against_pinning_lineage():
    assert "prior_version=1" in PROPOSE_HARD_MODE_ADDENDUM
