"""HRRecords -- authoritative HR system of record for one company.

The environment owns employee identity, employment status, manager relationship,
team placement and ``employee_id``.  It is modelled on the Personio Personnel Data
API (v1 envelopes), BambooHR field/table semantics (effective-dated
``employmentStatus`` / ``jobInfo`` rows) and Workday supervisory-organisation teams,
with Paylocity status codes for the lifecycle state machine.

It never owns access requests, approval decisions or account grants: the only bridge
to downstream systems is ``get_employee_handoff``.
"""

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants / controlled vocabulary
# ---------------------------------------------------------------------------

DEFAULT_TIME = "2026-08-03T09:00:00Z"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
EMPLOYEE_ID_PATTERN = r"^[0-9]{4,9}$"
TEAM_ID_PATTERN = r"^[0-9]{4,8}$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

STATUS_VALUES = ["onboarding", "active", "leave", "inactive"]
GENDER_VALUES = ["male", "female", "diverse"]
EMPLOYMENT_TYPE_VALUES = [
    "permanent",
    "fixed-term",
    "intern",
    "working_student",
    "temporary",
    "seasonal",
    "contractor",
    "external",
]
DEPARTMENT_VALUES = [
    "Customer Support",
    "Engineering",
    "Product",
    "Design",
    "Data & Analytics",
    "Sales",
    "Marketing",
    "People & Workplace",
    "Recruiting",
    "Finance",
    "Legal",
    "IT",
    "Security",
    "Operations",
    "Executive",
]
LOCATION_VALUES = [
    "Munich",
    "Berlin",
    "London",
    "Dublin",
    "Madrid",
    "Barcelona",
    "Lisbon",
    "Amsterdam",
    "New York",
    "Austin",
    "San Francisco",
    "Remote (US)",
]
COST_CENTER_VALUES = [
    "CC-1001 People & Workplace",
    "CC-1002 Recruiting",
    "CC-2001 Engineering \u2014 Platform",
    "CC-2002 Engineering \u2014 Product",
    "CC-2003 Data & Analytics",
    "CC-3001 Product",
    "CC-3002 Design",
    "CC-4001 Sales",
    "CC-4002 Marketing",
    "CC-5001 Finance",
    "CC-5002 Legal",
    "CC-5003 IT & Security",
]
TERMINATION_TYPE_VALUES = [
    "Death",
    "Resignation (Voluntary)",
    "Termination (Involuntary)",
    "End of Contract",
    "Retirement",
]
TERMINATION_REASON_VALUES = [
    "Attendance",
    "End of Season",
    "Other employment",
    "Performance",
    "Relocation",
    "Voluntary resignation",
    "Better opportunity",
    "Career change",
    "Personal reasons",
    "Health reasons",
    "Retirement",
    "Contract ended",
    "Redundancy / Layoff",
    "Misconduct",
    "Mutual agreement",
    "Death",
]
REHIRE_ELIGIBILITY_VALUES = ["Yes", "No", "Upon review"]
REGRETTABLE_VALUES = ["Regrettable", "Non-Regrettable"]
EEO_CATEGORY_VALUES = [
    ("1.1", "Executive/Senior Level Officials and Managers"),
    ("1.2", "First/Mid Level Officials and Managers"),
    ("2", "Professionals"),
    ("3", "Technicians"),
    ("4", "Sales Workers"),
    ("5", "Administrative Support Workers"),
    ("6", "Craft Workers"),
    ("7", "Operatives"),
    ("8", "Laborers and Helpers"),
    ("9", "Service Workers"),
]
TIMEZONE_VALUES = [
    "Europe/Berlin",
    "Europe/Dublin",
    "Europe/London",
    "Europe/Madrid",
    "Europe/Amsterdam",
    "Europe/Lisbon",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
]

FALLBACK_REFERENCE_KEYS = {
    "departments": DEPARTMENT_VALUES,
    "locations": LOCATION_VALUES,
    "cost_centers": COST_CENTER_VALUES,
    "employment_types": EMPLOYMENT_TYPE_VALUES,
    "employee_statuses": STATUS_VALUES,
    "termination_types": TERMINATION_TYPE_VALUES,
    "termination_reasons": TERMINATION_REASON_VALUES,
    "termination_rehire_eligibility": REHIRE_ELIGIBILITY_VALUES,
    "termination_regrettable": REGRETTABLE_VALUES,
    "genders": GENDER_VALUES,
    "timezones": TIMEZONE_VALUES,
}

# ---------------------------------------------------------------------------
# Database schema (Pydantic v2)
# ---------------------------------------------------------------------------


class Employee(BaseModel):
    """Authoritative employee master record; the record handed off downstream."""

    employee_id: str = Field(
        ...,
        pattern=EMPLOYEE_ID_PATTERN,
        description="Read-only, system-assigned unique id of 4 to 9 digits; the authoritative id handed downstream.",
    )
    first_name: str = Field(..., min_length=1, max_length=100, description="Given name.")
    last_name: str = Field(..., min_length=1, max_length=100, description="Family name.")
    preferred_name: Optional[str] = Field(
        default=None, max_length=100, description="Display name; null when unset."
    )
    email: str = Field(
        ...,
        pattern=EMAIL_PATTERN,
        description="Unique work email; required at creation and immutable afterwards.",
    )
    gender: Optional[str] = Field(
        default=None, description="One of male | female | diverse; null when unset."
    )
    status: str = Field(
        default="onboarding",
        description="Employment status: onboarding | active | leave | inactive.",
    )
    hire_date: str = Field(
        ...,
        pattern=DATE_PATTERN,
        description="Current hire date YYYY-MM-DD; reset to the rehire date when the employee returns.",
    )
    original_hire_date: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Read-only date of first hire; preserved across rehire.",
    )
    termination_date: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Termination date; set to the effective date when status becomes inactive.",
    )
    termination_type: Optional[str] = Field(
        default=None, description="Termination type; only meaningful while inactive."
    )
    termination_reason: Optional[str] = Field(
        default=None, description="Key of the termination_reasons table; only meaningful while inactive."
    )
    termination_regrettable: Optional[str] = Field(
        default=None,
        description="Regrettable | Non-Regrettable; only valid for Resignation (Voluntary).",
    )
    termination_rehire_eligible: Optional[str] = Field(
        default=None, description="Yes | No | Upon review; only meaningful while inactive."
    )
    position: Optional[str] = Field(default=None, max_length=120, description="Job title.")
    employment_type: Optional[str] = Field(
        default=None, description="Key of the employment_types reference table."
    )
    weekly_working_hours: float = Field(
        default=40.0, ge=0.0, le=60.0, description="Contracted weekly hours, 0 to 60."
    )
    team_id: Optional[str] = Field(
        default=None, description="Foreign key to Team; null when the employee is on no team."
    )
    department: Optional[str] = Field(
        default=None,
        description="Predefined department name; cleared when the employee leaves all teams.",
    )
    location: Optional[str] = Field(default=None, description="Predefined workplace name.")
    supervisor_id: Optional[str] = Field(
        default=None,
        description="Foreign key to the managing Employee; this is the manager_id handed downstream.",
    )
    created_at: str = Field(default=DEFAULT_TIME, description="Read-only creation timestamp.")
    last_modified_at: str = Field(
        default=DEFAULT_TIME,
        description="Read-only timestamp bumped on every successful write; the cursor for list_employee_changes.",
    )
    changed_fields: List[str] = Field(
        default_factory=list,
        description="Field names touched by the most recent successful write; basis for changed_fields[] in list_employee_changes.",
    )


class Team(BaseModel):
    """First-class organisational unit employees are placed into."""

    team_id: str = Field(
        ...,
        pattern=TEAM_ID_PATTERN,
        description="Read-only unique team identifier of 4 to 8 digits.",
    )
    name: str = Field(
        ..., min_length=1, max_length=120, description="Team name, unique within its department."
    )
    department: str = Field(..., description="Owning predefined department name.")
    parent_team_id: Optional[str] = Field(
        default=None,
        description="Foreign key to a parent Team; null for a root team and never part of an ancestor cycle.",
    )
    location: Optional[str] = Field(
        default=None, description="Primary workplace key from the locations table."
    )
    cost_center: Optional[str] = Field(
        default=None, description="Cost-centre key from the cost_centers table."
    )
    member_count: int = Field(
        default=0, ge=0, description="Read-only derived count of employees whose team_id is this team."
    )
    created_at: str = Field(default=DEFAULT_TIME, description="Read-only creation timestamp.")
    last_modified_at: str = Field(
        default=DEFAULT_TIME, description="Read-only timestamp bumped on every successful write."
    )


class EmploymentStatusHistory(BaseModel):
    """Append-only, effective-dated employment-status transition row."""

    row_id: str = Field(..., description="Read-only table-row identifier.")
    employee_id: str = Field(..., description="Owner employee foreign key.")
    date: str = Field(..., pattern=DATE_PATTERN, description="Effective date YYYY-MM-DD of the new status.")
    employment_status: str = Field(
        ..., description="The new status: onboarding | active | leave | inactive."
    )
    termination_type: Optional[str] = Field(
        default=None, description="Termination type captured on the transition; null otherwise."
    )
    termination_reason: Optional[str] = Field(
        default=None, description="Termination reason key captured on the transition; null otherwise."
    )
    termination_rehire_eligible: Optional[str] = Field(
        default=None, description="Rehire eligibility captured on the transition; null otherwise."
    )
    termination_regrettable: Optional[str] = Field(
        default=None, description="Regrettable flag captured for a voluntary resignation; null otherwise."
    )
    comment: Optional[str] = Field(default=None, max_length=500, description="Free-text note.")
    recorded_at: str = Field(
        default=DEFAULT_TIME, description="Read-only write timestamp, distinct from the effective date."
    )


