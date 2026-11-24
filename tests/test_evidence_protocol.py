import asyncio
import json
import logging
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.data import process_data
from src.gen import GenContextManager
from src.gen.grade_gen import evidence
from src.gen.query_gen.query import Attempt, Judge, Task
from src.utils.hashing import sha256_json
from test_export_rows import qualified_task, two_phase_task  # noqa: F401  (pytest fixtures)


def _task(sample, index=0):
    return sample["scenarios"][0]["turns"][index]["best_task"]


def _export(sample):
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    return rows, log


def _rejected(sample):
    rows, log = _export(sample)
    assert rows == [] and len(log.excluded) == 1
    record = log.excluded[0]
    assert log.counts["rejected_" + record["reason"]] == 1 and "exported" not in log.counts
    return record


def _change_evidence(task):
    task["reference"]["trajectory"][-1]["content"] = "Changed reply."


GOLDEN_EVIDENCE_DIGESTS = {1: "fa34274acb8b794fbe616bdea084b142629cda446ea4f79e0f71932fdf8667e6"}


def test_each_declared_protocol_keeps_its_pinned_digest():
    task = {
        "reference": {"trajectory": [{"role": "user", "content": "Close ticket T-1."}],
                      "final_state": {"Desk": {"open": False}}, "state_diff": "open: true -> false",
                      "termination_reason": "assistant_final", "judge": {"decision": True}, "grade_score": 1.0},
        "grade_calibration_indices": [0], "grade_heldout_indices": [1],
        "construction": {
            "evidence": {"closed": {"task_description": "Close T-1"}},
            "tool_calls": [{"id": "close", "tool": "Desk_close"}], "judges": {"review": {"accepted": True}},
            "cases": [{"id": "near_miss", "judge_decision": False}],
            "audit_cases": [{"id": "audit_1", "judge_decision": True}], "noop_check_results": {"closed": False},
            "noop_evidence": "Opening state leaves T-1 open.",
            "grade_reports": {"reference": {"reward": 1.0}}, "repair_bank": {"cases": []},
        },
    }
    assert evidence.EVIDENCE_PROTOCOL_VERSION in GOLDEN_EVIDENCE_DIGESTS
    assert {version: digest(task) for version, digest in evidence.EVIDENCE_PROTOCOLS.items()} == GOLDEN_EVIDENCE_DIGESTS
    assert evidence.qualification_evidence_digest(task) == GOLDEN_EVIDENCE_DIGESTS[1]


