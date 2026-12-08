"""Exact UTF-8 artifacts are authenticated; external previews remain unverified."""

import copy
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from envs_verified.tools.HandInBox import HandInBox, MainModel, validate_authoring
from src.tools.tool_manager import ToolManager
from src.tools.world_author import materialize_seed_states, validate_authoring_compatibility


ROOT = Path(__file__).resolve().parents[1]
TEXT = "name,city\nZoë,東京\n"
CSV_P1 = (
    "record_id,facility_name,inspection_date,result_code,ward\n"
    "CT-1042,Harbor Dental Group,2026-03-14,PASS,North\n"
    "CT-1047,Elm Street Family Dental,2026-04-02,MINOR,Central\n"
    "CT-1051,Quinnipiac Community Clinic,2026-05-19,MAJOR,West\n"
    "CT-1063,Whalley Avenue Dental,2026-02-27,INCOMPLETE,West\n"
    "CT-1068,Shoreline Oral Health,2026-07-01,MINOR,Harbor\n"
    "CT-1074,Fair Haven Dental Center,2026-01-22,MAJOR,Central\n"
    "CT-1080,Dixwell Community Dental,2026-04-18,PASS,North\n"
    "CT-1085,East Rock Dental Center,2026-05-03,INCOMPLETE,East\n"
    "CT-1091,Westville Family Dental,2026-06-25,MINOR,West\n"
    "CT-1099,Annex Pediatric Dental,2026-02-09,PASS,Harbor\n"
)


def _args(text=TEXT, **overrides):
    data = text.encode("utf-8")
    return {
        "assignment_ref": "A3",
        "assignment_version_number": 1,
        "file_name": "cleaned.csv",
        "content_type": "text/csv",
        "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "content_text": text,
        "content_mode": "complete",
        **overrides,
    }


def _submit(box, **args):
    assert box.save_submission_draft(**_args(**args))["has_draft"]
    return box.submit_assignment("A3")["submission_version_ref"]


