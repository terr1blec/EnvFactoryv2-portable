"""IllinoisRideSafety — Illinois amusement-ride inspector's desk for the 2026 Sauk Valley RiverFest.

Receives versioned Starline Rides inspection requests, records on-site examinations, issues
versioned PASS / FAIL / VOID operating permit decisions to Starline Rides and publishes
ride-status snapshots for SaukValleyRiverFest's opening gate.
"""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

_SCOPE_KEYS = (
    "documents_reviewed",
    "assembly_setup_ok",
    "foundation_blocking_ok",
    "mechanical_ok",
    "safe_operation_ok",
    "operator_conduct_ok",
    "fire_protection_ok",
    "hydraulic_ok",
    "electrical_ok",
)

_RIDE_IDS = ("RIDE-101", "RIDE-102", "RIDE-103")


# --------------------------------------------------------------------------- #
# pure helpers (no state, no clock)
# --------------------------------------------------------------------------- #
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: str, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a timezone-aware ISO 8601 date-time string.")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} is not a valid ISO 8601 date-time: {value!r}.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone offset: {value!r}.")
    return parsed


def _fmt_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_calendar_date(value: str, field_name: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{field_name} must be a calendar date in YYYY-MM-DD format: {value!r}.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} is not a valid calendar date: {value!r}.") from exc


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _central_offset(moment: datetime) -> timedelta:
    """US Central offset for an instant: CDT (UTC-5) or CST (UTC-6)."""
    utc = moment.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), dtime(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), dtime(7, 0), tzinfo=timezone.utc)
    return timedelta(hours=-5) if start <= utc < end else timedelta(hours=-6)


def _chicago_date(moment: datetime) -> date:
    utc = moment.astimezone(timezone.utc)
    return (utc + _central_offset(utc)).date()


def _chicago_instant(day: date, clock: dtime) -> datetime:
    naive = datetime.combine(day, clock)
    probe = naive.replace(tzinfo=timezone.utc)
    return (naive - _central_offset(probe)).replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class ProgramReference(BaseModel):
    event_id: Literal["FEST-SV-2026"] = Field(
        default="FEST-SV-2026", description="Shared event identifier validated on every import and export."
    )
    event_name: str = Field(default="2026 Sauk Valley RiverFest", description="Event name.")
    venue: str = Field(
        default="Sauk Valley RiverFest grounds along the Rock River in Sterling, Whiteside County, Illinois, United States",
        description="Venue of the event.",
    )
    timezone: Literal["America/Chicago"] = Field(
        default="America/Chicago", description="Zone used for every calendar date and business-day count."
    )
    setup_start: str = Field(default="2026-07-08T13:00:00Z", description="Midway setup start instant.")
    setup_end: str = Field(default="2026-07-14T04:00:00Z", description="Midway setup end instant.")
    operating_start: str = Field(default="2026-07-14T15:00:00Z", description="Public operating window start instant.")
    operating_end: str = Field(default="2026-07-20T04:00:00Z", description="Public operating window end instant.")
    operator_id: Literal["OP-STAR-014"] = Field(
        default="OP-STAR-014", description="Shared operator identifier for Starline Rides."
    )
    operator_name: str = Field(default="Starline Rides", description="Operator name.")
    midway_area: Literal["MIDWAY-NORTH"] = Field(default="MIDWAY-NORTH", description="Midway area identifier.")
    state_program: Literal["IL-AMUSEMENT"] = Field(
        default="IL-AMUSEMENT", description="Illinois Amusement Ride Safety program identifier."
    )
    permit_year_start: str = Field(default="2026-01-01", description="First calendar date of the permit year.")
    permit_year_end: str = Field(default="2026-12-31", description="Last calendar date of the permit year.")
    reinspection_window_business_days: int = Field(
        default=5, ge=1, description="Response window, in business days, after the operator notifies reinspection availability."
    )

    @field_validator("setup_start", "setup_end", "operating_start", "operating_end")
    @classmethod
    def _check_instants(cls, value: str) -> str:
        _parse_instant(value, "program_reference instant")
        return value

    @field_validator("permit_year_start", "permit_year_end")
    @classmethod
    def _check_calendar_dates(cls, value: str) -> str:
        _parse_calendar_date(value, "permit year date")
        return value


class RideReference(BaseModel):
    ride_id: Literal["RIDE-101", "RIDE-102", "RIDE-103"] = Field(description="Shared ride identifier.")
    ride_name: str = Field(description="Ride name used for identity checks and snapshots.")
    manufacturer: Optional[str] = Field(
        default=None, description="Manufacturer when the shared references supply it; null otherwise."
    )
    serial_number: str = Field(description="Serial number used for identity checks.")
    midway_area: Literal["MIDWAY-NORTH"] = Field(default="MIDWAY-NORTH", description="Midway area of the ride.")


class Inspector(BaseModel):
    inspector_id: str = Field(description="Inspector identifier, for example IL-INSP-042.")
    name: str = Field(description="Inspector name for attribution.")
    credential_status: Literal["ACTIVE", "EXPIRED", "SUSPENDED"] = Field(
        description="Only ACTIVE satisfies credential checks."
    )
    training_year: int = Field(ge=2000, description="Continuing-education year; must equal the permit year.")
    credential_expires_at: str = Field(description="Timezone-aware instant after which the credential is not current.")

    @field_validator("credential_expires_at")
    @classmethod
    def _check_expiry(cls, value: str) -> str:
        _parse_instant(value, "credential_expires_at")
        return value


class DefectCode(BaseModel):
    defect_code: str = Field(description="Simulator-local finding code, for example BRK-014.")
    description: str = Field(description="Catalog description of the finding.")
    category: str = Field(description="Finding category such as BRAKES, HYDRAULICS, RESTRAINTS, WIRE_ROPE, ASSEMBLY, FOUNDATION, SIGNAL, ELECTRICAL or FIRE_PROTECTION.")
    allowed_severities: List[Literal["MINOR", "MAJOR", "CRITICAL"]] = Field(
        description="Severities allowed for this code."
    )


class Defect(BaseModel):
    defect_code: str = Field(description="Defect code from the catalog.")
    description: str = Field(description="Finding as observed on the ride.")
    severity: Literal["MINOR", "MAJOR", "CRITICAL"] = Field(description="Severity allowed for the code.")


class ExaminationScope(BaseModel):
    documents_reviewed: bool = Field(default=False, description="Required documents were reviewed.")
    assembly_setup_ok: bool = Field(default=False, description="Assembly and setup observed as specified.")
    foundation_blocking_ok: bool = Field(default=False, description="Foundation and blocking accepted.")
    mechanical_ok: bool = Field(default=False, description="Mechanical condition accepted.")
    safe_operation_ok: bool = Field(default=False, description="Safe operation of the ride accepted.")
    operator_conduct_ok: bool = Field(default=False, description="Operator, assistant and attendant conduct accepted.")
    fire_protection_ok: bool = Field(default=False, description="Fire protection provisions accepted.")
    hydraulic_ok: bool = Field(default=False, description="Hydraulic system accepted.")
    electrical_ok: bool = Field(default=False, description="Electrical system accepted.")


