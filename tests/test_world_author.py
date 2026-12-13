from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen import WorldBlocked
from src.gen.lifecycle.runtime import replay_author_calls
from src.gen.query_gen import QueryGen
from src.gen.query_gen.query import Event, Phase, Scenario, load_scenario
from src.tools.tool_manager import ToolManager
from src.tools.world_author import (
    WorldAuthor,
    changed_record_paths,
    validate_authoring_compatibility,
)

PORTAL = "CPCCandidatePortal"
SCHEDULER = "AAPCCPCMeazureScheduler"

PORTAL_SOURCE = '''from typing import Dict, List
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class NameAsId(BaseModel):
    first_name: str = Field(default="Abegail", description="First name")
    last_name: str = Field(default="Okafor", description="Last name")

class ApplicantProfile(BaseModel):
    applicant_id: str = Field(default="APP-101", description="Applicant ID")
    first_name: str = Field(default="Abegail", description="First name")
    last_name: str = Field(default="Okafor", description="Last name")

class ApplicantSnapshot(BaseModel):
    name_as_id: NameAsId = Field(default_factory=NameAsId, description="Identity name")

class ApplicationRecord(BaseModel):
    applicant_snapshot: ApplicantSnapshot = Field(default_factory=ApplicantSnapshot, description="Snapshot")

class FeeRow(BaseModel):
    code: str = Field(default="EXAM", description="Fee code")
    amount: int = Field(default=399, ge=0, description="Amount")

class PortalMessage(BaseModel):
    message_id: str = Field(..., description="Message ID")
    body: str = Field(..., description="Body")
    read: bool = Field(default=False, description="Read flag")

class PortalState(BaseModel):
    current_time: str = Field(default="2026-07-20T09:00:00Z", description="Clock")
    applicant_profile: ApplicantProfile = Field(default_factory=ApplicantProfile, description="Profile")
    application: ApplicationRecord = Field(default_factory=ApplicationRecord, description="Application")
    fee_schedule: List[FeeRow] = Field(default_factory=lambda: [FeeRow()], description="Fee schedule")
    messages: Dict[str, PortalMessage] = Field(
        default_factory=lambda: {"MSG-8102": PortalMessage(message_id="MSG-8102", body="Welcome Abegail Okafor.")},
        description="Messages",
    )
    next_message_seq: int = Field(default=8103, ge=1, description="Next message sequence")

DATABASE_SCHEMA = [NameAsId, ApplicantProfile, ApplicantSnapshot, ApplicationRecord, FeeRow, PortalMessage, PortalState]

AUTHORING_POLICY = {
    "seed": ["/applicant_profile", "/application/applicant_snapshot", "/messages", "/next_message_seq"],
    "advance": ["/messages", "/next_message_seq"],
    "protected": ["/applicant_profile/applicant_id", "/current_time", "/fee_schedule"],
    "collections": {
        "/messages": {"key": "message_id", "counter": "/next_message_seq", "counter_prefix": "MSG-", "counter_offset": 1},
    },
}

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    prof = after["applicant_profile"]
    snap = after["application"]["applicant_snapshot"]["name_as_id"]
    if (prof["first_name"], prof["last_name"]) != (snap["first_name"], snap["last_name"]):
        raise ValueError("Applicant names must agree across profile and application snapshot.")
    if mode == "advance":
        for key, row in before["messages"].items():
            if after["messages"].get(key) != row:
                raise ValueError("Cannot rewrite prior messages during advance.")

class CPCCandidatePortal:
    def __init__(self, config: dict):
        self.config = PortalState(**config)

    @tool
    def get_profile(self) -> dict:
        """Read the candidate profile."""
        return self.config.applicant_profile.model_dump()

TOOL_CLASS = CPCCandidatePortal
'''

