import json
import hashlib
import re
from datetime import datetime, timedelta
from pathlib import Path

import copy

from src.gen.env_gen.checks import _boundary_values, _probe, _utc_alias_values
import pytest

from src.gen.env_gen.checks import (
    IMPOSSIBLE_DATE,
    _default_args,
    _invalid_values,
    _is_date,
    _state_round_trip_problem,
    advance_clock,
    check_clock,
    declared_effects,
    is_read_tool,
    probe_default_world,
    probe_judge_calls,
    run_checks,
)
from src.tools.tool_manager import ToolManager
from src.utils.tool_result import is_tool_error

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ACTIVE_ENVIRONMENTS = json.loads((PROJECT_ROOT / "configs/environment_config.json").read_text())


@pytest.fixture(scope="module")
def active_library():
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    for name, entry in ACTIVE_ENVIRONMENTS.items():
        assert manager.register_server(name, str(PROJECT_ROOT / entry["path"]))
    yield manager
    manager.shutdown()


@pytest.mark.parametrize("name", sorted(ACTIVE_ENVIRONMENTS))
def test_active_library_opening_is_isolated_and_preserves_materialized_state(active_library, name):
    opening = active_library.default_world(name)
    expected_default = copy.deepcopy(opening)
    independent = active_library.default_world(name)
    opening.clear()
    assert independent == expected_default
    assert active_library.default_world(name) == expected_default
    cls = active_library._servers[name]["tool_class"]
    state_model = type(cls(copy.deepcopy(independent)).config)
    variants = {"default": independent}
    future = copy.deepcopy(independent)
    for field in ("current_time", "today"):
        value = future.get(field)
        if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}", value):
            future[field] = (datetime.strptime(value[:10], "%Y-%m-%d") + timedelta(days=45)).strftime("%Y-%m-%d") + value[10:]
            variants["later_clock"] = future
            break
    stale = copy.deepcopy(independent)
    counters = [key for key, value in stale.items() if type(value) is int and re.search(r"seq|counter", key)]
    if counters:
        for key in counters:
            stale[key] = 1
        variants["stale_counters"] = stale
    for label, state in variants.items():
        try:
            expected = state_model(**copy.deepcopy(state)).model_dump(mode="json")
        except ValueError:
            if label == "stale_counters": # A state-model invariant can forbid stale counters.
                continue
            raise
        opened = cls(copy.deepcopy(state)).config.model_dump(mode="json")
        assert opened == expected, (name, label)
        assert cls(copy.deepcopy(opened)).config.model_dump(mode="json") == opened, (name, label)


@pytest.mark.parametrize("filename", ["environment_config.json", "environment_builtin_config.json"])
def test_registered_source_hashes_match_files(filename):
    registry = json.loads((PROJECT_ROOT / "configs" / filename).read_text())
    for name, entry in registry.items():
        if isinstance(entry, dict) and entry.get("code_sha256"):
            assert hashlib.sha256((PROJECT_ROOT / entry["path"]).read_bytes()).hexdigest() == entry["code_sha256"], name


DEFECTIVE = '''
from typing import Dict
from datetime import date
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Claim(BaseModel):
    claim_id: str = Field(..., description="ID")
    acres: int = Field(..., ge=0, description="Acres")
    filed_on: str = Field(..., description="Filing date")

class Desk(BaseModel):
    current_time: str = Field(default="2025-06-01T00:00:00Z", description="Clock")
    {extra_field}
    claim_seq: int = Field(default=0, description="Counter")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims")

DATABASE_SCHEMA = [Claim, Desk]

class ClaimsDesk:
    def __init__(self, config: dict):
        self.config = Desk(**config)

    def _valid(self, value: str) -> bool:
        parts = value.split("-")
        return len(parts) == 3 and 1 <= int(parts[1]) <= 12 and 1 <= int(parts[2]) <= 31

    @tool
    def locate_claim(self, acres: int, filed_on: str) -> dict:
        """Locate a claim.

        Args:
            acres: Surveyed acres.
            filed_on: Filing date (YYYY-MM-DD).

        Returns:
            The claim.
        """
        {body}

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Get a claim.

        Args:
            claim_id: Claim ID.

        Returns:
            The claim.
        """
        if claim_id not in self.config.claims:
            return {{"error": {{"code": "not_found", "message": "No such claim"}}}}
        return self.config.claims[claim_id].model_dump()

TOOL_CLASS = ClaimsDesk
'''

BAD_BODY = '''if not filed_on or not self._valid(filed_on):
            return {"error": "invalid filed_on"}
        self.config.claim_seq += 1
        claim_id = f"clm_{self.config.claim_seq}"
        self.config.claims[claim_id] = Claim(claim_id=claim_id, acres=acres, filed_on=filed_on)
        return self.config.claims[claim_id].model_dump()'''

GOOD_BODY = '''try:
            date.fromisoformat(filed_on)
        except ValueError:
            return {"error": "invalid filed_on"}
        if acres < 0:
            return {"error": "acres must be non-negative"}
        self.config.claim_seq += 1
        claim_id = f"clm_{self.config.claim_seq}"
        self.config.claims[claim_id] = Claim(claim_id=claim_id, acres=acres, filed_on=filed_on)
        return self.config.claims[claim_id].model_dump()'''


def _manager(tmp_path, body, extra_field=""):
    path = tmp_path / "ClaimsDesk.py"
    path.write_text(DEFECTIVE.replace("{body}", body).replace("{extra_field}", extra_field)
                    .replace("{{", "{").replace("}}", "}"), encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    return manager


def test_second_stored_clock_is_reported(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY, 'today: str = Field(default="2025-06-01", description="Today")')
    findings = check_clock(manager, "ClaimsDesk")
    assert len(findings) == 1 and "`today`" in findings[0]


def test_clean_environment_passes_every_check(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY)
    assert run_checks(manager, "ClaimsDesk") == []
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 5, "filed_on": "2025-05-01"}}]
    assert probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger) == []


def test_replay_reaches_partial_writes_and_impossible_dates(tmp_path):
    manager = _manager(tmp_path, BAD_BODY)
    ledger = [
        {"tool_name": "claimsdesk_get_claim", "arguments": {"claim_id": "clm_9"}},
        {"tool_name": "claimsdesk_locate_claim", "arguments": json.dumps({"acres": 5, "filed_on": "2025-05-01"})},
    ]
    findings = probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger)
    text = "\n".join(findings)
    # acres=-1 passes the guard, bumps the counter, then the model raises
    assert "locate_claim(acres=-1, other arguments valid) raised" in text
    assert "was refused but changed /claim_seq" in text
    assert 'locate_claim(filed_on="2025-02-31", other arguments valid) stored the impossible date' in text


def test_successful_read_probe_cannot_mutate_state(tmp_path):
    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "")
    source = source.replace("{{", "{").replace("}}", "}")
    source = source.replace(
        "        if claim_id not in self.config.claims:",
        '        if claim_id == "zz_unknown_404":\n'
        '            self.config.claim_seq += 1\n'
        '            return {"claim": None}\n'
        "        if claim_id not in self.config.claims:",
    )
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    try:
        assert manager.register_server("ClaimsDesk", str(path))
        findings = probe_default_world(manager, "ClaimsDesk", {"get_claim": False, "locate_claim": True})
        assert any("get_claim" in finding and "/claim_seq" in finding for finding in findings)
        assert manager.default_world("ClaimsDesk")["claim_seq"] == 0
    finally:
        manager.shutdown()


def test_default_world_probe_reaches_tools_without_seeded_rows(tmp_path):
    manager = _manager(tmp_path, BAD_BODY)
    findings = probe_default_world(manager, "ClaimsDesk")
    assert any("impossible date" in finding for finding in findings)


def test_default_probe_detects_a_write_before_a_baseline_serialization_crash(tmp_path):
    manager = _manager(tmp_path, '''self.config.claim_seq += 1
        raise ValueError("response cannot be serialized")''')
    try:
        findings = probe_default_world(manager, "ClaimsDesk")
        assert any("refused calls changed state" in finding and "locate_claim(" in finding
                   and "/claim_seq" in finding for finding in findings)
    finally:
        manager.shutdown()


