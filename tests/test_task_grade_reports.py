"""Consumer-visible admission, lifecycle taint and exporter quarantine semantics."""
from copy import deepcopy
import json

import pytest

from src.eval.toolagent.core.storage import read, write
from src.grade.judge import RUBRICS
from src.grade.report import _apply_history, _decision, _write_reports, grade_paths, summarize_grade_records
from src.grade.scanner import build_judge_packet, scan_task_phases
from src.utils.hashing import sha256_text
from tests.test_export_rows import qualified_task, two_phase_task


def _record(tmp_path, phase, *, failures=(), challenge="high", incomplete=False, digest=None, confirmed=True):
    rubrics = []
    for key in RUBRICS:
        failed = key in failures or key == "rl_challenge" and challenge == "low"
        row = {"id": key, "status": "failed" if failed else "passed", "reason": "Concrete task evidence",
               "findings": [{"code": "defect", "scope": "reward.py", "evidence": "Counterexample"}] if failed else []}
        if key == "rl_challenge":
            row["tier"] = challenge
        rubrics.append(row)
    if incomplete:
        rubrics[0].update(status="unassessed", reason="Target state omitted")
    confirmation = {"rubrics": [deepcopy(row) for row in rubrics if row["id"] in failures], "errors": {}} if failures and confirmed else None
    decision = _decision(rubrics, {}, 2, confirmation)
    return {"lifecycle_id": "life", "phase": f"phase_{phase}", "path": str(tmp_path / f"phase_{phase}"),
            "prior_phases": [f"phase_{index}" for index in range(phase)], "selected": True,
            "grade_fcn_sha256": digest or str(phase + 1) * 64, "rubrics": rubrics,
            "confirmation": confirmation, "self_decision": decision, "decision": dict(decision),
            "precheck": {"passed": True}, "usage": {}, "cached": False}


@pytest.mark.asyncio
async def test_saved_grade_summary_rejects_stale_or_missing_evidence(tmp_path, monkeypatch):
    from tests.test_task_grade_scanner import _bundle
    from src.grade.scanner import phase_input_sha256
    root = _bundle(tmp_path / 'task', phases=1)
    phase, = scan_task_phases([root])
    def no_gateway(*args):
        pytest.fail('offline mode opened a gateway')
    monkeypatch.setattr('src.grade.report._model_settings', no_gateway)
    assert (await grade_paths([root], summarize_only=True))['unavailable_counts'] == {'missing': 1}
    grade = phase.folder / 'grade.json'
    record = _record(root, 0, digest=sha256_text((phase.folder / 'reward.py').read_text()))
    record.update(lifecycle_id=phase.lifecycle_id, input_sha256=phase_input_sha256(phase.folder), model='fixture')
    _apply_history([record])
    write(grade, record)
    before = grade.read_bytes()
    summary = await grade_paths([root], summarize_only=True)
    assert summary['eval_eligible'] == 1 and summary['judge_models'] == {'fixture': 1}
    record.pop('model')
    write(grade, record)
    legacy_before = grade.read_bytes()
    summary = await grade_paths([root], summarize_only=True)
    assert summary['cached'] == 1 and summary['judge_models'] == {}
    with pytest.raises(ValueError, match='outside'):
        await grade_paths([root], summarize_only=True, summary_path=grade)
    (phase.folder / 'reward.py').write_text('# edited')
    summary = await grade_paths([root], summarize_only=True)
    assert summary['eval_eligible'] == 0 and summary['unavailable_counts'] == {'stale_or_invalid': 1}
    assert grade.read_bytes() == legacy_before


def test_prior_defect_is_review_metadata_not_automatic_child_exclusion(tmp_path):
    parent = _record(tmp_path, 0, failures=("task_authenticity",))
    child = _record(tmp_path, 1)
    original_child = deepcopy(child["self_decision"])
    _apply_history([parent, child])
    assert child["decision"]["verdict"] == "retain_for_review"
    assert child["self_decision"] == original_child
    summary = _write_reports(tmp_path, [parent, child], False)
    assert summary["retained"] == 1
    assert summary["excluded_low_quality"] == 1
    parent.update(_record(tmp_path, 0))
    _apply_history([parent, child])
    assert child["decision"]["verdict"] == "retain"
    assert child["decision"]["eval_grade_safe"] is True


@pytest.mark.parametrize("failures,challenge", [(("grader_precision",), "high"),
                                                (("grader_recall",), "high"), ((), "low")])
def test_grader_or_difficulty_failure_does_not_taint_clean_history(tmp_path, failures, challenge):
    parent = _record(tmp_path, 0, failures=failures, challenge=challenge)
    child = _record(tmp_path, 1)
    _apply_history([parent, child])
    assert child["decision"]["verdict"] == "retain"
    assert child["decision"]["eval_grade_safe"] is True


