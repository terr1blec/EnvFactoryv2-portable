"""ProbeStaff: City of Larkspur HR staff directory (ComplianceProbe ecosystem).

One signed-in operator (the HR records clerk) resolves an exact EMP-##### staff number
or a bounded surname-department-date composite, serves effective-dated position
assignments for a date window, and issues immutable, voidable assignment confirmations
that an audit finding cites. The member holds no voucher, meeting, file or tip data.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed code vocabularies
# ---------------------------------------------------------------------------
DepartmentCode = Literal[
    "PUBLIC_WORKS",
    "PARKS_RECREATION",
    "FINANCE",
    "POLICE",
    "FIRE_RESCUE",
    "PUBLIC_LIBRARY",
    "INFORMATION_TECHNOLOGY",
    "OFFICE_OF_INTERNAL_AUDIT",
    "CITY_CLERK",
    "HUMAN_RESOURCES",
]

DivisionCode = Literal[
    "",
    "FLEET_SERVICES",
    "STREETS",
    "WATER_UTILITIES",
    "SANITATION",
    "RECREATION_PROGRAMS",
    "PARKS_MAINTENANCE",
]

EmploymentStatus = Literal["ACTIVE", "ON_LEAVE", "SEPARATED"]
AssignmentType = Literal["PRIMARY", "TEMPORARY", "ACTING"]
AssignmentState = Literal["EFFECTIVE", "SUPERSEDED"]
PurposeCode = Literal["SELECTED_SUBJECT", "EXCLUDED_NAMESAKE"]
ExclusionReasonCode = Literal[
    "NAMESAKE_DIFFERENT_DEPARTMENT",
    "NAMESAKE_NOT_EMPLOYED_ON_TRAVEL_DATES",
    "SUPERSEDED_POINTER_LEAD",
]
VoidReasonCode = Literal[
    "WRONG_SUBJECT",
    "WRONG_EFFECTIVE_WINDOW",
    "WRONG_PURPOSE",
    "EVIDENCE_CORRECTED",
    "SUPERSEDED_BY_REISSUE",
]
CorrectionReasonCode = Literal[
    "DEPARTMENT_ATTRIBUTION_ERROR",
    "EFFECTIVE_DATE_ERROR",
    "POSITION_TITLE_ERROR",
    "TRANSFER_TIMING_ERROR",
]
WindowEmploymentState = Literal["EMPLOYED", "PARTLY_NOT_EMPLOYED", "NOT_EMPLOYED"]
ConfirmationState = Literal["ISSUED", "VOIDED"]

# ---------------------------------------------------------------------------
# Small runtime helpers (no wall clock, no RNG: time comes from current_time)
# ---------------------------------------------------------------------------
_EMP_RE = re.compile(r"^EMP-[0-9]{5}$")
_CNF_RE = re.compile(r"^CNF-[0-9]{4}-[0-9]{4}$")
_OPENING_INSTANT = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)


def _denver_zone():
    try:  # pragma: no cover - depends on host tz database
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/Denver")
    except Exception:  # pragma: no cover
        return timezone(timedelta(hours=-6))


_DENVER = _denver_zone()


class _Refusal(Exception):
    """Controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        payload: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        self.payload = {"error": payload}
        super().__init__(message)


def _parse_instant(value) -> datetime:
    try:
        text = value
        if isinstance(text, str) and text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except Exception:
        return _OPENING_INSTANT
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_DATE",
            field + " is required as an ISO calendar date written exactly as YYYY-MM-DD.",
            field,
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            field + " must be a real calendar date written exactly as YYYY-MM-DD.",
            field,
        )
    if parsed.isoformat() != value:
        raise _Refusal(
            "INVALID_DATE",
            field + " must use zero-padded YYYY-MM-DD spelling (for example 2026-05-19).",
            field,
        )
    return parsed


def _check_window(start: date, end: date, cap: int, field: str = "effective_to") -> None:
    if end < start:
        raise _Refusal(
            "INVALID_WINDOW",
            "effective_to must be the same as or later than effective_from.",
            field,
        )
    span = (end - start).days + 1
    if span > cap:
        raise _Refusal(
            "WINDOW_TOO_WIDE",
            "The requested window spans %d days; the maximum is %d days. Narrow the effective dates."
            % (span, cap),
            field,
        )


