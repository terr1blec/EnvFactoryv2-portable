"""VoltLine Electrical environment: Mill District storefront sign electrical connections.

VoltLine Electrical's project coordinator imports versioned electrical work orders for the
Mill District storefront sign (SITE-MD-14 / PKG-MD14-STOREFRONT), verifies the cited City of
Bend sign-permit decision, schedules licensed electricians, records City electrical inspection
requests and results, and exports versioned electrical completions and retirements to
Summit Sign Works.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SITE_ID = "SITE-MD-14"
SIGN_PACKAGE_ID = "PKG-MD14-STOREFRONT"
SIGN_ORDER_ID = "SO-2026-0017"
PROJECT_TIME_ZONE = "America/Los_Angeles"
SEASON_START = date(2026, 3, 1)
SEASON_END = date(2026, 10, 31)
SERVICE_VOLTAGE = 120
ELECTRICAL_JURISDICTION = "City of Bend Building Safety Division"
OPERATOR = "VoltLine Electrical Project Coordinator"
PERMIT_LOOKUP_SOURCE = "CITY_OF_BEND_PERMIT_LOOKUP"

try:  # pragma: no cover - tz database is present on normal hosts
    _LA_TZ = ZoneInfo(PROJECT_TIME_ZONE)
except Exception:  # pragma: no cover
    _LA_TZ = timezone(timedelta(hours=-7))


# --------------------------------------------------------------------------------------
# Refusal plumbing
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(exc: _Refusal) -> dict:
    body = {"code": exc.code, "message": exc.message}
    if exc.field:
        body["field"] = exc.field
    return {"error": body}


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer; received {value!r}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer greater than or equal to {minimum}; received {value}.",
            field,
        )
    return value


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; received {value!r}.", field)
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; received {value!r}.", field)
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a YYYY-MM-DD date string; received {value!r}.",
            field,
        )
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be formatted YYYY-MM-DD; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {value!r}.", field)


def _parse_dt(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp string; received {value!r}.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} is not a valid ISO 8601 timestamp: {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset (wire timestamps are ISO 8601 UTC); received {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_dt(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_date(value: date) -> str:
    return value.isoformat()


def _tz(name: str):
    try:
        return ZoneInfo(name)
    except Exception:  # pragma: no cover
        return _LA_TZ


def _local_date(instant: datetime, tz_name: str = PROJECT_TIME_ZONE) -> date:
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(_tz(tz_name)).date()


def _norm(value):
    """Normalize a dumped state fragment so dict/JSON representations compare equal."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _norm(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    return value


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------
class ProjectScope(BaseModel):
    """Fixed local reference for the one 2026 Mill District storefront package."""

    site_id: str = Field(default=SITE_ID, description="Permitted site identifier; always SITE-MD-14.")
    sign_package_id: str = Field(
        default=SIGN_PACKAGE_ID, description="Sign package identifier; always PKG-MD14-STOREFRONT."
    )
    sign_order_id: str = Field(
        default=SIGN_ORDER_ID, description="Known sign-order subject; always SO-2026-0017."
    )
    time_zone: str = Field(
        default=PROJECT_TIME_ZONE,
        description="IANA time zone for calendar-date and season comparisons.",
    )
    season_start: date = Field(
        default=SEASON_START, description="First calendar date of the 2026 build-out season."
    )
    season_end: date = Field(
        default=SEASON_END, description="Last calendar date of the 2026 build-out season."
    )
    electrical_jurisdiction: str = Field(
        default=ELECTRICAL_JURISDICTION, description="Electrical inspection authority."
    )
    service_voltage: int = Field(
        default=SERVICE_VOLTAGE,
        ge=1,
        description="Required service voltage in volts for this package; 120.",
    )


class Electrician(BaseModel):
    """Seeded credential reference used to select a licensed electrician."""

    electrician_id: str = Field(description="Local identifier used to schedule work.")
    name: str = Field(description="Electrician display name.")
    license_number: str = Field(description="Oregon electrical license number.")
    license_class: Literal[
        "GENERAL_SUPERVISING", "GENERAL_JOURNEYMAN", "LIMITED_JOURNEYMAN_SIGN", "APPRENTICE"
    ] = Field(
        description="Oregon license class; only the two general classes cover PRIMARY_CONNECTION_AND_LOW_VOLTAGE."
    )
    license_expires_on: date = Field(description="Last calendar date the license is valid.")
    employer_party_id: str = Field(description="Employer party; must be PARTY-VLE for scheduling.")


class ElectricalWorkOrder(BaseModel):
    """Received Summit Sign Works work order; immutable version, highest version is current."""

    electrical_work_order_id: str = Field(description="Business identifier; stable across versions.")
    version: int = Field(ge=1, description="Integer version; highest version is current.")
    status: Literal["ISSUED"] = Field(description="Work-order status; the declared wire value is ISSUED.")
    sign_order_id: str = Field(description="Cited sign order; must equal SO-2026-0017.")
    sign_order_version: int = Field(ge=1, description="Cited sign-order version.")
    permit_decision_id: str = Field(description="City sign-permit decision cited by the work order.")
    permit_decision_version: int = Field(ge=1, description="Cited permit-decision version.")
    site_id: str = Field(description="Site identifier; must equal SITE-MD-14.")
    scope: Literal["PRIMARY_CONNECTION_AND_LOW_VOLTAGE"] = Field(
        description="Electrical scope; must equal PRIMARY_CONNECTION_AND_LOW_VOLTAGE."
    )
    electrical_load_watts: int = Field(
        ge=1, description="Approved electrical load in watts; measured load may not exceed it."
    )
    service_voltage: int = Field(ge=1, description="Service voltage in volts; must be 120.")
    requested_completion_date: date = Field(
        description="Requested completion date in America/Los_Angeles."
    )
    issued_at: datetime = Field(description="ISO 8601 UTC issue instant.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version for this business ID, or null for version 1."
    )


class PermitVerification(BaseModel):
    """Local record of a City of Bend permit lookup against the cited permit decision."""

    permit_verification_id: str = Field(description="Local identifier generated on recording.")
    electrical_work_order_id: str = Field(description="Work order verified.")
    electrical_work_order_version: int = Field(ge=1, description="Work-order version verified.")
    permit_decision_id: str = Field(description="Permit decision ID copied from the work order.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version copied from the work order.")
    sign_order_id: str = Field(description="Sign order ID copied from the work order.")
    sign_order_version: int = Field(ge=1, description="Sign order version copied from the work order.")
    observed_status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"] = Field(
        description="Observed City decision; only APPROVED authorizes scheduling."
    )
    verified_at: datetime = Field(description="ISO 8601 UTC instant of the portal check.")
    status: Literal["ACTIVE", "VOID"] = Field(
        default="ACTIVE",
        description="ACTIVE or VOID; VOID observations no longer govern even if later than the replacement.",
    )
    voided_at: Optional[datetime] = Field(
        default=None,
        description="When void_permit_verification retired the observation; null while ACTIVE.",
    )
    source: Literal["CITY_OF_BEND_PERMIT_LOOKUP"] = Field(
        default=PERMIT_LOOKUP_SOURCE, description="Fixed local source label."
    )
    verifying_user: Literal["VoltLine Electrical Project Coordinator"] = Field(
        default=OPERATOR, description="Fixed signed-in operator label."
    )


class WorkAssignment(BaseModel):
    """Local schedule of the licensed electrician who will perform the work."""

    assignment_id: str = Field(description="Local identifier generated on scheduling.")
    electrical_work_order_id: str = Field(description="Work order scheduled.")
    electrical_work_order_version: int = Field(ge=1, description="Work-order version scheduled.")
    scheduled_date: date = Field(description="Work date in America/Los_Angeles.")
    scheduled_window: Literal["MORNING", "AFTERNOON", "ALL_DAY"] = Field(
        description="MORNING, AFTERNOON or ALL_DAY in America/Los_Angeles."
    )
    electrician_id: str = Field(description="Assigned electrician from list_electricians.")
    crew_size: int = Field(ge=1, description="Number of electricians assigned; at least 1.")
    status: Literal["SCHEDULED", "SUPERSEDED", "COMPLETED"] = Field(
        description="SCHEDULED, SUPERSEDED or COMPLETED."
    )
    created_at: datetime = Field(description="ISO 8601 UTC creation instant.")


class CompletionDraft(BaseModel):
    """Local unsent working copy of the electrical completion."""

    draft_id: str = Field(description="Local identifier generated on first save.")
    electrical_work_order_id: str = Field(description="Work order being completed.")
    electrical_work_order_version: int = Field(ge=1, description="Work-order version being completed.")
    completed_at: datetime = Field(description="ISO 8601 UTC instant wiring was completed.")
    circuit_count: int = Field(ge=1, description="Number of sign circuits; at least 1.")
    measured_load_watts: int = Field(ge=0, description="Measured load in watts.")
    notes: str = Field(description="Completion note carried to the wire.")
    status: Literal["DRAFT", "DISCARDED", "EXPORTED"] = Field(
        description="DRAFT, DISCARDED or EXPORTED."
    )
    created_at: datetime = Field(description="ISO 8601 UTC creation instant.")
    updated_at: datetime = Field(description="ISO 8601 UTC last-change instant.")


