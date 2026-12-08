"""Known bad sources cannot regain trusted export via an otherwise valid receipt."""
from copy import deepcopy
import re

from src.data import process_data
from src.gen.grade_gen.evidence import qualification_evidence_digest
from src.utils.hashing import sha256_json, sha256_text


def sample(source="qualified grader", reference=None):
    reference = reference or {"trajectory": [{"role": "assistant", "content": "Done"}],
                              "final_state": {}, "termination_reason": "assistant_final",
                              "judge": {"decision": True}}
    task = {"query": "Finish", "covered": ["phase_0"], "validity_status": "valid", "grade_trustworthy": True,
            "grade_fcn": source, "grade_spec": {"subgoals": [{"id": "finish"}]},
            "spec": {"goal": "Finish"}, "reference": reference,
            "construction": {"input_identity": {"algorithm": "sha256", "version": 2, "digest": "frozen"}}}
    task["construction"]["qualification"] = {
        "status": "qualified", "input_sha256": "frozen", "grade_fcn_sha256": sha256_text(source),
        "contract_sha256": sha256_json(task["spec"]), "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
    }
    return {"id": "sample", "scenarios": [{"turns": [{"best_task": task, "phase": "phase_0", "init_state": {}}]}]}


def test_known_bad_source_blocks_rl_without_hiding_good_sft_or_mutating_receipts(monkeypatch):
    data = sample()
    monkeypatch.setattr(process_data, "_QUARANTINED_SOURCES", {sha256_text("qualified grader")})
    before = deepcopy(data)
    assert process_data.convert_to_slime_format(data) == []
    assert process_data._training_turns(data, require_trust=False)[0][2]
    assert data == before
    # A different replacement source is not banned by lifecycle or phase identity.
    replacement = sample("corrected qualified grader")
    assert process_data._training_turns(replacement, require_trust=True)[0][2]


def test_exact_bad_reference_and_dependent_history_are_excluded_for_both_formats(monkeypatch):
    data = sample()
    ref = data["scenarios"][0]["turns"][0]["best_task"]["reference"]
    digest = sha256_json({key: ref[key] for key in ("trajectory", "final_state")})
    monkeypatch.setattr(process_data, "_QUARANTINED_REFERENCES", {digest})
    corrected = sample(reference={**ref, "final_state": {"fixed": True}})
    data["scenarios"][0]["turns"].extend(corrected["scenarios"][0]["turns"])
    before = deepcopy(data)
    for trusted in (True, False):
        log = process_data.ExportLog()
        assert not any(turn[2] for turn in process_data._training_turns(data, require_trust=trusted, log=log))
        assert [item["reason"] for item in log.excluded] == ["reference_quality_exclusion", "reference_history_exclusion"]
        assert process_data._training_turns(corrected, require_trust=trusted)[0][2]
    assert data == before


def test_external_source_exclusions_are_additive(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text('{"sources": [{"grade_fcn_sha256": "' + "a" * 64 + '"}]}')
    log = process_data.ExportLog.from_source_exclusions(path)
    assert "a" * 64 in log.source_exclusions
    assert process_data._QUARANTINED_SOURCES <= log.source_exclusions


def test_bundled_quarantine_records_have_unique_source_bound_identities():
    for group, field in (("sources", "grade_fcn_sha256"), ("references", "reference_sha256")):
        records = process_data._QUARANTINE[group]
        identities = [record[field] for record in records]
        assert len(identities) == len(set(identities))
        assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in identities)
        assert all(isinstance(record.get("finding"), str) and record["finding"].strip()
                   for record in records)
        evidence = [record.get("evidence", process_data._QUARANTINE.get("basis")) for record in records]
        assert all(isinstance(path, str) and path.strip() for path in evidence)
