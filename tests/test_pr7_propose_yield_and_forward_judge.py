import json
from importlib import import_module
from types import SimpleNamespace as NS

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import QueryGenConfig
from src.gen.query_gen.execute import require_reference_delivery
from src.gen.query_gen.prompts import PROPOSE_HARD_MODE_ADDENDUM
from src.gen.query_gen.query import Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenContext
from src.rewards.answer_delivery import diagnose_delivery_missing, evaluate_delivery
from src.utils.decorator import ModelOutputValidationError
from test_query_gen_construction import _bound_proposal, _design


KEY = "ENG-2026-0187"
SUM = "Subtotal $11,000.00 + expense $1,345.00 = total $12,345.00"


def contract(key=None, field="total", kind="amount:USD", value=12345.0):
    fields = {key: "id"} if key else {}
    row = {key: KEY} if key else {}
    return [dict(check="finish", assertion="done", quote="Report total", key=key,
                 fields={**fields, field: kind}, expected=[{**row, field: value}])]


def require(entries, reply):
    e, = entries
    evidence = {e["check"]: {"binding": {
        "assertions": [{"id": e["assertion"], "expected": e["expected"]}],
        "answer_facts": [{k: e[k] for k in ("assertion", "quote", "key", "fields")}],
    }}}
    require_reference_delivery(evidence, [{"role": "assistant", "content": reply}])


@pytest.mark.parametrize("key", [None, "engagement_id"])
def test_competing_amounts(key):
    reply = f"{KEY}: {SUM}\nENG-2026-9999: $99" if key else SUM
    entries = contract(key)
    row = KEY if key else 0
    problem, = diagnose_delivery_missing(entries, reply)
    assert problem == {
        "check": "finish", "assertion": "done", "row": row, "key_field": key, "field": "total",
        "type": "amount:USD", "expected": 12345.0, "reason": "competing_or_wrong_values_in_scope",
        "observed": ["11000 USD", "1345 USD", "12345 USD"],
    }
    assert evaluate_delivery(entries, reply) == {"passed": False, "evidence": {
        "missing": [{"check": "finish", "assertion": "done", "row": row, "fields": ["total"]}],
        "missing_count": 1, "matched_rows": 0, "total_rows": 1, "reply_chars": len(reply),
    }}
    with pytest.raises(ModelOutputValidationError) as exc:
        require(entries, reply)
    assert str(exc.value).startswith("reference_reply does not state the requested answer facts the host grades: "
                                     + json.dumps([problem]))
    assert "anywhere in reference_reply when key_field is null" in str(exc.value)


def test_key_absent_and_limit():
    entries = contract("engagement_id")
    problems = diagnose_delivery_missing(entries, None)
    assert [p["field"] for p in problems] == ["engagement_id", "total"]
    assert all(p["reason"] == "row_key_not_found" and p["key_field"] == "engagement_id"
               and p["row"] == KEY and "observed" not in p for p in problems)
    assert diagnose_delivery_missing(entries, None, limit=1) == problems[:1]
    assert diagnose_delivery_missing(entries, None, limit=0) == []


@pytest.mark.parametrize("kind,expected,reply", [
    ("amount:USD", 12345.0, "Total 12,345.00"), ("instant", "2026-01-01T12:00:00Z", "2026-01-01 12:00"),
])
def test_untyped(kind, expected, reply):
    problem, = diagnose_delivery_missing(contract(kind=kind, value=expected), reply)
    assert (problem["type"], problem["expected"], problem["reason"]) == (
        kind, expected, "missing_or_untyped_value_in_scope")
    assert "observed" not in problem


@pytest.mark.parametrize("kind,expected,reply,observed", [
    ("number:hours", 2, "2 hours then 3 hours", ["2", "3"]),
    ("instant", "2026-01-01T12:00:00Z", "2026-01-01 12:00 EST", ["2026-01-01T17:00:00+00:00"]),
    ("status", "open", "not open", ["not open"]),
    ("reason", ["duplicate", "copied"], "ruled out duplicate", ["not duplicate"]),
    ("number", 9, "0 1 2 3 4 5 6 7 8 9", list("012345")),
])
def test_other_typed_conflicts(kind, expected, reply, observed):
    problem, = diagnose_delivery_missing(contract(kind=kind, value=expected), reply)
    assert problem["reason"] == "competing_or_wrong_values_in_scope"
    assert problem["observed"] == observed


