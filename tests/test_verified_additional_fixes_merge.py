"""Regression coverage for seven complete verified asset fixes selected from the donor."""
from datetime import datetime, timedelta
from pathlib import Path
import socket

import pytest

from src.tools.tool_validation import load_module_from_path, release_module

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def copied_asset(tmp_path, monkeypatch):
    modules = []
    def no_network(*_a, **_k):
        pytest.fail("Copied asset regression cannot contact network")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    def load(name):
        path = tmp_path / f"{name}.py"
        path.write_bytes((ROOT / "envs_verified/tools" / f"{name}.py").read_bytes())
        module = load_module_from_path(name, str(path))
        modules.append(module)
        return module, module.TOOL_CLASS({})
    yield load
    for module in modules:
        release_module(module)


def test_goal_finish_time_accepts_minutes_above_59(copied_asset):
    module, _desk = copied_asset("GoalBoard")
    assert module._parse_finish_time("62:00", "target_finish_time") == ("01:02:00", 3720)


def test_peer_payment_reference_preserves_t_plus_one_settlement(copied_asset):
    _module, desk = copied_asset("AccountLedger")
    tomorrow = (datetime.fromisoformat(desk.config.current_time).date() + timedelta(days=1)).isoformat()
    before = desk.config.model_dump()
    result = desk.record_payment_reference(payment_reference="audit-t-plus-one", amount=19.20,
        settlement_date=tomorrow, funding_account_last4="2210", payee_name="AUDIT PAYEE")
    assert "error" not in result and result["amount"] == 19.20
    assert result["settlement_date"] == tomorrow
    assert desk.config.model_dump() != before


def test_holding_copy_number_matches_declared_string_wire_type(copied_asset):
    _module, desk = copied_asset("LibraryCatalog")
    holdings, error = desk._build_holdings([{"call_number": "AUDIT-1", "location_code": "local_history_room",
        "copy_number": "2", "copy_note": "", "lending_terms": "library_use_only"}])
    assert error is None and holdings[0].copy_number == 2


def test_colon_citation_uses_exact_digest_without_upgrading_historical_status(copied_asset):
    _module, desk = copied_asset("DocsLibrary")
    label = next(iter(desk.config.versions))
    read = desk.get_documentation_version(label)
    check = desk.check_documentation_citation(version_label=label,
        citation_token="tcl:" + label + ":" + read["content_digest"])
    assert "digest_mismatch" not in check["reasons"]
    assert check["content_digest"] == read["content_digest"]
    assert check["citable"] is False  # A valid digest does not erase supersession.


def test_page_anchor_uses_absolute_passage_line_numbers(copied_asset):
    module, desk = copied_asset("SourceIndex")
    passage = next(p for p in desk.config.passages.values() if p.page is not None)
    passage.line_start, passage.line_end, passage.line_count = 3, 4, 2
    passage.text = "first audit line\nsecond audit line"
    revision = desk.config.revisions[passage.revision_id]
    assert desk._anchor_text(revision, module.PageAnchor(page=passage.page, line_start=3, line_end=4), None) == passage.text


def test_preference_preserves_peer_phone_as_supported_telephone(copied_asset):
    _module, desk = copied_asset("AppointmentDesk")
    result = desk.apply_preference_versions(person_reference="PR-2026-0184", versions=[{
        "preference_key": "contact_method", "preference_version_id": "audit-pref-phone", "version_number": 99,
        "value": "phone", "recorded_at": desk.config.current_time}],
        source_reference="audit-public-preference-read", absent_keys=[])
    assert "error" not in result
    contact = next(row for row in result["current_versions"] if row["preference_key"] == "contact_method")
    assert contact["value"] == "telephone"


def test_expired_rejected_evidence_is_recorded_as_rejected_not_verified(copied_asset):
    module, desk = copied_asset("StaffRecords")
    employee = module.EmployeeRecord(employee_reference="EMP-AUDIT", placement_reference="PL-AUDIT",
        current_release_reference="REL-AUDIT", release_version=1, candidate_reference="CND-AUDIT",
        employer_name="Audit Kitchen", start_date="2026-08-17", pay_rate=22.0, pay_unit="hour", currency="USD",
        shift="evening", legal_name="Audit Person", contact_email="audit@example.invalid", contact_phone="5550100",
        hr_owner="Audit Owner", created_at=desk.config.current_time, onboarding_status="onboarding_started",
        status_changed_at=desk.config.current_time)
    desk.config.employees[employee.employee_reference] = employee
    result = desk.record_document_check(employee_reference=employee.employee_reference,
        document_code="food_handler_card", document_reference="AUDIT-CARD", checked_at=desk.config.current_time,
        checked_by="Audit Checker", result="rejected", expires_on="2026-08-16")
    assert "error" not in result and result["result"] == "rejected"
    assert result["expires_on"] == "2026-08-16"