@pytest.mark.parametrize("rubric", ["grader_precision", "grader_recall"])
def test_grader_only_review_does_not_taint_assessed_task_history(tmp_path, rubric):
    parent = _record(tmp_path, 0, failures=(rubric,), confirmed=False)
    child = _record(tmp_path, 1)
    _apply_history([parent, child])
    assert parent["decision"]["verdict"] == "retain_for_review"
    assert parent["decision"]["eval_grade_safe"] is False
    assert parent["decision"]["sft_reference_safe"] is True
    assert child["decision"]["verdict"] == "retain"
    assert child["history_review"] == []


@pytest.mark.parametrize("missing", [False, True])
def test_unknown_or_missing_prior_quality_keeps_child_for_review(tmp_path, missing):
    parent = _record(tmp_path, 0, incomplete=True)
    child = _record(tmp_path, 1)
    records = [child] if missing else [parent, child]
    _apply_history(records)
    assert child["decision"]["verdict"] == "retain_for_review"
    summary = _write_reports(tmp_path, records, False)
    assert summary["retained"] == len(records)
    assert json.loads((tmp_path / "source_exclusions.json").read_text())["tasks"] == []


def test_format_errors_keep_uncertain_task_without_fabricating_quality_pass(tmp_path):
    record = _record(tmp_path, 0)
    result = _decision(record["rubrics"], {"__format__": "Unknown rubric ID"}, 2)
    assert result["status"] == "review"
    assert result["verdict"] == "retain_for_review"


def test_quality_exclusion_does_not_quarantine_healthy_task_with_identical_code(tmp_path):
    bad = _record(tmp_path, 0, failures=("grader_recall",))
    good = _record(tmp_path, 1, digest=bad["grade_fcn_sha256"])
    _apply_history([bad, good])
    summary = _write_reports(tmp_path, [bad, good], False)
    assert summary["retained"] == 1
    report = json.loads((tmp_path / "source_exclusions.json").read_text())
    assert report["sources"] == []
    assert [row["phase"] for row in report["tasks"]] == ["phase_0"]
    assert [row["phase"] for row in json.loads((tmp_path / "retained_tasks.json").read_text())["tasks"]] == ["phase_1"]


def test_difficulty_is_diagnostic_and_does_not_exclude_usable_tasks(tmp_path):
    easy = _record(tmp_path, 0, challenge="low")
    medium = _record(tmp_path, 1, challenge="medium")
    summary = _write_reports(tmp_path, [easy, medium], False)
    assert summary["retained"] == 2
    assert summary["excluded_low_quality"] == 0


def test_unconfirmed_negative_findings_do_not_exclude_task(tmp_path):
    row = _record(tmp_path, 0, failures=("grader_precision",), confirmed=False)
    assert row["decision"]["status"] == "review"
    summary = _write_reports(tmp_path, [row], False)
    assert summary["retained"] == 1
    assert summary["excluded_low_quality"] == 0


def test_confirmed_grader_defect_excludes_even_with_unassessed_other_rubric(tmp_path):
    row = _record(tmp_path, 0, failures=("grader_precision",))
    row["rubrics"][3].update(status="unassessed", reason="Alternative evidence omitted")
    result = _decision(row["rubrics"], {}, 2, row["confirmation"])
    assert result["status"] == "failed"
    assert result["failed_rubrics"] == ["grader_precision"]


@pytest.mark.parametrize("digest", [None, "a" * 64])
def test_invalid_inputs_do_not_quarantine_a_later_runnable_task(tmp_path, digest):
    record = _record(tmp_path, 0)
    record["grade_fcn_sha256"] = digest
    record["self_decision"].update(status="invalid", verdict="exclude_invalid_input", owner="input")
    _apply_history([record])
    summary = _write_reports(tmp_path, [record], False)
    assert summary["invalid_inputs"] == 1
    assert summary["excluded_low_quality"] == 0
    assert json.loads((tmp_path / "source_exclusions.json").read_text())["tasks"] == []
    assert json.loads((tmp_path / "excluded_tasks.json").read_text())["tasks"][0]["status"] == "invalid"


