import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from scripts.gen import run_gen
from src.gen import Gen, GenContextManager
from src.gen.grade_gen.bindings import unchanged_unbound_field_conflicts
from src.gen.grade_gen.prompts import TRAJECTORY_CONTRACT
from src.gen.query_gen import QueryGenConfig, execute, propose
from src.gen.query_gen.query import Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenContext
from src.utils.decorator import ModelOutputValidationError
from test_query_gen_construction import _bound_proposal, _design


ENV = "NorthridgeRepGroup"
SCOPE = f"{ENV}.contacts"
CHECK = "duplicate_gc_contact_deactivated"
KEEP = "kept_gc_contact_untouched"


def binding(*fields, ignored=()):
    return {"assertions": [{
        "id": KEEP, "op": "unchanged", "env": ENV, "path": ["contacts", "CNT-0002"],
        "shape": "object", "scope": "Keep the other contact", "where": {}, "ignore_fields": list(ignored),
        "sources": [{"kind": "initial", "env": ENV, "path": ["contacts", "CNT-0002"], "tool": "get_contact"}],
    }], "unbound_fields": {f"{SCOPE}.{field}": "Incidental" for field in fields}}


def test_review_headroom():
    config = Gen.load_config(QueryGenConfig, run_gen.CONFIG_FOLDER / "query_gen.yaml")
    assert config.agent_settings["review"]["max_tokens"] == 98304


def test_multi_claim_guidance():
    prompt = " ".join(TRAJECTORY_CONTRACT.split())
    assert '[row_a["@record"], row_b["@record"]]' in prompt
    assert "never mutate or append onto a single 3-element claim" in prompt


def test_cedarworks_conflicts_and_validation_error():
    evidence = {CHECK: {"binding": binding("notes", "is_primary")}}
    before = deepcopy(evidence)
    assert unchanged_unbound_field_conflicts(evidence) == [
        {"check": CHECK, "assertion": KEEP, "unbound_field": f"{SCOPE}.{field}", "field": field}
        for field in ("is_primary", "notes")
    ]
    with pytest.raises(ModelOutputValidationError) as exc:
        propose._require_disposed_choices(NS(config=NS()), NS(current_turn=NS(init_state={})),
                                         {"evidence": evidence}, "repair", reference=NS(final_state={}, trajectory=[]))
    assert all(name in str(exc.value) for name in (KEEP, f"{SCOPE}.notes", f"{SCOPE}.is_primary"))
    assert evidence == before


def test_nested_waiver_uses_top_field_in_alternative_branches():
    b = binding("notes.text")
    keep = b["assertions"].pop()
    b["any_of"] = [[keep], [deepcopy(keep)]]
    evidence = {CHECK: {"binding": b}}
    assert unchanged_unbound_field_conflicts(evidence) == [
        {"check": CHECK, "assertion": KEEP, "unbound_field": f"{SCOPE}.notes.text", "field": "notes"}]
    for branch in b["any_of"]:
        branch[0]["ignore_fields"] = ["notes"]
    assert unchanged_unbound_field_conflicts(evidence) == []


def test_waivers_only_conflict_in_same_check_env_and_collection():
    b = binding("notes", ignored=["notes"])
    b["unbound_fields"].update({"Other.contacts.status": "Incidental", f"{ENV}.accounts.status": "Incidental"})
    other = {"unbound_fields": {f"{SCOPE}.status": "Incidental"}}
    assert unchanged_unbound_field_conflicts({CHECK: {"binding": b}, "other": {"binding": other}}) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("resolution", ["ignore_notes", "remove_waiver"])
async def test_propose_repairs_once_without_tools(monkeypatch, resolution):
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": name}} for name in ("Env_mark", "get_contact")])
    context.start_turn()
    initial = {ENV: {"contacts": {"CNT-0002": {"notes": "Original"}}}}
    context.current_turn.init_state = initial
    gen = NS(propose_agent=NS(), config=NS(max_plan_calls=3), context_manager=GenContextManager())
    task = Task(spec=_design())
    reference = NS(final_state=initial, trajectory=[], termination_reason="assistant_final")
    monkeypatch.setattr(execute, "execute_calls", lambda *args: (reference, None))
    modes = []

    async def loop(gen, context, agent, prompt, *, sub_id, allow_tools=True, **kwargs):
        packet = _bound_proposal()
        b = binding("notes")
        steps = []
        modes.append(allow_tools)
        if allow_tools:
            gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
            steps.append({"role": "assistant", "tools": [{"name": "get_contact"}]})
        else:
            feedback = gen.context_manager.get_prompt(context.id, sub_id)
            assert KEEP in feedback and f"{SCOPE}.notes" in feedback
            if resolution == "ignore_notes":
                b["assertions"][0]["ignore_fields"].append("notes")
            else:
                del b["unbound_fields"]
        target = packet["evidence"]["finish"]["binding"]
        target["assertions"].extend(b.pop("assertions"))
        target.update(b)
        return [*steps, {"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}

    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    result = await propose.propose.__wrapped__(gen, context, task, sub_id="repair")
    assert modes == [True, False]
    assert unchanged_unbound_field_conflicts(result["evidence"]) == []
    assert task.reference is reference