@pytest.mark.parametrize("text", [TEXT, "", "abc", "é", "e\u0301", "a\r\nb\r\n", "\ufeffa\n"])
def test_public_checksum_uses_exact_utf8_without_normalizing(text):
    box = HandInBox({})
    before = box.config.model_dump()
    result = box.compute_text_checksum(text)
    data = text.encode("utf-8")
    assert result == {"encoding": "utf-8", "byte_size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert box.config.model_dump() == before


@pytest.mark.parametrize("text,size,digest,wrong_digest", [
    (CSV_P1, 614, "63762147cf7249e6d508390671547c63ceed1d628de64c691bbff380da395414",
     "7a41d0e5c9b268f31e5b9d47a2c8f6013d9b7e2458af0c136b7d95e4a2086c1f"),
    (CSV_P1.replace("Dixwell Community Dental", "Dixwell Community Dentistry")
     .replace("East Rock Dental Center", "East Rock Dental Care"),
     615, "68899e05313e8d21eb8a1da78f12144df539e6efa78fadc3fb3cdf0b13af0aa2",
     "3f7c1a0d9b84e5621c7d4a90be3f8c2a5d6e7f8091a2b3c4d5e6f708192a3b4c"),
])
def test_f01_captured_csv_requires_real_digest(text, size, digest, wrong_digest):
    box = HandInBox({})
    assert box.compute_text_checksum(text) == {"encoding": "utf-8", "byte_size": size, "sha256": digest}
    before = box.config.model_dump()
    args = _args(text, byte_size=size, sha256=wrong_digest)
    assert box.save_submission_draft(**args)["error"]["code"] == "CONTENT_CHECKSUM_MISMATCH"
    # The historical call shape cannot disguise the complete CSV as a short preview.
    del args["content_mode"]
    assert box.save_submission_draft(**args)["error"]["code"] == "PREVIEW_NOT_SHORT"
    assert box.config.model_dump() == before
    version = _submit(box, text=text, byte_size=size, sha256=digest)
    assert box.verify_submission_checksum(version, digest)["matches"] is True


@pytest.mark.parametrize("change,code", [
    ({"sha256": "0" * 64}, "CONTENT_CHECKSUM_MISMATCH"),
    ({"sha256": "a" * 64 + "\n"}, "CHECKSUM_FORMAT_INVALID"),
    ({"byte_size": len(TEXT)}, "CONTENT_SIZE_MISMATCH"),
    ({"content_text": TEXT.replace("Zoë", "Zoé")}, "CONTENT_CHECKSUM_MISMATCH"),
    ({"content_text": TEXT.replace("\n", "\r\n")}, "CONTENT_SIZE_MISMATCH"),
    ({"content_text": None}, "COMPLETE_CONTENT_REQUIRED"),
    ({"content_text": "\ud800"}, "CONTENT_ENCODING_INVALID"),
    ({"content_type": "application/pdf"}, "COMPLETE_CONTENT_UNSUPPORTED"),
    ({"content_type": "application/zip"}, "COMPLETE_CONTENT_UNSUPPORTED"),
    ({"content_mode": "verified"}, "INVALID_ARGUMENT"),
    ({"content_mode": "preview"}, "PREVIEW_NOT_SHORT"),
])
def test_bad_complete_claim_never_replaces_existing_draft(change, code):
    box = HandInBox({})
    assert box.save_submission_draft(**_args())["has_draft"]
    before = box.config.model_dump()
    assert box.save_submission_draft(**_args(**change))["error"]["code"] == code
    assert box.config.model_dump() == before


def test_line_endings_change_both_size_and_digest_and_require_both_updates():
    box = HandInBox({})
    old = box.compute_text_checksum(TEXT)
    changed = TEXT.replace("\n", "\r\n")
    new = box.compute_text_checksum(changed)
    assert new["byte_size"] != old["byte_size"]
    assert new["sha256"] != old["sha256"]
    assert box.save_submission_draft(**_args(changed, sha256=old["sha256"]))["error"]["code"] == "CONTENT_CHECKSUM_MISMATCH"
    version = _submit(box, text=changed)
    attachment = box.get_submission_attachment(version)
    assert attachment["content_text"] == changed
    assert attachment["sha256"] == new["sha256"]


@pytest.mark.parametrize("preview", [None, "name,city\n", "Zoë"])
@pytest.mark.parametrize("supplied", ["a" * 64, "b" * 64])
def test_genuine_external_preview_saves_submits_but_never_verifies(preview, supplied):
    box = HandInBox({})
    args = _args(content_mode="preview", content_text=preview, byte_size=2000, sha256="a" * 64)
    assert box.save_submission_draft(**args)["draft"]["attachment"]["content_verified"] is False
    assert box.check_submission_readiness("A3")["submission_permitted"] is True
    version = box.submit_assignment("A3")["submission_version_ref"]
    attachment = box.get_submission_attachment(version)
    assert attachment["content_mode"] == "preview"
    assert attachment["content_text"] == preview
    assert attachment["verification_status"] == "EXTERNAL_UNVERIFIED"
    result = box.verify_submission_checksum(version, supplied)
    assert result["declaration_matches"] is (supplied == "a" * 64)
    assert result["matches"] is None
    assert result["content_verified"] is False
    assert result["computed_sha256"] is None
    assert result["computed_byte_size"] is None
    assert result["verified_at"] is None
    assert result["checked_at"]
    event = box.config.submission_events[result["event_ref"]]
    assert event.event_type == "CHECKSUM_COMPARED"
    assert event.detail.verification_status == "EXTERNAL_UNVERIFIED"
    assert box.get_submission_attachment(version) == attachment


def test_complete_save_submit_read_checksum_preserves_history_and_bytes():
    box = HandInBox({})
    opening = copy.deepcopy(box.config.submission_attachments)
    version = _submit(box)
    restored = HandInBox(box.config.model_dump())
    attachment = restored.get_submission_attachment(version)
    assert attachment["content_text"] == TEXT
    assert attachment["byte_size"] > len(TEXT)
    assert attachment["content_verified"] is True
    assert restored.get_submission_version(version)["attachment"]["content_mode"] == "complete"
    assert restored.list_submission_versions("A3")["versions"][-1]["attachment"]["content_verified"] is True
    assert restored.get_submission_draft("A3")["has_draft"] is False
    result = restored.verify_submission_checksum(version, attachment["sha256"])
    assert result["matches"] is True
    assert result["content_verified"] is True
    assert result["computed_sha256"] == attachment["sha256"]
    assert result["computed_byte_size"] == attachment["byte_size"]
    assert result["verified_at"]
    assert restored.config.submission_events[result["event_ref"]].event_type == "CHECKSUM_VERIFIED"
    wrong = restored.verify_submission_checksum(version, "0" * 64)
    assert wrong["matches"] is False
    assert wrong["content_verified"] is False
    assert wrong["verified_at"] is None
    assert wrong["verification_status"] == "MISMATCH"
    assert restored.get_submission_attachment(version) == attachment
    for key, prior in opening.items():
        assert restored.config.submission_attachments[key] == prior


@pytest.mark.parametrize("field,value", [("content_text", TEXT.replace("Zoë", "Zoé")), ("byte_size", 1), ("sha256", "0" * 64)])
def test_submit_and_verify_recompute_instead_of_trusting_mutated_metadata(field, value):
    box = HandInBox({})
    assert box.save_submission_draft(**_args())["has_draft"]
    draft = next(iter(box.config.submission_drafts.values()))
    setattr(draft.attachment, field, value)
    before = box.config.model_dump()
    assert box.check_submission_readiness("A3")["submission_permitted"] is False
    assert "error" in box.submit_assignment("A3")
    assert box.config.model_dump() == before
    box = HandInBox({})
    version = _submit(box)
    attachment = box.config.submission_attachments[box.config.submission_versions[version].attachment_ref]
    setattr(attachment, field, value)
    result = box.verify_submission_checksum(version, attachment.sha256)
    assert result["declaration_matches"] is True
    assert result["matches"] is False
    assert result["content_verified"] is False
    assert result["verification_status"] == "MISMATCH"
    assert box.get_submission_attachment(version)["content_verified"] is False


@pytest.mark.parametrize("collection", ["submission_drafts", "submission_attachments"])
@pytest.mark.parametrize("mode", ["seed", "advance"])
def test_authoring_and_reload_reject_inconsistent_complete_artifacts(collection, mode):
    box = HandInBox({})
    assert box.save_submission_draft(**_args())["has_draft"]
    if collection == "submission_attachments":
        box.submit_assignment("A3")
    before = box.config.model_dump()
    after = copy.deepcopy(before)
    attachment = list(after[collection].values())[-1]
    if collection == "submission_drafts":
        attachment = attachment["attachment"]
    attachment["sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="CONTENT_CHECKSUM_MISMATCH"):
        MainModel(**after)
    with pytest.raises(ValueError, match="CONTENT_CHECKSUM_MISMATCH"):
        validate_authoring(before, after, mode)


@pytest.mark.parametrize("change", [
    {"file_name": "renamed.csv"},
    {"content_text": "x", "byte_size": 1, "sha256": hashlib.sha256(b"x").hexdigest()},
    {"content_mode": "preview", "content_text": None},
])
def test_authoring_cannot_replace_or_downgrade_recorded_evidence(change):
    box = HandInBox({})
    version = _submit(box)
    before = box.config.model_dump()
    after = copy.deepcopy(before)
    ref = after["submission_versions"][version]["attachment_ref"]
    after["submission_attachments"][ref].update(change)
    # Internally consistent replacement is still not permission to rewrite history.
    MainModel(**after)
    with pytest.raises(ValueError, match="immutable"):
        validate_authoring(before, after, "advance")


def test_public_checksum_refuses_unencodable_and_non_string_inputs():
    box = HandInBox({})
    assert box.compute_text_checksum("\ud800")["error"]["code"] == "CONTENT_ENCODING_INVALID"
    assert box.compute_text_checksum(None)["error"]["code"] == "INVALID_ARGUMENT"


def test_registered_toolmanager_full_flow_and_authoring_validation(tmp_path):
    entry = json.loads((ROOT / "configs/environment_config_verified.json").read_text())["HandInBox"]
    source = ROOT / entry["path"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == entry["code_sha256"]
    registry = tmp_path / "environment_config.json"
    registry.write_text(json.dumps({"HandInBox": {**entry, "path": str(source)}}))
    manager = ToolManager(str(registry), builtin_config_path="", check_determinism=False)
    try:
        session = manager.get_or_create_client("HandInBox-integrity", {})
        assert "compute_text_checksum" in session["tools"]
        def call(name, **args):
            return json.loads(manager.call_tool("HandInBox-integrity", f"handinbox_{name}", args))
        checksum = call("compute_text_checksum", content_text=TEXT)
        assert checksum["byte_size"] == len(TEXT.encode("utf-8"))
        args = _args(byte_size=checksum["byte_size"], sha256=checksum["sha256"])
        assert call("save_submission_draft", **args)["draft"]["attachment"]["content_verified"] is True
        assert call("check_submission_readiness", assignment_ref="A3")["submission_permitted"] is True
        version = call("submit_assignment", assignment_ref="A3")["submission_version_ref"]
        assert call("get_submission_attachment", submission_version_ref=version)["content_text"] == TEXT
        assert call("verify_submission_checksum", submission_version_ref=version, sha256=checksum["sha256"])["matches"] is True
        state = session["instance"].config.model_dump()
        manager.validate_authoring("HandInBox", state, state, "seed")
        damaged = copy.deepcopy(state)
        ref = damaged["submission_versions"][version]["attachment_ref"]
        damaged["submission_attachments"][ref]["sha256"] = "0" * 64
        with pytest.raises(ValueError, match="CONTENT_CHECKSUM_MISMATCH"):
            manager.validate_authoring("HandInBox", state, damaged, "seed")
    finally:
        manager.shutdown()


@pytest.fixture
def native_manager(tmp_path):
    """Exercise current code without changing the checked-in library binding."""
    source = ROOT / "envs_verified/tools/HandInBox.py"
    registry = tmp_path / "handinbox.json"
    registry.write_text(json.dumps({"HandInBox": {
        "mode": "real", "path": str(source),
        "code_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }}))
    manager = ToolManager(str(registry), builtin_config_path="", check_determinism=False)
    try:
        yield manager
    finally:
        manager.shutdown()


def _learner_state(learner_ref, *, with_draft=False):
    box = HandInBox({})
    if with_draft:
        assert box.save_submission_draft(**_args())["has_draft"]
    state = box.config.model_dump()
    state["learner"]["learner_ref"] = learner_ref
    for collection in ("roster_mirrors", "extension_decisions", "submission_cases",
                       "submission_versions", "submission_drafts"):
        for row in state[collection].values():
            row["learner_ref"] = learner_ref
    return state


def _native_call(manager, client_id):
    def call(name, **args):
        return json.loads(manager.call_tool(client_id, f"handinbox_{name}", args))
    return call


@pytest.mark.parametrize("learner_ref", ["NS-2026-00417", "NS-2026-00903"])
def test_native_seeded_own_records_and_draft_lifecycle_are_reachable(native_manager, learner_ref):
    manager = native_manager
    assert validate_authoring_compatibility(manager, "HandInBox")["status"] == "compatible"
    proposal = _learner_state(learner_ref, with_draft=True)
    original = copy.deepcopy(proposal)
    state, receipt = materialize_seed_states(
        manager, {"HandInBox": proposal}, ["HandInBox"], proposal["current_time"],
    )
    assert receipt["status"] == "seeded" and proposal == original
    client_id = "HandInBox-own"
    manager.get_or_create_client(client_id, state["HandInBox"])
    call = _native_call(manager, client_id)
    profile = call("get_learner_profile")
    assert profile["learner"]["learner_ref"] == learner_ref
    assert profile["governing_roster"]["learner_ref"] == learner_ref
    assert [row["submission_ref"] for row in profile["submission_cases"]] == ["S-2026-0719"]
    assert len(profile["drafts"]) == 1
    basis = call("get_submission_basis", assignment_ref="A3")
    assert basis["governing_extension_ref"] == "EXT-2026-0311"
    assert basis["effective_due_at"] == "2026-07-27T23:59:00-04:00"
    assert basis["submission_permitted"] is True
    current = call("get_current_submission", assignment_ref="A3")["current_version"]
    assert current["learner_ref"] == learner_ref
    assert current["submission_version_ref"] == "S-2026-0719-v2"
    assert len(call("list_submission_versions", assignment_ref="A3")["versions"]) == 2
    assert call("get_submission_version", submission_version_ref="S-2026-0719-v1")["learner_ref"] == learner_ref
    assert call("get_submission_attachment", submission_version_ref="S-2026-0719-v2")["file_name"] == "maya_chen_a3_v2.xlsx"
    assert len(call("list_submission_events", assignment_ref="A3")["events"]) == 2

    stored_draft = call("get_submission_draft", assignment_ref="A3")["draft"]
    saved = call("save_submission_draft", **_args(note_to_tutor="Ready for review"))["draft"]
    assert saved["draft_id"] == stored_draft["draft_id"]
    assert call("get_submission_draft", assignment_ref="A3")["draft"] == saved
    assert len(call("get_learner_profile")["drafts"]) == 1
    assert call("discard_submission_draft", assignment_ref="A3")["discarded"] is True
    assert call("get_submission_draft", assignment_ref="A3")["has_draft"] is False
    saved = call("save_submission_draft", **_args())["draft"]
    assert call("get_submission_draft", assignment_ref="A3")["draft"] == saved
    assert call("check_submission_readiness", assignment_ref="A3")["submission_permitted"] is True
    submitted = call("submit_assignment", assignment_ref="A3")
    assert submitted["learner_ref"] == learner_ref
    assert submitted["version_number"] == 3
    version_ref = submitted["submission_version_ref"]
    assert call("get_current_submission", assignment_ref="A3")["current_version"]["submission_version_ref"] == version_ref
    assert call("get_submission_attachment", submission_version_ref=version_ref)["content_text"] == TEXT
    assert call("verify_submission_checksum", submission_version_ref=version_ref, sha256=_args()["sha256"])["matches"] is True
    assert call("get_submission_draft", assignment_ref="A3")["has_draft"] is False

    restored_id = "HandInBox-restored"
    manager.get_or_create_client(restored_id, manager.get_config(client_id))
    restored = _native_call(manager, restored_id)
    assert restored("get_submission_version", submission_version_ref=version_ref)["learner_ref"] == learner_ref
    assert restored("withdraw_submission", assignment_ref="A3", version_number=3,
                    reason_code="SUBMITTED_IN_ERROR")["late_status"] == "WITHDRAWN"
    assert restored("get_current_submission", assignment_ref="A3")["current_version"] is None
    assert restored("get_submission_attachment", submission_version_ref=version_ref)["content_text"] == TEXT


def _foreign_records(learner_ref, assignment_ref):
    """Distinct foreign keys, optionally on the same assignment as the signed-in learner."""
    state = _learner_state(learner_ref, with_draft=True)
    collections = ("roster_mirrors", "extension_decisions", "submission_cases", "submission_versions",
                   "submission_attachments", "submission_drafts", "submission_events")
    replacements = {key: f"OTHER-{key}" for collection in collections for key in state[collection]}
    replacements.update({"RST-2026-0142": "OTHER-RST-2026-0142", "A3": assignment_ref})

    def rename(value):
        if isinstance(value, dict):
            return {replacements.get(key, key): rename(item) for key, item in value.items()}
        if isinstance(value, list):
            return [rename(item) for item in value]
        return replacements.get(value, value) if isinstance(value, str) else value

    foreign = {collection: rename(state[collection]) for collection in collections}
    # Neither a higher foreign roster version nor a newer foreign decision may govern.
    foreign["roster_mirrors"]["OTHER-RST-2026-0142-v3"]["roster_version"] = 99
    foreign["extension_decisions"]["OTHER-EXT-2026-0311"]["decided_at"] = "2026-07-20T21:00:00+00:00"
    return foreign


@pytest.mark.parametrize("learner_ref,other_ref", [
    ("NS-2026-00417", "NS-2026-00903"), ("NS-2026-00903", "NS-2026-00417"),
])
@pytest.mark.parametrize("other_assignment", ["A3", "A4"])
def test_native_other_subjects_stay_hidden_and_unchanged(native_manager, learner_ref, other_ref, other_assignment):
    manager = native_manager
    state = _learner_state(learner_ref)
    foreign = _foreign_records(other_ref, other_assignment)
    for collection, rows in foreign.items():
        state[collection] = {**rows, **state[collection]}
    # Mixed-owner storage is a read-isolation control, not an admitted Seed proposal:
    # the existing authoring hook forbids foreign roster/extension mirrors in new seeds.
    client_id = "HandInBox-isolation"
    manager.get_or_create_client(client_id, state)
    call = _native_call(manager, client_id)
    profile = call("get_learner_profile")
    assert profile["governing_roster"]["roster_ref"] == "RST-2026-0142"
    assert [row["submission_ref"] for row in profile["submission_cases"]] == ["S-2026-0719"]
    assert profile["drafts"] == []
    assert call("get_submission_draft", assignment_ref=other_assignment)["has_draft"] is False
    assert call("get_current_submission", assignment_ref="A3")["submission_ref"] == "S-2026-0719"
    versions = call("list_submission_versions", assignment_ref="A3")["versions"]
    assert [row["submission_version_ref"] for row in versions] == ["S-2026-0719-v1", "S-2026-0719-v2"]
    assert all(not row["event_ref"].startswith("OTHER-") for row in call("list_submission_events", assignment_ref="A3")["events"])
    basis = call("get_submission_basis", assignment_ref="A3")
    assert [row["extension_ref"] for row in basis["extension_decisions"]] == ["EXT-2026-0311"]
    if other_assignment == "A4":
        assert call("get_current_submission", assignment_ref="A4")["current_version"] is None
        assert call("list_submission_versions", assignment_ref="A4")["versions"] == []
        assert call("list_submission_events", assignment_ref="A4")["events"] == []
        assert call("withdraw_submission", assignment_ref="A4", version_number=2,
                    reason_code="SUBMITTED_IN_ERROR")["error"]["code"] == "VERSION_NOT_FOUND"
    before = manager.get_config(client_id)
    for name in ("get_submission_version", "get_submission_attachment", "verify_submission_checksum"):
        args = {"submission_version_ref": "OTHER-S-2026-0719-v2"}
        if name == "verify_submission_checksum":
            args["sha256"] = "a" * 64
        assert call(name, **args)["error"]["code"] == "NOT_YOUR_SUBMISSION"
    assert manager.get_config(client_id) == before
    assert call("discard_submission_draft", assignment_ref=other_assignment)["error"]["code"] == "NO_DRAFT"
    assert call("save_submission_draft", **_args())["has_draft"]
    assert call("submit_assignment", assignment_ref="A3")["learner_ref"] == learner_ref
    extension = call("record_extension_decision", extension_ref="EXT-OWN-NEW", assignment_ref="A3",
                     status="APPROVED", original_due_at="2026-07-24T23:59:00-04:00",
                     requested_at="2026-07-18T10:00:00-04:00", decided_at="2026-07-19T10:00:00-04:00",
                     decided_by_staff_ref="STAFF-0114", new_due_at="2026-07-28T23:59:00-04:00")
    assert extension["is_governing"] is True
    assert call("get_submission_basis", assignment_ref="A3")["governing_extension_ref"] == "EXT-OWN-NEW"
    roster = call("record_roster_enrollment", roster_ref="RST-OWN-NEW", roster_version=4,
                  course_code="DATA-110-EN", section_code="01", term_code="2026-SU",
                  tutor_staff_ref="Daniel Ortiz", enrollment_status="ACTIVE",
                  effective_from="2026-07-06T00:00:00-04:00")
    assert roster["learner_ref"] == learner_ref
    assert call("get_learner_profile")["governing_roster"]["roster_ref"] == "RST-OWN-NEW"
    after = manager.get_config(client_id)
    assert after["extension_decisions"]["EXT-2026-0311"]["is_governing"] is False
    for collection, rows in foreign.items():
        for key, row in rows.items():
            assert after[collection][key] == row


def _stage_complete_csv(box):
    text = "name,city\r\nZoë,東京\r\n"
    assert box.save_submission_draft(**_args(text))["has_draft"] is True
    return text


@pytest.mark.parametrize("clock,permitted,deadline_met,code", [
    ("2026-07-12T22:00:00+00:00", False, True, "WINDOW_NOT_OPEN"),
    ("2026-07-20T22:00:00+00:00", True, True, None),
    ("2026-07-28T22:00:00+00:00", True, False, None),
    ("2026-08-01T22:00:00+00:00", False, False, "WINDOW_CLOSED"),
])
def test_native_deadline_and_action_window_are_distinct_joint_requirements(clock, permitted, deadline_met, code):
    box = HandInBox({"current_time": clock})
    text = _stage_complete_csv(box)
    readiness = box.check_submission_readiness("A3")
    assert readiness["submission_permitted"] is permitted
    assert (datetime.fromisoformat(clock) <= datetime.fromisoformat(readiness["effective_due_at"])) is deadline_met
    assert readiness["would_be_late_status"] == ("RECEIVED" if deadline_met else "LATE")
    before = box.config.model_dump()
    result = box.submit_assignment("A3")
    if not permitted:
        assert code in readiness["blocking_codes"]
        assert result["error"]["code"] == code
        assert box.config.model_dump() == before
        return
    # API success after the public due instant is not an on-time completion.
    assert result["received_at"] == clock
    assert result["late_status"] == ("RECEIVED" if deadline_met else "LATE")
    assert box.get_submission_attachment(result["submission_version_ref"])["content_text"] == text


def test_native_complete_body_is_reachable_but_draft_is_not_a_receipt():
    box = HandInBox({})
    current = box.get_current_submission("A3")
    events = box.list_submission_events("A3")
    text = _stage_complete_csv(box)
    draft = box.get_submission_draft("A3")["draft"]
    assert draft["attachment"]["content_text"] == text
    assert draft["attachment"]["content_verified"] is True
    assert box.get_current_submission("A3") == current
    assert box.list_submission_events("A3") == events
    submitted = box.submit_assignment("A3")
    assert submitted["version_number"] == current["latest_version_number"] + 1
    assert box.list_submission_events("A3")["events"][-1]["event_ref"] == submitted["event_ref"]
    assert box.get_submission_attachment(submitted["submission_version_ref"])["content_text"] == text
