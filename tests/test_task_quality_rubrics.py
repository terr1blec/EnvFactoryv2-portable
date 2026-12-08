"""Optional semantic annotations and outcome-first counterexamples, not NLP proofs."""
from copy import deepcopy

import pytest

from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.query_gen.review import parse_review
from src.gen.task_contract import (
    MAX_INITIAL_CHECKS, parse_task_spec,
)
from src.gen.task_quality import review_quality_metrics
from src.utils.decorator import ModelOutputValidationError
from tests.test_query_gen_semantic_review import _case, _compile_contract, _outcome_contract


def _annotation(check_id="repair", dimensions=None):
    return {"check_id": check_id, "dimensions": dimensions or ["identity_relation", "source_fidelity"],
            "evidence": "The owning repair intent and facts comparison join WO-7 to its signed inspection content."}


def test_legacy_review_remains_valid_and_semantics_missing_is_unknown():
    spec, request, evidence, packet = _case()
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"] and "check_semantics" not in result["items"]["quality"]
    metrics = review_quality_metrics(result["items"])
    assert metrics["check_semantics_status"] == "unknown"
    assert metrics["check_dimensions"] is None and metrics["valid_check_semantics"] is None
    assert metrics["consumer_selected_count"] == 0  # An explicitly empty choices list is different.


def test_optional_multi_dimension_check_is_a_review_report_not_host_semantic_proof():
    spec, request, evidence, packet = _case()
    packet["quality"]["check_semantics"] = [_annotation()]
    result = parse_review(packet, spec, request, evidence)
    assert result["accepted"]
    metrics = review_quality_metrics(result["items"])
    assert metrics["check_semantics_status"] == "reported"
    assert metrics["check_dimensions"] == ["identity_relation", "source_fidelity"]
    assert metrics["valid_check_semantics"] == [_annotation()]
    assert metrics["source"] == "review" and metrics["attribution_status"] == "review_reported"
    assert metrics["calibration"] == "unmeasured"
    assert "host_verified" not in repr(metrics)


@pytest.mark.parametrize("annotations", [
    None, {}, [None], [{}],
    [_annotation("missing")], [_annotation(), _annotation()],
    [{**_annotation(), "check_id": ["repair"]}],
    [{**_annotation(), "dimensions": []}],
    [{**_annotation(), "dimensions": "identity_relation"}],
    [{**_annotation(), "dimensions": ["state"]}],
    [{**_annotation(), "dimensions": ["identity_relation", "identity_relation"]}],
    [{**_annotation(), "dimensions": [{}]}],
    [{**_annotation(), "evidence": " \n"}], [{**_annotation(), "evidence": True}],
    [{**_annotation(), "weight": 2}],
])
def test_optional_semantics_rejects_bad_ids_enums_duplicates_or_evidence(annotations):
    spec, request, evidence, packet = _case()
    packet["quality"]["check_semantics"] = annotations
    with pytest.raises(ModelOutputValidationError, match="check_semantics"):
        parse_review(packet, spec, request, evidence)


@pytest.mark.parametrize("annotations", [[], [_annotation()]])
def test_unannotated_checks_are_partial_not_semantically_empty(annotations):
    items = {"checks": [{"check_id": "repair"}, {"check_id": "preserve"}],
             "quality": {"check_semantics": annotations, "choices": []}, "levers": []}
    metrics = review_quality_metrics(items)
    assert metrics["check_semantics_status"] == "partial"
    assert metrics["check_dimensions"] == (["identity_relation", "source_fidelity"] if annotations else [])


@pytest.mark.parametrize("defect", ["satisfiable", "coverage", "naturalness", "intent_drift"])
def test_semantic_tags_do_not_override_tier1_or_existing_quality_gates(defect):
    spec, request, evidence, packet = _case()
    packet["quality"]["check_semantics"] = [_annotation()]
    if defect == "satisfiable":
        packet["clauses"][0].update(satisfiable="unknown", why="The public rule does not resolve conflicting authorities")
    elif defect == "coverage":
        packet["clauses"][0].update(coverage="missing", why="The full requested affected set is not compared")
    else:
        packet["quality"][defect] = "An unrelated procedural addition conflicts with the original coherent business request"
    result = parse_review(packet, spec, request, evidence)
    assert not result["accepted"] and result["feedback"]
    if defect == "satisfiable":
        assert result["feedback"][0]["owner"] == "design"


def test_semantic_dimensions_remain_review_metadata_not_design_fields():
    spec, _, _, _ = _case()
    authored = {"goal": spec.goal, "rationale": spec.rationale, "levers": [], "checks": [{
        "id": "repair", "intent": spec.checks[0].intent, "mistake": spec.checks[0].mistake,
        "evidence_kind": "state", "dimensions": ["source_fidelity"],
    }]}
    with pytest.raises(ModelOutputValidationError, match="Each Design check"):
        parse_task_spec(authored, authoring=True)