def test_rl_training_selection_filters_sft_only_near_duplicates_and_template_caps(tmp_path):
    from src.grade.scanner import _query_diversity_signatures

    def make_task(lid, *, challenge="high", query_text, env_group="Billing+Ledger",
                  workflow="billing_list -> billing_settle", family="reconciliation_settlement"):
        rec = _record(tmp_path, 0, challenge=challenge)
        rec["lifecycle_id"] = lid
        fp, shingles = _query_diversity_signatures(query_text)
        rec["static_signals"] = {
            "env_group": env_group,
            "workflow_signature": workflow,
            "active_env_count": 2,
            "subgoal_count": 2,
            "constraint_count": 1,
        }
        rec["diversity_signature"] = {
            "env_group": env_group,
            "workflow_signature": workflow,
            "query_fingerprint": fp,
            "query_shingles": shingles,
            "has_construction": True,
        }
        rec["semantic_profile"] = {
            "task_family": family,
            "reasoning_pattern": "state_diff_reconciliation",
            "interaction_style": "goal_brief",
            "decision_summary": "Reconcile open invoices against approved retainers.",
        }
        return rec

    high_rep = make_task(
        "L-high",
        challenge="high",
        query_text="Audit October billing for client C-104 on 2026-10-31 and settle eligible open retainers.",
    )
    clone_med = make_task(
        "L-clone",
        challenge="medium",
        query_text="Audit October billing for client C-209 on 2026-10-30 and settle eligible open retainers.",
    )
    distinct_a = make_task(
        "L-distinct-1",
        challenge="medium",
        query_text="Investigate disputed freight surcharges across regional warehouses and post credit adjustments.",
    )
    distinct_b = make_task(
        "L-distinct-2",
        challenge="medium",
        query_text="Verify quarterly vendor tax withholding certificates before releasing held escrow disbursements.",
    )
    over_cap = make_task(
        "L-over-cap",
        challenge="medium",
        query_text="Reallocate unapplied foreign exchange rounding variances across closed subsidiary ledgers.",
    )
    routine_low = make_task(
        "L-routine",
        challenge="low",
        query_text="Update ticket T-99 status field to closed as instructed.",
        env_group="Support",
        workflow="support_update",
        family="routine_record_maintenance",
    )
    disputed = make_task(
        "L-disputed",
        challenge="medium",
        query_text="Audit cross-border customs duty drawbacks for shipment S-882 before final release.",
        env_group="Customs",
        workflow="customs_audit",
    )
    disputed["diversity_signature"]["rl_export_blocker"] = "assessment_disputed"

    rows = [high_rep, clone_med, distinct_a, distinct_b, over_cap, routine_low, disputed]
    _apply_history(rows)
    summary = _write_reports(tmp_path, rows, False, max_per_template=3)
    assert summary["retained"] == 7
    rl_report = json.loads((tmp_path / "rl_training_tasks.json").read_text())
    rl_ids = [item["lifecycle_id"] for item in rl_report["tasks"]]
    assert "L-high" in rl_ids
    assert "L-clone" not in rl_ids
    assert "L-routine" not in rl_ids
    assert "L-disputed" not in rl_ids
    assert len(rl_ids) == 3
    assert summary["rl_training"]["dropped_counts"]["low_challenge_sft_only"] == 1
    assert summary["rl_training"]["dropped_counts"]["rl_export_blocked"] == 1
    assert summary["rl_training"]["dropped_counts"]["near_duplicate"] == 1
    assert summary["rl_training"]["dropped_counts"]["template_overconcentration"] == 1


def test_adjudication_supports_retain_verdict_dismissing_false_review(tmp_path):
    from src.grade.report import _adjudicated_decision

    row = _record(tmp_path, 0, failures=("grader_recall",), confirmed=False, challenge="high")
    row["input_sha256"] = "b" * 64
    row["static_signals"] = {"subgoal_count": 2}
    row["adjudication"] = {
        "input_sha256": row["input_sha256"],
        "grade_fcn_sha256": row["grade_fcn_sha256"],
        "reviewer": "execution_audit",
        "reason": "Verified alternative path is accepted by observer normalization",
        "verdict": "retain",
    }
    adjudicated = _adjudicated_decision(row)
    assert adjudicated == {
        "status": "passed",
        "verdict": "retain",
        "rl_tier": "S",
        "owner": "none",
        "failed_rubrics": [],
    }


def test_nontrivial_multi_tool_workflow_calibrates_low_challenge_and_sets_curation_flags(tmp_path):
    signals = {"tool_call_count": 7, "unique_tool_count": 5, "active_env_count": 3,
               "state_change_count": 4, "subgoal_count": 2, "constraint_count": 1,
               "literal_tool_mentions": [], "procedural_step_markers": 0}
    multi_tool_low = {**_record(tmp_path, 0, challenge="low"), "lifecycle_id": "L-multi-low", "static_signals": signals}
    multi_tool_low["self_decision"] = _decision(multi_tool_low["rubrics"], {}, 2, static_signals=signals)
    assert multi_tool_low["self_decision"]["rl_tier"] == "A"
    assert multi_tool_low["self_decision"].get("rl_tier_calibrated") is True

    dictated_signals = {**signals, "literal_tool_mentions": ["billing_settle_invoice"]}
    dictated_low = {**_record(tmp_path, 0, challenge="low"), "lifecycle_id": "L-dictated-low",
                    "static_signals": dictated_signals}
    dictated_low["self_decision"] = _decision(dictated_low["rubrics"], {}, 2, static_signals=dictated_signals)
    assert dictated_low["self_decision"]["rl_tier"] == "sft_only"

    recall_only = {**_record(tmp_path, 0, failures=("grader_recall",), challenge="medium"), "lifecycle_id": "L-recall-only"}
    bad_task = {**_record(tmp_path, 0, failures=("task_authenticity",), challenge="high"), "lifecycle_id": "L-bad-task"}

    rows = [multi_tool_low, dictated_low, recall_only, bad_task]
    _apply_history(rows)
    summary = summarize_grade_records(rows)
    assert (summary["eval_eligible"], summary["rl_eligible"], summary["sft_eligible"]) == (2, 1, 3)
    assert (recall_only["decision"]["eval_grade_safe"], recall_only["decision"]["sft_reference_safe"]) == (False, True)
    assert (bad_task["decision"]["eval_grade_safe"], bad_task["decision"]["sft_reference_safe"]) == (False, False)


