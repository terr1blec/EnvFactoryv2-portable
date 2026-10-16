import json
from datetime import date

import pytest

from src.gen.env_gen.checks import check_clock, probe_default_world, probe_judge_calls, run_checks
from src.tools.tool_manager import ToolManager
from src.utils.tool_result import is_tool_error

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


def test_default_world_probe_reaches_tools_without_seeded_rows(tmp_path):
    manager = _manager(tmp_path, BAD_BODY)
    findings = probe_default_world(manager, "ClaimsDesk")
    assert any("impossible date" in finding for finding in findings)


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
])
def test_native_error_envelopes_are_refusals(payload):
    assert is_tool_error(json.dumps(payload))


@pytest.mark.parametrize("payload", [
    {"id": "txn_1", "status": "succeeded", "error": None},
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



def test_read_tool_that_writes_state_is_reported(tmp_path):
    path = tmp_path / "ClaimsDesk.py"
    source = DEFECTIVE.replace("{body}", GOOD_BODY).replace("{extra_field}", "").replace("{{", "{").replace("}}", "}")
    # A read that mints a request id from a stored counter writes state
    source = source.replace(
        "        if claim_id not in self.config.claims:",
        "        self.config.claim_seq += 1\n        if claim_id not in self.config.claims:",
    )
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(check_determinism=False)
    assert manager.register_server("ClaimsDesk", str(path))
    findings = probe_default_world(manager, "ClaimsDesk")
    assert any(f.startswith("These read tools changed state") and "get_claim(" in f and "/claim_seq" in f for f in findings)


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
    from src.gen.env_gen.checks import declared_writers

    sketch = {"tools": [
        {"name": "get_claim", "behavior": "Returns the claim and assigns a fine when it is overdue."},
        {"name": "get_other", "behavior": "Returns a claim. No state change."},
        {"name": "check_totals", "behavior": "Pure read that sets nothing; it assigns nothing."},
        {"name": "list_claims", "behavior": "Lists claims."},
        {"name": "create_claim", "behavior": "Creates a claim and writes the ledger."},
    ]}
    writers = declared_writers(sketch)
    assert writers == {"get_claim"}
    manager = _get_claim_that_writes(tmp_path)
    assert any("get_claim(" in f for f in probe_default_world(manager, "ClaimsDesk"))
    assert not any("These read tools changed state" in f for f in probe_default_world(manager, "ClaimsDesk", writers))


def test_a_refusal_body_the_host_cannot_recognise_is_reported_with_the_fix(tmp_path):
    body = GOOD_BODY.replace('return {"error": "invalid filed_on"}', 'return {"errorCode": "BAD_DATE", "reason": "invalid filed_on"}')
    findings = probe_default_world(_manager(tmp_path, body), "ClaimsDesk")
    text = "\n".join(findings)
    assert "reads them as successes" in text and '"success": false' in text and "errorCode" in text
    assert not any("reads them as successes" in f for f in probe_default_world(_manager(tmp_path, GOOD_BODY), "ClaimsDesk"))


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
