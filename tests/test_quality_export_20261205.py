"""Quality adapter and waiver regression tests on in-memory/temporary task bundles."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from src.data import process_data
from src.gen.task_quality import quality_acceptance, review_quality_metrics
from tests.test_export_rows import qualified_task, two_phase_task  # Reuse frozen qualification fixtures.


def _choice(id="choose", kind="consumer_selected", decision="Choose the public policy branch", evidence="Public record distinguishes the alternatives"):
    return {"id": id, "kind": kind, "decision": decision, "evidence": evidence}


def _items(choices=None, levers=None):
    return {"checks": [{"check_id": "outcome"}],
            "quality": {"family": "planning_allocation", "presentation": "brief",
                        "choices": [_choice()] if choices is None else choices},
            "levers": [{"lever": "derivation", "choice_id": "choose", "leak": ""}] if levers is None else levers}


def _task(items):
    return {"construction": {"judges": {"review": {"items": items}}}}


def _acceptance(status):
    return {"status": status, "reasons": ["naturalness"] if status == "waived" else [],
            "repair_count": 1, "source": "review"}


def _manager():
    return SimpleNamespace(builtin_servers=(), filter_tools=lambda envs: [])


def _selected(sample, index=0):
    return sample["scenarios"][0]["turns"][index]["best_task"]


def test_legacy_decision_evidence_and_compact_choice_join_report_the_same_lever():
    compact = _items()
    legacy = deepcopy(compact)
    legacy["quality"].pop("choices")
    legacy["levers"] = [{"lever": "derivation", "decision": _choice()["decision"],
                         "evidence": _choice()["evidence"], "leak": ""}]
    for items in (legacy, compact):
        saved = deepcopy(items)
        metrics = process_data._task_metrics(_task(items), {})["quality"]
        assert metrics["realized_levers"] == ["derivation"]
        assert metrics["realized_levers_status"] == "reported"
        assert metrics["source"] == "review" and metrics["calibration"] == "unmeasured"
        assert metrics["attribution_status"] == "review_reported"
        assert items == saved
    assert review_quality_metrics(legacy)["consumer_selected_count"] is None
    assert review_quality_metrics(compact)["consumer_selected_count"] == 1


def test_missing_quality_choices_and_levers_are_not_measured_zero():
    missing = process_data._task_metrics({}, {})
    assert "quality" not in missing and missing["quality_status"] == "unknown"
    compact_without_choices = _items()
    compact_without_choices["quality"].pop("choices")
    metrics = review_quality_metrics(compact_without_choices)
    assert metrics["choices_status"] == metrics["realized_levers_status"] == "unknown"
    assert metrics["consumer_selected_count"] is None and metrics["realized_levers"] is None
    compact_without_levers = _items()
    compact_without_levers.pop("levers")
    assert review_quality_metrics(compact_without_levers)["realized_levers"] is None
    routine = review_quality_metrics(_items(choices=[], levers=[]))
    assert routine["consumer_selected_count"] == 0 and routine["realized_levers"] == []
    assert routine["choices_status"] == routine["realized_levers_status"] == "reported"


@pytest.mark.parametrize("choices", [
    [_choice(kind="public_given")], [_choice(kind="tool_computed")],
    [_choice(kind="invented_kind")], [_choice(evidence="")], [_choice(decision=" ")],
    [_choice(id="missing")], [_choice(id=["choose"])], [None],
    [_choice(), _choice(id="choose", decision="A different branch")],
    [_choice(), _choice(id="alias", decision=" CHOOSE the public POLICY branch ")],
])
def test_invalid_nonconsumer_and_duplicate_choice_joins_cannot_realize_levers(choices):
    metrics = review_quality_metrics(_items(choices=choices))
    assert metrics["realized_levers"] == []
    assert metrics["realized_levers_status"] == "partial"
    assert metrics["calibration"] == "unmeasured"


@pytest.mark.parametrize("leak", ["Use branch A", {"span_id": "unresolved-address"}, [], 1])
@pytest.mark.parametrize("compact", [False, True])
def test_leaks_and_unresolved_leak_addresses_never_earn_residual_credit(leak, compact):
    items = _items()
    item = items["levers"][0]
    item["leak"] = leak
    if not compact:
        item.pop("choice_id")
        item.update(decision="Choose the branch", evidence="Public input")
    metrics = review_quality_metrics(items)
    assert metrics["realized_levers"] == []
    if compact:
        assert metrics["consumer_selected_count"] == 0 and metrics["choices_status"] == "partial"


def test_compact_invalid_join_does_not_fall_back_to_legacy_decision_prose():
    items = _items()
    items["levers"][0].update(choice_id="missing", decision="Invented fallback", evidence="Copied legacy evidence")
    assert review_quality_metrics(items)["realized_levers"] == []


def test_multiple_materializations_of_one_choice_count_once_and_invalid_rows_are_local():
    items = _items(choices=[_choice(), _choice(id="bad", decision="An unsubstantiated second choice", evidence="")])
    items["levers"].extend([
        {"lever": "ordering", "choice_id": "choose", "leak": ""},
        {"lever": "affected_set", "choice_id": "bad", "leak": ""},
    ])
    metrics = review_quality_metrics(items)
    assert metrics["consumer_selected_count"] == 1
    assert metrics["realized_levers"] == ["derivation"]
    assert metrics["choices_status"] == metrics["realized_levers_status"] == "partial"
    # Legacy duplicate decision wording likewise cannot inflate residual lever counts.
    items["quality"].pop("choices")
    items["levers"] = [{"lever": name, "decision": decision, "evidence": "Public records", "leak": ""}
                       for name, decision in (("derivation", "Choose A"), ("ordering", " CHOOSE  a "))]
    assert review_quality_metrics(items)["realized_levers"] == ["derivation"]


def test_semantics_adapter_excludes_bad_or_duplicate_ids_without_losing_valid_evidence():
    items = _items()
    valid = {"check_id": "outcome", "dimensions": ["joint_feasibility", "optimality"],
             "evidence": "Whole budget and public cost priority are compared together"}
    items["quality"]["check_semantics"] = [valid, {**valid, "check_id": "absent"}, None]
    metrics = review_quality_metrics(items)
    assert metrics["valid_check_semantics"] == [valid]
    assert metrics["check_dimensions"] == ["joint_feasibility", "optimality"]
    assert metrics["check_semantics_status"] == "partial"
    items["quality"]["check_semantics"].append(valid.copy())
    metrics = review_quality_metrics(items)
    assert metrics["valid_check_semantics"] == [] and metrics["check_semantics_status"] == "partial"


def test_difficulty_profile_and_quality_receipt_are_metadata_not_invented_measurements():
    task = _task(_items())
    profile = {"schema_version": 1, "target_pool": "hard_teacher",
               "decision": {"attribution_status": "review_reported", "verified_choices": None},
               "empirical": {"status": "unmeasured", "solver_results": None}}
    task["construction"].update(difficulty_profile=profile, quality_acceptance=_acceptance("waived"))
    metrics = process_data._task_metrics(task, {})
    assert metrics["difficulty_profile"] == profile
    assert metrics["quality_acceptance"]["status"] == "waived"
    assert metrics["difficulty_profile"]["empirical"]["solver_results"] is None


@pytest.mark.parametrize("construction", [None, {}, {"judges": {"review": {"accepted": True, "feedback": []}}},
    {"quality_acceptance": {"status": "passed"}},
    {"quality_acceptance": {**_acceptance("passed"), "repair_count": True}},
])
def test_missing_or_invalid_acceptance_is_unknown_not_fabricated_passed(construction):
    assert quality_acceptance(construction)["status"] == "unknown"


@pytest.mark.parametrize("review_location", ["combined", "raw"])
@pytest.mark.parametrize("reason", ["naturalness", "lever_leak"])
def test_legacy_quality_only_findings_infer_an_unresolved_waiver(review_location, reason):
    findings = [{"owner": "propose", "reason": reason, "problem": "Known quality defect"}]
    if review_location == "combined":
        construction = {"review": {"accepted": True, "quality_only": True, "feedback": findings}}
    else:
        construction = {"judges": {"review": {"accepted": False, "feedback": findings}}}
    record = quality_acceptance(construction)
    assert record["status"] == "waived" and record["reasons"] == [reason]
    assert record["provenance"] == "legacy_quality_only" and record["repair_count"] is None


def test_known_waiver_cannot_be_laundered_by_incomplete_metadata_or_conflicting_pass():
    assert quality_acceptance({"quality_acceptance": {"status": "waived"}})["status"] == "waived"
    assert quality_acceptance({"quality_acceptance": _acceptance("passed"),
                               "review": {"quality_only": True}})["status"] == "waived"
    assert quality_acceptance({"quality_acceptance": _acceptance("passed")})["status"] == "passed"
    # Resolved historical findings are not current defects.
    record = quality_acceptance({"quality_acceptance": _acceptance("passed"),
        "review": {"accepted": True, "quality_only": False, "feedback": []},
        "previous_findings": [{"reason": "naturalness"}]})
    assert record["status"] == "passed"


@pytest.mark.parametrize("status", ["passed", "waived", "unknown", "legacy_waived"])
def test_sft_waiver_filter_keeps_legacy_unknown_with_explicit_audit_metadata(qualified_task, status):
    sample = process_data.load_query_sample(qualified_task)
    task = _selected(sample)
    if status in {"passed", "waived"}:
        task["construction"]["quality_acceptance"] = _acceptance(status)
    elif status == "legacy_waived":
        task["construction"]["review"] = {"accepted": True, "quality_only": True,
            "feedback": [{"owner": "propose", "reason": "lever_leak", "evidence": "The answer is supplied"}]}
    saved = deepcopy(sample)
    log = process_data.ExportLog()
    rows = process_data.convert_to_swift_format(sample, _manager(), log=log)
    if status in {"waived", "legacy_waived"}:
        assert rows == []
        assert log.counts["rejected_quality_waiver"] == 1
        assert log.excluded[0]["reason"].startswith("quality_waiver:")
    else:
        assert len(rows) == 1
        assert rows[0]["metadata"]["quality_acceptance"]["status"] == status
        assert log.counts[f"quality_acceptance_{status}"] == 1
        assert "quality_acceptance" not in json.dumps(rows[0]["messages"])
    assert sample == saved


@pytest.mark.parametrize("selected_later_only", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_sft_rejects_later_rows_whose_masked_history_contains_a_waived_reference(two_phase_task, selected_later_only, legacy):
    sample = process_data.load_query_sample(two_phase_task / "phase_1" if selected_later_only else two_phase_task)
    if legacy:
        _selected(sample)["construction"]["review"] = {"quality_only": True}
    else:
        _selected(sample)["construction"]["quality_acceptance"] = _acceptance("waived")
    _selected(sample, 1)["construction"]["quality_acceptance"] = _acceptance("passed")
    log = process_data.ExportLog()
    assert process_data.convert_to_swift_format(sample, _manager(), log=log) == []
    assert log.counts["rejected_quality_waiver"] == 1
    assert log.counts["rejected_quality_history_exclusion"] == 1


def test_unknown_prior_reference_is_recorded_but_later_waiver_does_not_remove_earlier_safe_rows(two_phase_task):
    sample = process_data.load_query_sample(two_phase_task)
    rows = process_data.convert_to_swift_format(sample, _manager())
    assert len(rows) == 2
    prior = rows[1]["metadata"]["history_quality_acceptance"]
    assert len(prior) == 1 and prior[0]["status"] == "unknown"
    assert rows[0]["metadata"]["history_quality_acceptance"] == []
    _selected(sample, 1)["construction"]["quality_acceptance"] = _acceptance("waived")
    assert len(process_data.convert_to_swift_format(sample, _manager())) == 1


def test_waiver_history_boundary_applies_across_scenarios(two_phase_task):
    sample = process_data.load_query_sample(two_phase_task)
    scenario = sample["scenarios"][0]
    later = deepcopy(scenario)
    later["turns"] = [later["turns"][1]]
    scenario["turns"] = [scenario["turns"][0]]
    sample["scenarios"].append(later)
    _selected(sample)["construction"]["quality_acceptance"] = _acceptance("waived")
    assert process_data.convert_to_swift_format(sample, _manager()) == []


def test_waiver_does_not_change_rl_qualification_or_inject_private_metadata(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    _selected(sample)["construction"]["quality_acceptance"] = _acceptance("waived")
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    assert len(rows) == 1 and not log.excluded
    assert rows[0]["metadata"]["metrics"]["quality_acceptance"]["status"] == "waived"
    assert "quality_acceptance" not in json.dumps(rows[0]["prompt"])
    _selected(sample)["grade_trustworthy"] = False
    assert process_data.convert_to_slime_format(sample) == []


def test_split_construction_bundle_restores_compact_metadata_and_waiver(qualified_task):
    path = qualified_task / "phase_0" / "construction.json"
    stored = json.loads(path.read_text())
    stored["construction"].update(judges={"review": {"items": _items()}}, quality_acceptance=_acceptance("waived"))
    path.write_text(json.dumps(stored))
    assert "construction" not in json.loads((path.parent / "task.json").read_text())["best_task"]
    sample = process_data.load_query_sample(qualified_task)
    metrics = process_data._task_metrics(_selected(sample), {})
    assert metrics["quality"]["realized_levers"] == ["derivation"]
    assert metrics["quality_acceptance"]["status"] == "waived"
    assert process_data.convert_to_swift_format(sample, _manager()) == []


def test_manifest_keeps_sft_exclusions_visible_beside_independent_rl_filters(tmp_path):
    rl, sft = process_data.ExportLog(), process_data.ExportLog()
    sft.excluded = [{"task": "life", "phase": "p1", "reason": "quality_history_exclusion"}]
    sft.counts["rejected_quality_history_exclusion"] = 1
    sft.counts["quality_acceptance_unknown"] = 2
    destination = tmp_path / "manifest.json"
    process_data.write_manifest(destination, [], [], {"slime": rl, "sft": sft})
    result = json.loads(destination.read_text())
    assert result["excluded"] == []  # Backward-compatible primary-format view.
    assert result["excluded_by_format"]["sft"] == sft.excluded
    assert result["filters"]["sft"]["quality_acceptance_unknown"] == 2
    assert "retain_explicitly_unknown_legacy" in result["sft_quality_policy"]