SCHEDULER_SOURCE = '''from typing import Dict, Optional
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class CandidateProfile(BaseModel):
    profile_id: str = Field(..., description="Profile ID")
    email: str = Field(..., description="Email")

class Authorization(BaseModel):
    authorization_id: str = Field(..., description="Authorization ID")
    eligibility_id: str = Field(..., description="Eligibility ID")
    candidate_profile_id: str = Field(..., description="Candidate profile ID")
    status: str = Field(default="available", description="Status")

class ExamSession(BaseModel):
    session_id: str = Field(..., description="Session ID")
    status: str = Field(default="open", description="Session status")

class HoldRecord(BaseModel):
    hold_id: str = Field(..., description="Hold ID")
    authorization_id: str = Field(..., description="Authorization ID")
    session_id: str = Field(..., description="Session ID")

class Appointment(BaseModel):
    appointment_id: str = Field(..., description="Appointment ID")
    authorization_id: str = Field(..., description="Authorization ID")
    session_id: str = Field(..., description="Session ID")
    status: str = Field(default="confirmed", description="Appointment status")
    confirmed_at: str = Field(..., description="Confirmation timestamp")

class SchedulerState(BaseModel):
    current_time: str = Field(default="2026-07-20T09:00:00Z", description="Clock")
    active_authorization_id: Optional[str] = Field(default=None, description="Active authorization")
    profiles: Dict[str, CandidateProfile] = Field(
        default_factory=lambda: {"PRF-1": CandidateProfile(profile_id="PRF-1", email="cand@example.com")},
        description="Profiles",
    )
    authorizations: Dict[str, Authorization] = Field(
        default_factory=lambda: {"AUTH-1": Authorization(
            authorization_id="AUTH-1", eligibility_id="ELIG-1", candidate_profile_id="PRF-1", status="available",
        )},
        description="Authorizations",
    )
    sessions: Dict[str, ExamSession] = Field(
        default_factory=lambda: {"SES-1": ExamSession(session_id="SES-1", status="open")},
        description="Sessions",
    )
    holds: Dict[str, HoldRecord] = Field(default_factory=dict, description="Holds")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments")

DATABASE_SCHEMA = [CandidateProfile, Authorization, ExamSession, HoldRecord, Appointment, SchedulerState]

AUTHORING_POLICY = {
    "seed": ["/profiles", "/authorizations", "/sessions", "/appointments"],
    "advance": ["/authorizations/*/status", "/sessions/*/status", "/appointments/*/status"],
    "protected": ["/current_time"],
    "collections": {
        "/profiles": {"key": "profile_id"},
        "/authorizations": {"key": "authorization_id"},
        "/sessions": {"key": "session_id"},
        "/appointments": {"key": "appointment_id"},
    },
}

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    for apt_id, apt in after["appointments"].items():
        prior = before["appointments"].get(apt_id)
        if prior and prior["status"] != "cancelled" and apt["status"] == "cancelled":
            auth = after["authorizations"][apt["authorization_id"]]
            seat = after["sessions"][apt["session_id"]]
            if auth["status"] != "available" or seat["status"] == "booked":
                raise ValueError("Cancellation requires releasing authorization and updating session status.")

class AAPCCPCMeazureScheduler:
    def __init__(self, config: dict):
        self.config = SchedulerState(**config)

    def _valid_session_for(self, session: ExamSession, auth: Authorization) -> Optional[str]:
        return None if session.status == "open" and auth.status == "available" else "unavailable"

    @tool
    def begin_scheduling_session(self, eligibility_id: str, email: str) -> dict:
        """Start a scheduling session.

        Args:
            eligibility_id: Candidate eligibility identifier.
            email: Candidate email address.
        """
        for auth in self.config.authorizations.values():
            prof = self.config.profiles[auth.candidate_profile_id]
            if auth.eligibility_id == eligibility_id and prof.email == email:
                self.config.active_authorization_id = auth.authorization_id
                return {"authorization_id": auth.authorization_id}
        return {"error": "not_found"}

    @tool
    def select_session(self, session_id: str) -> dict:
        """Hold an open exam session.

        Args:
            session_id: Session identifier to hold.
        """
        auth_id = self.config.active_authorization_id
        if not auth_id or session_id not in self.config.sessions:
            return {"error": "invalid_session"}
        hold = HoldRecord(hold_id="HOLD-1", authorization_id=auth_id, session_id=session_id)
        self.config.holds[hold.hold_id] = hold
        return {"hold_id": hold.hold_id}

    @tool
    def confirm_appointment(self, hold_id: str) -> dict:
        """Confirm a held exam session.

        Args:
            hold_id: Active hold identifier.
        """
        hold = self.config.holds.pop(hold_id, None)
        if hold is None:
            return {"error": "missing_hold"}
        self.config.authorizations[hold.authorization_id].status = "used"
        self.config.sessions[hold.session_id].status = "booked"
        apt = Appointment(
            appointment_id="APT-1", authorization_id=hold.authorization_id,
            session_id=hold.session_id, status="confirmed", confirmed_at=self.config.current_time,
        )
        self.config.appointments[apt.appointment_id] = apt
        return apt.model_dump()

TOOL_CLASS = AAPCCPCMeazureScheduler
'''

