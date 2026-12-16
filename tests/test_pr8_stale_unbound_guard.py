import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from src.gen import GenContextManager
from src.gen.grade_gen.bindings import prune_stale_unbound_fields, stale_unbound_field_conflicts, undisposed_choices
from src.gen.query_gen import execute, propose
from src.gen.query_gen.prompts import PROPOSE_AGENT_PROMPT
from src.gen.query_gen.query import Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenContext
from src.utils.decorator import ModelOutputValidationError
from test_query_gen_construction import _bound_proposal, _design


def row(collection, *fields, **overrides):
    return {"id": "prices", "op": "rows_equal", "sources": [
        {"kind": "state", "env": "ClientBilling", "path": [collection]}],
        "fields": list(fields), "expected": [{field: 2 for field in fields}], **overrides}


def entry(assertions, *waived):
    return {"binding": {"assertions": assertions, "unbound_fields": {
        f"ClientBilling.{path}": "Not required" for path in waived}}}


def test_same_check_conflicts_are_sorted_and_deduplicated():
    pricing = "supplemental_invoice_pricing"
    time_scope = "supplemental_invoice_time_scope"
    prices = row("time_entries", "hours", "role_code")
    evidence = {
        time_scope: entry([row("invoices", "role_code", op="rows_include")],
                          "invoices.lines.3.role_code", "invoices.lines.2.role_code"),
        pricing: entry([prices, dict(prices, id="other")], "time_entries.role_code", "time_entries.hours"),
    }
    assert stale_unbound_field_conflicts(evidence, {}, {}, []) == [
        {"check": check, "unbound_field": f"ClientBilling.{path}", "assertion": "prices", "compared_field": field}
        for check, path, field in [
            (pricing, "time_entries.hours", "hours"), (pricing, "time_entries.role_code", "role_code"),
            (time_scope, "invoices.lines.2.role_code", "role_code"), (time_scope, "invoices.lines.3.role_code", "role_code"),
        ]
    ]


def test_full_path_preferred_over_leaf():
    evidence = {"c": entry([row("invoices", "lines.2.role_code", "role_code")], "invoices.lines.2.role_code")}
    conflict, = stale_unbound_field_conflicts(evidence, {}, {}, [])
    assert conflict["compared_field"] == "lines.2.role_code"


def test_compared_parent_field_catches_child_waiver():
    evidence = {"c": entry([row("invoice_drafts", "charge_refs")], "invoice_drafts.charge_refs.version")}
    conflict, = stale_unbound_field_conflicts(evidence, {}, {}, [])
    assert conflict == {
        "check": "c",
        "unbound_field": "ClientBilling.invoice_drafts.charge_refs.version",
        "assertion": "prices",
        "compared_field": "charge_refs",
    }


@pytest.mark.parametrize("evidence", [
    {"A": entry([row("time_entries", "hours")]), "B": entry([row("time_entries", "cost")], "time_entries.hours")},
    {"c": entry([row("time_entries", "time_entry_id", expected=[])], "time_entries.time_entry_id")},
    {"c": entry([row("time_entries", "status", "same_status")], "time_entries.status")},
    {"c": entry([row("invoices", "status")], "time_entries.status")},
    {"c": entry([row("time_entries", "hours")], "time_entries.time_entry_id")},
    {"c": entry([{"id": "keep", "op": "unchanged", "ignore_fields": ["hours"]}], "time_entries.hours")},
])
def test_legitimate_waivers(evidence):
    original = deepcopy(evidence)
    assert stale_unbound_field_conflicts(evidence, {}, {}, []) == []
    assert prune_stale_unbound_fields(evidence, {}, {}, []) == []
    assert evidence == original


def test_named_mutation_scope_overrides_lookup_source():
    initial = {"ClientBilling": {"invoices": {"A": {"status": "open"}}}}
    final = {"ClientBilling": {"invoices": {"A": {"status": "closed"}}}}
    trace = [{"role": "assistant", "tools": [{"name": "close", "arguments": {"status": "closed"}}]},
             {"role": "tool", "tools": [{"name": "close", "result": "ok"}]}]
    evidence = {"c": entry([row("time_entries", "status", scope="ClientBilling.invoices")],
                           "invoices.status", "time_entries.status")}
    conflict, = stale_unbound_field_conflicts(evidence, initial, final, trace)
    assert conflict["unbound_field"] == "ClientBilling.invoices.status"