def test_a_read_that_writes_then_crashes_after_time_passes_is_reported(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY)
    path = tmp_path / "ClaimsDesk.py"
    path.write_text(path.read_text().replace(
        "        if claim_id not in self.config.claims:",
        '''        if self.config.current_time > "2025-07-01":
            self.config.claim_seq += 1
            raise ValueError("response cannot be serialized")
        if claim_id not in self.config.claims:''',
    ))
    manager.unregister_server("ClaimsDesk")
    assert manager.register_server("ClaimsDesk", str(path))
    try:
        findings = probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), [
            {"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 5, "filed_on": "2025-05-01"}},
            {"tool_name": "claimsdesk_get_claim", "arguments": {"claim_id": "clm_1"}},
        ])
        assert any("Once time had passed" in finding and "get_claim(" in finding
                   and "/claim_seq" in finding for finding in findings)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("payload", [
    {"Error": {"Message": "Reservation not found"}}, # Hotel / AWS
    {"error_type": "INVALID_INPUT", "error_code": "INVALID_FIELD", "error_message": "bad", "request_id": "r1"}, # Plaid
    {"code": "ValidationError", "message": "Invalid customer type."}, # Ach / Twilio-style
    {"ok": False, "error": "channel_not_found"}, # Slack
    {"status": 404, "title": "Not Found"}, # RFC 7807
    {"errors": [{"detail": "missing"}]}, # JSON:API
    {"code": "NotFound", "message": "Customer not found."},
    {"Fault": {"faultcode": "Client", "faultstring": "bad"}}, # SOAP
    {"returnCode": 1, "errors": [{"errorCode": 101, "errorReason": "INVALID_LOAN_ACCOUNT_ID"}]}, # Mambu
    {"errorCode": 101, "errorSource": "id", "errorReason": "INVALID_LOAN_ACCOUNT_ID"},
    {"message": "Invalid amount", "status_code": 422, "status": 422, "error_code": "invalid", "code": "invalid"}, # Affirm
    {"object": "error", "code": "validation_error", "message": "m", "param": "error_type", "doc_url": "u"}, # Stripe
    {"Elements": [], "ErrorNumber": 3010, "Message": "Invalid company", "Type": "Validation"}, # Sage-style
    {"errorCode": "MISSING", "errorMessage": "x", "parameter": "id"},
    {"errorCode": "LOCKED", "status": "LOCKED", "userMessage": "Account locked"},
    {'status': 'rejected', 'reason': 'invalid'},
    {'status': 'error', 'message': 'unknown', 'traceId': 't1'},
    {'status': 'failed', 'request_id': 'r1'},
    {'code': 'INVALID', 'message': 'invalid value'},
    {'status_code': 2001, 'data': {}},
    {'error': {'code': 'INVALID'}, 'csid': 'A1'},
    {'status': 'error', 'code': 400, 'errors': ['invalid'], 'message': 'Bad request', 'action': 'Choose another resource'},
    {'status': 'error', 'code': 409, 'message': 'Conflict', 'remediation': 'retry'},
    {'status': 'rejected', 'message': 'Invalid', 'action': 'retry'},
    {'Status': 'Error', 'Message': 'Invalid ticket', 'ErrorList': ['missing'], 'WarningList': []},
    {'status': 'error', 'message': 'Invalid input', 'details': {}, 'hint': 'retry'},
    {'status': 'error', 'code': 409, 'remediation': 'retry'},
    {'status': 'denied', 'message': 'Not allowed'},
    {'status': 'failed', 'status_code': 502, 'request_id': 'r1'},
    {'status': 'rejected', 'code': 422, 'action': 'correct input'},
    {'status_code': 400, 'requestId': 'request-1', 'message': 'Invalid input'},
    {'status': 404, 'traceId': 'trace-1', 'detail': 'Missing'},
])
def test_native_error_envelopes_are_refusals(payload):
    assert is_tool_error(json.dumps(payload))


@pytest.mark.parametrize("payload", [
    {"id": "txn_1", "status": "succeeded", "error": None},
    {"id": 7, "status": "error", "device": "pump-2"},
    {"device_id": "d1", "status": "error", "battery": 80},
    {"status": "error", "csid": "C1", "valid_values": ["a", "b"]},
    {"status": "ERROR", "data": None},
    {"processed": 2, "errors": []},
    {"id": "ach_1", "return_code": "R01", "status": "returned"}, # a completed negative outcome
    {"code": 0, "message": "success"},
    {"id": "evt_1", "status": 404, "url": "/x"}, # a stored HTTP log row
    {"code": "SAVE10", "message": "Discount applied"},
    {"code": "482913", "message": "Verification code sent"},
    {"claim_id": "c1", "fault": "insured"},
    {"deleted": ["a"], "errors": [{"key": "b"}]}, # partial success
    {"valid": False, "errors": ["x"]}, # a validation report
    {"ok": False, "missing": ["x"]},
    {"url": "u", "status_code": 404}, # a monitoring probe
    {"id": "pay_1", "status": "failed"}, # a completed negative outcome
    {"delivery_status": "FAILED", "http_status": 502, "error_code": "timeout"},
    {"returnCode": 0, "returnStatus": "SUCCESS"},
    {"sid": "SM1", "messaging_service_sid": "MG1", "status": "failed", "error_code": 30007}, # Twilio message
    {"status_code": 1000, "status_message": "Success", "data": {}}, # OCPI
    {"status_code": 200, "message": "OK"},
    {"meta": {"count": 0}, "data": []},
    {"object": "customer", "id": "cus_1", "meta": {}},
])
def test_success_bodies_are_not_refusals(payload):
    assert not is_tool_error(json.dumps(payload))


@pytest.mark.parametrize("payload, refused", [
    ({"status": "failed", "transaction_id": "t1"}, False), # a domain object's negative outcome
    ({"status": "error", "request_id": "r1", "message": "bad"}, True),
    ({"status": "rejected", "reason": "x"}, True),
    ({"transactionId": "t1", "status": "REJECTED"}, False), # camelCase domain id
    ({"status": "error", "message": "not found", "traceId": "abc"}, True), # a tracing id is no domain id
    ({"requestId": "r1", "status": "rejected"}, True),
])
def test_failure_status_is_a_refusal_only_without_a_domain_id(payload, refused):
    assert is_tool_error(json.dumps(payload)) is refused


def test_nested_profile_today_is_reported(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY, 'profile: Dict[str, str] = Field(default_factory=lambda: {"today": "2025-06-01", "name": "Desk"})')
    findings = check_clock(manager, "ClaimsDesk")
    assert len(findings) == 1 and "`profile.today`" in findings[0]


def test_event_date_equal_to_today_is_not_a_clock(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY, 'opens_on: str = Field(default="2025-06-01", description="Opening")')
    assert check_clock(manager, "ClaimsDesk") == []


def test_constructor_that_resets_the_clock_is_reported(tmp_path):
    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    source = source.replace("self.config = Desk(**config)",
                            'self.config = Desk(**config)\n        self.config.current_time = "2025-06-01T00:00:00Z"')
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    findings = check_clock(manager, "ClaimsDesk")
    assert any("overwrites the stored clock" in finding for finding in findings)