def test_unmarked_legacy_receipt_still_exports(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    assert "evidence_protocol_version" not in _task(sample)["construction"]
    rows, log = _export(sample)
    assert [row["id"] for row in rows] == ["qualified-counter:phase_1"]
    assert not log.excluded and log.counts["exported"] == 1
    assert "evidence_protocol_version" not in rows[0]["metadata"]


def test_declared_current_protocol_exports_the_same_receipt(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    _task(sample)["construction"]["evidence_protocol_version"] = 1
    rows, log = _export(sample)
    assert len(rows) == 1 and not log.excluded
    assert rows[0]["metadata"]["evidence_protocol_version"] == 1


def test_unmarked_evidence_mismatch_keeps_legacy_reason_with_unknown_cause(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    _change_evidence(_task(sample))
    assert evidence.qualification_problem(_task(sample)) == "stale_evidence_sha256"
    record = _rejected(sample)
    assert record["reason"] == "stale_evidence_sha256"
    assert record["diagnostic"] == {
        "category": "legacy_evidence_mismatch", "code": "stale_evidence_sha256",
        "component": "evidence_sha256", "evidence_protocol_version": None, "cause": "unknown",
    }


def test_declared_evidence_mismatch_is_content_drift(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    _task(sample)["construction"]["evidence_protocol_version"] = 1
    _change_evidence(_task(sample))
    record = _rejected(sample)
    assert record["reason"] == "stale_evidence_sha256"
    assert record["diagnostic"] == {
        "category": "evidence_content_drift", "code": "stale_evidence_sha256",
        "component": "evidence_sha256", "evidence_protocol_version": 1,
    }


def _committed_payload(task):
    construction, reference = task["construction"], task["reference"]
    return {
        "evidence": construction.get("evidence"), "tool_calls": construction.get("tool_calls"),
        "judges": construction.get("judges"),
        "reference": {key: reference.get(key) for key in
                      ("trajectory", "final_state", "state_diff", "termination_reason", "judge")},
        "cases": construction.get("cases"),
        **({"audit_cases": construction["audit_cases"]} if "audit_cases" in construction else {}),
        "noop_check_results": construction.get("noop_check_results"),
        **({"noop_evidence": construction["noop_evidence"]} if "noop_evidence" in construction else {}),
        "calibration_indices": task.get("grade_calibration_indices"),
        "heldout_indices": task.get("grade_heldout_indices"),
    }


@pytest.mark.parametrize("policy_version", [13, 12])
def test_0007_shaped_unreviewed_receipt_stays_a_legacy_mismatch(qualified_task, policy_version):
    sample = process_data.load_query_sample(qualified_task)
    task = _task(sample)
    construction = task["construction"]
    assert sha256_json(_committed_payload(task)) == evidence.qualification_evidence_digest(task)
    construction["repair_bank"] = {
        "cases": [{"id": "synthetic_case", "judge_decision": True, "check_results": {"done": True}}],
        "errors": [], "scope": {"query": "0" * 64},
    }
    construction["grade_quality_profile"] = {"positive": 1, "negative": 0, "unresolved": 0}
    receipt = construction["qualification"]
    receipt["policy_version"] = policy_version
    receipt["evidence_sha256"] = sha256_json({**_committed_payload(task), "repair_bank": construction["repair_bank"]})
    before = deepcopy(receipt)

    assert evidence.qualification_problem(task) == "stale_evidence_sha256"
    record = _rejected(sample)
    assert record["reason"] == "stale_evidence_sha256"
    assert record["diagnostic"] == {
        "category": "legacy_evidence_mismatch", "code": "stale_evidence_sha256",
        "component": "evidence_sha256", "evidence_protocol_version": None, "cause": "unknown",
    }
    assert receipt == before and "evidence_protocol_version" not in construction


@pytest.mark.parametrize("marker", [True, False, "1", 1.0, None, 0, 2, -1, [1], {"version": 1}])
def test_unsupported_protocol_marker_is_rejected_before_evidence_is_checked(qualified_task, marker):
    sample = process_data.load_query_sample(qualified_task)
    _task(sample)["construction"]["evidence_protocol_version"] = marker
    _change_evidence(_task(sample))
    record = _rejected(sample)
    assert record["reason"] == "unsupported_evidence_protocol_version"
    assert record["diagnostic"] == {
        "category": "unsupported_protocol_version", "code": "unsupported_evidence_protocol_version",
        "component": "evidence_protocol_version", "evidence_protocol_version": marker,
    }


@pytest.mark.parametrize("stored", [
    "A" * 64, "a" * 63, "a" * 65, "g" * 64, "sha256:" + "a" * 64, "a" * 64 + "\n", 123, ["a" * 64],
])
def test_malformed_receipt_digest_is_protocol_incompatible_only_when_declared(qualified_task, stored):
    sample = process_data.load_query_sample(qualified_task)
    construction = _task(sample)["construction"]
    construction["qualification"]["evidence_sha256"] = stored
    legacy = deepcopy(sample)

    construction["evidence_protocol_version"] = 1
    record = _rejected(sample)
    assert record["reason"] == "incompatible_evidence_sha256"
    assert record["diagnostic"] == {
        "category": "receipt_incompatible", "code": "incompatible_evidence_sha256",
        "component": "evidence_sha256", "evidence_protocol_version": 1,
    }
    assert _rejected(legacy)["diagnostic"]["category"] == "legacy_evidence_mismatch"


@pytest.mark.parametrize("declared", [False, True])
@pytest.mark.parametrize("stored", ["", None, [], 0])
def test_absent_receipt_digest_keeps_the_missing_reason(qualified_task, declared, stored):
    sample = process_data.load_query_sample(qualified_task)
    construction = _task(sample)["construction"]
    construction["qualification"]["evidence_sha256"] = stored
    if declared:
        construction["evidence_protocol_version"] = 1
    record = _rejected(sample)
    assert record["reason"] == "missing_evidence_sha256"
    assert record["diagnostic"] == {
        "category": "receipt_missing", "code": "missing_evidence_sha256", "component": "evidence_sha256",
    }


@pytest.mark.parametrize("declared", [False, True])
def test_other_receipt_reasons_are_unchanged_and_classified(qualified_task, declared):
    sample = process_data.load_query_sample(qualified_task)
    task = _task(sample)
    if declared:
        task["construction"]["evidence_protocol_version"] = 1
    task["grade_fcn"] += "\n# replacement\n"
    record = _rejected(sample)
    assert record["reason"] == "stale_grade_fcn_sha256"
    assert record["diagnostic"] == {
        "category": "receipt_stale", "code": "stale_grade_fcn_sha256", "component": "grade_fcn_sha256",
    }


def test_export_owned_rejections_carry_a_category(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    _task(sample)["grade_trustworthy"] = False
    assert _rejected(sample)["diagnostic"] == {"category": "eligibility", "code": "untrusted"}

    sample = process_data.load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    turn["init_state"]["Counter"]["done"] = True
    assert _rejected(sample)["diagnostic"] == {"category": "receipt_stale", "code": "stale_input_identity"}

    log = process_data.ExportLog()
    log.reject(sample, turn, "custom:detail")
    assert log.excluded[0]["diagnostic"] == {"category": "export_rejected", "code": "custom:detail"}
    assert log.counts == {"rejected_custom": 1}


@pytest.mark.parametrize("missing", ["envs/Counter.py", "lifecycle.json"])
def test_missing_frozen_file_is_a_structured_fatal_rejection(two_phase_task, tmp_path, missing):
    sample = process_data.load_query_sample(two_phase_task)
    (two_phase_task / missing).unlink()
    log = process_data.ExportLog()
    with pytest.raises(process_data.MissingExportFile) as raised:
        process_data.convert_to_slime_format(sample, log=log)
    diagnostic = raised.value.diagnostic
    assert diagnostic["category"] == diagnostic["code"] == "missing_file"
    assert diagnostic["component"] == "frozen_environment" and missing.split("/")[-1] in diagnostic["error"]
    assert [(record["phase"], record["reason"], record["diagnostic"]) for record in log.excluded] == [
        ("phase_1", "missing_file", diagnostic), ("phase_2", "missing_file", diagnostic)]
    assert log.counts == {"turns_seen": 2, "rejected_missing_file": 2}

    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    with pytest.raises(ValueError, match="missing_file") as wrapped:
        process_data.convert_to_slime_data([(str(two_phase_task), sample)], destination)
    assert wrapped.value.__cause__.diagnostic == diagnostic
    assert destination.read_text() == "previous export\n"


def test_missing_bundle_source_is_structured_and_copies_nothing(qualified_task, tmp_path):
    rows = process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))
    original = deepcopy(rows)
    (qualified_task / "envs" / "Counter.py").unlink()
    with pytest.raises(process_data.MissingExportFile) as raised:
        process_data.bundle_environments(rows, tmp_path / "bundle")
    assert raised.value.diagnostic["component"] == "bundled_environment"
    assert raised.value.diagnostic["env"] == "Counter"
    assert rows == original and not (tmp_path / "bundle").exists()


def test_frozen_hash_mismatch_stays_a_safety_error(qualified_task):
    registry = qualified_task / "lifecycle.json"
    record = json.loads(registry.read_text())
    record["environment_bindings"]["Counter"]["sha256"] = "0" * 64
    registry.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="snapshot SHA-256 mismatch") as raised:
        process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))
    assert not isinstance(raised.value, FileNotFoundError)