ACCESS_REQUESTS_SOURCE = '''from typing import Dict, List, Optional
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Counters(BaseModel):
    audit_seq: int = Field(default=51, ge=0, description="Last issued audit sequence")
    request_seq: int = Field(default=10, ge=0, description="Last issued request sequence")
    item_seq: int = Field(default=11, ge=0, description="Last issued item sequence")
    event_seq: int = Field(default=3, ge=0, description="Last issued event sequence")
    approval_seq: int = Field(default=6, ge=0, description="Last issued approval sequence")

class AuditEntry(BaseModel):
    audit_id: str = Field(..., description="Audit entry ID")
    action: str = Field(default="seeded", description="Recorded action")

class ApprovalTask(BaseModel):
    approval_id: str = Field(..., description="Approval ID")
    approver_employee_id: str = Field(..., description="Current approver")
    escalated_from_employee_id: Optional[str] = Field(default=None, description="Original approver")
    escalation_level: int = Field(default=0, ge=0, description="Escalation level")
    due_at: str = Field(..., description="Escalation deadline")
    status: str = Field(default="PENDING", description="Task status")

class AccessRequestsState(BaseModel):
    current_time: str = Field(default="2026-08-20T09:00:00Z", description="Clock")
    counters: Counters = Field(default_factory=Counters, description="Counters")
    audit_entries: Dict[str, AuditEntry] = Field(
        default_factory=lambda: {
            "aud-00000000-0000-4000-8000-000000000033": AuditEntry(
                audit_id="aud-00000000-0000-4000-8000-000000000033",
            ),
        },
        description="Audit entries",
    )
    approval_tasks: Dict[str, ApprovalTask] = Field(
        default_factory=lambda: {
            "apr-00000000-0000-4000-8000-000000000006": ApprovalTask(
                approval_id="apr-00000000-0000-4000-8000-000000000006",
                approver_employee_id="701990",
                due_at="2026-08-24T00:00:00Z",
            ),
        },
        description="Approval tasks",
    )

DATABASE_SCHEMA = [Counters, AuditEntry, ApprovalTask, AccessRequestsState]

AUTHORING_POLICY = {
    "seed": ["/audit_entries", "/approval_tasks", "/counters"],
    "advance": ["/audit_entries", "/approval_tasks", "/counters"],
    "protected": ["/current_time"],
    "collections": {
        "/audit_entries": {
            "key": "audit_id", "counter": "/counters/audit_seq",
            "counter_base": 16, "counter_offset": 0,
            "counter_pattern": r"^aud-00000000-0000-4000-8000-([0-9a-fA-F]{12})$",
        },
        "/approval_tasks": {
            "key": "approval_id", "counter": "/counters/approval_seq",
            "counter_base": 16, "counter_offset": 0,
            "counter_pattern": r"^apr-00000000-0000-4000-8000-([0-9a-fA-F]{12})$",
        },
    },
}

class AccessRequests:
    def __init__(self, config: dict):
        self.config = AccessRequestsState(**config)

    def _reconcile_clock(self) -> None:
        for task in self.config.approval_tasks.values():
            if task.status == "PENDING" and task.escalation_level == 0 and self.config.current_time >= task.due_at:
                task.escalated_from_employee_id = task.approver_employee_id
                task.approver_employee_id = "701993"
                task.escalation_level = 1
                self.config.counters.audit_seq += 1
                aid = f"aud-00000000-0000-4000-8000-{self.config.counters.audit_seq:012x}"
                self.config.audit_entries[aid] = AuditEntry(audit_id=aid, action="escalated")

    @tool
    def list_approvals(self, approver_employee_id: str, status: Optional[List[str]] = None) -> dict:
        """List approval tasks for an approver.

        Args:
            approver_employee_id: Employee ID of the approver.
            status: Optional allowed status filter.
        """
        self._reconcile_clock()
        allowed = set(status) if status is not None else None
        rows = [
            t.model_dump() for t in self.config.approval_tasks.values()
            if t.approver_employee_id == approver_employee_id and (allowed is None or t.status in allowed)
        ]
        return {"items": rows}

def advance(state: dict, new_time: str) -> dict:
    env = AccessRequests(state)
    env.config.current_time = new_time
    env._reconcile_clock()
    return env.config.model_dump(mode="json")

TOOL_CLASS = AccessRequests
'''


