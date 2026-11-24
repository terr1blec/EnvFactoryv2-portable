"""WillowTherapyServices — contracted related-services therapy practice for Cedar Valley schools.

State module plus the public tool surface: imports district service authorizations and
fiscal-agent remittance advices, schedules and documents therapy sessions, exports
versioned session documentation to the district and derived encounter claims to the
Medicaid fiscal agent.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Vocabulary
# --------------------------------------------------------------------------- #

SERVICE_TYPES = ("SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING")
SCHOOL_CODES = ("CV-LINCOLN", "CV-HOLMES", "CV-WEST")
ATTENDANCE_VALUES = ("PRESENT", "ABSENT", "MAKEUP")
DENIAL_REASONS = ("SUPERSEDED_AUTHORIZATION", "NOT_ENROLLED", "OUTSIDE_AUTHORIZATION")
PROCEDURE_CODES = ("92507", "92508", "97110")

AUTH_WIRE_FIELDS = [
    "authorization_id",
    "version",
    "supersedes_version",
    "student_ref",
    "iep_id",
    "authorizing_report_id",
    "authorizing_report_version",
    "service_type",
    "minutes_per_week",
    "group_size",
    "start_date",
    "end_date",
    "school_code",
    "rendering_provider_id",
    "status",
]

SESSION_WIRE_FIELDS = [
    "session_id",
    "version",
    "supersedes_version",
    "authorization_id",
    "authorization_version",
    "student_ref",
    "service_type",
    "session_date",
    "minutes_delivered",
    "attendance",
    "group_size",
    "provider_id",
    "note_summary",
    "status",
]

CLAIM_WIRE_FIELDS = [
    "claim_id",
    "version",
    "supersedes_version",
    "session_id",
    "session_version",
    "student_medicaid_id",
    "provider_id",
    "service_type",
    "service_date",
    "minutes_billed",
    "procedure_code",
    "charge_amount",
    "currency",
    "status",
]

REMIT_WIRE_FIELDS = [
    "remittance_id",
    "version",
    "supersedes_version",
    "claim_id",
    "claim_version",
    "student_medicaid_id",
    "paid_amount",
    "currency",
    "claim_status",
    "denial_reason",
    "paid_on",
    "status",
]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# Sentinel distinguishing an omitted optional argument from an explicit null.
_UNSET = "\u0000__keep_existing__\u0000"


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class ReceivedServiceAuthorization(BaseModel):
    """Verbatim copy of one district service-authorization wire version."""

    authorization_id: str = Field(
        default="",
        description="District business identifier, identical across all versions, e.g. AUTH-2026-0102.",
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; the highest version received is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately preceding version of the same authorization_id; null only at version 1.",
    )
    student_ref: str = Field(default="", description="Student display reference, e.g. STU-107455.")
    iep_id: str = Field(default="", description="District IEP identifier, e.g. IEP-2026-107455.")
    authorizing_report_id: str = Field(
        default="",
        description="Evaluation report identifier the IEP team relied on; stored verbatim, never re-derived.",
    )
    authorizing_report_version: int = Field(
        default=1, ge=1, description="Integer version of that evaluation report."
    )
    service_type: Literal[
        "SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"
    ] = Field(default="SPEECH", description="Service the district authorizes.")
    minutes_per_week: int = Field(
        default=0,
        ge=0,
        description="Integer authorized minutes per week, kept as district authority context.",
    )
    group_size: int = Field(default=1, ge=1, description="Integer authorized group size.")
    start_date: str = Field(
        default="", description="Inclusive America/Chicago start date of the authorization window."
    )
    end_date: str = Field(
        default="", description="Inclusive America/Chicago end date of the authorization window."
    )
    school_code: Literal["CV-LINCOLN", "CV-HOLMES", "CV-WEST"] = Field(
        default="CV-LINCOLN", description="Cedar Valley school where the service is rendered."
    )
    rendering_provider_id: str = Field(
        default="", description="Provider authorized to render the service, e.g. PRV-2241."
    )
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(
        default="ACTIVE",
        description="ACTIVE authorizes new sessions; WITHDRAWN stops new sessions and new submitted claims.",
    )
    current: bool = Field(
        default=True,
        description="Local derived overlay: true only for the highest version received for this authorization_id.",
    )


class StudentServiceRoster(BaseModel):
    """Local mapping from session student_ref to the student_medicaid_id used on claims."""

    student_ref: str = Field(default="", description="Student display reference, e.g. STU-107455.")
    student_medicaid_id: str = Field(
        default="", description="Medicaid identifier used on encounter claims, e.g. IA-88213007."
    )


class Provider(BaseModel):
    """Local staff roster entry used to validate the rendering clinician."""

    provider_id: str = Field(default="", description="Shared display reference, e.g. PRV-2241.")
    name: str = Field(default="", description="Clinician display name.")
    discipline: str = Field(default="", description="Clinical discipline label.")
    service_types: List[
        Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"]
    ] = Field(default_factory=list, description="Service types this clinician may render.")
    active: bool = Field(default=True, description="Inactive clinicians cannot be scheduled.")


class ProcedureRate(BaseModel):
    """Local contracted procedure and per-minute rate catalog used to derive claims."""

    procedure_code: Literal["92507", "92508", "97110"] = Field(
        default="92507", description="Contracted CPT procedure code."
    )
    description: str = Field(default="", description="Short local descriptor of the procedure.")
    service_types: List[
        Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"]
    ] = Field(default_factory=list, description="Service types to which the code applies.")
    group_rule: Literal["INDIVIDUAL_ONLY", "GROUP_ONLY"] = Field(
        default="INDIVIDUAL_ONLY", description="Whether the code bills one student or a group."
    )
    rate_per_minute: float = Field(
        default=0.0,
        ge=0.0,
        description="Local contracted USD rate per delivered minute, used only to derive charge_amount.",
    )


class ScheduledSession(BaseModel):
    """Local planned / documented / exported / abandoned therapy session aggregate."""

    scheduled_session_id: str = Field(
        default="", description="Local identifier generated by schedule_session, e.g. SCH-2026-0001."
    )
    session_id: Optional[str] = Field(
        default=None,
        description="Business session identifier assigned at document_session, e.g. SES-2026-40001; null before documentation.",
    )
    student_ref: str = Field(default="", description="Student display reference.")
    service_type: Literal[
        "SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"
    ] = Field(default="SPEECH", description="Service type delivered.")
    session_date: str = Field(default="", description="America/Chicago calendar date of the session.")
    start_time: str = Field(default="", description="America/Chicago local HH:MM start time.")
    planned_minutes: int = Field(default=0, ge=0, description="Integer planned minutes.")
    provider_id: str = Field(default="", description="Rendering provider identifier.")
    authorization_id: str = Field(default="", description="Received authorization business identifier.")
    authorization_version: int = Field(default=1, ge=1, description="Received authorization version relied on.")
    group_size: Optional[int] = Field(default=None, description="Integer group size; null until documented.")
    attendance: Optional[Literal["PRESENT", "ABSENT", "MAKEUP"]] = Field(
        default=None, description="Attendance outcome; null until documented."
    )
    minutes_delivered: Optional[int] = Field(
        default=None, description="Integer skilled minutes actually delivered; 0 for ABSENT."
    )
    note_summary: Optional[str] = Field(
        default=None, description="Clinical narrative, or null when none was written."
    )
    documentation_state: Literal["SCHEDULED", "DRAFT", "EXPORTED", "ABANDONED"] = Field(
        default="SCHEDULED", description="Local documentation state of the session."
    )
    current_version: int = Field(
        default=0, ge=0, description="Highest exported session version, or 0 if no export."
    )


class SessionDocumentation(BaseModel):
    """Immutable versioned session-documentation wire exported to the district."""

    session_id: str = Field(default="", description="Session business identifier; fixed across all versions.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version of the same session_id; null only at version 1."
    )
    authorization_id: str = Field(default="", description="Received authorization identifier relied on.")
    authorization_version: int = Field(default=1, ge=1, description="Received authorization version relied on.")
    student_ref: str = Field(default="", description="Student display reference; fixed across correction versions.")
    service_type: Literal[
        "SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"
    ] = Field(default="SPEECH", description="Service type documented.")
    session_date: str = Field(default="", description="America/Chicago session date; fixed across correction versions.")
    minutes_delivered: int = Field(default=0, ge=0, description="Integer delivered minutes; 0 in a VOID version.")
    attendance: Literal["PRESENT", "ABSENT", "MAKEUP"] = Field(
        default="PRESENT", description="Attendance outcome documented for the session."
    )
    group_size: int = Field(default=1, ge=1, description="Integer group size of the delivered session.")
    provider_id: str = Field(default="", description="Rendering provider identifier.")
    note_summary: Optional[str] = Field(
        default=None, description="Clinical narrative; travels only on the district session wire."
    )
    status: Literal["FINAL", "VOID"] = Field(
        default="FINAL", description="FINAL documents the session; VOID is terminal with 0 minutes."
    )


class EncounterClaim(BaseModel):
    """Versioned derived encounter claim wire exported to the Medicaid fiscal agent."""

    claim_id: str = Field(default="", description="Claim business identifier; fixed across all versions.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version of the same claim_id; null only at version 1."
    )
    session_id: str = Field(default="", description="Source session business identifier.")
    session_version: int = Field(default=1, ge=1, description="Specific session-documentation version billed.")
    student_medicaid_id: str = Field(
        default="", description="Medicaid identifier resolved from the local roster."
    )
    provider_id: str = Field(default="", description="Rendering provider identifier from the session version.")
    service_type: Literal[
        "SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"
    ] = Field(default="SPEECH", description="Service type from the session version.")
    service_date: str = Field(default="", description="America/Chicago service date copied from the session version.")
    minutes_billed: int = Field(
        default=0, ge=0, description="Integer equal to the source session version's minutes_delivered; 0 in a VOID version."
    )
    procedure_code: Literal["92507", "92508", "97110"] = Field(
        default="92507", description="Derived contracted CPT code."
    )
    charge_amount: float = Field(
        default=0.0, ge=0.0, description="Derived USD charge at cent precision; 0.00 in a VOID version."
    )
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    status: Literal["SUBMITTED", "VOID"] = Field(
        default="SUBMITTED", description="SUBMITTED bills the session; VOID is terminal with 0 minutes and 0.00 charge."
    )


class ReceivedRemittanceAdvice(BaseModel):
    """Verbatim fiscal-agent remittance advice version."""

    remittance_id: str = Field(default="", description="Payer business identifier; same across versions.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version received is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version of the same remittance_id; null only at version 1."
    )
    claim_id: str = Field(default="", description="Claim identifier named by the payer.")
    claim_version: int = Field(default=1, ge=1, description="Claim version named by the payer.")
    student_medicaid_id: str = Field(default="", description="Medicaid identifier echoed by the payer.")
    paid_amount: float = Field(default=0.0, ge=0.0, description="USD amount at cent precision; 0.0 for DENIED.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    claim_status: Literal["PAID", "DENIED", "PENDING"] = Field(
        default="PENDING", description="Payer outcome for the named claim version."
    )
    denial_reason: Optional[
        Literal["SUPERSEDED_AUTHORIZATION", "NOT_ENROLLED", "OUTSIDE_AUTHORIZATION"]
    ] = Field(default=None, description="Denial reason when DENIED; null otherwise.")
    paid_on: str = Field(default="", description="America/Chicago payment or remittance date.")
    status: Literal["FINAL"] = Field(default="FINAL", description="Remittance advices are always FINAL.")
    current: bool = Field(
        default=True,
        description="Local derived overlay: true only for the highest version received for this remittance_id.",
    )
    matched_claim: bool = Field(
        default=False,
        description="Local overlay snapshot: the named claim_id and claim_version existed locally at import.",
    )
    claim_current: bool = Field(
        default=False,
        description="Local overlay snapshot: the named claim version was the current claim version at import.",
    )


def _default_authorizations() -> Dict[str, ReceivedServiceAuthorization]:
    return {
        "AUTH-2026-0102#1": ReceivedServiceAuthorization(
            authorization_id="AUTH-2026-0102",
            version=1,
            supersedes_version=None,
            student_ref="STU-107455",
            iep_id="IEP-2026-107455",
            authorizing_report_id="EVR-2025-0913",
            authorizing_report_version=2,
            service_type="SPEECH",
            minutes_per_week=60,
            group_size=3,
            start_date="2026-09-08",
            end_date="2027-06-04",
            school_code="CV-HOLMES",
            rendering_provider_id="PRV-2241",
            status="ACTIVE",
            current=True,
        )
    }


def _default_enrollments() -> Dict[str, StudentServiceRoster]:
    return {
        "STU-107455": StudentServiceRoster(
            student_ref="STU-107455", student_medicaid_id="IA-88213007"
        ),
        "STU-108821": StudentServiceRoster(
            student_ref="STU-108821", student_medicaid_id="IA-88213112"
        ),
    }


def _default_providers() -> Dict[str, Provider]:
    return {
        "PRV-2241": Provider(
            provider_id="PRV-2241",
            name="J. Patel",
            discipline="Speech-language pathology",
            service_types=["SPEECH"],
            active=True,
        ),
        "PRV-2246": Provider(
            provider_id="PRV-2246",
            name="L. Nguyen",
            discipline="Occupational therapy",
            service_types=["OCCUPATIONAL_THERAPY"],
            active=True,
        ),
    }


def _default_rates() -> Dict[str, ProcedureRate]:
    return {
        "92507": ProcedureRate(
            procedure_code="92507",
            description="Speech/language treatment, individual",
            service_types=["SPEECH"],
            group_rule="INDIVIDUAL_ONLY",
            rate_per_minute=2.50,
        ),
        "92508": ProcedureRate(
            procedure_code="92508",
            description="Speech/language treatment, group (2 or more students)",
            service_types=["SPEECH"],
            group_rule="GROUP_ONLY",
            rate_per_minute=1.25,
        ),
        "97110": ProcedureRate(
            procedure_code="97110",
            description="Therapeutic exercises, individual",
            service_types=["OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY"],
            group_rule="INDIVIDUAL_ONLY",
            rate_per_minute=2.00,
        ),
    }


class MainModel(BaseModel):
    """Complete WillowTherapyServices state."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="ISO 8601 UTC instant the environment reads 'now' from; advanced by the runtime.",
    )
    authorizations: Dict[str, ReceivedServiceAuthorization] = Field(
        default_factory=_default_authorizations,
        description="Received district service authorizations, keyed by '<authorization_id>#<version>'.",
    )
    enrollments: Dict[str, StudentServiceRoster] = Field(
        default_factory=_default_enrollments,
        description="Local student_ref to student_medicaid_id roster, keyed by student_ref.",
    )
    providers: Dict[str, Provider] = Field(
        default_factory=_default_providers,
        description="Local clinician roster, keyed by provider_id.",
    )
    procedure_rates: Dict[str, ProcedureRate] = Field(
        default_factory=_default_rates,
        description="Local contracted procedure/rate catalog, keyed by procedure_code.",
    )
    sessions: Dict[str, ScheduledSession] = Field(
        default_factory=dict,
        description="Local session aggregates, keyed by scheduled_session_id.",
    )
    session_documents: Dict[str, SessionDocumentation] = Field(
        default_factory=dict,
        description="Exported session-documentation versions, keyed by '<session_id>#<version>'.",
    )
    claims: Dict[str, EncounterClaim] = Field(
        default_factory=dict,
        description="Exported encounter-claim versions, keyed by '<claim_id>#<version>'.",
    )
    remittances: Dict[str, ReceivedRemittanceAdvice] = Field(
        default_factory=dict,
        description="Received remittance advice versions, keyed by '<remittance_id>#<version>'.",
    )
    scheduled_session_seq: int = Field(
        default=0, ge=0, description="Last local scheduled_session_id number issued by the runtime."
    )
    session_seq: int = Field(
        default=0, ge=0, description="Last session business-ID number issued by the runtime."
    )
    claim_seq: int = Field(
        default=0, ge=0, description="Last claim business-ID number issued by the runtime."
    )