def test_difficulty_is_diagnostic_and_separates_rl_from_sft_eligibility(tmp_path):
    easy = _record(tmp_path, 0, challenge="low")
    medium = _record(tmp_path, 1, challenge="medium")
    _apply_history([easy, medium])
    summary = summarize_grade_records([easy, medium])
    assert summary["retained"] == 2
    assert summary["eval_eligible"] == 2
    assert summary["rl_eligible"] == 1
    assert summary["sft_eligible"] == 2
    assert summary["excluded_low_quality"] == 0



@pytest.mark.parametrize("digest", [None, "a" * 64])
def test_invalid_inputs_are_marked_unsafe_for_eval_and_sft(tmp_path, digest):
    record = _record(tmp_path, 0)
    record["grade_fcn_sha256"] = digest
    record["self_decision"].update(status="invalid", verdict="exclude_invalid_input", owner="input")
    _apply_history([record])
    summary = summarize_grade_records([record])
    assert summary["invalid_inputs"] == 1
    assert summary["excluded_low_quality"] == 0
    assert record["decision"]["eval_grade_safe"] is False
    assert record["decision"]["sft_reference_safe"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("exclusion", ["source", "reference", "assessment_drop", "ancestor_reference"])
async def test_new_confirmed_exclusion_overrides_prior_manual_retain(two_phase_task, tmp_path, monkeypatch, exclusion):
    folder = two_phase_task / "phase_1"
    # The two-phase exporter fixture copies its first turn's legacy phase label.
    record = read(folder / "task.json")
    record["phase"] = folder.name
    write(folder / "task.json", record)
    if exclusion == "assessment_drop":
        construction = read(folder / "construction.json")
        construction["construction"]["assessment_review"] = {
            "verdict": "drop", "grade_fcn_sha256": sha256_text((folder / "reward.py").read_bytes().decode())}
        write(folder / "construction.json", construction)
    phases = scan_task_phases([folder])
    packet = build_judge_packet(phases[-1])
    write(folder / "grade.json", {
        "input_sha256": packet["input_sha256"], "grade_fcn_sha256": packet["grade_fcn_sha256"],
        "adjudication": {"input_sha256": packet["input_sha256"],
                         "grade_fcn_sha256": packet["grade_fcn_sha256"], "verdict": "retain",
                         "reviewer": "prior-review", "reason": "Dismissed an earlier false positive"},
    })
    reference_sha = (build_judge_packet(phases[0])["reference_sha256"]
                     if exclusion == "ancestor_reference" else packet["reference_sha256"])
    quarantine = tmp_path / "quarantine.json"
    write(quarantine, {
        "sources": ([{"grade_fcn_sha256": packet["grade_fcn_sha256"], "finding": "confirmed"}]
                    if exclusion == "source" else []),
        "references": ([{"reference_sha256": reference_sha, "finding": "confirmed"}]
                       if exclusion in {"reference", "ancestor_reference"} else []),
    })
    monkeypatch.setattr("src.grade.scanner._DEFAULT_QUARANTINE", quarantine)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")

    async def passed_judge(client, evidence, **kwargs):
        assert evidence["phase"] == "phase_0", "Confirmed exclusions must not call the semantic judge"
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Verified", "findings": [],
                             **({"tier": "medium"} if key == "rl_challenge" else {})} for key in RUBRICS],
                "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", passed_judge)
    summary = await grade_paths([folder], model="fixture", endpoint="https://example.invalid/v1",
                                api_key_env="TASK_GRADE_TEST_KEY")
    saved = read(folder / "grade.json")
    assert summary["excluded_low_quality"] == 1
    assert saved["decision"]["status"] == "failed"
    assert not saved["decision"]["eval_grade_safe"]
    assert "adjudication" not in saved
    if exclusion in {"reference", "ancestor_reference"}:
        assert not saved["decision"]["sft_reference_safe"]