class JobHistory(BaseModel):
    """Append-only, effective-dated row describing role and organisational placement."""

    row_id: str = Field(..., description="Read-only table-row identifier.")
    employee_id: str = Field(..., description="Owner employee foreign key.")
    date: str = Field(..., pattern=DATE_PATTERN, description="Effective date YYYY-MM-DD of the change.")
    position: Optional[str] = Field(default=None, max_length=120, description="Job title at this date.")
    team_id: Optional[str] = Field(default=None, description="Team at this date.")
    department: Optional[str] = Field(default=None, description="Department at this date.")
    location: Optional[str] = Field(default=None, description="Workplace at this date.")
    supervisor_id: Optional[str] = Field(default=None, description="Manager at this date.")
    employment_type: Optional[str] = Field(default=None, description="Employment type at this date.")
    weekly_working_hours: float = Field(
        default=40.0, ge=0.0, le=60.0, description="Contracted weekly hours at this date."
    )
    comment: Optional[str] = Field(default=None, max_length=500, description="Free-text note.")
    recorded_at: str = Field(default=DEFAULT_TIME, description="Read-only write timestamp.")


class ReferenceEntry(BaseModel):
    """One entry of the predefined controlled vocabulary."""

    resource: str = Field(..., description="Reference table the entry belongs to.")
    key: str = Field(..., description="Machine key accepted by write parameters.")
    label: str = Field(..., description="Human-readable label.")
    type: Optional[str] = Field(
        default=None, description="Applicable to employee_statuses: active | leave | terminated."
    )
    paylocity_code: Optional[str] = Field(
        default=None, description="Applicable to employee_statuses: standard Paylocity code such as A, T, L."
    )


def default_reference_data() -> Dict[str, List[ReferenceEntry]]:
    """Build the predefined controlled vocabulary shipped with the environment."""

    def entries(resource: str, keys: List[str]) -> List[ReferenceEntry]:
        return [ReferenceEntry(resource=resource, key=key, label=key) for key in keys]

    def pairs(resource: str, values: List[tuple]) -> List[ReferenceEntry]:
        return [
            ReferenceEntry(resource=resource, key=key, label=label) for key, label in values
        ]

    statuses = [
        ReferenceEntry(
            resource="employee_statuses", key="onboarding", label="Onboarding", type="active"
        ),
        ReferenceEntry(
            resource="employee_statuses",
            key="active",
            label="Active",
            type="active",
            paylocity_code="A",
        ),
        ReferenceEntry(
            resource="employee_statuses",
            key="leave",
            label="Leave of absence",
            type="leave",
            paylocity_code="L",
        ),
        ReferenceEntry(
            resource="employee_statuses",
            key="inactive",
            label="Inactive / Terminated",
            type="terminated",
            paylocity_code="T",
        ),
    ]
    return {
        "employee_statuses": statuses,
        "termination_types": entries("termination_types", TERMINATION_TYPE_VALUES),
        "termination_reasons": entries("termination_reasons", TERMINATION_REASON_VALUES),
        "termination_rehire_eligibility": entries(
            "termination_rehire_eligibility", REHIRE_ELIGIBILITY_VALUES
        ),
        "termination_regrettable": entries("termination_regrettable", REGRETTABLE_VALUES),
        "genders": entries("genders", GENDER_VALUES),
        "employment_types": entries("employment_types", EMPLOYMENT_TYPE_VALUES),
        "departments": entries("departments", DEPARTMENT_VALUES),
        "locations": entries("locations", LOCATION_VALUES),
        "cost_centers": entries("cost_centers", COST_CENTER_VALUES),
        "eeo_categories": pairs("eeo_categories", EEO_CATEGORY_VALUES),
        "timezones": entries("timezones", TIMEZONE_VALUES),
    }


class HRRecordsState(BaseModel):
    """Complete HRRecords state: every record collection is keyed by id."""

    current_time: str = Field(
        default=DEFAULT_TIME,
        description="Current time as an ISO-8601 string; tools stamp new records with it.",
    )
    next_employee_id: int = Field(
        default=10000, ge=1000, description="Next numeric employee id to assign."
    )
    next_team_id: int = Field(default=5000, ge=1000, description="Next numeric team id to assign.")
    next_history_row_id: int = Field(
        default=1000, ge=1, description="Next employment-status history row id to assign."
    )
    next_job_row_id: int = Field(
        default=1000, ge=1, description="Next job history row id to assign."
    )
    employees: Dict[str, Employee] = Field(
        default_factory=dict, description="Employee master records keyed by employee_id."
    )
    teams: Dict[str, Team] = Field(default_factory=dict, description="Teams keyed by team_id.")
    employment_status_history: Dict[str, EmploymentStatusHistory] = Field(
        default_factory=dict,
        description="Append-only employment-status history rows keyed by row_id.",
    )
    job_history: Dict[str, JobHistory] = Field(
        default_factory=dict, description="Append-only job/placement history rows keyed by row_id."
    )
    reference_data: Dict[str, List[ReferenceEntry]] = Field(
        default_factory=default_reference_data,
        description="Controlled vocabulary per reference table.",
    )


DATABASE_SCHEMA = [
    Employee,
    Team,
    EmploymentStatusHistory,
    JobHistory,
    ReferenceEntry,
    HRRecordsState,
]