DATABASE_SCHEMA = [
    ReceivedServiceAuthorization,
    StudentServiceRoster,
    Provider,
    ProcedureRate,
    ScheduledSession,
    SessionDocumentation,
    EncounterClaim,
    ReceivedRemittanceAdvice,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/authorizations",
        "/enrollments",
        "/providers",
        "/procedure_rates",
        "/sessions",
        "/session_documents",
        "/claims",
        "/remittances",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/scheduled_session_seq",
        "/session_seq",
        "/claim_seq",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or DATE_RE.match(value) is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _is_hhmm(value) -> bool:
    return isinstance(value, str) and HHMM_RE.match(value) is not None


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_offset_hours(utc_naive: datetime) -> int:
    year = utc_naive.year
    dst_start_utc = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time()) + timedelta(hours=8)
    dst_end_utc = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time()) + timedelta(hours=7)
    if dst_start_utc <= utc_naive < dst_end_utc:
        return -5
    return -6


def _wire_of(row: dict, fields: List[str]) -> dict:
    return {field: (row or {}).get(field) for field in fields}


def _documented_values(row: dict) -> dict:
    """Documented session fields only: version identity is excluded from change detection."""
    values = _wire_of(row, SESSION_WIRE_FIELDS)
    values.pop("version", None)
    values.pop("supersedes_version", None)
    return values