def test_a_looping_tool_times_out_on_the_main_thread_and_in_workers(tmp_path, monkeypatch):
    import threading
    import src.tools.tool_manager as tool_manager_module

    monkeypatch.setattr(tool_manager_module, "TOOL_CALL_TIMEOUT", 0.5)
    path = tmp_path / "LoopDesk.py"
    path.write_text('''
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Loop(BaseModel):
    current_time: str = Field(default="2025-06-01T00:00:00Z", description="Clock")

DATABASE_SCHEMA = [Loop]

class LoopDesk:
    def __init__(self, config: dict):
        self.config = Loop(**config)

    @tool
    def spin(self) -> dict:
        """Spin forever, swallowing ordinary exceptions.

        Returns:
            Nothing.
        """
        while True:
            try:
                pass
            except Exception:
                pass

TOOL_CLASS = LoopDesk
''', encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("LoopDesk", str(path))
    manager.get_or_create_client("LoopDesk-main", {})
    assert "did not return within" in manager.call_tool("LoopDesk-main", "loopdesk_spin", {})
    results = []

    def worker():
        manager.get_or_create_client("LoopDesk-worker", {})
        results.append(manager.call_tool("LoopDesk-worker", "loopdesk_spin", {}))

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(5)
    assert not thread.is_alive() and "did not return within" in results[0]


def test_an_aliased_state_field_is_reported(tmp_path):
    from src.gen.env_gen.checks import check_aliases

    manager = _manager(tmp_path, GOOD_BODY, 'class_: str = Field(default="desk", alias="class", description="Class")')
    findings = check_aliases(manager, "ClaimsDesk")
    assert len(findings) == 1 and "Desk.class_ (alias `class`)" in findings[0]
    assert check_aliases(_manager(tmp_path, GOOD_BODY), "ClaimsDesk") == []


def test_a_policy_counter_the_schema_lacks_fails_admission(tmp_path):
    from src.tools.world_author import validate_authoring_compatibility

    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    policy = ('AUTHORING_POLICY = {"seed": ["/claims"], "advance": [], "protected": [], '
              '"collections": {"/claims": {"key": "claim_id", "counter": "/%s"}}}\n\nTOOL_CLASS = ClaimsDesk')
    manager = ToolManager(check_determinism=False)
    path.write_text(source.replace("TOOL_CLASS = ClaimsDesk", policy % "claim_seq"), encoding="utf-8")
    assert manager.register_server("ClaimsDesk", str(path))
    assert validate_authoring_compatibility(manager, "ClaimsDesk")["status"] == "compatible"
    # A counter only the policy names is injected by Seed and rejected by the schema
    path.write_text(source.replace("TOOL_CLASS = ClaimsDesk", policy % "claim_counter"), encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    with pytest.raises(ValueError, match="fails Seed materialization"):
        validate_authoring_compatibility(manager, "ClaimsDesk")


def test_a_read_that_settles_overdue_work_is_reported_after_time_passes(tmp_path):
    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    # Clean on the default world, but writes once the clock has moved past a deadline
    source = source.replace(
        "        if claim_id not in self.config.claims:",
        '        if self.config.current_time >= "2026":\n            self.config.claim_seq += 100\n'
        "        if claim_id not in self.config.claims:",
    )
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    assert not any("Once time had passed" in f for f in run_checks(manager, "ClaimsDesk"))
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 5, "filed_on": "2025-05-01"}},
              {"tool_name": "claimsdesk_get_claim", "arguments": {"claim_id": "clm_1"}}]
    findings = probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger)
    assert any(f.startswith("Once time had passed") and "get_claim(" in f for f in findings)


def test_a_baseline_crash_from_a_code_bug_is_reported_but_a_value_error_is_not(tmp_path):
    crash = GOOD_BODY.replace("self.config.claim_seq += 1", "self.config.missing_counter += 1")
    findings = probe_default_world(_manager(tmp_path, crash), "ClaimsDesk")
    assert any(f.startswith("These tools crashed on a valid call") and "locate_claim(" in f and "missing_counter" in f for f in findings)
    # A plain ValueError may come from the guessed arguments, so it stays silent
    guessed = GOOD_BODY.replace("self.config.claim_seq += 1", 'raise ValueError("could not convert string to float")')
    assert not any("crashed on a valid call" in f for f in probe_default_world(_manager(tmp_path, guessed), "ClaimsDesk"))