class InspectionRecord(BaseModel):
    """Local record of a City of Bend electrical inspection request and its AHJ result."""

    inspection_id: str = Field(description="Local identifier generated on request.")
    electrical_work_order_id: str = Field(description="Work order inspected.")
    electrical_work_order_version: int = Field(ge=1, description="Work-order version inspected.")
    permit_decision_id: str = Field(description="Permit decision copied from the work order.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version copied from the work order.")
    inspection_type: Literal["FINAL", "REINSPECTION"] = Field(description="FINAL or REINSPECTION.")
    work_completed_at: datetime = Field(description="Completion instant copied from the active draft.")
    requested_at: datetime = Field(description="ISO 8601 UTC request instant.")
    timing_status: Literal["ON_TIME", "LATE"] = Field(
        description="ON_TIME when requested within 24 hours of completion; otherwise LATE."
    )
    status: Literal["REQUESTED", "RESULTED"] = Field(description="REQUESTED or RESULTED.")
    result_code: Optional[
        Literal["APPROVED", "DENIED", "PARTIAL", "NO_ACCESS", "NOT_READY", "INFORMATION_ONLY"]
    ] = Field(default=None, description="AHJ result code; null while requested.")
    inspected_at: Optional[datetime] = Field(default=None, description="ISO 8601 UTC inspection instant.")
    comments: Optional[str] = Field(default=None, description="AHJ comments; a DENIED result cites the correction.")
    correction_due_date: Optional[date] = Field(
        default=None, description="For DENIED, inspected_at's local date plus 20 calendar days."
    )


class ElectricalCompletion(BaseModel):
    """VoltLine-owned versioned completion wire exported to Summit Sign Works."""

    electrical_completion_id: str = Field(description="Business identifier; stable across correction versions.")
    version: int = Field(ge=1, description="Integer version; highest version is current.")
    status: Literal["COMPLETED", "SUPERSEDED"] = Field(description="COMPLETED or SUPERSEDED.")
    electrical_work_order_id: str = Field(description="Work order completed.")
    electrical_work_order_version: int = Field(ge=1, description="Work-order version cited by this version.")
    permit_decision_id: str = Field(description="Permit decision derived from the work order.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version derived from the work order.")
    completed_at: datetime = Field(description="ISO 8601 UTC wiring-completion instant.")
    circuit_count: int = Field(ge=1, description="Number of sign circuits; at least 1.")
    measured_load_watts: int = Field(ge=0, description="Measured load in watts.")
    inspection_status: Literal["PASSED"] = Field(description="PASSED, derived from the approving inspection.")
    notes: str = Field(description="Completion note carried from the draft.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior completion version for this ID, or null for version 1."
    )


def _default_project_scope() -> ProjectScope:
    return ProjectScope()


def _default_electricians() -> Dict[str, Electrician]:
    rows = [
        Electrician(
            electrician_id="ELEC-VLE-001",
            name="M. Reyes",
            license_number="OR-EL-48291",
            license_class="GENERAL_JOURNEYMAN",
            license_expires_on=date(2027, 3, 31),
            employer_party_id="PARTY-VLE",
        ),
        Electrician(
            electrician_id="ELEC-VLE-002",
            name="T. Nguyen",
            license_number="OR-EL-55104",
            license_class="LIMITED_JOURNEYMAN_SIGN",
            license_expires_on=date(2027, 1, 31),
            employer_party_id="PARTY-VLE",
        ),
    ]
    return {row.electrician_id: row for row in rows}


class MainModel(BaseModel):
    """Complete VoltLine Electrical state."""

    current_time: str = Field(
        default="2026-04-06T16:00:00+00:00",
        description="Runtime-owned ISO 8601 instant used as 'now' by every tool.",
    )
    project_scope: ProjectScope = Field(
        default_factory=_default_project_scope,
        description="Fixed local reference for the one Mill District storefront package.",
    )
    electricians: Dict[str, Electrician] = Field(
        default_factory=_default_electricians, description="Seeded electrician credential reference keyed by id."
    )
    electrical_work_orders: Dict[str, ElectricalWorkOrder] = Field(
        default_factory=dict,
        description="Received work-order versions keyed by '<work_order_id>:v<version>'.",
    )
    permit_verifications: Dict[str, PermitVerification] = Field(
        default_factory=dict, description="Local permit-lookup observations keyed by verification id."
    )
    work_assignments: Dict[str, WorkAssignment] = Field(
        default_factory=dict, description="Local electrician assignments keyed by assignment id."
    )
    completion_drafts: Dict[str, CompletionDraft] = Field(
        default_factory=dict, description="Local unsent completion drafts keyed by draft id."
    )
    inspections: Dict[str, InspectionRecord] = Field(
        default_factory=dict, description="Local inspection requests and results keyed by inspection id."
    )
    electrical_completions: Dict[str, ElectricalCompletion] = Field(
        default_factory=dict, description="Exported completion versions keyed by '<completion_id>:v<version>'."
    )
    permit_verification_seq: int = Field(default=0, ge=0, description="Last issued permit-verification number.")
    assignment_seq: int = Field(default=0, ge=0, description="Last issued assignment number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft number.")
    inspection_seq: int = Field(default=0, ge=0, description="Last issued inspection number.")