class InspectionRequest(BaseModel):
    row_key: str = Field(description="Local storage key: '<request_id>#<version>'.")
    request_id: str = Field(description="Producer-allocated request identifier, for example IR-2026-0207.")
    version: int = Field(ge=1, description="Request version; the highest version for a request_id is current.")
    event_id: Literal["FEST-SV-2026"] = Field(description="FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(description="OP-STAR-014.")
    ride_id: Literal["RIDE-101", "RIDE-102", "RIDE-103"] = Field(description="Ride this request covers.")
    ride_name: str = Field(description="Ride name as supplied by Starline Rides; never corrected here.")
    manufacturer: str = Field(description="Manufacturer as supplied by Starline Rides.")
    serial_number: str = Field(description="Serial number as supplied by Starline Rides.")
    assembly_completed_at: str = Field(description="Instant Starline Rides completed assembly.")
    requested_inspection_date: str = Field(description="Calendar date in America/Chicago, YYYY-MM-DD.")
    reason: Literal["INITIAL", "REINSPECTION"] = Field(description="INITIAL or REINSPECTION.")
    prior_inspection_id: Optional[str] = Field(
        default=None, description="Null for INITIAL; for REINSPECTION the issued inspection_id cited."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.")
    submitted_at: str = Field(description="Instant Starline Rides submitted this version.")
    received_at: str = Field(description="Local receipt instant; not part of the shared wire.")
    is_current: bool = Field(default=False, description="Derived marker: true only for the highest version received.")

    @field_validator("assembly_completed_at", "submitted_at", "received_at")
    @classmethod
    def _check_instants(cls, value: str) -> str:
        _parse_instant(value, "inspection request instant")
        return value

    @field_validator("requested_inspection_date")
    @classmethod
    def _check_requested_date(cls, value: str) -> str:
        _parse_calendar_date(value, "requested_inspection_date")
        return value


class InspectionExamination(BaseModel):
    inspection_id: str = Field(description="Desk-allocated inspection identifier, for example INS-2026-0311.")
    event_id: Literal["FEST-SV-2026"] = Field(description="FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(description="OP-STAR-014.")
    ride_id: Literal["RIDE-101", "RIDE-102", "RIDE-103"] = Field(description="Ride examined.")
    request_id: str = Field(description="Inspection request this examination answers.")
    request_version: int = Field(ge=1, description="Exact request version examined.")
    inspector_id: str = Field(description="Credentialed inspector who performed the examination.")
    inspected_at: str = Field(description="Instant of the on-site examination.")
    scope: ExaminationScope = Field(default_factory=ExaminationScope, description="Examination scope findings.")
    defects: List[Defect] = Field(default_factory=list, description="Findings; empty for a PASS examination.")
    notes: Optional[str] = Field(default=None, description="Inspector findings and repair instructions, or null.")
    outcome: Literal["PASS", "FAIL"] = Field(description="Outcome recorded before export.")
    status: Literal["UNSENT", "EXPORTED", "VOIDED"] = Field(
        default="UNSENT", description="UNSENT may be amended or voided; EXPORTED carries a permit version."
    )

    @field_validator("inspected_at")
    @classmethod
    def _check_inspected_at(cls, value: str) -> str:
        _parse_instant(value, "inspected_at")
        return value


class OperatingPermitVersion(BaseModel):
    row_key: str = Field(description="Local storage key: '<permit_id>#<permit_version>'.")
    permit_id: str = Field(description="Stable per-ride permit identifier, for example OPP-2026-0142.")
    permit_version: int = Field(ge=1, description="Version; the highest version on a permit_id is current.")
    inspection_id: str = Field(description="Examination supporting this decision.")
    request_id: str = Field(description="Request bound to this decision.")
    request_version: int = Field(ge=1, description="Exact request version bound to this decision.")
    event_id: Literal["FEST-SV-2026"] = Field(description="FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(description="OP-STAR-014.")
    ride_id: Literal["RIDE-101", "RIDE-102", "RIDE-103"] = Field(description="Ride covered by this version.")
    status: Literal["PASS", "FAIL", "VOID"] = Field(description="PASS, FAIL or VOID.")
    defects: List[Defect] = Field(default_factory=list, description="Findings; empty for PASS, non-empty for FAIL.")
    inspected_at: str = Field(description="Instant of the examination decision.")
    permit_expires_at: Optional[str] = Field(default=None, description="Expiry instant for PASS; null for FAIL and VOID.")
    inspector_id: str = Field(description="Credentialed inspector named on the decision.")
    notes: Optional[str] = Field(default=None, description="Decision notes sent to Starline Rides, or null.")
    is_current: bool = Field(default=False, description="Derived marker: true only for the highest permit_version.")

    @field_validator("inspected_at")
    @classmethod
    def _check_inspected_at(cls, value: str) -> str:
        _parse_instant(value, "inspected_at")
        return value

    @field_validator("permit_expires_at")
    @classmethod
    def _check_expiry(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _parse_instant(value, "permit_expires_at")
        return value


class RideStatusSnapshot(BaseModel):
    ride_status_id: str = Field(description="New operational identifier per publication, for example RST-2026-0311.")
    event_id: Literal["FEST-SV-2026"] = Field(description="FEST-SV-2026.")
    operator_id: Literal["OP-STAR-014"] = Field(description="OP-STAR-014.")
    ride_id: Literal["RIDE-101", "RIDE-102", "RIDE-103"] = Field(description="Ride reported.")
    ride_name: str = Field(description="Ride name copied from the ride reference.")
    permit_id: str = Field(description="Permit chain cited by the snapshot.")
    permit_version: int = Field(ge=1, description="Exact permit version cited by the snapshot.")
    status: Literal["PASS", "FAIL", "VOID"] = Field(description="Status copied from the cited permit version.")
    permit_expires_at: Optional[str] = Field(default=None, description="Expiry copied from the cited version; null unless PASS.")
    as_of: str = Field(description="Instant copied from the cited permit version's inspected_at.")

    @field_validator("as_of")
    @classmethod
    def _check_as_of(cls, value: str) -> str:
        _parse_instant(value, "as_of")
        return value

    @field_validator("permit_expires_at")
    @classmethod
    def _check_expiry(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _parse_instant(value, "permit_expires_at")
        return value


def _default_ride_references() -> Dict[str, RideReference]:
    rows = [
        RideReference(
            ride_id="RIDE-101",
            ride_name="Star Flyer",
            manufacturer="Starline Amusements",
            serial_number="SF-22-0142",
            midway_area="MIDWAY-NORTH",
        ),
        RideReference(ride_id="RIDE-102", ride_name="Kiddie Carousel", manufacturer=None, serial_number="KC-19-0088", midway_area="MIDWAY-NORTH"),
        RideReference(ride_id="RIDE-103", ride_name="Drop Tower", manufacturer=None, serial_number="DT-21-0311", midway_area="MIDWAY-NORTH"),
    ]
    return {row.ride_id: row for row in rows}


def _default_inspectors() -> Dict[str, Inspector]:
    rows = [
        Inspector(
            inspector_id="IL-INSP-042",
            name="Dana Whitcomb",
            credential_status="ACTIVE",
            training_year=2026,
            credential_expires_at="2026-12-31T23:59:59-06:00",
        ),
        Inspector(
            inspector_id="IL-INSP-057",
            name="Marcus Bell",
            credential_status="ACTIVE",
            training_year=2026,
            credential_expires_at="2026-12-31T23:59:59-06:00",
        ),
        Inspector(
            inspector_id="IL-INSP-063",
            name="Priya Raman",
            credential_status="SUSPENDED",
            training_year=2026,
            credential_expires_at="2026-12-31T23:59:59-06:00",
        ),
        Inspector(
            inspector_id="IL-INSP-071",
            name="Tobias Grant",
            credential_status="EXPIRED",
            training_year=2025,
            credential_expires_at="2025-12-31T23:59:59-06:00",
        ),
    ]
    return {row.inspector_id: row for row in rows}


def _default_defect_codes() -> Dict[str, DefectCode]:
    rows = [
        ("BRK-014", "Brake pad below minimum thickness", "BRAKES", ["MINOR", "MAJOR", "CRITICAL"]),
        ("BRK-021", "Anti-roll-back device does not engage", "BRAKES", ["MAJOR", "CRITICAL"]),
        ("HYD-022", "Hydraulic hose abrasion at pivot", "HYDRAULICS", ["MINOR", "MAJOR", "CRITICAL"]),
        ("HYD-031", "Hydraulic cylinder seal leak", "HYDRAULICS", ["MINOR", "MAJOR", "CRITICAL"]),
        ("RST-008", "Seat restraint buckle does not latch", "RESTRAINTS", ["MAJOR", "CRITICAL"]),
        ("RST-012", "Restraint locking mechanism worn beyond limit", "RESTRAINTS", ["MINOR", "MAJOR", "CRITICAL"]),
        ("WRE-005", "Broken wire strands at rope sheave", "WIRE_ROPE", ["MAJOR", "CRITICAL"]),
        ("ASM-003", "Anchor bolts not torqued to specification", "ASSEMBLY", ["MINOR", "MAJOR", "CRITICAL"]),
        ("FND-009", "Foundation blocking missing under outrigger", "FOUNDATION", ["MAJOR", "CRITICAL"]),
        ("SIG-006", "Operator signal system inoperative", "SIGNAL", ["MINOR", "MAJOR", "CRITICAL"]),
        ("ELE-011", "Ground-fault protection device inoperative", "ELECTRICAL", ["MINOR", "MAJOR", "CRITICAL"]),
        ("FIR-004", "Fire extinguisher missing or service tag expired", "FIRE_PROTECTION", ["MINOR", "MAJOR"]),
    ]
    return {
        code: DefectCode(defect_code=code, description=description, category=category, allowed_severities=severities)
        for code, description, category, severities in rows
    }


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-06T14:00:00+00:00", description="Desk clock; runtime-owned.")
    program_reference: ProgramReference = Field(default_factory=ProgramReference, description="Event-scoped fixed facts.")
    ride_references: Dict[str, RideReference] = Field(
        default_factory=_default_ride_references, description="Ride identity rows keyed by ride_id."
    )
    inspectors: Dict[str, Inspector] = Field(
        default_factory=_default_inspectors, description="Credential register keyed by inspector_id."
    )
    defect_codes: Dict[str, DefectCode] = Field(
        default_factory=_default_defect_codes, description="Simulator-local defect catalog keyed by defect_code."
    )
    inspection_requests: Dict[str, InspectionRequest] = Field(
        default_factory=dict, description="Received request versions keyed by '<request_id>#<version>'."
    )
    examinations: Dict[str, InspectionExamination] = Field(
        default_factory=dict, description="Local examinations keyed by inspection_id."
    )
    operating_permits: Dict[str, OperatingPermitVersion] = Field(
        default_factory=dict, description="Issued permit versions keyed by '<permit_id>#<permit_version>'."
    )
    ride_status_snapshots: Dict[str, RideStatusSnapshot] = Field(
        default_factory=dict, description="Published snapshots keyed by ride_status_id."
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        _parse_instant(value, "current_time")
        return value


DATABASE_SCHEMA = [
    ProgramReference,
    RideReference,
    Inspector,
    DefectCode,
    Defect,
    ExaminationScope,
    InspectionRequest,
    InspectionExamination,
    OperatingPermitVersion,
    RideStatusSnapshot,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/program_reference",
        "/ride_references",
        "/inspectors",
        "/defect_codes",
    ],
    "advance": [
        "/inspection_requests",
    ],
    "protected": [
        "/current_time",
        "/inspection_requests/*/request_id",
        "/inspection_requests/*/version",
        "/examinations/*/inspection_id",
        "/operating_permits/*/permit_id",
        "/operating_permits/*/permit_version",
        "/ride_status_snapshots/*/ride_status_id",
    ],
    "collections": {
        "/inspection_requests": {"key": "row_key"},
        "/examinations": {"key": "inspection_id"},
        "/operating_permits": {"key": "row_key"},
        "/ride_status_snapshots": {"key": "ride_status_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: links, mirrors and retained history."""
    rides = after.get("ride_references") or {}
    inspectors = after.get("inspectors") or {}
    codes = after.get("defect_codes") or {}
    requests = after.get("inspection_requests") or {}
    examinations = after.get("examinations") or {}
    permits = after.get("operating_permits") or {}
    snapshots = after.get("ride_status_snapshots") or {}

    for name in ("inspection_requests", "examinations", "operating_permits", "ride_status_snapshots"):
        existing = before.get(name) or {}
        current = after.get(name) or {}
        for key in existing:
            if key not in current:
                raise ValueError(
                    f"{name}[{key}] was removed; committed request, examination, permit and snapshot history must be retained."
                )

    for key, row in requests.items():
        ride_id = row.get("ride_id")
        if ride_id not in rides:
            raise ValueError(
                f"inspection_requests[{key}].ride_id={ride_id!r} is not a ride reference; use one of {sorted(rides)}."
            )
        reason = row.get("reason")
        prior = row.get("prior_inspection_id")
        if reason == "INITIAL" and prior is not None:
            raise ValueError(f"inspection_requests[{key}].prior_inspection_id must be null for an INITIAL request, got {prior!r}.")
        if reason == "REINSPECTION":
            if not prior:
                raise ValueError(f"inspection_requests[{key}].prior_inspection_id must cite an issued inspection for a REINSPECTION request.")
            if not any(p.get("inspection_id") == prior and p.get("ride_id") == ride_id for p in permits.values()):
                raise ValueError(
                    f"inspection_requests[{key}].prior_inspection_id={prior!r} is not an issued operating-permit decision for ride {ride_id}."
                )

    for key, row in examinations.items():
        match = [
            r
            for r in requests.values()
            if r.get("request_id") == row.get("request_id") and r.get("version") == row.get("request_version")
        ]
        if not match:
            raise ValueError(
                f"examinations[{key}] names request {row.get('request_id')!r} version {row.get('request_version')!r}, which is not an imported request version."
            )
        if match[0].get("ride_id") != row.get("ride_id"):
            raise ValueError(
                f"examinations[{key}].ride_id={row.get('ride_id')!r} does not match its request ride {match[0].get('ride_id')!r}."
            )
        if row.get("inspector_id") not in inspectors:
            raise ValueError(
                f"examinations[{key}].inspector_id={row.get('inspector_id')!r} is not in the credential register; use one of {sorted(inspectors)}."
            )
        defects = row.get("defects") or []
        for defect in defects:
            code = defect.get("defect_code")
            if code not in codes:
                raise ValueError(f"examinations[{key}] defect_code={code!r} is not in the defect catalog; use one of {sorted(codes)}.")
            if defect.get("severity") not in (codes[code].get("allowed_severities") or []):
                raise ValueError(
                    f"examinations[{key}] defect {code} severity={defect.get('severity')!r} is not allowed; use one of {codes[code].get('allowed_severities')}."
                )
        if row.get("outcome") == "PASS" and defects:
            raise ValueError(f"examinations[{key}] has outcome PASS but records defects; a PASS examination needs an empty defects array.")
        if row.get("outcome") == "FAIL" and not defects:
            raise ValueError(f"examinations[{key}] has outcome FAIL but no defects; a FAIL examination must record at least one defect.")

    for key, row in permits.items():
        exam = examinations.get(row.get("inspection_id"))
        if exam is None:
            raise ValueError(
                f"operating_permits[{key}].inspection_id={row.get('inspection_id')!r} is not a recorded examination; record one with record_examination first."
            )
        if exam.get("ride_id") != row.get("ride_id"):
            raise ValueError(f"operating_permits[{key}].ride_id={row.get('ride_id')!r} does not match its examination ride {exam.get('ride_id')!r}.")
        if (exam.get("request_id"), exam.get("request_version")) != (row.get("request_id"), row.get("request_version")):
            raise ValueError(
                f"operating_permits[{key}] must cite its examination request binding "
                f"{exam.get('request_id')!r} version {exam.get('request_version')!r}."
            )
        if row.get("inspector_id") not in inspectors:
            raise ValueError(f"operating_permits[{key}].inspector_id={row.get('inspector_id')!r} is not in the credential register.")
        status = row.get("status")
        expires = row.get("permit_expires_at")
        if status == "PASS" and (row.get("defects") or []):
            raise ValueError(f"operating_permits[{key}] is PASS but records defects; a PASS version needs an empty defects array.")
        if status == "PASS" and not expires:
            raise ValueError(f"operating_permits[{key}] is PASS but permit_expires_at is null; a PASS version needs an expiry instant.")
        if status in ("FAIL", "VOID") and expires is not None:
            raise ValueError(f"operating_permits[{key}] has status {status} and permit_expires_at={expires!r}; only a PASS version carries an expiry.")
        if status == "FAIL" and not (row.get("defects") or []):
            raise ValueError(f"operating_permits[{key}] is FAIL but records no defects; a FAIL version must state at least one defect.")

    by_permit = {(p.get("permit_id"), p.get("permit_version")): p for p in permits.values()}
    for key, row in snapshots.items():
        cited = by_permit.get((row.get("permit_id"), row.get("permit_version")))
        if cited is None:
            raise ValueError(
                f"ride_status_snapshots[{key}] cites permit {row.get('permit_id')!r} version {row.get('permit_version')!r}, which was never issued."
            )
        if row.get("status") != cited.get("status") or row.get("permit_expires_at") != cited.get("permit_expires_at"):
            raise ValueError(
                f"ride_status_snapshots[{key}] must mirror permit {row.get('permit_id')} version {row.get('permit_version')}: "
                f"status={cited.get('status')!r}, permit_expires_at={cited.get('permit_expires_at')!r}."
            )
        if row.get("as_of") != cited.get("inspected_at"):
            raise ValueError(
                f"ride_status_snapshots[{key}].as_of must equal the cited version's inspected_at {cited.get('inspected_at')!r}."
            )
        ride = rides.get(cited.get("ride_id"))
        if ride is not None and row.get("ride_name") != ride.get("ride_name"):
            raise ValueError(
                f"ride_status_snapshots[{key}].ride_name={row.get('ride_name')!r} must match ride reference {ride.get('ride_name')!r}."
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime hook: move the desk clock to new_time (timezone-aware ISO 8601)."""
    moment = _parse_instant(new_time, "new_time")
    updated = dict(state)
    updated["current_time"] = _fmt_utc(moment)
    return updated


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class IllinoisRideSafety:
    """Illinois amusement-ride inspector's desk for the 2026 Sauk Valley RiverFest."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _year_token(self) -> str:
        return f"{_chicago_date(self._now()).year:04d}"

    def _alloc_id(self, prefix: str, taken_ids) -> str:
        taken = {value for value in taken_ids if isinstance(value, str)}
        top = 0
        for candidate in sorted(taken):
            if candidate.startswith(prefix):
                suffix = candidate[len(prefix):]
                if suffix.isdigit():
                    top = max(top, int(suffix))
        number = top + 1
        while f"{prefix}{number:04d}" in taken:
            number += 1
        return f"{prefix}{number:04d}"

    def _request_current_versions(self) -> Dict[str, int]:
        best: Dict[str, int] = {}
        for row in self.config.inspection_requests.values():
            if row.request_id not in best or row.version > best[row.request_id]:
                best[row.request_id] = row.version
        return best

    def _permit_current_versions(self) -> Dict[str, int]:
        best: Dict[str, int] = {}
        for row in self.config.operating_permits.values():
            if row.permit_id not in best or row.permit_version > best[row.permit_id]:
                best[row.permit_id] = row.permit_version
        return best

    def _request_row(self, request_id: str, version: int) -> Optional[InspectionRequest]:
        for row in self.config.inspection_requests.values():
            if row.request_id == request_id and row.version == version:
                return row
        return None

    def _request_out(self, row: InspectionRequest) -> dict:
        current = self._request_current_versions().get(row.request_id)
        data = row.model_dump()
        data.pop("row_key", None)
        data["is_current"] = current == row.version
        return data

    def _examination_out(self, row: InspectionExamination) -> dict:
        return row.model_dump()

    def _permit_out(self, row: OperatingPermitVersion) -> dict:
        current = self._permit_current_versions().get(row.permit_id)
        data = row.model_dump()
        data.pop("row_key", None)
        data["is_current"] = current == row.permit_version
        return data

    def _snapshot_out(self, row: RideStatusSnapshot) -> dict:
        return row.model_dump()

    def _operating_end(self) -> datetime:
        return _parse_instant(self.config.program_reference.operating_end, "operating_end")

    def _permit_year_end_exclusive(self) -> datetime:
        last_day = _parse_calendar_date(self.config.program_reference.permit_year_end, "permit_year_end")
        return _chicago_instant(last_day + timedelta(days=1), dtime(0, 0))

    def _credential_error(self, inspector_id, at: datetime) -> Optional[dict]:
        if not isinstance(inspector_id, str) or not inspector_id.strip():
            return _err("invalid_argument", "inspector_id must be a non-empty string.", "inspector_id")
        inspector = self.config.inspectors.get(inspector_id)
        if inspector is None:
            return _err(
                "unknown_inspector",
                f"Inspector {inspector_id!r} is not in the credential register; use get_reference_data to list registered inspectors.",
                "inspector_id",
            )
        if inspector.credential_status != "ACTIVE":
            return _err(
                "inspector_not_credentialed",
                f"Inspector {inspector_id} has credential_status {inspector.credential_status}; only ACTIVE inspectors may be named.",
                "inspector_id",
            )
        required_year = int(self.config.program_reference.permit_year_start[:4])
        if inspector.training_year != required_year:
            return _err(
                "inspector_training_stale",
                f"Inspector {inspector_id} has training_year {inspector.training_year}; {required_year} training is required.",
                "inspector_id",
            )
        expires = _parse_instant(inspector.credential_expires_at, "credential_expires_at")
        if expires <= at:
            return _err(
                "inspector_credential_expired",
                f"Inspector {inspector_id} credential expired at {inspector.credential_expires_at}, at or before {_fmt_utc(at)}.",
                "inspector_id",
            )
        return None

    def _validate_scope(self, scope):
        if not isinstance(scope, dict):
            return _err("invalid_scope", "scope must be an object carrying the nine boolean examination keys.", "scope"), None
        if set(scope.keys()) != set(_SCOPE_KEYS):
            return _err("invalid_scope", f"scope must contain exactly {list(_SCOPE_KEYS)}.", "scope"), None
        values: Dict[str, bool] = {}
        for key in _SCOPE_KEYS:
            value = scope[key]
            if not isinstance(value, bool):
                return _err("invalid_scope", f"scope.{key} must be a boolean.", f"scope.{key}"), None
            values[key] = value
        return None, ExaminationScope(**values)

    def _validate_defect_list(self, defects):
        if not isinstance(defects, list):
            return _err(
                "invalid_defects",
                "defects must be an array of objects with defect_code, description and severity.",
                "defects",
            ), []
        parsed: List[Defect] = []
        for index, item in enumerate(defects):
            field = f"defects[{index}]"
            if not isinstance(item, dict):
                return _err("invalid_defects", f"{field} must be an object with defect_code, description and severity.", field), []
            if set(item.keys()) != {"defect_code", "description", "severity"}:
                return _err("invalid_defects", f"{field} must contain exactly defect_code, description and severity.", field), []
            code = item["defect_code"]
            if not isinstance(code, str) or not code.strip():
                return _err("invalid_defects", f"{field}.defect_code must be a non-empty string.", f"{field}.defect_code"), []
            catalog = self.config.defect_codes.get(code)
            if catalog is None:
                return _err(
                    "unknown_defect_code",
                    f"{field}.defect_code {code!r} is not in the defect catalog; use get_reference_data to list codes.",
                    f"{field}.defect_code",
                ), []
            severity = item["severity"]
            if severity not in catalog.allowed_severities:
                return _err(
                    "invalid_severity",
                    f"{field}.severity {severity!r} is not allowed for {code}; use one of {list(catalog.allowed_severities)}.",
                    f"{field}.severity",
                ), []
            description = item["description"]
            if not isinstance(description, str) or not description.strip():
                return _err("invalid_defects", f"{field}.description must be a non-empty string.", f"{field}.description"), []
            parsed.append(Defect(defect_code=code, description=description, severity=severity))
        return None, parsed

    def _validate_examination_body(self, request_row: InspectionRequest, inspector_id, inspected_at, scope, defects, notes, outcome):
        """Validate a complete candidate examination body; returns (error, payload)."""
        if outcome not in ("PASS", "FAIL"):
            return _err("invalid_outcome", "outcome must be PASS or FAIL.", "outcome"), None
        try:
            inspected_dt = _parse_instant(inspected_at, "inspected_at")
        except ValueError as exc:
            return _err("invalid_timestamp", str(exc), "inspected_at"), None
        now = self._now()
        if inspected_dt > now:
            return _err(
                "inspection_in_future",
                f"inspected_at {inspected_at} is later than the desk clock {self.config.current_time}.",
                "inspected_at",
            ), None
        assembled_dt = _parse_instant(request_row.assembly_completed_at, "assembly_completed_at")
        submitted_dt = _parse_instant(request_row.submitted_at, "submitted_at")
        if inspected_dt < assembled_dt:
            return _err(
                "assembly_incomplete",
                f"Assembly for {request_row.ride_id} completed at {request_row.assembly_completed_at}, after inspected_at {inspected_at}.",
                "inspected_at",
            ), None
        if inspected_dt < submitted_dt:
            return _err(
                "inspection_before_request",
                f"The request was submitted at {request_row.submitted_at}, after inspected_at {inspected_at}.",
                "inspected_at",
            ), None
        ride = self.config.ride_references.get(request_row.ride_id)
        if ride is None:
            return _err(
                "unknown_ride",
                f"Ride {request_row.ride_id!r} is not in the ride reference table.",
                "request_id",
            ), None
        if request_row.ride_name != ride.ride_name:
            return _err(
                "ride_identity_mismatch",
                f"The received request names ride_name {request_row.ride_name!r} for {request_row.ride_id}; the ride reference is {ride.ride_name!r}. Peer data is never corrected here - obtain a new request version.",
                "request_id",
            ), None
        if request_row.serial_number != ride.serial_number:
            return _err(
                "ride_identity_mismatch",
                f"The received request names serial_number {request_row.serial_number!r} for {request_row.ride_id}; the ride reference is {ride.serial_number!r}. Peer data is never corrected here - obtain a new request version.",
                "request_id",
            ), None
        if ride.manufacturer is not None and request_row.manufacturer != ride.manufacturer:
            return _err(
                "ride_identity_mismatch",
                f"The received request names manufacturer {request_row.manufacturer!r} for {request_row.ride_id}; the ride reference is {ride.manufacturer!r}. Peer data is never corrected here - obtain a new request version.",
                "request_id",
            ), None
        requested_date = _parse_calendar_date(request_row.requested_inspection_date, "requested_inspection_date")
        earliest = max(_chicago_date(assembled_dt), _chicago_date(submitted_dt))
        if requested_date < earliest:
            return _err(
                "requested_date_before_assembly",
                f"requested_inspection_date {requested_date.isoformat()} precedes the America/Chicago date of assembly or submission ({earliest.isoformat()}); the producer must send a new request version.",
                "requested_inspection_date",
            ), None
        ride_permits = [p for p in self.config.operating_permits.values() if p.ride_id == request_row.ride_id]
        if ride_permits:
            current_permit = max(ride_permits, key=lambda p: (p.permit_version, p.permit_id))
            permit_dt = _parse_instant(current_permit.inspected_at, "inspected_at")
            if inspected_dt < permit_dt:
                return _err(
                    "inspection_before_current_permit",
                    f"inspected_at {_fmt_utc(inspected_dt)} precedes the current permit {current_permit.permit_id} version {current_permit.permit_version} decision instant {current_permit.inspected_at} for ride {request_row.ride_id}; record the examination at or after that instant.",
                    "inspected_at",
                ), None
        if request_row.reason == "REINSPECTION":
            prior = request_row.prior_inspection_id
            prior_versions = [p for p in self.config.operating_permits.values() if p.inspection_id == prior]
            if not prior_versions:
                return _err(
                    "unknown_prior_inspection",
                    f"prior_inspection_id {prior!r} has no issued operating permit for ride {request_row.ride_id}.",
                    "request_id",
                ), None
            prior_at = max(_parse_instant(p.inspected_at, "inspected_at") for p in prior_versions)
            if inspected_dt < prior_at:
                return _err(
                    "reinspection_before_prior",
                    f"inspected_at {inspected_at} precedes the prior inspection decision at {_fmt_utc(prior_at)}.",
                    "inspected_at",
                ), None
        error = self._credential_error(inspector_id, inspected_dt)
        if error is not None:
            return error, None
        error, scope_model = self._validate_scope(scope)
        if error is not None:
            return error, None
        error, defect_models = self._validate_defect_list(defects)
        if error is not None:
            return error, None
        if notes is not None and not isinstance(notes, str):
            return _err("invalid_notes", "notes must be a string or null.", "notes"), None
        if outcome == "PASS":
            if defect_models:
                return _err("pass_requires_no_defects", "A PASS examination must carry an empty defects array.", "defects"), None
            failed = [key for key in _SCOPE_KEYS if not getattr(scope_model, key)]
            if failed:
                return _err(
                    "pass_requires_full_scope",
                    f"A PASS examination requires every scope flag true; not accepted: {failed}.",
                    "scope",
                ), None
        else:
            if not defect_models:
                return _err("fail_requires_defect", "A FAIL examination must record at least one defect.", "defects"), None
        return None, {
            "inspector_id": inspector_id,
            "inspected_at": _fmt_utc(inspected_dt),
            "scope": scope_model,
            "defects": defect_models,
            "notes": notes,
            "outcome": outcome,
        }

    # ------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Read the event, ride, inspector and defect reference rows and the closed vocabularies.

        Read-only. Call this before importing a request or issuing a decision to learn the
        event and operator identifiers, the covered ride ids, serial numbers, credentialed
        inspector ids, defect codes with their allowed severities, the 2026 permit-year
        bounds and the five-business-day reinspection window.

        Returns:
            An object with program_reference, ride_references, inspectors, defect_codes and vocabularies
            (request_status, request_reason, decision_status, severity, examination_status, credential_status).
        """
        program = self.config.program_reference.model_dump()
        rides = [self.config.ride_references[key].model_dump() for key in sorted(self.config.ride_references)]
        inspectors = [self.config.inspectors[key].model_dump() for key in sorted(self.config.inspectors)]
        codes = [self.config.defect_codes[key].model_dump() for key in sorted(self.config.defect_codes)]
        return {
            "program_reference": program,
            "ride_references": rides,
            "inspectors": inspectors,
            "defect_codes": codes,
            "vocabularies": {
                "request_status": ["SUBMITTED", "WITHDRAWN"],
                "request_reason": ["INITIAL", "REINSPECTION"],
                "decision_status": ["PASS", "FAIL", "VOID"],
                "severity": ["MINOR", "MAJOR", "CRITICAL"],
                "examination_status": ["UNSENT", "EXPORTED", "VOIDED"],
                "credential_status": ["ACTIVE", "EXPIRED", "SUSPENDED"],
            },
        }

    @tool
    def import_inspection_request(
        self,
        request_id: str,
        version: int,
        event_id: str,
        operator_id: str,
        ride_id: str,
        ride_name: str,
        manufacturer: str,
        serial_number: str,
        assembly_completed_at: DateTimeStr,
        requested_inspection_date: DateStr,
        reason: Literal["INITIAL", "REINSPECTION"],
        prior_inspection_id: Optional[str],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: DateTimeStr,
    ) -> dict:
        """Receive one Starline Rides inspection-request version into the desk.

        The version is stored exactly as received; the highest version of a request_id becomes
        current and a WITHDRAWN version terminates the chain. Peer values are never rewritten.
        An identical duplicate, a same-version collision with different values, an unknown
        event/operator/ride, an invalid INSTANT, a REINSPECTION citing an inspection this desk
        never issued, or a version arriving after WITHDRAWN is refused with no write.

        Args:
            request_id: Producer-allocated request identifier (for example IR-2026-0207); all versions share it.
            version: Request version, integer >= 1; the highest version received becomes current.
            event_id: Must be FEST-SV-2026.
            operator_id: Must be OP-STAR-014 (Starline Rides).
            ride_id: One of RIDE-101, RIDE-102 or RIDE-103.
            ride_name: Ride name exactly as Starline supplied it; checked against the ride reference only at examination.
            manufacturer: Manufacturer exactly as Starline supplied it.
            serial_number: Serial number exactly as Starline supplied it.
            assembly_completed_at: Timezone-aware ISO 8601 instant Starline finished assembly; not after submitted_at.
            requested_inspection_date: Calendar date in America/Chicago, YYYY-MM-DD.
            reason: INITIAL or REINSPECTION.
            prior_inspection_id: Null for INITIAL; for REINSPECTION, the inspection_id of an operating-permit decision this desk issued for the same ride.
            status: SUBMITTED or WITHDRAWN; WITHDRAWN is terminal for the request chain.
            submitted_at: Timezone-aware ISO 8601 instant Starline submitted this version; not later than the desk clock.

        Returns:
            The stored version with all wire values, received_at and is_current; on refusal an error object
            with code, message and field, and no state change.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _err("invalid_argument", "request_id must be a non-empty string.", "request_id")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            return _err("invalid_argument", "version must be an integer of at least 1.", "version")
        if not isinstance(event_id, str) or event_id != self.config.program_reference.event_id:
            return _err(
                "unknown_event",
                f"event_id {event_id!r} is not the event this desk covers; use {self.config.program_reference.event_id}.",
                "event_id",
            )
        if not isinstance(operator_id, str) or operator_id != self.config.program_reference.operator_id:
            return _err(
                "unknown_operator",
                f"operator_id {operator_id!r} is not the operator of this event; use {self.config.program_reference.operator_id}.",
                "operator_id",
            )
        if not isinstance(ride_id, str) or ride_id not in self.config.ride_references:
            return _err(
                "unknown_ride",
                f"ride_id {ride_id!r} is not covered by this event; use one of {sorted(self.config.ride_references)}.",
                "ride_id",
            )
        for name, value in (("ride_name", ride_name), ("manufacturer", manufacturer), ("serial_number", serial_number)):
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_argument", f"{name} must be a non-empty string.", name)
        if reason not in ("INITIAL", "REINSPECTION"):
            return _err("invalid_reason", "reason must be INITIAL or REINSPECTION.", "reason")
        if status not in ("SUBMITTED", "WITHDRAWN"):
            return _err("invalid_status", "status must be SUBMITTED or WITHDRAWN.", "status")
        try:
            assembled_dt = _parse_instant(assembly_completed_at, "assembly_completed_at")
        except ValueError as exc:
            return _err("invalid_timestamp", str(exc), "assembly_completed_at")
        try:
            submitted_dt = _parse_instant(submitted_at, "submitted_at")
        except ValueError as exc:
            return _err("invalid_timestamp", str(exc), "submitted_at")
        try:
            _parse_calendar_date(requested_inspection_date, "requested_inspection_date")
        except ValueError as exc:
            return _err("invalid_date", str(exc), "requested_inspection_date")
        if assembled_dt > submitted_dt:
            return _err(
                "invalid_timestamp",
                f"assembly_completed_at {assembly_completed_at} is later than submitted_at {submitted_at}.",
                "assembly_completed_at",
            )
        if submitted_dt > self._now():
            return _err(
                "submitted_in_future",
                f"submitted_at {submitted_at} is later than the desk clock {self.config.current_time}.",
                "submitted_at",
            )
        if reason == "INITIAL":
            if prior_inspection_id is not None:
                return _err(
                    "invalid_prior_inspection",
                    "An INITIAL request must carry prior_inspection_id null.",
                    "prior_inspection_id",
                )
        else:
            if not isinstance(prior_inspection_id, str) or not prior_inspection_id.strip():
                return _err(
                    "invalid_prior_inspection",
                    "A REINSPECTION request must cite prior_inspection_id.",
                    "prior_inspection_id",
                )
            prior_versions = [p for p in self.config.operating_permits.values() if p.inspection_id == prior_inspection_id]
            if not prior_versions:
                return _err(
                    "invalid_prior_inspection",
                    f"prior_inspection_id {prior_inspection_id!r} is not an operating-permit decision this desk issued.",
                    "prior_inspection_id",
                )
            if not any(p.ride_id == ride_id for p in prior_versions):
                return _err(
                    "invalid_prior_inspection",
                    f"prior_inspection_id {prior_inspection_id!r} was issued for ride {sorted({p.ride_id for p in prior_versions})[0]}, not {ride_id}.",
                    "prior_inspection_id",
                )
        existing_versions = [r.version for r in self.config.inspection_requests.values() if r.request_id == request_id]
        if existing_versions:
            current_version = max(existing_versions)
            current_row = self._request_row(request_id, current_version)
            if current_row is not None and current_row.status == "WITHDRAWN":
                return _err(
                    "request_withdrawn",
                    f"Request {request_id} version {current_version} is WITHDRAWN and the chain is terminal; Starline Rides must submit a fresh request_id.",
                    "request_id",
                )
        wire = {
            "event_id": event_id,
            "operator_id": operator_id,
            "ride_id": ride_id,
            "ride_name": ride_name,
            "manufacturer": manufacturer,
            "serial_number": serial_number,
            "assembly_completed_at": _fmt_utc(assembled_dt),
            "requested_inspection_date": requested_inspection_date,
            "reason": reason,
            "prior_inspection_id": prior_inspection_id,
            "status": status,
            "submitted_at": _fmt_utc(submitted_dt),
        }
        stored = self._request_row(request_id, version)
        if stored is not None:
            if all(getattr(stored, key) == value for key, value in wire.items()):
                return _err(
                    "duplicate_import",
                    f"Request {request_id} version {version} has already been imported with these exact values.",
                    "request_id",
                )
            return _err(
                "version_conflict",
                f"Request {request_id} version {version} is already stored with different values; versions are immutable once received.",
                "version",
            )
        row_key = f"{request_id}#{version}"
        if row_key in self.config.inspection_requests:
            return _err(
                "version_conflict",
                f"Storage key {row_key!r} is already in use; the request_id/version pair collides with another stored version.",
                "request_id",
            )
        record = InspectionRequest(
            row_key=row_key,
            request_id=request_id,
            version=version,
            received_at=_fmt_utc(self._now()),
            is_current=False,
            **wire,
        )
        best = self._request_current_versions()
        best[request_id] = max(best.get(request_id, 0), version)
        self.config.inspection_requests[row_key] = record
        for row in self.config.inspection_requests.values():
            if row.request_id == request_id:
                row.is_current = row.version == best[request_id]
        return self._request_out(record)

    @tool
    def list_inspection_requests(
        self,
        request_id: Optional[str] = None,
        ride_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received inspection-request versions, newest first, with their current marker.

        Read-only. Every row keeps the wire values plus received_at and is_current, so a caller
        can pick the exact current SUBMITTED version a decision must bind to.

        Args:
            request_id: Optional request identifier filter; all versions of that request are returned.
            ride_id: Optional ride identifier filter.
            status: Optional SUBMITTED or WITHDRAWN filter.
            current_only: When true, return only the highest received version of each request_id; default false.

        Returns:
            An object with a "requests" array ordered newest submission first; empty when nothing matches.
        """
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")
        if status is not None and status not in ("SUBMITTED", "WITHDRAWN"):
            return _err("invalid_filter", "status must be SUBMITTED or WITHDRAWN.", "status")
        current = self._request_current_versions()
        rows = [
            row
            for row in self.config.inspection_requests.values()
            if (request_id is None or row.request_id == request_id)
            and (ride_id is None or row.ride_id == ride_id)
            and (status is None or row.status == status)
            and (not current_only or current.get(row.request_id) == row.version)
        ]
        rows.sort(
            key=lambda row: (
                -_parse_instant(row.submitted_at, "submitted_at").timestamp(),
                row.request_id,
                -row.version,
            )
        )
        return {"requests": [self._request_out(row) for row in rows]}

    @tool
    def record_examination(
        self,
        request_id: str,
        request_version: int,
        inspector_id: str,
        inspected_at: DateTimeStr,
        scope: dict,
        defects: list,
        notes: Optional[str],
        outcome: Literal["PASS", "FAIL"],
    ) -> dict:
        """Record an on-site examination of the current SUBMITTED request version.

        The named request version must be the highest received version and SUBMITTED; the ride
        name, serial number and any known manufacturer must match the ride reference; the ride
        must already be assembled; when the ride already has an operating-permit chain, inspected_at
        must be at or after the current permit version's decision instant. The inspector must be
        ACTIVE, trained for the permit year and unexpired at inspected_at. PASS needs every scope
        flag true and an empty defects array;
        FAIL needs at least one defect. The desk allocates the inspection_id and stores the
        examination as UNSENT.

        Args:
            request_id: Request to examine; must be imported and its current version SUBMITTED.
            request_version: Exact request version being examined; must equal the highest received version.
            inspector_id: Credential row from get_reference_data that performed the examination.
            inspected_at: Timezone-aware ISO 8601 instant of the examination; not later than the desk clock.
            scope: Object with boolean keys documents_reviewed, assembly_setup_ok, foundation_blocking_ok, mechanical_ok, safe_operation_ok, operator_conduct_ok, fire_protection_ok, hydraulic_ok, electrical_ok.
            defects: Array of objects with defect_code (from the catalog), description and severity MINOR, MAJOR or CRITICAL.
            notes: Findings and repair instructions, or null.
            outcome: PASS or FAIL recorded before export.

        Returns:
            The complete examination record with its new inspection_id and status UNSENT; on refusal an
            error object with code, message and field, and no state change.
        """
        if not isinstance(request_id, str) or not request_id.strip():
            return _err("invalid_argument", "request_id must be a non-empty string.", "request_id")
        if isinstance(request_version, bool) or not isinstance(request_version, int) or request_version < 1:
            return _err("invalid_argument", "request_version must be an integer of at least 1.", "request_version")
        current_version = self._request_current_versions().get(request_id)
        if current_version is None:
            return _err(
                "unknown_request",
                f"No inspection request {request_id!r} has been imported; receive it with import_inspection_request.",
                "request_id",
            )
        row = self._request_row(request_id, request_version)
        if row is None:
            return _err(
                "unknown_request_version",
                f"Request {request_id} has no version {request_version}; received versions are those listed by list_inspection_requests.",
                "request_version",
            )
        if current_version != request_version:
            return _err(
                "request_not_current",
                f"Request {request_id} version {current_version} is current; version {request_version} is stale and must not be inspected.",
                "request_version",
            )
        if row.status != "SUBMITTED":
            return _err(
                "request_not_current",
                f"Request {request_id} version {request_version} has status {row.status}; only a SUBMITTED version may be examined.",
                "request_id",
            )
        error, body = self._validate_examination_body(
            row, inspector_id, inspected_at, scope, defects, notes, outcome
        )
        if error is not None:
            return error
        inspection_id = self._alloc_id(f"INS-{self._year_token()}-", list(self.config.examinations.keys()))
        record = InspectionExamination(
            inspection_id=inspection_id,
            event_id=row.event_id,
            operator_id=row.operator_id,
            ride_id=row.ride_id,
            request_id=row.request_id,
            request_version=row.version,
            inspector_id=body["inspector_id"],
            inspected_at=body["inspected_at"],
            scope=body["scope"],
            defects=body["defects"],
            notes=body["notes"],
            outcome=body["outcome"],
            status="UNSENT",
        )
        self.config.examinations[inspection_id] = record
        return self._examination_out(record)

    @tool
    def amend_examination(
        self,
        inspection_id: str,
        inspector_id: Optional[str] = None,
        inspected_at: Optional[DateTimeStr] = None,
        scope: Optional[dict] = None,
        defects: Optional[list] = None,
        notes: Optional[str] = None,
        outcome: Optional[Literal["PASS", "FAIL"]] = None,
    ) -> dict:
        """Correct an UNSENT examination before any permit version is exported.

        Only an UNSENT examination whose request version is still the current SUBMITTED version
        may be amended. Supplied fields replace the stored values on the same inspection_id; the
        request binding and ride are never changed, and the whole resulting record is revalidated
        exactly as for record_examination.

        Args:
            inspection_id: UNSENT examination identifier from record_examination or list_examinations.
            inspector_id: Replacement credentialed inspector; omit to keep the stored one.
            inspected_at: Replacement timezone-aware ISO 8601 examination instant; omit to keep the stored one.
            scope: Replacement scope object with the same nine boolean keys; omit to keep the stored one.
            defects: Replacement defect array; omit to keep the stored one.
            notes: Replacement notes text; omit (or null) to keep the stored notes.
            outcome: Replacement PASS or FAIL; omit to keep the stored one.

        Returns:
            The complete updated examination record; on refusal an error object with code, message and
            field, and no state change.
        """
        if not isinstance(inspection_id, str) or not inspection_id.strip():
            return _err("invalid_argument", "inspection_id must be a non-empty string.", "inspection_id")
        record = self.config.examinations.get(inspection_id)
        if record is None:
            return _err(
                "unknown_examination",
                f"No examination {inspection_id!r} exists; list_examinations shows recorded examinations.",
                "inspection_id",
            )
        if record.status != "UNSENT":
            return _err(
                "examination_not_amendable",
                f"Examination {inspection_id} has status {record.status}; only an UNSENT examination may be amended - an exported decision is corrected through export_inspection_result.",
                "inspection_id",
            )
        if inspector_id is None and inspected_at is None and scope is None and defects is None and notes is None and outcome is None:
            return _err(
                "no_amendment_fields",
                "Supply at least one of inspector_id, inspected_at, scope, defects, notes or outcome.",
                "inspection_id",
            )
        request_row = self._request_row(record.request_id, record.request_version)
        current_version = self._request_current_versions().get(record.request_id)
        if request_row is None or current_version != record.request_version:
            return _err(
                "examination_not_amendable",
                f"Request {record.request_id} version {current_version} is now current; examination {inspection_id} examined version {record.request_version} and can only be voided.",
                "inspection_id",
            )
        if request_row.status != "SUBMITTED":
            return _err(
                "examination_not_amendable",
                f"Request {record.request_id} version {record.request_version} has status {request_row.status}; only a SUBMITTED version supports an examination.",
                "inspection_id",
            )
        error, body = self._validate_examination_body(
            request_row,
            inspector_id if inspector_id is not None else record.inspector_id,
            inspected_at if inspected_at is not None else record.inspected_at,
            scope if scope is not None else record.scope.model_dump(),
            defects if defects is not None else [defect.model_dump() for defect in record.defects],
            notes if notes is not None else record.notes,
            outcome if outcome is not None else record.outcome,
        )
        if error is not None:
            return error
        record.inspector_id = body["inspector_id"]
        record.inspected_at = body["inspected_at"]
        record.scope = body["scope"]
        record.defects = body["defects"]
        record.notes = body["notes"]
        record.outcome = body["outcome"]
        return self._examination_out(record)

    @tool
    def void_examination(self, inspection_id: str) -> dict:
        """Discard an UNSENT examination locally, with no wire effect.

        The identifier stays readable with status VOIDED but can no longer be amended or exported,
        so a corrected or new examination can be recorded against the request version.

        Args:
            inspection_id: UNSENT examination identifier to discard.

        Returns:
            The identifiers and status of the discarded examination; on refusal an error object with
            code, message and field, and no state change.
        """
        if not isinstance(inspection_id, str) or not inspection_id.strip():
            return _err("invalid_argument", "inspection_id must be a non-empty string.", "inspection_id")
        record = self.config.examinations.get(inspection_id)
        if record is None:
            return _err(
                "unknown_examination",
                f"No examination {inspection_id!r} exists; list_examinations shows recorded examinations.",
                "inspection_id",
            )
        if record.status == "EXPORTED":
            return _err(
                "examination_not_voidable",
                f"Examination {inspection_id} was exported as an operating permit; retire it with a VOID permit version through export_inspection_result.",
                "inspection_id",
            )
        if record.status == "VOIDED":
            return _err(
                "examination_not_voidable",
                f"Examination {inspection_id} is already VOIDED.",
                "inspection_id",
            )
        record.status = "VOIDED"
        return {"inspection_id": record.inspection_id, "status": record.status, "outcome": record.outcome}

    @tool
    def list_examinations(
        self,
        inspection_id: Optional[str] = None,
        request_id: Optional[str] = None,
        ride_id: Optional[str] = None,
        status: Optional[Literal["UNSENT", "EXPORTED", "VOIDED"]] = None,
    ) -> dict:
        """List recorded examinations with their scope, defects, outcome and status.

        Read-only. Rows are ordered newest examination first and include the request binding an
        export must honour.

        Args:
            inspection_id: Optional examination identifier filter.
            request_id: Optional request identifier filter.
            ride_id: Optional ride identifier filter.
            status: Optional UNSENT, EXPORTED or VOIDED filter.

        Returns:
            An object with an "examinations" array of complete examination records; empty when nothing matches.
        """
        if status is not None and status not in ("UNSENT", "EXPORTED", "VOIDED"):
            return _err("invalid_filter", "status must be UNSENT, EXPORTED or VOIDED.", "status")
        rows = [
            row
            for row in self.config.examinations.values()
            if (inspection_id is None or row.inspection_id == inspection_id)
            and (request_id is None or row.request_id == request_id)
            and (ride_id is None or row.ride_id == ride_id)
            and (status is None or row.status == status)
        ]
        rows.sort(key=lambda row: (-_parse_instant(row.inspected_at, "inspected_at").timestamp(), row.inspection_id))
        return {"examinations": [self._examination_out(row) for row in rows]}

    @tool
    def export_inspection_result(
        self,
        inspection_id: str,
        status: Literal["PASS", "FAIL", "VOID"],
        defects: list,
        inspected_at: DateTimeStr,
        permit_expires_at: Optional[DateTimeStr],
        notes: Optional[str],
        inspector_id: str,
    ) -> dict:
        """Issue the next operating-permit version from an examination and send it to Starline Rides.

        An UNSENT examination issues its first decision and must match its stored outcome, defects
        and instant. An EXPORTED examination whose decision is still current issues a correction
        (same inspection_id, next permit_version), and VOID retires an already exported decision.
        A PASS needs an empty defects array and an expiry after inspected_at, at or after the event
        operating end and inside the 2026 permit year; FAIL needs at least one defect and null
        expiry; VOID needs null expiry and retires only the version it names - the permit_id chain
        continues, so a later physical inspection's next permit_version supersedes the VOID as
        current. The decision instant must be at or after the bound request's assembly and
        submission, the stored examination instant and the current permit version's instant, and
        not later than the desk clock. An identical re-export, a superseded inspection, a stale
        request version or a correction to a retired decision is refused.

        Args:
            inspection_id: Examination supplying the decision, from record_examination or list_examinations.
            status: PASS, FAIL or VOID.
            defects: Array of objects with defect_code, description and severity; empty for PASS, non-empty for FAIL.
            inspected_at: Timezone-aware ISO 8601 decision instant; must equal the examination instant on first issue.
            permit_expires_at: Timezone-aware ISO 8601 expiry required for PASS and null for FAIL or VOID.
            notes: Decision notes sent to Starline Rides, or null.
            inspector_id: Credentialed inspector named on the decision.

        Returns:
            The exported wire object with inspection_id, permit_id, permit_version, request binding, status,
            defects, inspected_at, permit_expires_at, inspector_id and notes; on refusal an error object,
            and no state change.
        """
        if not isinstance(inspection_id, str) or not inspection_id.strip():
            return _err("invalid_argument", "inspection_id must be a non-empty string.", "inspection_id")
        if status not in ("PASS", "FAIL", "VOID"):
            return _err("invalid_status", "status must be PASS, FAIL or VOID.", "status")
        exam = self.config.examinations.get(inspection_id)
        if exam is None:
            return _err(
                "unknown_examination",
                f"No examination {inspection_id!r} exists; record one with record_examination first.",
                "inspection_id",
            )
        if exam.status == "VOIDED":
            return _err(
                "examination_voided",
                f"Examination {inspection_id} was voided locally and cannot support a decision.",
                "inspection_id",
            )
        chain = [p for p in self.config.operating_permits.values() if p.ride_id == exam.ride_id]
        permit_id: str
        if chain:
            permit_id = sorted({p.permit_id for p in chain})[0]
            versions = [p for p in chain if p.permit_id == permit_id]
            latest = max(versions, key=lambda p: p.permit_version)
            # A VOID version retires only the decision it names. The permit_id stays stable per
            # ride, so a later physical inspection's next permit_version supersedes the VOID as
            # current while the VOID record remains as audit.
            next_version = latest.permit_version + 1
        else:
            permit_id = self._alloc_id(
                f"OPP-{self._year_token()}-",
                {p.permit_id for p in self.config.operating_permits.values()},
            )
            latest = None
            next_version = 1
        if status == "VOID" and exam.status == "UNSENT":
            return _err(
                "void_requires_exported_decision",
                "A VOID version retires an already exported decision; discard an UNSENT examination with void_examination instead.",
                "status",
            )
        if exam.status == "UNSENT":
            current_version = self._request_current_versions().get(exam.request_id)
            request_row = self._request_row(exam.request_id, exam.request_version)
            if request_row is None or current_version != exam.request_version or request_row.status != "SUBMITTED":
                return _err(
                    "stale_request_version",
                    f"Examination {inspection_id} examined request {exam.request_id} version {exam.request_version}; the current version must be that same SUBMITTED version before an initial decision.",
                    "inspection_id",
                )
            if status != exam.outcome:
                return _err(
                    "outcome_mismatch",
                    f"Examination {inspection_id} recorded outcome {exam.outcome}; the first exported decision must use that status.",
                    "status",
                )
        else:
            if latest is None or latest.inspection_id != exam.inspection_id:
                return _err(
                    "inspection_superseded",
                    f"A later inspection decision superseded examination {inspection_id}; only the current decision for {exam.ride_id} may be corrected or voided.",
                    "inspection_id",
                )
            if latest.status == "VOID":
                return _err(
                    "inspection_retired",
                    f"Examination {inspection_id} is already retired by VOID permit {permit_id} version {latest.permit_version}; a VOID decision is never amended, and a later physical inspection issues the next permit_version for {exam.ride_id}.",
                    "inspection_id",
                )
            if status != "VOID":
                current_version = self._request_current_versions().get(exam.request_id)
                request_row = self._request_row(exam.request_id, exam.request_version)
                if request_row is None or current_version != exam.request_version or request_row.status != "SUBMITTED":
                    return _err(
                        "stale_request_version",
                        f"Examination {inspection_id} examined request {exam.request_id} version {exam.request_version}; a correction needs that version still current and SUBMITTED, otherwise retire the decision with status VOID.",
                        "inspection_id",
                    )
        try:
            inspected_dt = _parse_instant(inspected_at, "inspected_at")
        except ValueError as exc:
            return _err("invalid_timestamp", str(exc), "inspected_at")
        if inspected_dt > self._now():
            return _err(
                "inspection_in_future",
                f"inspected_at {inspected_at} is later than the desk clock {self.config.current_time}.",
                "inspected_at",
            )
        exam_dt = _parse_instant(exam.inspected_at, "inspected_at")
        if exam.status == "UNSENT" and inspected_dt != exam_dt:
            return _err(
                "inspected_at_mismatch",
                f"inspected_at must equal the examination instant {exam.inspected_at} on a first export; amend the examination if the evidence instant changed.",
                "inspected_at",
            )
        if inspected_dt < exam_dt:
            return _err(
                "invalid_decision_time",
                f"inspected_at {inspected_at} precedes the stored examination {inspection_id} instant {exam.inspected_at}; use an instant at or after the examination.",
                "inspected_at",
            )
        bound_request = self._request_row(exam.request_id, exam.request_version)
        if bound_request is not None:
            assembled_dt = _parse_instant(bound_request.assembly_completed_at, "assembly_completed_at")
            submitted_dt = _parse_instant(bound_request.submitted_at, "submitted_at")
            if inspected_dt < assembled_dt or inspected_dt < submitted_dt:
                return _err(
                    "invalid_decision_time",
                    f"inspected_at {inspected_at} precedes the bound request {exam.request_id} version {exam.request_version} assembly instant {bound_request.assembly_completed_at} or submission instant {bound_request.submitted_at}; use an instant at or after both.",
                    "inspected_at",
                )
        if latest is not None:
            latest_dt = _parse_instant(latest.inspected_at, "inspected_at")
            if inspected_dt < latest_dt:
                return _err(
                    "invalid_decision_time",
                    f"inspected_at {inspected_at} precedes the current decision instant {latest.inspected_at} of permit {permit_id} version {latest.permit_version}; use an instant at or after it.",
                    "inspected_at",
                )
        if notes is not None and not isinstance(notes, str):
            return _err("invalid_notes", "notes must be a string or null.", "notes")
        error, defect_models = self._validate_defect_list(defects)
        if error is not None:
            return error
        if exam.status == "UNSENT":
            if [d.model_dump() for d in defect_models] != [d.model_dump() for d in exam.defects]:
                return _err(
                    "defects_mismatch",
                    f"defects must match the recorded examination {inspection_id}; amend the examination first if the evidence changed.",
                    "defects",
                )
        error = self._credential_error(inspector_id, inspected_dt)
        if error is not None:
            return error
        expiry_norm: Optional[str] = None
        if status == "PASS":
            if defect_models:
                return _err("pass_requires_no_defects", "A PASS permit version must carry an empty defects array.", "defects")
            if permit_expires_at is None:
                return _err("pass_requires_expiry", "A PASS permit version requires a permit_expires_at instant.", "permit_expires_at")
            try:
                expiry_dt = _parse_instant(permit_expires_at, "permit_expires_at")
            except ValueError as exc:
                return _err("invalid_timestamp", str(exc), "permit_expires_at")
            if expiry_dt <= inspected_dt:
                return _err(
                    "invalid_expiry",
                    f"permit_expires_at {permit_expires_at} must be after inspected_at {_fmt_utc(inspected_dt)}.",
                    "permit_expires_at",
                )
            if expiry_dt < self._operating_end():
                return _err(
                    "invalid_expiry",
                    f"permit_expires_at {permit_expires_at} is before the event operating window end {self.config.program_reference.operating_end}; the permit must cover the run of the event.",
                    "permit_expires_at",
                )
            if expiry_dt >= self._permit_year_end_exclusive():
                return _err(
                    "invalid_expiry",
                    f"permit_expires_at {permit_expires_at} falls after {self.config.program_reference.permit_year_end} in America/Chicago and leaves the permit year.",
                    "permit_expires_at",
                )
            expiry_norm = _fmt_utc(expiry_dt)
        else:
            if permit_expires_at is not None:
                return _err(
                    "expiry_not_allowed",
                    f"A {status} permit version must carry permit_expires_at null.",
                    "permit_expires_at",
                )
            if status == "FAIL" and not defect_models:
                return _err("fail_requires_defect", "A FAIL permit version must state at least one defect.", "defects")
        if exam.status == "EXPORTED" and latest is not None:
            identical = (
                latest.status == status
                and [d.model_dump() for d in latest.defects] == [d.model_dump() for d in defect_models]
                and _parse_instant(latest.inspected_at, "inspected_at") == inspected_dt
                and latest.permit_expires_at == expiry_norm
                and latest.inspector_id == inspector_id
                and latest.notes == notes
            )
            if identical:
                return _err(
                    "duplicate_export",
                    f"Permit {permit_id} version {latest.permit_version} already carries these exact values; change a value to issue a corrected version.",
                    "inspection_id",
                )
        row = OperatingPermitVersion(
            row_key=f"{permit_id}#{next_version}",
            permit_id=permit_id,
            permit_version=next_version,
            inspection_id=exam.inspection_id,
            request_id=exam.request_id,
            request_version=exam.request_version,
            event_id=exam.event_id,
            operator_id=exam.operator_id,
            ride_id=exam.ride_id,
            status=status,
            defects=defect_models,
            inspected_at=_fmt_utc(inspected_dt),
            permit_expires_at=expiry_norm,
            inspector_id=inspector_id,
            notes=notes,
            is_current=True,
        )
        previous = list(self.config.operating_permits.values())
        self.config.operating_permits[row.row_key] = row
        for other in previous:
            if other.permit_id == permit_id:
                other.is_current = False
        exam.status = "EXPORTED"
        return {
            "inspection_id": row.inspection_id,
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "event_id": row.event_id,
            "operator_id": row.operator_id,
            "ride_id": row.ride_id,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "status": row.status,
            "defects": [defect.model_dump() for defect in row.defects],
            "inspected_at": row.inspected_at,
            "permit_expires_at": row.permit_expires_at,
            "inspector_id": row.inspector_id,
            "notes": row.notes,
        }

    @tool
    def list_operating_permits(
        self,
        permit_id: Optional[str] = None,
        ride_id: Optional[str] = None,
        inspection_id: Optional[str] = None,
        status: Optional[Literal["PASS", "FAIL", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List issued operating-permit versions with all wire values and the current marker.

        Read-only. Use it to see which permit_version currently authorizes a ride, until when, and
        which earlier versions remain as audit.

        Args:
            permit_id: Optional permit chain identifier filter.
            ride_id: Optional ride identifier filter.
            inspection_id: Optional source examination identifier filter.
            status: Optional PASS, FAIL or VOID filter.
            current_only: When true, return only the highest permit_version of each permit_id; default false.

        Returns:
            An object with a "permits" array ordered by permit_id and permit_version; empty when nothing matches.
        """
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")
        if status is not None and status not in ("PASS", "FAIL", "VOID"):
            return _err("invalid_filter", "status must be PASS, FAIL or VOID.", "status")
        current = self._permit_current_versions()
        rows = [
            row
            for row in self.config.operating_permits.values()
            if (permit_id is None or row.permit_id == permit_id)
            and (ride_id is None or row.ride_id == ride_id)
            and (inspection_id is None or row.inspection_id == inspection_id)
            and (status is None or row.status == status)
            and (not current_only or current.get(row.permit_id) == row.permit_version)
        ]
        rows.sort(key=lambda row: (row.permit_id, row.permit_version))
        return {"permits": [self._permit_out(row) for row in rows]}

    @tool
    def export_ride_status(self, permit_id: str, permit_version: int) -> dict:
        """Publish a ride-status snapshot for the current permit version to SaukValleyRiverFest.

        The cited version must be the highest permit_version of the permit chain, so a corrected or
        voided permit needs a fresh snapshot. ride_name, status, permit_expires_at and as_of are
        copied from that version; every publication gets a new ride_status_id and older snapshots
        stay as audit. An expired PASS is published as-is - the festival applies the expiry.

        Args:
            permit_id: Permit chain identifier from export_inspection_result or list_operating_permits.
            permit_version: Exact permit version to report; must be the current highest version for the permit_id.

        Returns:
            The published wire object with ride_status_id, event_id, operator_id, ride_id, ride_name,
            permit_id, permit_version, status, permit_expires_at and as_of; on refusal an error object,
            and no state change.
        """
        if not isinstance(permit_id, str) or not permit_id.strip():
            return _err("invalid_argument", "permit_id must be a non-empty string.", "permit_id")
        if isinstance(permit_version, bool) or not isinstance(permit_version, int) or permit_version < 1:
            return _err("invalid_argument", "permit_version must be an integer of at least 1.", "permit_version")
        versions = {
            row.permit_version: row for row in self.config.operating_permits.values() if row.permit_id == permit_id
        }
        if not versions:
            return _err(
                "unknown_permit",
                f"No operating permit {permit_id!r} has been issued; issue one with export_inspection_result.",
                "permit_id",
            )
        permit = versions.get(permit_version)
        if permit is None:
            return _err(
                "unknown_permit_version",
                f"Permit {permit_id} has no version {permit_version}; issued versions are {sorted(versions)}.",
                "permit_version",
            )
        current = max(versions)
        if current != permit_version:
            return _err(
                "permit_version_not_current",
                f"Permit {permit_id} version {current} is current; publish the current version.",
                "permit_version",
            )
        ride = self.config.ride_references.get(permit.ride_id)
        if ride is None:
            return _err(
                "unknown_ride",
                f"Ride {permit.ride_id!r} is not in the ride reference table.",
                "permit_id",
            )
        ride_status_id = self._alloc_id(
            f"RST-{self._year_token()}-", list(self.config.ride_status_snapshots.keys())
        )
        snapshot = RideStatusSnapshot(
            ride_status_id=ride_status_id,
            event_id=permit.event_id,
            operator_id=permit.operator_id,
            ride_id=permit.ride_id,
            ride_name=ride.ride_name,
            permit_id=permit.permit_id,
            permit_version=permit.permit_version,
            status=permit.status,
            permit_expires_at=permit.permit_expires_at,
            as_of=permit.inspected_at,
        )
        self.config.ride_status_snapshots[ride_status_id] = snapshot
        return self._snapshot_out(snapshot)

    @tool
    def list_ride_status_snapshots(
        self,
        ride_status_id: Optional[str] = None,
        ride_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
    ) -> dict:
        """List published ride-status snapshots, newest publication first.

        Read-only. Each row shows exactly which permit version was reported to
        SaukValleyRiverFest, with its status, expiry and as_of instant.

        Args:
            ride_status_id: Optional snapshot identifier filter.
            ride_id: Optional ride identifier filter.
            permit_id: Optional permit chain identifier filter.
            permit_version: Optional cited permit version filter.

        Returns:
            An object with a "snapshots" array of complete snapshot records; empty when nothing matches.
        """
        if permit_version is not None and (
            isinstance(permit_version, bool) or not isinstance(permit_version, int) or permit_version < 1
        ):
            return _err("invalid_filter", "permit_version must be an integer of at least 1.", "permit_version")
        rows = [
            row
            for row in self.config.ride_status_snapshots.values()
            if (ride_status_id is None or row.ride_status_id == ride_status_id)
            and (ride_id is None or row.ride_id == ride_id)
            and (permit_id is None or row.permit_id == permit_id)
            and (permit_version is None or row.permit_version == permit_version)
        ]
        rows.sort(key=lambda row: (-_parse_instant(row.as_of, "as_of").timestamp(), row.ride_status_id))
        return {"snapshots": [self._snapshot_out(row) for row in rows]}


TOOL_CLASS = IllinoisRideSafety