def _get_claim_that_writes(tmp_path):
    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    path.write_text(source.replace(
        "        if claim_id not in self.config.claims:",
        "        self.config.claim_seq += 1\n        if claim_id not in self.config.claims:",
    ), encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    return manager


def test_a_read_named_tool_the_sketch_declares_as_a_writer_is_not_reported(tmp_path):
    from src.gen.env_gen.checks import declared_effects

    sketch = {"tools": [
        {"name": "get_claim", "behavior": "Returns the claim and assigns a fine when it is overdue."},
        {"name": "get_other", "behavior": "Returns a claim. No state change."},
        {"name": "check_totals", "behavior": "Pure read that sets nothing; it assigns nothing."},
        {"name": "list_claims", "behavior": "Lists claims."},
        {"name": "create_claim", "behavior": "Creates a claim and writes the ledger."},
    ]}
    writers = declared_effects(sketch)
    assert writers == {"get_claim": True}
    manager = _get_claim_that_writes(tmp_path)
    assert any("get_claim(" in f for f in probe_default_world(manager, "ClaimsDesk"))
    assert not any("These read tools changed state" in f for f in probe_default_world(manager, "ClaimsDesk", writers))


def test_a_native_business_outcome_is_not_rewritten_as_a_refusal(tmp_path):
    body = GOOD_BODY.replace('return {"error": "invalid filed_on"}',
                             'return {"id": "check-1", "status": "failed", "errorCode": "BAD_DATE"}')
    assert probe_default_world(_manager(tmp_path, body), "ClaimsDesk") == []


def test_a_record_entering_error_status_is_not_a_refused_partial_write(tmp_path):
    body = GOOD_BODY.replace(
        'return self.config.claims[claim_id].model_dump()',
        'return {**self.config.claims[claim_id].model_dump(), "status": "error"}',
    )
    tools = _manager(tmp_path, body)
    try:
        assert probe_default_world(tools, "ClaimsDesk") == []
        assert probe_judge_calls(tools, "ClaimsDesk", tools.default_world("ClaimsDesk"), [
            {"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 2, "filed_on": "2025-05-01"}},
        ]) == []
    finally:
        tools.shutdown()


def test_the_judges_refused_call_that_changed_state_is_reported_with_the_changed_path(tmp_path):
    manager = _manager(tmp_path, BAD_BODY)
    # acres=-1 passes the guard, bumps the counter, then the model raises
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": -1, "filed_on": "2025-05-01"}}]
    findings = probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger)
    assert any(f.startswith("These calls from the Judge's audit were refused") and "changed /claim_seq" in f for f in findings)
    assert not any("Judge's audit" in f for f in probe_judge_calls(
        _manager(tmp_path, GOOD_BODY), "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger))


def test_a_misspelled_field_read_is_reported_but_library_attributes_are_not(tmp_path):
    from src.gen.env_gen.checks import check_attributes

    typo = GOOD_BODY.replace('f"clm_{self.config.claim_seq}"', 'f"clm_{self.config.claim_sec}"')
    findings = check_attributes(_manager(tmp_path, typo), "ClaimsDesk")
    assert len(findings) == 1 and "`.claim_sec`" in findings[0] and "`claim_seq`" in findings[0]
    assert check_attributes(_manager(tmp_path, GOOD_BODY), "ClaimsDesk") == []


def test_a_tool_that_stores_rows_off_the_policy_key_is_reported(tmp_path):
    source = DEFECTIVE.replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    policy = ('AUTHORING_POLICY = {"seed": ["/claims"], "advance": [], "protected": [], '
              '"collections": {"/claims": {"key": "claim_id", "counter": "/claim_seq"}}}\n\nTOOL_CLASS = ClaimsDesk')
    seq_keyed = GOOD_BODY.replace("self.config.claims[claim_id]", "self.config.claims[str(self.config.claim_seq)]")

    def findings(body):
        path = tmp_path / "ClaimsDesk.py"
        path.write_text(source.replace("{body}", body).replace("TOOL_CLASS = ClaimsDesk", policy), encoding="utf-8")
        manager = ToolManager(check_determinism=False)
        assert manager.register_server("ClaimsDesk", str(path))
        return probe_default_world(manager, "ClaimsDesk")

    assert any("break the AUTHORING_POLICY collections" in f and "row '1' must be stored under its claim_id 'clm_1'" in f
               for f in findings(seq_keyed))
    assert not any("AUTHORING_POLICY" in f for f in findings(GOOD_BODY))


def test_a_module_attribute_reached_through_import_is_not_a_misspelling():
    from src.gen.env_gen.checks import misspelled_attributes

    source = "class Profile:\n    timeZone: str = 'UTC'\n\ndef f(dt):\n    return dt.replace(tzinfo=__import__('datetime').timezone.utc)\n"
    assert misspelled_attributes(source) == []


def test_advance_crash_on_judge_world_is_a_finding(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY)
    path = tmp_path / "ClaimsDesk.py"
    # advance() handles the default world but not a claim the tools wrote
    path.write_text(path.read_text() + '''
def advance(state, new_time):
    for claim in state["claims"].values():
        date.fromisoformat(claim["filed_on"] + "T")
    return {**state, "current_time": new_time}
''', encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    assert check_clock(manager, "ClaimsDesk") == []
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 5, "filed_on": "2025-05-01"}},
              {"tool_name": "claimsdesk_get_claim", "arguments": {"claim_id": "clm_1"}}]
    findings = probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"), ledger)
    assert any("Advancing the Judge's final world" in f and "ValueError" in f for f in findings)


def test_contract_drift_names_added_and_changed_tools(tmp_path):
    from src.gen.env_gen.checks import contract_drift, public_contract
    frozen = public_contract(_manager(tmp_path, GOOD_BODY), "ClaimsDesk")
    assert contract_drift(frozen, public_contract(_manager(tmp_path, BAD_BODY), "ClaimsDesk")) == []
    path = tmp_path / "ClaimsDesk.py"
    source = path.read_text().replace("def get_claim(self, claim_id: str)", "def get_claim(self, claim_id: int)")
    path.write_text(source.replace("TOOL_CLASS = ClaimsDesk", '''    @tool
    def close_claim(self, claim_id: str) -> dict:
        """Close a claim.

        Args:
            claim_id: Claim ID.

        Returns:
            The claim.
        """
        return {}

TOOL_CLASS = ClaimsDesk'''), encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    [finding] = contract_drift(frozen, public_contract(manager, "ClaimsDesk"))
    assert "added claimsdesk_close_claim" in finding and "changed parameters of claimsdesk_get_claim" in finding


@pytest.mark.parametrize("name", ["title", "description", "examples"])
def test_public_contract_retains_metadata_named_business_fields(tmp_path, name):
    from src.gen.env_gen.checks import public_contract
    source = (DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "")
              .replace("{{", "{").replace("}}", "}").replace("claim_id", name))
    path = tmp_path / "ClaimsDesk.py"
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    try:
        assert manager.register_server("ClaimsDesk", str(path))
        contract = public_contract(manager, "ClaimsDesk")
        parameter = contract["tools"]["claimsdesk_get_claim"]
        assert parameter["properties"][name] == {"type": "string"}
        assert name in parameter["required"]
        assert contract["state"][0]["properties"][name] == {"type": "string"}
        assert contract["state"][1]["$defs"]["Claim"]["properties"][name] == {"type": "string"}
    finally:
        manager.shutdown()


def test_public_contract_keeps_business_values_in_literal_defaults(tmp_path):
    from src.gen.env_gen.checks import public_contract
    value = {"title": "Claim review", "description": "Evidence pending", "examples": ["clm_1"]}
    manager = _manager(tmp_path, GOOD_BODY, f'template: dict = Field(default={value!r}, description="Template")')
    try:
        contract = public_contract(manager, "ClaimsDesk")
        assert contract["state"][1]["properties"]["template"]["default"] == value
    finally:
        manager.shutdown()


@pytest.mark.parametrize("name,spec,expected", [
    ("lot_code", {"type": "string", "description": "Omit for LOT-{YYYY-MM-DD}; an opaque identifier."}, False),
    ("notes", {"type": "string", "description": "ISO 8601 date of the previous review may be mentioned."}, False),
    ("recorded_on", {"type": "string"}, True),
    ("date_sampled", {"type": "string"}, True),
    ("DateOfBirth", {"type": "string"}, True),
    ("orderDate", {"type": "string"}, True),
    ("start_time", {"type": "string"}, True),
    ("time_zone", {"type": "string"}, False),
    ("timeZone", {"type": "string"}, False),
    ("day_of_week", {"type": "string"}, False),
    ("on_behalf_of", {"type": "string"}, False),
    ("onBehalfOf", {"type": "string"}, False),
    ("notes_on_arrival", {"type": "string"}, False),
    ("receivedAt", {"type": "string"}, True),
    ("value", {"type": "string", "format": "date"}, True),
    ("value", {"anyOf": [{"type": "string", "format": "date-time"}, {"type": "null"}]}, True),
])
def test_date_probe_requires_a_date_name_or_schema_format(name, spec, expected):
    assert _is_date(name, spec) is expected
    assert (IMPOSSIBLE_DATE in _invalid_values(name, spec)) is expected


@pytest.mark.parametrize("name,spec,expected", [
    ("value", {"type": "string", "format": "date-time"}, "2026-07-01T09:00:00Z"),
    ("received_at", {"type": "string"}, "2026-07-01T09:00:00Z"),
    ("received_at", {"type": "string", "format": "date"}, "2026-07-01"),
    ("filed_on", {"type": "string", "description": "Timestamp HH:MM"}, "2026-07-01"),
    ("lot_code", {"type": "string", "description": "Auto-generated from YYYY-MM-DD"}, "1"),
])
def test_default_arguments_do_not_guess_temporal_semantics_from_description(name, spec, expected):
    state = {"current_time": "2026-07-01T09:00:00Z"}
    assert _default_args({name: spec}, [name], state) == {name: expected}


def test_explicit_effects_override_names_and_contradictory_prose():
    effects = declared_effects({"tools": [
        {"name": "get_claim", "writes": True, "behavior": "Read-only lookup."},
        {"name": "resolve_claim", "writes": False, "behavior": "Updates a computed return value."},
        {"name": "get_legacy", "behavior": "Stores a persistent access record."},
        {"name": "get_other", "behavior": "Returns a copy."},
    ]})
    assert effects == {"get_claim": True, "resolve_claim": False, "get_legacy": True}
    assert not is_read_tool("get_claim", effects)
    assert is_read_tool("resolve_claim", effects)
    assert not is_read_tool("get_legacy", effects)
    assert is_read_tool("get_other", effects)
    assert not is_read_tool("create_other", effects)


def test_explicit_read_guarantee_is_checked_even_for_non_read_named_tool(tmp_path):
    manager = _manager(tmp_path, GOOD_BODY)
    effects = declared_effects({"tools": [{"name": "locate_claim", "writes": False}]})
    assert any("These read tools changed state" in finding
               for finding in probe_default_world(manager, "ClaimsDesk", effects))


@pytest.mark.parametrize("parameter,is_date", [("lot_code", False), ("produced_on", True)])
def test_default_world_does_not_force_date_validation_on_an_opaque_identifier(tmp_path, parameter, is_date):
    source = '''
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class World(BaseModel):
    current_time: str = Field(default="2026-07-01T09:00:00Z", description="Clock")
    value: str = Field(default="", description="Stored input")

class LotDesk:
    def __init__(self, config):
        self.config = World(**config)

    @tool
    def record_lot(self, PARAMETER: str) -> dict:
        """Record a lot.

        Args:
            PARAMETER: Omit for an auto-generated LOT-{YYYY-MM-DD}; otherwise a caller value.

        Returns:
            A lot record.
        """
        self.config.value = PARAMETER
        return {"value": PARAMETER}

DATABASE_SCHEMA = [World]
TOOL_CLASS = LotDesk
'''.replace("PARAMETER", parameter)
    path = tmp_path / "LotDesk.py"
    path.write_text(source)
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert manager.register_server("LotDesk", str(path))
    findings = probe_default_world(manager, "LotDesk")
    assert any("impossible calendar date" in finding for finding in findings) is is_date


PERMITS = '''
from typing import Dict, Literal
from pydantic import BaseModel, Field
from src.utils.decorator import tool


class Permit(BaseModel):
    permit_id: str = Field(..., description="ID")
    kind: str = Field(..., description="Kind")
    expires_on: str = Field(..., description="Expiry date")
    status: str = Field(default="active", description="Status")


class Office(BaseModel):
    current_time: str = Field(default="2026-07-01T09:00:00Z", description="Clock")
    permit_seq: int = Field(default=0, description="Counter")
    permits: Dict[str, Permit] = Field(default_factory=dict, description="Permits")
    {extra}


DATABASE_SCHEMA = [Permit, Office]


def advance(state, new_time):
    state = {**state, "current_time": new_time}
    state["permits"] = {
        key: {**row, "status": "expired" if row["expires_on"] < new_time[:10] else row["status"]}
        for key, row in state.get("permits", {}).items()
    }
    return state


class PermitOffice:
    def __init__(self, config: dict):
        self.config = Office(**config)

    @tool
    def issue_permit(self, kind: Literal["food", "craft"], expires_on: str) -> dict:
        """Issue a permit.

        Args:
            kind: Permit kind.
            expires_on: Expiry date (YYYY-MM-DD).

        Returns:
            The permit.
        """
        {kind_check}
        if len(expires_on) != 10 or expires_on[4] != "-" or not "01" <= expires_on[5:7] <= "12" or not "01" <= expires_on[8:] <= "28":
            return {"error": {"code": "invalid_date", "message": "expires_on must be YYYY-MM-DD"}}
        self.config.permit_seq += 1
        permit_id = f"p{self.config.permit_seq}"
        self.config.permits[permit_id] = Permit(permit_id=permit_id, kind=kind, expires_on=expires_on)
        return self.config.permits[permit_id].model_dump()

    @tool
    def get_permit(self, permit_id: str) -> dict:
        """Get a permit.

        Args:
            permit_id: Permit ID from issue_permit.

        Returns:
            The permit.
        """
        if permit_id not in self.config.permits:
            return {"error": {"code": "not_found", "message": "No such permit"}}
        return self.config.permits[permit_id].model_dump()


TOOL_CLASS = PermitOffice
'''


NAMED = 'if kind not in ("food", "craft"):\n            return {"error": {"code": "invalid_kind", "message": "kind must be food or craft"}}'


BARE = 'if kind not in ("food", "craft"):\n            return {"error": {"code": "invalid_kind", "message": "unknown kind"}}'


def _office(tmp_path, kind_check=NAMED, extra=""):
    path = tmp_path / "PermitOffice.py"
    path.write_text(PERMITS.replace("{kind_check}", kind_check).replace("{extra}", extra), encoding="utf-8")
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert manager.register_server("PermitOffice", str(path))
    return manager


def test_a_sketched_write_in_a_read_named_tool_is_not_vetoed_as_a_read():
    # FirstAidLog attempt 1 lost its admission when "Requires no write access" read as read-only
    sketch = {"tools": [
        {"name": "get_dispatch_summary", "behavior": "Creates an immutable Disclosure each call. Requires no write access to incidents."},
        {"name": "check_eligibility", "behavior": "Checks eligibility and records a new EligibilityCheck row."},
        {"name": "list_logs", "behavior": "Lists the log entries and records of an incident."},
        {"name": "get_incident", "behavior": "Returns the incident. No side effects; state unchanged."},
    ]}
    assert declared_effects(sketch) == {"get_dispatch_summary": True, "check_eligibility": True}


@pytest.mark.parametrize("kind_check, expected", [
    ("", "succeeded with a value outside"), (BARE, None), (NAMED, None),
])
def test_an_enum_parameter_refuses_unlisted_values_without_repeating_its_schema(tmp_path, kind_check, expected):
    findings = run_checks(_office(tmp_path, kind_check), "PermitOffice")
    assert findings == [] if expected is None else any(expected in finding for finding in findings)


def test_advance_time_moves_through_the_hook_and_replays(tmp_path):
    manager = _office(tmp_path)
    default = manager.default_world("PermitOffice")
    manager.get_or_create_client("PermitOffice-judge", default)
    manager.call_tool("PermitOffice-judge", "permitoffice_issue_permit", {"kind": "food", "expires_on": "2026-07-10"})
    moved = json.loads(advance_clock(manager, "PermitOffice-judge", "PermitOffice", {"new_time": "2026-07-20T09:00:00Z"}))
    assert moved["success"] and manager.get_config("PermitOffice-judge")["permits"]["p1"]["status"] == "expired"
    back = json.loads(advance_clock(manager, "PermitOffice-judge", "PermitOffice", {"new_time": "2026-07-02T00:00:00Z"}))
    assert "error" in back # Time never goes backwards
    ledger = [
        {"tool_name": "permitoffice_issue_permit", "arguments": {"kind": "food", "expires_on": "2026-07-10"}},
        {"tool_name": "advance_time", "arguments": '{"new_time": "2026-07-20T09:00:00Z"}'},
        {"tool_name": "permitoffice_issue_permit", "arguments": {"kind": "craft", "expires_on": "2026-08-01"}},
    ]
    assert probe_judge_calls(manager, "PermitOffice", default, ledger) == []


def test_advancing_a_naive_clock_keeps_it_naive(tmp_path):
    source = PERMITS.replace("{kind_check}", NAMED).replace("{extra}", "").replace("2026-07-01T09:00:00Z", "2026-07-01T09:00:00")
    path = tmp_path / "PermitOffice.py"
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert manager.register_server("PermitOffice", str(path))
    default = manager.default_world("PermitOffice")
    manager.get_or_create_client("PermitOffice-judge", default)
    result = json.loads(advance_clock(manager, "PermitOffice-judge", "PermitOffice", {"new_time": "2026-07-20T09:00:00Z"}))
    assert result["current_time"] == "2026-07-20T09:00:00"


def test_an_integer_enum_is_probed_with_an_integer(tmp_path):
    source = PERMITS.replace('kind: Literal["food", "craft"]', "kind: Literal[1, 2]").replace(
        "{kind_check}", 'if kind not in (1, 2):\n            return {"error": {"code": "invalid_kind", "message": "kind must be 1 or 2"}}'
    ).replace("{extra}", "").replace("kind=kind", "kind=str(kind)")
    path = tmp_path / "PermitOffice.py"
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert manager.register_server("PermitOffice", str(path))
    assert not [f for f in run_checks(manager, "PermitOffice") if "kind=" in f]


def test_invalid_in_place_clock_hook_restores_the_prior_judge_world(tmp_path):
    manager = _office(tmp_path)
    try:
        initial = manager.default_world("PermitOffice")
        manager.get_or_create_client("PermitOffice-judge", initial)

        def invalid_advance(state, new_time):
            state["current_time"] = new_time
            state["permit_seq"] = "invalid integer"
            return state

        manager._servers["PermitOffice"]["module"].advance = invalid_advance
        result = advance_clock(manager, "PermitOffice-judge", "PermitOffice", {"new_time": "2026-07-20T09:00:00Z"})
        assert result.startswith("Error calling advance_time: the resulting world is invalid")
        assert manager.get_config("PermitOffice-judge") == initial
    finally:
        manager.shutdown()


@pytest.mark.parametrize('key', ['csid', 'uuid', 'ref', 'reference', 'case_no', 'claimNumber', 'permit_ref'])
def test_native_business_decisions_are_records_regardless_of_id_spelling(key):
    assert not is_tool_error(json.dumps({key: 'A1', 'status': 'rejected', 'reason': 'Not eligible'}))
    assert is_tool_error(json.dumps({key: 'A1', 'success': False, 'status': 'rejected'}))


@pytest.mark.parametrize("status", ["failed", "rejected", "denied"])
@pytest.mark.parametrize("http_field", ["code", "statuscode", "status_code"])
def test_retrieved_negative_records_keep_their_http_metadata(status, http_field):
    payload = {"csid": "C1", "status": status, http_field: 502, "attempt": 2}
    assert not is_tool_error(json.dumps(payload))
    assert is_tool_error(json.dumps({**payload, "success": False}))


REPLACEMENTS = '''
from typing import Dict, Optional
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Record(BaseModel):
    record_id: str = Field(description="Business record ID")
    replacement_id: Optional[str] = Field(default=None, description="Next record in the correction chain")

class World(BaseModel):
    current_time: str = Field(default="2026-08-24T13:00:00Z", description="Clock")
    records: Dict[str, Record] = Field(
        default_factory=lambda: {key: Record(record_id=key) for key in ("A", "B", "C")},
        description="Records, including retained correction history",
    )

DATABASE_SCHEMA = [Record, World]

def validate_state(state):
    for start in state["records"]:
        seen = set()
        key = start
        while state["records"][key]["replacement_id"] is not None:
            target = state["records"][key]["replacement_id"]
            if target not in state["records"] or target in seen:
                raise ValueError("replacement chain is missing a record or cyclic")
            if REJECT_HISTORY and state["records"][target]["replacement_id"] is not None:
                raise HOOK_EXCEPTION("replacement " + target + " was itself replaced")
            seen.add(key)
            key = target

def validate_authoring(before, after, mode):
    if before != after:
        raise AssertionError("Authoring permissions forbid public record edits")

def advance(state, new_time):
    state["current_time"] = new_time
    if BREAK_ON_ADVANCE:
        state["records"]["A"]["replacement_id"] = "missing"
    return state

class ReplacementDesk:
    def __init__(self, config: dict):
        self.config = World(**config)

    @tool
    def replace_record(self, record_id: str, replacement_id: str) -> dict:
        """Replace the current business record.

        Args:
            record_id: Existing record being corrected.
            replacement_id: Existing different un-replaced record.

        Returns:
            The retained corrected record with its replacement ID.
        """
        rows = self.config.records
        if (record_id not in rows or replacement_id not in rows or record_id == replacement_id
                or rows[record_id].replacement_id is not None or rows[replacement_id].replacement_id is not None):
            return {"error": "ineligible replacement"}
        rows[record_id].replacement_id = replacement_id
        return rows[record_id].model_dump()

TOOL_CLASS = ReplacementDesk
'''


def _replacements(tmp_path, *, reject_history=False, hook_exception="ValueError", break_on_advance=False):
    path = tmp_path / "ReplacementDesk.py"
    path.write_text(REPLACEMENTS.replace("REJECT_HISTORY", repr(reject_history))
                    .replace("HOOK_EXCEPTION", hook_exception).replace("BREAK_ON_ADVANCE", repr(break_on_advance)))
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert manager.register_server("ReplacementDesk", str(path))
    return manager


def _replacement_ledger():
    return [
        {"tool_name": "replacementdesk_replace_record", "arguments": {"record_id": "A", "replacement_id": "B"}},
        {"tool_name": "replacementdesk_replace_record", "arguments": {"record_id": "B", "replacement_id": "C"}},
    ]


@pytest.mark.parametrize("hook_exception", ["ValueError", "AssertionError"])
def test_successful_native_write_reports_the_exact_call_that_breaks_state_invariants(tmp_path, hook_exception):
    manager = _replacements(tmp_path, reject_history=True, hook_exception=hook_exception)
    try:
        initial = manager.default_world("ReplacementDesk")
        assert probe_judge_calls(manager, "ReplacementDesk", initial, _replacement_ledger()[:1]) == []
        findings = probe_judge_calls(manager, "ReplacementDesk", initial, _replacement_ledger())
        assert any('replace_record({"record_id": "B", "replacement_id": "C"})' in finding
                   and f"state invariant check raised {hook_exception}" in finding
                   and "replacement B was itself replaced" in finding for finding in findings)
    finally:
        manager.shutdown()


def test_valid_replacement_chain_keeps_stale_history_and_ignores_authoring_transition_permissions(tmp_path):
    manager = _replacements(tmp_path)
    try:
        initial = manager.default_world("ReplacementDesk")
        manager.get_or_create_client("ReplacementDesk-proof", initial)
        for entry in _replacement_ledger():
            assert not is_tool_error(manager.call_tool("ReplacementDesk-proof", entry["tool_name"], entry["arguments"]))
        saved = manager.get_config("ReplacementDesk-proof")
        assert saved["records"]["A"]["replacement_id"] == "B"
        assert saved["records"]["B"]["replacement_id"] == "C"
        with pytest.raises(AssertionError, match="Authoring permissions"):
            manager.validate_authoring("ReplacementDesk", initial, saved, "advance")
        assert _state_round_trip_problem(manager, "ReplacementDesk", saved) is None
        assert probe_judge_calls(manager, "ReplacementDesk", initial, _replacement_ledger()) == []
    finally:
        manager.shutdown()


def test_replayed_clock_write_is_checked_and_attributed_to_advance_time(tmp_path):
    manager = _replacements(tmp_path, break_on_advance=True)
    try:
        initial = manager.default_world("ReplacementDesk")
        findings = probe_judge_calls(manager, "ReplacementDesk", initial, [
            {"tool_name": "advance_time", "arguments": {"new_time": "2026-08-25T13:00:00Z"}},
        ])
        assert any('advance_time({"new_time": "2026-08-25T13:00:00Z"})' in finding
                   and "state invariant check raised ValueError" in finding
                   and "replacement chain is missing" in finding for finding in findings)
    finally:
        manager.shutdown()


def test_unexpected_state_checker_failure_propagates_without_mutating_saved_input(tmp_path, monkeypatch):
    manager = _replacements(tmp_path)
    try:
        initial = manager.default_world("ReplacementDesk")
        original = json.loads(json.dumps(initial))

        def unavailable(_env, state):
            state["records"].clear()
            raise RuntimeError("invariant checker unavailable")

        monkeypatch.setattr(manager, "validate_state", unavailable)
        with pytest.raises(RuntimeError, match="invariant checker unavailable"):
            _state_round_trip_problem(manager, "ReplacementDesk", initial)
        assert initial == original
        with pytest.raises(RuntimeError, match="invariant checker unavailable"):
            probe_judge_calls(manager, "ReplacementDesk", initial, _replacement_ledger())
        assert initial == original
    finally:
        manager.shutdown()


_HOURS_SOURCE = '''
from typing import Optional
import math
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Hours(BaseModel):
    value: Optional[float] = Field(default=None, gt=0, description="Positive recorded hours")
    phase: int = Field(default=0, ge=0, description="Workflow phase")
    notes: str = Field(default="", description="Retained text")

DATABASE_SCHEMA = [Hours]

def validate_authoring(before, after, mode):
    if before != after:
        raise ValueError("Authoring cannot edit public workflow data")

class HoursDesk:
    def __init__(self, config: dict):
        self.config = Hours(**config)

    @tool
    def record_hours(self, hours: float) -> dict:
        """Record positive work hours.

        Args:
            hours: Positive work hours.

        Returns:
            The recorded value and phase.
        """
        if not math.isfinite(hours):
            return {"error": "hours must be finite"}
        if hours <= 0:
            return {"error": "hours must be positive"}
        self.config.value = VALUE
        return {"value": self.config.value, "phase": self.config.phase}

    @tool
    def advance_phase(self) -> dict:
        """Move to the next workflow phase.

        Returns:
            The new phase.
        """
        self.config.phase += 1
        return {"phase": self.config.phase}

TOOL_CLASS = HoursDesk
'''

def _hours_manager(tmp_path, value="float(hours)"):
    path = tmp_path / "HoursDesk.py"
    path.write_text(_HOURS_SOURCE.replace("VALUE", value))
    result = ToolManager(check_determinism=False, builtin_config_path="")
    assert result.register_server("HoursDesk", str(path))
    return result

_TEMPORAL_SOURCE = '''
from datetime import datetime
from typing import List
from pydantic import BaseModel, Field
from src.utils.decorator import tool

STAMP = "2026-07-20T13:20:00Z"

class Events(BaseModel):
    times: List[str] = Field(default_factory=lambda: [STAMP], description="Retained same-event versions")

DATABASE_SCHEMA = [Events]

def validate_state(state):
    values = state["times"]
    if any(IDENTITY for value in values):
        raise ValueError("retained event identity changed")

class EventDesk:
    def __init__(self, config):
        self.config = Events(**config)

    @tool
    def record_event(self, value: int, event_at: str) -> dict:
        """Record another version of the same physical event.

        Args:
            value: Positive measurement.
            event_at: ISO 8601 timestamp of the observed event.

        Returns:
            The recorded timestamp or a native refusal.
        """
        if value < 0:
            return {"error": "negative measurement"}
        try:
            moment = datetime.fromisoformat(event_at.replace("Z", "+00:00"))
        except ValueError:
            return {"error": "invalid timestamp"}
        if moment.tzinfo is None or moment != datetime.fromisoformat(STAMP.replace("Z", "+00:00")):
            return {"error": "different event"}
        VARIANT_REFUSAL
        self.config.times.append(event_at)
        return {"event_at": event_at}

TOOL_CLASS = EventDesk
'''

def _temporal_manager(tmp_path, mode="invalid", parameter="event_at", tool="record_event"):
    identity = 'value != values[0]' if mode != "valid" else (
        'datetime.fromisoformat(value.replace("Z", "+00:00")) '
        '!= datetime.fromisoformat(values[0].replace("Z", "+00:00"))')
    refusal = "pass"
    if mode == "refuse":
        refusal = 'if not event_at.endswith("Z"):\n            return {"error": "Z required"}'
    elif mode == "partial":
        refusal = ('if not event_at.endswith("Z"):\n            self.config.times.append(event_at)'
                   '\n            return {"error": "failed after write"}')
    source = _TEMPORAL_SOURCE.replace("IDENTITY", identity).replace("VARIANT_REFUSAL", refusal)
    if mode in {"noop", "rejected"}:
        source = source.replace('self.config.times.append(event_at)', 'pass')
    if mode == "rejected":
        source = source.replace('return {"event_at": event_at}', 'return {"error": "not permitted"}')
    source = source.replace("event_at", parameter).replace("record_event", tool)
    path = tmp_path / "EventDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("EventDesk", str(path))
    return tools

class TestSemanticAdmission:
    def test_small_positive_boundary_detects_rounding_into_invalid_state(self, tmp_path):
        tools = _hours_manager(tmp_path, "round(float(hours), 1)")
        try:
            findings = run_checks(tools, "HoursDesk")
            assert any("record_hours(hours=0.01)" in finding and "cannot round-trip" in finding
                       and "greater than 0" in finding for finding in findings)
        finally:
            tools.shutdown()

    def test_valid_precision_and_controlled_domain_refusals_remain_legal(self, tmp_path):
        tools = _hours_manager(tmp_path, "float(hours)")
        try:
            assert run_checks(tools, "HoursDesk") == []
            # Refusing values below the supported precision is a valid API contract.
            path = tmp_path / "HoursDesk.py"
            path.write_text(path.read_text().replace("if hours <= 0:", "if hours < 0.1:"))
            tools.unregister_server("HoursDesk")
            assert tools.register_server("HoursDesk", str(path))
            assert run_checks(tools, "HoursDesk") == []
        finally:
            tools.shutdown()

    def test_every_replayed_write_is_checked_not_just_the_first_per_tool(self, tmp_path):
        tools = _hours_manager(tmp_path, "0.0 if self.config.phase >= 3 else float(hours)")
        ledger = []
        for _ in range(4):
            ledger.extend([{"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
                           {"tool_name": "hoursdesk_advance_phase", "arguments": {}}])
        try:
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), ledger)
            assert any("record_hours" in finding and "cannot round-trip" in finding for finding in findings)
        finally:
            tools.shutdown()

    def test_a_successful_finite_input_that_overflows_storage_is_a_strict_json_finding(self, tmp_path):
        tools = _hours_manager(tmp_path, "float(hours) * 1e308")
        try:
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 2.0}},
            ])
            assert any("record_hours" in finding and "saved state is not strict JSON" in finding
                       for finding in findings)
        finally:
            tools.shutdown()

    def test_argument_boundaries_reach_more_than_the_first_success_state(self, tmp_path):
        tools = _hours_manager(tmp_path, "0.0 if self.config.phase == 1 and hours < 0.1 else float(hours)")
        ledger = [{"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
                  {"tool_name": "hoursdesk_advance_phase", "arguments": {}},
                  {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}}]
        try:
            assert run_checks(tools, "HoursDesk") == []
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), ledger)
            assert any("record_hours(hours=0.01)" in finding and "cannot round-trip" in finding
                       for finding in findings)
        finally:
            tools.shutdown()

    def test_schema_round_trip_preserves_the_snapshot_and_never_applies_authoring_permissions(self, tmp_path):
        tools = _hours_manager(tmp_path)
        try:
            initial = tools.default_world("HoursDesk")
            changed = {**initial, "value": 1.0}
            assert _state_round_trip_problem(tools, "HoursDesk", changed) is None
            assert changed == {**initial, "value": 1.0}
            # The authoring hook forbids this transition; public writes are still valid.
            with pytest.raises(ValueError, match="Authoring cannot"):
                tools.validate_authoring("HoursDesk", initial, changed, "advance")
            assert run_checks(tools, "HoursDesk") == []
        finally:
            tools.shutdown()

    def test_noncanonical_saved_values_are_findings_and_checker_errors_are_unassessed(self, tmp_path, monkeypatch):
        tools = _hours_manager(tmp_path, "int(hours)")
        try:
            assert "reload changes the saved representation" in _state_round_trip_problem(
                tools, "HoursDesk", {"value": 1, "phase": 0, "notes": ""})
            def broken(_env, state):
                state["phase"] = 999
                raise RuntimeError("validator unavailable")
            monkeypatch.setattr(tools, "canonicalize_config", broken)
            snapshot = tools.default_world("HoursDesk")
            original = copy.deepcopy(snapshot)
            with pytest.raises(RuntimeError, match="validator unavailable"):
                _state_round_trip_problem(tools, "HoursDesk", snapshot)
            with pytest.raises(RuntimeError, match="validator unavailable"):
                run_checks(tools, "HoursDesk")
            assert snapshot == original
        finally:
            tools.shutdown()

    @pytest.mark.parametrize("refused", [False, True])
    def test_type_only_writes_are_not_hidden_by_python_numeric_equality(self, tmp_path, refused):
        source = _HOURS_SOURCE.replace('    phase: int =', '    flag: bool = Field(default=False, description="Workflow flag")\n    phase: int =')
        source = source.replace("self.config.value = VALUE", "self.config.flag = 0")
        if refused:
            source = source.replace('return {"value": self.config.value, "phase": self.config.phase}',
                                    'return {"error": "failed after write"}')
        path = tmp_path / "HoursDesk.py"
        path.write_text(source)
        tools = ToolManager(check_determinism=False, builtin_config_path="")
        assert tools.register_server("HoursDesk", str(path))
        try:
            with pytest.warns(UserWarning, match="Pydantic serializer warnings"):
                findings = run_checks(tools, "HoursDesk")
                replay = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                    {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
                ])
            expected = "refused" if refused else "cannot round-trip"
            assert any(expected in finding and "record_hours" in finding for finding in findings)
            assert any(expected in finding and "record_hours" in finding for finding in replay)
        finally:
            tools.shutdown()

    def test_replay_does_not_blame_later_tools_for_a_refused_call_that_corrupted_state(self, tmp_path):
        source = _HOURS_SOURCE.replace("VALUE", "0.0").replace(
            'return {"value": self.config.value, "phase": self.config.phase}',
            'return {"error": "failed after write"}',
        )
        path = tmp_path / "HoursDesk.py"
        path.write_text(source)
        tools = ToolManager(check_determinism=False, builtin_config_path="")
        assert tools.register_server("HoursDesk", str(path))
        try:
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
                {"tool_name": "hoursdesk_advance_phase", "arguments": {}},
            ])
            assert any("refused" in finding and "record_hours" in finding for finding in findings)
            assert not any("advance_phase" in finding for finding in findings)
        finally:
            tools.shutdown()

    def test_numeric_boundaries_follow_declared_type_enum_range_and_precision(self):
        assert _boundary_values({"type": "number"}) == [0.01, 0.1]
        assert _boundary_values({"type": "integer"}) == []
        assert _boundary_values({"type": "number", "enum": [0.01, 1.0]}) == []
        assert _boundary_values({"type": "number", "minimum": 0.1}) == [0.1]
        assert _boundary_values({"type": "number", "exclusiveMinimum": 0.01, "maximum": 0.1}) == [0.1]
        assert _boundary_values({"type": "number", "multipleOf": 0.1}) == [0.1]

    @pytest.mark.parametrize("value,expected", [
        ("2026-07-20T13:20:00Z", ["2026-07-20T13:20:00+00:00"]),
        ("2026-07-20T13:20:00+00:00", ["2026-07-20T13:20:00Z"]),
        ("2026-07-20T13:20:00.123456789Z", ["2026-07-20T13:20:00.123456789+00:00"]),
        ("2026-07-20T13:20:00.123456789+00:00", ["2026-07-20T13:20:00.123456789Z"]),
        ("2026-07-20", []), ("2026-07-20T13:20:00", []), ("not a date", []),
        ("2026-02-30T13:20:00Z", []), (None, []), (123, []),
        ("2026-07-20T13:20:00+02:00", []),
        ("2026-07-20T13:20:00+0000", []), ("2026-07-20T13:20:00-00:00", []),
    ])
    def test_utc_alias_is_one_suffix_only_variant_without_precision_loss(self, value, expected):
        assert _utc_alias_values("tested_at", {"type": "string"}, value) == expected

    @pytest.mark.parametrize("name,spec,eligible", [
        ("tested_at", {"type": "string"}, True),
        ("receivedAt", {"type": "string"}, True),
        ("value", {"type": "string", "format": "date-time"}, True),
        ("value", {"anyOf": [{"type": "string", "format": "date-time"}, {"type": "null"}]}, True),
        ("notes", {"type": "string", "description": "ISO 8601 date-time observation."}, False),
        ("reference_id", {"type": "string"}, False),
        ("time_zone", {"type": "string"}, False),
        ("tested_at", {"type": "number"}, False),
        ("tested_at", {"type": "string", "enum": ["2026-07-20T13:20:00Z"]}, False),
    ])
    def test_utc_alias_uses_existing_name_or_schema_detection_only(self, name, spec, eligible):
        assert bool(_utc_alias_values(name, spec, "2026-07-20T13:20:00Z")) is eligible

    def test_utc_alias_accepted_write_exposes_own_hook_failure_after_valid_baseline(self, tmp_path):
        tools = _temporal_manager(tmp_path)
        try:
            findings = probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
                {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
            ])
            assert any('record_event(event_at="2026-07-20T13:20:00+00:00"' in finding
                       and "state invariant check raised ValueError: retained event identity changed" in finding
                       for finding in findings)
            # The earlier value=-1 candidate refuses without writes; it must not disable the later UTC probe.
        finally:
            tools.shutdown()

    @pytest.mark.parametrize("mode", ["valid", "refuse"])
    def test_utc_alias_valid_state_and_atomic_native_refusal_are_both_legal(self, tmp_path, mode):
        tools = _temporal_manager(tmp_path, mode)
        observed = []
        original = tools.call_tool

        def capture(client, name, arguments):
            before = tools.get_config(client)
            result = original(client, name, arguments)
            observed.append((arguments, result, before == tools.get_config(client)))
            return result

        tools.call_tool = capture
        try:
            assert probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
                {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
            ]) == []
            aliases = [(json.loads(args) if isinstance(args, str) else args, result, atomic)
                       for args, result, atomic in observed if "+00:00" in str(args)]
            assert len(aliases) == 1
            assert ("error" in json.loads(aliases[0][1])) is (mode == "refuse")
            assert aliases[0][2] is (mode == "refuse")
        finally:
            tools.shutdown()

    def test_utc_alias_refusal_that_writes_uses_existing_atomicity_finding(self, tmp_path):
        tools = _temporal_manager(tmp_path, "partial")
        try:
            findings = probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
                {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
            ])
            assert any('record_event(event_at="2026-07-20T13:20:00+00:00"' in finding
                       and "refused but changed" in finding for finding in findings)
        finally:
            tools.shutdown()

    @pytest.mark.parametrize("mode,tool,parameter", [
        ("noop", "record_event", "event_at"),
        ("rejected", "record_event", "event_at"),
        ("noop", "lookup_event", "event_at"),
        ("valid", "record_event", "notes"),
        ("valid", "record_event", "reference_id"),
    ])
    def test_utc_alias_skips_nonwriting_refused_read_and_nondate_contexts(self, tmp_path, mode, tool, parameter):
        tools = _temporal_manager(tmp_path, mode, parameter, tool)
        arguments = []
        original = tools.call_tool

        def capture(client, name, args):
            arguments.append(args)
            return original(client, name, args)

        tools.call_tool = capture
        try:
            assert _probe(tools, "EventDesk", [(tools.default_world("EventDesk"), f"eventdesk_{tool}",
                                              {"value": 1, parameter: "2026-07-20T13:20:00Z"})]) == []
            assert not any("+00:00" in str(args) for args in arguments)
        finally:
            tools.shutdown()

    def test_large_world_is_not_a_post_code_admission_limit(self, tmp_path):
        tools = _hours_manager(tmp_path)
        try:
            original = tools.default_world
            tools.default_world = lambda env: {**original(env), "notes": "x" * 40000}
            assert run_checks(tools, "HoursDesk") == []
        finally:
            tools.shutdown()

    @pytest.mark.parametrize("optional", [False, True])
    @pytest.mark.parametrize("numeric_type", ["float", "int"])
    def test_nonfinite_probes_follow_floating_point_type_and_optional_args(self, tmp_path, optional, numeric_type):
        source = _HOURS_SOURCE.replace("VALUE", "float(hours)").replace(
            '        if not math.isfinite(hours):\n            return {"error": "hours must be finite"}\n', "",
        )
        source = source.replace("hours: float", f"hours: {numeric_type}")
        if optional:
            source = source.replace(f"hours: {numeric_type}", f"hours: Optional[{numeric_type}] = None").replace(
                "        if hours <= 0:", "        if hours is None:\n            hours = 1.0\n        if hours <= 0:",
            )
        path = tmp_path / "HoursDesk.py"
        path.write_text(source)
        tools = ToolManager(check_determinism=False, builtin_config_path="")
        assert tools.register_server("HoursDesk", str(path))
        try:
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {} if optional else {"hours": 1.0}},
            ])
            if numeric_type == "float":
                assert any("non-finite" in finding and "record_hours(hours=NaN)" in finding for finding in findings)
                assert any("saved state is not strict JSON" in finding for finding in findings)
            else:
                assert findings == []
        finally:
            tools.shutdown()

    @pytest.mark.parametrize("description,baseline,expected", [
        ("Measured value as a number such as 11.2, encoded as text.", "1.25", True),
        ("Numeric work hours encoded as text.", "2", True),
        ("External reference, preserved as supplied.", "123", False),
        ("Serial number.", "123", False),
        ("Measured value as a number such as 11.2, encoded as text.", "Absent", False),
    ])
    def test_numeric_text_probes_require_both_numeric_meaning_and_a_finite_success(self, tmp_path, description, baseline, expected):
        source = _HOURS_SOURCE.replace("hours: float", "hours: str").replace("Positive work hours.", description)
        start = source.index("        if not math.isfinite(hours):")
        end = source.index("\n    @tool\n    def advance_phase", start)
        source = source[:start] + '''        if not hours:
            return {"error": "hours cannot be empty"}
        self.config.notes = hours
        return {"notes": self.config.notes}
''' + source[end:]
        path = tmp_path / "HoursDesk.py"
        path.write_text(source)
        tools = ToolManager(check_determinism=False, builtin_config_path="")
        assert tools.register_server("HoursDesk", str(path))
        try:
            findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": baseline}},
            ])
            assert any("non-finite" in finding for finding in findings) is expected
            if expected:
                assert any('record_hours(hours="nan")' in finding and 'record_hours(hours="1e309")' in finding
                           for finding in findings)
            else:
                assert findings == []
        finally:
            tools.shutdown()

    def test_numeric_looking_ids_are_not_nonfinite_probes(self, tmp_path):
        source = _HOURS_SOURCE.replace("hours: float", "reference_id: str").replace(
            "Positive work hours.", "Numeric identifier supplied by the source.",
        ).replace("            hours: ", "            reference_id: ")
        start = source.index("        if not math.isfinite(hours):")
        end = source.index("\n    @tool\n    def advance_phase", start)
        source = source[:start] + '''        if reference_id == "zz_unknown_404":
            return {"error": "unknown reference"}
        self.config.notes = reference_id
        return {"notes": self.config.notes}
''' + source[end:]
        path = tmp_path / "HoursDesk.py"
        path.write_text(source)
        tools = ToolManager(check_determinism=False, builtin_config_path="")
        assert tools.register_server("HoursDesk", str(path))
        try:
            assert probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {"reference_id": "123"}},
            ]) == []
        finally:
            tools.shutdown()