@pytest.fixture(scope="module")
def test_env_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("world_author_envs")
    (folder / f"{PORTAL}.py").write_text(PORTAL_SOURCE, encoding="utf-8")
    (folder / f"{SCHEDULER}.py").write_text(SCHEDULER_SOURCE, encoding="utf-8")
    (folder / "AccessRequests.py").write_text(ACCESS_REQUESTS_SOURCE, encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def manager(test_env_dir):
    tm = ToolManager(builtin_config_path="")
    for env in (PORTAL, SCHEDULER, "Author"):
        folder = Path("src/tools/builtins") if env == "Author" else test_env_dir
        assert tm.register_server(env, str(folder / f"{env}.py"))
    yield tm
    tm.shutdown()


def edit(path, value, env=PORTAL):
    return {"env": env, "op": "replace", "path": path, "value": value}


def rebind(state):
    body = state[PORTAL]["messages"]["MSG-8102"]["body"].replace("Abegail Okafor", "Adelaida Polania")
    return [edit("/applicant_profile/first_name", "Adelaida"), edit("/applicant_profile/last_name", "Polania"),
            edit("/application/applicant_snapshot/name_as_id", {"first_name": "Adelaida", "last_name": "Polania"}),
            edit("/messages/MSG-8102/body", body)]


def test_singleton_rebind_is_atomic_and_replayable(manager):
    state = {PORTAL: manager.default_world(PORTAL)}
    author = WorldAuthor(manager, state, [PORTAL], "seed")
    with pytest.raises(ValueError, match="names must agree"):
        author.apply(rebind(state)[:2])
    assert author.state == state
    author.apply(rebind(state))
    assert author.state[PORTAL]["applicant_profile"]["first_name"] == "Adelaida"
    assert state[PORTAL]["applicant_profile"]["first_name"] == "Abegail"
    calls = [{"name": "author_apply_changes", "mode": "seed", "envs": [PORTAL],
              "arguments": {"edits": rebind(state)}}]
    assert replay_author_calls(manager, state, calls, mode="seed", envs=[PORTAL]) == author.state


@pytest.mark.parametrize("change", [
    edit("/fee_schedule/0/amount", 1), edit("/applicant_profile/applicant_id", "OTHER"),
    edit("/current_time", "2099-01-01T00:00:00Z"), edit("/applicant_profile/unknown", "x"),
    edit("/messages", {}), edit("/profiles", {}, SCHEDULER),
])
def test_rejected_batch_changes_neither_state_nor_counters(manager, change):
    state = {env: manager.default_world(env) for env in (PORTAL, SCHEDULER)}
    author = WorldAuthor(manager, state, [PORTAL], "seed")
    with pytest.raises((ValueError, KeyError)):
        author.apply(rebind(state) + [change])
    assert author.state == state


def test_inspection_is_pure_paginated_and_allows_readable_siblings(manager):
    state = {env: manager.default_world(env) for env in (PORTAL, SCHEDULER)}
    author = WorldAuthor(manager, state, [PORTAL], "seed")
    value = author.inspect(PORTAL, "/messages/MSG-8102")
    value["value"]["read"] = True
    assert author.state == state
    assert author.inspect(SCHEDULER, "/profiles")["total"] > 0
    page = author.inspect(PORTAL, "", limit=1)
    assert len(page["value"]) == 1 and page["next_offset"] == 1
    with pytest.raises(KeyError):
        author.inspect("Unbound")


def test_advance_preserves_identity_and_previous_correspondence(manager):
    state = {PORTAL: manager.default_world(PORTAL)}
    author = WorldAuthor(manager, state, [PORTAL], "advance")
    with pytest.raises(ValueError):
        author.apply(rebind(state))
    with pytest.raises(ValueError, match="prior messages"):
        author.apply([edit("/messages/MSG-8102/body", "Rewritten history")])
    row = deepcopy(state[PORTAL]["messages"]["MSG-8102"])
    row.update(message_id="MSG-9000", body="An informational clarification.")
    edits = [{"env": PORTAL, "op": "upsert", "path": "/messages", "key": "MSG-9000", "value": row}]
    author.apply(edits)
    assert author.state[PORTAL]["next_message_seq"] == 9001
    record = {"name": "author_apply_changes", "mode": "advance", "envs": [PORTAL],
              "arguments": {"edits": edits}}
    result = replay_author_calls(manager, state, [record], mode="advance", envs=[PORTAL])
    assert result == author.state
    with pytest.raises(ValueError):
        replay_author_calls(manager, state, [record], mode="advance", envs=[SCHEDULER])


def test_missing_policy_is_read_only_not_guessed_from_tables(manager):
    author = WorldAuthor(manager, {"Author": manager.default_world("Author")}, ["Author"], "seed")
    with pytest.raises(ValueError, match="not writable"):
        author.apply([edit("/unused", "x", "Author")])


def test_authoring_compatibility_preflight_checks_real_consumer(manager):
    result = validate_authoring_compatibility(manager, SCHEDULER)
    assert result == {"environment": SCHEDULER, "status": "compatible"}


def _counter_manager(mutate):
    policy = {
        "seed": ["/referrals"],
        "advance": [],
        "protected": [],
        "collections": {
            "/referrals": {"key": "referral_id", "counter": "/counters/referral", "counter_prefix": "REF-"},
        },
    }

    class FakeManager:
        def default_world(self, _env):
            state = {
                "current_time": "2026-07-20T09:00:00Z",
                "counters": {"referral": 1},
                "referrals": {"REF-1": {"referral_id": "REF-1"}},
            }
            mutate(state)
            return state

        def canonicalize_config(self, _env, state):
            return state

        def authoring_policy(self, _env):
            return policy

        def validate_authoring(self, *_args):
            return None

        def advance_state(self, _env, state, _time):
            return state

        def validate_state(self, *_args):
            return None

    return FakeManager()


def test_authoring_compatibility_counts_missing_counter_key_as_zero():
    manager = _counter_manager(lambda state: state["counters"].pop("referral"))
    assert validate_authoring_compatibility(manager, "CommunityMediationPortal")["status"] == "compatible"


def test_authoring_compatibility_rejects_counter_without_parent():
    manager = _counter_manager(lambda state: state.pop("counters"))
    with pytest.raises(ValueError, match="counter /counters/referral has no parent"):
        validate_authoring_compatibility(manager, "CommunityMediationPortal")


def test_authoring_compatibility_rejects_missing_static_writable_path():
    class FakeManager:
        def default_world(self, _env):
            return {"records": {}}

        def canonicalize_config(self, _env, state):
            return state

        def authoring_policy(self, _env):
            return {
                "seed": ["/missing"],
                "advance": ["/records/*/status"],
                "protected": [],
                "collections": {},
            }

        def validate_authoring(self, *_args):
            return None

    with pytest.raises(ValueError, match="policy seed prefix /missing"):
        validate_authoring_compatibility(FakeManager(), "Example")


def test_broad_object_policy_stays_valid_without_claiming_keyed_upsert():
    state = {"current_time": "2026-07-20T14:00:00Z", "profile": {"id": "P1", "name": "Before"}, "faults": {}}
    policy = {"seed": ["/profile"], "advance": ["/faults", "/profile"],
              "protected": ["/profile/id"], "collections": {}}
    manager = SimpleNamespace(default_world=lambda _env: deepcopy(state),
        authoring_policy=lambda _env: deepcopy(policy),
        canonicalize_config=lambda _env, value: deepcopy(value),
        advance_state=lambda _env, value, clock: {**value, "current_time": clock},
        validate_state=lambda *_args: None, validate_authoring=lambda *_args: None)
    result = validate_authoring_compatibility(manager, "Example")
    assert result["status"] == "compatible"
    author = WorldAuthor(manager, {"Example": state}, ["Example"], "advance")
    help_info = author.inspect("Example")["authoring"]
    assert help_info["keyed_collections"] == {}
    help_info["writable_prefixes"].clear()
    author.apply([edit("/profile/name", "After", "Example")])
    assert author.state["Example"]["profile"] == {"id": "P1", "name": "After"}
    before = deepcopy(author.state)
    with pytest.raises(ValueError, match="exact collections entry"):
        author.apply([{"env": "Example", "op": "upsert", "path": "/faults", "key": "F1",
                       "value": {"fault_id": "F1"}}])
    with pytest.raises(ValueError, match="Protected"):
        author.apply([edit("/profile", {"id": "P2", "name": "After"}, "Example")])
    assert author.state == before


def test_authoring_preflight_uses_same_type_strict_roundtrip_as_commit():
    manager = SimpleNamespace(
        default_world=lambda env: {"flag": 0},
        canonicalize_config=lambda env, state: {"flag": False},
    )
    with pytest.raises(ValueError, match="does not round-trip strictly"):
        validate_authoring_compatibility(manager, "Example")


def test_seed_checkpoint_load_retains_exact_provenance(manager):
    state = {PORTAL: manager.default_world(PORTAL)}
    time = state[PORTAL]["current_time"]
    receipt = {"changed_paths": {PORTAL: ["/messages/MSG-8102"]}}
    scenario = Scenario(state=state, seed_receipt=receipt, start_time=time,
                        phases=[Phase(id="apply", envs=[PORTAL], event=Event("Opening", time))])
    restored = load_scenario(asdict(scenario))
    assert restored.seed_receipt == receipt


def test_legacy_seed_checkpoint_is_rejected_explicitly():
    with pytest.raises(ValueError, match="must contain"):
        load_scenario({
            "state": {},
            "seed_baseline": {},
            "seed_calls": [],
        })


def test_row_based_seed_and_default_domain_invariants(manager):
    state = {SCHEDULER: manager.default_world(SCHEDULER)}
    author = WorldAuthor(manager, state, [SCHEDULER], "seed")
    author.validate()
    row = deepcopy(next(iter(state[SCHEDULER]["sessions"].values())))
    row["session_id"] = "AUTHORED-SEAT"
    author.apply([{"env": SCHEDULER, "op": "upsert", "path": "/sessions", "key": row["session_id"], "value": row}])
    assert row == author.state[SCHEDULER]["sessions"]["AUTHORED-SEAT"]


def test_external_cancellation_requires_complete_effect_bundle(manager):
    cls = manager._servers[SCHEDULER]["tool_class"]
    world = cls(manager.default_world(SCHEDULER))
    auth = next(iter(world.config.authorizations.values()))
    profile = world.config.profiles[auth.candidate_profile_id]
    assert "error" not in world.begin_scheduling_session(auth.eligibility_id, profile.email)
    seat = next(s for s in world.config.sessions.values() if s.status == "open" and world._valid_session_for(s, auth) is None)
    held = world.select_session(seat.session_id)
    assert "hold_id" in held
    assert "error" not in world.confirm_appointment(held["hold_id"])
    before = {SCHEDULER: world.config.model_dump(mode="json")}
    apt = next(iter(world.config.appointments.values()))
    author = WorldAuthor(manager, before, [SCHEDULER], "advance")
    cancel = edit(f"/appointments/{apt.appointment_id}/status", "cancelled", SCHEDULER)
    with pytest.raises(ValueError, match="Cancellation"):
        author.apply([cancel])
    assert author.state == before
    author.apply([cancel, edit(f"/authorizations/{auth.authorization_id}/status", "available", SCHEDULER),
                  edit(f"/sessions/{seat.session_id}/status", "unavailable", SCHEDULER)])
    assert author.state[SCHEDULER]["sessions"][seat.session_id]["status"] == "unavailable"
    assert author.state[SCHEDULER]["appointments"][apt.appointment_id]["confirmed_at"] == apt.confirmed_at


def test_protected_nested_field_cannot_be_bypassed_by_replacing_parent():
    tm = SimpleNamespace(authoring_policy=lambda env: {"seed": ["/profile"], "protected": ["/profile/id"]},
                         canonicalize_config=lambda env, state: state, validate_authoring=lambda *args: None)
    author = WorldAuthor(tm, {"App": {"profile": {"id": "1", "name": "A"}}}, ["App"], "seed")
    with pytest.raises(ValueError, match="Protected"):
        author.apply([edit("/profile", None, "App")])


def test_protected_fields_can_initialize_but_not_modify_new_collection_row():
    policy = {
        "seed": ["/records"],
        "advance": [],
        "protected": ["/records/*/id", "/records/*/email"],
        "collections": {"/records": {"key": "id"}},
    }
    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=lambda env, state: state,
        validate_authoring=lambda *args: None,
    )
    author = WorldAuthor(tm, {"App": {"records": {}}}, ["App"], "seed")
    author.apply([{
        "env": "App",
        "op": "upsert",
        "path": "/records",
        "key": "1",
        "value": {"id": "1", "email": "first@example.com", "name": "First"},
    }])
    assert author.state["App"]["records"]["1"]["email"] == "first@example.com"

    changed = deepcopy(author.state["App"]["records"]["1"])
    changed["email"] = "changed@example.com"
    with pytest.raises(ValueError, match="Protected change"):
        author.apply([{
            "env": "App",
            "op": "upsert",
            "path": "/records",
            "key": "1",
            "value": changed,
        }])