def test_prune_exact_leaf_and_parent_matches():
    assertion = row("invoices", "amount", "role_code", "charge_refs")
    evidence = {"a": entry([assertion], "invoices.amount", "invoices.lines.2.role_code",
                           "invoices.charge_refs.version", "invoices.generated_id"),
                "b": entry([assertion], "invoices.amount")}
    conflicts = stale_unbound_field_conflicts(evidence, {}, {}, [])
    assert [(c["check"], c["compared_field"]) for c in conflicts] == [
        ("a", "amount"), ("a", "charge_refs"), ("a", "role_code"), ("b", "amount")]
    assert prune_stale_unbound_fields(evidence, {}, {}, []) == conflicts
    assert evidence["a"] == entry([assertion], "invoices.generated_id")
    assert evidence["b"] == {"binding": {"assertions": [assertion]}}
    assert stale_unbound_field_conflicts(evidence, {}, {}, []) == []


def test_require_disposed_choices_records_pruned_fields():
    evidence = {"c": entry([row("time_entries", "hours", "role_code")], "time_entries.hours", "time_entries.role_code")}
    conflicts = stale_unbound_field_conflicts(evidence, {}, {}, [])
    task = Task(spec=_design())
    reference = NS(final_state={}, trajectory=[])
    assert propose._require_disposed_choices(NS(config=NS()), NS(current_turn=NS(init_state={})),
                                             {"evidence": evidence}, "repair", task, reference=reference) is reference
    assert task.construction["auto_pruned_unbound_fields"] == conflicts
    assert "unbound_fields" not in evidence["c"]["binding"]


def test_require_disposed_choices_rejects_record_exposed_by_pruning():
    initial = {"ClientBilling": {"invoices": {"A": {"status": "open"}, "B": {"status": "open"}}}}
    final = {"ClientBilling": {"invoices": {"A": {"status": "closed"}, "B": {"status": "closed"}}}}
    trace = [{"role": "assistant", "tools": [{"name": "close", "arguments": {"status": "closed"}}]},
             {"role": "tool", "tools": [{"name": "close", "result": "ok"}]}]
    assertion = row("invoices", "id", "status", expected=[{"id": "A", "status": "closed"}])
    evidence = {"c": entry([assertion], "invoices.status")}
    assert undisposed_choices(evidence, initial, final, trace) == []
    with pytest.raises(ModelOutputValidationError, match=r"ClientBilling\.invoices\.status") as exc:
        propose._require_disposed_choices(NS(config=NS()), NS(current_turn=NS(init_state=initial)),
                                         {"evidence": evidence}, "repair", reference=NS(final_state=final, trajectory=trace))
    assert '"B": "closed"' in str(exc.value)
    assert "unbound_fields" not in evidence["c"]["binding"]


def test_prompt_requires_assertion_local_sources():
    prompt = " ".join(PROPOSE_AGENT_PROMPT.split())
    assert "every frozen literal" in prompt and "that assertion's own sources list" in prompt
    assert "never borrows sources from other assertions or global tool_calls" in prompt


@pytest.mark.asyncio
async def test_propose_prunes_stale_key_in_one_turn(monkeypatch):
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    gen = NS(propose_agent=NS(), config=NS(max_plan_calls=3), context_manager=GenContextManager())
    task = Task(spec=_design())
    reference = NS(final_state={}, trajectory=[], termination_reason="assistant_final")
    monkeypatch.setattr(execute, "execute_calls", lambda *args: (reference, None))
    modes = []

    async def loop(gen, context, agent, prompt, *, sub_id, allow_tools=True, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        packet = _bound_proposal()
        steps = []
        if allow_tools:
            packet["evidence"]["finish"]["binding"]["unbound_fields"] = {"Env.records.done": "May vary"}
            steps.append({"role": "assistant", "tools": [{"name": "Env_mark"}]})
        modes.append(allow_tools)
        return [*steps, {"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}

    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    result = await propose.propose(gen, context, task, sub_id="repair")
    assert modes == [True]
    assert not result["evidence"]["finish"]["binding"].get("unbound_fields")
    assert task.reference is reference
