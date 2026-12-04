import json
from types import SimpleNamespace as NS

import pytest

from src.gen.grade_gen.bindings import prune_stale_unbound_fields, stale_unbound_field_conflicts
from src.gen.query_gen.prompts import PROPOSE_HARD_MODE_ADDENDUM, REVIEW_AGENT_PROMPT
from src.gen.query_gen.review import ReviewContext, get_review_agent_instructions, parse_review
from src.utils.decorator import ModelOutputValidationError


HELD = "blocked_loads_held"
RELEASED = "compliant_loads_released"
FIELD = "NorthBranchLogging.load_tickets.released_to_carrier_at"


@pytest.fixture
def cold_brook():
    evidence = {
        HELD: {"binding": {"assertions": [{"id": "held_current", "op": "rows_equal",
                                          "fields": ["released_to_carrier_at"],
                                          "expected": [{"released_to_carrier_at": None}], "sources": []}]}},
        RELEASED: {"binding": {"unbound_fields": {FIELD: "Carrier departure time may vary."}}},
    }
    spec = NS(goal="Hold blocked loads.", levers=[], checks=[
        NS(id=key, intent=key, evidence_kind="state") for key in evidence])
    return spec, evidence


def review_problem(spec, evidence, problem, check_id=HELD):
    checks = [{"check_id": check.id, "problem": problem if check.id == check_id else "",
               "verdict": "propose" if check.id == check_id else "ok"} for check in spec.checks]
    return parse_review({"checks": checks, "levers": [], "clauses": []}, spec, "", evidence)


def test_summary_above_evidence_lists_only_each_checks_own_keys(cold_brook):
    spec, evidence = cold_brook
    evidence[RELEASED]["binding"]["unbound_fields"]["NorthBranchLogging.load_tickets.cost"] = "May vary"
    ctx = ReviewContext(id="cold", query="", spec=spec, evidence=evidence, executed_calls=[], history="", tools="")
    prompt = get_review_agent_instructions(NS(context=ctx), None)
    summary = prompt.split("\n# Per-Check Unbound Fields Summary\n")[1].split("\n# Goal-to-Task Evidence\n")[0]
    assert json.loads(summary) == {HELD: [], RELEASED: ["NorthBranchLogging.load_tickets.cost", FIELD]}


@pytest.mark.parametrize("problem", [
    f"{HELD}.unbound_fields declares {FIELD} (the carrier-departure instant) unbound, "
    "but held_current freezes released_to_carrier_at to null.",
    f"unbound_fields lists `{FIELD}`.",
    f"{HELD} marks {FIELD} in unbound_fields.",
])
def test_misattribution_retries_review_not_propose(cold_brook, problem):
    with pytest.raises(ModelOutputValidationError) as caught:
        review_problem(*cold_brook, problem)
    assert f"{HELD}.unbound_fields" in str(caught.value)
    assert "actually contains []" in str(caught.value)
    assert RELEASED in str(caught.value) and FIELD in str(caught.value)


@pytest.mark.parametrize(("check_id", "problem"), [
    (RELEASED, f"{RELEASED}.unbound_fields declares {FIELD} unbound."),
    (HELD, f"{FIELD} is missing from unbound_fields."),
    (HELD, f"Add {FIELD} to unbound_fields."),
    (HELD, f"{FIELD} should be in unbound_fields."),
    (HELD, f"{FIELD} is not in unbound_fields."),
    (HELD, f"{HELD}.unbound_fields does not list {FIELD}."),
    (HELD, f"If {HELD}.unbound_fields lists {FIELD}, that would conflict."),
    (HELD, f"{RELEASED}.unbound_fields includes {FIELD}, but held_current freezes it."),
])
def test_grounded_and_missing_field_findings_still_block_candidate(cold_brook, check_id, problem):
    result = review_problem(*cold_brook, problem, check_id)
    assert not result["accepted"]
    assert result["feedback"][0]["problem"] == problem


def test_existing_parent_waiver_covers_nested_citation(cold_brook):
    result = review_problem(*cold_brook, f"unbound_fields includes {FIELD}.timestamp.", RELEASED)
    assert not result["accepted"]


@pytest.mark.parametrize(("branch", "scope"), [
    (True, "Env.tickets"),
    (False, "Env.manifests"),
    (False, "Env.tickets and Env.manifests"),
])
def test_prune_only_stale_waiver_in_alternative_or_mixed_scope(branch, scope):
    initial = {"Env": {"tickets": {"A": {"status": "open"}}}}
    final = {"Env": {"tickets": {"A": {"status": "closed"}}}}
    trace = [{"role": "assistant", "tools": [{"name": "close", "arguments": {"status": "closed"}}]},
             {"role": "tool", "tools": [{"name": "close", "result": "ok"}]}]
    waived = "Env.tickets.status" if branch else "Env.manifests.status"
    row = {"id": "current", "op": "rows_include", "scope": scope, "fields": ["status"],
           "expected": [{"status": "closed"}], "sources": [{"env": "Env", "path": ["tickets"]}]}
    binding = {"assertions": [] if branch else [row], "unbound_fields": {waived: "May vary", FIELD: "May vary"}}
    if branch:
        binding["any_of"] = [[row]]
    evidence = {"outcome": {"binding": binding}}
    expected = [{"assertion": "current", "check": "outcome", "compared_field": "status", "unbound_field": waived}]
    assert stale_unbound_field_conflicts(evidence, initial, final, trace) == expected
    assert prune_stale_unbound_fields(evidence, initial, final, trace) == expected
    assert binding["unbound_fields"] == {FIELD: "May vary"}


def test_review_and_ordering_prompt_contracts():
    assert "strictly per-check" in REVIEW_AGENT_PROMPT
    assert "# Per-Check Unbound Fields Summary" in REVIEW_AGENT_PROMPT
    assert '"trajectory": true to an ordered assertion in that check' in PROPOSE_HARD_MODE_ADDENDUM
    assert "target state invariant" in PROPOSE_HARD_MODE_ADDENDUM
