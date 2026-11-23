"""RequisitionDesk — HiringOffice agency recruiter's requisition-of-record desk."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

REQUISITION_STATUS = [
    {"code": "draft", "label": "Draft"},
    {"code": "open", "label": "Open"},
    {"code": "on_hold", "label": "On hold"},
    {"code": "closed", "label": "Closed"},
    {"code": "filled_pending_start", "label": "Filled pending start"},
    {"code": "filled", "label": "Filled"},
    {"code": "discarded", "label": "Discarded"},
]

CLOSE_REASON = [
    {"code": "application_window_closed", "label": "Application window closed"},
    {"code": "employer_withdrew", "label": "Employer withdrew"},
    {"code": "filled_elsewhere", "label": "Filled elsewhere"},
    {"code": "duplicate", "label": "Duplicate requisition"},
    {"code": "cancelled_by_agency", "label": "Cancelled by agency"},
]

FILL_WITHDRAWAL_REASON = [
    {"code": "offer_withdrawn_by_employer", "label": "Offer withdrawn by employer"},
    {"code": "candidate_withdrew_acceptance", "label": "Candidate withdrew acceptance"},
    {"code": "terms_no_longer_match", "label": "Terms no longer match candidate availability"},
    {"code": "recorded_in_error", "label": "Recorded in error"},
]

PAY_UNIT = [
    {"code": "HOUR", "label": "Per hour"},
    {"code": "YEAR", "label": "Per year"},
]

EMPLOYMENT_TYPE = [
    {"code": "FULL_TIME", "label": "Full time"},
    {"code": "PART_TIME", "label": "Part time"},
    {"code": "CONTRACTOR", "label": "Contractor"},
    {"code": "TEMPORARY", "label": "Temporary"},
    {"code": "INTERN", "label": "Intern"},
    {"code": "VOLUNTEER", "label": "Volunteer"},
    {"code": "PER_DIEM", "label": "Per diem"},
    {"code": "OTHER", "label": "Other"},
]

REQUIREMENT_TYPE = [
    {"code": "certification", "label": "Certification"},
    {"code": "minimum_experience", "label": "Minimum experience"},
    {"code": "education", "label": "Education"},
    {"code": "language", "label": "Language"},
    {"code": "physical", "label": "Physical"},
]

REQUIREMENT_STAGE = [
    {"code": "at_application", "label": "At application"},
    {"code": "pre_start", "label": "Before start"},
]

CERTIFICATION_CODE = [
    {"code": "FOOD_HANDLER", "label": "Food-handler card"},
]

CONTACT_ROLE = [
    {"code": "account_owner", "label": "Account owner"},
    {"code": "hiring_manager", "label": "Hiring manager / panel"},
    {"code": "hr_onboarding", "label": "HR / onboarding"},
    {"code": "hiring_communications", "label": "Hiring communications"},
]

STATUS_CODES = [c["code"] for c in REQUISITION_STATUS]
CLOSE_REASON_CODES = [c["code"] for c in CLOSE_REASON]
WITHDRAWAL_REASON_CODES = [c["code"] for c in FILL_WITHDRAWAL_REASON]
PAY_UNIT_CODES = [c["code"] for c in PAY_UNIT]
EMPLOYMENT_TYPE_CODES = [c["code"] for c in EMPLOYMENT_TYPE]
REQUIREMENT_TYPE_CODES = [c["code"] for c in REQUIREMENT_TYPE]
REQUIREMENT_STAGE_CODES = [c["code"] for c in REQUIREMENT_STAGE]
CERTIFICATION_CODES = [c["code"] for c in CERTIFICATION_CODE]
CONTACT_ROLE_CODES = [c["code"] for c in CONTACT_ROLE]

EVENT_TYPES = [
    "drafted",
    "version_created",
    "opened",
    "resumed",
    "held",
    "closed",
    "released",
    "fill_recorded",
    "fill_withdrawn",
    "reopened",
    "start_confirmed",
    "draft_discarded",
    "contact_saved",
]

BOISE_TZ = timezone(timedelta(hours=-6))  # America/Boise, MDT on 2026-07-20
LOCAL_TZ_NAME = "America/Boise"

# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Location(BaseModel):
    city: str
    region: str
    country: str
    street_address: Optional[str] = None


class Shift(BaseModel):
    start_local: str
    end_local: str
    days: str
    timezone: str = LOCAL_TZ_NAME
    overnight: bool = False


class PayRange(BaseModel):
    currency: str = "USD"
    unit: Literal["HOUR", "YEAR"]
    min: float
    max: float


class Requirement(BaseModel):
    type: Literal[
        "certification",
        "minimum_experience",
        "education",
        "language",
        "physical",
    ]
    code: Optional[str] = None
    label: str
    stage: Literal["at_application", "pre_start"]
    minimum_months: Optional[int] = None


class PublicRequirement(BaseModel):
    type: str
    label: str
    stage: str
    minimum_months: Optional[int] = None


class PublicTerms(BaseModel):
    requisition_reference: str
    version: int
    employer_name: str
    job_title: str
    work_location: Location
    shift: Shift
    pay_range: PayRange
    requirements: List[PublicRequirement]
    employment_type: str
    application_close_date: str
    target_start_date: str
    date_posted: str
    announcement_reference: str


class EmployerAccount(BaseModel):
    employer_reference: str
    name: str
    sector: str
    location: Location
    account_status: Literal["active", "inactive"]
    primary_contact_reference: Optional[str] = None


class EmployerContact(BaseModel):
    contact_reference: str
    employer_reference: str
    role: Literal["account_owner", "hiring_manager", "hr_onboarding", "hiring_communications"]
    name: str
    email: str
    phone: str
    active: bool = True
    superseded_by: Optional[str] = None
    superseded_at: Optional[str] = None


class RequisitionVersion(BaseModel):
    version: int
    created_at: str
    change_reason: str
    supersedes_version: Optional[int] = None
    job_title: str
    work_location: Location
    shift: Shift
    pay_range: PayRange
    requirements: List[Requirement]
    application_close_date: str
    target_start_date: str
    openings_count: int = 1
    employment_type: str
    internal_notes: Optional[str] = None


class AnnouncementCheck(BaseModel):
    matched: bool
    mismatched_fields: List[str] = Field(default_factory=list)


class BoardRelease(BaseModel):
    release_reference: str
    requisition_reference: str
    released_version: int
    released_at: str
    announcement_reference: str
    announcement_checked_version: int
    announcement_checked_at: str
    announcement_check: AnnouncementCheck
    status: Literal["current", "superseded"] = "current"
    superseded_by: Optional[str] = None
    public_terms: PublicTerms


class FillNotice(BaseModel):
    fill_reference: str
    requisition_reference: str
    requisition_version_used: int
    offer_reference: str
    placement_reference: str
    candidate_reference: str
    application_reference: str
    start_date: str
    pay_rate: float
    pay_unit: Literal["HOUR", "YEAR"]
    currency: str = "USD"
    shift: Shift
    recorded_at: str
    status: Literal["recorded", "withdrawn"] = "recorded"
    employee_reference: Optional[str] = None
    confirmed_on: Optional[str] = None
    withdrawn_on: Optional[str] = None
    withdrawal_reference: Optional[str] = None


class FillWithdrawal(BaseModel):
    withdrawal_reference: str
    fill_reference: str
    placement_reference: str
    offer_reference: str
    reason: str
    withdrawn_on: str
    received_at: str
    notice_reference: str
    reopened_requisition_to: str = "open"
    close_date_extended_to: Optional[str] = None


class RequisitionEvent(BaseModel):
    event_reference: str
    requisition_reference: str
    version: Optional[int] = None
    event_type: str
    at: str
    local_time: str
    reason: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    peer_reference: Optional[str] = None


class Requisition(BaseModel):
    requisition_reference: str
    employer_reference: str
    current_version: int
    status: Literal[
        "draft",
        "open",
        "on_hold",
        "closed",
        "filled_pending_start",
        "filled",
        "discarded",
    ]
    status_changed_at: str
    opened_on: Optional[str] = None
    held_from: Optional[str] = None
    created_at: str
    updated_at: str
    latest_release_reference: Optional[str] = None
    latest_fill_reference: Optional[str] = None


class HiringOfficeState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    employers: Dict[str, EmployerAccount] = Field(default_factory=dict)
    employer_contacts: Dict[str, EmployerContact] = Field(default_factory=dict)
    requisitions: Dict[str, Requisition] = Field(default_factory=dict)
    requisition_versions: Dict[str, RequisitionVersion] = Field(default_factory=dict)
    board_releases: Dict[str, BoardRelease] = Field(default_factory=dict)
    fill_notices: Dict[str, FillNotice] = Field(default_factory=dict)
    fill_withdrawals: Dict[str, FillWithdrawal] = Field(default_factory=dict)
    requisition_events: Dict[str, RequisitionEvent] = Field(default_factory=dict)
    requisition_seq: int = 0
    contact_seq: int = 0
    release_seq: int = 0
    fill_seq: int = 0
    withdrawal_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    Location,
    Shift,
    PayRange,
    Requirement,
    PublicRequirement,
    PublicTerms,
    EmployerAccount,
    EmployerContact,
    RequisitionVersion,
    AnnouncementCheck,
    BoardRelease,
    FillNotice,
    FillWithdrawal,
    RequisitionEvent,
    Requisition,
    HiringOfficeState,
]


AUTHORING_POLICY = {
    "seed": [
        "/employers",
        "/employer_contacts",
        "/requisitions",
        "/requisition_versions",
        "/board_releases",
        "/fill_notices",
        "/fill_withdrawals",
        "/requisition_events",
    ],
    "advance": [],
    "protected": [
        "/requisition_seq",
        "/contact_seq",
        "/release_seq",
        "/fill_seq",
        "/withdrawal_seq",
        "/event_seq",
    ],
    "collections": {
        "/employers": {"key": "employer_reference"},
        "/employer_contacts": {"key": "contact_reference", "counter": "/contact_seq"},
        "/requisitions": {"key": "requisition_reference", "counter": "/requisition_seq"},
        "/board_releases": {"key": "release_reference", "counter": "/release_seq"},
        "/fill_notices": {"key": "fill_reference", "counter": "/fill_seq"},
        "/fill_withdrawals": {
            "key": "withdrawal_reference",
            "counter": "/withdrawal_seq",
        },
        "/requisition_events": {
            "key": "event_reference",
            "counter": "/event_seq",
        },
    },
}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _opening_state() -> HiringOfficeState:
    cedar = Location(city="Boise", region="ID", country="US")
    st = HiringOfficeState()
    st.employers = {
        "ER-26-0003": EmployerAccount(
            employer_reference="ER-26-0003",
            name="Cedar Bench Kitchen",
            sector="restaurant",
            location=cedar,
            account_status="active",
            primary_contact_reference="CT-26-0114",
        ),
        "ER-26-0001": EmployerAccount(
            employer_reference="ER-26-0001",
            name="Boise Event Works",
            sector="events",
            location=cedar,
            account_status="active",
            primary_contact_reference="CT-26-0101",
        ),
        "ER-26-0002": EmployerAccount(
            employer_reference="ER-26-0002",
            name="Treasure Valley Retail Group",
            sector="retail",
            location=Location(city="Meridian", region="ID", country="US"),
            account_status="inactive",
            primary_contact_reference="CT-26-0105",
        ),
    }
    st.employer_contacts = {
        "CT-26-0114": EmployerContact(
            contact_reference="CT-26-0114",
            employer_reference="ER-26-0003",
            role="account_owner",
            name="Priya Raman",
            email="priya.raman@cedarbench.example",
            phone="+1-208-555-0114",
        ),
        "CT-26-0115": EmployerContact(
            contact_reference="CT-26-0115",
            employer_reference="ER-26-0003",
            role="hiring_manager",
            name="Dana Whitfield",
            email="dana.whitfield@cedarbench.example",
            phone="+1-208-555-0115",
        ),
        "CT-26-0116": EmployerContact(
            contact_reference="CT-26-0116",
            employer_reference="ER-26-0003",
            role="hr_onboarding",
            name="Luis Ortega",
            email="luis.ortega@cedarbench.example",
            phone="+1-208-555-0116",
        ),
        "CT-26-0117": EmployerContact(
            contact_reference="CT-26-0117",
            employer_reference="ER-26-0003",
            role="hiring_communications",
            name="Tessa Boone",
            email="tessa.boone@cedarbench.example",
            phone="+1-208-555-0117",
        ),
        "CT-26-0101": EmployerContact(
            contact_reference="CT-26-0101",
            employer_reference="ER-26-0001",
            role="account_owner",
            name="Marcus Ade",
            email="marcus.ade@boiseeventworks.example",
            phone="+1-208-555-0101",
        ),
        "CT-26-0105": EmployerContact(
            contact_reference="CT-26-0105",
            employer_reference="ER-26-0002",
            role="account_owner",
            name="Gwen Holloway",
            email="gwen.holloway@tvretail.example",
            phone="+1-208-555-0105",
        ),
    }

    shift = Shift(
        start_local="15:00",
        end_local="23:00",
        days="Mon-Sun",
        timezone=LOCAL_TZ_NAME,
        overnight=False,
    )
    pay = PayRange(currency="USD", unit="HOUR", min=21.0, max=24.0)
    reqs = [
        Requirement(
            type="certification",
            code="FOOD_HANDLER",
            label="Current food-handler card",
            stage="pre_start",
        ),
        Requirement(
            type="minimum_experience",
            minimum_months=24,
            label="Two years of line-cook experience",
            stage="at_application",
        ),
    ]
    work_location = Location(
        city="Boise",
        region="ID",
        country="US",
        street_address="312 N 8th St",
    )

    st.requisition_versions = {
        "REQ-26-0142#1": RequisitionVersion(
            version=1,
            created_at="2026-07-20T13:30:00+00:00",
            change_reason="initial draft",
            supersedes_version=None,
            job_title="Evening Line Cook",
            work_location=work_location,
            shift=shift,
            pay_range=pay,
            requirements=reqs,
            application_close_date="2026-08-03",
            target_start_date="2026-08-17",
            openings_count=1,
            employment_type="PART_TIME",
            internal_notes="Evening crew only; panel insists on weekend availability.",
        )
    }

    public_terms = PublicTerms(
        requisition_reference="REQ-26-0142",
        version=1,
        employer_name="Cedar Bench Kitchen",
        job_title="Evening Line Cook",
        work_location=Location(city="Boise", region="ID", country="US"),
        shift=shift,
        pay_range=pay,
        requirements=[
            PublicRequirement(
                type="certification",
                label="Current food-handler card",
                stage="pre_start",
            ),
            PublicRequirement(
                type="minimum_experience",
                minimum_months=24,
                label="Two years of line-cook experience",
                stage="at_application",
            ),
        ],
        employment_type="PART_TIME",
        application_close_date="2026-08-03",
        target_start_date="2026-08-17",
        date_posted="2026-07-20",
        announcement_reference="ANN-26-0088",
    )

    st.board_releases = {
        "REL-26-0041": BoardRelease(
            release_reference="REL-26-0041",
            requisition_reference="REQ-26-0142",
            released_version=1,
            released_at="2026-07-20T13:55:00+00:00",
            announcement_reference="ANN-26-0088",
            announcement_checked_version=1,
            announcement_checked_at="2026-07-20T13:54:00+00:00",
            announcement_check=AnnouncementCheck(matched=True, mismatched_fields=[]),
            status="current",
            superseded_by=None,
            public_terms=public_terms,
        )
    }

    st.requisitions = {
        "REQ-26-0142": Requisition(
            requisition_reference="REQ-26-0142",
            employer_reference="ER-26-0003",
            current_version=1,
            status="open",
            status_changed_at="2026-07-20T13:40:00+00:00",
            opened_on="2026-07-20",
            held_from=None,
            created_at="2026-07-20T13:30:00+00:00",
            updated_at="2026-07-20T13:55:00+00:00",
            latest_release_reference="REL-26-0041",
            latest_fill_reference=None,
        )
    }

    st.requisition_events = {
        "EV-26-000001": RequisitionEvent(
            event_reference="EV-26-000001",
            requisition_reference="REQ-26-0142",
            version=1,
            event_type="drafted",
            at="2026-07-20T13:30:00+00:00",
            local_time="2026-07-20T07:30:00-06:00",
            reason="initial draft",
            changed_fields=["status"],
            peer_reference=None,
        ),
        "EV-26-000002": RequisitionEvent(
            event_reference="EV-26-000002",
            requisition_reference="REQ-26-0142",
            version=1,
            event_type="opened",
            at="2026-07-20T13:40:00+00:00",
            local_time="2026-07-20T07:40:00-06:00",
            reason=None,
            changed_fields=["status"],
            peer_reference=None,
        ),
        "EV-26-000003": RequisitionEvent(
            event_reference="EV-26-000003",
            requisition_reference="REQ-26-0142",
            version=1,
            event_type="released",
            at="2026-07-20T13:55:00+00:00",
            local_time="2026-07-20T07:55:00-06:00",
            reason=None,
            changed_fields=["latest_release_reference", "release_current"],
            peer_reference="REL-26-0041",
        ),
    }

    st.requisition_seq = 142
    st.contact_seq = 117
    st.release_seq = 41
    st.fill_seq = 0
    st.withdrawal_seq = 0
    st.event_seq = 3
    return st


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _now_utc(state: HiringOfficeState) -> datetime:
    dt = datetime.fromisoformat(state.current_time)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _now_iso(state: HiringOfficeState) -> str:
    return _now_utc(state).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _now_local_date(state: HiringOfficeState) -> str:
    return _now_utc(state).astimezone(BOISE_TZ).strftime("%Y-%m-%d")


def _to_local_iso(instant: str) -> str:
    dt = datetime.fromisoformat(instant)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(BOISE_TZ).strftime("%Y-%m-%dT%H:%M:%S-06:00")


def _parse_date(raw: str, field: str):
    """Return (date|None, error|None). Requires exact YYYY-MM-DD round-trip."""
    if not isinstance(raw, str):
        return None, _err("invalid_date", f"{field} must be a YYYY-MM-DD date.", field)
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return None, _err("invalid_date", f"{field} must be a YYYY-MM-DD date.", field)
    if parsed.isoformat() != raw:
        return None, _err("invalid_date", f"{field} must be a YYYY-MM-DD date.", field)
    return parsed, None


def _parse_hhmm(raw: str):
    if not isinstance(raw, str) or len(raw) != 5 or raw[2] != ":":
        return None
    hh, mm = raw[:2], raw[3:]
    if not (hh.isdigit() and mm.isdigit()):
        return None
    h, m = int(hh), int(mm)
    if h > 23 or m > 59:
        return None
    return (h, m)


def _version_key(req_ref: str, version: int) -> str:
    return f"{req_ref}#{version}"


def _next_seq(state: HiringOfficeState, attr: str, taken: List[str], width: int) -> int:
    current = getattr(state, attr)
    candidate = current + 1
    while True:
        if f"{candidate:0{width}d}" not in taken:
            break
        candidate += 1
    setattr(state, attr, candidate)
    return candidate


def _next_requisition_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.requisitions:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "requisition_seq", list(taken), 4)
    return f"REQ-26-{n:04d}"


def _next_contact_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.employer_contacts:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "contact_seq", list(taken), 4)
    return f"CT-26-{n:04d}"


def _next_release_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.board_releases:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "release_seq", list(taken), 4)
    return f"REL-26-{n:04d}"


def _next_fill_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.fill_notices:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "fill_seq", list(taken), 4)
    return f"FILL-26-{n:04d}"


def _next_withdrawal_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.fill_withdrawals:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "withdrawal_seq", list(taken), 4)
    return f"WD-26-{n:04d}"


def _next_event_ref(state: HiringOfficeState) -> str:
    taken = set()
    for ref in state.requisition_events:
        parts = ref.split("-")
        if len(parts) == 3 and parts[2].isdigit():
            taken.add(parts[2])
    n = _next_seq(state, "event_seq", list(taken), 6)
    return f"EV-26-{n:06d}"


def _append_event(
    state: HiringOfficeState,
    req_ref: str,
    event_type: str,
    version: Optional[int] = None,
    reason: Optional[str] = None,
    changed_fields: Optional[List[str]] = None,
    peer_reference: Optional[str] = None,
) -> RequisitionEvent:
    at = _now_iso(state)
    event = RequisitionEvent(
        event_reference=_next_event_ref(state),
        requisition_reference=req_ref,
        version=version,
        event_type=event_type,
        at=at,
        local_time=_to_local_iso(at),
        reason=reason,
        changed_fields=list(changed_fields or []),
        peer_reference=peer_reference,
    )
    state.requisition_events[event.event_reference] = event
    return event


def _release_is_current(state: HiringOfficeState, req: Requisition) -> bool:
    if not req.latest_release_reference:
        return False
    rel = state.board_releases.get(req.latest_release_reference)
    if rel is None:
        return False
    return rel.status == "current" and rel.released_version == req.current_version


def _accepting(state: HiringOfficeState, req: Requisition, version: RequisitionVersion) -> bool:
    if req.status != "open":
        return False
    if not _release_is_current(state, req):
        return False
    return _now_local_date(state) <= version.application_close_date


def _current_version(state: HiringOfficeState, req: Requisition) -> RequisitionVersion:
    return state.requisition_versions[_version_key(req.requisition_reference, req.current_version)]


def _shift_dict(shift: Shift) -> dict:
    return {
        "start_local": shift.start_local,
        "end_local": shift.end_local,
        "days": shift.days,
        "timezone": shift.timezone,
        "overnight": shift.overnight,
    }


def _pay_dict(pay: PayRange) -> dict:
    return {"currency": pay.currency, "unit": pay.unit, "min": pay.min, "max": pay.max}


def _terms_dict(version: RequisitionVersion) -> dict:
    return {
        "version": version.version,
        "created_at": version.created_at,
        "change_reason": version.change_reason,
        "supersedes_version": version.supersedes_version,
        "job_title": version.job_title,
        "work_location": version.work_location.model_dump(),
        "shift": _shift_dict(version.shift),
        "pay_range": _pay_dict(version.pay_range),
        "requirements": [r.model_dump() for r in version.requirements],
        "application_close_date": version.application_close_date,
        "target_start_date": version.target_start_date,
        "openings_count": version.openings_count,
        "employment_type": version.employment_type,
        "internal_notes": version.internal_notes,
    }


def _requirement_dict(req: Requirement) -> dict:
    out = {"type": req.type, "label": req.label, "stage": req.stage}
    if req.code is not None:
        out["code"] = req.code
    if req.minimum_months is not None:
        out["minimum_months"] = req.minimum_months
    return out


def _public_requirement_dict(req: PublicRequirement) -> dict:
    out = {"type": req.type, "label": req.label, "stage": req.stage}
    if req.minimum_months is not None:
        out["minimum_months"] = req.minimum_months
    return out


def _public_terms_dict(pt: PublicTerms) -> dict:
    return {
        "requisition_reference": pt.requisition_reference,
        "version": pt.version,
        "employer_name": pt.employer_name,
        "job_title": pt.job_title,
        "work_location": pt.work_location.model_dump(),
        "shift": _shift_dict(pt.shift),
        "pay_range": _pay_dict(pt.pay_range),
        "requirements": [_public_requirement_dict(r) for r in pt.requirements],
        "employment_type": pt.employment_type,
        "application_close_date": pt.application_close_date,
        "target_start_date": pt.target_start_date,
        "date_posted": pt.date_posted,
        "announcement_reference": pt.announcement_reference,
    }


def _release_dict(rel: BoardRelease) -> dict:
    out = {
        "release_reference": rel.release_reference,
        "requisition_reference": rel.requisition_reference,
        "released_version": rel.released_version,
        "released_at": rel.released_at,
        "announcement_reference": rel.announcement_reference,
        "announcement_checked_version": rel.announcement_checked_version,
        "announcement_checked_at": rel.announcement_checked_at,
        "announcement_check": {
            "matched": rel.announcement_check.matched,
            "mismatched_fields": list(rel.announcement_check.mismatched_fields),
        },
        "status": rel.status,
        "superseded_by": rel.superseded_by,
        "public_terms": _public_terms_dict(rel.public_terms),
    }
    return out


def _fill_dict(fill: FillNotice) -> dict:
    return {
        "fill_reference": fill.fill_reference,
        "requisition_reference": fill.requisition_reference,
        "requisition_version_used": fill.requisition_version_used,
        "offer_reference": fill.offer_reference,
        "placement_reference": fill.placement_reference,
        "candidate_reference": fill.candidate_reference,
        "application_reference": fill.application_reference,
        "start_date": fill.start_date,
        "pay_rate": fill.pay_rate,
        "pay_unit": fill.pay_unit,
        "currency": fill.currency,
        "shift": {
            "start_local": fill.shift.start_local,
            "end_local": fill.shift.end_local,
            "days": fill.shift.days,
            "timezone": fill.shift.timezone,
            "overnight": fill.shift.overnight,
        },
        "recorded_at": fill.recorded_at,
        "status": fill.status,
        "employee_reference": fill.employee_reference,
        "confirmed_on": fill.confirmed_on,
        "withdrawn_on": fill.withdrawn_on,
        "withdrawal_reference": fill.withdrawal_reference,
    }


def _withdrawal_dict(wd: FillWithdrawal) -> dict:
    return {
        "withdrawal_reference": wd.withdrawal_reference,
        "fill_reference": wd.fill_reference,
        "placement_reference": wd.placement_reference,
        "offer_reference": wd.offer_reference,
        "reason": wd.reason,
        "withdrawn_on": wd.withdrawn_on,
        "received_at": wd.received_at,
        "notice_reference": wd.notice_reference,
        "reopened_requisition_to": wd.reopened_requisition_to,
        "close_date_extended_to": wd.close_date_extended_to,
    }


def _event_dict(ev: RequisitionEvent) -> dict:
    return {
        "event_reference": ev.event_reference,
        "requisition_reference": ev.requisition_reference,
        "version": ev.version,
        "event_type": ev.event_type,
        "at": ev.at,
        "local_time": ev.local_time,
        "reason": ev.reason,
        "changed_fields": list(ev.changed_fields),
        "peer_reference": ev.peer_reference,
    }


def _employer_dict(state: HiringOfficeState, emp: EmployerAccount) -> dict:
    return {
        "employer_reference": emp.employer_reference,
        "name": emp.name,
        "sector": emp.sector,
        "location": emp.location.model_dump(),
        "account_status": emp.account_status,
        "primary_contact_reference": emp.primary_contact_reference,
    }


def _contact_dict(ct: EmployerContact) -> dict:
    return {
        "contact_reference": ct.contact_reference,
        "employer_reference": ct.employer_reference,
        "role": ct.role,
        "name": ct.name,
        "email": ct.email,
        "phone": ct.phone,
        "active": ct.active,
        "superseded_by": ct.superseded_by,
        "superseded_at": ct.superseded_at,
    }


def _requisition_summary(state: HiringOfficeState, req: Requisition) -> dict:
    version = _current_version(state, req)
    emp = state.employers[req.employer_reference]
    return {
        "requisition_reference": req.requisition_reference,
        "employer": {
            "employer_reference": emp.employer_reference,
            "name": emp.name,
        },
        "status": req.status,
        "current_version": req.current_version,
        "job_title": version.job_title,
        "application_close_date": version.application_close_date,
        "target_start_date": version.target_start_date,
        "pay_range": _pay_dict(version.pay_range),
        "release_current": _release_is_current(state, req),
        "accepting_applications": _accepting(state, req, version),
        "updated_at": req.updated_at,
    }


def _requisition_full(state: HiringOfficeState, req: Requisition) -> dict:
    version = _current_version(state, req)
    emp = state.employers[req.employer_reference]
    history = []
    for v in sorted(
        (v for k, v in state.requisition_versions.items()
         if k.startswith(req.requisition_reference + "#")),
        key=lambda x: x.version,
    ):
        released = any(
            rel.requisition_reference == req.requisition_reference
            and rel.released_version == v.version
            for rel in state.board_releases.values()
        )
        history.append(
            {
                "version": v.version,
                "created_at": v.created_at,
                "change_reason": v.change_reason,
                "supersedes_version": v.supersedes_version,
                "released_version": released,
            }
        )
    latest_release = None
    if req.latest_release_reference:
        rel = state.board_releases.get(req.latest_release_reference)
        if rel is not None:
            latest_release = _release_dict(rel)
            latest_release["release_current"] = _release_is_current(state, req)
    notices = [
        _fill_dict(f)
        for f in sorted(state.fill_notices.values(), key=lambda f: f.fill_reference)
        if f.requisition_reference == req.requisition_reference
    ]
    withdrawals = [
        _withdrawal_dict(w)
        for w in sorted(state.fill_withdrawals.values(), key=lambda w: w.withdrawal_reference)
        if any(
            f.fill_reference == w.fill_reference
            and f.requisition_reference == req.requisition_reference
            for f in state.fill_notices.values()
        )
    ]
    return {
        "requisition_reference": req.requisition_reference,
        "employer": {
            "employer_reference": emp.employer_reference,
            "name": emp.name,
        },
        "status": req.status,
        "current_version": req.current_version,
        "status_changed_at": req.status_changed_at,
        "opened_on": req.opened_on,
        "held_from": req.held_from,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
        "latest_release_reference": req.latest_release_reference,
        "latest_fill_reference": req.latest_fill_reference,
        "release_current": _release_is_current(state, req),
        "accepting_applications": _accepting(state, req, version),
        "current_terms": _terms_dict(version),
        "version_history": history,
        "latest_release": latest_release,
        "fill_notices": notices,
        "fill_withdrawals": withdrawals,
    }


def _validate_terms(
    state: HiringOfficeState,
    job_title: str,
    work_location: dict,
    shift: dict,
    pay_range: dict,
    requirements: list,
    application_close_date: str,
    target_start_date: str,
    employment_type: str,
    openings_count: int,
    internal_notes: Optional[str],
):
    """Validate a complete candidate term set. Returns (version_payload, error)."""
    if not isinstance(job_title, str) or not job_title.strip():
        return None, _err("invalid_job_title", "job_title must not be blank.", "job_title")

    if not isinstance(work_location, dict):
        return None, _err("invalid_work_location", "work_location must be an object.", "work_location")
    city = work_location.get("city")
    region = work_location.get("region")
    country = work_location.get("country")
    street = work_location.get("street_address")
    for name, value in (("city", city), ("region", region), ("country", country)):
        if not isinstance(value, str) or not value.strip():
            return None, _err(
                "invalid_work_location",
                f"work_location.{name} is required.",
                "work_location",
            )
    if street is not None and not isinstance(street, str):
        return None, _err("invalid_work_location", "work_location.street_address must be a string.", "work_location")

    if not isinstance(shift, dict):
        return None, _err("invalid_shift", "shift must be an object.", "shift")
    start_local = shift.get("start_local")
    end_local = shift.get("end_local")
    days = shift.get("days")
    if _parse_hhmm(start_local) is None:
        return None, _err("invalid_shift", "shift.start_local must be HH:MM local time.", "shift")
    if _parse_hhmm(end_local) is None:
        return None, _err("invalid_shift", "shift.end_local must be HH:MM local time.", "shift")
    if not isinstance(days, str) or not days.strip():
        return None, _err("invalid_shift", "shift.days is required.", "shift")
    overnight = end_local <= start_local

    if not isinstance(pay_range, dict):
        return None, _err("invalid_pay_range", "pay_range must be an object.", "pay_range")
    currency = pay_range.get("currency", "USD")
    unit = pay_range.get("unit")
    pmin = pay_range.get("min")
    pmax = pay_range.get("max")
    if currency != "USD":
        return None, _err("invalid_pay_range", "pay_range.currency must be USD.", "pay_range")
    if unit not in PAY_UNIT_CODES:
        return None, _err(
            "invalid_pay_unit",
            "pay_range.unit must be HOUR or YEAR.",
            "pay_range",
        )
    for label, value in (("min", pmin), ("max", pmax)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, _err(
                "invalid_pay_range",
                f"pay_range.{label} must be a number.",
                "pay_range",
            )
        if value != value or value in (float("inf"), float("-inf")):
            return None, _err("invalid_pay_range", f"pay_range.{label} must be finite.", "pay_range")
    if pmin <= 0 or pmax <= 0:
        return None, _err("invalid_pay_range", "pay_range amounts must be greater than zero.", "pay_range")
    if pmin > pmax:
        return None, _err(
            "invalid_pay_range",
            "pay_range.min must not exceed pay_range.max.",
            "pay_range",
        )

    if not isinstance(requirements, list) or not requirements:
        return None, _err(
            "invalid_requirements",
            "requirements must be a non-empty list.",
            "requirements",
        )
    built = []
    for idx, item in enumerate(requirements):
        if not isinstance(item, dict):
            return None, _err(
                "invalid_requirements",
                f"requirements[{idx}] must be an object.",
                "requirements",
            )
        rtype = item.get("type")
        rstage = item.get("stage")
        rlabel = item.get("label")
        rcode = item.get("code")
        rmonths = item.get("minimum_months")
        if rtype not in REQUIREMENT_TYPE_CODES:
            return None, _err(
                "invalid_requirement_type",
                f"requirements[{idx}].type must be one of {REQUIREMENT_TYPE_CODES}.",
                "requirements",
            )
        if rstage not in REQUIREMENT_STAGE_CODES:
            return None, _err(
                "invalid_requirement_stage",
                f"requirements[{idx}].stage must be at_application or pre_start.",
                "requirements",
            )
        if not isinstance(rlabel, str) or not rlabel.strip():
            return None, _err(
                "invalid_requirements",
                f"requirements[{idx}].label is required.",
                "requirements",
            )
        if rcode is not None:
            if not isinstance(rcode, str) or rcode not in CERTIFICATION_CODES:
                return None, _err(
                    "invalid_certification_code",
                    f"requirements[{idx}].code must be one of {CERTIFICATION_CODES}.",
                    "requirements",
                )
        if rmonths is not None:
            if isinstance(rmonths, bool) or not isinstance(rmonths, int) or rmonths < 0:
                return None, _err(
                    "invalid_requirements",
                    f"requirements[{idx}].minimum_months must be a non-negative integer.",
                    "requirements",
                )
        built.append(
            Requirement(
                type=rtype,
                code=rcode,
                label=rlabel,
                stage=rstage,
                minimum_months=rmonths,
            )
        )

    close_d, error = _parse_date(application_close_date, "application_close_date")
    if error:
        return None, error
    start_d, error = _parse_date(target_start_date, "target_start_date")
    if error:
        return None, error
    if start_d < close_d:
        return None, _err(
            "invalid_date_window",
            "target_start_date must be on or after application_close_date.",
            "target_start_date",
        )

    if employment_type not in EMPLOYMENT_TYPE_CODES:
        return None, _err(
            "invalid_employment_type",
            "employment_type is not a recognised employment type.",
            "employment_type",
        )

    if isinstance(openings_count, bool) or not isinstance(openings_count, int) or openings_count < 1:
        return None, _err(
            "invalid_openings_count",
            "openings_count must be an integer of at least 1.",
            "openings_count",
        )

    if internal_notes is not None and not isinstance(internal_notes, str):
        return None, _err("invalid_internal_notes", "internal_notes must be a string.", "internal_notes")

    payload = {
        "job_title": job_title,
        "work_location": Location(
            city=city,
            region=region,
            country=country,
            street_address=street,
        ),
        "shift": Shift(
            start_local=start_local,
            end_local=end_local,
            days=days,
            timezone=LOCAL_TZ_NAME,
            overnight=overnight,
        ),
        "pay_range": PayRange(currency="USD", unit=unit, min=float(pmin), max=float(pmax)),
        "requirements": built,
        "application_close_date": application_close_date,
        "target_start_date": target_start_date,
        "openings_count": openings_count,
        "employment_type": employment_type,
        "internal_notes": internal_notes,
    }
    return payload, None


def _build_public_terms(
    state: HiringOfficeState,
    req: Requisition,
    version: RequisitionVersion,
    announcement_reference: str,
    date_posted: str,
) -> PublicTerms:
    emp = state.employers[req.employer_reference]
    return PublicTerms(
        requisition_reference=req.requisition_reference,
        version=version.version,
        employer_name=emp.name,
        job_title=version.job_title,
        work_location=Location(
            city=version.work_location.city,
            region=version.work_location.region,
            country=version.work_location.country,
        ),
        shift=version.shift.model_copy(),
        pay_range=version.pay_range.model_copy(),
        requirements=[
            PublicRequirement(
                type=r.type,
                label=r.label,
                stage=r.stage,
                minimum_months=r.minimum_months,
            )
            for r in version.requirements
        ],
        employment_type=version.employment_type,
        application_close_date=version.application_close_date,
        target_start_date=version.target_start_date,
        date_posted=date_posted,
        announcement_reference=announcement_reference,
    )


def _active_fill(state: HiringOfficeState, req: Requisition) -> Optional[FillNotice]:
    if not req.latest_fill_reference:
        return None
    fill = state.fill_notices.get(req.latest_fill_reference)
    if fill is None or fill.status != "recorded":
        return None
    return fill


# ---------------------------------------------------------------------------
# Authoring validation hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    employers = after.get("employers", {}) or {}
    contacts = after.get("employer_contacts", {}) or {}
    reqs = after.get("requisitions", {}) or {}
    versions = after.get("requisition_versions", {}) or {}
    releases = after.get("board_releases", {}) or {}
    fills = after.get("fill_notices", {}) or {}

    for key, emp in employers.items():
        ref = emp.get("employer_reference")
        if ref != key:
            raise ValueError(
                f"employers[{key}].employer_reference is {ref!r}; a row must be stored under its "
                f"employer_reference, so use {key!r}."
            )
        loc = emp.get("location") or {}
        for f in ("city", "region", "country"):
            if not loc.get(f):
                raise ValueError(
                    f"employers[{key}].location.{f} is required; supply a non-empty value."
                )

    for key, ct in contacts.items():
        ref = ct.get("contact_reference")
        if ref != key:
            raise ValueError(
                f"employer_contacts[{key}].contact_reference is {ref!r}; store the row under "
                f"{ref!r}."
            )
        emp_ref = ct.get("employer_reference")
        if emp_ref not in employers:
            raise ValueError(
                f"employer_contacts[{key}].employer_reference {emp_ref!r} does not exist; "
                f"known employers are {sorted(employers)}."
            )
        if ct.get("role") not in CONTACT_ROLE_CODES:
            raise ValueError(
                f"employer_contacts[{key}].role {ct.get('role')!r} is not valid; use one of "
                f"{CONTACT_ROLE_CODES}."
            )
        if ct.get("active"):
            clashes = [
                other
                for other, row in contacts.items()
                if other != key
                and row.get("employer_reference") == emp_ref
                and row.get("role") == ct.get("role")
                and row.get("active")
            ]
            if clashes:
                raise ValueError(
                    f"employer_contacts[{key}] would be a second active {ct.get('role')} for "
                    f"{emp_ref}; supersede {sorted(clashes)} first."
                )

    for key, req in reqs.items():
        ref = req.get("requisition_reference")
        if ref != key:
            raise ValueError(
                f"requisitions[{key}].requisition_reference is {ref!r}; store the row under {ref!r}."
            )
        emp_ref = req.get("employer_reference")
        if emp_ref not in employers:
            raise ValueError(
                f"requisitions[{key}].employer_reference {emp_ref!r} does not exist; known "
                f"employers are {sorted(employers)}."
            )
        if req.get("status") not in STATUS_CODES:
            raise ValueError(
                f"requisitions[{key}].status {req.get('status')!r} is not valid; use one of "
                f"{STATUS_CODES}."
            )
        cur = req.get("current_version")
        if _version_key(ref, cur) not in versions:
            raise ValueError(
                f"requisitions[{key}].current_version {cur!r} has no version row; add "
                f"requisition_versions[{_version_key(ref, cur)!r}] with the job terms."
            )

    for key, ver in versions.items():
        req_ref, _, ver_no = key.partition("#")
        if req_ref not in reqs:
            raise ValueError(
                f"requisition_versions[{key}] belongs to unknown requisition {req_ref!r}; "
                f"known requisitions are {sorted(reqs)}."
            )
        if str(ver.get("version")) != ver_no:
            raise ValueError(
                f"requisition_versions[{key}].version is {ver.get('version')!r} but the row key "
                f"ends with {ver_no!r}; keep them equal."
            )
        if ver.get("employment_type") not in EMPLOYMENT_TYPE_CODES:
            raise ValueError(
                f"requisition_versions[{key}].employment_type {ver.get('employment_type')!r} is "
                f"not valid; use one of {EMPLOYMENT_TYPE_CODES}."
            )
        pay = ver.get("pay_range") or {}
        if pay.get("unit") not in PAY_UNIT_CODES:
            raise ValueError(
                f"requisition_versions[{key}].pay_range.unit {pay.get('unit')!r} is not valid; "
                f"use HOUR or YEAR."
            )
        if pay.get("currency") != "USD":
            raise ValueError(
                f"requisition_versions[{key}].pay_range.currency must be USD."
            )
        if not (pay.get("min") is not None and pay.get("max") is not None) or pay["min"] > pay["max"]:
            raise ValueError(
                f"requisition_versions[{key}].pay_range must satisfy min <= max."
            )
        if not ver.get("requirements"):
            raise ValueError(
                f"requisition_versions[{key}].requirements must list at least one requirement."
            )
        for idx, item in enumerate(ver["requirements"]):
            if item.get("type") not in REQUIREMENT_TYPE_CODES:
                raise ValueError(
                    f"requisition_versions[{key}].requirements[{idx}].type "
                    f"{item.get('type')!r} is not valid; use one of {REQUIREMENT_TYPE_CODES}."
                )
            if item.get("stage") not in REQUIREMENT_STAGE_CODES:
                raise ValueError(
                    f"requisition_versions[{key}].requirements[{idx}].stage "
                    f"{item.get('stage')!r} is not valid; use at_application or pre_start."
                )
        if ver.get("target_start_date") and ver.get("application_close_date"):
            if ver["target_start_date"] < ver["application_close_date"]:
                raise ValueError(
                    f"requisition_versions[{key}].target_start_date "
                    f"{ver['target_start_date']} is before application_close_date "
                    f"{ver['application_close_date']}; move the start date on or after the close."
                )

    for key, rel in releases.items():
        ref = rel.get("release_reference")
        if ref != key:
            raise ValueError(
                f"board_releases[{key}].release_reference is {ref!r}; store the row under {ref!r}."
            )
        req_ref = rel.get("requisition_reference")
        if req_ref not in reqs:
            raise ValueError(
                f"board_releases[{key}].requisition_reference {req_ref!r} does not exist."
            )
        if _version_key(req_ref, rel.get("released_version")) not in versions:
            raise ValueError(
                f"board_releases[{key}].released_version {rel.get('released_version')!r} has no "
                f"version row on {req_ref}."
            )
        if rel.get("status") not in ("current", "superseded"):
            raise ValueError(
                f"board_releases[{key}].status {rel.get('status')!r} is not valid; use current or "
                f"superseded."
            )

    seen_placements = {}
    seen_employees = {}
    for key, fill in fills.items():
        ref = fill.get("fill_reference")
        if ref != key:
            raise ValueError(
                f"fill_notices[{key}].fill_reference is {ref!r}; store the row under {ref!r}."
            )
        req_ref = fill.get("requisition_reference")
        if req_ref not in reqs:
            raise ValueError(
                f"fill_notices[{key}].requisition_reference {req_ref!r} does not exist."
            )
        if _version_key(req_ref, fill.get("requisition_version_used")) not in versions:
            raise ValueError(
                f"fill_notices[{key}].requisition_version_used "
                f"{fill.get('requisition_version_used')!r} has no version row on {req_ref}."
            )
        placement = fill.get("placement_reference")
        if placement in seen_placements:
            raise ValueError(
                f"fill_notices[{key}].placement_reference {placement!r} already appears on "
                f"{seen_placements[placement]}; a placement may back only one fill notice."
            )
        seen_placements[placement] = key
        employee = fill.get("employee_reference")
        if employee:
            if employee in seen_employees:
                raise ValueError(
                    f"fill_notices[{key}].employee_reference {employee!r} already appears on "
                    f"{seen_employees[employee]}."
                )
            seen_employees[employee] = key

    if mode == "seed":
        return


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RequisitionDesk:
    """RequisitionDesk — the agency recruiter's requisition-of-record console."""

    def __init__(self, config: dict):
        self.config = HiringOfficeState(**config)
        if not self.config.employers:
            seeded = _opening_state()
            self.config = HiringOfficeState(**seeded.model_dump())
        if not self.config.requisitions:
            seeded = _opening_state()
            self.config = HiringOfficeState(**seeded.model_dump())

    # -- internal helpers ---------------------------------------------------

    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return _err(code, message, field)

    def _get_requisition(self, reference: str):
        req = self.config.requisitions.get(reference)
        if req is None:
            return None, _err(
                "requisition_not_found",
                "No requisition with that reference.",
                "requisition_reference",
            )
        return req, None

    def _page(self, limit, offset):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return _err("invalid_pagination", "limit must be between 1 and 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("invalid_pagination", "offset must be 0 or greater.", "offset")
        return None

    # -- discovery reads ----------------------------------------------------

    @tool
    def list_employers(
        self,
        name: Optional[str] = None,
        sector: Optional[str] = None,
        account_status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the agency's employer accounts, ordered by name ascending.

        Args:
            name: Case-insensitive substring of the employer name, e.g. "Cedar".
            sector: Exact sector label, e.g. restaurant, events, retail.
            account_status: active or inactive; an unknown value returns an empty page.
            limit: Page size, 1-100. Defaults to 20.
            offset: Rows to skip. Defaults to 0.

        Returns:
            {items: [{employer_reference, name, sector, location, account_status,
            primary_contact_reference}], total, limit, offset}; use employer_reference for
            create_requisition_draft and get_employer.
        """
        bad = self._page(limit, offset)
        if bad:
            return bad
        for fname, value in (("name", name), ("sector", sector), ("account_status", account_status)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", f"{fname} must be a string.", fname)
        rows = []
        for emp in self.config.employers.values():
            if name is not None and name.lower() not in emp.name.lower():
                continue
            if sector is not None and emp.sector.lower() != sector.lower():
                continue
            if account_status is not None and emp.account_status != account_status:
                continue
            rows.append(emp)
        rows.sort(key=lambda e: (e.name, e.employer_reference))
        page = rows[offset:offset + limit]
        return {
            "items": [_employer_dict(self.config, e) for e in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_employer(
        self,
        employer_reference: str,
        include_superseded_contacts: bool = False,
    ) -> dict:
        """Read one employer account with its contacts and requisition count.

        Args:
            employer_reference: Employer identifier from list_employers, e.g. ER-26-0003.
            include_superseded_contacts: When true also returns contacts with active=false
                and their superseded_by/superseded_at. Defaults to false.

        Returns:
            The employer fields plus requisition_count and contacts; contacts carry role,
            name, email, phone, active, superseded_by and superseded_at, and stay internal
            to the agency.
        """
        if not isinstance(employer_reference, str) or not employer_reference:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        if not isinstance(include_superseded_contacts, bool):
            return _err(
                "invalid_argument",
                "include_superseded_contacts must be a boolean.",
                "include_superseded_contacts",
            )
        emp = self.config.employers.get(employer_reference)
        if emp is None:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        contacts = [
            _contact_dict(ct)
            for ct in sorted(
                (c for c in self.config.employer_contacts.values()
                 if c.employer_reference == employer_reference),
                key=lambda c: (c.role, c.contact_reference),
            )
            if ct.active or include_superseded_contacts
        ]
        count = sum(
            1 for r in self.config.requisitions.values()
            if r.employer_reference == employer_reference
        )
        out = _employer_dict(self.config, emp)
        out["requisition_count"] = count
        out["contacts"] = contacts
        return out

    @tool
    def get_reference_data(self) -> dict:
        """Read the desk's closed vocabularies for lifecycle writes.

        Returns:
            Catalogues keyed requisition_status, close_reason, fill_withdrawal_reason,
            pay_unit, employment_type, requirement_type, requirement_stage,
            certification_code and contact_role, each an array of {code, label}. Currency is
            fixed to USD and is not a catalogue.
        """
        return {
            "requisition_status": [dict(c) for c in REQUISITION_STATUS],
            "close_reason": [dict(c) for c in CLOSE_REASON],
            "fill_withdrawal_reason": [dict(c) for c in FILL_WITHDRAWAL_REASON],
            "pay_unit": [dict(c) for c in PAY_UNIT],
            "employment_type": [dict(c) for c in EMPLOYMENT_TYPE],
            "requirement_type": [dict(c) for c in REQUIREMENT_TYPE],
            "requirement_stage": [dict(c) for c in REQUIREMENT_STAGE],
            "certification_code": [dict(c) for c in CERTIFICATION_CODE],
            "contact_role": [dict(c) for c in CONTACT_ROLE],
        }

    @tool
    def list_requisitions(
        self,
        employer_reference: Optional[str] = None,
        status: Optional[str] = None,
        released: Optional[bool] = None,
        close_date_from: Optional[str] = None,
        close_date_to: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find requisitions by employer, status, release state, close-date window or free text.

        Args:
            employer_reference: Restrict to one employer account.
            status: draft, open, on_hold, closed, filled_pending_start, filled or discarded.
            released: true keeps only requisitions whose release is current for the current
                version; false keeps only those whose release is missing or stale.
            close_date_from: Earliest application_close_date to include, inclusive, YYYY-MM-DD.
            close_date_to: Latest application_close_date to include, inclusive, YYYY-MM-DD.
            q: Case-insensitive substring of the current job title or requisition reference.
            limit: Page size, 1-100. Defaults to 20.
            offset: Rows to skip. Defaults to 0.

        Returns:
            {items: [{requisition_reference, employer, status, current_version, job_title,
            application_close_date, target_start_date, pay_range, release_current,
            accepting_applications, updated_at}], total, limit, offset}; newest update first.
        """
        bad = self._page(limit, offset)
        if bad:
            return bad
        for fname, value in (
            ("employer_reference", employer_reference),
            ("status", status),
            ("q", q),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", f"{fname} must be a string.", fname)
        if released is not None and not isinstance(released, bool):
            return _err("invalid_filter", "released must be a boolean.", "released")
        bounds = {}
        for fname, value in (("close_date_from", close_date_from), ("close_date_to", close_date_to)):
            if value is None:
                continue
            parsed, error = _parse_date(value, fname)
            if error:
                return error
            bounds[fname] = parsed
        rows = []
        for req in self.config.requisitions.values():
            version = _current_version(self.config, req)
            if employer_reference is not None and req.employer_reference != employer_reference:
                continue
            if status is not None and req.status != status:
                continue
            current = _release_is_current(self.config, req)
            if released is not None and current != released:
                continue
            if "close_date_from" in bounds and version.application_close_date < close_date_from:
                continue
            if "close_date_to" in bounds and version.application_close_date > close_date_to:
                continue
            if q is not None:
                needle = q.lower()
                if needle not in version.job_title.lower() and needle not in req.requisition_reference.lower():
                    continue
            rows.append(req)
        rows.sort(key=lambda r: (r.updated_at, r.requisition_reference), reverse=True)
        page = rows[offset:offset + limit]
        return {
            "items": [_requisition_summary(self.config, r) for r in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_requisition(
        self,
        requisition_reference: str,
        version: Optional[int] = None,
    ) -> dict:
        """Read one requisition as peers cite it, or one immutable version snapshot.

        Args:
            requisition_reference: Anchor reference, e.g. REQ-26-0142.
            version: Return this immutable version snapshot instead of current state, e.g. 1.

        Returns:
            Without version: requisition state with current_terms, version_history,
            latest_release (public_terms and announcement check), every fill_notice, and the
            derived release_current and accepting_applications. With version: that version's
            terms plus the release that carried it.
        """
        if not isinstance(requisition_reference, str):
            return _err(
                "requisition_not_found",
                "No requisition with that reference.",
                "requisition_reference",
            )
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if version is not None:
            if isinstance(version, bool) or not isinstance(version, int):
                return _err("version_not_found", "version must be an integer.", "version")
            snap = self.config.requisition_versions.get(_version_key(req.requisition_reference, version))
            if snap is None:
                return _err(
                    "version_not_found",
                    "This requisition has no such version.",
                    "version",
                )
            carriers = [
                _release_dict(rel)
                for rel in sorted(self.config.board_releases.values(), key=lambda r: r.release_reference)
                if rel.requisition_reference == req.requisition_reference
                and rel.released_version == version
            ]
            return {
                "requisition_reference": req.requisition_reference,
                "version": version,
                "terms": _terms_dict(snap),
                "releases": carriers,
            }
        return _requisition_full(self.config, req)

    @tool
    def list_requisition_events(
        self,
        requisition_reference: str,
        event_types: Optional[List[str]] = None,
        from_: Optional[str] = None,
        to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only audit trail for one requisition, oldest event first.

        Args:
            requisition_reference: Anchor reference, e.g. REQ-26-0142.
            event_types: Keep only these event_type values, e.g. ["released"]; unknown values
                are ignored.
            from_: Earliest event instant to include, inclusive, ISO 8601 UTC.
            to: Latest event instant to include, inclusive, ISO 8601 UTC.
            limit: Page size, 1-200. Defaults to 50.
            offset: Rows to skip. Defaults to 0.

        Returns:
            {items: [{event_reference, requisition_reference, version, event_type, at,
            local_time, reason, changed_fields, peer_reference}], total, limit, offset}.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("invalid_pagination", "limit must be between 1 and 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("invalid_pagination", "offset must be 0 or greater.", "offset")
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        wanted = None
        if event_types is not None:
            if not isinstance(event_types, list) or any(not isinstance(e, str) for e in event_types):
                return _err("invalid_filter", "event_types must be a list of strings.", "event_types")
            wanted = [e for e in event_types if e in EVENT_TYPES]
            if not wanted:
                wanted = ["__none__"]
        bounds = {}
        for fname, value in (("from", from_), ("to", to)):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("invalid_instant", f"{fname} must be an ISO 8601 UTC instant.", fname)
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                return _err("invalid_instant", f"{fname} must be an ISO 8601 UTC instant.", fname)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            bounds[fname] = parsed.astimezone(timezone.utc)
        rows = []
        for ev in self.config.requisition_events.values():
            if ev.requisition_reference != req.requisition_reference:
                continue
            if wanted is not None and ev.event_type not in wanted:
                continue
            ev_dt = datetime.fromisoformat(ev.at)
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            ev_dt = ev_dt.astimezone(timezone.utc)
            if "from" in bounds and ev_dt < bounds["from"]:
                continue
            if "to" in bounds and ev_dt > bounds["to"]:
                continue
            rows.append(ev)
        rows.sort(key=lambda e: (e.at, e.event_reference))
        page = rows[offset:offset + limit]
        return {
            "items": [_event_dict(e) for e in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # -- draft lifecycle ----------------------------------------------------

    @tool
    def create_requisition_draft(
        self,
        employer_reference: str,
        job_title: str,
        work_location: Dict[str, str],
        shift: Dict[str, str],
        pay_range: Dict[str, Union[str, float, int]],
        requirements: List[Dict[str, Union[str, int]]],
        application_close_date: str,
        target_start_date: str,
        employment_type: str,
        openings_count: int = 1,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Capture a new employer vacancy as requisition version 1 in draft.

        Args:
            employer_reference: Employer account from list_employers, e.g. ER-26-0003; must
                be active.
            job_title: Public job title, e.g. "Evening Line Cook".
            work_location: {city, region, country, street_address?}; city/region/country are
                required.
            shift: {start_local: "HH:MM", end_local: "HH:MM", days}; timezone is fixed to
                America/Boise and overnight is derived when end_local <= start_local.
            pay_range: {currency: "USD", unit: HOUR|YEAR, min, max} with min <= max.
            requirements: Non-empty list of {type, code?, label, stage, minimum_months?}.
            application_close_date: Local close date, YYYY-MM-DD, e.g. 2026-08-03.
            target_start_date: Local start date, YYYY-MM-DD, on or after the close date.
            employment_type: FULL_TIME | PART_TIME | CONTRACTOR | TEMPORARY | INTERN |
                VOLUNTEER | PER_DIEM | OTHER.
            openings_count: Positions to fill, 1 or more. Defaults to 1.
            internal_notes: Recruiter-only notes; never included in public_terms.

        Returns:
            {requisition_reference, status, current_version, created_at, release_current,
            accepting_applications, current_terms}. The draft is invisible to the board and to
            every other member until it is opened and released.
        """
        if not isinstance(employer_reference, str) or not employer_reference:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        emp = self.config.employers.get(employer_reference)
        if emp is None:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        if emp.account_status != "active":
            return _err(
                "employer_inactive",
                f"Employer {employer_reference} is inactive; a new requisition needs an active account.",
                "employer_reference",
            )
        payload, error = _validate_terms(
            self.config,
            job_title,
            work_location,
            shift,
            pay_range,
            requirements,
            application_close_date,
            target_start_date,
            employment_type,
            openings_count,
            internal_notes,
        )
        if error:
            return error

        reference = _next_requisition_ref(self.config)
        now = _now_iso(self.config)
        version = RequisitionVersion(
            version=1,
            created_at=now,
            change_reason="initial draft",
            supersedes_version=None,
            **payload,
        )
        req = Requisition(
            requisition_reference=reference,
            employer_reference=employer_reference,
            current_version=1,
            status="draft",
            status_changed_at=now,
            opened_on=None,
            held_from=None,
            created_at=now,
            updated_at=now,
            latest_release_reference=None,
            latest_fill_reference=None,
        )
        self.config.requisition_versions[_version_key(reference, 1)] = version
        self.config.requisitions[reference] = req
        _append_event(
            self.config,
            reference,
            "drafted",
            version=1,
            reason="initial draft",
            changed_fields=["status", "current_version"],
        )
        return {
            "requisition_reference": reference,
            "status": req.status,
            "current_version": 1,
            "created_at": req.created_at,
            "release_current": False,
            "accepting_applications": False,
            "current_terms": _terms_dict(version),
        }

    @tool
    def update_requisition_draft(
        self,
        requisition_reference: str,
        job_title: Optional[str] = None,
        work_location: Optional[Dict[str, str]] = None,
        shift: Optional[Dict[str, str]] = None,
        pay_range: Optional[Dict[str, Union[str, float, int]]] = None,
        requirements: Optional[List[Dict[str, Union[str, int]]]] = None,
        application_close_date: Optional[str] = None,
        target_start_date: Optional[str] = None,
        employment_type: Optional[str] = None,
        openings_count: Optional[int] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Correct an unsent draft's terms before it is opened or released.

        Args:
            requisition_reference: Draft requisition to correct, e.g. REQ-26-0151.
            job_title: Replacement public job title.
            work_location: Replacement {city, region, country, street_address?}.
            shift: Replacement {start_local, end_local, days}.
            pay_range: Replacement {currency: "USD", unit: HOUR|YEAR, min, max}.
            requirements: Replacement requirement list; replaces the whole list.
            application_close_date: Replacement local close date, YYYY-MM-DD.
            target_start_date: Replacement local start date, YYYY-MM-DD.
            employment_type: Replacement employment type from the closed set.
            openings_count: Replacement number of positions.
            internal_notes: Replacement internal-only notes.

        Returns:
            {requisition_reference, status, current_version, updated_at, release_current,
            accepting_applications, current_terms, changed_fields}. Omitted fields are
            retained; version 1 is rewritten in place because nothing was published.
        """
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status != "draft":
            return _err(
                "not_a_draft",
                "Only a draft requisition can be updated; use amend_requisition once it is open.",
                "requisition_reference",
            )
        current = _current_version(self.config, req)
        merged = {
            "job_title": current.job_title,
            "work_location": current.work_location.model_dump(),
            "shift": _shift_dict(current.shift),
            "pay_range": _pay_dict(current.pay_range),
            "requirements": [r.model_dump() for r in current.requirements],
            "application_close_date": current.application_close_date,
            "target_start_date": current.target_start_date,
            "employment_type": current.employment_type,
            "openings_count": current.openings_count,
            "internal_notes": current.internal_notes,
        }
        supplied = {
            "job_title": job_title,
            "work_location": work_location,
            "shift": shift,
            "pay_range": pay_range,
            "requirements": requirements,
            "application_close_date": application_close_date,
            "target_start_date": target_start_date,
            "employment_type": employment_type,
            "openings_count": openings_count,
            "internal_notes": internal_notes,
        }
        changed = []
        for key, value in supplied.items():
            if value is None:
                continue
            if merged[key] != value:
                merged[key] = value
                changed.append(key)
        if not changed:
            return _err(
                "no_changes",
                "No supplied field differs from the stored draft terms.",
                "requisition_reference",
            )
        payload, error = _validate_terms(
            self.config,
            merged["job_title"],
            merged["work_location"],
            merged["shift"],
            merged["pay_range"],
            merged["requirements"],
            merged["application_close_date"],
            merged["target_start_date"],
            merged["employment_type"],
            merged["openings_count"],
            merged["internal_notes"],
        )
        if error:
            return error
        now = _now_iso(self.config)
        version = RequisitionVersion(
            version=1,
            created_at=current.created_at,
            change_reason=current.change_reason,
            supersedes_version=None,
            **payload,
        )
        self.config.requisition_versions[_version_key(req.requisition_reference, 1)] = version
        req.updated_at = now
        _append_event(
            self.config,
            req.requisition_reference,
            "drafted",
            version=1,
            reason="draft updated",
            changed_fields=changed,
        )
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "current_version": req.current_version,
            "updated_at": req.updated_at,
            "release_current": False,
            "accepting_applications": False,
            "current_terms": _terms_dict(version),
            "changed_fields": changed,
        }

    @tool
    def discard_requisition_draft(self, requisition_reference: str, reason: str) -> dict:
        """Retire a never-released draft without losing the audit trail or freeing its reference.

        Args:
            requisition_reference: Draft requisition to retire, e.g. REQ-26-0151.
            reason: Why the draft is being discarded; stored on the event.

        Returns:
            {requisition_reference, status, status_changed_at, reason}. The reference is never
            reissued and the record stays readable through get_requisition.
        """
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_reason", "reason is required.", "reason")
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status != "draft":
            return _err(
                "not_a_draft",
                "Only a draft can be discarded.",
                "requisition_reference",
            )
        now = _now_iso(self.config)
        req.status = "discarded"
        req.status_changed_at = now
        req.updated_at = now
        _append_event(
            self.config,
            req.requisition_reference,
            "draft_discarded",
            version=req.current_version,
            reason=reason,
            changed_fields=["status"],
        )
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "status_changed_at": req.status_changed_at,
            "reason": reason,
        }

    @tool
    def open_requisition(
        self,
        requisition_reference: str,
        resume_reason: Optional[str] = None,
    ) -> dict:
        """Open a draft or resume a held requisition; this does not release it to the board.

        Args:
            requisition_reference: Requisition to open or resume.
            resume_reason: Required only when resuming from on_hold, e.g. "Panel ready to see
                candidates again".

        Returns:
            {requisition_reference, status, status_changed_at, opened_on, held_from,
            release_current, accepting_applications}. Terms reach the board only through
            release_requisition.
        """
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status == "on_hold":
            if not isinstance(resume_reason, str) or not resume_reason.strip():
                return _err(
                    "resume_reason_required",
                    "Resuming a held requisition requires resume_reason.",
                    "resume_reason",
                )
            event_type = "resumed"
            reason = resume_reason
        elif req.status == "draft":
            event_type = "opened"
            reason = None
        elif req.status == "open":
            return _err(
                "invalid_status_transition",
                "This requisition is already open.",
                "requisition_reference",
            )
        else:
            return _err(
                "invalid_status_transition",
                f"A {req.status} requisition cannot be opened; record a fill, raise a new draft, "
                "or withdraw the fill first.",
                "requisition_reference",
            )
        now = _now_iso(self.config)
        req.status = "open"
        req.status_changed_at = now
        req.updated_at = now
        req.opened_on = _now_local_date(self.config)
        req.held_from = None
        _append_event(
            self.config,
            req.requisition_reference,
            event_type,
            version=req.current_version,
            reason=reason,
            changed_fields=["status", "opened_on", "held_from"],
        )
        version = _current_version(self.config, req)
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "status_changed_at": req.status_changed_at,
            "opened_on": req.opened_on,
            "held_from": req.held_from,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, version),
        }

    @tool
    def amend_requisition(
        self,
        requisition_reference: str,
        change_reason: str,
        job_title: Optional[str] = None,
        work_location: Optional[Dict[str, str]] = None,
        shift: Optional[Dict[str, str]] = None,
        pay_range: Optional[Dict[str, Union[str, float, int]]] = None,
        requirements: Optional[List[Dict[str, Union[str, int]]]] = None,
        application_close_date: Optional[str] = None,
        target_start_date: Optional[str] = None,
        employment_type: Optional[str] = None,
        openings_count: Optional[int] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Change job terms as a new reasoned, immutable version of the requisition.

        Args:
            requisition_reference: Requisition to amend, e.g. REQ-26-0142.
            change_reason: Why the terms changed, stored on the new version and the event.
            job_title: New job title; omitted keeps the current value.
            work_location: New {city, region, country, street_address?}.
            shift: New {start_local, end_local, days}; overnight is re-derived.
            pay_range: New {currency: "USD", unit: HOUR|YEAR, min, max}.
            requirements: New requirement list; replaces the whole list.
            application_close_date: New local close date, YYYY-MM-DD.
            target_start_date: New local start date, YYYY-MM-DD, on or after the close date.
            employment_type: New employment type from the closed set.
            openings_count: New number of positions.
            internal_notes: New internal-only notes.

        Returns:
            {requisition_reference, status, current_version, release_current,
            accepting_applications, current_terms, latest_release, changed_fields}. The prior
            version stays readable and the latest release goes stale until release_requisition.
        """
        if not isinstance(change_reason, str) or not change_reason.strip():
            return _err("invalid_change_reason", "change_reason is required.", "change_reason")
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status in ("filled_pending_start", "filled"):
            return _err(
                "amendment_blocked_by_fill",
                "Terms cannot be amended while a fill is standing; withdraw the fill first.",
                "requisition_reference",
            )
        if req.status in ("draft", "discarded"):
            return _err(
                "invalid_status_transition",
                f"A {req.status} requisition cannot be amended; use update_requisition_draft while "
                "it is a draft.",
                "requisition_reference",
            )
        current = _current_version(self.config, req)
        merged = {
            "job_title": current.job_title,
            "work_location": current.work_location.model_dump(),
            "shift": _shift_dict(current.shift),
            "pay_range": _pay_dict(current.pay_range),
            "requirements": [r.model_dump() for r in current.requirements],
            "application_close_date": current.application_close_date,
            "target_start_date": current.target_start_date,
            "employment_type": current.employment_type,
            "openings_count": current.openings_count,
            "internal_notes": current.internal_notes,
        }
        supplied = {
            "job_title": job_title,
            "work_location": work_location,
            "shift": shift,
            "pay_range": pay_range,
            "requirements": requirements,
            "application_close_date": application_close_date,
            "target_start_date": target_start_date,
            "employment_type": employment_type,
            "openings_count": openings_count,
            "internal_notes": internal_notes,
        }
        changed = []
        for key, value in supplied.items():
            if value is None:
                continue
            if merged[key] != value:
                merged[key] = value
                changed.append(key)
        if not changed:
            return _err(
                "no_op_amendment",
                "The supplied terms are identical to the current version; nothing to amend.",
                "requisition_reference",
            )
        payload, error = _validate_terms(
            self.config,
            merged["job_title"],
            merged["work_location"],
            merged["shift"],
            merged["pay_range"],
            merged["requirements"],
            merged["application_close_date"],
            merged["target_start_date"],
            merged["employment_type"],
            merged["openings_count"],
            merged["internal_notes"],
        )
        if error:
            return error
        now = _now_iso(self.config)
        new_number = req.current_version + 1
        version = RequisitionVersion(
            version=new_number,
            created_at=now,
            change_reason=change_reason,
            supersedes_version=req.current_version,
            **payload,
        )
        self.config.requisition_versions[_version_key(req.requisition_reference, new_number)] = version
        req.current_version = new_number
        req.updated_at = now
        _append_event(
            self.config,
            req.requisition_reference,
            "version_created",
            version=new_number,
            reason=change_reason,
            changed_fields=changed,
            peer_reference=f"{req.requisition_reference} v{new_number}",
        )
        latest_release = None
        if req.latest_release_reference:
            rel = self.config.board_releases.get(req.latest_release_reference)
            if rel is not None:
                latest_release = {
                    "release_reference": rel.release_reference,
                    "released_version": rel.released_version,
                    "status": rel.status,
                    "release_current": False,
                    "announcement_checked_version": rel.announcement_checked_version,
                }
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "current_version": req.current_version,
            "release_current": False,
            "accepting_applications": False,
            "current_terms": _terms_dict(version),
            "latest_release": latest_release,
            "changed_fields": changed,
        }

    @tool
    def release_requisition(
        self,
        requisition_reference: str,
        announcement_reference: str,
        announcement_checked_version: int,
        announcement_job_title: str,
        announcement_shift_start: str,
        announcement_shift_end: str,
        announcement_pay_min: float,
        announcement_pay_max: float,
    ) -> dict:
        """Promote the current version's public-safe terms to the candidate board.

        Args:
            requisition_reference: Open requisition to release, e.g. REQ-26-0142.
            announcement_reference: Opaque AnnouncementBoard reference, e.g. ANN-26-0088.
            announcement_checked_version: Requisition version the wording was read against;
                must equal current_version.
            announcement_job_title: Job title exactly as the announcement states it.
            announcement_shift_start: Shift start as the announcement states it, HH:MM local.
            announcement_shift_end: Shift end as the announcement states it, HH:MM local.
            announcement_pay_min: Lower pay bound as the announcement states it, in the
                requisition's unit.
            announcement_pay_max: Upper pay bound as the announcement states it, in the
                requisition's unit.

        Returns:
            {created, release, public_terms, requisition}. The release carries the public_terms
            payload OpeningBoard maps; a mismatch refuses and the employer must correct the
            announcement text first.
        """
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status in ("draft", "discarded", "closed", "filled_pending_start", "filled"):
            return _err(
                "invalid_status_transition",
                f"A {req.status} requisition cannot be released to the board.",
                "requisition_reference",
            )
        if not isinstance(announcement_reference, str) or not announcement_reference.strip():
            return _err(
                "announcement_reference_required",
                "announcement_reference is required.",
                "announcement_reference",
            )
        if isinstance(announcement_checked_version, bool) or not isinstance(
            announcement_checked_version, int
        ):
            return _err(
                "stale_announcement_check",
                "announcement_checked_version must be an integer version number.",
                "announcement_checked_version",
            )
        if announcement_checked_version != req.current_version:
            return _err(
                "stale_announcement_check",
                f"The announcement was checked against version {announcement_checked_version} but "
                f"the current version is {req.current_version}; re-read the announcement.",
                "announcement_checked_version",
            )
        version = _current_version(self.config, req)

        if req.latest_release_reference:
            existing = self.config.board_releases.get(req.latest_release_reference)
            if (
                existing is not None
                and existing.status == "current"
                and existing.released_version == req.current_version
                and existing.announcement_reference == announcement_reference
            ):
                return {
                    "created": False,
                    "release": _release_dict(existing),
                    "public_terms": _public_terms_dict(existing.public_terms),
                    "requisition": {
                        "requisition_reference": req.requisition_reference,
                        "status": req.status,
                        "current_version": req.current_version,
                        "release_current": True,
                        "accepting_applications": _accepting(self.config, req, version),
                    },
                }

        missing = []
        if not isinstance(announcement_job_title, str) or not announcement_job_title.strip():
            missing.append("job_title")
        if _parse_hhmm(announcement_shift_start) is None:
            missing.append("shift_start")
        if _parse_hhmm(announcement_shift_end) is None:
            missing.append("shift_end")
        for label, value in (("pay_min", announcement_pay_min), ("pay_max", announcement_pay_max)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                missing.append(label)
        if missing:
            return _err(
                "announcement_wording_incomplete",
                "The announcement wording is missing or malformed for: " + ", ".join(missing) + ".",
                "announcement_" + missing[0],
            )

        mismatched = []
        if announcement_job_title.strip() != version.job_title:
            mismatched.append("job_title")
        if announcement_shift_start != version.shift.start_local:
            mismatched.append("shift_start")
        if announcement_shift_end != version.shift.end_local:
            mismatched.append("shift_end")
        if float(announcement_pay_min) != version.pay_range.min:
            mismatched.append("pay_min")
        if float(announcement_pay_max) != version.pay_range.max:
            mismatched.append("pay_max")
        if mismatched:
            return _err(
                "announcement_mismatch",
                "Announcement wording does not match version "
                f"{req.current_version} ({', '.join(mismatched)}); ask the employer to correct the "
                "announcement, then re-check.",
                "announcement_" + mismatched[0],
            )

        now = _now_iso(self.config)
        local_today = _now_local_date(self.config)
        release_ref = _next_release_ref(self.config)
        previous = req.latest_release_reference
        public_terms = _build_public_terms(
            self.config, req, version, announcement_reference, local_today
        )
        release = BoardRelease(
            release_reference=release_ref,
            requisition_reference=req.requisition_reference,
            released_version=version.version,
            released_at=now,
            announcement_reference=announcement_reference,
            announcement_checked_version=announcement_checked_version,
            announcement_checked_at=now,
            announcement_check=AnnouncementCheck(matched=True, mismatched_fields=[]),
            status="current",
            superseded_by=None,
            public_terms=public_terms,
        )
        if previous:
            prior = self.config.board_releases.get(previous)
            if prior is not None:
                prior.status = "superseded"
                prior.superseded_by = release_ref
        self.config.board_releases[release_ref] = release
        req.latest_release_reference = release_ref
        req.updated_at = now
        _append_event(
            self.config,
            req.requisition_reference,
            "released",
            version=version.version,
            reason=None,
            changed_fields=["latest_release_reference", "release_current"],
            peer_reference=release_ref,
        )
        return {
            "created": True,
            "release": _release_dict(release),
            "public_terms": _public_terms_dict(public_terms),
            "requisition": {
                "requisition_reference": req.requisition_reference,
                "status": req.status,
                "current_version": req.current_version,
                "release_current": True,
                "accepting_applications": _accepting(self.config, req, version),
            },
        }

    @tool
    def hold_requisition(
        self,
        requisition_reference: str,
        reason: str,
        hold_from: str,
    ) -> dict:
        """Pause an open requisition; the board keeps showing it but accepts no applications.

        Args:
            requisition_reference: Open requisition to hold, e.g. REQ-26-0142.
            reason: Why the vacancy is paused.
            hold_from: Local America/Boise date the hold starts, YYYY-MM-DD; must not be after
                the desk's current local date.

        Returns:
            {requisition_reference, status, held_from, status_changed_at, release_current,
            accepting_applications, application_close_date, warning}. A hold never shifts the
            application window.
        """
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_reason", "reason is required.", "reason")
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status != "open":
            return _err(
                "invalid_status_transition",
                "Only an open requisition can be held.",
                "requisition_reference",
            )
        hold_d, error = _parse_date(hold_from, "hold_from")
        if error:
            return error
        today = _now_local_date(self.config)
        if hold_from > today:
            return _err(
                "invalid_hold_date",
                f"hold_from {hold_from} is after the desk's current local date {today}.",
                "hold_from",
            )
        version = _current_version(self.config, req)
        now = _now_iso(self.config)
        req.status = "on_hold"
        req.status_changed_at = now
        req.updated_at = now
        req.held_from = hold_from
        _append_event(
            self.config,
            req.requisition_reference,
            "held",
            version=req.current_version,
            reason=reason,
            changed_fields=["status", "held_from"],
        )
        out = {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "held_from": req.held_from,
            "status_changed_at": req.status_changed_at,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, version),
            "application_close_date": version.application_close_date,
        }
        if hold_from <= version.application_close_date:
            out["warning"] = "hold_spans_application_close_date"
        return out

    @tool
    def close_requisition(
        self,
        requisition_reference: str,
        close_reason: str,
        note: Optional[str] = None,
        closed_on: Optional[str] = None,
    ) -> dict:
        """Close a live requisition that will not be filled from the current round.

        Args:
            requisition_reference: Requisition to close.
            close_reason: application_window_closed | employer_withdrew | filled_elsewhere |
                duplicate | cancelled_by_agency.
            note: Free-text explanation stored on the closed event.
            closed_on: Local date the closure takes effect, YYYY-MM-DD; defaults to the desk's
                current local date and cannot be earlier than opened_on.

        Returns:
            {requisition_reference, status, status_changed_at, close_reason, closed_on,
            release_current, accepting_applications}. The latest release is left in place but
            nothing is accepted afterwards.
        """
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if close_reason not in CLOSE_REASON_CODES:
            return _err(
                "invalid_close_reason",
                "close_reason is not a recognised close reason.",
                "close_reason",
            )
        if note is not None and not isinstance(note, str):
            return _err("invalid_note", "note must be a string.", "note")
        if req.status not in ("open", "on_hold"):
            if req.status == "filled_pending_start":
                return _err(
                    "invalid_status_transition",
                    "A requisition awaiting start cannot be closed; record the placement "
                    "withdrawal first.",
                    "requisition_reference",
                )
            return _err(
                "invalid_status_transition",
                f"A {req.status} requisition cannot be closed.",
                "requisition_reference",
            )
        today = _now_local_date(self.config)
        if closed_on is None:
            closed_on = today
        else:
            _, error = _parse_date(closed_on, "closed_on")
            if error:
                return error
            if closed_on > today:
                return _err(
                    "invalid_close_date",
                    f"closed_on {closed_on} is after the desk's current local date {today}.",
                    "closed_on",
                )
        if req.opened_on and closed_on < req.opened_on:
            return _err(
                "invalid_close_date",
                f"closed_on {closed_on} is before the requisition opened on {req.opened_on}.",
                "closed_on",
            )
        version = _current_version(self.config, req)
        now = _now_iso(self.config)
        req.status = "closed"
        req.status_changed_at = now
        req.updated_at = now
        req.held_from = None
        _append_event(
            self.config,
            req.requisition_reference,
            "closed",
            version=req.current_version,
            reason=close_reason,
            changed_fields=["status"],
            peer_reference=None,
        )
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "status_changed_at": req.status_changed_at,
            "close_reason": close_reason,
            "closed_on": closed_on,
            "note": note,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, version),
        }

    # -- fill lifecycle -----------------------------------------------------

    @tool
    def record_fill(
        self,
        requisition_reference: str,
        requisition_version_used: int,
        offer_reference: str,
        placement_reference: str,
        candidate_reference: str,
        application_reference: str,
        start_date: str,
        pay_rate: float,
        pay_unit: str,
        currency: str,
        shift: Dict[str, str],
    ) -> dict:
        """Record the accepted-offer outcome reported by PlacementDesk as a fill notice.

        Args:
            requisition_reference: Requisition being filled, e.g. REQ-26-0142.
            requisition_version_used: Version the offer was issued against, e.g. 1.
            offer_reference: PlacementDesk offer reference, e.g. OFF-2071.
            placement_reference: PlacementDesk placement reference, e.g. PLC-903; must not
                appear on another fill notice.
            candidate_reference: OpeningBoard candidate reference.
            application_reference: OpeningBoard application reference, e.g. APP-3107.
            start_date: Agreed start date, YYYY-MM-DD; not before the requisition's opened_on.
            pay_rate: Accepted rate, e.g. 22.50, in pay_unit and inside the version's range.
            pay_unit: HOUR | YEAR; must equal the current version's pay unit.
            currency: Must be USD.
            shift: Placement shift {start_local, end_local}; compared with the version shift.

        Returns:
            {requisition_reference, status, current_version, release_current,
            accepting_applications, term_checks, fill_notice}. Shift and version mismatches are
            recorded in term_checks rather than refused.
        """
        for fname, value in (
            ("offer_reference", offer_reference),
            ("placement_reference", placement_reference),
            ("candidate_reference", candidate_reference),
            ("application_reference", application_reference),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_reference", f"{fname} is required.", fname)
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if req.status in ("draft", "discarded"):
            return _err(
                "invalid_status_transition",
                f"A {req.status} requisition cannot be filled.",
                "requisition_reference",
            )
        if _active_fill(self.config, req) is not None:
            return _err(
                "active_fill_exists",
                f"Requisition already carries an active fill notice "
                f"({req.latest_fill_reference}); withdraw it before recording another.",
                "requisition_reference",
            )
        if isinstance(requisition_version_used, bool) or not isinstance(requisition_version_used, int):
            return _err(
                "version_not_found",
                "requisition_version_used must be an integer version number.",
                "requisition_version_used",
            )
        used = self.config.requisition_versions.get(
            _version_key(req.requisition_reference, requisition_version_used)
        )
        if used is None:
            return _err(
                "version_not_found",
                "This requisition has no such version.",
                "requisition_version_used",
            )
        if currency != "USD":
            return _err("invalid_currency", "currency must be USD.", "currency")
        if pay_unit not in PAY_UNIT_CODES:
            return _err("invalid_pay_unit", "pay_unit must be HOUR or YEAR.", "pay_unit")
        current = _current_version(self.config, req)
        if pay_unit != current.pay_range.unit:
            return _err(
                "pay_unit_mismatch",
                f"pay_unit {pay_unit} differs from version {current.version}'s unit "
                f"{current.pay_range.unit}; units are never converted.",
                "pay_unit",
            )
        if isinstance(pay_rate, bool) or not isinstance(pay_rate, (int, float)):
            return _err("invalid_pay_rate", "pay_rate must be a number.", "pay_rate")
        rate = float(pay_rate)
        if rate != rate or rate in (float("inf"), float("-inf")):
            return _err("invalid_pay_rate", "pay_rate must be finite.", "pay_rate")
        if rate < current.pay_range.min or rate > current.pay_range.max:
            return _err(
                "pay_outside_range",
                f"pay_rate {rate:.2f} is outside version {current.version}'s "
                f"{current.pay_range.unit} range {current.pay_range.min:.2f}-"
                f"{current.pay_range.max:.2f}; correct the offer or amend the requisition.",
                "pay_rate",
            )
        if not isinstance(shift, dict):
            return _err("invalid_shift", "shift must be an object.", "shift")
        s_start = shift.get("start_local")
        s_end = shift.get("end_local")
        if _parse_hhmm(s_start) is None or _parse_hhmm(s_end) is None:
            return _err(
                "invalid_shift",
                "shift.start_local and shift.end_local must be HH:MM local times.",
                "shift",
            )
        _, error = _parse_date(start_date, "start_date")
        if error:
            return error
        if req.opened_on and start_date < req.opened_on:
            return _err(
                "invalid_start_date",
                f"start_date {start_date} is before the requisition opened on {req.opened_on}.",
                "start_date",
            )
        for existing in self.config.fill_notices.values():
            if existing.placement_reference == placement_reference:
                return _err(
                    "duplicate_placement_reference",
                    f"placement_reference {placement_reference} already appears on "
                    f"{existing.fill_reference}.",
                    "placement_reference",
                )

        pay_within_range = current.pay_range.min <= rate <= current.pay_range.max
        shift_matches = s_start == current.shift.start_local and s_end == current.shift.end_local
        version_is_current = requisition_version_used == current.version

        now = _now_iso(self.config)
        fill = FillNotice(
            fill_reference=_next_fill_ref(self.config),
            requisition_reference=req.requisition_reference,
            requisition_version_used=requisition_version_used,
            offer_reference=offer_reference,
            placement_reference=placement_reference,
            candidate_reference=candidate_reference,
            application_reference=application_reference,
            start_date=start_date,
            pay_rate=rate,
            pay_unit=pay_unit,
            currency="USD",
            shift=Shift(
                start_local=s_start,
                end_local=s_end,
                days=current.shift.days,
                timezone=current.shift.timezone,
                overnight=s_end <= s_start,
            ),
            recorded_at=now,
            status="recorded",
        )
        self.config.fill_notices[fill.fill_reference] = fill
        req.latest_fill_reference = fill.fill_reference
        req.status = "filled_pending_start"
        req.status_changed_at = now
        req.updated_at = now
        _append_event(
            self.config,
            req.requisition_reference,
            "fill_recorded",
            version=requisition_version_used,
            reason=None,
            changed_fields=["status", "latest_fill_reference"],
            peer_reference=fill.fill_reference,
        )
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "current_version": req.current_version,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, current),
            "term_checks": {
                "pay_within_range": pay_within_range,
                "shift_matches_version": shift_matches,
                "version_is_current": version_is_current,
            },
            "fill_notice": _fill_dict(fill),
        }

    @tool
    def record_placement_withdrawal(
        self,
        requisition_reference: str,
        placement_reference: str,
        offer_reference: str,
        reason: str,
        withdrawn_on: str,
        notice_reference: str,
        new_application_close_date: Optional[str] = None,
    ) -> dict:
        """Record PlacementDesk's withdrawal notice, retire the fill notice and reopen.

        Args:
            requisition_reference: Requisition at filled_pending_start, e.g. REQ-26-0142.
            placement_reference: Placement reference from the notice, e.g. PLC-903; must match
                the active fill notice.
            offer_reference: Offer reference from the notice, e.g. OFF-2071.
            reason: offer_withdrawn_by_employer | candidate_withdrew_acceptance |
                terms_no_longer_match | recorded_in_error.
            withdrawn_on: Local date the withdrawal took effect, YYYY-MM-DD; not before the
                fill was recorded.
            notice_reference: Opaque peer notice identifier for reconciliation.
            new_application_close_date: Extended application_close_date, YYYY-MM-DD; required
                once the old window has passed, and then creates a new version.

        Returns:
            {requisition_reference, status, opened_on, current_version, release_current,
            accepting_applications, withdrawal, fill_notice, next_step}. The withdrawn notice
            stays readable.
        """
        for fname, value in (
            ("placement_reference", placement_reference),
            ("offer_reference", offer_reference),
            ("notice_reference", notice_reference),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_reference", f"{fname} is required.", fname)
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        if reason not in WITHDRAWAL_REASON_CODES:
            return _err(
                "invalid_withdrawal_reason",
                "reason is not a recognised withdrawal reason.",
                "reason",
            )
        fill = _active_fill(self.config, req)
        if req.status != "filled_pending_start" or fill is None:
            return _err(
                "no_active_fill",
                "This requisition has no active fill notice to withdraw.",
                "requisition_reference",
            )
        if fill.placement_reference != placement_reference or fill.offer_reference != offer_reference:
            return _err(
                "fill_mismatch",
                f"The active fill notice {fill.fill_reference} cites placement "
                f"{fill.placement_reference} and offer {fill.offer_reference}; the notice must "
                "match it.",
                "placement_reference",
            )
        _, error = _parse_date(withdrawn_on, "withdrawn_on")
        if error:
            return error
        fill_local_date = _to_local_iso(fill.recorded_at)[:10]
        if withdrawn_on < fill_local_date:
            return _err(
                "invalid_withdrawal_date",
                f"withdrawn_on {withdrawn_on} is before the fill was recorded on "
                f"{fill_local_date}.",
                "withdrawn_on",
            )
        today = _now_local_date(self.config)
        current = _current_version(self.config, req)
        extended_to = None
        new_version = None
        if new_application_close_date is not None:
            _, error = _parse_date(new_application_close_date, "new_application_close_date")
            if error:
                return error
            if new_application_close_date < today:
                return _err(
                    "invalid_close_date",
                    f"new_application_close_date {new_application_close_date} is before the "
                    f"desk's current local date {today}.",
                    "new_application_close_date",
                )
            if new_application_close_date != current.application_close_date:
                target = current.target_start_date
                if target < new_application_close_date:
                    target = new_application_close_date
                new_version = RequisitionVersion(
                    version=current.version + 1,
                    created_at=_now_iso(self.config),
                    change_reason=(
                        "Application window extended to "
                        f"{new_application_close_date} after placement withdrawal."
                    ),
                    supersedes_version=current.version,
                    job_title=current.job_title,
                    work_location=current.work_location.model_copy(),
                    shift=current.shift.model_copy(),
                    pay_range=current.pay_range.model_copy(),
                    requirements=[r.model_copy() for r in current.requirements],
                    application_close_date=new_application_close_date,
                    target_start_date=target,
                    openings_count=current.openings_count,
                    employment_type=current.employment_type,
                    internal_notes=current.internal_notes,
                )
                extended_to = new_application_close_date
        if extended_to is None and today > current.application_close_date:
            return _err(
                "application_window_closed",
                f"The application window closed on {current.application_close_date}; supply "
                "new_application_close_date to extend it with a new version.",
                "new_application_close_date",
            )

        now = _now_iso(self.config)
        withdrawal = FillWithdrawal(
            withdrawal_reference=_next_withdrawal_ref(self.config),
            fill_reference=fill.fill_reference,
            placement_reference=fill.placement_reference,
            offer_reference=fill.offer_reference,
            reason=reason,
            withdrawn_on=withdrawn_on,
            received_at=now,
            notice_reference=notice_reference,
            reopened_requisition_to="open",
            close_date_extended_to=extended_to,
        )
        self.config.fill_withdrawals[withdrawal.withdrawal_reference] = withdrawal
        fill.status = "withdrawn"
        fill.withdrawn_on = withdrawn_on
        fill.withdrawal_reference = withdrawal.withdrawal_reference
        if new_version is not None:
            self.config.requisition_versions[
                _version_key(req.requisition_reference, new_version.version)
            ] = new_version
            req.current_version = new_version.version
        req.status = "open"
        req.status_changed_at = now
        req.updated_at = now
        req.opened_on = today
        req.held_from = None
        _append_event(
            self.config,
            req.requisition_reference,
            "fill_withdrawn",
            version=fill.requisition_version_used,
            reason=reason,
            changed_fields=["fill_notice.status"],
            peer_reference=withdrawal.withdrawal_reference,
        )
        _append_event(
            self.config,
            req.requisition_reference,
            "reopened",
            version=req.current_version,
            reason=reason,
            changed_fields=["status", "opened_on"],
            peer_reference=withdrawal.notice_reference,
        )
        active_version = _current_version(self.config, req)
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "opened_on": req.opened_on,
            "current_version": req.current_version,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, active_version),
            "withdrawal": _withdrawal_dict(withdrawal),
            "fill_notice": _fill_dict(fill),
            "next_step": (
                "Requisition is open again; record the corrected or replacement fill when "
                "PlacementDesk reports one."
                if extended_to is None
                else "Requisition is open again with a new version; re-check the announcement and "
                "release_requisition before the board accepts applications."
            ),
        }

    @tool
    def confirm_start(
        self,
        requisition_reference: str,
        employee_reference: str,
        started_on: str,
    ) -> dict:
        """Record that the hire actually started, attaching the StaffRecords employee reference.

        Args:
            requisition_reference: Requisition at filled_pending_start, e.g. REQ-26-0142.
            employee_reference: StaffRecords employee reference, e.g. EMP-4416; unique across
                fills.
            started_on: Local date the employee started, YYYY-MM-DD; not before the recorded
                start_date and not after the desk's current local date.

        Returns:
            {requisition_reference, status, status_changed_at, release_current,
            accepting_applications, fill_notice} with the completed notice carrying
            employee_reference and confirmed_on.
        """
        if not isinstance(employee_reference, str) or not employee_reference.strip():
            return _err(
                "invalid_employee_reference",
                "employee_reference is required.",
                "employee_reference",
            )
        req, error = self._get_requisition(requisition_reference)
        if error:
            return error
        fill = _active_fill(self.config, req)
        if req.status != "filled_pending_start" or fill is None:
            return _err(
                "invalid_status_transition",
                "Only a requisition awaiting start with an active fill notice can be confirmed.",
                "requisition_reference",
            )
        _, error = _parse_date(started_on, "started_on")
        if error:
            return error
        today = _now_local_date(self.config)
        if started_on < fill.start_date:
            return _err(
                "invalid_start_date",
                f"started_on {started_on} is before the recorded start_date {fill.start_date}.",
                "started_on",
            )
        if started_on > today:
            return _err(
                "start_in_future",
                f"A start on {started_on} cannot be confirmed before that date; today is {today}.",
                "started_on",
            )
        for existing in self.config.fill_notices.values():
            if existing.fill_reference == fill.fill_reference:
                continue
            if existing.employee_reference == employee_reference:
                return _err(
                    "duplicate_employee_reference",
                    f"employee_reference {employee_reference} already appears on "
                    f"{existing.fill_reference}.",
                    "employee_reference",
                )
        now = _now_iso(self.config)
        fill.employee_reference = employee_reference
        fill.confirmed_on = started_on
        req.status = "filled"
        req.status_changed_at = now
        req.updated_at = now
        version = _current_version(self.config, req)
        _append_event(
            self.config,
            req.requisition_reference,
            "start_confirmed",
            version=fill.requisition_version_used,
            reason=None,
            changed_fields=["status", "fill_notice.employee_reference"],
            peer_reference=employee_reference,
        )
        return {
            "requisition_reference": req.requisition_reference,
            "status": req.status,
            "status_changed_at": req.status_changed_at,
            "release_current": _release_is_current(self.config, req),
            "accepting_applications": _accepting(self.config, req, version),
            "fill_notice": _fill_dict(fill),
        }

    @tool
    def save_employer_contact(
        self,
        employer_reference: str,
        role: str,
        name: str,
        email: str,
        phone: str,
        replace_existing: bool = False,
    ) -> dict:
        """Add or correct the named person at an employer for one contact role.

        Args:
            employer_reference: Employer account, e.g. ER-26-0003; must be active.
            role: account_owner | hiring_manager | hr_onboarding | hiring_communications.
            name: Contact's full name.
            email: Business email address.
            phone: Business phone number.
            replace_existing: When true and an active contact already holds the role, that
                contact is superseded by this one. Defaults to false.

        Returns:
            {contact, superseded_contact}. Superseded contacts stay readable through
            get_employer with include_superseded_contacts true; contact details never reach
            public_terms.
        """
        if not isinstance(employer_reference, str) or not employer_reference:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        emp = self.config.employers.get(employer_reference)
        if emp is None:
            return _err("employer_not_found", "No employer account with that reference.", "employer_reference")
        if emp.account_status != "active":
            return _err(
                "employer_inactive",
                f"Employer {employer_reference} is inactive; a new contact needs an active account.",
                "employer_reference",
            )
        if role not in CONTACT_ROLE_CODES:
            return _err(
                "invalid_contact_role",
                "role is not a recognised contact role.",
                "role",
            )
        if not isinstance(name, str) or not name.strip():
            return _err("invalid_name", "name must not be blank.", "name")
        if not isinstance(email, str) or not email.strip():
            return _err("invalid_email", "email must not be blank.", "email")
        local_part, _, domain = email.partition("@")
        if (
            not local_part
            or not domain
            or "@" in domain
            or any(ch.isspace() for ch in email)
            or "." not in domain
            or domain.startswith(".")
            or domain.endswith(".")
        ):
            return _err("invalid_email", "email must be a valid business email address.", "email")
        if not isinstance(phone, str) or not phone.strip():
            return _err("invalid_phone", "phone must not be blank.", "phone")
        if not isinstance(replace_existing, bool):
            return _err(
                "invalid_argument",
                "replace_existing must be a boolean.",
                "replace_existing",
            )
        holders = [
            c for c in self.config.employer_contacts.values()
            if c.employer_reference == employer_reference and c.role == role and c.active
        ]
        if holders and not replace_existing:
            return _err(
                "contact_role_occupied",
                f"An active {role} contact already exists; pass replace_existing true to "
                "supersede it.",
                "replace_existing",
            )
        now = _now_iso(self.config)
        new_ref = _next_contact_ref(self.config)
        contact = EmployerContact(
            contact_reference=new_ref,
            employer_reference=employer_reference,
            role=role,
            name=name,
            email=email,
            phone=phone,
            active=True,
        )
        superseded = None
        for holder in holders:
            holder.active = False
            holder.superseded_by = new_ref
            holder.superseded_at = now
            superseded = _contact_dict(holder)
        self.config.employer_contacts[new_ref] = contact
        if role == "account_owner":
            emp.primary_contact_reference = new_ref
        out = {"contact": _contact_dict(contact)}
        if superseded is not None:
            out["superseded_contact"] = superseded
        return out


TOOL_CLASS = RequisitionDesk