@pytest.mark.parametrize("path,value", [
    ("/records/0", {"id": "2", "email": "changed@example.com"}),
    ("/records/0/id", "2"),
])
def test_new_row_exception_cannot_reidentify_existing_list_row(path, value):
    policy = {
        "seed": ["/records"],
        "protected": ["/records/*/id", "/records/*/email"],
        "collections": {"/records": {"key": "id"}},
    }
    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=lambda env, state: state,
        validate_authoring=lambda *args: None,
    )
    baseline = {"App": {"records": [{"id": "1", "email": "first@example.com"}]}}
    author = WorldAuthor(tm, baseline, ["App"], "seed")
    with pytest.raises(ValueError, match="Protected change"):
        author.apply([edit(path, value, "App")])
    assert author.state == baseline
    # A genuinely appended row may still initialize its immutable fields.
    author.apply([{
        "env": "App", "op": "upsert", "path": "/records", "key": "2",
        "value": {"id": "2", "email": "second@example.com"},
    }])
    assert len(author.state["App"]["records"]) == 2


def test_protected_collection_rejects_new_row():
    policy = {
        "seed": ["/records"],
        "advance": [],
        "protected": ["/records"],
        "collections": {"/records": {"key": "id"}},
    }
    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=lambda env, state: state,
        validate_authoring=lambda *args: None,
    )
    author = WorldAuthor(tm, {"App": {"records": {}}}, ["App"], "seed")
    with pytest.raises(ValueError, match="Protected change"):
        author.apply([{
            "env": "App",
            "op": "upsert",
            "path": "/records",
            "key": "1",
            "value": {"id": "1"},
        }])