def _grader_run(trustworthy=True, error=None):
    from test_query_gen_construction import _audit_test_context

    fixture = _audit_test_context()
    task = Task(query=fixture.query, spec=fixture.spec, validity_status="valid",
                reference=Attempt(trajectory=fixture.trials[0]["trajectory"], final_state=fixture.trials[0]["final_state"],
                                  judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True)),
                construction={"input_identity": fixture.input_identity, "evidence": fixture.evidence,
                              "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {}}],
                              "noop_check_results": fixture.noop_check_results,
                              "judges": {"review": {"accepted": True}}, "cases": deepcopy(fixture.trials[1:]),
                              "evidence_protocol_version": 1})

    async def generate(grade_context):
        if error is not None:
            raise error
        grade_context.trustworthy = trustworthy

    grade = SimpleNamespace(config=None, gen=generate, context_manager=GenContextManager())
    tool_manager = SimpleNamespace(builtin_servers=[], filter_tools=lambda envs, **kwargs: [],
                                   get_config_schema=lambda envs: "")
    gen = SimpleNamespace(grade_gen=grade, tool_manager=tool_manager,
                          logger=SimpleNamespace(logger=logging.getLogger("evidence-protocol-test")))
    context = SimpleNamespace(id="evidence-protocol-test", turns=[], envs=["Env"],
                              assistant_tools=[{"function": {"name": "Env_mark"}}],
                              current_scenario=SimpleNamespace(phases=[]),
                              current_turn=SimpleNamespace(init_state=fixture.initial_state))
    return fixture, gen, context, task


def test_trustworthy_grader_generation_declares_the_evidence_protocol(monkeypatch):
    fixture, gen, context, task = _grader_run()
    task.construction.pop("evidence_protocol_version")
    monkeypatch.setattr(evidence, "input_identity", lambda *args: fixture.input_identity)
    asyncio.run(evidence.generate_grader(gen, context, task))
    assert task.grade_trustworthy is True
    assert task.construction["evidence_protocol_version"] == evidence.EVIDENCE_PROTOCOL_VERSION == 1
    unmarked = deepcopy(task)
    unmarked.construction.pop("evidence_protocol_version")
    assert evidence.qualification_evidence_digest(task) == evidence.qualification_evidence_digest(unmarked)


@pytest.mark.parametrize("trustworthy, error", [(False, None), (True, RuntimeError("grade failed"))])
def test_unqualified_grader_generation_leaves_no_protocol_marker(monkeypatch, trustworthy, error):
    fixture, gen, context, task = _grader_run(trustworthy, error)
    monkeypatch.setattr(evidence, "input_identity", lambda *args: fixture.input_identity)
    if error is None:
        asyncio.run(evidence.generate_grader(gen, context, task))
    else:
        with pytest.raises(RuntimeError, match="grade failed"):
            asyncio.run(evidence.generate_grader(gen, context, task))
    assert "evidence_protocol_version" not in task.construction