def test_passing_scoped_reply():
    entries = contract("engagement_id")
    reply = f"{KEY}: $12,345\nENG-2026-9999: $99"
    assert diagnose_delivery_missing(entries, reply) == []
    assert evaluate_delivery(entries, reply) == {"passed": True, "evidence": {
        "missing": [], "missing_count": 0, "matched_rows": 1, "total_rows": 1, "reply_chars": len(reply),
    }}
    require(entries, reply)


def test_contradictory_id_on_repeated_key_reports_only_failing_mention():
    entries = contract("engagement_id", "owner", "id", "ALICE")
    entries[0]["expected"].append({"engagement_id": "ENG-2026-0188", "owner": "BOB"})
    reply = f"{KEY}: ALICE\n{KEY}: BOB\nENG-2026-0188: BOB"
    problem, = diagnose_delivery_missing(entries, reply)
    assert (problem["field"], problem["reason"], problem["observed"]) == (
        "owner", "competing_or_wrong_values_in_scope", ["bob"])


@pytest.mark.parametrize("kind,header,observed", [
    ("amount:USD", "Charge (USD)", ["42 USD"]), ("number:hours", "Duration (hours)", ["42"]),
])
def test_table_header_types_are_used_in_diagnostics(kind, header, observed):
    entries = contract("engagement_id", kind=kind)
    reply = f"| Engagement | {header} |\n|---|---|\n| {KEY} | 42 |"
    problem, = diagnose_delivery_missing(entries, reply)
    assert (problem["reason"], problem["observed"]) == ("competing_or_wrong_values_in_scope", observed)


@pytest.mark.parametrize("tier,configured,effort,tokens", [
    ("standard", None, "low", 65536), ("hard", None, "low", 65536),
    ("standard", 16384, "low", 65536), ("hard", 16384, "low", 65536),
    ("hard", 65536, "low", 65536),
])
def test_tiered_routing(tier, configured, effort, tokens):
    settings = {"forward_judge": {"max_tokens": configured}} if configured else {}
    cfg = QueryGenConfig(difficulty_tier=tier, enable_tiered_routing=True, agent_settings=settings)
    assert cfg.agent_settings["backward_judge"] == {"effort": "none", "max_tokens": 16384}
    assert cfg.agent_settings["forward_judge"] == {"effort": effort, "max_tokens": tokens}


@pytest.mark.asyncio
@pytest.mark.parametrize("tier,needed,cap", [("hard", 5, 6), ("hard", 6, 6), ("hard", 7, 6), ("standard", 6, 6), ("standard", 7, 6)])
async def test_tool_free_binding_repairs(monkeypatch, tier, needed, cap):
    module = import_module("src.gen.query_gen.propose")
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    gen = NS(propose_agent=NS(name="Propose"), config=NS(max_plan_calls=3, difficulty_tier=tier),
             context_manager=GenContextManager())
    task, tools_enabled = Task(spec=_design()), []

    async def loop(gen, context, agent, prompt, *, sub_id, allow_tools=True, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        packet = _bound_proposal()
        packet["evidence"]["finish"]["binding"]["answer_facts"] = [{
            "assertion": "done", "quote": "Mark Alice done", "fields": {"name": "id"},
            "key": "name" if len(tools_enabled) == needed else "unknown",
        }]
        tools_enabled.append(allow_tools)
        steps = [{"role": "assistant", "tools": [{"name": "Env_mark"}]}] if allow_tools else []
        return [*steps, {"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}

    monkeypatch.setattr(module, "run_public_tool_loop", loop)
    monkeypatch.setattr(module, "_require_disposed_choices", lambda *_: None)
    attempt = module.propose.__wrapped__(gen, context, task, sub_id="repair")
    if needed > cap:
        with pytest.raises(ModelOutputValidationError, match="key must be one of its fields typed id"):
            await attempt
    else:
        proposal = await attempt
        assert proposal["evidence"]["finish"]["binding"]["answer_facts"][0]["key"] == "name"
    assert tools_enabled == [True] + [False] * min(needed, cap)
    assert task.construction["exploration"]["tool_calls"] == 1


def test_versioned_correction_guidance():
    prompt = " ".join(PROPOSE_HARD_MODE_ADDENDUM.split())
    assert "Do not pin version=1" in prompt
    assert "versioned corrections or void-and-replacement recovery" in prompt
    assert "bind the current/latest active version's business fields" in prompt