def test_commit_rejects_canonicalization_that_fills_authored_defaults():
    policy = {
        "seed": ["/records"],
        "advance": [],
        "protected": [],
        "collections": {"/records": {"key": "id"}},
    }

    def canonicalize(_env, state):
        state = deepcopy(state)
        for row in state["records"].values():
            row.setdefault("status", "pending")
        return state

    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=canonicalize,
        validate_authoring=lambda *args: None,
    )
    baseline = {"App": {"records": {}}}
    author = WorldAuthor(tm, baseline, ["App"], "seed")

    with pytest.raises(ValueError, match="canonicalization would change"):
        author.apply([{"env": "App", "op": "upsert", "path": "/records", "key": "REC-1", "value": {"id": "REC-1"}}])
    assert author.state == baseline


def test_commit_rejects_type_coercion_even_when_python_values_compare_equal():
    policy = {
        "seed": ["/flag"],
        "advance": [],
        "protected": [],
        "collections": {},
    }
    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=lambda env, state: {**deepcopy(state), "flag": bool(state["flag"])},
        validate_authoring=lambda *args: None,
    )
    baseline = {"App": {"flag": False}}
    author = WorldAuthor(tm, baseline, ["App"], "seed")

    with pytest.raises(ValueError, match=r"canonicalization would change.*\/flag"):
        author.apply([{"env": "App", "op": "replace", "path": "/flag", "value": 0}])
    assert author.state == baseline