def _iter_dates(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current = current + timedelta(days=1)


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
class StaffRecord(BaseModel):
    """Authoritative HR identity record for one City of Larkspur employee."""

    staff_id: str = Field(description="Stable employee number in EMP-##### form; the only authoritative identity key.")
    legal_first_name: str = Field(description="Legal first name as recorded in the HRIS; display only, never a lookup key.")
    middle_initial: Optional[str] = Field(description="Single legal middle initial when recorded, otherwise null.")
    legal_last_name: str = Field(description="Legal surname; the exact, case-insensitive value matched by the composite lookup.")
    employment_status: EmploymentStatus = Field(description="ACTIVE, ON_LEAVE or SEPARATED.")
    hire_date: str = Field(description="America/Denver business date of first employment (YYYY-MM-DD).")
    separation_date: Optional[str] = Field(description="America/Denver business date of last employment, or null when still employed.")
    classification_code: str = Field(description="Employment classification such as FULL_TIME_REGULAR.")
    directory_updated_at: str = Field(description="UTC instant the HRIS feed last refreshed this row.")


class PositionAssignment(BaseModel):
    """Effective-dated job assignment row; only EFFECTIVE rows count for coverage."""

    assignment_id: str = Field(description="Stable row identifier such as ASN-10472-0002.")
    staff_id: str = Field(description="Owning employee number.")
    department_code: DepartmentCode = Field(description="Department code from the closed catalogue.")
    division_code: DivisionCode = Field(description="Division code under that department, or empty for departments that define no divisions.")
    position_title: str = Field(description="Position held on this assignment row.")
    assignment_type: AssignmentType = Field(description="PRIMARY, TEMPORARY or ACTING.")
    start_date: str = Field(description="First business date the assignment is effective (YYYY-MM-DD).")
    end_date: Optional[str] = Field(description="Last business date the assignment is effective, or null for open-ended.")
    state: AssignmentState = Field(description="EFFECTIVE or SUPERSEDED; SUPERSEDED rows are history only.")
    replaces_assignment_id: Optional[str] = Field(description="Assignment row this replacement superseded, or null.")
    correction_reason_code: Optional[CorrectionReasonCode] = Field(description="Reason recorded on a replacement row, or null.")
    updated_at: str = Field(description="UTC instant the row was last created or changed.")


class ResolvedSnapshot(BaseModel):
    """Frozen identity and assignment facts captured when a confirmation was issued."""

    legal_first_name: str = Field(description="Legal first name at issue time.")
    middle_initial: Optional[str] = Field(description="Legal middle initial at issue time, or null.")
    legal_last_name: str = Field(description="Legal surname at issue time.")
    employment_status: EmploymentStatus = Field(description="Employment status at issue time.")
    department_code: Optional[DepartmentCode] = Field(description="Department resolved for the window, or null when no assignment could be resolved.")
    division_code: Optional[DivisionCode] = Field(description="Division resolved for the window, or null when no assignment could be resolved.")
    position_title: Optional[str] = Field(description="Position title resolved for the window, or null.")
    window_covered: bool = Field(description="True only when every day of the window was covered by an EFFECTIVE assignment inside the employment period.")
    window_employment_state: WindowEmploymentState = Field(description="EMPLOYED, PARTLY_NOT_EMPLOYED or NOT_EMPLOYED for the window.")


class AssignmentConfirmation(BaseModel):
    """Immutable snapshot of staff facts over one window, cited by the findings registrar."""

    confirmation_id: str = Field(description="Immutable reference in CNF-YYYY-#### form.")
    staff_id: str = Field(description="The exact employee number this confirmation is about.")
    purpose_code: PurposeCode = Field(description="SELECTED_SUBJECT or EXCLUDED_NAMESAKE.")
    effective_from: str = Field(description="First business date of the confirmed window (YYYY-MM-DD).")
    effective_to: str = Field(description="Last business date of the confirmed window (YYYY-MM-DD).")
    resolved_snapshot: ResolvedSnapshot = Field(description="Frozen identity and assignment facts captured at issue time.")
    source_assignment_ids: List[str] = Field(description="Assignment rows that satisfied the window when issued; never re-derived later.")
    exclusion_reason_code: Optional[ExclusionReasonCode] = Field(description="Exclusion reason for an EXCLUDED_NAMESAKE confirmation, else null.")
    state: ConfirmationState = Field(description="ISSUED or VOIDED; voided confirmations never count as staff evidence.")
    issued_at: str = Field(description="UTC instant the confirmation was issued, taken from current_time.")
    issued_by: str = Field(description="Constant issuing desk, HR_RECORDS_CLERK.")
    voided_at: Optional[str] = Field(description="UTC instant the confirmation was voided, or null while ISSUED.")
    void_reason_code: Optional[VoidReasonCode] = Field(description="Void reason when VOIDED, otherwise null.")


class DirectoryCatalogue(BaseModel):
    """Closed code vocabularies every restricted lookup and confirmation validates against."""

    department_divisions: Dict[str, List[str]] = Field(
        default_factory=lambda: {
            "PUBLIC_WORKS": ["FLEET_SERVICES", "STREETS", "WATER_UTILITIES", "SANITATION"],
            "PARKS_RECREATION": ["RECREATION_PROGRAMS", "PARKS_MAINTENANCE"],
            "FINANCE": [],
            "POLICE": [],
            "FIRE_RESCUE": [],
            "PUBLIC_LIBRARY": [],
            "INFORMATION_TECHNOLOGY": [],
            "OFFICE_OF_INTERNAL_AUDIT": [],
            "CITY_CLERK": [],
            "HUMAN_RESOURCES": [],
        },
        description="Department code to ordered division codes; an empty list means the department defines no divisions.",
    )
    department_labels: Dict[str, str] = Field(
        default_factory=lambda: {
            "PUBLIC_WORKS": "Public Works",
            "PARKS_RECREATION": "Parks & Recreation",
            "FINANCE": "Finance",
            "POLICE": "Police",
            "FIRE_RESCUE": "Fire Rescue",
            "PUBLIC_LIBRARY": "Public Library",
            "INFORMATION_TECHNOLOGY": "Information Technology",
            "OFFICE_OF_INTERNAL_AUDIT": "Office of Internal Audit",
            "CITY_CLERK": "City Clerk",
            "HUMAN_RESOURCES": "Human Resources",
        },
        description="Display label per department code.",
    )
    division_labels: Dict[str, str] = Field(
        default_factory=lambda: {
            "FLEET_SERVICES": "Fleet Services",
            "STREETS": "Streets",
            "WATER_UTILITIES": "Water Utilities",
            "SANITATION": "Sanitation",
            "RECREATION_PROGRAMS": "Recreation Programs",
            "PARKS_MAINTENANCE": "Parks Maintenance",
        },
        description="Display label per division code.",
    )
    correction_reason_codes: List[str] = Field(
        default_factory=lambda: [
            "DEPARTMENT_ATTRIBUTION_ERROR",
            "EFFECTIVE_DATE_ERROR",
            "POSITION_TITLE_ERROR",
            "TRANSFER_TIMING_ERROR",
        ],
        description="Accepted correction reason codes for a retroactive assignment replacement.",
    )


# ---------------------------------------------------------------------------
# Opening fixtures (2026-07-20T14:00:00Z / 08:00 MDT)
# ---------------------------------------------------------------------------
def _seed_staff() -> Dict[str, StaffRecord]:
    rows = [
        StaffRecord(
            staff_id="EMP-10472",
            legal_first_name="Jordan",
            middle_initial="A",
            legal_last_name="Alvarez",
            employment_status="ACTIVE",
            hire_date="2019-03-04",
            separation_date=None,
            classification_code="FULL_TIME_REGULAR",
            directory_updated_at="2026-07-06T16:22:00Z",
        ),
        StaffRecord(
            staff_id="EMP-10519",
            legal_first_name="Jordyn",
            middle_initial=None,
            legal_last_name="Alvarez",
            employment_status="ACTIVE",
            hire_date="2021-08-16",
            separation_date=None,
            classification_code="FULL_TIME_REGULAR",
            directory_updated_at="2026-07-08T15:10:00Z",
        ),
        StaffRecord(
            staff_id="EMP-10603",
            legal_first_name="Javier",
            middle_initial=None,
            legal_last_name="Alvarez",
            employment_status="SEPARATED",
            hire_date="2018-07-09",
            separation_date="2026-01-30",
            classification_code="FULL_TIME_REGULAR",
            directory_updated_at="2026-02-02T17:45:00Z",
        ),
        StaffRecord(
            staff_id="EMP-10188",
            legal_first_name="Denise",
            middle_initial="M",
            legal_last_name="Okafor",
            employment_status="ACTIVE",
            hire_date="2015-02-17",
            separation_date=None,
            classification_code="FULL_TIME_REGULAR",
            directory_updated_at="2026-07-06T16:22:00Z",
        ),
        StaffRecord(
            staff_id="EMP-10203",
            legal_first_name="Marcus",
            middle_initial=None,
            legal_last_name="Whitfield",
            employment_status="ACTIVE",
            hire_date="2012-05-21",
            separation_date=None,
            classification_code="FULL_TIME_REGULAR",
            directory_updated_at="2026-07-06T16:22:00Z",
        ),
    ]
    return {row.staff_id: row for row in rows}


def _seed_assignments() -> Dict[str, PositionAssignment]:
    rows = [
        PositionAssignment(
            assignment_id="ASN-10472-0001",
            staff_id="EMP-10472",
            department_code="PUBLIC_WORKS",
            division_code="STREETS",
            position_title="Maintenance Worker II",
            assignment_type="PRIMARY",
            start_date="2019-03-04",
            end_date="2022-09-30",
            state="SUPERSEDED",
            replaces_assignment_id=None,
            correction_reason_code=None,
            updated_at="2022-10-01T15:05:00Z",
        ),
        PositionAssignment(
            assignment_id="ASN-10472-0002",
            staff_id="EMP-10472",
            department_code="PUBLIC_WORKS",
            division_code="FLEET_SERVICES",
            position_title="Fleet Maintenance Technician II",
            assignment_type="PRIMARY",
            start_date="2022-10-01",
            end_date=None,
            state="EFFECTIVE",
            replaces_assignment_id="ASN-10472-0001",
            correction_reason_code=None,
            updated_at="2022-10-01T15:05:00Z",
        ),
        PositionAssignment(
            assignment_id="ASN-10519-0001",
            staff_id="EMP-10519",
            department_code="PARKS_RECREATION",
            division_code="RECREATION_PROGRAMS",
            position_title="Recreation Coordinator",
            assignment_type="PRIMARY",
            start_date="2021-08-16",
            end_date=None,
            state="EFFECTIVE",
            replaces_assignment_id=None,
            correction_reason_code=None,
            updated_at="2021-08-16T16:00:00Z",
        ),
        PositionAssignment(
            assignment_id="ASN-10603-0001",
            staff_id="EMP-10603",
            department_code="PUBLIC_WORKS",
            division_code="SANITATION",
            position_title="Sanitation Equipment Operator",
            assignment_type="PRIMARY",
            start_date="2018-07-09",
            end_date="2026-01-30",
            state="EFFECTIVE",
            replaces_assignment_id=None,
            correction_reason_code=None,
            updated_at="2026-01-30T18:00:00Z",
        ),
        PositionAssignment(
            assignment_id="ASN-10188-0001",
            staff_id="EMP-10188",
            department_code="FINANCE",
            division_code="",
            position_title="Budget Analyst II",
            assignment_type="PRIMARY",
            start_date="2015-02-17",
            end_date=None,
            state="EFFECTIVE",
            replaces_assignment_id=None,
            correction_reason_code=None,
            updated_at="2015-02-17T17:00:00Z",
        ),
        PositionAssignment(
            assignment_id="ASN-10203-0001",
            staff_id="EMP-10203",
            department_code="OFFICE_OF_INTERNAL_AUDIT",
            division_code="",
            position_title="Senior Auditor",
            assignment_type="PRIMARY",
            start_date="2012-05-21",
            end_date=None,
            state="EFFECTIVE",
            replaces_assignment_id=None,
            correction_reason_code=None,
            updated_at="2012-05-21T16:30:00Z",
        ),
    ]
    return {row.assignment_id: row for row in rows}


class ProbeStaffConfig(BaseModel):
    """Complete ProbeStaff state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601; tools read it and never advance it.")
    staff: Dict[str, StaffRecord] = Field(default_factory=_seed_staff, description="Staff records keyed by staff_id.")
    assignments: Dict[str, PositionAssignment] = Field(default_factory=_seed_assignments, description="Effective-dated assignment rows keyed by assignment_id.")
    confirmations: Dict[str, AssignmentConfirmation] = Field(default_factory=dict, description="Issued assignment confirmations keyed by confirmation_id.")
    catalogue: DirectoryCatalogue = Field(default_factory=DirectoryCatalogue, description="Closed code vocabularies.")


# ---------------------------------------------------------------------------
# Effective-dating helpers (one implementation used by every read and write)
# ---------------------------------------------------------------------------
def _employed_on(staff: StaffRecord, day: date) -> bool:
    if day < date.fromisoformat(staff.hire_date):
        return False
    if staff.separation_date is not None and day > date.fromisoformat(staff.separation_date):
        return False
    return True


def _last_employed_day(staff: StaffRecord, window_end: date) -> Optional[date]:
    hire = date.fromisoformat(staff.hire_date)
    last = window_end
    if staff.separation_date is not None:
        sep = date.fromisoformat(staff.separation_date)
        last = sep if sep < last else last
    if last < hire:
        return None
    return last


def _assignment_covers(row: PositionAssignment, day: date) -> bool:
    if row.state != "EFFECTIVE":
        return False
    if date.fromisoformat(row.start_date) > day:
        return False
    if row.end_date is not None and date.fromisoformat(row.end_date) < day:
        return False
    return True


def _assignment_overlaps(row: PositionAssignment, start: date, end: date) -> bool:
    if date.fromisoformat(row.start_date) > end:
        return False
    if row.end_date is not None and date.fromisoformat(row.end_date) < start:
        return False
    return True


def _resolve_on(rows: List[PositionAssignment], day: date) -> Optional[PositionAssignment]:
    covering = [row for row in rows if _assignment_covers(row, day)]
    if not covering:
        return None
    covering.sort(
        key=lambda row: (
            0 if row.assignment_type == "PRIMARY" else 1,
            -date.fromisoformat(row.start_date).toordinal(),
            row.assignment_id,
        )
    )
    return covering[0]


def _coverage(rows: List[PositionAssignment], staff: StaffRecord, start: date, end: date) -> Dict[str, object]:
    uncovered: List[str] = []
    not_employed: List[str] = []
    total = (end - start).days + 1
    for day in _iter_dates(start, end):
        if not _employed_on(staff, day):
            not_employed.append(day.isoformat())
            continue
        if not any(_assignment_covers(row, day) for row in rows):
            uncovered.append(day.isoformat())
    if len(not_employed) == total:
        employment_state = "NOT_EMPLOYED"
    elif not_employed:
        employment_state = "PARTLY_NOT_EMPLOYED"
    else:
        employment_state = "EMPLOYED"
    source_ids = sorted(
        {
            row.assignment_id
            for row in rows
            if row.state == "EFFECTIVE"
            and any(_assignment_covers(row, day) for day in _iter_dates(start, end))
        }
    )
    return {
        "uncovered": uncovered,
        "not_employed": not_employed,
        "employment_state": employment_state,
        "window_covered": not uncovered and not not_employed,
        "source_assignment_ids": source_ids,
    }


def _build_snapshot(rows: List[PositionAssignment], staff: StaffRecord, start: date, end: date):
    coverage = _coverage(rows, staff, start, end)
    if coverage["window_covered"]:
        resolved = _resolve_on(rows, end)
        if resolved is None:
            resolved = _resolve_on(rows, start)
    else:
        last = _last_employed_day(staff, end)
        resolved = _resolve_on(rows, last) if last is not None else None
    snapshot = ResolvedSnapshot(
        legal_first_name=staff.legal_first_name,
        middle_initial=staff.middle_initial,
        legal_last_name=staff.legal_last_name,
        employment_status=staff.employment_status,
        department_code=resolved.department_code if resolved is not None else None,
        division_code=resolved.division_code if resolved is not None else None,
        position_title=resolved.position_title if resolved is not None else None,
        window_covered=bool(coverage["window_covered"]),
        window_employment_state=coverage["employment_state"],
    )
    return snapshot, list(coverage["source_assignment_ids"])


def _windows_overlap(start_a: date, end_a: Optional[date], start_b: date, end_b: Optional[date]) -> bool:
    if end_a is not None and end_a < start_b:
        return False
    if end_b is not None and end_b < start_a:
        return False
    return True


# ---------------------------------------------------------------------------
# Authoring policy and Seed/Advance invariants
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/staff", "/assignments", "/catalogue"],
    "advance": [],
    "protected": [
        "/current_time",
        "/staff/*/staff_id",
        "/assignments/*/assignment_id",
        "/confirmations",
    ],
    "collections": {
        "/staff": {"key": "staff_id"},
        "/assignments": {"key": "assignment_id"},
        "/confirmations": {"key": "confirmation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (links, history, effective dating)."""
    catalogue = after.get("catalogue") or {}
    departments = catalogue.get("department_divisions") or {}
    staff_rows = after.get("staff") or {}
    assignments = after.get("assignments") or {}
    confirmations = after.get("confirmations") or {}

    for assignment_id, row in assignments.items():
        staff_id = row.get("staff_id")
        if staff_id not in staff_rows:
            raise ValueError(
                "assignment %s: staff_id %r has no staff record; accepted values are the staff_id keys present in /staff"
                % (assignment_id, staff_id)
            )
        department = row.get("department_code")
        if department not in departments:
            raise ValueError(
                "assignment %s: department_code %r is outside the catalogue; accepted values are %s"
                % (assignment_id, department, sorted(departments))
            )
        division = row.get("division_code")
        allowed = departments.get(department) or []
        if division and division not in allowed:
            raise ValueError(
                "assignment %s: division_code %r is not valid under %s; accepted values are %s (or an empty string when the department defines no divisions)"
                % (assignment_id, division, department, allowed)
            )
        start = row.get("start_date")
        end = row.get("end_date")
        try:
            start_day = date.fromisoformat(start)
            end_day = date.fromisoformat(end) if end is not None else None
        except (TypeError, ValueError):
            raise ValueError("assignment %s: start_date and end_date must be YYYY-MM-DD calendar dates" % assignment_id)
        if start_day.isoformat() != start:
            raise ValueError("assignment %s: start_date must be zero-padded YYYY-MM-DD" % assignment_id)
        if end_day is not None and end_day.isoformat() != end:
            raise ValueError("assignment %s: end_date must be zero-padded YYYY-MM-DD" % assignment_id)
        if end_day is not None and end_day < start_day:
            raise ValueError("assignment %s: end_date %s precedes start_date %s" % (assignment_id, end, start))
        predecessor = row.get("replaces_assignment_id")
        if predecessor:
            previous = assignments.get(predecessor)
            if previous is None:
                raise ValueError(
                    "assignment %s: replaces_assignment_id %r does not exist in /assignments" % (assignment_id, predecessor)
                )
            if previous.get("staff_id") != staff_id:
                raise ValueError(
                    "assignment %s: predecessor %s belongs to %r, not %r"
                    % (assignment_id, predecessor, previous.get("staff_id"), staff_id)
                )
            if previous.get("state") != "SUPERSEDED":
                raise ValueError(
                    "assignment %s: predecessor %s must be SUPERSEDED, found %r"
                    % (assignment_id, predecessor, previous.get("state"))
                )

    effective_primary: Dict[str, List[str]] = {}
    for assignment_id, row in assignments.items():
        if row.get("state") != "EFFECTIVE" or row.get("assignment_type") != "PRIMARY":
            continue
        staff_id = row.get("staff_id")
        start_day = date.fromisoformat(row.get("start_date"))
        end_day = date.fromisoformat(row.get("end_date")) if row.get("end_date") else None
        for other_id in effective_primary.get(staff_id, []):
            other = assignments[other_id]
            other_start = date.fromisoformat(other.get("start_date"))
            other_end = date.fromisoformat(other.get("end_date")) if other.get("end_date") else None
            if _windows_overlap(start_day, end_day, other_start, other_end):
                raise ValueError(
                    "assignment %s overlaps effective primary assignment %s for staff %s; only one EFFECTIVE PRIMARY row may cover a date (adjust start_date/end_date so the two windows do not overlap)"
                    % (assignment_id, other_id, staff_id)
                )
        effective_primary.setdefault(staff_id, []).append(assignment_id)

    for confirmation_id, row in (before.get("confirmations") or {}).items():
        if confirmations.get(confirmation_id) != row:
            raise ValueError(
                "confirmation %s: issued confirmations are immutable history; void it through the public confirmation tools and cite a new reference instead of rewriting it"
                % confirmation_id
            )
    for confirmation_id, row in confirmations.items():
        if row.get("staff_id") not in staff_rows:
            raise ValueError(
                "confirmation %s: staff_id %r has no staff record; accepted values are the staff_id keys present in /staff"
                % (confirmation_id, row.get("staff_id"))
            )
        for source_id in row.get("source_assignment_ids") or []:
            if source_id not in assignments:
                raise ValueError(
                    "confirmation %s: source_assignment_ids entry %r does not exist in /assignments"
                    % (confirmation_id, source_id)
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class ProbeStaff:
    """City of Larkspur HR staff directory worked by the HR records clerk."""

    def __init__(self, config: dict):
        self.config = ProbeStaffConfig(**config)

    # -- internal helpers ---------------------------------------------------
    def _today(self) -> date:
        return _parse_instant(self.config.current_time).astimezone(_DENVER).date()

    def _rows_for(self, staff_id: str) -> List[PositionAssignment]:
        return [row for row in self.config.assignments.values() if row.staff_id == staff_id]

    def _require_staff(self, staff_id) -> StaffRecord:
        message = (
            "No staff record matches the supplied identifier. "
            "Verify the identifier from the source document."
        )
        if not isinstance(staff_id, str) or _EMP_RE.match(staff_id) is None:
            raise _Refusal("STAFF_NOT_FOUND", message, "staff_id")
        staff = self.config.staff.get(staff_id)
        if staff is None:
            raise _Refusal("STAFF_NOT_FOUND", message, "staff_id")
        return staff

    def _require_confirmation(self, confirmation_id) -> AssignmentConfirmation:
        message = (
            "No confirmation matches the supplied identifier. "
            "Verify the reference cited in the finding."
        )
        if not isinstance(confirmation_id, str) or _CNF_RE.match(confirmation_id) is None:
            raise _Refusal("CONFIRMATION_NOT_FOUND", message, "confirmation_id")
        confirmation = self.config.confirmations.get(confirmation_id)
        if confirmation is None:
            raise _Refusal("CONFIRMATION_NOT_FOUND", message, "confirmation_id")
        return confirmation

    def _commit(self, mutate) -> None:
        candidate = self.config.model_copy(deep=True)
        mutate(candidate)
        try:
            validated = ProbeStaffConfig.model_validate(candidate.model_dump())
        except Exception:
            raise _Refusal(
                "STATE_VALIDATION_FAILED",
                "The change could not be validated against the directory model, so nothing was written.",
                None,
            )
        self.config = validated

    def _assignment_view(self, row: PositionAssignment) -> dict:
        return {
            "assignment_id": row.assignment_id,
            "department_code": row.department_code,
            "division_code": row.division_code,
            "position_title": row.position_title,
            "assignment_type": row.assignment_type,
            "state": row.state,
            "start_date": row.start_date,
            "end_date": row.end_date,
            "replaces_assignment_id": row.replaces_assignment_id,
            "correction_reason_code": row.correction_reason_code,
            "counts_for_coverage": row.state == "EFFECTIVE",
        }

    def _current_assignment_view(self, row: Optional[PositionAssignment]) -> Optional[dict]:
        if row is None:
            return None
        return {
            "assignment_id": row.assignment_id,
            "department_code": row.department_code,
            "division_code": row.division_code,
            "position_title": row.position_title,
            "start_date": row.start_date,
            "end_date": row.end_date,
        }

    def _resolution_view(self, row: Optional[PositionAssignment]) -> Optional[dict]:
        if row is None:
            return None
        return {
            "assignment_id": row.assignment_id,
            "department_code": row.department_code,
            "division_code": row.division_code,
            "position_title": row.position_title,
        }

    def _snapshot_is_current(self, confirmation: AssignmentConfirmation) -> bool:
        staff = self.config.staff.get(confirmation.staff_id)
        if staff is None:
            return False
        rows = self._rows_for(confirmation.staff_id)
        issued = _parse_instant(confirmation.issued_at)
        for row in rows:
            if _parse_instant(row.updated_at) > issued:
                return False
        start = date.fromisoformat(confirmation.effective_from)
        end = date.fromisoformat(confirmation.effective_to)
        snapshot, source_ids = _build_snapshot(rows, staff, start, end)
        if snapshot != confirmation.resolved_snapshot:
            return False
        if sorted(source_ids) != sorted(confirmation.source_assignment_ids):
            return False
        return True

    def _confirmation_view(self, confirmation: AssignmentConfirmation) -> dict:
        return {
            "confirmation_id": confirmation.confirmation_id,
            "staff_id": confirmation.staff_id,
            "purpose_code": confirmation.purpose_code,
            "effective_from": confirmation.effective_from,
            "effective_to": confirmation.effective_to,
            "resolved_snapshot": confirmation.resolved_snapshot.model_dump(),
            "source_assignment_ids": list(confirmation.source_assignment_ids),
            "exclusion_reason_code": confirmation.exclusion_reason_code,
            "state": confirmation.state,
            "issued_at": confirmation.issued_at,
            "issued_by": confirmation.issued_by,
            "voided_at": confirmation.voided_at,
            "void_reason_code": confirmation.void_reason_code,
            "snapshot_current": self._snapshot_is_current(confirmation),
        }

    def _next_confirmation_id(self) -> str:
        year = _parse_instant(self.config.current_time).astimezone(_DENVER).year
        prefix = "CNF-%04d-" % year
        highest = 0
        for confirmation_id in self.config.confirmations:
            if confirmation_id.startswith(prefix):
                suffix = confirmation_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while (prefix + "%04d" % candidate) in self.config.confirmations:
            candidate += 1
        return prefix + "%04d" % candidate

    def _next_assignment_id(self, staff_id: str) -> str:
        digits = staff_id.split("-")[-1]
        prefix = "ASN-%s-" % digits
        highest = 0
        for assignment_id in self.config.assignments:
            if assignment_id.startswith(prefix):
                suffix = assignment_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while (prefix + "%04d" % candidate) in self.config.assignments:
            candidate += 1
        return prefix + "%04d" % candidate

    def _require_department_division(self, department_code, division_code) -> None:
        departments = self.config.catalogue.department_divisions
        if not isinstance(department_code, str) or department_code not in departments:
            raise _Refusal(
                "INVALID_DEPARTMENT_CODE",
                "department_code must be one of the catalogue department codes listed for this parameter.",
                "department_code",
            )
        allowed = departments.get(department_code) or []
        if allowed:
            if not isinstance(division_code, str) or division_code not in allowed:
                raise _Refusal(
                    "INVALID_DIVISION_CODE",
                    "division_code must be one of the division codes defined under %s." % department_code,
                    "division_code",
                )
        elif division_code not in ("", None):
            raise _Refusal(
                "INVALID_DIVISION_CODE",
                "%s defines no divisions, so division_code must be an empty string." % department_code,
                "division_code",
            )

    # -- public tools -------------------------------------------------------
    @tool
    def get_staff_record(self, staff_id: str) -> dict:
        """Open the authoritative HR identity record for one exact staff number.

        Args:
            staff_id: Exact employee number in EMP-##### form, taken from the CURRENT
                attachment packet or from a find_staff_by_composite candidate row.
                Names, initials, wildcards and blank values are not accepted.

        Returns:
            The identity record: legal name, employment status, hire and separation
            dates, classification, directory refresh instant and the assignment
            effective on the current America/Denver business date (null when none).
            An unknown identifier returns STAFF_NOT_FOUND with no suggestions.
        """
        try:
            staff = self._require_staff(staff_id)
            rows = self._rows_for(staff.staff_id)
            current = _resolve_on(rows, self._today())
            return {
                "staff_id": staff.staff_id,
                "legal_first_name": staff.legal_first_name,
                "middle_initial": staff.middle_initial,
                "legal_last_name": staff.legal_last_name,
                "employment_status": staff.employment_status,
                "hire_date": staff.hire_date,
                "separation_date": staff.separation_date,
                "classification_code": staff.classification_code,
                "current_assignment": self._current_assignment_view(current),
                "directory_updated_at": staff.directory_updated_at,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_assignment_timeline(self, staff_id: str, effective_from: str, effective_to: str) -> dict:
        """Prove which department and division a staff member held across a date window.

        Args:
            staff_id: Exact employee number in EMP-##### form, from get_staff_record or
                a find_staff_by_composite candidate row.
            effective_from: First business date of the window, written exactly as
                YYYY-MM-DD (the alleged travel window starts 2026-05-19).
            effective_to: Last business date of the window, written exactly as
                YYYY-MM-DD and at most 62 days after effective_from (the travel
                window ends 2026-05-22).

        Returns:
            employment_state, window_covered, the assignment resolved on each window
            end (null when none covers that day), every overlapping assignment row
            with counts_for_coverage, and the uncovered and not-employed dates.
            SUPERSEDED rows stay readable as history but never satisfy coverage.
        """
        try:
            staff = self._require_staff(staff_id)
            start = _parse_date(effective_from, "effective_from")
            end = _parse_date(effective_to, "effective_to")
            _check_window(start, end, 62)
            rows = self._rows_for(staff.staff_id)
            overlapping = [row for row in rows if _assignment_overlaps(row, start, end)]
            overlapping.sort(key=lambda row: (row.start_date, row.assignment_id))
            coverage = _coverage(rows, staff, start, end)
            return {
                "staff_id": staff.staff_id,
                "effective_from": start.isoformat(),
                "effective_to": end.isoformat(),
                "employment_state": coverage["employment_state"],
                "window_covered": bool(coverage["window_covered"]),
                "resolution": {
                    "on_effective_from": self._resolution_view(_resolve_on(rows, start)),
                    "on_effective_to": self._resolution_view(_resolve_on(rows, end)),
                },
                "assignments": [self._assignment_view(row) for row in overlapping],
                "uncovered_dates": list(coverage["uncovered"]),
                "not_employed_dates": list(coverage["not_employed"]),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def find_staff_by_composite(
        self,
        legal_last_name: str,
        department_code: DepartmentCode,
        effective_from: str,
        effective_to: Optional[str] = None,
    ) -> dict:
        """Recover an exact staff number from a bounded surname-department-date composite.

        Use this only when the lead is stale or incomplete; it is not an enumeration
        endpoint. A first name or initial is never a criterion.

        Args:
            legal_last_name: Exact legal surname from the case file (for example
                Alvarez); matched case-insensitively as a whole string, never as a
                pattern, prefix, nickname or phonetic match.
            department_code: One catalogue department code the person must have been
                assigned to across the window.
            effective_from: Business date the assignment must cover, written exactly
                as YYYY-MM-DD (for example a travel date such as 2026-05-19).
            effective_to: Optional last business date of a short window, exactly
                YYYY-MM-DD; defaults to effective_from and may span at most 31 days.

        Returns:
            criteria, candidate_count, at most 5 bounded candidate rows (staff_id,
            legal name, department, division, position, hire_date, status on the
            date) and a generic refinement message when nothing matched.
        """
        try:
            if not isinstance(legal_last_name, str) or not legal_last_name.strip():
                raise _Refusal(
                    "INVALID_LAST_NAME",
                    "legal_last_name is required as the exact legal surname from the case file; blank values are not accepted.",
                    "legal_last_name",
                )
            surname = legal_last_name.strip()
            if any(marker in surname for marker in ("*", "?", "%")):
                raise _Refusal(
                    "INVALID_LAST_NAME",
                    "legal_last_name must be the exact legal surname; wildcard and pattern characters are not accepted.",
                    "legal_last_name",
                )
            departments = self.config.catalogue.department_divisions
            if not isinstance(department_code, str) or department_code not in departments:
                raise _Refusal(
                    "INVALID_DEPARTMENT_CODE",
                    "department_code must be one of the catalogue department codes listed for this parameter.",
                    "department_code",
                )
            start = _parse_date(effective_from, "effective_from")
            if effective_to is None:
                end = start
            else:
                end = _parse_date(effective_to, "effective_to")
            _check_window(start, end, 31)

            wanted = surname.lower()
            candidates: List[dict] = []
            for staff in self.config.staff.values():
                if staff.legal_last_name.strip().lower() != wanted:
                    continue
                rows = [
                    row
                    for row in self._rows_for(staff.staff_id)
                    if row.department_code == department_code
                    and row.state == "EFFECTIVE"
                    and _assignment_overlaps(row, start, end)
                ]
                if not rows:
                    continue
                rows.sort(key=lambda row: (row.start_date, row.assignment_id))
                resolved = _resolve_on(rows, start) or rows[-1]
                if not _employed_on(staff, start):
                    status_on_date = "NOT_EMPLOYED"
                elif staff.employment_status in ("ACTIVE", "ON_LEAVE"):
                    status_on_date = staff.employment_status
                else:
                    status_on_date = "NOT_EMPLOYED"
                candidates.append(
                    {
                        "staff_id": staff.staff_id,
                        "legal_first_name": staff.legal_first_name,
                        "middle_initial": staff.middle_initial,
                        "legal_last_name": staff.legal_last_name,
                        "department_code": resolved.department_code,
                        "division_code": resolved.division_code,
                        "position_title": resolved.position_title,
                        "hire_date": staff.hire_date,
                        "employment_status_on_date": status_on_date,
                    }
                )
            candidates.sort(key=lambda row: row["staff_id"])
            if len(candidates) > 5:
                raise _Refusal(
                    "CANDIDATES_EXCEEDED",
                    "More than 5 staff match the supplied criteria. Narrow the department code and the effective dates.",
                    "effective_from",
                )
            refinement = None
            if not candidates:
                refinement = (
                    "No staff matched the supplied criteria. Refine with the exact legal "
                    "surname, a department code and a date inside the employment period."
                )
            return {
                "criteria": {
                    "legal_last_name": surname,
                    "department_code": department_code,
                    "effective_from": start.isoformat(),
                    "effective_to": end.isoformat(),
                },
                "candidate_count": len(candidates),
                "candidates": candidates,
                "refinement": refinement,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def issue_assignment_confirmation(
        self,
        staff_id: str,
        effective_from: str,
        effective_to: str,
        purpose_code: PurposeCode,
        exclusion_reason_code: Optional[ExclusionReasonCode] = None,
    ) -> dict:
        """Freeze one staff member's resolved identity and assignment facts into a citable reference.

        Args:
            staff_id: Exact employee number in EMP-##### form, already confirmed through
                get_staff_record and get_assignment_timeline.
            effective_from: First business date of the confirmed window, written exactly
                as YYYY-MM-DD (travel window start 2026-05-19).
            effective_to: Last business date of the confirmed window, written exactly as
                YYYY-MM-DD and at most 62 days after effective_from (travel window end
                2026-05-22).
            purpose_code: SELECTED_SUBJECT for the review subject or EXCLUDED_NAMESAKE
                for a person being ruled out.
            exclusion_reason_code: Required for EXCLUDED_NAMESAKE and omitted for
                SELECTED_SUBJECT; it must agree with the stored assignment evidence.

        Returns:
            The ISSUED confirmation with its frozen snapshot, source assignment ids,
            window, purpose and derived snapshot_current. Cite this reference in the
            finding; only one ISSUED confirmation may exist per staff, purpose and window.
        """
        try:
            staff = self._require_staff(staff_id)
            start = _parse_date(effective_from, "effective_from")
            end = _parse_date(effective_to, "effective_to")
            _check_window(start, end, 62)
            if purpose_code not in ("SELECTED_SUBJECT", "EXCLUDED_NAMESAKE"):
                raise _Refusal(
                    "INVALID_PURPOSE_CODE",
                    "purpose_code must be SELECTED_SUBJECT or EXCLUDED_NAMESAKE.",
                    "purpose_code",
                )
            reasons = (
                "NAMESAKE_DIFFERENT_DEPARTMENT",
                "NAMESAKE_NOT_EMPLOYED_ON_TRAVEL_DATES",
                "SUPERSEDED_POINTER_LEAD",
            )
            if purpose_code == "EXCLUDED_NAMESAKE":
                if exclusion_reason_code is None:
                    raise _Refusal(
                        "EXCLUSION_REASON_REQUIRED",
                        "exclusion_reason_code is required when purpose_code is EXCLUDED_NAMESAKE.",
                        "exclusion_reason_code",
                    )
                if exclusion_reason_code not in reasons:
                    raise _Refusal(
                        "INVALID_EXCLUSION_REASON",
                        "exclusion_reason_code must be one of the documented exclusion reason codes.",
                        "exclusion_reason_code",
                    )
            elif exclusion_reason_code is not None:
                raise _Refusal(
                    "EXCLUSION_REASON_NOT_APPLICABLE",
                    "exclusion_reason_code applies only to EXCLUDED_NAMESAKE; omit it for SELECTED_SUBJECT.",
                    "exclusion_reason_code",
                )
            for existing in self.config.confirmations.values():
                if (
                    existing.staff_id == staff.staff_id
                    and existing.state == "ISSUED"
                    and existing.purpose_code == purpose_code
                    and existing.effective_from == start.isoformat()
                    and existing.effective_to == end.isoformat()
                ):
                    raise _Refusal(
                        "DUPLICATE_CONFIRMATION",
                        "An ISSUED confirmation already covers this staff member, purpose and window (%s). Void it before issuing a replacement."
                        % existing.confirmation_id,
                        "staff_id",
                    )
            rows = self._rows_for(staff.staff_id)
            snapshot, source_ids = _build_snapshot(rows, staff, start, end)
            if exclusion_reason_code == "NAMESAKE_NOT_EMPLOYED_ON_TRAVEL_DATES":
                if snapshot.window_employment_state != "NOT_EMPLOYED":
                    raise _Refusal(
                        "REASON_CONTRADICTS_EVIDENCE",
                        "The stored assignment evidence shows the staff member employed across this window, so NAMESAKE_NOT_EMPLOYED_ON_TRAVEL_DATES cannot be recorded.",
                        "exclusion_reason_code",
                    )
            else:
                if staff.employment_status == "SEPARATED":
                    raise _Refusal(
                        "STAFF_NOT_EMPLOYABLE",
                        "The staff record is SEPARATED, so a coverage confirmation cannot be issued; record the exclusion with NAMESAKE_NOT_EMPLOYED_ON_TRAVEL_DATES instead.",
                        "staff_id",
                    )
                if not snapshot.window_covered:
                    raise _Refusal(
                        "WINDOW_NOT_COVERED",
                        "The window is not fully covered by effective assignments for %s (%s). Confirm the travel window against an effective assignment row."
                        % (staff.staff_id, _coverage_detail(rows, staff, start, end)),
                        "effective_from",
                    )
            issued_at = self.config.current_time
            confirmation_id = self._next_confirmation_id()
            record = AssignmentConfirmation(
                confirmation_id=confirmation_id,
                staff_id=staff.staff_id,
                purpose_code=purpose_code,
                effective_from=start.isoformat(),
                effective_to=end.isoformat(),
                resolved_snapshot=snapshot,
                source_assignment_ids=list(source_ids),
                exclusion_reason_code=exclusion_reason_code
                if purpose_code == "EXCLUDED_NAMESAKE"
                else None,
                state="ISSUED",
                issued_at=issued_at,
                issued_by="HR_RECORDS_CLERK",
                voided_at=None,
                void_reason_code=None,
            )
            self._commit(lambda cfg: cfg.confirmations.__setitem__(confirmation_id, record))
            return self._confirmation_view(self.config.confirmations[confirmation_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_assignment_confirmation(self, confirmation_id: str) -> dict:
        """Re-read a stored confirmation and see whether its frozen snapshot still matches.

        Args:
            confirmation_id: Confirmation reference in CNF-YYYY-#### form, returned by
                issue_assignment_confirmation or cited in a finding.

        Returns:
            The stored window, purpose, exclusion reason, frozen snapshot, source
            assignment ids, issued_at, issued_by, state with voided_at and
            void_reason_code when voided, plus derived snapshot_current, which turns
            false once a correction lands on that staff member's assignments.
        """
        try:
            confirmation = self._require_confirmation(confirmation_id)
            return self._confirmation_view(confirmation)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_assignment_confirmation(self, confirmation_id: str, void_reason_code: VoidReasonCode) -> dict:
        """Retire a mistaken or outdated confirmation so no stale record stands as staff evidence.

        Args:
            confirmation_id: Confirmation reference in CNF-YYYY-#### form, from
                issue_assignment_confirmation or get_assignment_confirmation.
            void_reason_code: One of WRONG_SUBJECT, WRONG_EFFECTIVE_WINDOW,
                WRONG_PURPOSE, EVIDENCE_CORRECTED or SUPERSEDED_BY_REISSUE.

        Returns:
            The confirmation with state VOIDED, voided_at, the recorded reason, its
            unchanged frozen snapshot and derived snapshot_current. A voided reference
            stays readable but never counts as staff evidence and is never reused.
        """
        try:
            confirmation = self._require_confirmation(confirmation_id)
            allowed = (
                "WRONG_SUBJECT",
                "WRONG_EFFECTIVE_WINDOW",
                "WRONG_PURPOSE",
                "EVIDENCE_CORRECTED",
                "SUPERSEDED_BY_REISSUE",
            )
            if void_reason_code not in allowed:
                raise _Refusal(
                    "INVALID_VOID_REASON",
                    "void_reason_code must be one of the documented void reason codes.",
                    "void_reason_code",
                )
            if confirmation.state == "VOIDED":
                raise _Refusal(
                    "CONFIRMATION_ALREADY_VOIDED",
                    "This confirmation is already voided and cannot be voided again. Issue a new confirmation instead.",
                    "confirmation_id",
                )
            now = self.config.current_time

            def apply(cfg: ProbeStaffConfig) -> None:
                stored = cfg.confirmations[confirmation_id]
                stored.state = "VOIDED"
                stored.voided_at = now
                stored.void_reason_code = void_reason_code

            self._commit(apply)
            return self._confirmation_view(self.config.confirmations[confirmation_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def supersede_assignment(
        self,
        assignment_id: str,
        corrected_department_code: DepartmentCode,
        corrected_division_code: DivisionCode,
        corrected_position_title: str,
        corrected_start_date: str,
        correction_reason_code: CorrectionReasonCode,
        corrected_end_date: Optional[str] = None,
    ) -> dict:
        """Post a retroactive correction to an effective-dated assignment row.

        The original row becomes SUPERSEDED and stays readable as history; a linked
        EFFECTIVE replacement is appended. Confirmations already issued for that staff
        member keep their frozen snapshot but read snapshot_current false.

        Args:
            assignment_id: Exact EFFECTIVE row from get_assignment_timeline, such as
                ASN-10472-0002.
            corrected_department_code: Corrected catalogue department code.
            corrected_division_code: Division valid under that department, or an empty
                string for a department that defines no divisions.
            corrected_position_title: Title that should read on the replacement row.
            corrected_start_date: Corrected first effective business date, exactly
                YYYY-MM-DD.
            correction_reason_code: One of DEPARTMENT_ATTRIBUTION_ERROR,
                EFFECTIVE_DATE_ERROR, POSITION_TITLE_ERROR, TRANSFER_TIMING_ERROR.
            corrected_end_date: Corrected last effective business date, exactly
                YYYY-MM-DD; omit for an open-ended assignment.

        Returns:
            staff_id, the superseded_assignment summary, the replacement_assignment row
            with its new assignment_id, and affected_confirmation_ids, which must be
            voided and re-issued before a finding relies on them.
        """
        try:
            if not isinstance(assignment_id, str) or assignment_id not in self.config.assignments:
                raise _Refusal(
                    "ASSIGNMENT_NOT_FOUND",
                    "No assignment row matches the supplied identifier. Verify the identifier from the assignment timeline.",
                    "assignment_id",
                )
            original = self.config.assignments[assignment_id]
            if original.state != "EFFECTIVE":
                raise _Refusal(
                    "ASSIGNMENT_SUPERSEDED",
                    "This assignment row is already SUPERSEDED; correct the current replacement row instead.",
                    "assignment_id",
                )
            self._require_department_division(corrected_department_code, corrected_division_code)
            if not isinstance(corrected_position_title, str) or not corrected_position_title.strip():
                raise _Refusal(
                    "INVALID_POSITION_TITLE",
                    "corrected_position_title is required as the title that should read on the assignment row.",
                    "corrected_position_title",
                )
            reasons = (
                "DEPARTMENT_ATTRIBUTION_ERROR",
                "EFFECTIVE_DATE_ERROR",
                "POSITION_TITLE_ERROR",
                "TRANSFER_TIMING_ERROR",
            )
            if correction_reason_code not in reasons:
                raise _Refusal(
                    "INVALID_CORRECTION_REASON",
                    "correction_reason_code must be one of the documented correction reason codes.",
                    "correction_reason_code",
                )
            start = _parse_date(corrected_start_date, "corrected_start_date")
            end = _parse_date(corrected_end_date, "corrected_end_date") if corrected_end_date is not None else None
            if end is not None and end < start:
                raise _Refusal(
                    "INVALID_WINDOW",
                    "corrected_end_date must not precede corrected_start_date.",
                    "corrected_end_date",
                )
            for other in self.config.assignments.values():
                if other.assignment_id == assignment_id or other.staff_id != original.staff_id:
                    continue
                if other.state != "EFFECTIVE" or other.assignment_type != original.assignment_type:
                    continue
                other_start = date.fromisoformat(other.start_date)
                other_end = date.fromisoformat(other.end_date) if other.end_date else None
                if _windows_overlap(start, end, other_start, other_end):
                    raise _Refusal(
                        "ASSIGNMENT_OVERLAP",
                        "The corrected dates overlap another effective assignment for this staff member. Correct the dates so only one primary assignment covers each day.",
                        "corrected_start_date",
                    )
            now = self.config.current_time
            replacement_id = self._next_assignment_id(original.staff_id)
            replacement = PositionAssignment(
                assignment_id=replacement_id,
                staff_id=original.staff_id,
                department_code=corrected_department_code,
                division_code=corrected_division_code,
                position_title=corrected_position_title.strip(),
                assignment_type=original.assignment_type,
                start_date=start.isoformat(),
                end_date=end.isoformat() if end is not None else None,
                state="EFFECTIVE",
                replaces_assignment_id=assignment_id,
                correction_reason_code=correction_reason_code,
                updated_at=now,
            )

            def apply(cfg: ProbeStaffConfig) -> None:
                stored = cfg.assignments[assignment_id]
                stored.state = "SUPERSEDED"
                stored.updated_at = now
                cfg.assignments[replacement_id] = replacement

            self._commit(apply)
            superseded = self.config.assignments[assignment_id]
            new_row = self.config.assignments[replacement_id]
            affected = sorted(
                confirmation_id
                for confirmation_id, confirmation in self.config.confirmations.items()
                if confirmation.staff_id == superseded.staff_id
                and confirmation.state == "ISSUED"
                and not self._snapshot_is_current(confirmation)
            )
            return {
                "staff_id": superseded.staff_id,
                "superseded_assignment": {
                    "assignment_id": superseded.assignment_id,
                    "state": superseded.state,
                    "start_date": superseded.start_date,
                    "end_date": superseded.end_date,
                    "updated_at": superseded.updated_at,
                },
                "replacement_assignment": {
                    "assignment_id": new_row.assignment_id,
                    "department_code": new_row.department_code,
                    "division_code": new_row.division_code,
                    "position_title": new_row.position_title,
                    "assignment_type": new_row.assignment_type,
                    "state": new_row.state,
                    "start_date": new_row.start_date,
                    "end_date": new_row.end_date,
                    "replaces_assignment_id": new_row.replaces_assignment_id,
                    "correction_reason_code": new_row.correction_reason_code,
                    "updated_at": new_row.updated_at,
                },
                "affected_confirmation_ids": affected,
            }
        except _Refusal as refusal:
            return refusal.payload


def _coverage_detail(rows: List[PositionAssignment], staff: StaffRecord, start: date, end: date) -> str:
    coverage = _coverage(rows, staff, start, end)
    parts: List[str] = []
    if coverage["uncovered"]:
        parts.append(
            "%d day(s) with no effective assignment starting %s"
            % (len(coverage["uncovered"]), coverage["uncovered"][0])
        )
    if coverage["not_employed"]:
        parts.append(
            "%d day(s) outside the employment period starting %s"
            % (len(coverage["not_employed"]), coverage["not_employed"][0])
        )
    if not parts:
        parts.append("coverage is complete")
    return "; ".join(parts)


def advance(state: dict, new_time: str) -> dict:
    """Record a runtime clock advance; this member has no time-driven assignment effect."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    StaffRecord,
    PositionAssignment,
    ResolvedSnapshot,
    AssignmentConfirmation,
    DirectoryCatalogue,
    ProbeStaffConfig,
]

TOOL_CLASS = ProbeStaff