# ---------------------------------------------------------------------------
# Authoring policy / validator
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/employees",
        "/teams",
        "/employment_status_history",
        "/job_history",
        "/reference_data",
    ],
    "advance": [
        "/current_time",
        "/employment_status_history",
        "/job_history",
    ],
    "protected": [
        "/next_employee_id",
        "/next_team_id",
        "/next_history_row_id",
        "/next_job_row_id",
        "/employees/*/employee_id",
        "/employees/*/email",
        "/employees/*/created_at",
        "/employees/*/original_hire_date",
        "/teams/*/team_id",
        "/teams/*/member_count",
        "/teams/*/created_at",
    ],
    "collections": {
        "/employees": {"key": "employee_id", "counter": "/next_employee_id"},
        "/teams": {"key": "team_id", "counter": "/next_team_id"},
        "/employment_status_history": {"key": "row_id", "counter": "/next_history_row_id"},
        "/job_history": {"key": "row_id", "counter": "/next_job_row_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants of an authored HRRecords state transition.

    Args:
        before: State dump before the authored edit.
        after: State dump after the authored edit.
        mode: Authoring mode; "seed" may rewrite fixture history, every other mode is
            treated as strict (committed history rows are immutable and append-only).

    Returns:
        None.  Raises ValueError for broken references, conflicting identities,
        reporting/team cycles, incomplete domain effects or rewritten committed history.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring states must be dictionaries")
    lenient = mode == "seed"

    employees = after.get("employees") or {}
    teams = after.get("teams") or {}
    status_rows = after.get("employment_status_history") or {}
    job_rows = after.get("job_history") or {}
    reference = after.get("reference_data") or {}

    employee_pattern = re.compile(EMPLOYEE_ID_PATTERN)
    team_pattern = re.compile(TEAM_ID_PATTERN)
    date_pattern = re.compile(DATE_PATTERN)

    def allowed(resource: str) -> List[str]:
        table = reference.get(resource) or []
        keys = [entry.get("key") for entry in table if isinstance(entry, dict)]
        if keys:
            return keys
        return FALLBACK_REFERENCE_KEYS.get(resource, [])

    departments = allowed("departments")
    locations = allowed("locations")
    employment_types = allowed("employment_types")
    genders = allowed("genders")
    termination_types = allowed("termination_types")
    termination_reasons = allowed("termination_reasons")
    rehire_values = allowed("termination_rehire_eligibility")
    regrettable_values = allowed("termination_regrettable")

    def must_be_dict(value: dict, what: str) -> None:
        if not isinstance(value, dict):
            raise ValueError("%s must be a dictionary" % what)

    # -- collection key / identifier integrity -----------------------------
    for key, employee in employees.items():
        must_be_dict(employee, "employee %s" % key)
        if employee.get("employee_id") != key:
            raise ValueError(
                "employee key %s does not match employee_id %s" % (key, employee.get("employee_id"))
            )
        if not employee_pattern.match(str(key)):
            raise ValueError("employee_id %s must be 4 to 9 digits" % key)

    for key, team in teams.items():
        must_be_dict(team, "team %s" % key)
        if team.get("team_id") != key:
            raise ValueError("team key %s does not match team_id %s" % (key, team.get("team_id")))
        if not team_pattern.match(str(key)):
            raise ValueError("team_id %s must be 4 to 8 digits" % key)

    # -- conflicting identity copies ---------------------------------------
    seen_emails: Dict[str, str] = {}
    for key, employee in employees.items():
        email = employee.get("email")
        if not isinstance(email, str) or not re.match(EMAIL_PATTERN, email):
            raise ValueError("employee %s has an invalid email %r" % (key, email))
        if email in seen_emails:
            raise ValueError(
                "email %s is used by both %s and %s" % (email, seen_emails[email], key)
            )
        seen_emails[email] = key

    # -- reference links and link cycles -----------------------------------
    for key, employee in employees.items():
        supervisor_id = employee.get("supervisor_id")
        if supervisor_id is not None:
            if supervisor_id not in employees:
                raise ValueError("employee %s references unknown supervisor %s" % (key, supervisor_id))
            if supervisor_id == key:
                raise ValueError("employee %s cannot be its own supervisor" % key)
        team_id = employee.get("team_id")
        if team_id is not None and team_id not in teams:
            raise ValueError("employee %s references unknown team %s" % (key, team_id))
        department = employee.get("department")
        if department is not None and department not in departments:
            raise ValueError("employee %s references undefined department %s" % (key, department))
        location = employee.get("location")
        if location is not None and location not in locations:
            raise ValueError("employee %s references undefined location %s" % (key, location))
        employment_type = employee.get("employment_type")
        if employment_type is not None and employment_type not in employment_types:
            raise ValueError(
                "employee %s references undefined employment type %s" % (key, employment_type)
            )
        gender = employee.get("gender")
        if gender is not None and gender not in genders:
            raise ValueError("employee %s references undefined gender %s" % (key, gender))
        status = employee.get("status")
        if status not in STATUS_VALUES:
            raise ValueError("employee %s has an unknown status %r" % (key, status))
        if status == "inactive" and not employee.get("termination_date"):
            raise ValueError("employee %s is inactive without a termination_date" % key)
        termination_type = employee.get("termination_type")
        if termination_type is not None and termination_type not in termination_types:
            raise ValueError(
                "employee %s references unknown termination type %s" % (key, termination_type)
            )
        termination_reason = employee.get("termination_reason")
        if termination_reason is not None and termination_reason not in termination_reasons:
            raise ValueError(
                "employee %s references unknown termination reason %s" % (key, termination_reason)
            )
        rehire = employee.get("termination_rehire_eligible")
        if rehire is not None and rehire not in rehire_values:
            raise ValueError("employee %s references unknown rehire eligibility %s" % (key, rehire))
        regrettable = employee.get("termination_regrettable")
        if regrettable is not None and regrettable not in regrettable_values:
            raise ValueError("employee %s references unknown regrettable value %s" % (key, regrettable))

    for key in employees:
        visited: List[str] = []
        current: Optional[str] = key
        while current is not None:
            if current in visited:
                raise ValueError("reporting cycle detected through employee %s" % key)
            visited.append(current)
            row = employees.get(current)
            if row is None:
                raise ValueError("employee %s references unknown supervisor %s" % (key, current))
            current = row.get("supervisor_id")

    for key, team in teams.items():
        parent = team.get("parent_team_id")
        if parent is not None:
            if parent not in teams:
                raise ValueError("team %s references unknown parent team %s" % (key, parent))
            if parent == key:
                raise ValueError("team %s cannot be its own parent" % key)
        department = team.get("department")
        if department not in departments:
            raise ValueError("team %s references undefined department %s" % (key, department))
        location = team.get("location")
        if location is not None and location not in locations:
            raise ValueError("team %s references undefined location %s" % (key, location))

    for key in teams:
        visited = []
        current = key
        while current is not None:
            if current in visited:
                raise ValueError("team hierarchy cycle detected through team %s" % key)
            visited.append(current)
            row = teams.get(current)
            if row is None:
                raise ValueError("team %s references unknown parent team %s" % (key, current))
            current = row.get("parent_team_id")

    # -- history linkage ----------------------------------------------------
    for key, row in status_rows.items():
        must_be_dict(row, "status history row %s" % key)
        if row.get("row_id") != key:
            raise ValueError("status history key %s does not match row_id %s" % (key, row.get("row_id")))
        if row.get("employee_id") not in employees:
            raise ValueError(
                "status history row %s references unknown employee %s"
                % (key, row.get("employee_id"))
            )
        if row.get("employment_status") not in STATUS_VALUES:
            raise ValueError(
                "status history row %s has unknown status %r" % (key, row.get("employment_status"))
            )
        if not date_pattern.match(str(row.get("date"))):
            raise ValueError("status history row %s has an invalid date %r" % (key, row.get("date")))

    for key, row in job_rows.items():
        must_be_dict(row, "job history row %s" % key)
        if row.get("row_id") != key:
            raise ValueError("job history key %s does not match row_id %s" % (key, row.get("row_id")))
        if row.get("employee_id") not in employees:
            raise ValueError(
                "job history row %s references unknown employee %s" % (key, row.get("employee_id"))
            )
        if not date_pattern.match(str(row.get("date"))):
            raise ValueError("job history row %s has an invalid date %r" % (key, row.get("date")))
        row_team = row.get("team_id")
        if row_team is not None and row_team not in teams:
            raise ValueError("job history row %s references unknown team %s" % (key, row_team))
        row_supervisor = row.get("supervisor_id")
        if row_supervisor is not None and row_supervisor not in employees:
            raise ValueError(
                "job history row %s references unknown supervisor %s" % (key, row_supervisor)
            )

    # -- committed history is append-only ----------------------------------
    if not lenient:
        for collection_name, rows in (
            ("employment_status_history", status_rows),
            ("job_history", job_rows),
        ):
            previous = before.get(collection_name) or {}
            for key, row in previous.items():
                if key not in rows:
                    raise ValueError("committed %s row %s was removed" % (collection_name, key))
                if rows[key] != row:
                    raise ValueError("committed %s row %s was modified" % (collection_name, key))


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class HRRecords:
    """Authoritative HR system of record for one company.

    All state lives in ``self.config`` (an ``HRRecordsState``), so ``model_dump()``
    captures it in full.  Writes are stamped with ``current_time`` and every
    employment-state or placement change appends an effective-dated history row.
    """

    KNOWN_ATTRIBUTES = [
        "id",
        "employee_id",
        "first_name",
        "last_name",
        "preferred_name",
        "email",
        "gender",
        "status",
        "position",
        "employment_type",
        "weekly_working_hours",
        "hire_date",
        "original_hire_date",
        "termination_date",
        "termination_type",
        "termination_reason",
        "termination_regrettable",
        "termination_rehire_eligible",
        "department",
        "office",
        "location",
        "team",
        "team_id",
        "supervisor",
        "supervisor_id",
        "manager_id",
        "created_at",
        "last_modified_at",
    ]

    FIELD_ALIASES = {
        "employee_id": "id",
        "office": "location",
        "team": "team_id",
        "supervisor": "supervisor_id",
        "manager_id": "supervisor_id",
    }

    def __init__(self, config: dict):
        """Initialize the environment; all state lives in self.config."""
        self.config = HRRecordsState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self.config.current_time[:10]

    @staticmethod
    def _err(code: int, message: str, detail: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if detail is not None:
            error["detail"] = detail
        return {"success": False, "error": error}

    @staticmethod
    def _id_ordinal(value) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _is_date(value) -> bool:
        if not isinstance(value, str) or not re.match(DATE_PATTERN, value):
            return False
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False

    @staticmethod
    def _parse_ts(value) -> Optional[datetime]:
        if not isinstance(value, str) or not value.strip():
            return None
        text = value.strip()
        if text.endswith("Z") or text.endswith("z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @classmethod
    def _resolve_date(cls, value: Optional[str], default: str) -> Optional[str]:
        if value is None or value == "today":
            return default
        return value

    @classmethod
    def _resolve_attribute(cls, name: str) -> str:
        return cls.FIELD_ALIASES.get(name, name)

    @classmethod
    def _invalid_attribute(cls, attributes) -> Optional[str]:
        if attributes is None:
            return None
        if not isinstance(attributes, list):
            return "attributes"
        for name in attributes:
            if not isinstance(name, str) or name not in cls.KNOWN_ATTRIBUTES:
                return str(name)
        return None

    def _ref_keys(self, resource: str) -> List[str]:
        table = self.config.reference_data.get(resource) or []
        return [entry.key for entry in table]

    def _is_ref(self, resource: str, key: str) -> bool:
        return key in self._ref_keys(resource)

    def _sorted_employees(self) -> List[Employee]:
        return sorted(
            self.config.employees.values(),
            key=lambda item: (self._id_ordinal(item.employee_id), item.employee_id),
        )

    def _sorted_teams(self) -> List[Team]:
        return sorted(
            self.config.teams.values(),
            key=lambda item: (self._id_ordinal(item.team_id), item.team_id),
        )

    def _member_count(self, team_id: str) -> int:
        return sum(1 for employee in self.config.employees.values() if employee.team_id == team_id)

    def _sync_member_counts(self) -> None:
        for team in self.config.teams.values():
            team.member_count = self._member_count(team.team_id)

    @staticmethod
    def _full_name(employee: Employee) -> str:
        if employee.preferred_name:
            return employee.preferred_name
        return "%s %s" % (employee.first_name, employee.last_name)

    def _employee_attributes(
        self, employee: Employee, fields: Optional[List[str]] = None
    ) -> dict:
        selected = list(fields) if fields is not None else None

        def keep(name: str, aliases: List[str]) -> bool:
            if selected is None:
                return True
            for candidate in [name] + aliases:
                if candidate in selected:
                    return True
            return False

        attributes: Dict[str, dict] = {}

        def add(
            name: str,
            label: str,
            value,
            kind: str = "standard",
            universal_id: Optional[str] = None,
            aliases: Optional[List[str]] = None,
        ) -> None:
            if not keep(name, aliases or []):
                return
            attributes[name] = {
                "label": label,
                "value": value,
                "type": kind,
                "universal_id": universal_id or name,
            }

        add("id", "ID", self._id_ordinal(employee.employee_id), "integer", "id", ["employee_id"])
        add("first_name", "First name", employee.first_name)
        add("last_name", "Last name", employee.last_name)
        add("preferred_name", "Name (preferred)", employee.preferred_name)
        add("email", "Email", employee.email)
        add("gender", "Gender", employee.gender)
        add("status", "Status", employee.status)
        add("position", "Position", employee.position)
        add("employment_type", "Employment type", employee.employment_type)
        add("weekly_working_hours", "Weekly hours", employee.weekly_working_hours)
        add("hire_date", "Hire date", employee.hire_date, "date")
        add("original_hire_date", "Original hire date", employee.original_hire_date, "date")
        add("termination_date", "Termination date", employee.termination_date, "date")
        add("termination_type", "Termination type", employee.termination_type)
        add("termination_reason", "Termination reason", employee.termination_reason)
        add("termination_regrettable", "Termination regrettable", employee.termination_regrettable)
        add(
            "termination_rehire_eligible",
            "Rehire eligibility",
            employee.termination_rehire_eligible,
        )
        if keep("department", []):
            department_value = None
            if employee.department:
                department_value = {
                    "type": "Department",
                    "attributes": {"name": employee.department},
                }
            attributes["department"] = {
                "label": "Department",
                "value": department_value,
                "type": "standard",
                "universal_id": "department",
            }
        if keep("office", ["location"]):
            office_value = None
            if employee.location:
                office_value = {"type": "Office", "attributes": {"name": employee.location}}
            attributes["office"] = {
                "label": "Workplace",
                "value": office_value,
                "type": "standard",
                "universal_id": "office",
            }
        if keep("team", ["team_id"]):
            team_value = None
            team = self.config.teams.get(employee.team_id) if employee.team_id else None
            if team is not None:
                team_value = {"type": "Team", "attributes": {"id": team.team_id, "name": team.name}}
            attributes["team"] = {
                "label": "Team",
                "value": team_value,
                "type": "standard",
                "universal_id": "team",
            }
        if keep("supervisor", ["supervisor_id", "manager_id"]):
            supervisor_value = None
            if employee.supervisor_id:
                supervisor_value = {
                    "type": "Employee",
                    "attributes": {
                        "id": {
                            "label": "ID",
                            "value": self._id_ordinal(employee.supervisor_id),
                            "type": "integer",
                            "universal_id": "id",
                        }
                    },
                }
            attributes["supervisor"] = {
                "label": "Supervisor",
                "value": supervisor_value,
                "type": "standard",
                "universal_id": "supervisor",
            }
        add("created_at", "created_at", employee.created_at, "date")
        add("last_modified_at", "Last modified", employee.last_modified_at, "date")
        return attributes

    def _team_resource(self, team: Team) -> dict:
        return {
            "type": "Team",
            "attributes": {
                "team_id": team.team_id,
                "name": team.name,
                "department": team.department,
                "parent_team_id": team.parent_team_id,
                "location": team.location,
                "cost_center": team.cost_center,
                "member_count": self._member_count(team.team_id),
                "created_at": team.created_at,
                "last_modified_at": team.last_modified_at,
            },
        }

    @staticmethod
    def _collection(data: List[dict]) -> dict:
        total = len(data)
        return {
            "success": True,
            "metadata": {
                "total_elements": total,
                "current_page": 0,
                "total_pages": 1 if total else 0,
            },
            "offset": 0,
            "limit": total if total else 0,
            "data": data,
        }

    def _append_status_row(
        self,
        employee_id: str,
        effective_date: str,
        employment_status: str,
        termination_type: Optional[str] = None,
        termination_reason: Optional[str] = None,
        termination_rehire_eligible: Optional[str] = None,
        termination_regrettable: Optional[str] = None,
        comment: Optional[str] = None,
    ) -> EmploymentStatusHistory:
        row_id = str(self.config.next_history_row_id)
        self.config.next_history_row_id += 1
        row = EmploymentStatusHistory(
            row_id=row_id,
            employee_id=employee_id,
            date=effective_date,
            employment_status=employment_status,
            termination_type=termination_type,
            termination_reason=termination_reason,
            termination_rehire_eligible=termination_rehire_eligible,
            termination_regrettable=termination_regrettable,
            comment=comment,
            recorded_at=self._now(),
        )
        self.config.employment_status_history[row_id] = row
        return row

    def _append_job_row(
        self, employee: Employee, effective_date: str, comment: Optional[str] = None
    ) -> JobHistory:
        row_id = str(self.config.next_job_row_id)
        self.config.next_job_row_id += 1
        row = JobHistory(
            row_id=row_id,
            employee_id=employee.employee_id,
            date=effective_date,
            position=employee.position,
            team_id=employee.team_id,
            department=employee.department,
            location=employee.location,
            supervisor_id=employee.supervisor_id,
            employment_type=employee.employment_type,
            weekly_working_hours=employee.weekly_working_hours,
            comment=comment,
            recorded_at=self._now(),
        )
        self.config.job_history[row_id] = row
        return row

    def _row_key(self, row) -> tuple:
        return (row.date, row.recorded_at, self._id_ordinal(row.row_id))

    def _status_rows_for(self, employee_id: str) -> List[EmploymentStatusHistory]:
        return [
            row
            for row in self.config.employment_status_history.values()
            if row.employee_id == employee_id
        ]

    def _job_rows_for(self, employee_id: str) -> List[JobHistory]:
        return [row for row in self.config.job_history.values() if row.employee_id == employee_id]

    def _status_as_of(self, employee: Employee, as_of: str) -> tuple:
        rows = self._status_rows_for(employee.employee_id)
        if not rows:
            return employee.status, employee.hire_date
        ordered = sorted(rows, key=self._row_key)
        eligible = [row for row in ordered if row.date <= as_of]
        if eligible:
            latest = eligible[-1]
            return latest.employment_status, latest.date
        return "onboarding", ordered[0].date

    def _job_as_of(self, employee: Employee, as_of: str) -> Optional[JobHistory]:
        rows = self._job_rows_for(employee.employee_id)
        ordered = sorted(rows, key=self._row_key)
        eligible = [row for row in ordered if row.date <= as_of]
        if eligible:
            return eligible[-1]
        return None

    def _would_create_cycle(self, employee_id: str, supervisor_id: str) -> bool:
        visited: List[str] = []
        current: Optional[str] = supervisor_id
        while current is not None:
            if current == employee_id:
                return True
            if current in visited:
                return False
            visited.append(current)
            record = self.config.employees.get(current)
            if record is None:
                return False
            current = record.supervisor_id
        return False

    def _team_would_cycle(self, team_id: str, candidate_parent_id: str) -> bool:
        visited: List[str] = []
        current: Optional[str] = candidate_parent_id
        while current is not None:
            if current == team_id:
                return True
            if current in visited:
                return False
            visited.append(current)
            record = self.config.teams.get(current)
            if record is None:
                return False
            current = record.parent_team_id
        return False

    def _changed_list(self, names: List[str]) -> List[str]:
        ordered = []
        for name in names:
            if name not in ordered:
                ordered.append(name)
        return ordered

    # ------------------------------------------------------------------
    # tools
    # ------------------------------------------------------------------

    @tool
    def get_reference_data(self, resource: Optional[str] = None) -> dict:
        """List the controlled vocabulary of one reference table.

        Args:
            resource: One of departments, locations, employment_types, employee_statuses,
                termination_types, termination_reasons, termination_rehire_eligibility,
                termination_regrettable, genders, eeo_categories, cost_centers, timezones.

        Returns:
            The envelope {"success": true, "data": [{key, label, ...}]} with the entries of
            that reference table, or a 422 refusal when the resource name is unknown.
        """
        if not isinstance(resource, str) or not resource:
            return self._err(422, "unknown resource", "resource is required")
        entries = self.config.reference_data.get(resource)
        if entries is None:
            known = sorted(self.config.reference_data.keys())
            return self._err(422, "unknown resource", "known resources: " + ", ".join(known))
        data = []
        for entry in entries:
            item = {"key": entry.key, "label": entry.label}
            if entry.type is not None:
                item["type"] = entry.type
            if entry.paylocity_code is not None:
                item["paylocity_code"] = entry.paylocity_code
            data.append(item)
        return {"success": True, "data": data}

    @tool
    def list_employees(
        self,
        limit: int = 10,
        offset: int = 0,
        email: Optional[str] = None,
        status: Optional[str] = None,
        team_id: Optional[str] = None,
        department: Optional[str] = None,
        attributes: Optional[List[str]] = None,
    ) -> dict:
        """Enumerate the employee directory, optionally filtered by email, status, team or department.

        Args:
            limit: Page size, 1 to 200.
            offset: Page offset, 0 or greater.
            email: Find the employee with this email address; the response is still a list.
            status: Filter by employment status: onboarding | active | leave | inactive.
            team_id: Filter by team id.
            department: Filter by predefined department name.
            attributes: Projection selecting which employee fields are returned.

        Returns:
            A Personio-style collection envelope with metadata.total_elements/current_page/
            total_pages, offset, limit and data, or a 400 refusal for invalid pagination and
            a 422 refusal for an unknown projection attribute.
        """
        if (
            not isinstance(limit, int)
            or isinstance(limit, bool)
            or limit < 1
            or limit > 200
        ):
            return self._err(400, "Invalid pagination parameters")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return self._err(400, "Invalid pagination parameters")
        invalid = self._invalid_attribute(attributes)
        if invalid is not None:
            return self._err(422, "Unknown attribute: " + invalid)

        matches = self._sorted_employees()
        if email is not None:
            matches = [item for item in matches if item.email == email]
        if status is not None:
            matches = [item for item in matches if item.status == status]
        if team_id is not None:
            matches = [item for item in matches if item.team_id == team_id]
        if department is not None:
            matches = [item for item in matches if item.department == department]

        total = len(matches)
        page = matches[offset : offset + limit]
        data = [
            {"type": "Employee", "attributes": self._employee_attributes(item, attributes)}
            for item in page
        ]
        total_pages = int(math.ceil(total / limit)) if total else 1
        return {
            "success": True,
            "metadata": {
                "total_elements": total,
                "current_page": offset // limit,
                "total_pages": max(1, total_pages),
            },
            "offset": offset,
            "limit": limit,
            "data": data,
        }

    @tool
    def get_employee(self, employee_id: Optional[str] = None) -> dict:
        """Read one authoritative employee record by employee_id.

        Args:
            employee_id: Authoritative identifier from create_employee or list_employees.

        Returns:
            The single-resource envelope {"type": "Employee", "attributes": {...}}, or a
            404 refusal when the employee is unknown (no state change).
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        return {
            "success": True,
            "data": {"type": "Employee", "attributes": self._employee_attributes(employee)},
        }

    @tool
    def list_employee_changes(
        self, updated_since: Optional[str] = None, attributes: Optional[List[str]] = None
    ) -> dict:
        """Incremental sync: every employee whose record changed after a cursor timestamp.

        Args:
            updated_since: Cursor timestamp, an ISO 8601 date-time such as
                2022-12-24T08:15:30 or a date such as 2022-12-24.
            attributes: Selection filter; only employees whose most recent write touched
                any of these fields are returned.

        Returns:
            A collection envelope whose entries carry changed_fields[], or a 422 refusal
            when updated_since is missing or not a valid timestamp and a 422 refusal for
            an unknown filter attribute.
        """
        if not isinstance(updated_since, str) or not updated_since.strip():
            return self._err(422, "updated_since is required")
        cursor = self._parse_ts(updated_since)
        if cursor is None:
            return self._err(
                422,
                "updated_since is required",
                "expected an ISO 8601 date-time or a YYYY-MM-DD date",
            )
        invalid = self._invalid_attribute(attributes)
        if invalid is not None:
            return self._err(422, "Unknown attribute: " + invalid)

        data = []
        for employee in self._sorted_employees():
            stamp = self._parse_ts(employee.last_modified_at)
            if stamp is None or stamp <= cursor:
                continue
            changed_fields = list(employee.changed_fields)
            if attributes is not None:
                canonical = [self._resolve_attribute(name) for name in attributes]
                if not [name for name in changed_fields if name in canonical]:
                    continue
            data.append(
                {
                    "type": "Employee",
                    "attributes": self._employee_attributes(employee),
                    "changed_fields": changed_fields,
                }
            )
        return self._collection(data)

    @tool
    def list_direct_reports(
        self, employee_id: Optional[str] = None, include_indirect: bool = False
    ) -> dict:
        """List who reports to a manager, directly or through the full reporting subtree.

        Args:
            employee_id: The manager whose reports are listed.
            include_indirect: Include the full reporting subtree rather than direct reports only.

        Returns:
            A collection envelope of employee resources, or a 404 refusal when the manager is
            unknown and a 409 refusal when the stored reporting graph contains a cycle.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        if employee_id not in self.config.employees:
            return self._err(404, "Employee with ID %s not found" % employee_id)

        reports: List[Employee] = []
        visited: List[str] = [employee_id]
        frontier: List[str] = [employee_id]
        while frontier:
            next_frontier: List[str] = []
            for current in frontier:
                for candidate in self._sorted_employees():
                    if candidate.supervisor_id != current:
                        continue
                    if candidate.employee_id in visited:
                        return self._err(409, "reporting_cycle_detected")
                    visited.append(candidate.employee_id)
                    reports.append(candidate)
                    next_frontier.append(candidate.employee_id)
            if not include_indirect:
                break
            frontier = next_frontier

        data = [
            {
                "type": "Employee",
                "attributes": self._employee_attributes(
                    item, ["id", "first_name", "last_name", "status", "position"]
                ),
            }
            for item in reports
        ]
        return self._collection(data)

    @tool
    def get_reporting_chain(
        self, employee_id: Optional[str] = None, direction: str = "up"
    ) -> dict:
        """Walk the manager graph up to the top-level manager or down through the subtree.

        Args:
            employee_id: Employee whose chain is walked.
            direction: "up" for the management chain, "down" for the reporting subtree.

        Returns:
            An ordered chain of {employee_id, full_name, position, depth}, or a 404 refusal
            for an unknown employee, a 422 refusal for an unknown direction and a 409 refusal
            when the stored graph already contains a reporting cycle.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        if employee_id not in self.config.employees:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if direction not in ("up", "down"):
            return self._err(422, "direction must be 'up' or 'down'")

        chain: List[dict] = []

        def entry(record: Employee, depth: int) -> dict:
            return {
                "employee_id": record.employee_id,
                "full_name": self._full_name(record),
                "position": record.position,
                "depth": depth,
            }

        if direction == "up":
            seen: List[str] = []
            current: Optional[str] = employee_id
            depth = 0
            while current is not None:
                if current in seen:
                    return self._err(409, "reporting_cycle_detected")
                seen.append(current)
                record = self.config.employees.get(current)
                if record is None:
                    break
                chain.append(entry(record, depth))
                current = record.supervisor_id
                depth += 1
        else:
            seen = []
            queue: List[str] = [employee_id]
            depths: Dict[str, int] = {employee_id: 0}
            while queue:
                current = queue.pop(0)
                if current in seen:
                    return self._err(409, "reporting_cycle_detected")
                seen.append(current)
                record = self.config.employees.get(current)
                if record is None:
                    continue
                chain.append(entry(record, depths[current]))
                for candidate in self._sorted_employees():
                    if candidate.supervisor_id != current:
                        continue
                    if candidate.employee_id in seen:
                        return self._err(409, "reporting_cycle_detected")
                    if candidate.employee_id in queue:
                        continue
                    depths[candidate.employee_id] = depths[current] + 1
                    queue.append(candidate.employee_id)
        return {"success": True, "data": chain}

    @tool
    def list_teams(
        self, department: Optional[str] = None, parent_team_id: Optional[str] = None
    ) -> dict:
        """Discover team ids, optionally narrowed by department or parent team.

        Args:
            department: Filter to teams of this predefined department.
            parent_team_id: Filter to the direct children of this team.

        Returns:
            A collection envelope of Team resources, or a 422 refusal when the department
            filter or the parent team filter is unknown.
        """
        if department is not None and not self._is_ref("departments", department):
            return self._err(422, "Unknown department filter", "department=%s" % department)
        if parent_team_id is not None and parent_team_id not in self.config.teams:
            return self._err(
                422, "Unknown parent team filter", "parent_team_id=%s" % parent_team_id
            )
        teams = self._sorted_teams()
        if department is not None:
            teams = [item for item in teams if item.department == department]
        if parent_team_id is not None:
            teams = [item for item in teams if item.parent_team_id == parent_team_id]
        return self._collection([self._team_resource(item) for item in teams])

    @tool
    def get_team(self, team_id: Optional[str] = None) -> dict:
        """Inspect one team's placement together with its current membership.

        Args:
            team_id: Team identifier from list_teams or create_team.

        Returns:
            The team resource with its attributes (including the derived member_count) and a
            members[] list of lightweight employee references, or a 404 refusal when the team
            is unknown.
        """
        if not isinstance(team_id, str) or not team_id:
            return self._err(422, "team_id is required")
        team = self.config.teams.get(team_id)
        if team is None:
            return self._err(404, "Team with ID %s not found" % team_id)
        resource = self._team_resource(team)
        members = [
            employee for employee in self._sorted_employees() if employee.team_id == team_id
        ]
        resource["members"] = [
            {
                "type": "Employee",
                "attributes": self._employee_attributes(
                    employee, ["id", "first_name", "last_name", "status", "position"]
                ),
            }
            for employee in members
        ]
        return {"success": True, "data": resource}

    @tool
    def create_team(
        self,
        name: Optional[str] = None,
        department: Optional[str] = None,
        parent_team_id: Optional[str] = None,
        location: Optional[str] = None,
        cost_center: Optional[str] = None,
    ) -> dict:
        """Create an organisational unit that employees can be placed into.

        Args:
            name: Team name, up to 120 characters, unique within the department.
            department: Predefined department name from get_reference_data.
            parent_team_id: Optional parent team for hierarchy.
            location: Optional predefined workplace key.
            cost_center: Optional cost-centre key.

        Returns:
            {"success": true, "data": {"team_id": ..., "message": "success"}} or a refusal:
            422 for a missing name, an unknown department/location/cost centre or a missing
            parent team, and 409 for a name already used in the department.
        """
        if not isinstance(name, str) or not name.strip():
            return self._err(422, "name is required")
        if len(name) > 120:
            return self._err(422, "name must be at most 120 characters")
        if not isinstance(department, str) or not department:
            return self._err(422, "department is required")
        if not self._is_ref("departments", department):
            return self._err(422, "Department not predefined", "department=%s" % department)
        if parent_team_id is not None and parent_team_id not in self.config.teams:
            return self._err(422, "Parent team with ID %s not found" % parent_team_id)
        if location is not None and not self._is_ref("locations", location):
            return self._err(422, "Location not predefined", "location=%s" % location)
        if cost_center is not None and not self._is_ref("cost_centers", cost_center):
            return self._err(422, "Cost center not predefined", "cost_center=%s" % cost_center)
        for existing in self.config.teams.values():
            if existing.name == name and existing.department == department:
                return self._err(
                    409,
                    "Team name already used in department",
                    "name=%s; department=%s" % (name, department),
                )

        team_id = str(self.config.next_team_id)
        self.config.next_team_id += 1
        team = Team(
            team_id=team_id,
            name=name,
            department=department,
            parent_team_id=parent_team_id,
            location=location,
            cost_center=cost_center,
            member_count=0,
            created_at=self._now(),
            last_modified_at=self._now(),
        )
        self.config.teams[team_id] = team
        return {"success": True, "data": {"team_id": team_id, "message": "success"}}

    @tool
    def update_team(
        self,
        team_id: Optional[str] = None,
        name: Optional[str] = None,
        department: Optional[str] = None,
        parent_team_id: Optional[str] = None,
        location: Optional[str] = None,
        cost_center: Optional[str] = None,
    ) -> dict:
        """Rename, re-place or reparent an existing team.

        Args:
            team_id: Team to update.
            name: New team name, unique within the resulting department.
            department: New predefined department.
            parent_team_id: New parent team; must exist and must not create an ancestor cycle.
            location: New predefined workplace key.
            cost_center: New cost-centre key.

        Returns:
            {"success": true, "data": {"team_id": ..., "message": "success"}} or a refusal:
            404 for an unknown team, 422 for an unknown department/location/cost centre, a
            missing parent or a reparent that would create a cycle, and 409 for a name already
            used in the department.  Nothing changes on refusal.
        """
        if not isinstance(team_id, str) or not team_id:
            return self._err(422, "team_id is required")
        team = self.config.teams.get(team_id)
        if team is None:
            return self._err(404, "Team with ID %s not found" % team_id)

        new_name = team.name if name is None else name
        new_department = team.department if department is None else department

        if not isinstance(new_name, str) or not new_name.strip():
            return self._err(422, "name must not be empty")
        if len(new_name) > 120:
            return self._err(422, "name must be at most 120 characters")
        if department is not None and not self._is_ref("departments", department):
            return self._err(422, "Department not predefined", "department=%s" % department)
        if parent_team_id is not None:
            if parent_team_id not in self.config.teams:
                return self._err(422, "Parent team with ID %s not found" % parent_team_id)
            if parent_team_id == team_id or self._team_would_cycle(team_id, parent_team_id):
                return self._err(422, "Reparenting would create a team cycle")
        if location is not None and not self._is_ref("locations", location):
            return self._err(422, "Location not predefined", "location=%s" % location)
        if cost_center is not None and not self._is_ref("cost_centers", cost_center):
            return self._err(422, "Cost center not predefined", "cost_center=%s" % cost_center)
        for existing in self.config.teams.values():
            if existing.team_id == team_id:
                continue
            if existing.name == new_name and existing.department == new_department:
                return self._err(
                    409,
                    "Team name already used in department",
                    "name=%s; department=%s" % (new_name, new_department),
                )

        team.name = new_name
        team.department = new_department
        if parent_team_id is not None:
            team.parent_team_id = parent_team_id
        if location is not None:
            team.location = location
        if cost_center is not None:
            team.cost_center = cost_center
        team.last_modified_at = self._now()
        return {"success": True, "data": {"team_id": team_id, "message": "success"}}

    @tool
    def create_employee(
        self,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None,
        hire_date: Optional[str] = None,
        status: Optional[str] = None,
        supervisor_id: Optional[str] = None,
        team_id: Optional[str] = None,
        department: Optional[str] = None,
        location: Optional[str] = None,
        position: Optional[str] = None,
        employment_type: Optional[str] = None,
        weekly_working_hours: float = 40.0,
        gender: Optional[str] = None,
        preferred_name: Optional[str] = None,
    ) -> dict:
        """Hire: create the authoritative employee record and its new employee_id.

        Args:
            first_name: Given name, 1 to 100 characters.
            last_name: Family name, 1 to 100 characters.
            email: Unique work email; immutable after creation.
            hire_date: Hire date, YYYY-MM-DD.
            status: Optional initial status; derived from hire_date when omitted.
            supervisor_id: Optional existing employee who becomes the manager.
            team_id: Optional existing team placement.
            department: Optional predefined department; defaults from the team when omitted.
            location: Optional predefined workplace.
            position: Optional job title, up to 120 characters.
            employment_type: Optional key of the employment_types reference table.
            weekly_working_hours: Contracted weekly hours, 0 to 60.
            gender: male | female | diverse.
            preferred_name: Optional display name, up to 100 characters.

        Returns:
            {"success": true, "data": {"employee_id": ..., "message": "success"}} or a refusal:
            422 for missing or invalid fields and 409 for an email already in use. The employee
            plus its initial status-history and job-history rows are written only on success.
        """
        if not isinstance(first_name, str) or not first_name:
            return self._err(422, "first_name is required")
        if len(first_name) > 100:
            return self._err(422, "first_name must be at most 100 characters")
        if not isinstance(last_name, str) or not last_name:
            return self._err(422, "last_name is required")
        if len(last_name) > 100:
            return self._err(422, "last_name must be at most 100 characters")
        if not isinstance(email, str) or not email:
            return self._err(422, "email is required")
        if not re.match(EMAIL_PATTERN, email):
            return self._err(422, "email is not a valid email address")
        for existing in self.config.employees.values():
            if existing.email == email:
                return self._err(409, "Email already used", "email=%s" % email)
        if not self._is_date(hire_date):
            return self._err(422, "hire_date must be a YYYY-MM-DD date")
        if status is not None and status not in STATUS_VALUES:
            return self._err(422, "Invalid status: %s" % status)
        if supervisor_id is not None and supervisor_id not in self.config.employees:
            return self._err(422, "Supervisor with ID %s not found" % supervisor_id)
        if team_id is not None and team_id not in self.config.teams:
            return self._err(422, "Team with ID %s not found" % team_id)
        if department is not None and not self._is_ref("departments", department):
            return self._err(422, "Department not predefined", "department=%s" % department)
        if location is not None and not self._is_ref("locations", location):
            return self._err(422, "Location not predefined", "location=%s" % location)
        if employment_type is not None and not self._is_ref("employment_types", employment_type):
            return self._err(
                422, "Employment type not predefined", "employment_type=%s" % employment_type
            )
        if gender is not None and not self._is_ref("genders", gender):
            return self._err(422, "Invalid gender: %s" % gender)
        if (
            isinstance(weekly_working_hours, bool)
            or not isinstance(weekly_working_hours, (int, float))
            or weekly_working_hours < 0
            or weekly_working_hours > 60
        ):
            return self._err(422, "weekly_working_hours must be between 0 and 60")
        if position is not None and len(position) > 120:
            return self._err(422, "position must be at most 120 characters")
        if preferred_name is not None and len(preferred_name) > 100:
            return self._err(422, "preferred_name must be at most 100 characters")

        resolved_department = department
        if team_id is not None:
            team = self.config.teams[team_id]
            if department is None:
                resolved_department = team.department
            elif department != team.department:
                return self._err(
                    422,
                    "Department does not match team %s" % team_id,
                    "department=%s; team_department=%s" % (department, team.department),
                )

        employee_id = str(self.config.next_employee_id)
        self.config.next_employee_id += 1
        resolved_status = status
        if resolved_status is None:
            resolved_status = "active" if hire_date <= self._today() else "onboarding"

        optional_fields = []
        for field_name, field_value in (
            ("preferred_name", preferred_name),
            ("gender", gender),
            ("position", position),
            ("employment_type", employment_type),
            ("team_id", team_id),
            ("department", resolved_department),
            ("location", location),
            ("supervisor_id", supervisor_id),
        ):
            if field_value is not None:
                optional_fields.append(field_name)

        employee = Employee(
            employee_id=employee_id,
            first_name=first_name,
            last_name=last_name,
            preferred_name=preferred_name,
            email=email,
            gender=gender,
            status=resolved_status,
            hire_date=hire_date,
            original_hire_date=hire_date,
            termination_date=None,
            position=position,
            employment_type=employment_type,
            weekly_working_hours=float(weekly_working_hours),
            team_id=team_id,
            department=resolved_department,
            location=location,
            supervisor_id=supervisor_id,
            created_at=self._now(),
            last_modified_at=self._now(),
            changed_fields=self._changed_list(
                [
                    "first_name",
                    "last_name",
                    "email",
                    "status",
                    "hire_date",
                    "original_hire_date",
                    "weekly_working_hours",
                ]
                + optional_fields
            ),
        )
        self.config.employees[employee_id] = employee
        self._append_status_row(
            employee_id=employee_id,
            effective_date=hire_date,
            employment_status=resolved_status,
            comment=None,
        )
        self._append_job_row(employee, hire_date, None)
        self._sync_member_counts()
        return {"success": True, "data": {"employee_id": employee_id, "message": "success"}}

    @tool
    def update_employee(
        self,
        employee_id: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        preferred_name: Optional[str] = None,
        gender: Optional[str] = None,
        position: Optional[str] = None,
        employment_type: Optional[str] = None,
        weekly_working_hours: Optional[float] = None,
        hire_date: Optional[str] = None,
        department: Optional[str] = None,
        location: Optional[str] = None,
        email: Optional[str] = None,
    ) -> dict:
        """Correct identity and contract attributes of an existing employee record.

        Args:
            employee_id: Employee to correct.
            first_name: New given name.
            last_name: New family name.
            preferred_name: New display name.
            gender: male | female | diverse.
            position: New job title; appends a job-history row.
            employment_type: New employment-type key; appends a job-history row.
            weekly_working_hours: New weekly hours, 0 to 60; appends a job-history row.
            hire_date: Corrected current hire date, YYYY-MM-DD.
            department: New predefined department; appends a job-history row.
            location: New predefined workplace; appends a job-history row.
            email: Not updatable; supplying it returns a 422 refusal.

        Returns:
            {"success": true, "data": {"employee_id": ..., "message": "success"}} or a refusal:
            404 for an unknown employee, 422 for an invalid value or an email update attempt.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if email is not None:
            return self._err(422, "Updating of the email field is not currently supported")
        if first_name is not None and not str(first_name).strip():
            return self._err(422, "first_name must not be empty")
        if last_name is not None and not str(last_name).strip():
            return self._err(422, "last_name must not be empty")
        if first_name is not None and len(first_name) > 100:
            return self._err(422, "first_name must be at most 100 characters")
        if last_name is not None and len(last_name) > 100:
            return self._err(422, "last_name must be at most 100 characters")
        if preferred_name is not None and len(preferred_name) > 100:
            return self._err(422, "preferred_name must be at most 100 characters")
        if gender is not None and not self._is_ref("genders", gender):
            return self._err(422, "Invalid gender: %s" % gender)
        if position is not None and len(position) > 120:
            return self._err(422, "position must be at most 120 characters")
        if employment_type is not None and not self._is_ref("employment_types", employment_type):
            return self._err(
                422, "Employment type not predefined", "employment_type=%s" % employment_type
            )
        if weekly_working_hours is not None and (
            isinstance(weekly_working_hours, bool)
            or not isinstance(weekly_working_hours, (int, float))
            or weekly_working_hours < 0
            or weekly_working_hours > 60
        ):
            return self._err(422, "weekly_working_hours must be between 0 and 60")
        if hire_date is not None and not self._is_date(hire_date):
            return self._err(422, "hire_date must be a YYYY-MM-DD date")
        if department is not None and not self._is_ref("departments", department):
            return self._err(422, "Department not predefined", "department=%s" % department)
        if location is not None and not self._is_ref("locations", location):
            return self._err(422, "Location not predefined", "location=%s" % location)

        changed: List[str] = []

        def apply(name: str, value) -> None:
            if value is None:
                return
            if getattr(employee, name) != value:
                setattr(employee, name, value)
                if name not in changed:
                    changed.append(name)

        apply("first_name", first_name)
        apply("last_name", last_name)
        apply("preferred_name", preferred_name)
        apply("gender", gender)
        apply("hire_date", hire_date)

        placement: List[str] = []
        for name, value in (
            ("position", position),
            ("employment_type", employment_type),
            ("weekly_working_hours", weekly_working_hours),
            ("department", department),
            ("location", location),
        ):
            if value is None:
                continue
            if name == "weekly_working_hours":
                value = float(value)
            if getattr(employee, name) != value:
                setattr(employee, name, value)
                if name not in changed:
                    changed.append(name)
                placement.append(name)

        if placement:
            self._append_job_row(employee, self._today(), None)

        if changed:
            employee.last_modified_at = self._now()
            employee.changed_fields = self._changed_list(changed)
        return {"success": True, "data": {"employee_id": employee_id, "message": "success"}}

    @tool
    def set_supervisor(
        self,
        employee_id: Optional[str] = None,
        supervisor_id: Optional[str] = None,
        effective_date: Optional[str] = None,
        comment: Optional[str] = None,
    ) -> dict:
        """Set, change or clear the manager relationship -- the manager_id side of the handoff.

        Args:
            employee_id: Employee whose manager changes.
            supervisor_id: New manager employee_id, or null to unset the manager.
            effective_date: Effective date of the change, YYYY-MM-DD; defaults to today.
            comment: Optional note stored on the job-history row.

        Returns:
            {"success": true, "data": {employee_id, supervisor_id, effective_date, message,
            warnings}} or a refusal: 404 for an unknown employee, 422 when the supervisor does
            not exist, is the employee itself or would create a reporting cycle.  A supervisor
            whose status is not active is recorded with a warnings[] entry instead of refusing.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        resolved_date = self._resolve_date(effective_date, self._today())
        if not self._is_date(resolved_date):
            return self._err(422, "effective_date must be a YYYY-MM-DD date")
        if comment is not None and len(comment) > 500:
            return self._err(422, "comment must be at most 500 characters")

        warnings: List[dict] = []
        if supervisor_id is not None:
            supervisor = self.config.employees.get(supervisor_id)
            if supervisor is None:
                return self._err(422, "Supervisor with ID %s not found" % supervisor_id)
            if supervisor_id == employee_id:
                return self._err(422, "Supervisor cannot be the same as the employee")
            if self._would_create_cycle(employee_id, supervisor_id):
                return self._err(422, "Reporting cycle would be created")
            if supervisor.status != "active":
                warnings.append(
                    {
                        "code": "supervisor_not_active",
                        "message": "Supervisor %s has status %s" % (supervisor_id, supervisor.status),
                    }
                )

        employee.supervisor_id = supervisor_id
        employee.last_modified_at = self._now()
        employee.changed_fields = ["supervisor_id"]
        self._append_job_row(employee, resolved_date, comment)
        return {
            "success": True,
            "data": {
                "employee_id": employee_id,
                "supervisor_id": supervisor_id,
                "effective_date": resolved_date,
                "message": "success",
                "warnings": warnings,
            },
        }

    @tool
    def assign_team(
        self,
        employee_id: Optional[str] = None,
        team_id: Optional[str] = None,
        department: Optional[str] = None,
        location: Optional[str] = None,
        effective_date: Optional[str] = None,
    ) -> dict:
        """Place an employee onto a team, or remove them from every team.

        Args:
            employee_id: Employee being placed.
            team_id: Target team id, or null to remove the employee from all teams.
            department: Department override; defaults from the team when omitted.
            location: Workplace recorded with the placement.
            effective_date: Effective date of the placement, YYYY-MM-DD; defaults to today.

        Returns:
            {"success": true, "data": {employee_id, team_id, department, effective_date,
            message}} or a refusal: 404 for an unknown employee or team, 422 for a department
            that is not predefined or does not match the team.  Nothing changes on refusal.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        resolved_date = self._resolve_date(effective_date, self._today())
        if not self._is_date(resolved_date):
            return self._err(422, "effective_date must be a YYYY-MM-DD date")

        resolved_department: Optional[str] = None
        if team_id is not None:
            team = self.config.teams.get(team_id)
            if team is None:
                return self._err(404, "Team with ID %s not found" % team_id)
            resolved_department = team.department if department is None else department
            if not self._is_ref("departments", resolved_department):
                return self._err(
                    422, "Department not predefined", "department=%s" % resolved_department
                )
            if resolved_department != team.department:
                return self._err(
                    422,
                    "Department does not match team %s" % team_id,
                    "department=%s; team_department=%s" % (resolved_department, team.department),
                )
        if location is not None and not self._is_ref("locations", location):
            return self._err(422, "Location not predefined", "location=%s" % location)

        changed = ["team_id", "department"]
        employee.team_id = team_id
        employee.department = resolved_department
        if location is not None:
            employee.location = location
            changed.append("location")
        employee.last_modified_at = self._now()
        employee.changed_fields = self._changed_list(changed)
        self._append_job_row(employee, resolved_date, None)
        self._sync_member_counts()
        return {
            "success": True,
            "data": {
                "employee_id": employee_id,
                "team_id": team_id,
                "department": resolved_department,
                "effective_date": resolved_date,
                "message": "success",
            },
        }

    @tool
    def change_employment_status(
        self,
        employee_id: Optional[str] = None,
        status: Optional[str] = None,
        effective_date: Optional[str] = None,
        termination_type: Optional[str] = None,
        termination_reason: Optional[str] = None,
        termination_regrettable: Optional[str] = None,
        termination_rehire_eligible: Optional[str] = None,
        comment: Optional[str] = None,
    ) -> dict:
        """Apply the employment-status transition that drives provisioning and deprovisioning.

        Args:
            employee_id: Employee whose status changes.
            status: Target status: onboarding | active | leave | inactive.
            effective_date: Effective date of the new status, YYYY-MM-DD.
            termination_type: Termination type key; only valid when the new status is inactive.
            termination_reason: Termination reason key; only valid when the new status is inactive.
            termination_regrettable: Regrettable | Non-Regrettable; only valid for
                Resignation (Voluntary).
            termination_rehire_eligible: Yes | No | Upon review; only valid when inactive.
            comment: Optional note stored on the status-history row.

        Returns:
            {"success": true, "data": {employee_id, status, message}} or a refusal: 404 for an
            unknown employee, 422 for a disallowed transition, a missing effective_date, an
            invalid termination code or open direct reports that must be reassigned first.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if not isinstance(status, str) or not status:
            return self._err(422, "status is required")
        if status not in STATUS_VALUES:
            return self._err(422, "Invalid status: %s" % status)
        if not self._is_date(effective_date):
            return self._err(422, "effective_date is required and must be a YYYY-MM-DD date")
        if comment is not None and len(comment) > 500:
            return self._err(422, "comment must be at most 500 characters")

        allowed_transitions = [
            ("onboarding", "active"),
            ("onboarding", "inactive"),
            ("active", "leave"),
            ("leave", "active"),
            ("active", "inactive"),
            ("leave", "inactive"),
            ("inactive", "active"),
        ]
        if (employee.status, status) not in allowed_transitions:
            return self._err(422, "status transition not allowed")

        if status != "inactive":
            if termination_type is not None or termination_reason is not None:
                return self._err(
                    422, "termination_type and termination_reason are only valid for inactive status"
                )
            if termination_rehire_eligible is not None:
                return self._err(
                    422, "termination_rehire_eligible is only valid for inactive status"
                )
            if termination_regrettable is not None:
                return self._err(422, "termination_regrettable is only valid for inactive status")
        else:
            if termination_type is not None and not self._is_ref("termination_types", termination_type):
                return self._err(422, "Unknown termination type: %s" % termination_type)
            if termination_reason is not None and not self._is_ref(
                "termination_reasons", termination_reason
            ):
                return self._err(422, "Unknown termination reason: %s" % termination_reason)
            if termination_rehire_eligible is not None and not self._is_ref(
                "termination_rehire_eligibility", termination_rehire_eligible
            ):
                return self._err(
                    422, "Unknown termination rehire eligibility: %s" % termination_rehire_eligible
                )
            if termination_regrettable is not None:
                if termination_type != "Resignation (Voluntary)":
                    return self._err(
                        422,
                        "termination_regrettable is only valid for Resignation (Voluntary)",
                    )
                if not self._is_ref("termination_regrettable", termination_regrettable):
                    return self._err(
                        422, "Unknown termination regrettable value: %s" % termination_regrettable
                    )
            for report in self.config.employees.values():
                if report.supervisor_id == employee_id:
                    return self._err(422, "open direct reports must be reassigned first")

        changed = ["status"]
        if status == "inactive":
            employee.termination_date = effective_date
            employee.termination_type = termination_type
            employee.termination_reason = termination_reason
            employee.termination_rehire_eligible = termination_rehire_eligible
            employee.termination_regrettable = termination_regrettable
            for name in (
                "termination_date",
                "termination_type",
                "termination_reason",
                "termination_rehire_eligible",
                "termination_regrettable",
            ):
                if name not in changed:
                    changed.append(name)
        else:
            if employee.status == "inactive":
                employee.hire_date = effective_date
                changed.append("hire_date")
            employee.termination_date = None
            employee.termination_type = None
            employee.termination_reason = None
            employee.termination_rehire_eligible = None
            employee.termination_regrettable = None

        employee.status = status
        employee.last_modified_at = self._now()
        employee.changed_fields = self._changed_list(changed)
        self._append_status_row(
            employee_id=employee_id,
            effective_date=effective_date,
            employment_status=status,
            termination_type=termination_type if status == "inactive" else None,
            termination_reason=termination_reason if status == "inactive" else None,
            termination_rehire_eligible=termination_rehire_eligible if status == "inactive" else None,
            termination_regrettable=termination_regrettable if status == "inactive" else None,
            comment=comment,
        )
        return {"success": True, "data": {"employee_id": employee_id, "status": status, "message": "success"}}

    @tool
    def list_employment_history(
        self,
        employee_id: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        """Audit the append-only employment-status trail, optionally within a date window.

        Args:
            employee_id: Employee whose status rows are listed.
            from_date: Inclusive lower bound on the effective date, YYYY-MM-DD.
            to_date: Inclusive upper bound on the effective date, YYYY-MM-DD.

        Returns:
            {"success": true, "data": [rows]} ordered by effective date descending, or a 404
            refusal for an unknown employee and a 422 refusal for an invalid date bound.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        if employee_id not in self.config.employees:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if from_date is not None and not self._is_date(from_date):
            return self._err(422, "from_date must be a YYYY-MM-DD date")
        if to_date is not None and not self._is_date(to_date):
            return self._err(422, "to_date must be a YYYY-MM-DD date")

        rows = self._status_rows_for(employee_id)
        if from_date is not None:
            rows = [row for row in rows if row.date >= from_date]
        if to_date is not None:
            rows = [row for row in rows if row.date <= to_date]
        rows.sort(key=self._row_key, reverse=True)
        return {"success": True, "data": [row.model_dump() for row in rows]}

    @tool
    def list_job_history(
        self,
        employee_id: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        """Audit the append-only job trail, e.g. who the manager was on a given date.

        Args:
            employee_id: Employee whose job rows are listed.
            from_date: Inclusive lower bound on the effective date, YYYY-MM-DD.
            to_date: Inclusive upper bound on the effective date, YYYY-MM-DD.

        Returns:
            {"success": true, "data": [rows]} ordered by effective date descending, or a 404
            refusal for an unknown employee and a 422 refusal for an invalid date bound.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        if employee_id not in self.config.employees:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if from_date is not None and not self._is_date(from_date):
            return self._err(422, "from_date must be a YYYY-MM-DD date")
        if to_date is not None and not self._is_date(to_date):
            return self._err(422, "to_date must be a YYYY-MM-DD date")

        rows = self._job_rows_for(employee_id)
        if from_date is not None:
            rows = [row for row in rows if row.date >= from_date]
        if to_date is not None:
            rows = [row for row in rows if row.date <= to_date]
        rows.sort(key=lambda row: self._row_key(row), reverse=True)
        return {"success": True, "data": [row.model_dump() for row in rows]}

    @tool
    def update_employment_history_row(
        self,
        employee_id: Optional[str] = None,
        row_id: Optional[str] = None,
        date: Optional[str] = None,
        employment_status: Optional[str] = None,
        termination_type: Optional[str] = None,
        termination_reason: Optional[str] = None,
        comment: Optional[str] = None,
    ) -> dict:
        """Recovery path: retroactively correct one mis-recorded status-history row.

        After the correction the employee's head status is recomputed from the row with the
        greatest effective date.

        Args:
            employee_id: Owner of the history row.
            row_id: Status-history row to correct, from list_employment_history.
            date: Corrected effective date, YYYY-MM-DD.
            employment_status: Corrected status value.
            termination_type: Corrected termination type key.
            termination_reason: Corrected termination reason key.
            comment: Corrected note, up to 500 characters.

        Returns:
            {"success": true, "data": {row_id, employee_id, date, employment_status, message}}
            or a refusal: 404 for an unknown employee or row, 422 for an invalid value, and
            409 stale_row when the stored head was written before the row.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        if not isinstance(row_id, str) or not row_id:
            return self._err(422, "row_id is required")
        row = self.config.employment_status_history.get(row_id)
        if row is None or row.employee_id != employee_id:
            return self._err(404, "Status history row %s not found" % row_id)
        if date is not None and not self._is_date(date):
            return self._err(422, "date must be a YYYY-MM-DD date")
        if employment_status is not None and employment_status not in STATUS_VALUES:
            return self._err(422, "Invalid status: %s" % employment_status)
        if termination_type is not None and not self._is_ref("termination_types", termination_type):
            return self._err(422, "Unknown termination type: %s" % termination_type)
        if termination_reason is not None and not self._is_ref(
            "termination_reasons", termination_reason
        ):
            return self._err(422, "Unknown termination reason: %s" % termination_reason)
        if comment is not None and len(comment) > 500:
            return self._err(422, "comment must be at most 500 characters")

        resolved_status = employment_status if employment_status is not None else row.employment_status
        if resolved_status != "inactive" and (
            termination_type is not None or termination_reason is not None
        ):
            return self._err(422, "termination metadata is only valid for inactive status")

        head_stamp = self._parse_ts(employee.last_modified_at)
        row_stamp = self._parse_ts(row.recorded_at)
        if head_stamp is not None and row_stamp is not None and head_stamp < row_stamp:
            return self._err(409, "stale_row", "employee %s was modified before row %s" % (employee_id, row_id))

        if date is not None:
            row.date = date
        if employment_status is not None:
            row.employment_status = employment_status
        if termination_type is not None:
            row.termination_type = termination_type
        if termination_reason is not None:
            row.termination_reason = termination_reason
        if comment is not None:
            row.comment = comment

        rows = self._status_rows_for(employee_id)
        latest = sorted(rows, key=self._row_key)[-1]
        changed = ["status"]
        employee.status = latest.employment_status
        if latest.employment_status == "inactive":
            employee.termination_date = latest.date
            employee.termination_type = latest.termination_type
            employee.termination_reason = latest.termination_reason
            employee.termination_rehire_eligible = latest.termination_rehire_eligible
            employee.termination_regrettable = latest.termination_regrettable
            changed.extend(
                [
                    "termination_date",
                    "termination_type",
                    "termination_reason",
                    "termination_rehire_eligible",
                    "termination_regrettable",
                ]
            )
        else:
            employee.termination_date = None
            employee.termination_type = None
            employee.termination_reason = None
            employee.termination_rehire_eligible = None
            employee.termination_regrettable = None
        employee.last_modified_at = self._now()
        employee.changed_fields = self._changed_list(changed)
        return {
            "success": True,
            "data": {
                "row_id": row.row_id,
                "employee_id": employee_id,
                "date": row.date,
                "employment_status": row.employment_status,
                "message": "success",
            },
        }

    @tool
    def get_employee_handoff(
        self, employee_id: Optional[str] = None, as_of: Optional[str] = None
    ) -> dict:
        """Produce the authoritative employee_id plus manager_id payload for the next phase.

        Status, manager, team, department and employment type are resolved from the history
        rows as of as_of rather than from the mutable head record.

        Args:
            employee_id: Employee to hand off, from create_employee or list_employees.
            as_of: Date (YYYY-MM-DD) against which the record is resolved; defaults to today.

        Returns:
            The handoff object, or a 404 refusal for an unknown employee and a 409 refusal
            (employee_not_active or manager_missing) with no state change.
        """
        if not isinstance(employee_id, str) or not employee_id:
            return self._err(422, "employee_id is required")
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._err(404, "Employee with ID %s not found" % employee_id)
        resolved_date = self._resolve_date(as_of, self._today())
        if not self._is_date(resolved_date):
            return self._err(422, "as_of must be a YYYY-MM-DD date")

        status, status_effective_date = self._status_as_of(employee, resolved_date)
        job_row = self._job_as_of(employee, resolved_date)
        manager_id = job_row.supervisor_id if job_row is not None else employee.supervisor_id
        team_id = job_row.team_id if job_row is not None else employee.team_id
        department = job_row.department if job_row is not None else employee.department
        employment_type = job_row.employment_type if job_row is not None else employee.employment_type

        if status != "active":
            return self._err(
                409,
                "Employee %s is not active and cannot be handed off" % employee_id,
                "status=%s; manager_id=%s" % (status, manager_id),
            )
        if manager_id is None:
            return self._err(
                409,
                "Employee %s has no manager and cannot be handed off" % employee_id,
                "status=%s; manager_id=null" % status,
            )
        return {
            "success": True,
            "data": {
                "source_system": "HRRecords",
                "employee_id": employee.employee_id,
                "manager_id": manager_id,
                "work_email": employee.email,
                "full_name": self._full_name(employee),
                "status": status,
                "employment_type": employment_type,
                "department": department,
                "team_id": team_id,
                "hire_date": employee.hire_date,
                "effective_date": resolved_date,
                "status_effective_date": status_effective_date,
                "recorded_at": self._now(),
            },
        }


TOOL_CLASS = HRRecords