@pytest.mark.parametrize("before,after", [(0, False), (1, True), (1, 1.0)])
@pytest.mark.parametrize("protected", [False, True])
def test_type_only_deltas_obey_permissions_and_appear_in_receipts(before, after, protected):
    policy = {
        "seed": ["/records"], "advance": [],
        "protected": ["/records/*/flag"] if protected else [],
        "collections": {"/records": {"key": "id"}},
    }
    tm = SimpleNamespace(
        authoring_policy=lambda env: policy,
        canonicalize_config=lambda env, state: deepcopy(state),
        validate_authoring=lambda *args: None,
    )
    baseline = {"App": {"records": {"r": {"id": "r", "flag": before}}}}
    author = WorldAuthor(tm, baseline, ["App"], "seed")
    edits = [{"env": "App", "op": "upsert", "path": "/records", "key": "r", "value": {"id": "r", "flag": after}}]
    if protected:
        with pytest.raises(ValueError, match="Protected change"):
            author.apply(edits)
        assert type(author.state["App"]["records"]["r"]["flag"]) is type(before)
    else:
        receipt = author.apply(edits)
        assert receipt["changed_paths"] == {"App": ["/records/r"]}
        assert type(author.state["App"]["records"]["r"]["flag"]) is type(after)


def test_hex_last_issued_counter_is_reconciled_without_collision(test_env_dir):
    tm = ToolManager(builtin_config_path="")
    assert tm.register_server("AccessRequests", str(test_env_dir / "AccessRequests.py"))
    baseline = tm.default_world("AccessRequests")
    author = WorldAuthor(tm, {"AccessRequests": baseline}, ["AccessRequests"], "seed")
    row = deepcopy(baseline["audit_entries"][
        "aud-00000000-0000-4000-8000-000000000033"
    ])
    row["audit_id"] = "aud-00000000-0000-4000-8000-000000000034"

    author.apply([{
        "env": "AccessRequests",
        "op": "upsert",
        "path": "/audit_entries",
        "key": row["audit_id"],
        "value": row,
    }])

    assert author.state["AccessRequests"]["counters"]["audit_seq"] == 52
    assert author.state["AccessRequests"]["counters"]["request_seq"] == 10
    assert author.state["AccessRequests"]["counters"]["item_seq"] == 11
    assert author.state["AccessRequests"]["counters"]["event_seq"] == 3
    tm.shutdown()


def test_random_uuid_rows_do_not_inflate_deterministic_counters(test_env_dir):
    tm = ToolManager(builtin_config_path="")
    assert tm.register_server("AccessRequests", str(test_env_dir / "AccessRequests.py"))
    baseline = tm.default_world("AccessRequests")
    author = WorldAuthor(tm, {"AccessRequests": baseline}, ["AccessRequests"], "seed")
    row = deepcopy(next(iter(baseline["audit_entries"].values())))
    row["audit_id"] = "aud-1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"

    author.apply([{
        "env": "AccessRequests",
        "op": "upsert",
        "path": "/audit_entries",
        "key": row["audit_id"],
        "value": row,
    }])

    assert author.state["AccessRequests"]["counters"]["audit_seq"] == 51
    tm.shutdown()


def test_access_requests_clock_boundary_applies_lazy_escalations_once(test_env_dir):
    tm = ToolManager(builtin_config_path="")
    assert tm.register_server("AccessRequests", str(test_env_dir / "AccessRequests.py"))
    baseline = tm.default_world("AccessRequests")

    advanced = tm.advance_state(
        "AccessRequests",
        baseline,
        "2026-08-25T12:00:00Z",
    )

    task = advanced["approval_tasks"]["apr-00000000-0000-4000-8000-000000000006"]
    assert task["approver_employee_id"] == "701993"
    assert task["escalated_from_employee_id"] == "701990"
    assert task["escalation_level"] == 1
    assert advanced["counters"]["audit_seq"] == baseline["counters"]["audit_seq"] + 1

    client = "AccessRequests-clock-normalized"
    tm.get_or_create_client(client, advanced)
    tm.call_tool(
        client,
        "accessrequests_list_approvals",
        {"approver_employee_id": "701993", "status": ["PENDING"]},
    )
    assert tm.close_client(client) == advanced
    tm.shutdown()


def test_replay_rejects_malformed_authoring_records(manager):
    state = {PORTAL: manager.default_world(PORTAL)}
    with pytest.raises(ValueError, match="Invalid authoring record"):
        replay_author_calls(manager, state, [{"name": "author_apply_changes"}], mode="advance", envs=[PORTAL])


def world_generator(manager, script, verdict):
    gen = object.__new__(QueryGen)
    gen.config = SimpleNamespace(max_sdk_turns=3)
    gen.tool_manager = manager
    gen.template = SimpleNamespace(build_system=lambda prompt, tools: prompt)
    gen.context_manager = SimpleNamespace(get_session=lambda **kw: object())
    gen.logger = SimpleNamespace(reset_run=lambda *a: None, flush_run=lambda *a: None)
    gen.results = []

    async def run(*args, **kwargs):
        return SimpleNamespace(final_output="")

    async def log(**kwargs):
        return {**verdict, "reasoning_content": ""}

    def handle(trajectory, output, reasoning, call):
        step = script.pop(0)
        if step is None:
            return None, "assistant_final"
        gen.results.extend(call(SimpleNamespace(name=n, arguments=a)) for n, a in step)
        return "tool results", None

    gen._run_agent, gen.log, gen._handle_agent_output = run, log, handle
    return gen