AUTHORING_POLICY = {
    "seed": ["/project_scope", "/electricians"],
    "advance": [],
    "protected": [],
    "collections": {"/electricians": {"key": "electrician_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for authored state; never mutates its inputs."""
    if mode not in ("seed", "advance"):
        return

    scope = after.get("project_scope") or {}
    scope_site = scope.get("site_id", SITE_ID)
    scope_order = scope.get("sign_order_id", SIGN_ORDER_ID)

    before_wo = _norm(before.get("electrical_work_orders") or {})
    after_wo = after.get("electrical_work_orders") or {}
    after_wo_n = _norm(after_wo)
    for key, old in before_wo.items():
        if key in after_wo_n and after_wo_n[key] != old:
            raise ValueError(
                f"electrical_work_orders[{key}] is an immutable received version; received field "
                f"values must not change (expected {old!r}, got {after_wo_n[key]!r}). A correction "
                f"arrives as a new version of the same electrical_work_order_id."
            )

    before_c = _norm(before.get("electrical_completions") or {})
    after_c = after.get("electrical_completions") or {}
    after_c_n = _norm(after_c)
    for key, old in before_c.items():
        if key in after_c_n and after_c_n[key] != old:
            raise ValueError(
                f"electrical_completions[{key}] is an immutable exported version; exported field "
                f"values must not change (expected {old!r}, got {after_c_n[key]!r}). A correction is "
                f"a new version with supersedes_version set to the prior version."
            )

    grouped_wo: Dict[str, Dict[int, dict]] = {}
    for rec in after_wo.values():
        grouped_wo.setdefault(rec.get("electrical_work_order_id"), {})[int(rec.get("version") or 0)] = rec
    for wo_id, versions in grouped_wo.items():
        prev = None
        for expected, ver in enumerate(sorted(versions), start=1):
            rec = versions[ver]
            if ver != expected:
                raise ValueError(
                    f"electrical_work_orders[{wo_id}] must hold versions 1..N without gaps; found "
                    f"version {ver} where version {expected} was expected."
                )
            if _norm(rec.get("supersedes_version")) != prev:
                raise ValueError(
                    f"electrical_work_orders[{wo_id}] version {ver} must set supersedes_version to "
                    f"{prev!r}; got {rec.get('supersedes_version')!r}."
                )
            if rec.get("site_id") != scope_site:
                raise ValueError(
                    f"electrical_work_orders[{wo_id}] version {ver} must use site_id {scope_site!r}; "
                    f"got {rec.get('site_id')!r}."
                )
            if rec.get("sign_order_id") != scope_order:
                raise ValueError(
                    f"electrical_work_orders[{wo_id}] version {ver} must cite sign_order_id "
                    f"{scope_order!r}; got {rec.get('sign_order_id')!r}."
                )
            prev = ver

    grouped_c: Dict[str, Dict[int, dict]] = {}
    for rec in after_c.values():
        grouped_c.setdefault(rec.get("electrical_completion_id"), {})[int(rec.get("version") or 0)] = rec
    current_completed: Dict[str, str] = {}
    for cid, versions in grouped_c.items():
        prev = None
        first = None
        for expected, ver in enumerate(sorted(versions), start=1):
            rec = versions[ver]
            if ver != expected:
                raise ValueError(
                    f"electrical_completions[{cid}] must hold versions 1..N without gaps; found "
                    f"version {ver} where version {expected} was expected."
                )
            if _norm(rec.get("supersedes_version")) != prev:
                raise ValueError(
                    f"electrical_completions[{cid}] version {ver} must set supersedes_version to "
                    f"{prev!r}; got {rec.get('supersedes_version')!r}."
                )
            if first is None:
                first = rec
            else:
                if _norm(rec.get("electrical_work_order_id")) != _norm(first.get("electrical_work_order_id")):
                    raise ValueError(
                        f"electrical_completions[{cid}] version {ver} may not change "
                        f"electrical_work_order_id (was {first.get('electrical_work_order_id')!r}); a "
                        f"different subject requires a new electrical_completion_id."
                    )
                if _norm(rec.get("completed_at")) != _norm(first.get("completed_at")):
                    raise ValueError(
                        f"electrical_completions[{cid}] version {ver} may not change completed_at "
                        f"(was {first.get('completed_at')!r}); a different event time requires a new "
                        f"electrical_completion_id with the old ID retired as SUPERSEDED."
                    )
            prev = ver
        latest = versions[max(versions)]
        wo_ref = f"{latest.get('electrical_work_order_id')}:v{latest.get('electrical_work_order_version')}"
        if wo_ref not in after_wo:
            raise ValueError(
                f"electrical_completions[{cid}] cites electrical work order {wo_ref!r}, which is not "
                f"present in electrical_work_orders."
            )
        if latest.get("status") == "COMPLETED":
            wo_id = latest.get("electrical_work_order_id")
            if wo_id in current_completed:
                raise ValueError(
                    f"electrical_work_orders[{wo_id}] already has current COMPLETED completion "
                    f"{current_completed[wo_id]!r}; retire it as SUPERSEDED before another completion "
                    f"ID becomes current."
                )
            current_completed[wo_id] = cid


DATABASE_SCHEMA = [
    ProjectScope,
    Electrician,
    ElectricalWorkOrder,
    PermitVerification,
    WorkAssignment,
    CompletionDraft,
    InspectionRecord,
    ElectricalCompletion,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Serializers
# --------------------------------------------------------------------------------------
def _wo_wire(wo: ElectricalWorkOrder) -> dict:
    return {
        "electrical_work_order_id": wo.electrical_work_order_id,
        "version": wo.version,
        "status": wo.status,
        "sign_order_id": wo.sign_order_id,
        "sign_order_version": wo.sign_order_version,
        "permit_decision_id": wo.permit_decision_id,
        "permit_decision_version": wo.permit_decision_version,
        "site_id": wo.site_id,
        "scope": wo.scope,
        "electrical_load_watts": wo.electrical_load_watts,
        "service_voltage": wo.service_voltage,
        "requested_completion_date": _fmt_date(wo.requested_completion_date),
        "issued_at": _fmt_dt(wo.issued_at),
        "supersedes_version": wo.supersedes_version,
    }


def _completion_wire(c: ElectricalCompletion) -> dict:
    return {
        "electrical_completion_id": c.electrical_completion_id,
        "version": c.version,
        "status": c.status,
        "electrical_work_order_id": c.electrical_work_order_id,
        "electrical_work_order_version": c.electrical_work_order_version,
        "permit_decision_id": c.permit_decision_id,
        "permit_decision_version": c.permit_decision_version,
        "completed_at": _fmt_dt(c.completed_at),
        "circuit_count": c.circuit_count,
        "measured_load_watts": c.measured_load_watts,
        "inspection_status": c.inspection_status,
        "notes": c.notes,
        "supersedes_version": c.supersedes_version,
    }


def _verification_out(v: PermitVerification) -> dict:
    return {
        "permit_verification_id": v.permit_verification_id,
        "electrical_work_order_id": v.electrical_work_order_id,
        "electrical_work_order_version": v.electrical_work_order_version,
        "permit_decision_id": v.permit_decision_id,
        "permit_decision_version": v.permit_decision_version,
        "sign_order_id": v.sign_order_id,
        "sign_order_version": v.sign_order_version,
        "observed_status": v.observed_status,
        "verified_at": _fmt_dt(v.verified_at),
        "status": v.status,
        "voided_at": _fmt_dt(v.voided_at) if v.voided_at else None,
        "source": v.source,
        "verifying_user": v.verifying_user,
    }


def _assignment_out(a: WorkAssignment) -> dict:
    return {
        "assignment_id": a.assignment_id,
        "electrical_work_order_id": a.electrical_work_order_id,
        "electrical_work_order_version": a.electrical_work_order_version,
        "scheduled_date": _fmt_date(a.scheduled_date),
        "scheduled_window": a.scheduled_window,
        "electrician_id": a.electrician_id,
        "crew_size": a.crew_size,
        "status": a.status,
        "created_at": _fmt_dt(a.created_at),
    }


def _draft_out(d: CompletionDraft) -> dict:
    return {
        "draft_id": d.draft_id,
        "electrical_work_order_id": d.electrical_work_order_id,
        "electrical_work_order_version": d.electrical_work_order_version,
        "completed_at": _fmt_dt(d.completed_at),
        "circuit_count": d.circuit_count,
        "measured_load_watts": d.measured_load_watts,
        "notes": d.notes,
        "status": d.status,
        "created_at": _fmt_dt(d.created_at),
        "updated_at": _fmt_dt(d.updated_at),
    }


def _inspection_out(i: InspectionRecord) -> dict:
    return {
        "inspection_id": i.inspection_id,
        "electrical_work_order_id": i.electrical_work_order_id,
        "electrical_work_order_version": i.electrical_work_order_version,
        "permit_decision_id": i.permit_decision_id,
        "permit_decision_version": i.permit_decision_version,
        "inspection_type": i.inspection_type,
        "work_completed_at": _fmt_dt(i.work_completed_at),
        "requested_at": _fmt_dt(i.requested_at),
        "timing_status": i.timing_status,
        "status": i.status,
        "result_code": i.result_code,
        "inspected_at": _fmt_dt(i.inspected_at) if i.inspected_at else None,
        "comments": i.comments,
        "correction_due_date": _fmt_date(i.correction_due_date) if i.correction_due_date else None,
    }


def _electrician_out(e: Electrician) -> dict:
    return {
        "electrician_id": e.electrician_id,
        "name": e.name,
        "license_number": e.license_number,
        "license_class": e.license_class,
        "license_expires_on": _fmt_date(e.license_expires_on),
        "employer_party_id": e.employer_party_id,
    }


# --------------------------------------------------------------------------------------
# Record lookups
# --------------------------------------------------------------------------------------
def _wo_key(wo_id: str, version: int) -> str:
    return f"{wo_id}:v{version}"


def _completion_key(cid: str, version: int) -> str:
    return f"{cid}:v{version}"


def _wo_versions(work: MainModel, wo_id: str) -> List[ElectricalWorkOrder]:
    return sorted(
        (wo for wo in work.electrical_work_orders.values() if wo.electrical_work_order_id == wo_id),
        key=lambda wo: wo.version,
    )


def _completion_versions(work: MainModel, cid: str) -> List[ElectricalCompletion]:
    return sorted(
        (
            c
            for c in work.electrical_completions.values()
            if c.electrical_completion_id == cid
        ),
        key=lambda c: c.version,
    )


def _current_verification(
    work: MainModel, wo_id: str, wo_version: int
) -> Optional[PermitVerification]:
    candidates = [
        v
        for v in work.permit_verifications.values()
        if v.electrical_work_order_id == wo_id
        and v.electrical_work_order_version == wo_version
        and v.status == "ACTIVE"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda v: (v.verified_at, v.permit_verification_id))


def _approval_floor(
    work: MainModel, wo_id: str, wo_version: int
) -> Optional[PermitVerification]:
    """Earliest ACTIVE APPROVED observation for a work-order version (the original approval)."""
    candidates = [
        v
        for v in work.permit_verifications.values()
        if v.electrical_work_order_id == wo_id
        and v.electrical_work_order_version == wo_version
        and v.status == "ACTIVE"
        and v.observed_status == "APPROVED"
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda v: (v.verified_at, v.permit_verification_id))


def _latest_assignment(
    work: MainModel, wo_id: str, wo_version: int
) -> Optional[WorkAssignment]:
    candidates = [
        a
        for a in work.work_assignments.values()
        if a.electrical_work_order_id == wo_id and a.electrical_work_order_version == wo_version
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda a: (a.created_at, a.assignment_id))


def _active_draft(
    work: MainModel, wo_id: str, wo_version: int
) -> Optional[CompletionDraft]:
    candidates = [
        d
        for d in work.completion_drafts.values()
        if d.electrical_work_order_id == wo_id
        and d.electrical_work_order_version == wo_version
        and d.status == "DRAFT"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda d: (d.updated_at, d.draft_id))


def _latest_inspection_for(
    work: MainModel, wo_id: str, pd_id: str, pd_version: int
) -> Optional[InspectionRecord]:
    candidates = [
        i
        for i in work.inspections.values()
        if i.electrical_work_order_id == wo_id
        and i.permit_decision_id == pd_id
        and i.permit_decision_version == pd_version
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda i: (i.requested_at, i.inspection_id))


def _next_id(work: MainModel, attr: str, prefix: str, taken) -> str:
    number = getattr(work, attr) + 1
    while True:
        candidate = f"{prefix}-2026-{number:04d}"
        if candidate not in taken:
            setattr(work, attr, number)
            return candidate
        number += 1


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class VoltLineElectrical:
    """VoltLine Electrical project-coordinator environment for the Mill District sign connection."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal guards ----------------
    def _now(self, work: MainModel) -> datetime:
        return _parse_dt(work.current_time, "current_time")

    def _require_current_work_order(
        self, work: MainModel, wo_id: str, wo_version: int
    ) -> ElectricalWorkOrder:
        versions = _wo_versions(work, wo_id)
        target = next((wo for wo in versions if wo.version == wo_version), None)
        if target is None:
            raise _Refusal(
                "WORK_ORDER_NOT_FOUND",
                f"No electrical work order exists for {wo_id} version {wo_version}.",
                "electrical_work_order_version",
            )
        current = versions[-1]
        if current.version != wo_version:
            raise _Refusal(
                "WORK_ORDER_NOT_CURRENT",
                f"Electrical work order {wo_id} version {wo_version} is superseded; "
                f"the current version is {current.version}.",
                "electrical_work_order_version",
            )
        return target

    def _require_approved_verification(
        self, work: MainModel, wo: ElectricalWorkOrder
    ) -> PermitVerification:
        verification = _current_verification(work, wo.electrical_work_order_id, wo.version)
        if verification is None:
            raise _Refusal(
                "PERMIT_NOT_APPROVED",
                f"No permit verification is recorded for electrical work order "
                f"{wo.electrical_work_order_id} version {wo.version}; record the City of Bend "
                f"permit lookup for permit decision {wo.permit_decision_id} version "
                f"{wo.permit_decision_version} first.",
                "electrical_work_order_version",
            )
        if verification.observed_status != "APPROVED":
            raise _Refusal(
                "PERMIT_NOT_APPROVED",
                f"The current permit verification for electrical work order "
                f"{wo.electrical_work_order_id} version {wo.version} observed "
                f"{verification.observed_status}; a current APPROVED verification of permit "
                f"decision {wo.permit_decision_id} version {wo.permit_decision_version} is required.",
                "electrical_work_order_version",
            )
        return verification

    # ---------------- handoff: receive ----------------
    @tool
    def import_electrical_work_order(
        self,
        electrical_work_order_id: str,
        version: int,
        status: Literal["ISSUED"],
        sign_order_id: str,
        sign_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        site_id: str,
        scope: Literal["PRIMARY_CONNECTION_AND_LOW_VOLTAGE"],
        electrical_load_watts: int,
        service_voltage: int,
        requested_completion_date: str,
        issued_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive one versioned electrical work order from Summit Sign Works and store it verbatim.

        Accepts exactly the fourteen wire keys. A business ID opens at version 1 with
        supersedes_version null; later versions must be current+1 naming the immediately prior
        version. Site, sign order, scope, status, voltage and season are checked, issued_at may
        not be in the future, and a received version is immutable.

        Args:
            electrical_work_order_id: Business identifier; stable across versions, e.g. EW-2026-0009.
            version: Integer version; highest version per business ID is current.
            status: Wire status; only ISSUED is accepted.
            sign_order_id: Cited sign order; must be SO-2026-0017.
            sign_order_version: Cited sign-order version, at least 1.
            permit_decision_id: City sign-permit decision cited by the work order.
            permit_decision_version: Cited permit-decision version, at least 1.
            site_id: Site identifier; must be SITE-MD-14.
            scope: Electrical scope; only PRIMARY_CONNECTION_AND_LOW_VOLTAGE is accepted.
            electrical_load_watts: Approved load in integer watts, at least 1.
            service_voltage: Service voltage in integer volts; must be 120 for this package.
            requested_completion_date: Requested completion date, YYYY-MM-DD in America/Los_Angeles.
            issued_at: ISO 8601 UTC issue instant; may not be later than the current time.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored work-order wire object with all fourteen keys, exactly as received. Refusals
            return {"error": {code, message, field}} and leave state unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            ver = _as_int(version, "version", 1)
            status_text = _as_str(status, "status")
            if status_text != "ISSUED":
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status must be ISSUED for a received work order; received {status_text!r}.",
                    "status",
                )
            order_id = _as_str(sign_order_id, "sign_order_id")
            order_ver = _as_int(sign_order_version, "sign_order_version", 1)
            pd_id = _as_str(permit_decision_id, "permit_decision_id")
            pd_ver = _as_int(permit_decision_version, "permit_decision_version", 1)
            site = _as_str(site_id, "site_id")
            scope_text = _as_str(scope, "scope")
            if scope_text != "PRIMARY_CONNECTION_AND_LOW_VOLTAGE":
                raise _Refusal(
                    "INVALID_SCOPE",
                    f"scope must be PRIMARY_CONNECTION_AND_LOW_VOLTAGE; received {scope_text!r}.",
                    "scope",
                )
            load_watts = _as_int(electrical_load_watts, "electrical_load_watts", 1)
            voltage = _as_int(service_voltage, "service_voltage", 1)
            requested = _parse_date(requested_completion_date, "requested_completion_date")
            issued = _parse_dt(issued_at, "issued_at")
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _as_int(supersedes_version, "supersedes_version", 1)

            scoped = work.project_scope
            if site != scoped.site_id:
                raise _Refusal(
                    "SUBJECT_OUT_OF_SCOPE",
                    f"site_id must be {scoped.site_id} for this environment; received {site!r}.",
                    "site_id",
                )
            if order_id != scoped.sign_order_id:
                raise _Refusal(
                    "SUBJECT_OUT_OF_SCOPE",
                    f"sign_order_id must be {scoped.sign_order_id} for this environment; "
                    f"received {order_id!r}.",
                    "sign_order_id",
                )
            if voltage != scoped.service_voltage:
                raise _Refusal(
                    "SERVICE_VOLTAGE_MISMATCH",
                    f"service_voltage must be {scoped.service_voltage} volts for "
                    f"{scoped.sign_package_id}; received {voltage}.",
                    "service_voltage",
                )
            if issued > now:
                raise _Refusal(
                    "ISSUED_IN_FUTURE",
                    f"issued_at {issued_at} is later than the current time "
                    f"{_fmt_dt(now)}; a work order can only be received once issued.",
                    "issued_at",
                )
            if requested < scoped.season_start or requested > scoped.season_end:
                raise _Refusal(
                    "DATE_OUT_OF_SEASON",
                    f"requested_completion_date {_fmt_date(requested)} is outside the 2026 build-out "
                    f"season {_fmt_date(scoped.season_start)}..{_fmt_date(scoped.season_end)}.",
                    "requested_completion_date",
                )
            issued_local = _local_date(issued, scoped.time_zone)
            if requested < issued_local:
                raise _Refusal(
                    "DATE_BEFORE_ISSUE",
                    f"requested_completion_date {_fmt_date(requested)} is before the local issue "
                    f"date {_fmt_date(issued_local)} of issued_at.",
                    "requested_completion_date",
                )

            record = ElectricalWorkOrder(
                electrical_work_order_id=wo_id,
                version=ver,
                status=status_text,
                sign_order_id=order_id,
                sign_order_version=order_ver,
                permit_decision_id=pd_id,
                permit_decision_version=pd_ver,
                site_id=site,
                scope=scope_text,
                electrical_load_watts=load_watts,
                service_voltage=voltage,
                requested_completion_date=requested,
                issued_at=issued,
                supersedes_version=supersedes,
            )

            existing = _wo_versions(work, wo_id)
            same_version = next((wo for wo in existing if wo.version == ver), None)
            if same_version is not None:
                if _wo_wire(same_version) == _wo_wire(record):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Electrical work order {wo_id} version {ver} was already imported with "
                        f"identical values.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_IDENTITY_CONFLICT",
                    f"Electrical work order {wo_id} version {ver} was already imported with "
                    f"different values; a received version is immutable and a correction must arrive "
                    f"as version {max(wo.version for wo in existing) + 1}.",
                    "version",
                )
            if existing:
                current = existing[-1]
                if ver != current.version + 1 or supersedes != current.version:
                    raise _Refusal(
                        "NON_LINEAR_VERSION",
                        f"Electrical work order {wo_id} is at version {current.version}; the import "
                        f"must be version {current.version + 1} with supersedes_version "
                        f"{current.version}.",
                        "version",
                    )
            else:
                if ver != 1 or supersedes is not None:
                    raise _Refusal(
                        "NON_LINEAR_VERSION",
                        f"Electrical work order {wo_id} has not been received before; the first import "
                        f"must be version 1 with supersedes_version null.",
                        "version",
                    )

            work.electrical_work_orders[_wo_key(wo_id, ver)] = record
            work.model_dump()
            self.config = work
            return _wo_wire(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def list_electrical_work_orders(
        self,
        electrical_work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        site_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received electrical work-order versions, including superseded ones.

        Every wire field is returned as received. Results are sorted by business ID then version.
        Supplying version without electrical_work_order_id matches nothing.

        Args:
            electrical_work_order_id: Optional exact business ID filter.
            version: Optional integer version filter; use together with electrical_work_order_id.
            site_id: Optional exact site filter, e.g. SITE-MD-14.
            status: Optional exact status filter; ISSUED is the only declared work-order status.
            current_only: When true, return only the highest version per business ID; default false.

        Returns:
            {"items": [wire objects], "total": n} sorted by electrical_work_order_id then version.
            A supplied business ID plus version pair with no match returns the error envelope.
        """
        try:
            work = self.config
            wo_id = None if electrical_work_order_id is None else _as_str(
                electrical_work_order_id, "electrical_work_order_id"
            )
            ver = None if version is None else _as_int(version, "version", 1)
            site = None if site_id is None else _as_str(site_id, "site_id")
            status_filter = None if status is None else _as_str(status, "status")
            current_flag = _as_bool(current_only, "current_only")
            if status_filter is not None and status_filter != "ISSUED":
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status must be ISSUED for electrical work orders; received {status_filter!r}.",
                    "status",
                )
            if ver is not None and wo_id is None:
                return {"items": [], "total": 0}

            matched = [
                wo
                for wo in work.electrical_work_orders.values()
                if (wo_id is None or wo.electrical_work_order_id == wo_id)
                and (ver is None or wo.version == ver)
                and (site is None or wo.site_id == site)
                and (status_filter is None or wo.status == status_filter)
            ]
            matched.sort(key=lambda wo: (wo.electrical_work_order_id, wo.version))
            if current_flag:
                latest: Dict[str, int] = {}
                for wo in matched:
                    prior = latest.get(wo.electrical_work_order_id)
                    if prior is None or wo.version > prior:
                        latest[wo.electrical_work_order_id] = wo.version
                matched = [wo for wo in matched if latest[wo.electrical_work_order_id] == wo.version]
            if wo_id is not None and ver is not None and not matched:
                raise _Refusal(
                    "WORK_ORDER_NOT_FOUND",
                    f"No electrical work order matches identifier {wo_id!r} and version {ver}."
                    + (f" site {site!r}." if site else "."),
                    "electrical_work_order_id",
                )
            items = [_wo_wire(wo) for wo in matched]
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def record_permit_verification(
        self,
        electrical_work_order_id: str,
        electrical_work_order_version: int,
        observed_status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"],
        verified_at: str,
    ) -> dict:
        """Record the coordinator's City of Bend permit lookup against the current work-order version.

        The named work-order version must be the current version; its permit_decision_id/version and
        sign_order_id/version are copied into the local observation. Only an APPROVED observation
        authorizes scheduling; other observations are recorded successfully but block the workflow
        until a later APPROVED verification is recorded. A mistaken verified_at or observed status is
        corrected by void_permit_verification followed by a new record_permit_verification; ACTIVE
        observations only, the latest verified_at governing.

        Args:
            electrical_work_order_id: Business ID of the current work order, e.g. EW-2026-0009.
            electrical_work_order_version: Current work-order version being verified.
            observed_status: City decision observed: APPROVED, DENIED, REVISION_REQUIRED or EXPIRED.
            verified_at: ISO 8601 UTC instant of the lookup; not before issued_at, not after now.

        Returns:
            The stored verification record with permit_verification_id, copied permit and sign-order
            references, observed_status, source and verifying_user. Refusals leave state unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)
            observed = _as_str(observed_status, "observed_status")
            if observed not in ("APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "observed_status must be APPROVED, DENIED, REVISION_REQUIRED or EXPIRED; "
                    f"received {observed!r}.",
                    "observed_status",
                )
            checked = _parse_dt(verified_at, "verified_at")
            wo = self._require_current_work_order(work, wo_id, wo_ver)
            if checked < wo.issued_at:
                raise _Refusal(
                    "VERIFICATION_BEFORE_ISSUE",
                    f"verified_at {_fmt_dt(checked)} is before the work order issue instant "
                    f"{_fmt_dt(wo.issued_at)}.",
                    "verified_at",
                )
            if checked > now:
                raise _Refusal(
                    "VERIFICATION_IN_FUTURE",
                    f"verified_at {_fmt_dt(checked)} is later than the current time {_fmt_dt(now)}.",
                    "verified_at",
                )
            record = PermitVerification(
                permit_verification_id=_next_id(
                    work, "permit_verification_seq", "PV", work.permit_verifications.keys()
                ),
                electrical_work_order_id=wo.electrical_work_order_id,
                electrical_work_order_version=wo.version,
                permit_decision_id=wo.permit_decision_id,
                permit_decision_version=wo.permit_decision_version,
                sign_order_id=wo.sign_order_id,
                sign_order_version=wo.sign_order_version,
                observed_status=observed,
                verified_at=checked,
                source=PERMIT_LOOKUP_SOURCE,
                verifying_user=OPERATOR,
            )
            work.permit_verifications[record.permit_verification_id] = record
            work.model_dump()
            self.config = work
            return _verification_out(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def void_permit_verification(self, permit_verification_id: str) -> dict:
        """Retire a mistakenly recorded permit observation so it stops governing currentness.

        Only an ACTIVE verification can be voided. The record stays readable for audit with status
        VOID and voided_at set to the current time. Afterwards the current observation for that
        work-order version is the latest verified_at among the remaining ACTIVE records, or none, and
        the scheduling, drafting, inspection and export gates re-evaluate against it. Record the
        corrected observation through record_permit_verification.

        Args:
            permit_verification_id: Active verification identifier from record_permit_verification or
                get_electrical_project_status, e.g. PV-2026-0001.

        Returns:
            The voided verification record with status VOID and voided_at set. A verification that is
            not ACTIVE is refused and state is unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            key = _as_str(permit_verification_id, "permit_verification_id")
            record = work.permit_verifications.get(key)
            if record is None:
                raise _Refusal(
                    "VERIFICATION_NOT_FOUND",
                    f"No permit verification {key!r} exists.",
                    "permit_verification_id",
                )
            if record.status != "ACTIVE":
                raise _Refusal(
                    "VERIFICATION_NOT_ACTIVE",
                    f"Permit verification {key} has status {record.status}; only an ACTIVE permit "
                    f"verification can be voided.",
                    "permit_verification_id",
                )
            record.status = "VOID"
            record.voided_at = now
            work.model_dump()
            self.config = work
            return _verification_out(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def schedule_electrical_work(
        self,
        electrical_work_order_id: str,
        electrical_work_order_version: int,
        scheduled_date: str,
        scheduled_window: Literal["MORNING", "AFTERNOON", "ALL_DAY"],
        electrician_id: str,
        crew_size: int,
    ) -> dict:
        """Schedule VoltLine's licensed electrician for the current work order.

        Requires the current work-order version and a current APPROVED permit verification for that
        same version. The electrician must be a VoltLine employee whose GENERAL_SUPERVISING or
        GENERAL_JOURNEYMAN license is unexpired on the scheduled date; the work date must fall inside
        the 2026 season and not before today. A work date after the work order's
        requested_completion_date is accepted and reported as past_requested_date=true. An existing
        SCHEDULED assignment for the same work-order version becomes SUPERSEDED; a COMPLETED one blocks.

        Args:
            electrical_work_order_id: Current work-order business ID.
            electrical_work_order_version: Current work-order version to schedule.
            scheduled_date: Work date, YYYY-MM-DD in America/Los_Angeles.
            scheduled_window: MORNING, AFTERNOON or ALL_DAY in America/Los_Angeles.
            electrician_id: Assignee from list_electricians, e.g. ELEC-VLE-001.
            crew_size: Number of electricians assigned; at least 1.

        Returns:
            The new assignment record with assignment_id, scheduled_date, scheduled_window,
            electrician_id, crew_size, status SCHEDULED, created_at and past_requested_date (true when
            the work date falls after the work order's requested completion date). Refusals leave state
            unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)
            when = _parse_date(scheduled_date, "scheduled_date")
            window = _as_str(scheduled_window, "scheduled_window")
            if window not in ("MORNING", "AFTERNOON", "ALL_DAY"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"scheduled_window must be MORNING, AFTERNOON or ALL_DAY; received {window!r}.",
                    "scheduled_window",
                )
            elec_id = _as_str(electrician_id, "electrician_id")
            crew = _as_int(crew_size, "crew_size", 1)

            wo = self._require_current_work_order(work, wo_id, wo_ver)
            self._require_approved_verification(work, wo)
            scoped = work.project_scope

            requested = wo.requested_completion_date
            if requested < scoped.season_start or requested > scoped.season_end:
                raise _Refusal(
                    "DATE_OUT_OF_SEASON",
                    f"The work order's requested_completion_date {_fmt_date(requested)} is outside the "
                    f"2026 season {_fmt_date(scoped.season_start)}..{_fmt_date(scoped.season_end)}.",
                    "electrical_work_order_version",
                )
            issued_local = _local_date(wo.issued_at, scoped.time_zone)
            if requested < issued_local:
                raise _Refusal(
                    "DATE_BEFORE_ISSUE",
                    f"The work order's requested_completion_date {_fmt_date(requested)} is before its "
                    f"local issue date {_fmt_date(issued_local)}.",
                    "electrical_work_order_version",
                )

            electrician = work.electricians.get(elec_id)
            if electrician is None:
                raise _Refusal(
                    "ELECTRICIAN_NOT_FOUND",
                    f"No electrician reference record {elec_id!r} exists; use list_electricians.",
                    "electrician_id",
                )
            if electrician.employer_party_id != "PARTY-VLE":
                raise _Refusal(
                    "ELECTRICIAN_NOT_EMPLOYED",
                    f"Electrician {elec_id} is employed by {electrician.employer_party_id!r}; only "
                    f"PARTY-VLE electricians may be assigned.",
                    "electrician_id",
                )
            if electrician.license_class not in ("GENERAL_SUPERVISING", "GENERAL_JOURNEYMAN"):
                raise _Refusal(
                    "LICENSE_NOT_COVERED",
                    f"Electrician {elec_id} holds {electrician.license_class}; the "
                    f"PRIMARY_CONNECTION_AND_LOW_VOLTAGE scope requires GENERAL_SUPERVISING or "
                    f"GENERAL_JOURNEYMAN.",
                    "electrician_id",
                )
            if electrician.license_expires_on < when:
                raise _Refusal(
                    "LICENSE_EXPIRED",
                    f"Electrician {elec_id} license expires {_fmt_date(electrician.license_expires_on)},"
                    f" before the scheduled date {_fmt_date(when)}.",
                    "scheduled_date",
                )
            if when < scoped.season_start or when > scoped.season_end:
                raise _Refusal(
                    "DATE_OUT_OF_SEASON",
                    f"scheduled_date {_fmt_date(when)} is outside the 2026 build-out season "
                    f"{_fmt_date(scoped.season_start)}..{_fmt_date(scoped.season_end)}.",
                    "scheduled_date",
                )
            today_local = _local_date(now, scoped.time_zone)
            if when < today_local:
                raise _Refusal(
                    "DATE_IN_PAST",
                    f"scheduled_date {_fmt_date(when)} is before today's local date "
                    f"{_fmt_date(today_local)}.",
                    "scheduled_date",
                )
            prior = _latest_assignment(work, wo_id, wo_ver)
            if prior is not None and prior.status == "COMPLETED":
                raise _Refusal(
                    "ASSIGNMENT_ALREADY_COMPLETED",
                    f"Assignment {prior.assignment_id} for {wo_id} version {wo_ver} is already "
                    f"COMPLETED; the work was performed and cannot be rescheduled.",
                    "electrical_work_order_version",
                )
            if prior is not None and prior.status == "SCHEDULED":
                prior.status = "SUPERSEDED"

            record = WorkAssignment(
                assignment_id=_next_id(work, "assignment_seq", "ASG", work.work_assignments.keys()),
                electrical_work_order_id=wo_id,
                electrical_work_order_version=wo_ver,
                scheduled_date=when,
                scheduled_window=window,
                electrician_id=elec_id,
                crew_size=crew,
                status="SCHEDULED",
                created_at=now,
            )
            work.work_assignments[record.assignment_id] = record
            work.model_dump()
            self.config = work
            out = _assignment_out(record)
            out["past_requested_date"] = when > requested
            return out
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def save_completion_draft(
        self,
        electrical_work_order_id: str,
        electrical_work_order_version: int,
        completed_at: str,
        circuit_count: int,
        measured_load_watts: int,
        notes: str,
    ) -> dict:
        """Create or correct the local unsent completion draft for the current work order.

        Requires the current work-order version and a current APPROVED permit verification for it.
        One active DRAFT is kept per work-order version; saving again corrects it in place. The
        completion instant may not precede the work order issue, the verification or an existing
        scheduled work date, and may not be in the future. The measured load may not exceed the
        work order's approved load.

        Args:
            electrical_work_order_id: Current work-order business ID.
            electrical_work_order_version: Current work-order version being completed.
            completed_at: ISO 8601 UTC instant wiring was completed; not in the future.
            circuit_count: Number of sign circuits; at least 1.
            measured_load_watts: Measured load in integer watts, 0..approved electrical_load_watts.
            notes: Completion note carried to the wire; empty string allowed.

        Returns:
            The draft record with draft_id, metrics, status DRAFT and created_at/updated_at. Feed it
            to request_electrical_inspection and export_electrical_completion. Refusals leave no state.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)
            finished = _parse_dt(completed_at, "completed_at")
            circuits = _as_int(circuit_count, "circuit_count", 1)
            measured = _as_int(measured_load_watts, "measured_load_watts", 0)
            note = _as_str(notes, "notes")

            wo = self._require_current_work_order(work, wo_id, wo_ver)
            self._require_approved_verification(work, wo)
            scoped = work.project_scope
            floor = _approval_floor(work, wo_id, wo_ver)

            if finished < wo.issued_at:
                raise _Refusal(
                    "COMPLETION_BEFORE_ISSUE",
                    f"completed_at {_fmt_dt(finished)} is before the work order issue instant "
                    f"{_fmt_dt(wo.issued_at)}.",
                    "completed_at",
                )
            if floor is not None and finished < floor.verified_at:
                raise _Refusal(
                    "COMPLETION_BEFORE_VERIFICATION",
                    f"completed_at {_fmt_dt(finished)} is before the original APPROVED permit "
                    f"verification instant {_fmt_dt(floor.verified_at)}.",
                    "completed_at",
                )
            if finished > now:
                raise _Refusal(
                    "COMPLETION_IN_FUTURE",
                    f"completed_at {_fmt_dt(finished)} is later than the current time {_fmt_dt(now)}.",
                    "completed_at",
                )
            assignment = _latest_assignment(work, wo_id, wo_ver)
            if assignment is not None and assignment.status in ("SCHEDULED", "COMPLETED"):
                if _local_date(finished, scoped.time_zone) < assignment.scheduled_date:
                    raise _Refusal(
                        "COMPLETION_BEFORE_SCHEDULE",
                        f"completed_at {_fmt_dt(finished)} is before the scheduled work date "
                        f"{_fmt_date(assignment.scheduled_date)} of assignment "
                        f"{assignment.assignment_id}.",
                        "completed_at",
                    )
            if measured > wo.electrical_load_watts:
                raise _Refusal(
                    "LOAD_EXCEEDS_APPROVED",
                    f"measured_load_watts {measured} exceeds the work order's approved "
                    f"electrical_load_watts {wo.electrical_load_watts}.",
                    "measured_load_watts",
                )

            draft = _active_draft(work, wo_id, wo_ver)
            if draft is None:
                draft = CompletionDraft(
                    draft_id=_next_id(work, "draft_seq", "DR", work.completion_drafts.keys()),
                    electrical_work_order_id=wo_id,
                    electrical_work_order_version=wo_ver,
                    completed_at=finished,
                    circuit_count=circuits,
                    measured_load_watts=measured,
                    notes=note,
                    status="DRAFT",
                    created_at=now,
                    updated_at=now,
                )
                work.completion_drafts[draft.draft_id] = draft
            else:
                draft.completed_at = finished
                draft.circuit_count = circuits
                draft.measured_load_watts = measured
                draft.notes = note
                draft.updated_at = now
            work.model_dump()
            self.config = work
            return _draft_out(draft)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def discard_completion_draft(self, draft_id: str) -> dict:
        """Discard the active unsent completion draft so corrected work can be restarted.

        Only a draft whose status is DRAFT can be discarded; inspection requests and exported
        completions are untouched.

        Args:
            draft_id: Active draft identifier from save_completion_draft or the status read.

        Returns:
            The discarded draft record with status DISCARDED and updated_at set to the current time.
            A non-DRAFT draft is refused and state is unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            key = _as_str(draft_id, "draft_id")
            draft = work.completion_drafts.get(key)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"No completion draft {key!r} exists.",
                    "draft_id",
                )
            if draft.status != "DRAFT":
                raise _Refusal(
                    "DRAFT_NOT_ACTIVE",
                    f"Completion draft {key} has status {draft.status}; only a DRAFT draft can be "
                    f"discarded.",
                    "draft_id",
                )
            draft.status = "DISCARDED"
            draft.updated_at = now
            work.model_dump()
            self.config = work
            return _draft_out(draft)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def request_electrical_inspection(
        self,
        electrical_work_order_id: str,
        electrical_work_order_version: int,
        inspection_type: Literal["FINAL", "REINSPECTION"],
    ) -> dict:
        """Request the City of Bend electrical inspection for the current work order.

        Requires the current work-order version, a current APPROVED permit verification for it and an
        active completion draft. The request instant is the current time; the completion instant is
        copied from the draft. A request later than 24 hours after completion is recorded as LATE and
        stays visible.

        Args:
            electrical_work_order_id: Current work-order business ID.
            electrical_work_order_version: Current work-order version being inspected.
            inspection_type: FINAL for the first inspection, REINSPECTION after a failed result.

        Returns:
            The inspection record with inspection_id, work_completed_at, requested_at, timing_status
            (ON_TIME or LATE) and status REQUESTED with null result fields.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)
            kind = _as_str(inspection_type, "inspection_type")
            if kind not in ("FINAL", "REINSPECTION"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"inspection_type must be FINAL or REINSPECTION; received {kind!r}.",
                    "inspection_type",
                )
            wo = self._require_current_work_order(work, wo_id, wo_ver)
            self._require_approved_verification(work, wo)
            draft = _active_draft(work, wo_id, wo_ver)
            if draft is None:
                raise _Refusal(
                    "ACTIVE_DRAFT_REQUIRED",
                    f"No active completion draft exists for electrical work order {wo_id} version "
                    f"{wo_ver}; save the completion draft before requesting inspection.",
                    "electrical_work_order_version",
                )
            if draft.completed_at > now:
                raise _Refusal(
                    "COMPLETION_IN_FUTURE",
                    f"The draft's completed_at {_fmt_dt(draft.completed_at)} is later than the current "
                    f"time {_fmt_dt(now)}.",
                    "electrical_work_order_version",
                )
            timing = "ON_TIME" if now <= draft.completed_at + timedelta(hours=24) else "LATE"
            record = InspectionRecord(
                inspection_id=_next_id(work, "inspection_seq", "INSP", work.inspections.keys()),
                electrical_work_order_id=wo_id,
                electrical_work_order_version=wo_ver,
                permit_decision_id=wo.permit_decision_id,
                permit_decision_version=wo.permit_decision_version,
                inspection_type=kind,
                work_completed_at=draft.completed_at,
                requested_at=now,
                timing_status=timing,
                status="REQUESTED",
                result_code=None,
                inspected_at=None,
                comments=None,
                correction_due_date=None,
            )
            work.inspections[record.inspection_id] = record
            work.model_dump()
            self.config = work
            return _inspection_out(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def record_inspection_result(
        self,
        inspection_id: str,
        result_code: Literal[
            "APPROVED", "DENIED", "PARTIAL", "NO_ACCESS", "NOT_READY", "INFORMATION_ONLY"
        ],
        inspected_at: str,
        comments: str,
    ) -> dict:
        """Record the AHJ result for a requested City of Bend electrical inspection.

        A recorded result is immutable; recovery from a failed inspection is a new REINSPECTION
        request followed by another result. Only APPROVED satisfies the completion gate. A DENIED
        result must cite the required code correction and starts a 20-calendar-day correction date
        measured from inspected_at's America/Los_Angeles date.

        Args:
            inspection_id: Requested inspection identifier, e.g. INSP-2026-0001.
            result_code: APPROVED, DENIED, PARTIAL, NO_ACCESS, NOT_READY or INFORMATION_ONLY.
            inspected_at: ISO 8601 UTC inspection instant; not before requested_at, not after now.
            comments: AHJ comments; must be non-empty and cite the correction when result_code is DENIED.

        Returns:
            The inspection record with status RESULTED, result_code, inspected_at, comments and, for
            DENIED, correction_due_date. Refusals leave state unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            key = _as_str(inspection_id, "inspection_id")
            code = _as_str(result_code, "result_code")
            if code not in (
                "APPROVED",
                "DENIED",
                "PARTIAL",
                "NO_ACCESS",
                "NOT_READY",
                "INFORMATION_ONLY",
            ):
                raise _Refusal(
                    "INVALID_INSPECTION_RESULT",
                    "result_code must be APPROVED, DENIED, PARTIAL, NO_ACCESS, NOT_READY or "
                    f"INFORMATION_ONLY; received {code!r}.",
                    "result_code",
                )
            inspected = _parse_dt(inspected_at, "inspected_at")
            note = _as_str(comments, "comments")
            record = work.inspections.get(key)
            if record is None:
                raise _Refusal(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection {key!r} exists; request the inspection first.",
                    "inspection_id",
                )
            if record.status != "REQUESTED":
                raise _Refusal(
                    "INSPECTION_RESULT_ALREADY_RECORDED",
                    f"Inspection {key} already has result {record.result_code}; the AHJ result is "
                    f"immutable once recorded.",
                    "inspection_id",
                )
            if inspected < record.requested_at:
                raise _Refusal(
                    "INSPECTION_BEFORE_REQUEST",
                    f"inspected_at {_fmt_dt(inspected)} is before the request instant "
                    f"{_fmt_dt(record.requested_at)}.",
                    "inspected_at",
                )
            if inspected > now:
                raise _Refusal(
                    "INSPECTION_IN_FUTURE",
                    f"inspected_at {_fmt_dt(inspected)} is later than the current time {_fmt_dt(now)}.",
                    "inspected_at",
                )
            if code == "DENIED" and not note.strip():
                raise _Refusal(
                    "DENIED_REQUIRES_CORRECTION",
                    f"A DENIED result for inspection {key} must cite the required code correction in "
                    f"comments.",
                    "comments",
                )
            record.status = "RESULTED"
            record.result_code = code
            record.inspected_at = inspected
            record.comments = note
            record.correction_due_date = (
                _local_date(inspected, work.project_scope.time_zone) + timedelta(days=20)
                if code == "DENIED"
                else None
            )
            work.model_dump()
            self.config = work
            return _inspection_out(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    # ---------------- handoff: produce ----------------
    @tool
    def export_electrical_completion(
        self,
        electrical_completion_id: str,
        version: int,
        status: Literal["COMPLETED", "SUPERSEDED"],
        supersedes_version: Optional[int],
        electrical_work_order_id: Optional[str] = None,
        electrical_work_order_version: Optional[int] = None,
    ) -> dict:
        """Publish or retire a versioned electrical completion wire to Summit Sign Works.

        COMPLETED publishes the active draft of the current work-order version once the current
        APPROVED verification and the latest matching APPROVED inspection (same work order, same
        permit decision, same completion instant) are in place; it marks the draft EXPORTED and the
        scheduled assignment COMPLETED. A same-ID correction keeps the original completed_at and work
        order; a different instant or subject needs a new completion ID. SUPERSEDED retires a current
        COMPLETED ID through a later version and changes nothing else.

        Args:
            electrical_completion_id: Business ID for the completion; stable across corrections.
            version: 1 for a new completion ID (supersedes_version null), otherwise the current
                version plus one.
            status: COMPLETED to publish from the active draft, SUPERSEDED to retire a current ID.
            supersedes_version: Immediately prior version of this ID, or null for version 1.
            electrical_work_order_id: Required when publishing; must match the active draft.
            electrical_work_order_version: Required when publishing; must be the current version.

        Returns:
            The full completion wire object (13 keys) exactly as exported. Refusals return the error
            envelope and leave state unchanged.
        """
        try:
            work = self.config.model_copy(deep=True)
            now = _parse_dt(work.current_time, "current_time")
            cid = _as_str(electrical_completion_id, "electrical_completion_id")
            ver = _as_int(version, "version", 1)
            state = _as_str(status, "status")
            if state not in ("COMPLETED", "SUPERSEDED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status must be COMPLETED or SUPERSEDED; received {state!r}.",
                    "status",
                )
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _as_int(supersedes_version, "supersedes_version", 1)

            existing = _completion_versions(work, cid)
            if existing and any(c.version == ver for c in existing):
                raise _Refusal(
                    "DUPLICATE_EXPORT",
                    f"Electrical completion {cid} version {ver} has already been exported; the next "
                    f"version is {existing[-1].version + 1} with supersedes_version {existing[-1].version}.",
                    "version",
                )

            if state == "SUPERSEDED":
                if not existing:
                    raise _Refusal(
                        "COMPLETION_NOT_FOUND",
                        f"No electrical completion {cid!r} exists to retire.",
                        "electrical_completion_id",
                    )
                current = existing[-1]
                if current.status != "COMPLETED":
                    raise _Refusal(
                        "COMPLETION_NOT_RETIREABLE",
                        f"Electrical completion {cid} version {current.version} has status "
                        f"{current.status}; only a current COMPLETED version can be retired.",
                        "status",
                    )
                if ver != current.version + 1 or supersedes != current.version:
                    raise _Refusal(
                        "NON_LINEAR_VERSION",
                        f"Electrical completion {cid} is at version {current.version}; the retirement "
                        f"must be version {current.version + 1} with supersedes_version "
                        f"{current.version}.",
                        "version",
                    )
                if electrical_work_order_id is not None:
                    supplied = _as_str(electrical_work_order_id, "electrical_work_order_id")
                    if supplied != current.electrical_work_order_id:
                        raise _Refusal(
                            "SUBJECT_MISMATCH",
                            f"Electrical completion {cid} cites work order "
                            f"{current.electrical_work_order_id}; the supplied "
                            f"{electrical_work_order_id!r} does not match.",
                            "electrical_work_order_id",
                        )
                record = ElectricalCompletion(
                    electrical_completion_id=cid,
                    version=ver,
                    status="SUPERSEDED",
                    electrical_work_order_id=current.electrical_work_order_id,
                    electrical_work_order_version=current.electrical_work_order_version,
                    permit_decision_id=current.permit_decision_id,
                    permit_decision_version=current.permit_decision_version,
                    completed_at=current.completed_at,
                    circuit_count=current.circuit_count,
                    measured_load_watts=current.measured_load_watts,
                    inspection_status=current.inspection_status,
                    notes=current.notes,
                    supersedes_version=supersedes,
                )
                work.electrical_completions[_completion_key(cid, ver)] = record
                work.model_dump()
                self.config = work
                return _completion_wire(record)

            # status == COMPLETED
            if electrical_work_order_id is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "electrical_work_order_id is required when status is COMPLETED.",
                    "electrical_work_order_id",
                )
            if electrical_work_order_version is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "electrical_work_order_version is required when status is COMPLETED.",
                    "electrical_work_order_version",
                )
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)

            if existing:
                current = existing[-1]
                if current.status == "SUPERSEDED":
                    raise _Refusal(
                        "COMPLETION_RETIRED",
                        f"Electrical completion {cid} version {current.version} is SUPERSEDED; a retired "
                        f"ID cannot be republished. Issue a new completion ID and retire nothing else.",
                        "status",
                    )
                if ver != current.version + 1 or supersedes != current.version:
                    raise _Refusal(
                        "NON_LINEAR_VERSION",
                        f"Electrical completion {cid} is at version {current.version}; the correction "
                        f"must be version {current.version + 1} with supersedes_version "
                        f"{current.version}.",
                        "version",
                    )
                if current.electrical_work_order_id != wo_id:
                    raise _Refusal(
                        "COMPLETION_IDENTITY_CONFLICT",
                        f"Electrical completion {cid} cites work order "
                        f"{current.electrical_work_order_id}; changing the work-order subject requires a "
                        f"new electrical_completion_id with {cid} retired as SUPERSEDED.",
                        "electrical_work_order_id",
                    )
            else:
                if ver != 1 or supersedes is not None:
                    raise _Refusal(
                        "NON_LINEAR_VERSION",
                        f"Electrical completion {cid} has not been exported before; the first export "
                        f"must be version 1 with supersedes_version null.",
                        "version",
                    )

            wo = self._require_current_work_order(work, wo_id, wo_ver)
            self._require_approved_verification(work, wo)
            floor = _approval_floor(work, wo_id, wo_ver)
            draft = _active_draft(work, wo_id, wo_ver)
            if draft is None:
                raise _Refusal(
                    "ACTIVE_DRAFT_REQUIRED",
                    f"No active completion draft exists for electrical work order {wo_id} version "
                    f"{wo_ver}; save the completion draft before exporting.",
                    "electrical_work_order_version",
                )
            inspection = _latest_inspection_for(
                work, wo_id, wo.permit_decision_id, wo.permit_decision_version
            )
            if inspection is None or inspection.status != "RESULTED":
                raise _Refusal(
                    "INSPECTION_NOT_PASSED",
                    f"No resulted inspection exists for electrical work order {wo_id} and permit "
                    f"decision {wo.permit_decision_id} version {wo.permit_decision_version}; a COMPLETED "
                    f"export requires the latest matching inspection to be APPROVED.",
                    "inspection_status",
                )
            if inspection.result_code != "APPROVED":
                raise _Refusal(
                    "INSPECTION_NOT_PASSED",
                    f"The latest inspection {inspection.inspection_id} for electrical work order {wo_id} "
                    f"resulted {inspection.result_code}; a COMPLETED export requires a later APPROVED "
                    f"reinspection.",
                    "inspection_status",
                )
            if inspection.work_completed_at != draft.completed_at:
                raise _Refusal(
                    "INSPECTION_NOT_PASSED",
                    f"Inspection {inspection.inspection_id} covers completion instant "
                    f"{_fmt_dt(inspection.work_completed_at)} but the active draft records "
                    f"{_fmt_dt(draft.completed_at)}; request a new inspection for the corrected "
                    f"completion instant.",
                    "inspection_status",
                )
            if draft.completed_at < wo.issued_at:
                raise _Refusal(
                    "COMPLETION_BEFORE_ISSUE",
                    f"completed_at {_fmt_dt(draft.completed_at)} is before the work order issue instant "
                    f"{_fmt_dt(wo.issued_at)}.",
                    "completed_at",
                )
            if floor is not None and draft.completed_at < floor.verified_at:
                raise _Refusal(
                    "COMPLETION_BEFORE_VERIFICATION",
                    f"completed_at {_fmt_dt(draft.completed_at)} is before the original APPROVED "
                    f"permit verification instant {_fmt_dt(floor.verified_at)}.",
                    "completed_at",
                )
            if draft.completed_at > now:
                raise _Refusal(
                    "COMPLETION_IN_FUTURE",
                    f"completed_at {_fmt_dt(draft.completed_at)} is later than the current time "
                    f"{_fmt_dt(now)}.",
                    "completed_at",
                )
            if draft.circuit_count < 1:
                raise _Refusal(
                    "INVALID_CIRCUIT_COUNT",
                    f"circuit_count must be at least 1; the draft records {draft.circuit_count}.",
                    "circuit_count",
                )
            if draft.measured_load_watts > wo.electrical_load_watts:
                raise _Refusal(
                    "LOAD_EXCEEDS_APPROVED",
                    f"measured_load_watts {draft.measured_load_watts} exceeds the work order's approved "
                    f"electrical_load_watts {wo.electrical_load_watts}.",
                    "measured_load_watts",
                )
            if wo.service_voltage != work.project_scope.service_voltage:
                raise _Refusal(
                    "SERVICE_VOLTAGE_MISMATCH",
                    f"Electrical work order {wo_id} cites service_voltage {wo.service_voltage}; this "
                    f"package requires {work.project_scope.service_voltage} volts.",
                    "electrical_work_order_version",
                )
            if existing and existing[-1].completed_at != draft.completed_at:
                raise _Refusal(
                    "COMPLETION_IDENTITY_CONFLICT",
                    f"Electrical completion {cid} records completed_at "
                    f"{_fmt_dt(existing[-1].completed_at)}; a correction must keep that instant. A "
                    f"different event time requires a new electrical_completion_id with {cid} retired "
                    f"as SUPERSEDED.",
                    "completed_at",
                )

            for other in work.electrical_completions.values():
                if (
                    other.electrical_completion_id != cid
                    and other.electrical_work_order_id == wo_id
                    and other.status == "COMPLETED"
                    and _completion_versions(work, other.electrical_completion_id)[-1].version
                    == other.version
                ):
                    raise _Refusal(
                        "COMPLETION_ALREADY_CURRENT",
                        f"Electrical work order {wo_id} already has current COMPLETED completion "
                        f"{other.electrical_completion_id}; retire it as SUPERSEDED before another "
                        f"completion ID becomes current.",
                        "electrical_completion_id",
                    )

            record = ElectricalCompletion(
                electrical_completion_id=cid,
                version=ver,
                status="COMPLETED",
                electrical_work_order_id=wo_id,
                electrical_work_order_version=wo_ver,
                permit_decision_id=wo.permit_decision_id,
                permit_decision_version=wo.permit_decision_version,
                completed_at=draft.completed_at,
                circuit_count=draft.circuit_count,
                measured_load_watts=draft.measured_load_watts,
                inspection_status="PASSED",
                notes=draft.notes,
                supersedes_version=supersedes,
            )
            work.electrical_completions[_completion_key(cid, ver)] = record
            draft.status = "EXPORTED"
            draft.updated_at = now
            assignment = _latest_assignment(work, wo_id, wo_ver)
            if assignment is not None and assignment.status == "SCHEDULED":
                assignment.status = "COMPLETED"
            work.model_dump()
            self.config = work
            return _completion_wire(record)
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def list_electrical_completions(
        self,
        electrical_completion_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        electrical_work_order_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported electrical completion versions, including corrections and retirements.

        Every wire field is returned as exported. Results are sorted by business ID then version.
        Supplying version without electrical_completion_id matches nothing.

        Args:
            electrical_completion_id: Optional exact completion business ID filter.
            version: Optional integer version filter; use with electrical_completion_id.
            status: Optional exact status filter; COMPLETED or SUPERSEDED.
            electrical_work_order_id: Optional cited work-order ID filter.
            current_only: When true, return only the highest version per completion ID; default false.

        Returns:
            {"items": [wire objects], "total": n} sorted by electrical_completion_id then version.
            A supplied completion ID plus version pair with no match returns the error envelope.
        """
        try:
            work = self.config
            cid = None if electrical_completion_id is None else _as_str(
                electrical_completion_id, "electrical_completion_id"
            )
            ver = None if version is None else _as_int(version, "version", 1)
            status_filter = None if status is None else _as_str(status, "status")
            wo_id = None if electrical_work_order_id is None else _as_str(
                electrical_work_order_id, "electrical_work_order_id"
            )
            current_flag = _as_bool(current_only, "current_only")
            if status_filter is not None and status_filter not in ("COMPLETED", "SUPERSEDED"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status must be COMPLETED or SUPERSEDED; received {status_filter!r}.",
                    "status",
                )
            if ver is not None and cid is None:
                return {"items": [], "total": 0}

            matched = [
                c
                for c in work.electrical_completions.values()
                if (cid is None or c.electrical_completion_id == cid)
                and (ver is None or c.version == ver)
                and (status_filter is None or c.status == status_filter)
                and (wo_id is None or c.electrical_work_order_id == wo_id)
            ]
            matched.sort(key=lambda c: (c.electrical_completion_id, c.version))
            if current_flag:
                latest: Dict[str, int] = {}
                for c in matched:
                    prior = latest.get(c.electrical_completion_id)
                    if prior is None or c.version > prior:
                        latest[c.electrical_completion_id] = c.version
                matched = [
                    c for c in matched if latest[c.electrical_completion_id] == c.version
                ]
            if cid is not None and ver is not None and not matched:
                raise _Refusal(
                    "COMPLETION_NOT_FOUND",
                    f"No electrical completion matches identifier {cid!r} and version {ver}.",
                    "electrical_completion_id",
                )
            items = [_completion_wire(c) for c in matched]
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def list_electricians(self) -> dict:
        """List VoltLine's electrician credential reference records.

        Discovers the assignee identifiers, license classes, expiration dates and employers consumed
        by schedule_electrical_work. Only GENERAL_SUPERVISING and GENERAL_JOURNEYMAN holders cover the
        PRIMARY_CONNECTION_AND_LOW_VOLTAGE scope.

        Returns:
            {"items": [electrician records sorted by electrician_id], "total": n}. Each record carries
            electrician_id, name, license_number, license_class, license_expires_on and
            employer_party_id.
        """
        try:
            rows = sorted(self.config.electricians.values(), key=lambda e: e.electrician_id)
            items = [_electrician_out(e) for e in rows]
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))

    @tool
    def get_electrical_project_status(
        self, electrical_work_order_id: str, electrical_work_order_version: int
    ) -> dict:
        """Read one electrical work-order version with all local verifications, assignments, drafts,
        inspections and completions for that work-order ID.

        Use it to see whether the cited version is still current, which verification is current,
        whether an inspection has passed, and whether an already exported completion has gone stale
        because of a later work-order version, a newer non-APPROVED inspection or a non-APPROVED
        verification. It never changes state.

        Args:
            electrical_work_order_id: Work-order business ID to inspect, e.g. EW-2026-0009.
            electrical_work_order_version: Work-order version anchoring the read, at least 1.

        Returns:
            work_order (the wire version), is_current_work_order, and the verifications, assignments,
            inspections, drafts and completions collections with current_verification,
            current_assignment, latest_inspection, active_draft, current_completion and
            current_completion_stale.
        """
        try:
            work = self.config
            wo_id = _as_str(electrical_work_order_id, "electrical_work_order_id")
            wo_ver = _as_int(electrical_work_order_version, "electrical_work_order_version", 1)
            versions = _wo_versions(work, wo_id)
            if not versions:
                raise _Refusal(
                    "WORK_ORDER_NOT_FOUND",
                    f"No electrical work order {wo_id!r} exists.",
                    "electrical_work_order_id",
                )
            target = next((wo for wo in versions if wo.version == wo_ver), None)
            if target is None:
                raise _Refusal(
                    "WORK_ORDER_NOT_FOUND",
                    f"No electrical work order exists for {wo_id} version {wo_ver}; available "
                    f"versions are 1..{versions[-1].version}.",
                    "electrical_work_order_version",
                )
            current_wo = versions[-1]

            verifications = sorted(
                (
                    v
                    for v in work.permit_verifications.values()
                    if v.electrical_work_order_id == wo_id
                ),
                key=lambda v: (v.verified_at, v.permit_verification_id),
            )
            assignments = sorted(
                (a for a in work.work_assignments.values() if a.electrical_work_order_id == wo_id),
                key=lambda a: (a.created_at, a.assignment_id),
            )
            drafts = sorted(
                (d for d in work.completion_drafts.values() if d.electrical_work_order_id == wo_id),
                key=lambda d: (d.created_at, d.draft_id),
            )
            inspections = sorted(
                (i for i in work.inspections.values() if i.electrical_work_order_id == wo_id),
                key=lambda i: (i.requested_at, i.inspection_id),
            )
            completions = sorted(
                (
                    c
                    for c in work.electrical_completions.values()
                    if c.electrical_work_order_id == wo_id
                ),
                key=lambda c: (c.electrical_completion_id, c.version),
            )

            current_verification = _current_verification(work, wo_id, target.version)
            current_assignment = _latest_assignment(work, wo_id, target.version)
            active_draft = _active_draft(work, wo_id, target.version)
            latest_inspection = _latest_inspection_for(
                work, wo_id, target.permit_decision_id, target.permit_decision_version
            )

            current_completion = None
            current_ids = sorted(
                {
                    c.electrical_completion_id
                    for c in completions
                    if _completion_versions(work, c.electrical_completion_id)[-1].version == c.version
                    and c.status == "COMPLETED"
                }
            )
            if current_ids:
                current_completion = _completion_versions(work, current_ids[0])[-1]

            stale = False
            if current_completion is not None:
                latest_for_completion = _latest_inspection_for(
                    work,
                    current_completion.electrical_work_order_id,
                    current_completion.permit_decision_id,
                    current_completion.permit_decision_version,
                )
                current_wo_verification = _current_verification(
                    work, current_wo.electrical_work_order_id, current_wo.version
                )
                stale = bool(
                    current_completion.electrical_work_order_version != current_wo.version
                    or current_completion.permit_decision_id != current_wo.permit_decision_id
                    or current_completion.permit_decision_version
                    != current_wo.permit_decision_version
                    or latest_for_completion is None
                    or latest_for_completion.result_code != "APPROVED"
                    or current_wo_verification is None
                    or current_wo_verification.observed_status != "APPROVED"
                )

            return {
                "work_order": _wo_wire(target),
                "is_current_work_order": target.version == current_wo.version,
                "verifications": [_verification_out(v) for v in verifications],
                "current_verification": (
                    _verification_out(current_verification) if current_verification else None
                ),
                "assignments": [_assignment_out(a) for a in assignments],
                "current_assignment": (
                    _assignment_out(current_assignment) if current_assignment else None
                ),
                "inspections": [_inspection_out(i) for i in inspections],
                "latest_inspection": (
                    _inspection_out(latest_inspection) if latest_inspection else None
                ),
                "drafts": [_draft_out(d) for d in drafts],
                "active_draft": _draft_out(active_draft) if active_draft else None,
                "completions": [_completion_wire(c) for c in completions],
                "current_completion": (
                    _completion_wire(current_completion) if current_completion else None
                ),
                "current_completion_stale": stale,
            }
        except _Refusal as exc:
            return _error(exc)
        except ValueError as exc:
            return _error(_Refusal("INVALID_ARGUMENT", str(exc)))


TOOL_CLASS = VoltLineElectrical