def _money(minutes: int, rate_per_minute: float) -> float:
    amount = (Decimal(str(rate_per_minute)) * Decimal(int(minutes))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return float(amount)


def _is_cent_amount(value) -> bool:
    if not _is_number(value) or value < 0:
        return False
    dec = Decimal(str(value))
    return dec == dec.quantize(Decimal("0.01"))


def _check_current_flags(rows: Dict[str, dict], id_field: str, label: str) -> None:
    groups: Dict[str, List[int]] = {}
    for key, row in rows.items():
        groups.setdefault(str(row.get(id_field)), []).append(int(row.get("version") or 0))
    for business_id, versions in groups.items():
        top = max(versions)
        for key, row in rows.items():
            if str(row.get(id_field)) != business_id:
                continue
            expected = int(row.get("version") or 0) == top
            if bool(row.get("current")) is not expected:
                raise ValueError(
                    f"{label} {key}: current must be {expected} because version {top} is the highest "
                    f"version received for {business_id}"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored Seed/Advance state. Never mutates its inputs."""
    before = before or {}
    after = after or {}
    auths = after.get("authorizations", {}) or {}
    sessions = after.get("sessions", {}) or {}
    docs = after.get("session_documents", {}) or {}
    claims = after.get("claims", {}) or {}
    remits = after.get("remittances", {}) or {}
    providers = after.get("providers", {}) or {}

    for key, row in auths.items():
        if f"{row.get('authorization_id')}#{row.get('version')}" != key:
            raise ValueError(
                f"authorization {key}: storage key must be '<authorization_id>#<version>' for "
                f"{row.get('authorization_id')} version {row.get('version')}"
            )
        version = int(row.get("version") or 0)
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(f"authorization {key}: supersedes_version must be null at version 1, got {supersedes}")
        if version > 1 and supersedes != version - 1:
            raise ValueError(f"authorization {key}: supersedes_version must be {version - 1}, got {supersedes}")
        start, end = _parse_date(row.get("start_date")), _parse_date(row.get("end_date"))
        if start is None or end is None or end < start:
            raise ValueError(
                f"authorization {key}: window {row.get('start_date')}..{row.get('end_date')} is not a valid "
                f"inclusive date range"
            )
        provider = providers.get(row.get("rendering_provider_id"))
        if provider is None:
            raise ValueError(
                f"authorization {key}: rendering_provider_id {row.get('rendering_provider_id')} is not on the "
                f"provider roster"
            )
        if row.get("service_type") not in (provider.get("service_types") or []):
            raise ValueError(
                f"authorization {key}: provider {row.get('rendering_provider_id')} does not render "
                f"{row.get('service_type')}"
            )
    _check_current_flags(auths, "authorization_id", "authorization")

    for key, row in sessions.items():
        if row.get("scheduled_session_id") != key:
            raise ValueError(f"session {key}: scheduled_session_id must equal its storage key")
        auth_key = f"{row.get('authorization_id')}#{row.get('authorization_version')}"
        if auth_key not in auths:
            raise ValueError(
                f"session {key}: authorization {auth_key} relied on by the session has not been received"
            )
        if row.get("documentation_state") == "EXPORTED":
            session_id = row.get("session_id")
            if not session_id:
                raise ValueError(f"session {key}: state EXPORTED requires a session_id")
            versions = [int(d.get("version") or 0) for d in docs.values() if d.get("session_id") == session_id]
            top = max(versions) if versions else 0
            if int(row.get("current_version") or 0) != top:
                raise ValueError(
                    f"session {key}: current_version must be {top} for session_id {session_id}, "
                    f"got {row.get('current_version')}"
                )

    for key, row in docs.items():
        session_id = row.get("session_id")
        version = int(row.get("version") or 0)
        if f"{session_id}#{version}" != key:
            raise ValueError(f"session documentation {key}: storage key must be '<session_id>#<version>'")
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(f"session documentation {key}: supersedes_version must be null at version 1")
        if version > 1 and supersedes != version - 1:
            raise ValueError(f"session documentation {key}: supersedes_version must be {version - 1}")
        owners = [s for s in sessions.values() if s.get("session_id") == session_id]
        if not owners:
            raise ValueError(
                f"session documentation {key}: no local session carries session_id {session_id}"
            )
        owner = owners[0]
        if row.get("student_ref") != owner.get("student_ref"):
            raise ValueError(
                f"session documentation {key}: student_ref must stay {owner.get('student_ref')}, "
                f"got {row.get('student_ref')}"
            )
        if row.get("session_date") != owner.get("session_date"):
            raise ValueError(
                f"session documentation {key}: session_date must stay {owner.get('session_date')}, "
                f"got {row.get('session_date')}"
            )
        if version > 1:
            previous = docs.get(f"{session_id}#{version - 1}")
            if previous is None:
                raise ValueError(f"session documentation {key}: version {version - 1} must be present")
            if previous.get("status") == "VOID":
                raise ValueError(
                    f"session documentation {key}: version {version - 1} is a terminal VOID; no later version "
                    f"is accepted, document a new session_id instead"
                )
            for fixed in ("student_ref", "session_date"):
                if previous.get(fixed) != row.get(fixed):
                    raise ValueError(
                        f"session documentation {key}: {fixed} is fixed across versions and must stay "
                        f"{previous.get(fixed)}, got {row.get(fixed)}"
                    )
        if row.get("status") == "VOID" and int(row.get("minutes_delivered") or 0) != 0:
            raise ValueError(f"session documentation {key}: a VOID version must carry minutes_delivered 0")

    for key, row in claims.items():
        claim_id = row.get("claim_id")
        version = int(row.get("version") or 0)
        if f"{claim_id}#{version}" != key:
            raise ValueError(f"encounter claim {key}: storage key must be '<claim_id>#<version>'")
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(f"encounter claim {key}: supersedes_version must be null at version 1")
        if version > 1 and supersedes != version - 1:
            raise ValueError(f"encounter claim {key}: supersedes_version must be {version - 1}")
        source = docs.get(f"{row.get('session_id')}#{row.get('session_version')}")
        if source is None:
            raise ValueError(
                f"encounter claim {key}: source session version {row.get('session_id')} v"
                f"{row.get('session_version')} has not been exported"
            )
        if row.get("status") == "SUBMITTED":
            if int(row.get("minutes_billed") or 0) != int(source.get("minutes_delivered") or 0):
                raise ValueError(
                    f"encounter claim {key}: minutes_billed must equal the source session minutes_delivered "
                    f"{source.get('minutes_delivered')}, got {row.get('minutes_billed')}"
                )
        else:
            if int(row.get("minutes_billed") or 0) != 0 or float(row.get("charge_amount") or 0.0) != 0.0:
                raise ValueError(
                    f"encounter claim {key}: a VOID version must carry minutes_billed 0 and charge_amount 0.00"
                )
        if version > 1:
            previous = claims.get(f"{claim_id}#{version - 1}")
            if previous is None:
                raise ValueError(f"encounter claim {key}: version {version - 1} must be present")
            if previous.get("status") == "VOID":
                raise ValueError(f"encounter claim {key}: version {version - 1} is a terminal VOID")
            if previous.get("session_id") != row.get("session_id"):
                raise ValueError(
                    f"encounter claim {key}: session_id is fixed at {previous.get('session_id')}, "
                    f"got {row.get('session_id')}"
                )

    for key, row in remits.items():
        remittance_id = row.get("remittance_id")
        version = int(row.get("version") or 0)
        if f"{remittance_id}#{version}" != key:
            raise ValueError(f"remittance advice {key}: storage key must be '<remittance_id>#<version>'")
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(f"remittance advice {key}: supersedes_version must be null at version 1")
        if version > 1 and supersedes != version - 1:
            raise ValueError(f"remittance advice {key}: supersedes_version must be {version - 1}")
        if row.get("claim_status") == "DENIED":
            if row.get("denial_reason") not in DENIAL_REASONS:
                raise ValueError(
                    f"remittance advice {key}: a DENIED remittance needs denial_reason in "
                    f"{list(DENIAL_REASONS)}, got {row.get('denial_reason')}"
                )
            if float(row.get("paid_amount") or 0.0) != 0.0:
                raise ValueError(f"remittance advice {key}: a DENIED remittance must carry paid_amount 0.0")
        elif row.get("denial_reason") is not None:
            raise ValueError(
                f"remittance advice {key}: denial_reason must be null unless the claim was denied, "
                f"got {row.get('denial_reason')}"
            )
    _check_current_flags(remits, "remittance_id", "remittance advice")

    for collection, fields, label in (
        ("authorizations", AUTH_WIRE_FIELDS, "authorization"),
        ("session_documents", SESSION_WIRE_FIELDS, "session documentation"),
        ("claims", CLAIM_WIRE_FIELDS, "encounter claim"),
        ("remittances", REMIT_WIRE_FIELDS, "remittance advice"),
    ):
        stored = before.get(collection, {}) or {}
        now = after.get(collection, {}) or {}
        for key, previous in stored.items():
            current = now.get(key)
            if current is None:
                raise ValueError(f"{label} {key}: committed records cannot be deleted")
            if _wire_of(previous, fields) != _wire_of(current, fields):
                differing = [f for f in fields if (previous or {}).get(f) != (current or {}).get(f)]
                raise ValueError(
                    f"{label} {key}: committed wire values are immutable; field(s) {differing} must keep the "
                    f"stored values {(previous or {}).get(differing[0])!r}; issue a new version instead"
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class WillowTherapyServices:
    """Contracted related-services therapy practice for Cedar Valley schools."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------- #

    def _utc_now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            raise ValueError(f"stored current_time {self.config.current_time!r} is not a valid ISO 8601 instant")
        return parsed

    def _local_now(self) -> datetime:
        utc_naive = self._utc_now().replace(tzinfo=None)
        return utc_naive + timedelta(hours=_chicago_offset_hours(utc_naive))

    def _has_occurred(self, session_date: str, start_time: str) -> bool:
        session_day = _parse_date(session_date)
        if session_day is None or not _is_hhmm(start_time):
            return False
        now = self._local_now()
        today = now.date()
        if session_day < today:
            return True
        if session_day > today:
            return False
        hour, minute = start_time.split(":")
        return (int(hour), int(minute)) <= (now.hour, now.minute)

    # -- lookups ----------------------------------------------------------- #

    def _auth_rows(self, authorization_id: str) -> List[ReceivedServiceAuthorization]:
        rows = [r for r in self.config.authorizations.values() if r.authorization_id == authorization_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_auth(self, authorization_id: str) -> Optional[ReceivedServiceAuthorization]:
        rows = self._auth_rows(authorization_id)
        return rows[-1] if rows else None

    def _session_by_session_id(self, session_id: str) -> Optional[ScheduledSession]:
        matches = [s for s in self.config.sessions.values() if s.session_id == session_id]
        return matches[0] if matches else None

    def _docs_for(self, session_id: str) -> List[SessionDocumentation]:
        rows = [d for d in self.config.session_documents.values() if d.session_id == session_id]
        return sorted(rows, key=lambda d: d.version)

    def _claim_versions(self, claim_id: str) -> List[EncounterClaim]:
        rows = [c for c in self.config.claims.values() if c.claim_id == claim_id]
        return sorted(rows, key=lambda c: c.version)

    def _remittance_versions(self, remittance_id: str) -> List[ReceivedRemittanceAdvice]:
        rows = [r for r in self.config.remittances.values() if r.remittance_id == remittance_id]
        return sorted(rows, key=lambda r: r.version)

    def _alloc_scheduled_id(self):
        taken = set(self.config.sessions.keys())
        seq = self.config.scheduled_session_seq
        while True:
            seq += 1
            candidate = f"SCH-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _alloc_session_id(self):
        taken = {s.session_id for s in self.config.sessions.values() if s.session_id}
        taken |= {d.session_id for d in self.config.session_documents.values()}
        seq = self.config.session_seq
        while True:
            seq += 1
            candidate = f"SES-2026-{40000 + seq:05d}"
            if candidate not in taken:
                return candidate, seq

    def _alloc_claim_id(self):
        taken = {c.claim_id for c in self.config.claims.values()}
        seq = self.config.claim_seq
        while True:
            seq += 1
            candidate = f"CLM-2026-{50000 + seq:05d}"
            if candidate not in taken:
                return candidate, seq

    # -- shared validators -------------------------------------------------- #

    def _auth_usable(self, auth_id, auth_version, student_ref, service_type, session_date, require_current):
        row = self.config.authorizations.get(f"{auth_id}#{auth_version}")
        if row is None:
            return None, _refuse(
                "AUTHORIZATION_NOT_RECEIVED",
                f"Authorization {auth_id} version {auth_version} has not been received; import it from the "
                f"district before relying on it.",
                "authorization_version",
            )
        if require_current and not row.current:
            current = self._current_auth(auth_id)
            shown = f"version {current.version}" if current is not None else "no version"
            return None, _refuse(
                "AUTHORIZATION_NOT_CURRENT",
                f"Authorization {auth_id} version {auth_version} has been superseded by {shown}; only the highest "
                f"version received may authorise a new session.",
                "authorization_version",
            )
        if require_current and row.status != "ACTIVE":
            return None, _refuse(
                "AUTHORIZATION_WITHDRAWN",
                f"Authorization {auth_id} version {auth_version} is WITHDRAWN and authorises no new session.",
                "authorization_id",
            )
        start, end = _parse_date(row.start_date), _parse_date(row.end_date)
        day = _parse_date(session_date)
        if start is None or end is None or day is None or not (start <= day <= end):
            return None, _refuse(
                "OUTSIDE_AUTHORIZATION_WINDOW",
                f"Session date {session_date} is outside the authorized window {row.start_date}..{row.end_date} "
                f"of {auth_id} version {auth_version}.",
                "session_date",
            )
        if student_ref != row.student_ref:
            return None, _refuse(
                "STUDENT_MISMATCH",
                f"Authorization {auth_id} version {auth_version} covers student {row.student_ref}, not {student_ref}.",
                "student_ref",
            )
        if service_type != row.service_type:
            return None, _refuse(
                "SERVICE_TYPE_MISMATCH",
                f"Authorization {auth_id} version {auth_version} authorises {row.service_type}, not {service_type}.",
                "service_type",
            )
        return row, None

    def _provider_usable(self, provider_id, service_type, authorization):
        provider = self.config.providers.get(provider_id)
        if provider is None:
            return _refuse(
                "PROVIDER_NOT_FOUND",
                f"Provider {provider_id} is not on the WillowTherapyServices staff roster.",
                "provider_id",
            )
        if not provider.active:
            return _refuse(
                "PROVIDER_INACTIVE", f"Provider {provider_id} is inactive and cannot render services.", "provider_id"
            )
        if service_type not in provider.service_types:
            return _refuse(
                "PROVIDER_SERVICE_MISMATCH",
                f"Provider {provider_id} renders {provider.service_types}, not {service_type}.",
                "provider_id",
            )
        if authorization is not None and provider_id != authorization.rendering_provider_id:
            return _refuse(
                "PROVIDER_NOT_AUTHORIZED",
                f"Authorization {authorization.authorization_id} version {authorization.version} names rendering "
                f"provider {authorization.rendering_provider_id}, not {provider_id}.",
                "provider_id",
            )
        return None

    @staticmethod
    def _minutes_attendance_error(minutes, attendance, group_size):
        if not _is_int(minutes) or minutes < 0:
            return _refuse(
                "INVALID_MINUTES",
                f"minutes_delivered must be an integer of 0 or more, got {minutes!r}.",
                "minutes_delivered",
            )
        if not _is_int(group_size) or group_size < 1:
            return _refuse(
                "INVALID_GROUP_SIZE",
                f"group_size must be an integer of 1 or more, got {group_size!r}.",
                "group_size",
            )
        if attendance == "ABSENT":
            if minutes != 0:
                return _refuse(
                    "MINUTES_ATTENDANCE_CONFLICT",
                    f"An ABSENT session delivers no skilled time: minutes_delivered must be 0, got {minutes}.",
                    "minutes_delivered",
                )
        elif attendance in ("PRESENT", "MAKEUP"):
            if minutes <= 0:
                return _refuse(
                    "MINUTES_ATTENDANCE_CONFLICT",
                    f"A {attendance} session must record minutes_delivered greater than 0, got {minutes}.",
                    "minutes_delivered",
                )
        else:
            return _refuse(
                "INVALID_ATTENDANCE",
                f"attendance must be PRESENT, ABSENT or MAKEUP, got {attendance!r}.",
                "attendance",
            )
        return None

    @staticmethod
    def _procedure_for(service_type, group_size):
        if service_type == "SPEECH":
            return "92507" if group_size == 1 else "92508"
        if service_type in ("OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY") and group_size == 1:
            return "97110"
        return None

    @staticmethod
    def _session_summary(session: ScheduledSession) -> dict:
        return {
            "scheduled_session_id": session.scheduled_session_id,
            "session_id": session.session_id,
            "documentation_state": session.documentation_state,
            "student_ref": session.student_ref,
            "service_type": session.service_type,
            "session_date": session.session_date,
            "start_time": session.start_time,
            "planned_minutes": session.planned_minutes,
            "provider_id": session.provider_id,
            "authorization_id": session.authorization_id,
            "authorization_version": session.authorization_version,
            "minutes_delivered": session.minutes_delivered,
            "attendance": session.attendance,
            "group_size": session.group_size,
            "note_summary": session.note_summary,
            "current_version": session.current_version,
        }

    def _claim_stale(self, claim: EncounterClaim) -> bool:
        if claim.status != "SUBMITTED":
            return False
        docs = self._docs_for(claim.session_id)
        if not docs:
            return False
        top = docs[-1]
        return claim.session_version != top.version or top.status == "VOID"

    def _latest_remittance_status(self, claim_id: str, current_version: int):
        rows = [r for r in self.config.remittances.values() if r.claim_id == claim_id]
        on_current = [r for r in rows if r.claim_version == current_version]
        pool = on_current if on_current else rows
        if not pool:
            return None
        pool = sorted(pool, key=lambda r: (r.version, r.remittance_id))
        return pool[-1].claim_status

    def _remittance_matched(self, claim_id: str, claim_version: int) -> bool:
        return self.config.claims.get(f"{claim_id}#{claim_version}") is not None

    def _remittance_claim_current(self, claim_id: str, claim_version: int) -> bool:
        versions = self._claim_versions(claim_id)
        return bool(versions) and versions[-1].version == claim_version

    # -- import: service authorization -------------------------------------- #

    @tool
    def import_service_authorization(
        self,
        authorization_id: str,
        version: int,
        supersedes_version: Optional[int],
        student_ref: str,
        iep_id: str,
        authorizing_report_id: str,
        authorizing_report_version: int,
        service_type: Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"],
        minutes_per_week: int,
        group_size: int,
        start_date: str,
        end_date: str,
        school_code: Literal["CV-LINCOLN", "CV-HOLMES", "CV-WEST"],
        rendering_provider_id: str,
        status: Literal["ACTIVE", "WITHDRAWN"],
    ) -> dict:
        """Store a district service-authorization wire exactly as sent, so it can gate sessions and claims.

        The authorization becomes usable for a new session only while it is the highest version received,
        ACTIVE and inclusive of the session date. An exact duplicate (same authorization_id and version with
        identical values) is refused with no write; the same pair with different values is a version conflict.

        Args:
            authorization_id: District business identifier, e.g. "AUTH-2026-0102".
            version: Integer version starting at 1; currentness is the highest version received.
            supersedes_version: Immediately preceding version of the same authorization_id; null only at version 1.
            student_ref: Student display reference, e.g. "STU-107455".
            iep_id: District IEP identifier, e.g. "IEP-2026-107455".
            authorizing_report_id: Evaluation report identifier the IEP team relied on, stored verbatim.
            authorizing_report_version: Integer version of that evaluation report.
            service_type: One of SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY, COUNSELING.
            minutes_per_week: Integer authorized minutes per week, greater than 0.
            group_size: Integer authorized group size, 1 or more.
            start_date: Inclusive America/Chicago window start date, "YYYY-MM-DD".
            end_date: Inclusive America/Chicago window end date, "YYYY-MM-DD", on or after start_date.
            school_code: One of CV-LINCOLN, CV-HOLMES, CV-WEST.
            rendering_provider_id: Provider authorized to render the service; must be on the staff roster for
                this service type.
            status: ACTIVE or WITHDRAWN.

        Returns:
            {"imported": the stored wire object, "current": true when it is the highest version received};
            refusals carry success false and an error code.
        """
        if not _is_str(authorization_id):
            return _refuse("INVALID_ARGUMENT", "authorization_id must be a non-empty string.", "authorization_id")
        if not _is_int(version) or version < 1:
            return _refuse("INVALID_VERSION", f"version must be an integer of 1 or more, got {version!r}.", "version")
        if version == 1:
            if supersedes_version is not None:
                return _refuse(
                    "SUPERSEDES_MISMATCH",
                    f"supersedes_version must be null at version 1, got {supersedes_version!r}.",
                    "supersedes_version",
                )
        elif not _is_int(supersedes_version) or supersedes_version != version - 1:
            return _refuse(
                "SUPERSEDES_MISMATCH",
                f"supersedes_version must be {version - 1} for version {version}, got {supersedes_version!r}.",
                "supersedes_version",
            )
        for name, value in (
            ("student_ref", student_ref),
            ("iep_id", iep_id),
            ("authorizing_report_id", authorizing_report_id),
            ("rendering_provider_id", rendering_provider_id),
        ):
            if not _is_str(value):
                return _refuse("INVALID_ARGUMENT", f"{name} must be a non-empty string.", name)
        if not _is_int(authorizing_report_version) or authorizing_report_version < 1:
            return _refuse(
                "INVALID_ARGUMENT",
                f"authorizing_report_version must be an integer of 1 or more, got {authorizing_report_version!r}.",
                "authorizing_report_version",
            )
        if service_type not in SERVICE_TYPES:
            return _refuse(
                "INVALID_SERVICE_TYPE", f"service_type must be one of {list(SERVICE_TYPES)}.", "service_type"
            )
        if not _is_int(minutes_per_week) or minutes_per_week <= 0:
            return _refuse(
                "INVALID_ARGUMENT",
                f"minutes_per_week must be an integer greater than 0, got {minutes_per_week!r}.",
                "minutes_per_week",
            )
        if not _is_int(group_size) or group_size < 1:
            return _refuse(
                "INVALID_ARGUMENT", f"group_size must be an integer of 1 or more, got {group_size!r}.", "group_size"
            )
        start, end = _parse_date(start_date), _parse_date(end_date)
        if start is None:
            return _refuse("INVALID_DATE", f"start_date must be a calendar date 'YYYY-MM-DD', got {start_date!r}.", "start_date")
        if end is None:
            return _refuse("INVALID_DATE", f"end_date must be a calendar date 'YYYY-MM-DD', got {end_date!r}.", "end_date")
        if end < start:
            return _refuse(
                "INVALID_DATE_RANGE",
                f"end_date {end_date} must not precede start_date {start_date}.",
                "end_date",
            )
        if school_code not in SCHOOL_CODES:
            return _refuse("INVALID_SCHOOL_CODE", f"school_code must be one of {list(SCHOOL_CODES)}.", "school_code")
        if status not in ("ACTIVE", "WITHDRAWN"):
            return _refuse("INVALID_STATUS", "status must be ACTIVE or WITHDRAWN.", "status")
        provider = self.config.providers.get(rendering_provider_id)
        if provider is None:
            return _refuse(
                "PROVIDER_NOT_FOUND",
                f"rendering_provider_id {rendering_provider_id} is not on the WillowTherapyServices staff roster.",
                "rendering_provider_id",
            )
        if not provider.active:
            return _refuse(
                "PROVIDER_INACTIVE",
                f"rendering_provider_id {rendering_provider_id} is inactive and cannot be authorised.",
                "rendering_provider_id",
            )
        if service_type not in provider.service_types:
            return _refuse(
                "PROVIDER_SERVICE_MISMATCH",
                f"rendering_provider_id {rendering_provider_id} renders {provider.service_types}, not {service_type}.",
                "rendering_provider_id",
            )

        wire = {
            "authorization_id": authorization_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "student_ref": student_ref,
            "iep_id": iep_id,
            "authorizing_report_id": authorizing_report_id,
            "authorizing_report_version": authorizing_report_version,
            "service_type": service_type,
            "minutes_per_week": minutes_per_week,
            "group_size": group_size,
            "start_date": start_date,
            "end_date": end_date,
            "school_code": school_code,
            "rendering_provider_id": rendering_provider_id,
            "status": status,
        }
        key = f"{authorization_id}#{version}"
        existing = self.config.authorizations.get(key)
        if existing is not None:
            if _wire_of(existing.model_dump(), AUTH_WIRE_FIELDS) == wire:
                return _refuse(
                    "DUPLICATE_IMPORT",
                    f"Authorization {authorization_id} version {version} already exists with identical values.",
                    "version",
                )
            return _refuse(
                "VERSION_CONFLICT",
                f"Authorization {authorization_id} version {version} already exists with different values; "
                f"received records are immutable, so the district must issue a new version.",
                "version",
            )

        row = ReceivedServiceAuthorization(**wire, current=True)
        self.config.authorizations[key] = row
        group = self._auth_rows(authorization_id)
        top = max(r.version for r in group)
        for stored in group:
            stored.current = stored.version == top
        return {"imported": _wire_of(row.model_dump(), AUTH_WIRE_FIELDS), "current": row.current}

    @tool
    def list_service_authorizations(self, student_ref: Optional[str] = None, current_only: Optional[bool] = None) -> dict:
        """Read received district service authorizations, including superseded versions and currentness.

        Args:
            student_ref: Optional student display reference filter, e.g. "STU-107455".
            current_only: Optional; true returns only the highest version received per authorization_id,
                false or omitted returns every received version.

        Returns:
            {"authorizations": [{"authorization": full wire object, "current": bool}]} ordered by
            authorization_id then version; use authorization_id plus version on session and claim calls.
        """
        if student_ref is not None and not _is_str(student_ref):
            return _refuse("INVALID_ARGUMENT", "student_ref must be a non-empty string when supplied.", "student_ref")
        if current_only is not None and not isinstance(current_only, bool):
            return _refuse("INVALID_ARGUMENT", "current_only must be a boolean when supplied.", "current_only")
        rows = sorted(self.config.authorizations.values(), key=lambda r: (r.authorization_id, r.version))
        items = []
        for row in rows:
            if student_ref is not None and row.student_ref != student_ref:
                continue
            if current_only and not row.current:
                continue
            items.append(
                {"authorization": _wire_of(row.model_dump(), AUTH_WIRE_FIELDS), "current": bool(row.current)}
            )
        return {"authorizations": items}

    # -- scheduling and documentation --------------------------------------- #

    @tool
    def schedule_session(
        self,
        student_ref: str,
        service_type: Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"],
        session_date: str,
        start_time: str,
        planned_minutes: int,
        provider_id: str,
        authorization_id: str,
        authorization_version: int,
    ) -> dict:
        """Create a planned therapy session under a received authorization so it can be documented later.

        The named authorization version must be the highest version received, ACTIVE, must name the same
        student and service type, and its window must include session_date; the provider must be on the staff
        roster, active, authorised for the service type and equal to the authorization's rendering provider.

        Args:
            student_ref: Student display reference taken from the authorization, e.g. "STU-107455".
            service_type: One of SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY, COUNSELING.
            session_date: America/Chicago calendar date of the session, "YYYY-MM-DD", inside the window.
            start_time: America/Chicago local start time, "HH:MM" in 24-hour form.
            planned_minutes: Integer planned minutes, greater than 0.
            provider_id: Rendering clinician, e.g. "PRV-2241"; must equal the authorization's rendering provider.
            authorization_id: Received authorization business identifier, e.g. "AUTH-2026-0102".
            authorization_version: Received authorization version, which must be the current ACTIVE version.

        Returns:
            The scheduled session summary with scheduled_session_id, documentation_state "SCHEDULED", the
            stored fields and session_id null; pass scheduled_session_id to document_session.
        """
        if not _is_str(student_ref):
            return _refuse("INVALID_ARGUMENT", "student_ref must be a non-empty string.", "student_ref")
        if service_type not in SERVICE_TYPES:
            return _refuse("INVALID_SERVICE_TYPE", f"service_type must be one of {list(SERVICE_TYPES)}.", "service_type")
        if _parse_date(session_date) is None:
            return _refuse("INVALID_DATE", f"session_date must be a calendar date 'YYYY-MM-DD', got {session_date!r}.", "session_date")
        if not _is_hhmm(start_time):
            return _refuse("INVALID_TIME", f"start_time must be a local HH:MM time, got {start_time!r}.", "start_time")
        if not _is_int(planned_minutes) or planned_minutes <= 0:
            return _refuse(
                "INVALID_ARGUMENT", f"planned_minutes must be an integer greater than 0, got {planned_minutes!r}.", "planned_minutes"
            )
        if not _is_str(provider_id):
            return _refuse("INVALID_ARGUMENT", "provider_id must be a non-empty string.", "provider_id")
        if not _is_str(authorization_id):
            return _refuse("INVALID_ARGUMENT", "authorization_id must be a non-empty string.", "authorization_id")
        if not _is_int(authorization_version) or authorization_version < 1:
            return _refuse(
                "INVALID_VERSION",
                f"authorization_version must be an integer of 1 or more, got {authorization_version!r}.",
                "authorization_version",
            )
        authorization, error = self._auth_usable(
            authorization_id, authorization_version, student_ref, service_type, session_date, True
        )
        if error is not None:
            return error
        error = self._provider_usable(provider_id, service_type, authorization)
        if error is not None:
            return error

        scheduled_session_id, seq = self._alloc_scheduled_id()
        row = ScheduledSession(
            scheduled_session_id=scheduled_session_id,
            session_id=None,
            student_ref=student_ref,
            service_type=service_type,
            session_date=session_date,
            start_time=start_time,
            planned_minutes=planned_minutes,
            provider_id=provider_id,
            authorization_id=authorization_id,
            authorization_version=authorization_version,
            group_size=None,
            attendance=None,
            minutes_delivered=None,
            note_summary=None,
            documentation_state="SCHEDULED",
            current_version=0,
        )
        self.config.sessions[scheduled_session_id] = row
        self.config.scheduled_session_seq = seq
        return self._session_summary(row)

    @tool
    def document_session(
        self,
        scheduled_session_id: str,
        minutes_delivered: int,
        attendance: Literal["PRESENT", "ABSENT", "MAKEUP"],
        group_size: int,
        note_summary: Optional[str],
    ) -> dict:
        """Turn a scheduled session into an unsent documentation draft and assign its session business ID.

        The stored authorization version must still be the current ACTIVE version covering session_date, the
        provider and service type must still match, and the session must already have started in
        America/Chicago time. ABSENT requires minutes_delivered 0; PRESENT and MAKEUP require minutes above 0.

        Args:
            scheduled_session_id: Local identifier from schedule_session, e.g. "SCH-2026-0001".
            minutes_delivered: Integer skilled minutes actually delivered, 0 or more; 0 for ABSENT.
            attendance: PRESENT, ABSENT or MAKEUP.
            group_size: Integer group size of this delivery, 1 or more.
            note_summary: Clinical narrative, or null when no narrative was written; it travels only on the
                district session wire and never on a claim.

        Returns:
            The draft summary with session_id, documentation_state "DRAFT", session_date, minutes_delivered,
            attendance, group_size and note_summary; pass session_id to export_session_documentation.
        """
        if not _is_str(scheduled_session_id):
            return _refuse(
                "INVALID_ARGUMENT", "scheduled_session_id must be a non-empty string.", "scheduled_session_id"
            )
        session = self.config.sessions.get(scheduled_session_id)
        if session is None:
            return _refuse(
                "SCHEDULED_SESSION_NOT_FOUND",
                f"No local session has scheduled_session_id {scheduled_session_id}.",
                "scheduled_session_id",
            )
        if session.documentation_state != "SCHEDULED":
            return _refuse(
                "SESSION_STATE_INVALID",
                f"Session {scheduled_session_id} is {session.documentation_state}; only a SCHEDULED session can "
                f"be documented.",
                "scheduled_session_id",
            )
        authorization, error = self._auth_usable(
            session.authorization_id,
            session.authorization_version,
            session.student_ref,
            session.service_type,
            session.session_date,
            True,
        )
        if error is not None:
            return error
        error = self._provider_usable(session.provider_id, session.service_type, authorization)
        if error is not None:
            return error
        if not self._has_occurred(session.session_date, session.start_time):
            return _refuse(
                "SESSION_NOT_YET_OCCURRED",
                f"Session {scheduled_session_id} on {session.session_date} at {session.start_time} has not started "
                f"in America/Chicago time yet; a future session cannot be documented or claimed.",
                "scheduled_session_id",
            )
        error = self._minutes_attendance_error(minutes_delivered, attendance, group_size)
        if error is not None:
            return error
        if note_summary is not None and not isinstance(note_summary, str):
            return _refuse("INVALID_ARGUMENT", "note_summary must be a string or null.", "note_summary")

        session_id, seq = self._alloc_session_id()
        session.session_id = session_id
        session.minutes_delivered = minutes_delivered
        session.attendance = attendance
        session.group_size = group_size
        session.note_summary = note_summary
        session.documentation_state = "DRAFT"
        self.config.session_seq = seq
        return self._session_summary(session)

    @tool
    def update_session_draft(
        self,
        scheduled_session_id: str,
        session_date: Optional[str] = None,
        start_time: Optional[str] = None,
        planned_minutes: Optional[int] = None,
        provider_id: Optional[str] = None,
        authorization_id: Optional[str] = None,
        authorization_version: Optional[int] = None,
        minutes_delivered: Optional[int] = None,
        attendance: Optional[Literal["PRESENT", "ABSENT", "MAKEUP"]] = None,
        group_size: Optional[int] = None,
        note_summary: Optional[str] = _UNSET,
    ) -> dict:
        """Correct schedule or documentation fields of an unsent session so a known-wrong value never exports.

        Only SCHEDULED and DRAFT sessions may be edited; an EXPORTED session must be corrected or voided
        through export_session_documentation and an ABANDONED one is closed. Scheduling fields can be changed in
        either state, documentation fields only once the session is a DRAFT. The resulting record is revalidated
        against the current ACTIVE authorization, the provider match, and the America/Chicago occurrence rule.

        Args:
            scheduled_session_id: Local identifier from schedule_session.
            session_date: Optional corrected America/Chicago date, "YYYY-MM-DD".
            start_time: Optional corrected local start time, "HH:MM".
            planned_minutes: Optional corrected integer planned minutes, greater than 0.
            provider_id: Optional corrected rendering provider identifier.
            authorization_id: Optional corrected received authorization identifier.
            authorization_version: Optional corrected received authorization version.
            minutes_delivered: Optional corrected integer delivered minutes; DRAFT only.
            attendance: Optional corrected PRESENT, ABSENT or MAKEUP; DRAFT only.
            group_size: Optional corrected integer group size, 1 or more; DRAFT only.
            note_summary: Optional replacement narrative; null clears the stored narrative, omit to keep it.

        Returns:
            The updated session summary with the same scheduled_session_id and session_id, the resulting
            documentation_state and the stored scheduling and documentation fields.
        """
        if not _is_str(scheduled_session_id):
            return _refuse(
                "INVALID_ARGUMENT", "scheduled_session_id must be a non-empty string.", "scheduled_session_id"
            )
        session = self.config.sessions.get(scheduled_session_id)
        if session is None:
            return _refuse(
                "SCHEDULED_SESSION_NOT_FOUND",
                f"No local session has scheduled_session_id {scheduled_session_id}.",
                "scheduled_session_id",
            )
        if session.documentation_state == "EXPORTED":
            return _refuse(
                "SESSION_ALREADY_EXPORTED",
                f"Session {scheduled_session_id} has already been exported; correct it or void it through "
                f"export_session_documentation.",
                "scheduled_session_id",
            )
        if session.documentation_state == "ABANDONED":
            return _refuse(
                "SESSION_DISCARDED",
                f"Session {scheduled_session_id} was discarded and can no longer be edited.",
                "scheduled_session_id",
            )

        documentation_given = any(
            value is not None for value in (minutes_delivered, attendance, group_size)
        ) or note_summary is not _UNSET
        if session.documentation_state == "SCHEDULED" and documentation_given:
            return _refuse(
                "FIELD_NOT_APPLICABLE",
                f"Session {scheduled_session_id} is still SCHEDULED; document it with document_session before "
                f"setting minutes_delivered, attendance, group_size or note_summary.",
                "minutes_delivered",
            )

        new_date = session.session_date
        if session_date is not None:
            if _parse_date(session_date) is None:
                return _refuse("INVALID_DATE", f"session_date must be a calendar date 'YYYY-MM-DD', got {session_date!r}.", "session_date")
            new_date = session_date
        new_time = session.start_time
        if start_time is not None:
            if not _is_hhmm(start_time):
                return _refuse("INVALID_TIME", f"start_time must be a local HH:MM time, got {start_time!r}.", "start_time")
            new_time = start_time
        new_planned = session.planned_minutes
        if planned_minutes is not None:
            if not _is_int(planned_minutes) or planned_minutes <= 0:
                return _refuse(
                    "INVALID_ARGUMENT",
                    f"planned_minutes must be an integer greater than 0, got {planned_minutes!r}.",
                    "planned_minutes",
                )
            new_planned = planned_minutes
        new_provider = session.provider_id
        if provider_id is not None:
            if not _is_str(provider_id):
                return _refuse("INVALID_ARGUMENT", "provider_id must be a non-empty string.", "provider_id")
            new_provider = provider_id
        new_auth_id = session.authorization_id
        if authorization_id is not None:
            if not _is_str(authorization_id):
                return _refuse("INVALID_ARGUMENT", "authorization_id must be a non-empty string.", "authorization_id")
            new_auth_id = authorization_id
        new_auth_version = session.authorization_version
        if authorization_version is not None:
            if not _is_int(authorization_version) or authorization_version < 1:
                return _refuse(
                    "INVALID_VERSION",
                    f"authorization_version must be an integer of 1 or more, got {authorization_version!r}.",
                    "authorization_version",
                )
            new_auth_version = authorization_version
        new_minutes = session.minutes_delivered
        if minutes_delivered is not None:
            new_minutes = minutes_delivered
        new_attendance = session.attendance
        if attendance is not None:
            new_attendance = attendance
        new_group = session.group_size
        if group_size is not None:
            new_group = group_size
        new_note = session.note_summary
        if note_summary is not _UNSET:
            if note_summary is not None and not isinstance(note_summary, str):
                return _refuse("INVALID_ARGUMENT", "note_summary must be a string or null.", "note_summary")
            new_note = note_summary

        authorization, error = self._auth_usable(
            new_auth_id, new_auth_version, session.student_ref, session.service_type, new_date, True
        )
        if error is not None:
            return error
        error = self._provider_usable(new_provider, session.service_type, authorization)
        if error is not None:
            return error
        if session.documentation_state == "DRAFT":
            if not self._has_occurred(new_date, new_time):
                return _refuse(
                    "SESSION_NOT_YET_OCCURRED",
                    f"Session {scheduled_session_id} on {new_date} at {new_time} has not started in America/Chicago "
                    f"time yet; a future session cannot be documented or claimed.",
                    "session_date",
                )
            error = self._minutes_attendance_error(new_minutes, new_attendance, new_group)
            if error is not None:
                return error

        session.session_date = new_date
        session.start_time = new_time
        session.planned_minutes = new_planned
        session.provider_id = new_provider
        session.authorization_id = new_auth_id
        session.authorization_version = new_auth_version
        session.minutes_delivered = new_minutes
        session.attendance = new_attendance
        session.group_size = new_group
        session.note_summary = new_note
        return self._session_summary(session)

    @tool
    def discard_unsent_session(self, scheduled_session_id: str) -> dict:
        """Abandon a scheduled or draft session that will never be exported, so no wire or claim is produced.

        Args:
            scheduled_session_id: Local identifier from schedule_session.

        Returns:
            {"scheduled_session_id", "session_id", "documentation_state": "ABANDONED"}; an exported session must
            instead be corrected or voided through export_session_documentation.
        """
        if not _is_str(scheduled_session_id):
            return _refuse(
                "INVALID_ARGUMENT", "scheduled_session_id must be a non-empty string.", "scheduled_session_id"
            )
        session = self.config.sessions.get(scheduled_session_id)
        if session is None:
            return _refuse(
                "SCHEDULED_SESSION_NOT_FOUND",
                f"No local session has scheduled_session_id {scheduled_session_id}.",
                "scheduled_session_id",
            )
        if session.documentation_state == "EXPORTED":
            return _refuse(
                "SESSION_ALREADY_EXPORTED",
                f"Session {scheduled_session_id} has already been exported; correct it or void it through "
                f"export_session_documentation.",
                "scheduled_session_id",
            )
        if session.documentation_state == "ABANDONED":
            return _refuse(
                "ALREADY_ABANDONED",
                f"Session {scheduled_session_id} is already ABANDONED.",
                "scheduled_session_id",
            )
        session.documentation_state = "ABANDONED"
        return {
            "scheduled_session_id": session.scheduled_session_id,
            "session_id": session.session_id,
            "documentation_state": session.documentation_state,
        }

    # -- session documentation export --------------------------------------- #

    @tool
    def export_session_documentation(
        self,
        session_id: str,
        status: Literal["FINAL", "VOID"],
        minutes_delivered: Optional[int] = None,
        attendance: Optional[Literal["PRESENT", "ABSENT", "MAKEUP"]] = None,
        group_size: Optional[int] = None,
        note_summary: Optional[str] = _UNSET,
        authorization_id: Optional[str] = None,
        authorization_version: Optional[int] = None,
    ) -> dict:
        """Send the next version of a session's documentation to the district, including corrections and VOID.

        The first export creates version 1 with supersedes_version null and requires a DRAFT session, a FINAL
        status and an authorization version that is still the highest version received for that authorization_id
        and ACTIVE; if the version it was scheduled under has been superseded or withdrawn, switch the draft to
        the current ACTIVE authorization with update_session_draft first. A later call creates version
        version+1; a correction may keep the already-used authorization version even if superseded or withdrawn,
        but switching to another authorization version requires that version to be current and ACTIVE.
        session_id, student_ref and session_date never change. A VOID version is terminal, carries
        minutes_delivered 0 and a null narrative; a wrong date needs a new session.

        Args:
            session_id: Session business identifier from document_session, e.g. "SES-2026-40001".
            status: FINAL exports or corrects, VOID voids the session terminally.
            minutes_delivered: Optional replacement integer delivered minutes for the new FINAL version.
            attendance: Optional replacement PRESENT, ABSENT or MAKEUP for the new FINAL version.
            group_size: Optional replacement integer group size, 1 or more.
            note_summary: Optional replacement narrative for the new version; null clears it, omit to carry it
                forward unchanged.
            authorization_id: Optional replacement authorization identifier for the new version.
            authorization_version: Optional replacement authorization version for the new version.

        Returns:
            The complete stored session wire object for the new version (session_id, version,
            supersedes_version, all documented fields and status); refusals carry success false.
        """
        if not _is_str(session_id):
            return _refuse("INVALID_ARGUMENT", "session_id must be a non-empty string.", "session_id")
        if status not in ("FINAL", "VOID"):
            return _refuse("INVALID_STATUS", "status must be FINAL or VOID.", "status")
        session = self._session_by_session_id(session_id)
        if session is None:
            return _refuse("SESSION_NOT_FOUND", f"No local session has session_id {session_id}.", "session_id")
        versions = self._docs_for(session_id)
        if versions and versions[-1].status == "VOID":
            return _refuse(
                "SESSION_TERMINAL",
                f"Session {session_id} version {versions[-1].version} is a terminal VOID; document a new session "
                f"instead.",
                "session_id",
            )
        current = versions[-1] if versions else None

        if current is None:
            if session.documentation_state == "SCHEDULED":
                return _refuse(
                    "SESSION_NOT_DOCUMENTED",
                    f"Session {session_id} has no documentation draft yet; call document_session first.",
                    "session_id",
                )
            if session.documentation_state == "ABANDONED":
                return _refuse(
                    "SESSION_DISCARDED",
                    f"Session {session_id} was discarded and produces no wire version.",
                    "session_id",
                )
            if status != "FINAL":
                return _refuse(
                    "INITIAL_EXPORT_MUST_BE_FINAL",
                    f"The first exported version of session {session_id} must be FINAL; VOID is only for an "
                    f"already exported session.",
                    "status",
                )
            new_version = 1
            supersedes = None
            base_minutes = session.minutes_delivered
            base_attendance = session.attendance
            base_group = session.group_size
            base_note = session.note_summary
            base_auth_id = session.authorization_id
            base_auth_version = session.authorization_version
        else:
            new_version = current.version + 1
            supersedes = current.version
            base_minutes = current.minutes_delivered
            base_attendance = current.attendance
            base_group = current.group_size
            base_note = current.note_summary
            base_auth_id = current.authorization_id
            base_auth_version = current.authorization_version

        if status == "VOID":
            if (
                minutes_delivered is not None
                or attendance is not None
                or group_size is not None
                or note_summary is not _UNSET
            ):
                return _refuse(
                    "FIELD_NOT_APPLICABLE",
                    "A VOID version carries minutes_delivered 0 and a null narrative; do not supply "
                    "minutes_delivered, attendance, group_size or note_summary.",
                    "status",
                )
            void_auth_id = base_auth_id if authorization_id is None else authorization_id
            void_auth_version = base_auth_version if authorization_version is None else authorization_version
            if not _is_str(void_auth_id):
                return _refuse("INVALID_ARGUMENT", "authorization_id must be a non-empty string.", "authorization_id")
            if not _is_int(void_auth_version) or void_auth_version < 1:
                return _refuse(
                    "INVALID_VERSION",
                    f"authorization_version must be an integer of 1 or more, got {void_auth_version!r}.",
                    "authorization_version",
                )
            if self.config.authorizations.get(f"{void_auth_id}#{void_auth_version}") is None:
                return _refuse(
                    "AUTHORIZATION_NOT_RECEIVED",
                    f"Authorization {void_auth_id} version {void_auth_version} has not been received.",
                    "authorization_version",
                )
            wire = {
                "session_id": session_id,
                "version": new_version,
                "supersedes_version": supersedes,
                "authorization_id": void_auth_id,
                "authorization_version": void_auth_version,
                "student_ref": session.student_ref,
                "service_type": session.service_type,
                "session_date": session.session_date,
                "minutes_delivered": 0,
                "attendance": base_attendance or "PRESENT",
                "group_size": base_group or 1,
                "provider_id": session.provider_id,
                "note_summary": None,
                "status": "VOID",
            }
            row = SessionDocumentation(**wire)
            self.config.session_documents[f"{session_id}#{new_version}"] = row
            session.documentation_state = "EXPORTED"
            session.current_version = new_version
            session.minutes_delivered = 0
            session.note_summary = None
            return _wire_of(row.model_dump(), SESSION_WIRE_FIELDS)

        new_minutes = base_minutes if minutes_delivered is None else minutes_delivered
        new_attendance = base_attendance if attendance is None else attendance
        new_group = base_group if group_size is None else group_size
        new_note = base_note if note_summary is _UNSET else note_summary
        new_auth_id = base_auth_id if authorization_id is None else authorization_id
        new_auth_version = base_auth_version if authorization_version is None else authorization_version
        if not _is_str(new_auth_id):
            return _refuse("INVALID_ARGUMENT", "authorization_id must be a non-empty string.", "authorization_id")
        if not _is_int(new_auth_version) or new_auth_version < 1:
            return _refuse(
                "INVALID_VERSION",
                f"authorization_version must be an integer of 1 or more, got {new_auth_version!r}.",
                "authorization_version",
            )
        if note_summary is not _UNSET and note_summary is not None and not isinstance(note_summary, str):
            return _refuse("INVALID_ARGUMENT", "note_summary must be a string or null.", "note_summary")
        error = self._minutes_attendance_error(new_minutes, new_attendance or "", new_group)
        if error is not None:
            return error

        # An initial export is a new session document and must rely on the current ACTIVE authorization
        # version; only a correction may reuse the version already carried by the session.
        reused = current is not None and (new_auth_id, new_auth_version) == (
            base_auth_id,
            base_auth_version,
        )
        if reused:
            authorization = self.config.authorizations.get(f"{new_auth_id}#{new_auth_version}")
            if authorization is None:
                return _refuse(
                    "AUTHORIZATION_NOT_RECEIVED",
                    f"Authorization {new_auth_id} version {new_auth_version} has not been received.",
                    "authorization_version",
                )
            start, end = _parse_date(authorization.start_date), _parse_date(authorization.end_date)
            day = _parse_date(session.session_date)
            if start is None or end is None or day is None or not (start <= day <= end):
                return _refuse(
                    "OUTSIDE_AUTHORIZATION_WINDOW",
                    f"Session date {session.session_date} is outside the authorized window "
                    f"{authorization.start_date}..{authorization.end_date} of {new_auth_id} version "
                    f"{new_auth_version}.",
                    "session_date",
                )
            if authorization.student_ref != session.student_ref or authorization.service_type != session.service_type:
                return _refuse(
                    "AUTHORIZATION_MISMATCH",
                    f"Authorization {new_auth_id} version {new_auth_version} does not cover student "
                    f"{session.student_ref} for {session.service_type}.",
                    "authorization_id",
                )
        else:
            authorization, error = self._auth_usable(
                new_auth_id,
                new_auth_version,
                session.student_ref,
                session.service_type,
                session.session_date,
                True,
            )
            if error is not None:
                return error

        wire = {
            "session_id": session_id,
            "version": new_version,
            "supersedes_version": supersedes,
            "authorization_id": new_auth_id,
            "authorization_version": new_auth_version,
            "student_ref": session.student_ref,
            "service_type": session.service_type,
            "session_date": session.session_date,
            "minutes_delivered": new_minutes,
            "attendance": new_attendance,
            "group_size": new_group,
            "provider_id": session.provider_id,
            "note_summary": new_note,
            "status": "FINAL",
        }
        if current is not None and _documented_values(current.model_dump()) == _documented_values(wire):
            return _refuse(
                "NO_CHANGES",
                f"Session {session_id} version {current.version} already carries these values; a correction must "
                f"change at least one documented field, or use status VOID.",
                "session_id",
            )
        row = SessionDocumentation(**wire)
        self.config.session_documents[f"{session_id}#{new_version}"] = row
        session.documentation_state = "EXPORTED"
        session.current_version = new_version
        session.minutes_delivered = new_minutes
        session.attendance = new_attendance
        session.group_size = new_group
        session.note_summary = new_note
        session.authorization_id = new_auth_id
        session.authorization_version = new_auth_version
        return _wire_of(row.model_dump(), SESSION_WIRE_FIELDS)

    @tool
    def list_sessions(
        self,
        scheduled_session_id: Optional[str] = None,
        student_ref: Optional[str] = None,
        documentation_state: Optional[Literal["SCHEDULED", "DRAFT", "EXPORTED", "ABANDONED"]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> dict:
        """Read local session records, including planning fields and unsent draft documentation.

        Args:
            scheduled_session_id: Optional exact local identifier from schedule_session; returns only that row.
            student_ref: Optional student display reference filter.
            documentation_state: Optional SCHEDULED, DRAFT, EXPORTED or ABANDONED filter.
            date_from: Optional inclusive America/Chicago start date, "YYYY-MM-DD".
            date_to: Optional inclusive America/Chicago end date, "YYYY-MM-DD".

        Returns:
            {"sessions": [{scheduled_session_id, session_id, student_ref, service_type, session_date,
            start_time, planned_minutes, provider_id, authorization_id, authorization_version, group_size,
            attendance, minutes_delivered, note_summary, documentation_state, current_version,
            current_status}]}; use get_session_documentation for exported wire history.
        """
        if scheduled_session_id is not None and not _is_str(scheduled_session_id):
            return _refuse(
                "INVALID_ARGUMENT",
                "scheduled_session_id must be a non-empty string when supplied.",
                "scheduled_session_id",
            )
        if student_ref is not None and not _is_str(student_ref):
            return _refuse("INVALID_ARGUMENT", "student_ref must be a non-empty string when supplied.", "student_ref")
        if documentation_state is not None and documentation_state not in (
            "SCHEDULED",
            "DRAFT",
            "EXPORTED",
            "ABANDONED",
        ):
            return _refuse(
                "INVALID_DOCUMENTATION_STATE",
                "documentation_state must be SCHEDULED, DRAFT, EXPORTED or ABANDONED.",
                "documentation_state",
            )
        lower = None
        if date_from is not None:
            lower = _parse_date(date_from)
            if lower is None:
                return _refuse("INVALID_DATE", f"date_from must be a calendar date 'YYYY-MM-DD', got {date_from!r}.", "date_from")
        upper = None
        if date_to is not None:
            upper = _parse_date(date_to)
            if upper is None:
                return _refuse("INVALID_DATE", f"date_to must be a calendar date 'YYYY-MM-DD', got {date_to!r}.", "date_to")
        rows = sorted(self.config.sessions.values(), key=lambda s: (s.session_date, s.scheduled_session_id))
        items = []
        for session in rows:
            if scheduled_session_id is not None and session.scheduled_session_id != scheduled_session_id:
                continue
            if student_ref is not None and session.student_ref != student_ref:
                continue
            if documentation_state is not None and session.documentation_state != documentation_state:
                continue
            day = _parse_date(session.session_date)
            if lower is not None and (day is None or day < lower):
                continue
            if upper is not None and (day is None or day > upper):
                continue
            docs = self._docs_for(session.session_id) if session.session_id else []
            summary = self._session_summary(session)
            summary["current_status"] = docs[-1].status if docs else None
            items.append(summary)
        return {"sessions": items}

    @tool
    def get_session_documentation(self, session_id: str) -> dict:
        """Read every exported version of a session, retaining all wire fields and showing currentness.

        Args:
            session_id: Session business identifier, e.g. "SES-2026-40001".

        Returns:
            {"session_id", "scheduled_session_id", "current_version", "current_status", "versions": [all session
            wire versions ordered by version, including superseded and VOID ones]}; versions is empty before export.
        """
        if not _is_str(session_id):
            return _refuse("INVALID_ARGUMENT", "session_id must be a non-empty string.", "session_id")
        session = self._session_by_session_id(session_id)
        if session is None:
            return _refuse("SESSION_NOT_FOUND", f"No local session has session_id {session_id}.", "session_id")
        docs = self._docs_for(session_id)
        return {
            "session_id": session_id,
            "scheduled_session_id": session.scheduled_session_id,
            "current_version": docs[-1].version if docs else 0,
            "current_status": docs[-1].status if docs else None,
            "versions": [_wire_of(d.model_dump(), SESSION_WIRE_FIELDS) for d in docs],
        }

    # -- encounter claims ---------------------------------------------------- #

    @tool
    def export_encounter_claim(
        self,
        session_id: str,
        session_version: int,
        status: Literal["SUBMITTED", "VOID"],
        claim_id: Optional[str] = None,
    ) -> dict:
        """Derive and send a versioned encounter claim to the Medicaid fiscal agent from one session version.

        SUBMITTED requires the named session version to be the current FINAL version with minutes above 0, its
        authorization to cover the service date, the current authorization version not to be WITHDRAWN, and a
        student_medicaid_id on the local roster; minutes_billed equals the session's minutes_delivered and the
        charge comes from the contracted rate. VOID requires claim_id and a VOID session version and is terminal.

        Args:
            session_id: Source session business identifier, e.g. "SES-2026-40001".
            session_version: Integer session-documentation version to bill or void.
            status: SUBMITTED derives or corrects a claim, VOID voids the existing claim terminally.
            claim_id: Optional existing claim identifier for a correction or VOID; omit to open a new claim.

        Returns:
            The complete stored claim wire object for the new version (claim_id, version, supersedes_version,
            session_id, session_version, minutes_billed, procedure_code, charge_amount, status); a successful
            export is not a payment decision.
        """
        if not _is_str(session_id):
            return _refuse("INVALID_ARGUMENT", "session_id must be a non-empty string.", "session_id")
        if not _is_int(session_version) or session_version < 1:
            return _refuse(
                "INVALID_VERSION", f"session_version must be an integer of 1 or more, got {session_version!r}.", "session_version"
            )
        if status not in ("SUBMITTED", "VOID"):
            return _refuse("INVALID_STATUS", "status must be SUBMITTED or VOID.", "status")
        if claim_id is not None and not _is_str(claim_id):
            return _refuse("INVALID_ARGUMENT", "claim_id must be a non-empty string when supplied.", "claim_id")
        session = self._session_by_session_id(session_id)
        if session is None:
            return _refuse("SESSION_NOT_FOUND", f"No local session has session_id {session_id}.", "session_id")
        docs = self._docs_for(session_id)
        target = next((d for d in docs if d.version == session_version), None)
        if target is None:
            return _refuse(
                "SESSION_VERSION_NOT_FOUND",
                f"Session {session_id} has no exported version {session_version}.",
                "session_version",
            )

        if status == "SUBMITTED":
            if not docs or target.version != docs[-1].version:
                top = docs[-1].version if docs else 0
                return _refuse(
                    "SESSION_VERSION_NOT_CURRENT",
                    f"Session {session_id} version {session_version} is not current (current version is {top}); "
                    f"bill the current FINAL version.",
                    "session_version",
                )
            if target.status != "FINAL":
                return _refuse(
                    "SESSION_NOT_FINAL",
                    f"Session {session_id} version {session_version} is {target.status}; only a FINAL, non-voided "
                    f"version can be claimed.",
                    "session_version",
                )
            if target.minutes_delivered <= 0:
                return _refuse(
                    "ZERO_MINUTES",
                    f"Session {session_id} version {session_version} delivered 0 minutes; only delivered skilled "
                    f"time is billable.",
                    "session_version",
                )
            authorization = self.config.authorizations.get(
                f"{target.authorization_id}#{target.authorization_version}"
            )
            if authorization is None:
                return _refuse(
                    "AUTHORIZATION_NOT_RECEIVED",
                    f"Authorization {target.authorization_id} version {target.authorization_version} relied on by "
                    f"session {session_id} version {session_version} has not been received.",
                    "session_version",
                )
            start, end = _parse_date(authorization.start_date), _parse_date(authorization.end_date)
            day = _parse_date(target.session_date)
            if start is None or end is None or day is None or not (start <= day <= end):
                return _refuse(
                    "OUTSIDE_AUTHORIZATION_WINDOW",
                    f"Service date {target.session_date} is outside the authorized window "
                    f"{authorization.start_date}..{authorization.end_date}.",
                    "session_version",
                )
            current_auth = self._current_auth(target.authorization_id)
            if current_auth is not None and current_auth.status == "WITHDRAWN":
                return _refuse(
                    "AUTHORIZATION_WITHDRAWN",
                    f"Authorization {target.authorization_id} version {current_auth.version} is WITHDRAWN; no new "
                    f"claim can be submitted under it.",
                    "session_id",
                )
            roster = self.config.enrollments.get(target.student_ref)
            if roster is None or not _is_str(roster.student_medicaid_id):
                return _refuse(
                    "STUDENT_NOT_ENROLLED",
                    f"Student {target.student_ref} has no student_medicaid_id on the local roster; set the "
                    f"enrollment before claiming.",
                    "session_id",
                )
            procedure_code = self._procedure_for(target.service_type, target.group_size)
            rate_row = self.config.procedure_rates.get(procedure_code) if procedure_code else None
            if procedure_code is None or rate_row is None:
                return _refuse(
                    "NO_CONTRACTED_PROCEDURE",
                    f"No contracted procedure covers {target.service_type} with group_size {target.group_size}; "
                    f"individual SPEECH uses 92507, group SPEECH 92508 and individual therapy 97110.",
                    "session_version",
                )
            charge_amount = _money(target.minutes_delivered, rate_row.rate_per_minute)

            if claim_id is None:
                existing = [c for c in self.config.claims.values() if c.session_id == session_id]
                if existing:
                    open_ids = sorted({c.claim_id for c in existing})
                    return _refuse(
                        "CLAIM_EXISTS",
                        f"Session {session_id} already has claim(s) {open_ids}; pass claim_id to correct that claim "
                        f"with the next version.",
                        "claim_id",
                    )
                new_claim_id, seq = self._alloc_claim_id()
                new_version = 1
                supersedes = None
            else:
                versions = self._claim_versions(claim_id)
                if not versions:
                    return _refuse("CLAIM_NOT_FOUND", f"No local claim has claim_id {claim_id}.", "claim_id")
                current_claim = versions[-1]
                if current_claim.session_id != session_id:
                    return _refuse(
                        "CLAIM_SESSION_MISMATCH",
                        f"Claim {claim_id} bills session {current_claim.session_id}, not {session_id}.",
                        "claim_id",
                    )
                if current_claim.status == "VOID":
                    return _refuse(
                        "CLAIM_TERMINAL", f"Claim {claim_id} version {current_claim.version} is VOID and terminal.", "claim_id"
                    )
                new_claim_id = claim_id
                new_version = current_claim.version + 1
                supersedes = current_claim.version
                seq = self.config.claim_seq
            wire = {
                "claim_id": new_claim_id,
                "version": new_version,
                "supersedes_version": supersedes,
                "session_id": session_id,
                "session_version": session_version,
                "student_medicaid_id": roster.student_medicaid_id,
                "provider_id": target.provider_id,
                "service_type": target.service_type,
                "service_date": target.session_date,
                "minutes_billed": target.minutes_delivered,
                "procedure_code": procedure_code,
                "charge_amount": charge_amount,
                "currency": "USD",
                "status": "SUBMITTED",
            }
        else:
            if claim_id is None:
                return _refuse(
                    "CLAIM_ID_REQUIRED",
                    "A VOID claim version needs the claim_id of the claim to void.",
                    "claim_id",
                )
            versions = self._claim_versions(claim_id)
            if not versions:
                return _refuse("CLAIM_NOT_FOUND", f"No local claim has claim_id {claim_id}.", "claim_id")
            current_claim = versions[-1]
            if current_claim.session_id != session_id:
                return _refuse(
                    "CLAIM_SESSION_MISMATCH",
                    f"Claim {claim_id} bills session {current_claim.session_id}, not {session_id}.",
                    "claim_id",
                )
            if current_claim.status == "VOID":
                return _refuse(
                    "CLAIM_TERMINAL", f"Claim {claim_id} version {current_claim.version} is VOID and terminal.", "claim_id"
                )
            if target.status != "VOID":
                return _refuse(
                    "SESSION_VERSION_NOT_VOID",
                    f"Session {session_id} version {session_version} is {target.status}; a claim can only be voided "
                    f"against a VOID session version.",
                    "session_version",
                )
            new_claim_id = claim_id
            new_version = current_claim.version + 1
            supersedes = current_claim.version
            seq = self.config.claim_seq
            wire = {
                "claim_id": new_claim_id,
                "version": new_version,
                "supersedes_version": supersedes,
                "session_id": current_claim.session_id,
                "session_version": session_version,
                "student_medicaid_id": current_claim.student_medicaid_id,
                "provider_id": current_claim.provider_id,
                "service_type": current_claim.service_type,
                "service_date": current_claim.service_date,
                "minutes_billed": 0,
                "procedure_code": current_claim.procedure_code,
                "charge_amount": 0.0,
                "currency": current_claim.currency,
                "status": "VOID",
            }

        row = EncounterClaim(**wire)
        self.config.claims[f"{new_claim_id}#{new_version}"] = row
        if new_version == 1 and claim_id is None:
            self.config.claim_seq = seq
        return _wire_of(row.model_dump(), CLAIM_WIRE_FIELDS)

    @tool
    def list_encounter_claims(
        self, session_id: Optional[str] = None, current_status: Optional[Literal["SUBMITTED", "VOID"]] = None
    ) -> dict:
        """Discover exported claims by source session or current status, with staleness and payer outcome.

        Args:
            session_id: Optional source session business identifier filter.
            current_status: Optional SUBMITTED or VOID filter on the current claim version.

        Returns:
            {"claims": [{claim_id, session_id, current_version, current_status, current_charge_amount,
            latest_remittance_status, stale}]}; use get_encounter_claim for the full wire history.
        """
        if session_id is not None and not _is_str(session_id):
            return _refuse("INVALID_ARGUMENT", "session_id must be a non-empty string when supplied.", "session_id")
        if current_status is not None and current_status not in ("SUBMITTED", "VOID"):
            return _refuse("INVALID_STATUS", "current_status must be SUBMITTED or VOID.", "current_status")
        groups: Dict[str, List[EncounterClaim]] = {}
        for claim in self.config.claims.values():
            groups.setdefault(claim.claim_id, []).append(claim)
        items = []
        for claim_id in sorted(groups):
            versions = sorted(groups[claim_id], key=lambda c: c.version)
            current = versions[-1]
            if session_id is not None and current.session_id != session_id:
                continue
            if current_status is not None and current.status != current_status:
                continue
            items.append(
                {
                    "claim_id": claim_id,
                    "session_id": current.session_id,
                    "current_version": current.version,
                    "current_status": current.status,
                    "current_charge_amount": current.charge_amount,
                    "latest_remittance_status": self._latest_remittance_status(claim_id, current.version),
                    "stale": self._claim_stale(current),
                }
            )
        return {"claims": items}

    @tool
    def get_encounter_claim(self, claim_id: str) -> dict:
        """Read every version of one claim and show whether it is stale against the session's current version.

        Args:
            claim_id: Claim business identifier, e.g. "CLM-2026-50001".

        Returns:
            {"claim_id", "session_id", "current_version", "current_status", "session_current_version", "stale",
            "versions": [all claim wire versions ordered by version]}; stale is true for a current SUBMITTED
            claim that no longer matches the session's current version.
        """
        if not _is_str(claim_id):
            return _refuse("INVALID_ARGUMENT", "claim_id must be a non-empty string.", "claim_id")
        versions = self._claim_versions(claim_id)
        if not versions:
            return _refuse("CLAIM_NOT_FOUND", f"No local claim has claim_id {claim_id}.", "claim_id")
        current = versions[-1]
        docs = self._docs_for(current.session_id)
        return {
            "claim_id": claim_id,
            "session_id": current.session_id,
            "current_version": current.version,
            "current_status": current.status,
            "session_current_version": docs[-1].version if docs else 0,
            "stale": self._claim_stale(current),
            "versions": [_wire_of(c.model_dump(), CLAIM_WIRE_FIELDS) for c in versions],
        }

    # -- remittance advices -------------------------------------------------- #

    @tool
    def import_remittance_advice(
        self,
        remittance_id: str,
        version: int,
        supersedes_version: Optional[int],
        claim_id: str,
        claim_version: int,
        student_medicaid_id: str,
        paid_amount: float,
        currency: str,
        claim_status: Literal["PAID", "DENIED", "PENDING"],
        denial_reason: Optional[
            Literal["SUPERSEDED_AUTHORIZATION", "NOT_ENROLLED", "OUTSIDE_AUTHORIZATION"]
        ],
        paid_on: str,
        status: Literal["FINAL"],
    ) -> dict:
        """Store a fiscal-agent remittance advice exactly as sent, including PAID, DENIED and PENDING outcomes.

        An exact duplicate (same remittance_id and version with identical values) is refused with no write. A
        remittance naming a claim version this practice never sent is stored as unmatched. DENIED requires a
        denial_reason and a zero paid_amount; PAID and PENDING require a null denial_reason.

        Args:
            remittance_id: Payer business identifier, same across versions, e.g. "RA-2026-0374".
            version: Integer version starting at 1; the highest version received is current.
            supersedes_version: Immediately preceding version of the same remittance_id; null only at version 1.
            claim_id: Claim identifier named by the payer, e.g. "CLM-2026-40218".
            claim_version: Integer claim version named by the payer.
            student_medicaid_id: Medicaid identifier echoed by the payer, e.g. "IA-88213007".
            paid_amount: Non-negative USD amount at cent precision; 0.0 for DENIED.
            currency: Must be "USD".
            claim_status: PAID, DENIED or PENDING.
            denial_reason: SUPERSEDED_AUTHORIZATION, NOT_ENROLLED or OUTSIDE_AUTHORIZATION when DENIED; null
                otherwise.
            paid_on: America/Chicago payment or remittance date, "YYYY-MM-DD"; must not precede the claim's
                service date when the claim is matched.
            status: Must be "FINAL".

        Returns:
            {"imported": the stored wire object, "matched_claim": bool, "claim_current": bool} where
            claim_current is true only when the named claim version is that claim's current version.
        """
        if not _is_str(remittance_id):
            return _refuse("INVALID_ARGUMENT", "remittance_id must be a non-empty string.", "remittance_id")
        if not _is_int(version) or version < 1:
            return _refuse("INVALID_VERSION", f"version must be an integer of 1 or more, got {version!r}.", "version")
        if version == 1:
            if supersedes_version is not None:
                return _refuse(
                    "SUPERSEDES_MISMATCH",
                    f"supersedes_version must be null at version 1, got {supersedes_version!r}.",
                    "supersedes_version",
                )
        elif not _is_int(supersedes_version) or supersedes_version != version - 1:
            return _refuse(
                "SUPERSEDES_MISMATCH",
                f"supersedes_version must be {version - 1} for version {version}, got {supersedes_version!r}.",
                "supersedes_version",
            )
        if not _is_str(claim_id):
            return _refuse("INVALID_ARGUMENT", "claim_id must be a non-empty string.", "claim_id")
        if not _is_int(claim_version) or claim_version < 1:
            return _refuse(
                "INVALID_VERSION", f"claim_version must be an integer of 1 or more, got {claim_version!r}.", "claim_version"
            )
        if not _is_str(student_medicaid_id):
            return _refuse(
                "INVALID_ARGUMENT", "student_medicaid_id must be a non-empty string.", "student_medicaid_id"
            )
        if not _is_cent_amount(paid_amount):
            return _refuse(
                "INVALID_AMOUNT",
                f"paid_amount must be a non-negative USD amount at cent precision, got {paid_amount!r}.",
                "paid_amount",
            )
        if currency != "USD":
            return _refuse("INVALID_CURRENCY", f"currency must be USD, got {currency!r}.", "currency")
        if claim_status not in ("PAID", "DENIED", "PENDING"):
            return _refuse(
                "INVALID_CLAIM_STATUS", "claim_status must be PAID, DENIED or PENDING.", "claim_status"
            )
        if claim_status == "DENIED":
            if denial_reason not in DENIAL_REASONS:
                return _refuse(
                    "INVALID_DENIAL_REASON",
                    f"A DENIED remittance needs denial_reason in {list(DENIAL_REASONS)}, got {denial_reason!r}.",
                    "denial_reason",
                )
            if float(paid_amount) != 0.0:
                return _refuse(
                    "INVALID_AMOUNT", f"A DENIED remittance must carry paid_amount 0.0, got {paid_amount!r}.", "paid_amount"
                )
        elif denial_reason is not None:
            return _refuse(
                "INVALID_DENIAL_REASON",
                f"denial_reason must be null unless the claim was denied, got {denial_reason!r}.",
                "denial_reason",
            )
        if _parse_date(paid_on) is None:
            return _refuse("INVALID_DATE", f"paid_on must be a calendar date 'YYYY-MM-DD', got {paid_on!r}.", "paid_on")
        if status != "FINAL":
            return _refuse("INVALID_STATUS", 'status must be "FINAL".', "status")

        matched = self._remittance_matched(claim_id, claim_version)
        claim_current = self._remittance_claim_current(claim_id, claim_version)
        if matched:
            claim = self.config.claims[f"{claim_id}#{claim_version}"]
            service_day = _parse_date(claim.service_date)
            if service_day is not None and _parse_date(paid_on) < service_day:
                return _refuse(
                    "PAID_ON_BEFORE_SERVICE",
                    f"paid_on {paid_on} precedes the service date {claim.service_date} of claim {claim_id} version "
                    f"{claim_version}.",
                    "paid_on",
                )

        wire = {
            "remittance_id": remittance_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "claim_id": claim_id,
            "claim_version": claim_version,
            "student_medicaid_id": student_medicaid_id,
            "paid_amount": float(paid_amount),
            "currency": currency,
            "claim_status": claim_status,
            "denial_reason": denial_reason,
            "paid_on": paid_on,
            "status": status,
        }
        key = f"{remittance_id}#{version}"
        existing = self.config.remittances.get(key)
        if existing is not None:
            if _wire_of(existing.model_dump(), REMIT_WIRE_FIELDS) == wire:
                return _refuse(
                    "DUPLICATE_IMPORT",
                    f"Remittance advice {remittance_id} version {version} already exists with identical values.",
                    "version",
                )
            return _refuse(
                "VERSION_CONFLICT",
                f"Remittance advice {remittance_id} version {version} already exists with different values; "
                f"received records are immutable, so the payer must issue a new version.",
                "version",
            )

        row = ReceivedRemittanceAdvice(
            **wire, current=True, matched_claim=matched, claim_current=claim_current
        )
        self.config.remittances[key] = row
        group = self._remittance_versions(remittance_id)
        top = max(r.version for r in group)
        for stored in group:
            stored.current = stored.version == top
        return {
            "imported": _wire_of(row.model_dump(), REMIT_WIRE_FIELDS),
            "matched_claim": matched,
            "claim_current": claim_current,
        }

    @tool
    def list_remittance_advices(
        self,
        remittance_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """Read received remittance advices by remittance or claim, retaining every wire field and version.

        Args:
            remittance_id: Optional payer business identifier filter.
            claim_id: Optional claim identifier filter.
            current_only: Optional; true returns only the highest version received per remittance_id.

        Returns:
            {"remittances": [{"remittance": full wire object, "current": bool, "matched_claim": bool,
            "claim_current": bool}]} ordered by remittance_id then version.
        """
        if remittance_id is not None and not _is_str(remittance_id):
            return _refuse("INVALID_ARGUMENT", "remittance_id must be a non-empty string when supplied.", "remittance_id")
        if claim_id is not None and not _is_str(claim_id):
            return _refuse("INVALID_ARGUMENT", "claim_id must be a non-empty string when supplied.", "claim_id")
        if current_only is not None and not isinstance(current_only, bool):
            return _refuse("INVALID_ARGUMENT", "current_only must be a boolean when supplied.", "current_only")
        rows = sorted(
            self.config.remittances.values(), key=lambda r: (r.remittance_id, r.version)
        )
        items = []
        for row in rows:
            if remittance_id is not None and row.remittance_id != remittance_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if current_only and not row.current:
                continue
            items.append(
                {
                    "remittance": _wire_of(row.model_dump(), REMIT_WIRE_FIELDS),
                    "current": bool(row.current),
                    "matched_claim": self._remittance_matched(row.claim_id, row.claim_version),
                    "claim_current": self._remittance_claim_current(row.claim_id, row.claim_version),
                }
            )
        return {"remittances": items}

    # -- roster -------------------------------------------------------------- #

    @tool
    def set_student_enrollment(self, student_ref: str, student_medicaid_id: str) -> dict:
        """Create or correct the local student_ref to student_medicaid_id mapping used for future claims.

        Already exported claims and imported remittances keep their stored student_medicaid_id; only later
        export_encounter_claim calls use the new mapping, and an issued claim is corrected only by a higher
        claim version.

        Args:
            student_ref: Student display reference, e.g. "STU-107455".
            student_medicaid_id: Medicaid identifier to use on future claims, e.g. "IA-88213007".

        Returns:
            {"student_ref", "student_medicaid_id", "created"} where created is true for a new roster row and
            false when an existing row was corrected.
        """
        if not _is_str(student_ref):
            return _refuse("INVALID_ARGUMENT", "student_ref must be a non-empty string.", "student_ref")
        if not _is_str(student_medicaid_id):
            return _refuse(
                "INVALID_ARGUMENT", "student_medicaid_id must be a non-empty string.", "student_medicaid_id"
            )
        created = student_ref not in self.config.enrollments
        self.config.enrollments[student_ref] = StudentServiceRoster(
            student_ref=student_ref, student_medicaid_id=student_medicaid_id
        )
        return {
            "student_ref": student_ref,
            "student_medicaid_id": student_medicaid_id,
            "created": created,
        }

    @tool
    def list_student_enrollments(self, student_ref: Optional[str] = None) -> dict:
        """Read the local student-to-Medicaid identifier mapping used for claim construction.

        Args:
            student_ref: Optional student display reference filter.

        Returns:
            {"enrollments": [{"student_ref", "student_medicaid_id"}]} ordered by student_ref; a student without
            a row cannot be claimed.
        """
        if student_ref is not None and not _is_str(student_ref):
            return _refuse("INVALID_ARGUMENT", "student_ref must be a non-empty string when supplied.", "student_ref")
        rows = sorted(self.config.enrollments.values(), key=lambda r: r.student_ref)
        items = [
            {"student_ref": row.student_ref, "student_medicaid_id": row.student_medicaid_id}
            for row in rows
            if student_ref is None or row.student_ref == student_ref
        ]
        return {"enrollments": items}


def advance(state: dict, new_time: str) -> dict:
    """Advance the environment clock; no business effect is applied early."""
    if _parse_instant(new_time) is None:
        raise ValueError(f"new_time {new_time!r} is not a valid ISO 8601 instant")
    updated = dict(state or {})
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = WillowTherapyServices