def test_changed_path_summary_collapses_collection_leaves_to_record_roots():
    before = {
        "records": {"one": {"id": "one", "status": "pending", "value": 1}},
        "mode": "old",
    }
    after = {
        "records": {
            "one": {"id": "one", "status": "done", "value": 2},
            "a/b~c": {"id": "a/b~c", "status": "new", "value": 3},
        },
        "mode": "new",
    }

    assert changed_record_paths(
        before,
        after,
        {"collections": {"/records": {"key": "id"}}},
    ) == ["/mode", "/records/a~1b~0c", "/records/one"]


@pytest.mark.asyncio
async def test_noop_advance_needs_only_deterministic_validation(manager):
    from src.gen.query_gen.prompts import WORLD_AGENT_PROMPT

    state = {PORTAL: manager.default_world(PORTAL)}
    original = deepcopy(state)
    gen = world_generator(manager, [None], {"summary": "No changes required: existing facts verified"})
    kwargs = dict(id="noop", sub_id="world", context=SimpleNamespace(),
                  system_prompt=WORLD_AGENT_PROMPT, prompt="Opening already exists",
                  state=state, envs=[PORTAL], max_steps=1)
    _, authored, calls = await gen._advance_world(SimpleNamespace(name="WorldAgent"), **kwargs)
    assert authored == original and calls == []
    assert state == original


@pytest.mark.asyncio
async def test_blocked_advance_is_not_silently_promoted_to_noop_success(manager):
    from src.gen.query_gen.prompts import WORLD_AGENT_PROMPT

    state = {PORTAL: manager.default_world(PORTAL)}
    gen = world_generator(manager, [None], {"blocked": "None — no changes needed"})
    with pytest.raises(WorldBlocked):
        await gen._advance_world(
            SimpleNamespace(name="AdvanceAgent"), id="noop", sub_id="world",
            context=SimpleNamespace(), system_prompt=WORLD_AGENT_PROMPT,
            prompt="Opening",
            state=state, envs=[PORTAL], max_steps=1,
        )


def test_policy_glob_inside_a_segment_names_the_whole_segment_rule():
    class FakeManager:
        def default_world(self, _env):
            return {"a_seq": 0, "b_seq": 0}

        def authoring_policy(self, _env):
            return {"seed": [], "advance": ["/*_seq"], "protected": [], "collections": {}}

    with pytest.raises(ValueError, match="one whole path segment"):
        WorldAuthor(FakeManager(), {"Env": FakeManager().default_world("Env")}, ["Env"], "advance")


def test_dangling_references_flag_missing_rows_of_a_known_id_pattern():
    from src.tools.world_author import dangling_references
    policy = {"collections": {"/units": {"key": "unit_id", "counter": "/unit_seq"}, "/leases": {"key": "lease_id"}}}
    state = {"unit_seq": 2,
             "units": {"Unit-1": {"unit_id": "Unit-1"}, "Unit-2": {"unit_id": "Unit-2"}},
             "leases": {"Lease-1": {"lease_id": "Lease-1", "unit_id": "Unit-12", "tenant_id": "T-9",
                                     "note_ref": "Unit-12"}}}
    # Only the id-named field is a reference; a tenant id has no collection to check against
    assert dangling_references(state, policy) == ["/leases/Lease-1/unit_id = 'Unit-12' has no row in /units"]
    state["leases"]["Lease-1"]["unit_id"] = "Unit-2"
    assert dangling_references(state, policy) == []


@pytest.mark.parametrize("invalid", ["counter", "domain_link"])
def test_rejected_authoring_preserves_state_and_domain_error_chain(invalid):
    state = {"message_seq": 0, "messages": {}, "parents": {"known": {"name": "Parent"}}}
    failure = ValueError("Unknown message parent")

    def validate(_env, _before, after, _mode):
        if any(row["parent"] not in after["parents"] for row in after["messages"].values()):
            raise failure

    manager = SimpleNamespace(authoring_policy=lambda _env: {
        "seed": ["/messages", "/message_seq"], "protected": [],
        "collections": {"/messages": {"key": "id", "counter": "/message_seq", "counter_prefix": "M-"}},
    }, canonicalize_config=lambda _env, value: deepcopy(value), validate_authoring=validate)
    author = WorldAuthor(manager, {"Desk": state}, ["Desk"], "seed")
    edits = ([{"env": "Desk", "op": "replace", "path": "/message_seq", "value": 999}]
             if invalid == "counter" else [{"env": "Desk", "op": "upsert", "path": "/messages",
                 "key": "M-1", "value": {"id": "M-1", "parent": "missing"}}])
    with pytest.raises(ValueError, match="Protected change" if invalid == "counter" else "invariant check failed") as caught:
        author.apply(edits)
    if invalid == "domain_link":
        assert caught.value.__cause__ is failure
    assert author.state == {"Desk": state}