def test_supperclub_maximum_price_and_headcount_boundaries_are_material_without_extra_checks():
    request = "Set the highest public permitted menu price with minimum 1 and no maximum headcount."
    expected = {"price": 41, "minimum": 1, "maximum": None}
    spec, evidence, packet = _outcome_contract(request, expected)
    packet["quality"]["check_semantics"] = [_annotation("outcome", ["optimality", "outcome_correctness"])]
    evidence["outcome"]["binding"]["assertions"][0]["sources"].append({
        "kind": "initial", "env": "Desk", "path": ["policy", "max_price"], "tool": "Desk_get_policy",
    })
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "outputs", env="Desk").values())
''')
    opening = {"Desk": {"policy": {"max_price": 41}, "outputs": {}}}
    final = deepcopy(opening)
    final["Desk"]["outputs"]["menu"] = expected.copy()
    assert grader.evaluate([], opening, final).success
    for field, wrong in (("price", 40), ("minimum", 12), ("maximum", 12)):
        changed = deepcopy(final)
        changed["Desk"]["outputs"]["menu"][field] = wrong
        report = grader.evaluate([], opening, changed)
        assert not report.error and not report.success
    assert len(spec.checks) == 1 <= MAX_INITIAL_CHECKS


def test_boxoffice_same_amount_different_people_needs_identity_and_complete_set():
    request = "Match and record every authorized payment using the public payer and booking relationship."
    expected = [{"payment": "P1", "person": "Alex", "amount": 128},
                {"payment": "P2", "person": "Sam", "amount": 128}]
    spec, evidence, packet = _outcome_contract(request, expected[0])
    evidence["outcome"]["binding"]["assertions"][0]["expected"] = expected
    packet["quality"]["check_semantics"] = [_annotation("outcome", ["identity_relation", "set_completeness"])]
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "outputs", env="Desk").values())
''')
    opening = {"Desk": {"outputs": {}}}

    def evaluate(rows):
        return grader.evaluate([], opening, {"Desk": {"outputs": {str(index): row for index, row in enumerate(rows)}}})

    assert evaluate(list(reversed(expected))).success  # Set order and allocated IDs are not the contract.
    for wrong in (expected[:1], [*expected, expected[0]],
                  [expected[0], {**expected[1], "person": "Alex"}],
                  [{**expected[0], "person": "Sam"}, {**expected[1], "person": "Alex"}]):
        report = evaluate(wrong)
        assert not report.error and not report.success
    assert len(spec.checks) == 1  # No per-payment reward padding.


def test_adagency_local_caps_cannot_hide_global_budget_or_wrong_public_cost_priority():
    request = "Reallocate the whole budget under the public channel caps and minimum, prioritizing lower conversion cost."
    expected = {"total_matches": True, "caps_hold": True, "minimum_holds": True, "cost_priority": True}
    spec, evidence, packet = _outcome_contract(request, expected)
    binding = evidence["outcome"]["binding"]
    binding["mutations"][0]["fields"] = [[name] for name in ("radio", "search", "social")]
    packet["quality"]["check_semantics"] = [_annotation("outcome", ["joint_feasibility", "optimality"])]
    assert parse_review(packet, spec, request, evidence)["accepted"]
    grader = _compile_contract(spec, evidence, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    policy = initial_state["Desk"]["policy"]
    cap = policy["budget"] * policy["cap_fraction"]
    return [{"@record": row["@record"],
             "total_matches": row["radio"] + row["search"] + row["social"] == policy["budget"],
             "caps_hold": max(row["radio"], row["search"], row["social"]) <= cap,
             "minimum_holds": row["radio"] == policy["radio_spend"] and row["social"] >= policy["social_min"],
             "cost_priority": row["search"] == min(cap, policy["budget"] - policy["radio_spend"] - policy["social_min"])}
            for row in table(final_state, "outputs", env="Desk").values()]
''')
    opening = {"Desk": {"outputs": {}, "policy": {"budget": 1000, "cap_fraction": 0.45,
        "radio_spend": 200, "social_min": 200, "search_cost": 10, "social_cost": 20}}}

    def evaluate(search, social):
        final = deepcopy(opening)
        final["Desk"]["outputs"]["allocation"] = {"radio": 200, "search": search, "social": social}
        return grader.evaluate([], opening, final)

    assert evaluate(450, 350).success
    for wrong in ((450, 400), (350, 450), (600, 200)):
        report = evaluate(*wrong)
        assert not report.error and not report.success and report.reward == 0
    assert len(spec.checks) == 1


def test_reward_stays_unweighted_and_source_transfer_partial_credit_is_independent():
    spec = GradeSpec(subgoals=[CheckSpec("source", "Correct source"), CheckSpec("mirror", "Faithful copy")],
                     constraints=[CheckSpec("preserve", "Keep protected commitment")])
    grader = compile_grade_fcn(bind_grade_spec(spec, '''
def evaluate(trajectory, initial_state, final_state):
    return verdict({"source": (final_state["source"] == 10, {}),
                    "mirror": (final_state["mirror"] == final_state["source"], {}),
                    "preserve": (final_state["protected"] == initial_state["protected"], {})})
'''))
    opening = {"protected": "signed"}
    core_wrong = grader.evaluate([], opening, {"source": 9, "mirror": 9, "protected": "signed"})
    mirror_wrong = grader.evaluate([], opening, {"source": 10, "mirror": 9, "protected": "signed"})
    assert core_wrong.reward == mirror_wrong.reward == 0.5
    assert not core_wrong.success and not mirror_wrong.success
    assert grader.evaluate([], opening, {"source": 10, "mirror": 10, "protected": "signed"}).success
    violated = grader.evaluate([], opening, {"source": 10, "mirror": 10, "protected": "changed"})
    assert not violated.success and violated.reward == 0
