"""CoverageBook — Harlow Foods benefits enrollment coordinator's coverage and election record."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Reference data
# --------------------------------------------------------------------------------------

PLAN_YEAR = 2026
PLAN_YEAR_START = "2026-01-01"
PLAN_YEAR_END = "2026-12-31"
INCURRED_THROUGH = "2026-12-31"
TIME_ZONE = "America/New_York"

PLAN_CATALOG: List[dict] = [
    {
        "plan_code": "MED-CHOICE",
        "plan_name": "Harlow Choice Medical",
        "plan_type": "MEDICAL",
        "election_required": False,
        "dependents_allowed": True,
        "configured_election_maximum_usd": None,
    },
    {
        "plan_code": "FSA-HLTH",
        "plan_name": "Harlow Health Care FSA",
        "plan_type": "HEALTH_FSA",
        "election_required": True,
        "dependents_allowed": False,
        "configured_election_maximum_usd": 3400.0,
    },
    {
        "plan_code": "FSA-DEP",
        "plan_name": "Harlow Dependent Care FSA",
        "plan_type": "DEPENDENT_CARE_FSA",
        "election_required": True,
        "dependents_allowed": False,
        "configured_election_maximum_usd": 5000.0,
    },
]

PLAN_CODES = ["MED-CHOICE", "FSA-HLTH", "FSA-DEP"]
COVERAGE_STATUS_CODES = ["ACTIVE", "PENDING", "TERMINATED"]
COVERAGE_LEVEL_CODES = ["EMPLOYEE_ONLY", "EMPLOYEE_SPOUSE", "EMPLOYEE_CHILDREN", "FAMILY"]
RELATIONSHIP_CODES = ["SPOUSE", "CHILD"]
EMPLOYMENT_STATUS_CODES = ["ACTIVE", "ON_LEAVE", "TERMINATED"]
CHANGE_REASON_CODES = [
    "INITIAL_ENROLLMENT",
    "OPEN_ENROLLMENT",
    "NEWLY_ELIGIBLE",
    "CHANGE_IN_STATUS",
    "CORRECTION",
    "EMPLOYMENT_TERMINATION",
    "ADMIN_ERROR",
]
VOID_REASON_CODES = ["ADMIN_ERROR", "CORRECTION"]
CHAIN_STATUS_CODES = ["CURRENT", "SUPERSEDED", "VOID"]


def _plan_entry(plan_code: str) -> Optional[dict]:
    for entry in PLAN_CATALOG:
        if entry["plan_code"] == plan_code:
            return entry
    return None


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------


class Employee(BaseModel):
    employee_number: str = Field(description="Digits held as text; unique, immutable cross-desk key.")
    first_name: str = Field(description="Given name.")
    last_name: str = Field(description="Family name.")
    date_of_birth: Optional[str] = Field(default=None, description="YYYY-MM-DD or null.")
    hire_date: Optional[str] = Field(default=None, description="YYYY-MM-DD or null.")
    employment_status: Literal["ACTIVE", "ON_LEAVE", "TERMINATED"] = Field(
        default="ACTIVE", description="Employment status, distinct from coverage status."
    )
    work_location: str = Field(default="Ithaca, NY", description="Work site.")
    department: Optional[str] = Field(default=None, description="Department name or null.")
    job_title: Optional[str] = Field(default=None, description="Job title or null.")
    created_at: str = Field(description="UTC instant the record was registered.")
    updated_at: str = Field(description="UTC instant of the most recent correction.")


class EmployeeRevision(BaseModel):
    revision_number: int = Field(ge=1, description="1-based sequence within the employee record.")
    employee_number: str = Field(description="The employee the revision belongs to.")
    changed_fields: List["ChangedField"] = Field(description="One entry per changed field.")
    reason: str = Field(description="Coordinator's reason for the correction.")
    recorded_at: str = Field(description="UTC instant the correction was recorded.")


class ChangedField(BaseModel):
    field: str = Field(description="Field name that changed.")
    prior_value: Optional[str] = Field(default=None, description="Value before the correction.")
    new_value: Optional[str] = Field(default=None, description="Value after the correction.")


class PlanLine(BaseModel):
    plan_code: Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"] = Field(description="Enrolled plan code.")
    coverage_level: Optional[Literal["EMPLOYEE_ONLY", "EMPLOYEE_SPOUSE", "EMPLOYEE_CHILDREN", "FAMILY"]] = Field(
        default=None, description="Coverage level code or null."
    )
    fsa_election_usd: Optional[float] = Field(
        default=None, description="Annual FSA election in USD to the cent; null on MED-CHOICE."
    )
    plan_effective_date: str = Field(description="YYYY-MM-DD first covered day for this plan.")
    plan_termination_date: Optional[str] = Field(default=None, description="YYYY-MM-DD last covered day or null.")


class Dependent(BaseModel):
    dependent_reference: str = Field(description="Stable per-person reference minted by the tool.")
    full_name: str = Field(description="Dependent's name as recorded.")
    relationship_code: Literal["SPOUSE", "CHILD"] = Field(description="SPOUSE or CHILD.")
    date_of_birth: str = Field(description="YYYY-MM-DD.")
    covered_from: str = Field(description="YYYY-MM-DD first covered day.")
    covered_to: Optional[str] = Field(default=None, description="YYYY-MM-DD last covered day or null.")


class EnrollmentVersion(BaseModel):
    coverage_version_reference: str = Field(description="CV-<employee>-<year>-<4 digits>; the value a claim pins.")
    employee_number: str = Field(description="Owner of the enrollment.")
    plan_year: int = Field(description="Plan year of the snapshot.")
    version_number: int = Field(ge=1, description="1-based position in the chain.")
    coverage_effective_date: str = Field(description="YYYY-MM-DD first covered day.")
    coverage_termination_date: Optional[str] = Field(default=None, description="YYYY-MM-DD last covered day or null.")
    coverage_status: Literal["ACTIVE", "PENDING", "TERMINATED"] = Field(
        description="Status derived at write time from the window against the clock."
    )
    plan_lines: List[PlanLine] = Field(default_factory=list, description="One line per enrolled plan.")
    dependents: List[Dependent] = Field(default_factory=list, description="Member-level dependent snapshots.")
    change_reason_code: str = Field(description="Why this version was issued.")
    change_note: Optional[str] = Field(default=None, description="Coordinator's explanation of the change.")
    supersedes_reference: Optional[str] = Field(default=None, description="Reference this version replaced.")
    superseded_by_reference: Optional[str] = Field(default=None, description="Reference that replaced this one.")
    chain_status: Literal["CURRENT", "SUPERSEDED", "VOID"] = Field(description="CURRENT, SUPERSEDED or VOID.")
    void_reason_code: Optional[str] = Field(default=None, description="ADMIN_ERROR or CORRECTION when voided.")
    void_note: Optional[str] = Field(default=None, description="Explanation recorded at void time.")
    recorded_at: str = Field(description="UTC instant the version was minted.")
    recorded_by: str = Field(default="enrollment_coordinator", description="The recording operator.")


class CoverageBookState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant (UTC).")
    employees: Dict[str, Employee] = Field(default_factory=dict, description="Employee records by number.")
    revisions: List[EmployeeRevision] = Field(default_factory=list, description="Append-only employee revisions.")
    enrollment_versions: Dict[str, EnrollmentVersion] = Field(
        default_factory=dict, description="Enrollment versions by coverage_version_reference."
    )
    dependent_seq: Dict[str, int] = Field(
        default_factory=dict, description="Per-employee dependent reference counter."
    )


DATABASE_SCHEMA = [ChangedField, EmployeeRevision, Employee, PlanLine, Dependent, EnrollmentVersion, CoverageBookState]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/employees",
        "/revisions",
        "/enrollment_versions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/dependent_seq",
        "/employees/*/employee_number",
        "/employees/*/created_at",
        "/enrollment_versions/*/coverage_version_reference",
        "/enrollment_versions/*/employee_number",
        "/enrollment_versions/*/plan_year",
        "/enrollment_versions/*/version_number",
        "/enrollment_versions/*/recorded_at",
        "/enrollment_versions/*/recorded_by",
        "/revisions/*/revision_number",
        "/revisions/*/employee_number",
        "/revisions/*/recorded_at",
    ],
    "collections": {
        "/employees": {"key": "employee_number"},
        "/enrollment_versions": {"key": "coverage_version_reference"},
    },
}


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


def _parse_date(value: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date; None when malformed or not round-trippable."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _now(state_time: str) -> datetime:
    text = state_time.replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def _local_date(instant: datetime) -> date:
    """America/New_York local calendar date for an instant (EDT = UTC-4 in July)."""
    offset_hours = -4
    if instant.month in (11, 12, 1, 2, 3):
        offset_hours = -5
    local = instant.astimezone(timezone.utc) + timedelta(hours=offset_hours)
    return local.date()


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _money(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def _version_ref(employee_number: str, plan_year: int, version_number: int) -> str:
    return f"CV-{employee_number}-{plan_year}-{version_number:04d}"


def _chain(state: CoverageBookState, employee_number: str, plan_year: int) -> List[EnrollmentVersion]:
    rows = [
        v
        for v in state.enrollment_versions.values()
        if v.employee_number == employee_number and v.plan_year == plan_year
    ]
    rows.sort(key=lambda v: v.version_number)
    return rows


def _current_version(
    state: CoverageBookState, employee_number: str, plan_year: int = PLAN_YEAR
) -> Optional[EnrollmentVersion]:
    for version in _chain(state, employee_number, plan_year):
        if version.chain_status == "CURRENT":
            return version
    return None


def _plan_line_dict(line: PlanLine) -> dict:
    return {
        "plan_code": line.plan_code,
        "coverage_level": line.coverage_level,
        "fsa_election_usd": line.fsa_election_usd,
        "plan_effective_date": line.plan_effective_date,
        "plan_termination_date": line.plan_termination_date,
    }


def _dependent_dict(dep: Dependent) -> dict:
    return {
        "dependent_reference": dep.dependent_reference,
        "full_name": dep.full_name,
        "relationship_code": dep.relationship_code,
        "date_of_birth": dep.date_of_birth,
        "covered_from": dep.covered_from,
        "covered_to": dep.covered_to,
    }


def _version_dict(version: EnrollmentVersion) -> dict:
    return {
        "coverage_version_reference": version.coverage_version_reference,
        "employee_number": version.employee_number,
        "plan_year": version.plan_year,
        "version_number": version.version_number,
        "coverage_effective_date": version.coverage_effective_date,
        "coverage_termination_date": version.coverage_termination_date,
        "coverage_status": version.coverage_status,
        "plan_lines": [_plan_line_dict(line) for line in version.plan_lines],
        "dependents": [_dependent_dict(dep) for dep in version.dependents],
        "change_reason_code": version.change_reason_code,
        "change_note": version.change_note,
        "supersedes_reference": version.supersedes_reference,
        "superseded_by_reference": version.superseded_by_reference,
        "chain_status": version.chain_status,
        "void_reason_code": version.void_reason_code,
        "void_note": version.void_note,
        "recorded_at": version.recorded_at,
        "recorded_by": version.recorded_by,
    }


def _employee_dict(employee: Employee) -> dict:
    return {
        "employee_number": employee.employee_number,
        "first_name": employee.first_name,
        "last_name": employee.last_name,
        "date_of_birth": employee.date_of_birth,
        "hire_date": employee.hire_date,
        "employment_status": employee.employment_status,
        "work_location": employee.work_location,
        "department": employee.department,
        "job_title": employee.job_title,
        "created_at": employee.created_at,
        "updated_at": employee.updated_at,
    }


def _status_on_date(version: EnrollmentVersion, line: PlanLine, service: date) -> str:
    """Derive PENDING/ACTIVE/TERMINATED from the plan window against the service date."""
    if service < _parse_date(PLAN_YEAR_START) or service > _parse_date(PLAN_YEAR_END):
        return "TERMINATED"
    effective = _parse_date(line.plan_effective_date)
    if effective is None or service < effective:
        return "PENDING"
    bounds = [_parse_date(INCURRED_THROUGH)]
    for candidate in (line.plan_termination_date, version.coverage_termination_date):
        parsed = _parse_date(candidate) if candidate else None
        if parsed is not None:
            bounds.append(parsed)
    if service > min(bounds):
        return "TERMINATED"
    return "ACTIVE"


def _dependents_on_date(version: EnrollmentVersion, service: date) -> List[dict]:
    covered = []
    for dep in version.dependents:
        start = _parse_date(dep.covered_from)
        if start is not None and service < start:
            continue
        if dep.covered_to:
            end = _parse_date(dep.covered_to)
            if end is not None and service > end:
                continue
        covered.append(_dependent_dict(dep))
    return covered


def _reference_payload(now: datetime) -> dict:
    return {
        "plan_year": {
            "plan_year": PLAN_YEAR,
            "start_date": PLAN_YEAR_START,
            "end_date": PLAN_YEAR_END,
            "incurred_through_date": INCURRED_THROUGH,
            "grace_period_days": 0,
            "carryover_allowed": False,
        },
        "plans": [dict(entry) for entry in PLAN_CATALOG],
        "coverage_status_codes": list(COVERAGE_STATUS_CODES),
        "coverage_level_codes": list(COVERAGE_LEVEL_CODES),
        "relationship_codes": list(RELATIONSHIP_CODES),
        "employment_status_codes": list(EMPLOYMENT_STATUS_CODES),
        "change_reason_codes": list(CHANGE_REASON_CODES),
        "void_reason_codes": list(VOID_REASON_CODES),
        "time_zone": TIME_ZONE,
        "current_time": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "local_date": _local_date(now).isoformat(),
        "office_hours": "08:00-17:00 America/New_York, Monday-Friday",
    }


def _opening_state() -> dict:
    opening = Employee(
        employee_number="2481",
        first_name="Elena",
        last_name="Marsh",
        date_of_birth=None,
        hire_date=None,
        employment_status="ACTIVE",
        work_location="Ithaca, NY",
        department=None,
        job_title=None,
        created_at="2026-01-02T15:00:00Z",
        updated_at="2026-01-02T15:00:00Z",
    )
    version = EnrollmentVersion(
        coverage_version_reference="CV-2481-2026-0001",
        employee_number="2481",
        plan_year=PLAN_YEAR,
        version_number=1,
        coverage_effective_date=PLAN_YEAR_START,
        coverage_termination_date=None,
        coverage_status="ACTIVE",
        plan_lines=[
            PlanLine(
                plan_code="MED-CHOICE",
                coverage_level=None,
                fsa_election_usd=None,
                plan_effective_date=PLAN_YEAR_START,
                plan_termination_date=None,
            ),
            PlanLine(
                plan_code="FSA-HLTH",
                coverage_level=None,
                fsa_election_usd=2750.0,
                plan_effective_date=PLAN_YEAR_START,
                plan_termination_date=None,
            ),
        ],
        dependents=[],
        change_reason_code="OPEN_ENROLLMENT",
        change_note=None,
        supersedes_reference=None,
        superseded_by_reference=None,
        chain_status="CURRENT",
        void_reason_code=None,
        void_note=None,
        recorded_at="2026-01-02T15:00:00Z",
        recorded_by="enrollment_coordinator",
    )
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "employees": {"2481": opening},
        "revisions": [],
        "enrollment_versions": {"CV-2481-2026-0001": version},
        "dependent_seq": {},
    }


class CoverageBook:
    """The benefits enrollment coordinator's plan-year coverage and election record."""

    def __init__(self, config: dict) -> None:
        if not config:
            config = _opening_state()
        self.config = CoverageBookState(**config)

    # -- internal helpers ---------------------------------------------------------

    def _now(self) -> datetime:
        return _now(self.config.current_time)

    def _now_iso(self) -> str:
        return self._now().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _today(self) -> date:
        return _local_date(self._now())

    def _employee(self, employee_number: str) -> Optional[Employee]:
        return self.config.employees.get(employee_number)

    # -- reference data -----------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and plan-year facts every other call depends on.

        Returns:
            dict: plan_year (start, end, incurred_through, grace and carryover flags), plans (plan_code,
            plan_type, election_required, dependents_allowed, configured_election_maximum_usd), the coverage
            status, coverage level, relationship, employment status, change reason and void reason code lists,
            time_zone, current_time, local_date and office_hours. Read-only.
        """
        return _reference_payload(self._now())

    # -- employees ----------------------------------------------------------------

    @tool
    def register_employee(
        self,
        employee_number: str,
        first_name: str,
        last_name: str,
        date_of_birth: Optional[str] = None,
        hire_date: Optional[str] = None,
        employment_status: Optional[str] = "ACTIVE",
        work_location: Optional[str] = "Ithaca, NY",
        department: Optional[str] = None,
        job_title: Optional[str] = None,
    ) -> dict:
        """Register an employee whose employee_number is the shared key the claim desks quote.

        Registers identity and employment facts only; no coverage exists until record_enrollment_version.

        Args:
            employee_number: Digits held as text, unique in the register (opening record "2481").
            first_name: Given name.
            last_name: Family name.
            date_of_birth: YYYY-MM-DD, or omit when not on file.
            hire_date: YYYY-MM-DD, or omit when not on file; when present it caps a coverage effective date
                at hire_date + 90 days.
            employment_status: ACTIVE, ON_LEAVE or TERMINATED; defaults to ACTIVE.
            work_location: Work site; defaults to "Ithaca, NY".
            department: Department name; omit when not known.
            job_title: Job title; omit when not known.

        Returns:
            dict: the stored employee fields plus current_enrollment (null for a new employee); or an error
            object with code EMPLOYEE_NUMBER_EXISTS, INVALID_EMPLOYEE_NUMBER, INVALID_EMPLOYMENT_STATUS or
            INVALID_DATE.
        """
        if not isinstance(employee_number, str):
            return _error("INVALID_EMPLOYEE_NUMBER", "employee_number must be digits held as text.", "employee_number")
        if not (1 <= len(employee_number) <= 10) or not employee_number.isdigit():
            return _error(
                "INVALID_EMPLOYEE_NUMBER",
                f"employee_number {employee_number!r} is not 1-10 digits held as text.",
                "employee_number",
            )
        if employee_number in self.config.employees:
            return _error(
                "EMPLOYEE_NUMBER_EXISTS",
                f"Employee number {employee_number} is already registered; correct the existing record instead.",
                "employee_number",
            )
        for label, value in (("first_name", first_name), ("last_name", last_name)):
            if not isinstance(value, str):
                return _error("INVALID_NAME", f"{label} must be a string.", label)
        status = employment_status if employment_status is not None else "ACTIVE"
        if not isinstance(status, str) or status not in EMPLOYMENT_STATUS_CODES:
            return _error(
                "INVALID_EMPLOYMENT_STATUS",
                f"employment_status {status!r} is not one of {', '.join(EMPLOYMENT_STATUS_CODES)}.",
                "employment_status",
            )
        for label, value in (("date_of_birth", date_of_birth), ("hire_date", hire_date)):
            if value is not None and _parse_date(value) is None:
                return _error("INVALID_DATE", f"{label} must be a YYYY-MM-DD calendar date.", label)
        location = work_location if work_location is not None else "Ithaca, NY"
        if not isinstance(location, str):
            return _error("INVALID_WORK_LOCATION", "work_location must be a string.", "work_location")
        stamp = self._now_iso()
        employee = Employee(
            employee_number=employee_number,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            hire_date=hire_date,
            employment_status=status,
            work_location=location,
            department=department,
            job_title=job_title,
            created_at=stamp,
            updated_at=stamp,
        )
        payload = _employee_dict(employee)
        payload["current_enrollment"] = None
        self.config.employees[employee_number] = employee
        return payload

    @tool
    def search_employees(
        self,
        name: Optional[str] = None,
        employee_number: Optional[str] = None,
        employment_status: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Find employees by name, number or employment status before recording or correcting coverage.

        Args:
            name: Case-insensitive substring matched against first name, last name or "first last".
            employee_number: Exact employee number as text.
            employment_status: ACTIVE, ON_LEAVE or TERMINATED.
            limit: Page size 1-100; defaults to 25.
            offset: Rows to skip; defaults to 0.

        Returns:
            dict: items (employee_number, full_name, date_of_birth, employment_status,
            current_coverage_version_reference, current_coverage_status) ordered by employee_number, with
            total, limit and offset; an empty page is a success. Refuses INVALID_PAGE, INVALID_OFFSET or
            INVALID_EMPLOYMENT_STATUS.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 100):
            return _error("INVALID_PAGE", "limit must be an integer between 1 and 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        if employment_status is not None and employment_status not in EMPLOYMENT_STATUS_CODES:
            return _error(
                "INVALID_EMPLOYMENT_STATUS",
                f"employment_status {employment_status!r} is not one of {', '.join(EMPLOYMENT_STATUS_CODES)}.",
                "employment_status",
            )
        needle = name.lower() if isinstance(name, str) else None
        rows = []
        for number in sorted(self.config.employees):
            employee = self.config.employees[number]
            if employee_number is not None and number != employee_number:
                continue
            if employment_status is not None and employee.employment_status != employment_status:
                continue
            if needle is not None:
                full = f"{employee.first_name} {employee.last_name}".lower()
                if needle not in employee.first_name.lower() and needle not in employee.last_name.lower() and needle not in full:
                    continue
            current = _current_version(self.config, number)
            rows.append(
                {
                    "employee_number": employee.employee_number,
                    "full_name": f"{employee.first_name} {employee.last_name}",
                    "date_of_birth": employee.date_of_birth,
                    "employment_status": employee.employment_status,
                    "current_coverage_version_reference": current.coverage_version_reference if current else None,
                    "current_coverage_status": current.coverage_status if current else None,
                }
            )
        total = len(rows)
        return {"items": rows[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def get_employee(self, employee_number: str, plan_year: int = PLAN_YEAR) -> dict:
        """Read one employee with the current enrollment version, its chain summary and revision trail.

        Args:
            employee_number: The employee to read, as text (e.g. "2481").
            plan_year: Plan year whose chain to return; defaults to 2026.

        Returns:
            dict: identity and employment fields, current_enrollment (the CURRENT version with plan_lines and
            dependents, or null), version_chain newest last with status and supersession links, and revisions
            newest first. Refuses EMPLOYEE_NOT_FOUND or INVALID_PLAN_YEAR.
        """
        if not isinstance(plan_year, int) or isinstance(plan_year, bool) or plan_year != PLAN_YEAR:
            return _error("INVALID_PLAN_YEAR", f"plan_year must be {PLAN_YEAR}.", "plan_year")
        employee = self._employee(employee_number) if isinstance(employee_number, str) else None
        if employee is None:
            return _error("EMPLOYEE_NOT_FOUND", f"No employee is registered under number {employee_number}.", "employee_number")
        current = _current_version(self.config, employee_number, plan_year)
        chain = [
            {
                "version_number": v.version_number,
                "coverage_version_reference": v.coverage_version_reference,
                "chain_status": v.chain_status,
                "change_reason_code": v.change_reason_code,
                "recorded_at": v.recorded_at,
                "supersedes_reference": v.supersedes_reference,
                "superseded_by_reference": v.superseded_by_reference,
                "void_reason_code": v.void_reason_code,
            }
            for v in _chain(self.config, employee_number, plan_year)
        ]
        revisions = [
            {
                "revision_number": r.revision_number,
                "employee_number": r.employee_number,
                "changed_fields": [c.model_dump() for c in r.changed_fields],
                "reason": r.reason,
                "recorded_at": r.recorded_at,
            }
            for r in reversed(self.config.revisions)
            if r.employee_number == employee_number
        ]
        payload = _employee_dict(employee)
        payload["current_enrollment"] = _version_dict(current) if current else None
        payload["version_chain"] = chain
        payload["revisions"] = revisions
        return payload

    @tool
    def update_employee(
        self,
        employee_number: str,
        reason: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        hire_date: Optional[str] = None,
        employment_status: Optional[str] = None,
        work_location: Optional[str] = None,
        department: Optional[str] = None,
        job_title: Optional[str] = None,
        clear_fields: Optional[List[str]] = None,
    ) -> dict:
        """Correct identity or employment facts with a stated reason, appending an audit revision.

        employee_number itself is not editable here; a mistaken number is retired with
        void_enrollment_version and re-recorded on the right employee. Employment status never alters an
        enrollment version or its coverage.

        Args:
            employee_number: The employee to correct, as text (e.g. "2481").
            reason: Why the correction is being made; stored on the appended revision.
            first_name: New given name; omit to leave unchanged.
            last_name: New family name; omit to leave unchanged.
            date_of_birth: New YYYY-MM-DD date of birth; omit to leave unchanged.
            hire_date: New YYYY-MM-DD hire date; omit to leave unchanged.
            employment_status: ACTIVE, ON_LEAVE or TERMINATED; omit to leave unchanged.
            work_location: New work site; omit to leave unchanged.
            department: New department; omit to leave unchanged.
            job_title: New job title; omit to leave unchanged.
            clear_fields: Optional field names to reset to null, from date_of_birth, hire_date, department and
                job_title; each cleared field records a revision entry with new_value null. Omit to clear
                nothing. A field may not be both supplied and cleared.

        Returns:
            dict: the updated employee fields plus revision (revision_number, changed_fields, reason,
            recorded_at). Refuses EMPLOYEE_NOT_FOUND, MISSING_REASON, NO_CHANGES, INVALID_DATE,
            INVALID_EMPLOYMENT_STATUS, FIELD_NOT_CLEARABLE or CONFLICTING_FIELD.
        """
        employee = self._employee(employee_number) if isinstance(employee_number, str) else None
        if employee is None:
            return _error("EMPLOYEE_NOT_FOUND", f"No employee is registered under number {employee_number}.", "employee_number")
        if not isinstance(reason, str) or not reason.strip():
            return _error("MISSING_REASON", "A reason is required for an employee correction.", "reason")
        if employment_status is not None and (
            not isinstance(employment_status, str) or employment_status not in EMPLOYMENT_STATUS_CODES
        ):
            return _error(
                "INVALID_EMPLOYMENT_STATUS",
                f"employment_status {employment_status!r} is not one of {', '.join(EMPLOYMENT_STATUS_CODES)}.",
                "employment_status",
            )
        for label, value in (("date_of_birth", date_of_birth), ("hire_date", hire_date)):
            if value is not None and _parse_date(value) is None:
                return _error("INVALID_DATE", f"{label} must be a YYYY-MM-DD calendar date.", label)
        supplied = {
            "first_name": first_name,
            "last_name": last_name,
            "date_of_birth": date_of_birth,
            "hire_date": hire_date,
            "employment_status": employment_status,
            "work_location": work_location,
            "department": department,
            "job_title": job_title,
        }
        clearable = ["date_of_birth", "hire_date", "department", "job_title"]
        to_clear: List[str] = []
        if clear_fields is not None:
            if not isinstance(clear_fields, list) or not all(isinstance(item, str) for item in clear_fields):
                return _error(
                    "INVALID_CLEAR_FIELDS",
                    "clear_fields must be a list of field names.",
                    "clear_fields",
                )
            for field_name in clear_fields:
                if field_name not in clearable:
                    return _error(
                        "FIELD_NOT_CLEARABLE",
                        f"{field_name} cannot be cleared; clearable fields are {', '.join(clearable)}.",
                        "clear_fields",
                    )
                if field_name in to_clear:
                    continue
                if supplied.get(field_name) is not None:
                    return _error(
                        "CONFLICTING_FIELD",
                        f"{field_name} is both supplied and listed in clear_fields; supply a value or clear it.",
                        field_name,
                    )
                to_clear.append(field_name)
        changed: List[ChangedField] = []
        for field_name, new_value in supplied.items():
            if new_value is None:
                continue
            prior = getattr(employee, field_name)
            if prior == new_value:
                continue
            changed.append(
                ChangedField(
                    field=field_name,
                    prior_value=None if prior is None else str(prior),
                    new_value=str(new_value),
                )
            )
        for field_name in to_clear:
            prior = getattr(employee, field_name)
            if prior is None:
                continue
            changed.append(ChangedField(field=field_name, prior_value=str(prior), new_value=None))
        if not changed:
            return _error("NO_CHANGES", "Every supplied value already matches the stored record.", None)
        stamp = self._now_iso()
        prior_numbers = [r.revision_number for r in self.config.revisions if r.employee_number == employee_number]
        revision = EmployeeRevision(
            revision_number=(max(prior_numbers) + 1) if prior_numbers else 1,
            employee_number=employee_number,
            changed_fields=changed,
            reason=reason,
            recorded_at=stamp,
        )
        updated = employee.model_copy(deep=True)
        for change in changed:
            setattr(updated, change.field, change.new_value)
        updated.updated_at = stamp
        self.config.employees[employee_number] = updated
        self.config.revisions.append(revision)
        payload = _employee_dict(updated)
        payload["revision"] = {
            "revision_number": revision.revision_number,
            "employee_number": revision.employee_number,
            "changed_fields": [c.model_dump() for c in revision.changed_fields],
            "reason": revision.reason,
            "recorded_at": revision.recorded_at,
        }
        return payload

    # -- enrollment versions ------------------------------------------------------

    def _next_dependent_reference(
        self, employee_number: str, reserved: Dict[str, int], taken: Optional[List[str]] = None
    ) -> str:
        """Mint the next dependent reference without writing state (persisted only on success)."""
        used = set(taken or [])
        highest = 0
        for version in self.config.enrollment_versions.values():
            if version.employee_number != employee_number:
                continue
            for dep in version.dependents:
                used.add(dep.dependent_reference)
                suffix = dep.dependent_reference.rsplit("-", 1)[-1]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        highest = max(highest, self.config.dependent_seq.get(employee_number, 0), reserved.get(employee_number, 0))
        candidate = highest + 1
        while f"DEP-{employee_number}-{candidate:04d}" in used:
            candidate += 1
        reserved[employee_number] = candidate
        return f"DEP-{employee_number}-{candidate:04d}"

    def _existing_dependent_reference(
        self, employee_number: str, full_name: str, relationship_code: str
    ) -> Optional[str]:
        """Stable reference of an already-recorded person (name + relationship, never the date of birth)."""
        for version in _chain(self.config, employee_number, PLAN_YEAR):
            for dep in version.dependents:
                if dep.full_name == full_name and dep.relationship_code == relationship_code:
                    return dep.dependent_reference
        return None

    def _known_dependent_reference(self, employee_number: str, reference: str) -> bool:
        """True when the reference already names a dependent in this employee's earlier versions."""
        for version in _chain(self.config, employee_number, PLAN_YEAR):
            for dep in version.dependents:
                if dep.dependent_reference == reference:
                    return True
        return False

    @tool
    def record_enrollment_version(
        self,
        employee_number: str,
        plan_year: int,
        coverage_effective_date: str,
        plan_lines: List[dict],
        coverage_termination_date: Optional[str] = None,
        dependents: Optional[List[dict]] = None,
        change_reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
        supersedes_version_reference: Optional[str] = None,
    ) -> dict:
        """Record or correct a plan-year enrollment as the next immutable numbered version.

        The version is a complete snapshot; the previous CURRENT version becomes SUPERSEDED with a forward
        link and is never edited. coverage_status is derived, not accepted.

        Args:
            employee_number: Owner of the enrollment, as text; must already be registered.
            plan_year: Plan year of the snapshot; only 2026 is configured.
            coverage_effective_date: YYYY-MM-DD first covered day, inside 2026-01-01..2026-12-31 and no later
                than hire_date + 90 days when a hire date is on file.
            plan_lines: Complete snapshot, at most one line per plan_code. Each object:
                {plan_code, coverage_level (nullable), fsa_election_usd (required for FSA plans, null for
                MED-CHOICE), plan_effective_date (defaults to coverage_effective_date), plan_termination_date
                (nullable)}.
            coverage_termination_date: YYYY-MM-DD last covered day (inclusive); omit or null while running.
            dependents: Covered spouse/child snapshots, each {full_name, relationship_code (SPOUSE|CHILD),
                date_of_birth, covered_from (defaults to coverage_effective_date), covered_to (nullable),
                dependent_reference (optional)}. Omit dependent_reference to have it minted; supply the
                reference of a person already on an earlier version to keep that identity when only the
                date of birth or coverage dates change.
            change_reason_code: Why this version was issued; required from the second version onward.
            change_note: Explanation of the change; required from the second version onward.
            supersedes_version_reference: The chain's CURRENT reference this version replaces; required from
                the second version onward, omitted on the first version and on a fresh version after a void.

        Returns:
            dict: the stored version (coverage_version_reference, version_number, coverage window and status,
            plan_lines, dependents, chain links, recorded_at). Refuses EMPLOYEE_NOT_FOUND, INVALID_PLAN_YEAR,
            INVALID_DATE, DATE_OUTSIDE_PLAN_YEAR, TERMINATION_BEFORE_EFFECTIVE, DUPLICATE_PLAN_LINE,
            INVALID_PLAN_CODE, INVALID_COVERAGE_LEVEL, INVALID_RELATIONSHIP_CODE, INVALID_ELECTION_AMOUNT,
            ELECTION_REQUIRED, ELECTION_NOT_ALLOWED, ELECTION_EXCEEDS_MAXIMUM,
            DEPENDENT_REQUIRED_FOR_PLAN, WAITING_PERIOD_EXCEEDED, INVALID_CHANGE_REASON,
            UNKNOWN_DEPENDENT_REFERENCE, DUPLICATE_DEPENDENT_REFERENCE or SUPERSESSION_CONFLICT.
        """
        employee = self._employee(employee_number) if isinstance(employee_number, str) else None
        if employee is None:
            return _error("EMPLOYEE_NOT_FOUND", f"No employee is registered under number {employee_number}.", "employee_number")
        if not isinstance(plan_year, int) or isinstance(plan_year, bool) or plan_year != PLAN_YEAR:
            return _error("INVALID_PLAN_YEAR", f"plan_year must be {PLAN_YEAR}.", "plan_year")
        effective = _parse_date(coverage_effective_date)
        if effective is None:
            return _error("INVALID_DATE", "coverage_effective_date must be a YYYY-MM-DD calendar date.", "coverage_effective_date")
        year_start = _parse_date(PLAN_YEAR_START)
        year_end = _parse_date(PLAN_YEAR_END)
        if not (year_start <= effective <= year_end):
            return _error(
                "DATE_OUTSIDE_PLAN_YEAR",
                f"coverage_effective_date {coverage_effective_date} is outside plan year {PLAN_YEAR_START}..{PLAN_YEAR_END}.",
                "coverage_effective_date",
            )
        termination: Optional[date] = None
        if coverage_termination_date is not None:
            termination = _parse_date(coverage_termination_date)
            if termination is None:
                return _error(
                    "INVALID_DATE",
                    "coverage_termination_date must be a YYYY-MM-DD calendar date or null.",
                    "coverage_termination_date",
                )
            if not (year_start <= termination <= year_end):
                return _error(
                    "DATE_OUTSIDE_PLAN_YEAR",
                    f"coverage_termination_date {coverage_termination_date} is outside plan year "
                    f"{PLAN_YEAR_START}..{PLAN_YEAR_END}.",
                    "coverage_termination_date",
                )
            if termination < effective:
                return _error(
                    "TERMINATION_BEFORE_EFFECTIVE",
                    f"coverage_termination_date {coverage_termination_date} is before coverage_effective_date "
                    f"{coverage_effective_date}.",
                    "coverage_termination_date",
                )
        if not isinstance(plan_lines, list) or not plan_lines:
            return _error("INVALID_PLAN_LINES", "plan_lines must be a non-empty list of plan line objects.", "plan_lines")
        built_lines: List[PlanLine] = []
        seen_codes: List[str] = []
        for index, raw in enumerate(plan_lines):
            prefix = f"plan_lines[{index}]"
            if not isinstance(raw, dict):
                return _error("INVALID_PLAN_LINE", f"{prefix} must be an object.", prefix)
            code = raw.get("plan_code")
            catalog = _plan_entry(code) if isinstance(code, str) else None
            if catalog is None:
                return _error(
                    "INVALID_PLAN_CODE",
                    f"{prefix}.plan_code {code!r} is not one of {', '.join(PLAN_CODES)}.",
                    f"{prefix}.plan_code",
                )
            if code in seen_codes:
                return _error(
                    "DUPLICATE_PLAN_LINE",
                    f"plan_code {code} appears more than once; a version holds at most one line per plan.",
                    f"{prefix}.plan_code",
                )
            seen_codes.append(code)
            level = raw.get("coverage_level")
            if level is not None and (not isinstance(level, str) or level not in COVERAGE_LEVEL_CODES):
                return _error(
                    "INVALID_COVERAGE_LEVEL",
                    f"{prefix}.coverage_level {level!r} is not one of {', '.join(COVERAGE_LEVEL_CODES)}.",
                    f"{prefix}.coverage_level",
                )
            election_raw = raw.get("fsa_election_usd")
            election: Optional[float] = None
            if catalog["election_required"]:
                if election_raw is None:
                    return _error(
                        "ELECTION_REQUIRED",
                        f"{prefix}.fsa_election_usd is required for plan {code}.",
                        f"{prefix}.fsa_election_usd",
                    )
                if isinstance(election_raw, bool) or not isinstance(election_raw, (int, float)):
                    return _error(
                        "INVALID_ELECTION_AMOUNT",
                        f"{prefix}.fsa_election_usd must be a USD amount to the cent.",
                        f"{prefix}.fsa_election_usd",
                    )
                try:
                    amount = Decimal(str(election_raw))
                except InvalidOperation:
                    return _error(
                        "INVALID_ELECTION_AMOUNT",
                        f"{prefix}.fsa_election_usd {election_raw!r} is not a valid amount.",
                        f"{prefix}.fsa_election_usd",
                    )
                if not amount.is_finite() or amount <= 0:
                    return _error(
                        "INVALID_ELECTION_AMOUNT",
                        f"{prefix}.fsa_election_usd must be greater than 0.00.",
                        f"{prefix}.fsa_election_usd",
                    )
                if -amount.as_tuple().exponent > 2:
                    return _error(
                        "INVALID_ELECTION_AMOUNT",
                        f"{prefix}.fsa_election_usd {election_raw} has more than two decimal places.",
                        f"{prefix}.fsa_election_usd",
                    )
                maximum = Decimal(str(catalog["configured_election_maximum_usd"]))
                if amount > maximum:
                    return _error(
                        "ELECTION_EXCEEDS_MAXIMUM",
                        f"{code} election {amount:.2f} exceeds the configured plan maximum of {maximum:.2f}.",
                        f"{prefix}.fsa_election_usd",
                    )
                election = _money(election_raw)
            else:
                if election_raw is not None:
                    return _error(
                        "ELECTION_NOT_ALLOWED",
                        f"{prefix}.fsa_election_usd is not allowed on {code}; only FSA plans carry an election.",
                        f"{prefix}.fsa_election_usd",
                    )
            line_effective_text = raw.get("plan_effective_date") or coverage_effective_date
            line_effective = _parse_date(line_effective_text)
            if line_effective is None:
                return _error(
                    "INVALID_DATE",
                    f"{prefix}.plan_effective_date must be a YYYY-MM-DD calendar date.",
                    f"{prefix}.plan_effective_date",
                )
            line_termination_text = raw.get("plan_termination_date")
            line_termination: Optional[date] = None
            if line_termination_text is not None:
                line_termination = _parse_date(line_termination_text)
                if line_termination is None:
                    return _error(
                        "INVALID_DATE",
                        f"{prefix}.plan_termination_date must be a YYYY-MM-DD calendar date or null.",
                        f"{prefix}.plan_termination_date",
                    )
                if line_termination < line_effective:
                    return _error(
                        "TERMINATION_BEFORE_EFFECTIVE",
                        f"{prefix}.plan_termination_date {line_termination_text} is before plan_effective_date "
                        f"{line_effective_text}.",
                        f"{prefix}.plan_termination_date",
                    )
            if line_effective < effective or (termination is not None and line_effective > termination):
                return _error(
                    "PLAN_LINE_OUTSIDE_COVERAGE_WINDOW",
                    f"{prefix}.plan_effective_date {line_effective_text} falls outside the version window "
                    f"{coverage_effective_date}..{coverage_termination_date or PLAN_YEAR_END}.",
                    f"{prefix}.plan_effective_date",
                )
            if line_termination is not None and (termination is not None and line_termination > termination):
                return _error(
                    "PLAN_LINE_OUTSIDE_COVERAGE_WINDOW",
                    f"{prefix}.plan_termination_date {line_termination_text} falls outside the version window "
                    f"ending {coverage_termination_date}.",
                    f"{prefix}.plan_termination_date",
                )
            if line_termination is not None and line_termination > year_end:
                return _error(
                    "DATE_OUTSIDE_PLAN_YEAR",
                    f"{prefix}.plan_termination_date {line_termination_text} is outside plan year "
                    f"{PLAN_YEAR_START}..{PLAN_YEAR_END}.",
                    f"{prefix}.plan_termination_date",
                )
            built_lines.append(
                PlanLine(
                    plan_code=code,
                    coverage_level=level,
                    fsa_election_usd=election,
                    plan_effective_date=line_effective_text,
                    plan_termination_date=line_termination_text,
                )
            )
        raw_dependents = dependents if dependents is not None else []
        if not isinstance(raw_dependents, list):
            return _error("INVALID_DEPENDENTS", "dependents must be a list of dependent objects.", "dependents")
        built_dependents: List[Dependent] = []
        reserved: Dict[str, int] = {}
        used_references: List[str] = []
        for index, raw in enumerate(raw_dependents):
            prefix = f"dependents[{index}]"
            if not isinstance(raw, dict):
                return _error("INVALID_DEPENDENT", f"{prefix} must be an object.", prefix)
            full_name = raw.get("full_name")
            if not isinstance(full_name, str) or not full_name.strip():
                return _error("INVALID_DEPENDENT", f"{prefix}.full_name must be a non-empty string.", f"{prefix}.full_name")
            relationship = raw.get("relationship_code")
            if not isinstance(relationship, str) or relationship not in RELATIONSHIP_CODES:
                return _error(
                    "INVALID_RELATIONSHIP_CODE",
                    f"{prefix}.relationship_code {relationship!r} is not one of {', '.join(RELATIONSHIP_CODES)}.",
                    f"{prefix}.relationship_code",
                )
            dob_text = raw.get("date_of_birth")
            if _parse_date(dob_text) is None:
                return _error(
                    "INVALID_DATE",
                    f"{prefix}.date_of_birth must be a YYYY-MM-DD calendar date.",
                    f"{prefix}.date_of_birth",
                )
            covered_from_text = raw.get("covered_from") or coverage_effective_date
            covered_from = _parse_date(covered_from_text)
            if covered_from is None:
                return _error(
                    "INVALID_DATE",
                    f"{prefix}.covered_from must be a YYYY-MM-DD calendar date.",
                    f"{prefix}.covered_from",
                )
            covered_to_text = raw.get("covered_to")
            if covered_to_text is not None:
                covered_to = _parse_date(covered_to_text)
                if covered_to is None:
                    return _error(
                        "INVALID_DATE",
                        f"{prefix}.covered_to must be a YYYY-MM-DD calendar date or null.",
                        f"{prefix}.covered_to",
                    )
                if covered_to < covered_from:
                    return _error(
                        "INVALID_DEPENDENT",
                        f"{prefix}.covered_to {covered_to_text} is before covered_from {covered_from_text}.",
                        f"{prefix}.covered_to",
                    )
            supplied_reference = raw.get("dependent_reference")
            reference: Optional[str] = None
            if supplied_reference is not None:
                if not isinstance(supplied_reference, str) or not supplied_reference.strip():
                    return _error(
                        "INVALID_DEPENDENT_REFERENCE",
                        f"{prefix}.dependent_reference must be a non-empty string when supplied.",
                        f"{prefix}.dependent_reference",
                    )
                if not self._known_dependent_reference(employee_number, supplied_reference):
                    return _error(
                        "UNKNOWN_DEPENDENT_REFERENCE",
                        f"{prefix}.dependent_reference {supplied_reference!r} does not name a dependent in any "
                        f"earlier version of employee {employee_number}; omit it to mint a new reference.",
                        f"{prefix}.dependent_reference",
                    )
                reference = supplied_reference
            else:
                reference = self._existing_dependent_reference(employee_number, full_name, relationship)
            if reference is None:
                reference = self._next_dependent_reference(employee_number, reserved, used_references)
            if reference in used_references:
                return _error(
                    "DUPLICATE_DEPENDENT_REFERENCE",
                    f"{prefix}.dependent_reference {reference} appears more than once in this version; each "
                    f"covered person is listed once.",
                    f"{prefix}.dependent_reference",
                )
            used_references.append(reference)
            built_dependents.append(
                Dependent(
                    dependent_reference=reference,
                    full_name=full_name,
                    relationship_code=relationship,
                    date_of_birth=dob_text,
                    covered_from=covered_from_text,
                    covered_to=covered_to_text,
                )
            )
        if "FSA-DEP" in seen_codes and not any(d.relationship_code == "CHILD" for d in built_dependents):
            return _error(
                "DEPENDENT_REQUIRED_FOR_PLAN",
                "FSA-DEP requires at least one covered CHILD dependent in the same version.",
                "dependents",
            )
        if employee.hire_date:
            hire = _parse_date(employee.hire_date)
            if hire is not None and effective > hire + timedelta(days=90):
                return _error(
                    "WAITING_PERIOD_EXCEEDED",
                    f"coverage_effective_date {coverage_effective_date} is later than hire date "
                    f"{employee.hire_date} + 90 days ({(hire + timedelta(days=90)).isoformat()}).",
                    "coverage_effective_date",
                )
        existing = _chain(self.config, employee_number, plan_year)
        current = _current_version(self.config, employee_number, plan_year)
        if existing:
            if not isinstance(change_reason_code, str) or change_reason_code not in CHANGE_REASON_CODES:
                return _error(
                    "INVALID_CHANGE_REASON",
                    f"change_reason_code is required from the second version onward and must be one of "
                    f"{', '.join(CHANGE_REASON_CODES)}.",
                    "change_reason_code",
                )
            if not isinstance(change_note, str) or not change_note.strip():
                return _error(
                    "MISSING_CHANGE_NOTE",
                    "change_note is required from the second version onward.",
                    "change_note",
                )
            if current is None:
                if supersedes_version_reference is not None:
                    return _error(
                        "SUPERSESSION_CONFLICT",
                        "This chain has no CURRENT version after a void; record without "
                        "supersedes_version_reference.",
                        "supersedes_version_reference",
                    )
            else:
                if supersedes_version_reference != current.coverage_version_reference:
                    return _error(
                        "SUPERSESSION_CONFLICT",
                        f"supersedes_version_reference must equal the chain's CURRENT version "
                        f"{current.coverage_version_reference}; re-read the chain with list_enrollment_versions.",
                        "supersedes_version_reference",
                    )
        else:
            if supersedes_version_reference is not None:
                return _error(
                    "SUPERSESSION_CONFLICT",
                    "The first version of a chain cannot supersede another version.",
                    "supersedes_version_reference",
                )
            if change_reason_code is None:
                change_reason_code = "INITIAL_ENROLLMENT"
            elif not isinstance(change_reason_code, str) or change_reason_code not in CHANGE_REASON_CODES:
                return _error(
                    "INVALID_CHANGE_REASON",
                    f"change_reason_code {change_reason_code!r} is not one of {', '.join(CHANGE_REASON_CODES)}.",
                    "change_reason_code",
                )
        today = self._today()
        if effective > today:
            derived_status = "PENDING"
        elif termination is not None and termination <= today:
            derived_status = "TERMINATED"
        else:
            derived_status = "ACTIVE"
        version_number = (max(v.version_number for v in existing) + 1) if existing else 1
        reference = _version_ref(employee_number, plan_year, version_number)
        while reference in self.config.enrollment_versions:
            version_number += 1
            reference = _version_ref(employee_number, plan_year, version_number)
        stamp = self._now_iso()
        version = EnrollmentVersion(
            coverage_version_reference=reference,
            employee_number=employee_number,
            plan_year=plan_year,
            version_number=version_number,
            coverage_effective_date=coverage_effective_date,
            coverage_termination_date=coverage_termination_date,
            coverage_status=derived_status,
            plan_lines=built_lines,
            dependents=built_dependents,
            change_reason_code=change_reason_code,
            change_note=change_note,
            supersedes_reference=current.coverage_version_reference if current else None,
            superseded_by_reference=None,
            chain_status="CURRENT",
            void_reason_code=None,
            void_note=None,
            recorded_at=stamp,
            recorded_by="enrollment_coordinator",
        )
        if current is not None:
            replaced = current.model_copy(deep=True)
            replaced.chain_status = "SUPERSEDED"
            replaced.superseded_by_reference = reference
            self.config.enrollment_versions[replaced.coverage_version_reference] = replaced
        self.config.enrollment_versions[reference] = version
        for owner, number in reserved.items():
            self.config.dependent_seq[owner] = max(self.config.dependent_seq.get(owner, 0), number)
        return _version_dict(version)

    @tool
    def get_enrollment_version(self, coverage_version_reference: str) -> dict:
        """Resolve one exact coverage_version_reference into its stored snapshot and chain state.

        Args:
            coverage_version_reference: The version to read, e.g. "CV-2481-2026-0001", as quoted by a claim.

        Returns:
            dict: the full immutable version plus version_is_current (true only while chain_status is
            CURRENT) and its supersession and void links. Refuses VERSION_NOT_FOUND or
            INVALID_VERSION_REFERENCE.
        """
        if not isinstance(coverage_version_reference, str):
            return _error(
                "INVALID_VERSION_REFERENCE",
                "coverage_version_reference must be a string shaped CV-<employee_number>-<plan_year>-<4 digits>.",
                "coverage_version_reference",
            )
        parts = coverage_version_reference.split("-")
        if len(parts) != 4 or parts[0] != "CV" or not parts[1].isdigit() or not parts[2].isdigit() or not (
            len(parts[3]) == 4 and parts[3].isdigit()
        ):
            return _error(
                "INVALID_VERSION_REFERENCE",
                f"{coverage_version_reference!r} is not shaped CV-<employee_number>-<plan_year>-<4 digits>.",
                "coverage_version_reference",
            )
        version = self.config.enrollment_versions.get(coverage_version_reference)
        if version is None:
            return _error(
                "VERSION_NOT_FOUND",
                f"No enrollment version exists under reference {coverage_version_reference}.",
                "coverage_version_reference",
            )
        payload = _version_dict(version)
        payload["version_is_current"] = version.chain_status == "CURRENT"
        return payload

    @tool
    def list_enrollment_versions(self, employee_number: str, plan_year: int = PLAN_YEAR) -> dict:
        """List one employee's plan-year version chain newest first with supersession and void links.

        Args:
            employee_number: Whose chain to list, as text.
            plan_year: Plan year of the chain; defaults to 2026.

        Returns:
            dict: employee_number, plan_year, current_coverage_version_reference (null when the chain has no
            CURRENT version after a void) and items newest first, each with version_number, reference, chain
            status, coverage window and status, plan_codes, fsa_election_usd_by_plan, change reason and note,
            links and recorded_at. Refuses EMPLOYEE_NOT_FOUND or INVALID_PLAN_YEAR.
        """
        if not isinstance(plan_year, int) or isinstance(plan_year, bool) or plan_year != PLAN_YEAR:
            return _error("INVALID_PLAN_YEAR", f"plan_year must be {PLAN_YEAR}.", "plan_year")
        if not isinstance(employee_number, str) or employee_number not in self.config.employees:
            return _error("EMPLOYEE_NOT_FOUND", f"No employee is registered under number {employee_number}.", "employee_number")
        current = _current_version(self.config, employee_number, plan_year)
        items = []
        for version in reversed(_chain(self.config, employee_number, plan_year)):
            items.append(
                {
                    "version_number": version.version_number,
                    "coverage_version_reference": version.coverage_version_reference,
                    "chain_status": version.chain_status,
                    "version_is_current": version.chain_status == "CURRENT",
                    "coverage_effective_date": version.coverage_effective_date,
                    "coverage_termination_date": version.coverage_termination_date,
                    "coverage_status": version.coverage_status,
                    "plan_codes": [line.plan_code for line in version.plan_lines],
                    "fsa_election_usd_by_plan": {
                        line.plan_code: line.fsa_election_usd
                        for line in version.plan_lines
                        if line.fsa_election_usd is not None
                    },
                    "change_reason_code": version.change_reason_code,
                    "change_note": version.change_note,
                    "supersedes_reference": version.supersedes_reference,
                    "superseded_by_reference": version.superseded_by_reference,
                    "void_reason_code": version.void_reason_code,
                    "recorded_at": version.recorded_at,
                }
            )
        return {
            "employee_number": employee_number,
            "plan_year": plan_year,
            "current_coverage_version_reference": current.coverage_version_reference if current else None,
            "items": items,
            "total": len(items),
        }

    @tool
    def void_enrollment_version(
        self,
        coverage_version_reference: str,
        void_reason_code: str,
        void_note: str,
    ) -> dict:
        """Retire the CURRENT version of a chain that was recorded wholly in error.

        The version becomes VOID and, when it superseded an earlier version, that earlier version is restored
        as CURRENT so the standing read reverts to it; with no prior version the chain has no CURRENT version.
        The employee_number is never edited; the corrected enrollment is recorded as a fresh version on the
        right employee_number.

        Args:
            coverage_version_reference: The CURRENT version to retire, e.g. "CV-2482-2026-0001".
            void_reason_code: ADMIN_ERROR or CORRECTION.
            void_note: Explanation of why the version is void; stored and readable afterward.

        Returns:
            dict: the voided version's reference, employee_number, plan_year, version_number, chain_status
            VOID, void fields, superseded_by_reference and current_coverage_version_reference (null when the
            chain is now empty). Refuses VERSION_NOT_FOUND, VERSION_NOT_CURRENT, INVALID_VOID_REASON or
            MISSING_VOID_NOTE.
        """
        version = (
            self.config.enrollment_versions.get(coverage_version_reference)
            if isinstance(coverage_version_reference, str)
            else None
        )
        if version is None:
            return _error(
                "VERSION_NOT_FOUND",
                f"No enrollment version exists under reference {coverage_version_reference}.",
                "coverage_version_reference",
            )
        if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASON_CODES:
            return _error(
                "INVALID_VOID_REASON",
                f"void_reason_code must be one of {', '.join(VOID_REASON_CODES)}.",
                "void_reason_code",
            )
        if not isinstance(void_note, str) or not void_note.strip():
            return _error("MISSING_VOID_NOTE", "void_note is required and must not be blank.", "void_note")
        if version.chain_status != "CURRENT":
            return _error(
                "VERSION_NOT_CURRENT",
                f"Only the CURRENT version of a chain may be voided; {version.coverage_version_reference} is "
                f"{version.chain_status}.",
                "coverage_version_reference",
            )
        voided = version.model_copy(deep=True)
        voided.chain_status = "VOID"
        voided.superseded_by_reference = None
        voided.void_reason_code = void_reason_code
        voided.void_note = void_note
        self.config.enrollment_versions[voided.coverage_version_reference] = voided
        restored: Optional[EnrollmentVersion] = None
        if version.supersedes_reference:
            prior = self.config.enrollment_versions.get(version.supersedes_reference)
            if prior is not None and prior.chain_status == "SUPERSEDED":
                restored = prior.model_copy(deep=True)
                restored.chain_status = "CURRENT"
                restored.superseded_by_reference = None
                self.config.enrollment_versions[restored.coverage_version_reference] = restored
        return {
            "coverage_version_reference": voided.coverage_version_reference,
            "employee_number": voided.employee_number,
            "plan_year": voided.plan_year,
            "version_number": voided.version_number,
            "chain_status": voided.chain_status,
            "void_reason_code": voided.void_reason_code,
            "void_note": voided.void_note,
            "superseded_by_reference": voided.superseded_by_reference,
            "current_coverage_version_reference": restored.coverage_version_reference if restored else None,
        }

    # -- the handoff read ---------------------------------------------------------

    def _plans_payload(self, version: EnrollmentVersion, service: date, covered_dependents: List[dict]) -> List[dict]:
        rows = []
        for line in version.plan_lines:
            catalog = _plan_entry(line.plan_code) or {}
            rows.append(
                {
                    "plan_code": line.plan_code,
                    "status_on_service_date": _status_on_date(version, line, service),
                    "plan_effective_date": line.plan_effective_date,
                    "plan_termination_date": line.plan_termination_date,
                    "fsa_election_usd": line.fsa_election_usd,
                    "covered_dependent_count": len(covered_dependents) if catalog.get("dependents_allowed") else 0,
                }
            )
        return rows

    @tool
    def read_eligibility_standing(
        self,
        employee_number: str,
        service_date: str,
        plan_code: Optional[str] = None,
        pinned_coverage_version_reference: Optional[str] = None,
    ) -> dict:
        """Answer coverage standing for an employee number and service date, and check a claim's pin.

        Read-only. Answers from the CURRENT version of the plan-year chain and derives each plan's status from
        the coverage window against the service date, never from the stored coverage_status or from today.
        The reported fsa_election_usd is the annual election as recorded, never prorated.

        Args:
            employee_number: The subscriber whose standing is requested, as text (opening case "2481").
            service_date: America/New_York calendar date the service was incurred, YYYY-MM-DD (opening case
                "2026-06-29") — not the billed or paid date.
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP to restrict the verdict to one plan; omit to evaluate
                every enrolled plan.
            pinned_coverage_version_reference: A coverage_version_reference a claim already pinned, e.g.
                "CV-2481-2026-0001"; when supplied the response adds a pinned_version block reporting whether
                that exact version is still current and still supports the verdict. Omit for a plain read.

        Returns:
            dict: coverage_version_reference, version_number, version_is_current, coverage window and status,
            plans (plan_code, status_on_service_date, election, dependent count), covered_dependents,
            eligible_for_service_date, reason_codes, prospective, read_at and, when a pin was quoted,
            pinned_version. Refuses EMPLOYEE_NOT_FOUND, INVALID_DATE, INVALID_PLAN_CODE, VERSION_NOT_FOUND or
            PINNED_VERSION_EMPLOYEE_MISMATCH.
        """
        if not isinstance(employee_number, str) or employee_number not in self.config.employees:
            return _error(
                "EMPLOYEE_NOT_FOUND",
                f"No employee is registered under number {employee_number}.",
                "employee_number",
            )
        service = _parse_date(service_date)
        if service is None:
            return _error(
                "INVALID_DATE",
                "service_date must be an America/New_York calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if plan_code is not None and (not isinstance(plan_code, str) or plan_code not in PLAN_CODES):
            return _error(
                "INVALID_PLAN_CODE",
                f"plan_code {plan_code!r} is not one of {', '.join(PLAN_CODES)}.",
                "plan_code",
            )
        pinned: Optional[EnrollmentVersion] = None
        if pinned_coverage_version_reference is not None:
            if not isinstance(pinned_coverage_version_reference, str):
                return _error(
                    "VERSION_NOT_FOUND",
                    "pinned_coverage_version_reference must be a coverage version reference string.",
                    "pinned_coverage_version_reference",
                )
            pinned = self.config.enrollment_versions.get(pinned_coverage_version_reference)
            if pinned is None:
                return _error(
                    "VERSION_NOT_FOUND",
                    f"No enrollment version exists under reference {pinned_coverage_version_reference}.",
                    "pinned_coverage_version_reference",
                )
            if pinned.employee_number != employee_number:
                return _error(
                    "PINNED_VERSION_EMPLOYEE_MISMATCH",
                    f"Pinned reference {pinned.coverage_version_reference} belongs to employee "
                    f"{pinned.employee_number}, not {employee_number}.",
                    "pinned_coverage_version_reference",
                )
        year_start = _parse_date(PLAN_YEAR_START)
        year_end = _parse_date(PLAN_YEAR_END)
        inside_year = year_start <= service <= year_end
        prospective = service > self._today()
        current = _current_version(self.config, employee_number, PLAN_YEAR)
        read_at = self._now_iso()
        if current is None:
            payload = {
                "employee_number": employee_number,
                "service_date": service_date,
                "plan_year": PLAN_YEAR,
                "requested_plan_code": plan_code,
                "coverage_version_reference": None,
                "version_number": None,
                "version_is_current": False,
                "coverage_effective_date": None,
                "coverage_termination_date": None,
                "coverage_status": None,
                "plans": [],
                "covered_dependents": [],
                "eligible_for_service_date": False,
                "reason_codes": ["NO_ENROLLMENT"] + (["PROSPECTIVE_SERVICE_DATE"] if prospective else []),
                "prospective": prospective,
                "read_at": read_at,
            }
        else:
            covered = _dependents_on_date(current, service)
            plans = self._plans_payload(current, service, covered)
            reasons: List[str] = []
            if not inside_year:
                reasons.append("SERVICE_DATE_OUTSIDE_PLAN_YEAR")
            if prospective:
                reasons.append("PROSPECTIVE_SERVICE_DATE")
            scoped = [row for row in plans if plan_code is None or row["plan_code"] == plan_code]
            if plan_code is not None and not scoped:
                reasons.append("PLAN_NOT_ENROLLED")
            for row in scoped:
                if row["status_on_service_date"] == "PENDING":
                    reasons.append("SERVICE_DATE_BEFORE_EFFECTIVE")
                elif row["status_on_service_date"] == "TERMINATED":
                    reasons.append("SERVICE_DATE_AFTER_TERMINATION")
            ordered: List[str] = []
            for code in (
                "SERVICE_DATE_OUTSIDE_PLAN_YEAR",
                "PLAN_NOT_ENROLLED",
                "SERVICE_DATE_BEFORE_EFFECTIVE",
                "SERVICE_DATE_AFTER_TERMINATION",
                "PROSPECTIVE_SERVICE_DATE",
            ):
                if code in reasons and code not in ordered:
                    ordered.append(code)
            eligible = bool(scoped) and inside_year and all(
                row["status_on_service_date"] == "ACTIVE" for row in scoped
            )
            payload = {
                "employee_number": employee_number,
                "service_date": service_date,
                "plan_year": PLAN_YEAR,
                "requested_plan_code": plan_code,
                "coverage_version_reference": current.coverage_version_reference,
                "version_number": current.version_number,
                "version_is_current": current.chain_status == "CURRENT",
                "coverage_effective_date": current.coverage_effective_date,
                "coverage_termination_date": current.coverage_termination_date,
                "coverage_status": current.coverage_status,
                "plans": scoped,
                "covered_dependents": covered,
                "eligible_for_service_date": eligible,
                "reason_codes": ordered,
                "prospective": prospective,
                "read_at": read_at,
            }
        if pinned is not None:
            pinned_plans = [
                {
                    "plan_code": row["plan_code"],
                    "status_on_service_date": row["status_on_service_date"],
                    "fsa_election_usd": row["fsa_election_usd"],
                }
                for row in self._plans_payload(pinned, service, _dependents_on_date(pinned, service))
            ]
            pinned_scoped = [row for row in pinned_plans if plan_code is None or row["plan_code"] == plan_code]
            pinned_eligible = bool(pinned_scoped) and inside_year and all(
                row["status_on_service_date"] == "ACTIVE" for row in pinned_scoped
            )
            payload["pinned_version"] = {
                "coverage_version_reference": pinned.coverage_version_reference,
                "version_number": pinned.version_number,
                "chain_status": pinned.chain_status,
                "version_is_current": pinned.chain_status == "CURRENT",
                "plans": pinned_scoped,
                "still_supports_verdict": pinned_eligible == payload["eligible_for_service_date"],
            }
        return payload

    def validate_authoring(self, before: dict, after: dict, mode: str) -> None:
        """Check domain invariants of an authored state before the host installs it."""
        employees = after.get("employees") or {}
        versions = after.get("enrollment_versions") or {}
        revisions = after.get("revisions") or []
        currents: Dict[tuple, int] = {}
        chain_numbers: Dict[tuple, List[int]] = {}
        for key, raw in versions.items():
            reference = raw.get("coverage_version_reference")
            employee_number = raw.get("employee_number")
            plan_year = raw.get("plan_year")
            if reference != key:
                raise ValueError(
                    f"enrollment version {key}: coverage_version_reference must equal the record key "
                    f"{reference!r}; accepted value is the key itself."
                )
            if employee_number not in employees:
                raise ValueError(
                    f"enrollment version {key}: employee_number {employee_number!r} is not registered; "
                    f"register the employee first or use one of {sorted(employees)}."
                )
            if plan_year != PLAN_YEAR:
                raise ValueError(
                    f"enrollment version {key}: plan_year {plan_year!r} is not configured; accepted value is "
                    f"{PLAN_YEAR}."
                )
            version_number = raw.get("version_number")
            expected = _version_ref(str(employee_number), PLAN_YEAR, version_number if isinstance(version_number, int) else 0)
            if reference != expected:
                raise ValueError(
                    f"enrollment version {key}: reference must follow CV-<employee_number>-<plan_year>-<4 digits>, "
                    f"e.g. {expected}."
                )
            chain_key = (employee_number, plan_year)
            chain_numbers.setdefault(chain_key, []).append(version_number)
            if raw.get("chain_status") == "CURRENT":
                currents[chain_key] = currents.get(chain_key, 0) + 1
            seen_codes: List[str] = []
            for index, line in enumerate(raw.get("plan_lines") or []):
                code = line.get("plan_code")
                catalog = _plan_entry(code) if isinstance(code, str) else None
                if catalog is None:
                    raise ValueError(
                        f"enrollment version {key}: plan_lines[{index}].plan_code {code!r} is not in the plan "
                        f"catalog {PLAN_CODES}."
                    )
                if code in seen_codes:
                    raise ValueError(
                        f"enrollment version {key}: plan_code {code} appears twice; a version holds at most one "
                        f"line per plan."
                    )
                seen_codes.append(code)
                election = line.get("fsa_election_usd")
                if catalog["election_required"] and election is None:
                    raise ValueError(
                        f"enrollment version {key}: plan_lines[{index}].fsa_election_usd is required for {code}; "
                        f"supply the annual election in USD."
                    )
                if not catalog["election_required"] and election is not None:
                    raise ValueError(
                        f"enrollment version {key}: plan_lines[{index}].fsa_election_usd must be null for {code}; "
                        f"only FSA plans carry an election."
                    )
            seen_dependents: List[str] = []
            for index, dependent in enumerate(raw.get("dependents") or []):
                dep_reference = dependent.get("dependent_reference")
                if not isinstance(dep_reference, str) or not dep_reference.strip():
                    raise ValueError(
                        f"enrollment version {key}: dependents[{index}].dependent_reference must be a non-empty "
                        f"string such as DEP-<employee_number>-0001."
                    )
                if dep_reference in seen_dependents:
                    raise ValueError(
                        f"enrollment version {key}: dependent_reference {dep_reference} appears twice; each "
                        f"covered person is listed once per version."
                    )
                seen_dependents.append(dep_reference)
            for link in ("supersedes_reference", "superseded_by_reference"):
                target = raw.get(link)
                if target is not None and target not in versions:
                    raise ValueError(
                        f"enrollment version {key}: {link} {target!r} does not resolve to a stored version."
                    )
        for chain_key, count in currents.items():
            if count > 1:
                raise ValueError(
                    f"employee {chain_key[0]} plan year {chain_key[1]}: {count} versions are CURRENT; exactly "
                    f"one version per chain may be CURRENT (use supersession or void instead of editing)."
                )
        for chain_key, numbers in chain_numbers.items():
            if len(numbers) != len(set(numbers)):
                raise ValueError(
                    f"employee {chain_key[0]} plan year {chain_key[1]}: version_number values {sorted(numbers)} "
                    f"repeat; each version in a chain needs a distinct number."
                )
        revision_numbers: Dict[str, List[int]] = {}
        for index, revision in enumerate(revisions):
            employee_number = revision.get("employee_number")
            if employee_number not in employees:
                raise ValueError(
                    f"revision[{index}]: employee_number {employee_number!r} is not registered; revisions must "
                    f"reference an existing employee."
                )
            revision_numbers.setdefault(employee_number, []).append(revision.get("revision_number"))
        for employee_number, numbers in revision_numbers.items():
            if len(numbers) != len(set(numbers)):
                raise ValueError(
                    f"employee {employee_number}: revision_number values {sorted(numbers)} repeat; each revision "
                    f"needs a distinct number."
                )
        for employee_number, sequence in (after.get("dependent_seq") or {}).items():
            if employee_number not in employees:
                raise ValueError(
                    f"dependent_seq: employee {employee_number!r} is not registered; dependent counters must "
                    f"reference an existing employee."
                )
            if not isinstance(sequence, int) or sequence < 0:
                raise ValueError(
                    f"dependent_seq[{employee_number}]: {sequence!r} is not a non-negative integer."
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain check of an authored state; raises ValueError naming the record and field."""
    CoverageBook.validate_authoring(None, before, after, mode)


TOOL_CLASS = CoverageBook
