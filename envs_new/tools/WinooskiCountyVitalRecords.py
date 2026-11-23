"""Winooski County vital records registrar desk.

Receives Cedar Brook Funeral Home's versioned disposition permit applications, issues
versioned ISSUED / DENIED / REVISION_REQUIRED permit decisions with America/New_York
validity dates, and books Green Mountain Crematory's cremation record filings against
the permit versions they cite.  The registrar holds no death certificates, no remains
and no money on any wire.
"""

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Closed vocabularies (no member may add values)
# --------------------------------------------------------------------------------------

RecordAction = Literal["SUBMIT", "CORRECT", "WITHDRAW"]
DispositionType = Literal["BURIAL", "CREMATION"]
Outcome = Literal["ISSUED", "DENIED", "REVISION_REQUIRED"]
OutcomeReason = Literal[
    "INCOMPLETE_CERTIFICATE_FACTS",
    "DISPOSITION_NOT_PERMITTED",
    "MEDICAL_EXAMINER_HOLD",
    "MISSING_RELEASE_REFERENCE",
    "OTHER",
]
DeathPlaceType = Literal["HOSPITAL", "RESIDENCE", "HOSPICE_FACILITY", "OTHER"]
RetortId = Literal["CR-01", "CR-02"]
ProviderType = Literal["CREMATORY", "CEMETERY"]
StaffRole = Literal["REGISTRAR", "DEPUTY_REGISTRAR"]

RECORD_ACTIONS = ("SUBMIT", "CORRECT", "WITHDRAW")
DISPOSITION_TYPES = ("BURIAL", "CREMATION")
OUTCOMES = ("ISSUED", "DENIED", "REVISION_REQUIRED")
OUTCOME_REASONS = (
    "INCOMPLETE_CERTIFICATE_FACTS",
    "DISPOSITION_NOT_PERMITTED",
    "MEDICAL_EXAMINER_HOLD",
    "MISSING_RELEASE_REFERENCE",
    "OTHER",
)
DEATH_PLACE_TYPES = ("HOSPITAL", "RESIDENCE", "HOSPICE_FACILITY", "OTHER")
RETORT_IDS = ("CR-01", "CR-02")

APP_IDENTITY_FIELDS = (
    "case_ref",
    "decedent_name",
    "decedent_date_of_birth",
    "disposition_type",
)

_STATE_FILE_RE = re.compile(r"^VT-\d{4}-\d{6}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

OPENING_TIME = "2026-03-10T14:00:00+00:00"


def _row_key(business_id: str, version: int) -> str:
    """Build the immutable local row key for one versioned wire record."""
    return f"{business_id}#v{version}"


# --------------------------------------------------------------------------------------
# Deterministic time helpers (America/New_York, no system clock, no tzdata dependency)
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None,
                 errors: Optional[List[dict]] = None):
        payload = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        if errors is not None:
            payload["errors"] = errors
        self.payload = {"error": payload}
        super().__init__(message)


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; got {type(value).__name__}.", field)
    return value


def _as_opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _as_str(value, field)


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; got {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer >= {minimum}; got {value}.", field)
    return value


def _as_opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field, minimum)


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; got {type(value).__name__}.", field)
    return value


def _as_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _parse_wire_ts(value, field: str) -> datetime:
    """Parse an ISO 8601 timestamp with an explicit UTC offset (wire form ends in Z)."""
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp ending in Z; got {value!r}.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp ending in Z; got {value!r}.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must carry an explicit UTC offset and end in Z; got {value!r}.", field)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    """Serialize an aware datetime as an ISO 8601 UTC timestamp ending in Z."""
    moment = moment.astimezone(timezone.utc)
    text = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        text += "." + f"{moment.microsecond:06d}".rstrip("0")
    return text + "Z"


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form; got {value!r}.", field)
    try:
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date; got {value!r}.", field)


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (nth - 1))


def _eastern_offset(moment_utc: datetime) -> timedelta:
    year = moment_utc.year
    try:
        dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 7, 0, tzinfo=timezone.utc)
        dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 6, 0, tzinfo=timezone.utc)
    except ValueError:  # pragma: no cover - defensive
        return timedelta(hours=-5)
    if dst_start <= moment_utc < dst_end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _local_date(moment_utc: datetime) -> date:
    """America/New_York calendar date of a UTC instant."""
    return (moment_utc + _eastern_offset(moment_utc)).date()


def _third_month_end(start: date) -> date:
    """Last day of the third calendar month after start's month."""
    total = start.year * 12 + (start.month - 1) + 3
    year, month_index = divmod(total, 12)
    month = month_index + 1
    return date(year, month, calendar.monthrange(year, month)[1])


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class ReceivedPermitApplication(BaseModel):
    """One immutable version of Cedar Brook Funeral Home's disposition permit application."""

    record_key: str = Field(description="Local row key: application_id plus '#v' plus application_version.")
    application_id: str = Field(description="Application business id from the funeral-home wire, stored verbatim.")
    application_version: int = Field(ge=1, description="Integer >= 1; the highest version for one application_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on version 1; otherwise the immediately preceding application_version.")
    record_action: RecordAction = Field(description="SUBMIT on version 1, CORRECT or WITHDRAW on later versions.")
    case_ref: str = Field(description="DEC-YYYY-NNNN carried verbatim; a citation only, never a lookup key.")
    disposition_type: DispositionType = Field(description="BURIAL or CREMATION requested on the application.")
    requested_provider_id: str = Field(description="Provider id named on the application.")
    requested_provider_name: str = Field(description="Provider display name carried verbatim.")
    state_file_number: str = Field(description="State EDRS death-certificate number, e.g. VT-2026-011482; carried and format-checked only.")
    decedent_name: str = Field(description="Decedent name as filed by the funeral home.")
    decedent_date_of_birth: str = Field(description="Calendar date of birth in America/New_York, YYYY-MM-DD.")
    death_date: str = Field(description="Calendar date of death in America/New_York, YYYY-MM-DD.")
    death_place_type: DeathPlaceType = Field(description="HOSPITAL, RESIDENCE, HOSPICE_FACILITY, or OTHER.")
    death_place_facility_id: Optional[str] = Field(default=None, description="Facility id; non-null for HOSPITAL or HOSPICE_FACILITY and null otherwise.")
    release_id: str = Field(description="Citation to the release that authorized custody; completeness check only.")
    release_version: int = Field(ge=1, description="Version of the cited release, integer >= 1.")
    requested_by_staff_id: str = Field(description="Funeral-home staff id as supplied on the wire.")
    submitted_at: str = Field(description="ISO 8601 UTC timestamp ending in Z at which the funeral home submitted this version.")


class PermitDecision(BaseModel):
    """One immutable version of the registrar's determination for exactly one application version."""

    record_key: str = Field(description="Local row key: permit_id plus '#v' plus permit_version.")
    permit_id: str = Field(description="PMT-YYYY-NNNN allocated by record_permit_decision.")
    permit_version: int = Field(ge=1, description="Integer >= 1; the highest version for one permit_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on version 1; otherwise the immediately preceding permit_version.")
    application_id: str = Field(description="The application family this decision answers.")
    application_version: int = Field(ge=1, description="The exact application version this decision authorizes or refuses.")
    case_ref: str = Field(description="Derived from the cited application version.")
    disposition_type: DispositionType = Field(description="Derived from the cited application version.")
    outcome: Outcome = Field(description="ISSUED, DENIED, or REVISION_REQUIRED.")
    permit_number: Optional[str] = Field(default=None, description="CR-YYYY-NNNN or BR-YYYY-NNNN while the outcome is ISSUED; null otherwise.")
    valid_through: Optional[str] = Field(default=None, description="America/New_York calendar date, inclusive; null unless ISSUED.")
    certified_copies: int = Field(ge=0, description="Certified copies requested; at least 1 when ISSUED and 0 otherwise.")
    outcome_reason: Optional[OutcomeReason] = Field(default=None, description="Null when ISSUED; a closed reason code otherwise.")
    issued_at: str = Field(description="ISO 8601 UTC timestamp ending in Z at which the registrar recorded this version.")
    registrar_id: str = Field(description="Active registrar or deputy registrar id from the roster.")
    revision_deadline: Optional[str] = Field(default=None, description="Local date 14 calendar days after issued_at when REVISION_REQUIRED; informational only.")


class ReceivedCremationRecord(BaseModel):
    """One immutable version of Green Mountain Crematory's cremation record filing."""

    record_key: str = Field(description="Local row key: filing_id plus '#v' plus filing_version.")
    filing_id: str = Field(description="Crematory filing business id, e.g. CF-2026-0033, stored verbatim.")
    filing_version: int = Field(ge=1, description="Integer >= 1; the highest version for one filing_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on version 1; otherwise the immediately preceding filing_version.")
    cremation_id: str = Field(description="Crematory completion id cited by the filing, e.g. CRM-2026-0061.")
    cremation_version: int = Field(ge=1, description="Version of the cited cremation completion, integer >= 1.")
    permit_id: str = Field(description="Permit decision id cited by the filing.")
    permit_version: int = Field(ge=1, description="Permit decision version cited by the filing.")
    case_ref: str = Field(description="DEC-YYYY-NNNN carried verbatim.")
    cremated_at: str = Field(description="ISO 8601 UTC timestamp ending in Z of the completed cremation.")
    retort_id: RetortId = Field(description="Retort used: CR-01 or CR-02.")
    cremains_weight_grams: int = Field(ge=0, description="Integer number of grams of cremains.")
    filed_by_staff_id: str = Field(description="Crematory staff id that filed the record.")
    filed_at: str = Field(description="ISO 8601 UTC timestamp ending in Z at which the crematory filed the record.")


class PermitBooking(BaseModel):
    """Local ledger row recording which filing version discharges which permit version."""

    booking_id: str = Field(description="BKG-YYYY-NNNN local ledger id.")
    permit_id: str = Field(description="Permit decision id cited by the booked filing.")
    permit_version: int = Field(ge=1, description="Permit decision version cited by the booked filing.")
    filing_id: str = Field(description="Booked cremation filing id.")
    filing_version: int = Field(ge=1, description="Booked cremation filing version.")
    booked_at: str = Field(description="ISO 8601 UTC timestamp taken from current_time when booked.")
    exception_codes: List[str] = Field(default_factory=list, description="Local authority exceptions recorded with the booking; empty means a clean booking.")
    superseded_at: Optional[str] = Field(default=None, description="Null while current; set when a later filing version for the same filing_id arrives.")
    superseded_by_filing_version: Optional[int] = Field(default=None, description="Null while current; otherwise the filing_version that superseded this booking.")


class ProviderRegistration(BaseModel):
    """Static registrar lookup of a disposition provider."""

    provider_id: str = Field(description="Shared provider id, e.g. FAC-CRM-02.")
    provider_name: str = Field(description="Shared display name stored verbatim.")
    provider_type: ProviderType = Field(description="CREMATORY or CEMETERY.")
    active: bool = Field(default=True, description="True when the provider may currently receive a disposition.")
    registration_basis: str = Field(default="", description="Local reference note describing the registration basis.")


class FacilityReference(BaseModel):
    """Verbatim facility id and display-name row assigned to the registrar."""

    facility_id: str = Field(description="Shared facility id.")
    facility_name: str = Field(description="Shared display name stored verbatim.")


class RegistrarStaff(BaseModel):
    """Appointed registrar or deputy registrar who may sign permit decisions."""

    registrar_id: str = Field(description="Staff id used as registrar_id on decisions.")
    name: str = Field(description="Display name.")
    role: StaffRole = Field(description="REGISTRAR or DEPUTY_REGISTRAR.")
    active: bool = Field(default=True, description="True when the appointee may currently sign permit decisions.")


def _seed_applications() -> Dict[str, ReceivedPermitApplication]:
    record = ReceivedPermitApplication(
        record_key=_row_key("DPA-2026-0217", 1),
        application_id="DPA-2026-0217",
        application_version=1,
        supersedes_version=None,
        record_action="SUBMIT",
        case_ref="DEC-2026-0146",
        disposition_type="CREMATION",
        requested_provider_id="FAC-CRM-02",
        requested_provider_name="Green Mountain Crematory",
        state_file_number="VT-2026-011482",
        decedent_name="Margaret A. Doyle",
        decedent_date_of_birth="1941-07-02",
        death_date="2026-03-09",
        death_place_type="HOSPITAL",
        death_place_facility_id="FAC-WVM-01",
        release_id="REL-2026-0092",
        release_version=1,
        requested_by_staff_id="FH-ARR-07",
        submitted_at="2026-03-10T13:20:00Z",
    )
    return {record.record_key: record}


def _seed_providers() -> Dict[str, ProviderRegistration]:
    rows = [
        ProviderRegistration(
            provider_id="FAC-CRM-02",
            provider_name="Green Mountain Crematory",
            provider_type="CREMATORY",
            active=True,
            registration_basis="26 V.S.A. § 1211",
        ),
        ProviderRegistration(
            provider_id="FAC-CEM-07",
            provider_name="Willow Rest Cemetery",
            provider_type="CEMETERY",
            active=True,
            registration_basis="Reference only; no interment record exchanged.",
        ),
    ]
    return {row.provider_id: row for row in rows}


def _seed_facilities() -> Dict[str, FacilityReference]:
    rows = [
        FacilityReference(facility_id="FAC-FH-014", facility_name="Cedar Brook Funeral Home"),
        FacilityReference(facility_id="FAC-CRM-02", facility_name="Green Mountain Crematory"),
        FacilityReference(facility_id="FAC-CEM-07", facility_name="Willow Rest Cemetery"),
    ]
    return {row.facility_id: row for row in rows}


def _seed_staff() -> Dict[str, RegistrarStaff]:
    rows = [
        RegistrarStaff(registrar_id="REG-0031", name="County Registrar", role="REGISTRAR", active=True),
        RegistrarStaff(registrar_id="REG-0042", name="Deputy Registrar", role="DEPUTY_REGISTRAR", active=True),
    ]
    return {row.registrar_id: row for row in rows}


class WinooskiCountyVitalRecordsState(BaseModel):
    """Complete registrar state: received wires, decisions, bookings, and reference rows."""

    current_time: str = Field(default=OPENING_TIME, description="ISO 8601 timestamp of the registrar's current instant; the runtime advances it.")
    applications: Dict[str, ReceivedPermitApplication] = Field(default_factory=_seed_applications, description="Received permit application versions, keyed by record_key.")
    permits: Dict[str, PermitDecision] = Field(default_factory=dict, description="Permit decision versions, keyed by record_key.")
    filings: Dict[str, ReceivedCremationRecord] = Field(default_factory=dict, description="Received cremation record filing versions, keyed by record_key.")
    bookings: Dict[str, PermitBooking] = Field(default_factory=dict, description="Local permit booking ledger, keyed by booking_id.")
    providers: Dict[str, ProviderRegistration] = Field(default_factory=_seed_providers, description="Disposition provider registrations, keyed by provider_id.")
    facilities: Dict[str, FacilityReference] = Field(default_factory=_seed_facilities, description="Verbatim facility reference rows, keyed by facility_id.")
    staff: Dict[str, RegistrarStaff] = Field(default_factory=_seed_staff, description="Registrar and deputy roster, keyed by registrar_id.")


DATABASE_SCHEMA = [
    ReceivedPermitApplication,
    PermitDecision,
    ReceivedCremationRecord,
    PermitBooking,
    ProviderRegistration,
    FacilityReference,
    RegistrarStaff,
    WinooskiCountyVitalRecordsState,
]


AUTHORING_POLICY = {
    "seed": ["/applications", "/permits", "/filings", "/bookings"],
    "advance": ["/applications", "/filings"],
    "protected": [
        "/applications/*/application_id",
        "/applications/*/application_version",
        "/applications/*/supersedes_version",
        "/applications/*/record_action",
        "/permits/*/permit_id",
        "/permits/*/permit_version",
        "/permits/*/supersedes_version",
        "/filings/*/filing_id",
        "/filings/*/filing_version",
        "/filings/*/supersedes_version",
        "/bookings/*/booking_id",
    ],
    "collections": {
        "/applications": {"key": "record_key"},
        "/permits": {"key": "record_key"},
        "/filings": {"key": "record_key"},
        "/bookings": {"key": "booking_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check registrar-owned invariants on an authored state; raises ValueError when violated."""
    if not isinstance(after, dict):
        raise ValueError("Authored state must be a JSON object.")

    applications = after.get("applications") or {}
    permits = after.get("permits") or {}
    filings = after.get("filings") or {}
    bookings = after.get("bookings") or {}

    families = (
        (applications, "applications", "record_key", "application_id", "application_version"),
        (permits, "permits", "record_key", "permit_id", "permit_version"),
        (filings, "filings", "record_key", "filing_id", "filing_version"),
    )
    grouped: Dict[str, Dict[str, List[dict]]] = {}
    for rows, label, key_field, id_field, version_field in families:
        if not isinstance(rows, dict):
            raise ValueError(f"{label} must be an object keyed by {key_field}.")
        by_id: Dict[str, List[dict]] = {}
        for key, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError(f"{label}[{key}] must be a JSON object.")
            if row.get(key_field) != key:
                raise ValueError(
                    f"{label}[{key}].{key_field} must equal the row key {key!r}; got {row.get(key_field)!r}."
                )
            version = row.get(version_field)
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise ValueError(f"{label}[{key}].{version_field} must be an integer >= 1; got {version!r}.")
            business_id = row.get(id_field)
            if not isinstance(business_id, str) or not business_id:
                raise ValueError(f"{label}[{key}].{id_field} must be a non-empty string; got {business_id!r}.")
            if key != _row_key(business_id, version):
                raise ValueError(f"{label}[{key}] must be keyed by {_row_key(business_id, version)!r}.")
            by_id.setdefault(business_id, []).append(row)
        grouped[label] = by_id
        for business_id, versions in by_id.items():
            versions.sort(key=lambda r: r[version_field])
            numbers = [r[version_field] for r in versions]
            if numbers != list(range(1, len(numbers) + 1)):
                raise ValueError(
                    f"{label} {business_id} holds versions {numbers}; versions must be contiguous from 1 "
                    f"(next accepted version is {len(numbers) + 1})."
                )
            for row in versions:
                number = row[version_field]
                expected = None if number == 1 else number - 1
                if row.get("supersedes_version") != expected:
                    raise ValueError(
                        f"{label}[{_row_key(business_id, number)}].supersedes_version must be {expected!r}; "
                        f"got {row.get('supersedes_version')!r}."
                    )

    for key, row in applications.items():
        number = row["application_version"]
        action = row.get("record_action")
        if action not in RECORD_ACTIONS:
            raise ValueError(f"applications[{key}].record_action must be one of {RECORD_ACTIONS}; got {action!r}.")
        if number == 1 and action != "SUBMIT":
            raise ValueError(f"applications[{key}].record_action must be SUBMIT on version 1; got {action!r}.")
        if number > 1 and action == "SUBMIT":
            raise ValueError(f"applications[{key}].record_action must be CORRECT or WITHDRAW after version 1; got {action!r}.")
        if row.get("disposition_type") not in DISPOSITION_TYPES:
            raise ValueError(
                f"applications[{key}].disposition_type must be one of {DISPOSITION_TYPES}; "
                f"got {row.get('disposition_type')!r}."
            )
        if row.get("death_place_type") not in DEATH_PLACE_TYPES:
            raise ValueError(
                f"applications[{key}].death_place_type must be one of {DEATH_PLACE_TYPES}; "
                f"got {row.get('death_place_type')!r}."
            )
        for date_field in ("decedent_date_of_birth", "death_date"):
            value = row.get(date_field)
            if not isinstance(value, str) or not _DATE_RE.match(value):
                raise ValueError(f"applications[{key}].{date_field} must be YYYY-MM-DD; got {value!r}.")

    for business_id, versions in grouped["applications"].items():
        first = versions[0]
        for row in versions[1:]:
            for field in APP_IDENTITY_FIELDS:
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"applications {business_id} version {row['application_version']} changes {field} to "
                        f"{row.get(field)!r}; version 1 has {first.get(field)!r}. Identity, case_ref and "
                        f"disposition_type changes need a new application_id."
                    )

    for key, row in permits.items():
        app_key = _row_key(str(row.get("application_id")), row.get("application_version"))
        if app_key not in applications:
            raise ValueError(
                f"permits[{key}] cites application {row.get('application_id')!r} version "
                f"{row.get('application_version')!r}, which the registrar does not hold; import that "
                f"application version first."
            )
        outcome = row.get("outcome")
        if outcome not in OUTCOMES:
            raise ValueError(f"permits[{key}].outcome must be one of {OUTCOMES}; got {outcome!r}.")
        reason = row.get("outcome_reason")
        if reason is not None and reason not in OUTCOME_REASONS:
            raise ValueError(f"permits[{key}].outcome_reason must be one of {OUTCOME_REASONS} or null; got {reason!r}.")
        if outcome == "ISSUED":
            if not row.get("permit_number"):
                raise ValueError(f"permits[{key}] is ISSUED but carries no permit_number; ISSUED rows need CR-/BR- numbers.")
            if not row.get("valid_through"):
                raise ValueError(f"permits[{key}] is ISSUED but carries no valid_through date.")
            copies = row.get("certified_copies")
            if isinstance(copies, bool) or not isinstance(copies, int) or copies < 1:
                raise ValueError(f"permits[{key}].certified_copies must be an integer >= 1 while ISSUED; got {copies!r}.")
            if reason is not None:
                raise ValueError(f"permits[{key}].outcome_reason must be null while ISSUED; got {reason!r}.")
        else:
            if row.get("permit_number") is not None:
                raise ValueError(f"permits[{key}] has outcome {outcome} and must carry a null permit_number; got {row.get('permit_number')!r}.")
            if row.get("valid_through") is not None:
                raise ValueError(f"permits[{key}] has outcome {outcome} and must carry a null valid_through; got {row.get('valid_through')!r}.")
            copies = row.get("certified_copies")
            if copies not in (0, None):
                raise ValueError(f"permits[{key}].certified_copies must be 0 while outcome is {outcome}; got {copies!r}.")
            if reason is None:
                raise ValueError(f"permits[{key}] has outcome {outcome} and needs a non-null outcome_reason from {OUTCOME_REASONS}.")
            if reason == "MEDICAL_EXAMINER_HOLD" and outcome != "DENIED":
                raise ValueError(f"permits[{key}] uses MEDICAL_EXAMINER_HOLD with outcome {outcome}; a hold must be recorded as DENIED.")

    for business_id, versions in grouped["permits"].items():
        previous = None
        for row in versions:
            if (previous is not None and previous.get("outcome") == "ISSUED"
                    and row.get("outcome") == "ISSUED"
                    and row.get("permit_number") != previous.get("permit_number")):
                raise ValueError(
                    f"permits {business_id} version {row['permit_version']} changes permit_number from "
                    f"{previous.get('permit_number')!r} to {row.get('permit_number')!r} while the outcome "
                    f"stays ISSUED; keep {previous.get('permit_number')!r}."
                )
            previous = row

    for key, row in bookings.items():
        if row.get("booking_id") != key:
            raise ValueError(f"bookings[{key}].booking_id must equal the row key {key!r}; got {row.get('booking_id')!r}.")
        filing_key = _row_key(str(row.get("filing_id")), row.get("filing_version"))
        if filing_key not in filings:
            raise ValueError(
                f"bookings[{key}] cites filing {row.get('filing_id')!r} version {row.get('filing_version')!r}, "
                f"which the registrar does not hold; import that filing version first."
            )
        if not isinstance(row.get("exception_codes"), list):
            raise ValueError(f"bookings[{key}].exception_codes must be a list of local exception codes.")


# --------------------------------------------------------------------------------------
# Serializers (public contract only)
# --------------------------------------------------------------------------------------


def _app_payload(app: ReceivedPermitApplication, is_current: bool) -> dict:
    return {
        "application_id": app.application_id,
        "application_version": app.application_version,
        "supersedes_version": app.supersedes_version,
        "record_action": app.record_action,
        "case_ref": app.case_ref,
        "disposition_type": app.disposition_type,
        "requested_provider_id": app.requested_provider_id,
        "requested_provider_name": app.requested_provider_name,
        "state_file_number": app.state_file_number,
        "decedent_name": app.decedent_name,
        "decedent_date_of_birth": app.decedent_date_of_birth,
        "death_date": app.death_date,
        "death_place_type": app.death_place_type,
        "death_place_facility_id": app.death_place_facility_id,
        "release_id": app.release_id,
        "release_version": app.release_version,
        "requested_by_staff_id": app.requested_by_staff_id,
        "submitted_at": app.submitted_at,
        "is_current": is_current,
    }


def _permit_payload(permit: PermitDecision) -> dict:
    return {
        "permit_id": permit.permit_id,
        "permit_version": permit.permit_version,
        "supersedes_version": permit.supersedes_version,
        "application_id": permit.application_id,
        "application_version": permit.application_version,
        "case_ref": permit.case_ref,
        "disposition_type": permit.disposition_type,
        "outcome": permit.outcome,
        "permit_number": permit.permit_number,
        "valid_through": permit.valid_through,
        "certified_copies": permit.certified_copies,
        "outcome_reason": permit.outcome_reason,
        "issued_at": permit.issued_at,
        "registrar_id": permit.registrar_id,
        "revision_deadline": permit.revision_deadline,
    }


def _permit_wire(permit: PermitDecision) -> dict:
    payload = _permit_payload(permit)
    payload.pop("revision_deadline")
    return payload


def _filing_payload(filing: ReceivedCremationRecord, is_current: bool) -> dict:
    return {
        "filing_id": filing.filing_id,
        "filing_version": filing.filing_version,
        "supersedes_version": filing.supersedes_version,
        "cremation_id": filing.cremation_id,
        "cremation_version": filing.cremation_version,
        "permit_id": filing.permit_id,
        "permit_version": filing.permit_version,
        "case_ref": filing.case_ref,
        "cremated_at": filing.cremated_at,
        "retort_id": filing.retort_id,
        "cremains_weight_grams": filing.cremains_weight_grams,
        "filed_by_staff_id": filing.filed_by_staff_id,
        "filed_at": filing.filed_at,
        "is_current": is_current,
    }


# --------------------------------------------------------------------------------------
# Tool class
# --------------------------------------------------------------------------------------


class WinooskiCountyVitalRecords:
    """Winooski County vital records registrar desk."""

    def __init__(self, config: dict):
        self.config = WinooskiCountyVitalRecordsState(**config)

    # ---------------------------------------------------------------- state helpers

    def _now(self) -> datetime:
        return _parse_wire_ts(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _app_versions(self, application_id: str) -> List[ReceivedPermitApplication]:
        rows = [a for a in self.config.applications.values() if a.application_id == application_id]
        rows.sort(key=lambda a: a.application_version)
        return rows

    def _current_app(self, application_id: str) -> Optional[ReceivedPermitApplication]:
        rows = self._app_versions(application_id)
        return rows[-1] if rows else None

    def _permit_versions(self, permit_id: str) -> List[PermitDecision]:
        rows = [p for p in self.config.permits.values() if p.permit_id == permit_id]
        rows.sort(key=lambda p: p.permit_version)
        return rows

    def _current_permit(self, permit_id: str) -> Optional[PermitDecision]:
        rows = self._permit_versions(permit_id)
        return rows[-1] if rows else None

    def _permit_ids_for_application(self, application_id: str) -> List[str]:
        return sorted({p.permit_id for p in self.config.permits.values() if p.application_id == application_id})

    def _decision_for_application(self, application_id: str) -> Optional[PermitDecision]:
        permit_ids = self._permit_ids_for_application(application_id)
        if not permit_ids:
            return None
        return self._current_permit(permit_ids[0])

    def _filing_versions(self, filing_id: str) -> List[ReceivedCremationRecord]:
        rows = [f for f in self.config.filings.values() if f.filing_id == filing_id]
        rows.sort(key=lambda f: f.filing_version)
        return rows

    def _current_filing(self, filing_id: str) -> Optional[ReceivedCremationRecord]:
        rows = self._filing_versions(filing_id)
        return rows[-1] if rows else None

    def _current_hold(self, case_ref: str, exclude_permit_id: Optional[str] = None) -> Optional[PermitDecision]:
        for permit_id in sorted({p.permit_id for p in self.config.permits.values()}):
            if permit_id == exclude_permit_id:
                continue
            current = self._current_permit(permit_id)
            if current is None:
                continue
            if (current.case_ref == case_ref and current.outcome == "DENIED"
                    and current.outcome_reason == "MEDICAL_EXAMINER_HOLD"):
                return current
        return None

    def _issuance_defects(self, app: ReceivedPermitApplication,
                          exclude_permit_id: Optional[str] = None) -> List[dict]:
        defects: List[dict] = []
        current = self._current_app(app.application_id)
        if current is None or current.application_version != app.application_version:
            defects.append({
                "outcome_reason": "OTHER",
                "field": "application_version",
                "message": (
                    f"Application {app.application_id} version {app.application_version} is not the current "
                    f"version ({'none held' if current is None else 'current is version %d' % current.application_version})."
                ),
            })
        if app.record_action == "WITHDRAW":
            defects.append({
                "outcome_reason": "OTHER",
                "field": "record_action",
                "message": f"Application {app.application_id} version {app.application_version} is a WITHDRAW version and cannot be issued.",
            })

        core_missing: List[str] = []
        if not app.decedent_name.strip():
            core_missing.append("decedent_name")
        if not app.decedent_date_of_birth.strip():
            core_missing.append("decedent_date_of_birth")
        if not app.death_date.strip():
            core_missing.append("death_date")
        if app.death_place_type in ("HOSPITAL", "HOSPICE_FACILITY"):
            if not (app.death_place_facility_id or "").strip():
                core_missing.append("death_place_facility_id")
        elif app.death_place_facility_id is not None:
            core_missing.append("death_place_facility_id")
        if core_missing:
            defects.append({
                "outcome_reason": "INCOMPLETE_CERTIFICATE_FACTS",
                "field": core_missing[0],
                "message": "Core certificate facts are incomplete: " + ", ".join(core_missing) + ".",
            })

        if not _STATE_FILE_RE.match((app.state_file_number or "").strip()):
            defects.append({
                "outcome_reason": "INCOMPLETE_CERTIFICATE_FACTS",
                "field": "state_file_number",
                "message": f"state_file_number {app.state_file_number!r} is not in VT-YYYY-NNNNNN form.",
            })

        if not (app.release_id or "").strip() or app.release_version < 1:
            defects.append({
                "outcome_reason": "MISSING_RELEASE_REFERENCE",
                "field": "release_id",
                "message": "release_id and release_version are required for issuance.",
            })

        required_type = "CREMATORY" if app.disposition_type == "CREMATION" else "CEMETERY"
        provider = self.config.providers.get(app.requested_provider_id)
        if provider is None:
            defects.append({
                "outcome_reason": "DISPOSITION_NOT_PERMITTED",
                "field": "requested_provider_id",
                "message": f"Provider {app.requested_provider_id!r} is not registered with the county registrar.",
            })
        elif not provider.active or provider.provider_type != required_type:
            defects.append({
                "outcome_reason": "DISPOSITION_NOT_PERMITTED",
                "field": "requested_provider_id",
                "message": (
                    f"Provider {app.requested_provider_id!r} is not an active {required_type}; "
                    f"{app.disposition_type} may not be released to it."
                ),
            })

        hold = self._current_hold(app.case_ref, exclude_permit_id)
        if hold is not None:
            defects.append({
                "outcome_reason": "MEDICAL_EXAMINER_HOLD",
                "field": "case_ref",
                "message": (
                    f"Case {app.case_ref} carries a medical-examiner hold recorded by permit {hold.permit_id} "
                    f"version {hold.permit_version}."
                ),
            })
        return defects

    def _next_permit_id(self, year: int) -> str:
        taken = set()
        for permit in self.config.permits.values():
            taken.add(permit.permit_id)
        for filing in self.config.filings.values():
            taken.add(filing.permit_id)
        for booking in self.config.bookings.values():
            taken.add(booking.permit_id)
        prefix = f"PMT-{year}-"
        used = set()
        for value in taken:
            if isinstance(value, str) and value.startswith(prefix) and value[len(prefix):].isdigit():
                used.add(int(value[len(prefix):]))
        sequence = 1
        while sequence in used:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _next_permit_number(self, disposition_type: str, year: int) -> str:
        prefix = f"{'CR' if disposition_type == 'CREMATION' else 'BR'}-{year}-"
        taken = set()
        for permit in self.config.permits.values():
            if permit.permit_number:
                taken.add(permit.permit_number)
        used = set()
        for value in taken:
            if value.startswith(prefix) and value[len(prefix):].isdigit():
                used.add(int(value[len(prefix):]))
        sequence = 1
        while sequence in used:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _next_booking_id(self) -> str:
        prefix = f"BKG-{self._today().year}-"
        used = set()
        for value in self.config.bookings:
            if value.startswith(prefix) and value[len(prefix):].isdigit():
                used.add(int(value[len(prefix):]))
        sequence = 1
        while sequence in used:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _booking_view(self, booking: PermitBooking) -> dict:
        current = self._current_permit(booking.permit_id)
        return {
            "booking_id": booking.booking_id,
            "permit_id": booking.permit_id,
            "permit_version": booking.permit_version,
            "filing_id": booking.filing_id,
            "filing_version": booking.filing_version,
            "booked_at": booking.booked_at,
            "exception_codes": list(booking.exception_codes),
            "superseded_at": booking.superseded_at,
            "superseded_by_filing_version": booking.superseded_by_filing_version,
            "permit_version_current": current is not None and current.permit_version == booking.permit_version,
            "booking_status": "CURRENT" if booking.superseded_at is None else "SUPERSEDED",
        }

    def _bookings_for_permit(self, permit_id: str) -> List[PermitBooking]:
        rows = [b for b in self.config.bookings.values() if b.permit_id == permit_id]
        rows.sort(key=lambda b: b.booking_id)
        return rows

    def _bookings_for_filing(self, filing_id: str) -> List[PermitBooking]:
        rows = [b for b in self.config.bookings.values() if b.filing_id == filing_id]
        rows.sort(key=lambda b: b.booking_id)
        return rows

    def _disposition_evidenced(self, permit: PermitDecision) -> bool:
        if permit.outcome != "ISSUED":
            return False
        current = self._current_permit(permit.permit_id)
        if current is None or current.permit_version != permit.permit_version:
            return False
        for booking in self._bookings_for_permit(permit.permit_id):
            if booking.superseded_at is not None:
                continue
            if booking.permit_version != permit.permit_version:
                continue
            if booking.exception_codes:
                continue
            current_filing = self._current_filing(booking.filing_id)
            if current_filing is not None and current_filing.filing_version == booking.filing_version:
                return True
        return False

    # ---------------------------------------------------------------------- imports

    @tool
    def import_permit_application(
        self,
        application_id: str,
        application_version: int,
        supersedes_version: Optional[int],
        record_action: RecordAction,
        case_ref: str,
        disposition_type: DispositionType,
        requested_provider_id: str,
        requested_provider_name: str,
        state_file_number: str,
        decedent_name: str,
        decedent_date_of_birth: str,
        death_date: str,
        death_place_type: DeathPlaceType,
        death_place_facility_id: Optional[str],
        release_id: str,
        release_version: int,
        requested_by_staff_id: str,
        submitted_at: str,
    ) -> dict:
        """Receive one versioned disposition permit application from Cedar Brook Funeral Home.

        Stores the flat handoff payload verbatim and makes the highest application_version current.
        Version 1 must be SUBMIT with a null supersedes_version; later versions must be CORRECT or
        WITHDRAW, advance by exactly one, and name the current version. Corrections are accepted only
        while no decision exists or the current decision is REVISION_REQUIRED, and case_ref, decedent
        identity and disposition_type cannot change within one application_id.

        Args:
            application_id: Application business id from the funeral-home wire, e.g. DPA-2026-0217.
            application_version: Integer >= 1; version 1 starts a new application family.
            supersedes_version: Null on version 1; on later versions the immediately preceding application_version.
            record_action: SUBMIT, CORRECT, or WITHDRAW.
            case_ref: DEC-YYYY-NNNN carried verbatim; a citation, not a lookup key.
            disposition_type: BURIAL or CREMATION.
            requested_provider_id: Provider id named on the application, e.g. FAC-CRM-02.
            requested_provider_name: Provider display name carried verbatim.
            state_file_number: State EDRS death-certificate number, VT-YYYY-NNNNNN.
            decedent_name: Decedent name as filed by the funeral home.
            decedent_date_of_birth: Calendar date in America/New_York, YYYY-MM-DD.
            death_date: Calendar date of death in America/New_York, YYYY-MM-DD.
            death_place_type: HOSPITAL, RESIDENCE, HOSPICE_FACILITY, or OTHER.
            death_place_facility_id: Facility id; non-null for HOSPITAL or HOSPICE_FACILITY and null otherwise.
            release_id: Citation to the release that authorized custody.
            release_version: Version of the cited release, integer >= 1.
            requested_by_staff_id: Funeral-home staff id as supplied on the wire.
            submitted_at: ISO 8601 UTC timestamp ending in Z, no later than current_time.

        Returns:
            The stored application version with every wire field plus is_current, or an error envelope
            carrying a code such as DUPLICATE_IMPORT or APPLICATION_CLOSED and no state change.
        """
        try:
            application_id = _as_str(application_id, "application_id")
            if not application_id.strip():
                raise _Refusal("INVALID_ARGUMENT", "application_id must be a non-empty string.", "application_id")
            application_version = _as_int(application_version, "application_version", 1)
            supersedes = _as_opt_int(supersedes_version, "supersedes_version", 1)
            record_action = _as_enum(record_action, "record_action", RECORD_ACTIONS)
            case_ref = _as_str(case_ref, "case_ref")
            disposition_type = _as_enum(disposition_type, "disposition_type", DISPOSITION_TYPES)
            requested_provider_id = _as_str(requested_provider_id, "requested_provider_id")
            requested_provider_name = _as_str(requested_provider_name, "requested_provider_name")
            state_file_number = _as_str(state_file_number, "state_file_number")
            decedent_name = _as_str(decedent_name, "decedent_name")
            decedent_date_of_birth = _as_str(decedent_date_of_birth, "decedent_date_of_birth")
            death_date = _as_str(death_date, "death_date")
            death_place_type = _as_enum(death_place_type, "death_place_type", DEATH_PLACE_TYPES)
            facility_id = _as_opt_str(death_place_facility_id, "death_place_facility_id")
            release_id = _as_str(release_id, "release_id")
            release_version = _as_int(release_version, "release_version", 1)
            requested_by_staff_id = _as_str(requested_by_staff_id, "requested_by_staff_id")
            submitted_at = _as_str(submitted_at, "submitted_at")

            birth = _parse_date(decedent_date_of_birth, "decedent_date_of_birth")
            died = _parse_date(death_date, "death_date")
            submitted_dt = _parse_wire_ts(submitted_at, "submitted_at")
            if submitted_dt > self._now():
                raise _Refusal(
                    "SUBMITTED_IN_FUTURE",
                    f"submitted_at {submitted_at} is later than current_time {self.config.current_time}.",
                    "submitted_at",
                )
            if died > _local_date(submitted_dt):
                raise _Refusal(
                    "DEATH_DATE_AFTER_SUBMISSION",
                    f"death_date {death_date} is later than the America/New_York date of submitted_at ({_local_date(submitted_dt).isoformat()}).",
                    "death_date",
                )
            if birth > died:
                raise _Refusal(
                    "BIRTH_AFTER_DEATH",
                    f"decedent_date_of_birth {decedent_date_of_birth} is later than death_date {death_date}.",
                    "decedent_date_of_birth",
                )

            key = _row_key(application_id, application_version)
            if key in self.config.applications:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Application {application_id} version {application_version} already exists.",
                    "application_version",
                )

            family = self._app_versions(application_id)
            if not family:
                if application_version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_INVALID",
                        f"Application {application_id} has no held versions; the first version must be 1, not {application_version}.",
                        "application_version",
                    )
                if record_action != "SUBMIT":
                    raise _Refusal(
                        "RECORD_ACTION_INVALID",
                        f"Version 1 of application {application_id} must use record_action SUBMIT; got {record_action}.",
                        "record_action",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "SUPERSEDES_INVALID",
                        f"Version 1 of application {application_id} must carry a null supersedes_version; got {supersedes}.",
                        "supersedes_version",
                    )
            else:
                current = family[-1]
                if record_action == "SUBMIT":
                    raise _Refusal(
                        "RECORD_ACTION_INVALID",
                        f"Application {application_id} already holds version {current.application_version}; later versions must use CORRECT or WITHDRAW.",
                        "record_action",
                    )
                if application_version != current.application_version + 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_INVALID",
                        f"application_version must be {current.application_version + 1}, the next version after the current {current.application_version}; got {application_version}.",
                        "application_version",
                    )
                if supersedes != current.application_version:
                    raise _Refusal(
                        "SUPERSEDES_INVALID",
                        f"supersedes_version must equal the current application_version {current.application_version}; got {supersedes}.",
                        "supersedes_version",
                    )
                if current.record_action == "WITHDRAW":
                    raise _Refusal(
                        "APPLICATION_CLOSED",
                        f"Application {application_id} version {current.application_version} is WITHDRAW; no further versions are accepted.",
                        "record_action",
                    )
                decision = self._decision_for_application(application_id)
                if decision is not None and decision.outcome in ("ISSUED", "DENIED"):
                    raise _Refusal(
                        "APPLICATION_CLOSED",
                        f"Application {application_id} is closed by permit {decision.permit_id} version {decision.permit_version} with outcome {decision.outcome}.",
                        "application_id",
                    )
                for field, new_value, old_value in (
                    ("case_ref", case_ref, current.case_ref),
                    ("decedent_name", decedent_name, current.decedent_name),
                    ("decedent_date_of_birth", decedent_date_of_birth, current.decedent_date_of_birth),
                    ("disposition_type", disposition_type, current.disposition_type),
                ):
                    if new_value != old_value:
                        raise _Refusal(
                            "IDENTITY_CHANGE_NOT_ALLOWED",
                            f"{field} cannot change within application {application_id}: got {new_value!r} but version {current.application_version} has {old_value!r}. Withdraw this application and submit a new application_id.",
                            field,
                        )

            record = ReceivedPermitApplication(
                record_key=key,
                application_id=application_id,
                application_version=application_version,
                supersedes_version=supersedes,
                record_action=record_action,
                case_ref=case_ref,
                disposition_type=disposition_type,
                requested_provider_id=requested_provider_id,
                requested_provider_name=requested_provider_name,
                state_file_number=state_file_number,
                decedent_name=decedent_name,
                decedent_date_of_birth=decedent_date_of_birth,
                death_date=death_date,
                death_place_type=death_place_type,
                death_place_facility_id=facility_id,
                release_id=release_id,
                release_version=release_version,
                requested_by_staff_id=requested_by_staff_id,
                submitted_at=submitted_at,
            )
            self.config.applications[key] = record
            return _app_payload(record, True)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def import_cremation_record(
        self,
        filing_id: str,
        filing_version: int,
        supersedes_version: Optional[int],
        cremation_id: str,
        cremation_version: int,
        permit_id: str,
        permit_version: int,
        case_ref: str,
        cremated_at: str,
        retort_id: RetortId,
        cremains_weight_grams: int,
        filed_by_staff_id: str,
        filed_at: str,
    ) -> dict:
        """Receive one versioned cremation record filing from Green Mountain Crematory.

        Stores the flat handoff payload verbatim and makes the highest filing_version current. Version 1
        must carry a null supersedes_version; later versions advance by exactly one and name the current
        version, and may re-cite a reissued cremation_id and cremation_version. Any current booking for the
        same filing_id is marked superseded and stays readable. The filing is not booked by this tool.

        Args:
            filing_id: Cremation filing business id, e.g. CF-2026-0033.
            filing_version: Integer >= 1; version 1 starts a new filing family.
            supersedes_version: Null on version 1; on later versions the immediately preceding filing_version.
            cremation_id: Crematory completion id cited by the filing, e.g. CRM-2026-0061.
            cremation_version: Version of the cited completion, integer >= 1.
            permit_id: Permit decision id cited by the filing.
            permit_version: Permit decision version cited by the filing, integer >= 1.
            case_ref: DEC-YYYY-NNNN carried verbatim.
            cremated_at: ISO 8601 UTC timestamp ending in Z, no later than current_time.
            retort_id: CR-01 or CR-02.
            cremains_weight_grams: Integer number of grams.
            filed_by_staff_id: Crematory staff id that filed the record.
            filed_at: ISO 8601 UTC timestamp ending in Z, no later than current_time and no earlier than cremated_at.

        Returns:
            The stored filing version with every wire field plus is_current and the superseded_booking_ids,
            or an error envelope such as DUPLICATE_IMPORT with no state change.
        """
        try:
            filing_id = _as_str(filing_id, "filing_id")
            if not filing_id.strip():
                raise _Refusal("INVALID_ARGUMENT", "filing_id must be a non-empty string.", "filing_id")
            filing_version = _as_int(filing_version, "filing_version", 1)
            supersedes = _as_opt_int(supersedes_version, "supersedes_version", 1)
            cremation_id = _as_str(cremation_id, "cremation_id")
            cremation_version = _as_int(cremation_version, "cremation_version", 1)
            permit_id = _as_str(permit_id, "permit_id")
            permit_version = _as_int(permit_version, "permit_version", 1)
            case_ref = _as_str(case_ref, "case_ref")
            cremated_at = _as_str(cremated_at, "cremated_at")
            retort_id = _as_enum(retort_id, "retort_id", RETORT_IDS)
            cremains_weight_grams = _as_int(cremains_weight_grams, "cremains_weight_grams", 0)
            filed_by_staff_id = _as_str(filed_by_staff_id, "filed_by_staff_id")
            filed_at = _as_str(filed_at, "filed_at")

            cremated_dt = _parse_wire_ts(cremated_at, "cremated_at")
            filed_dt = _parse_wire_ts(filed_at, "filed_at")
            now = self._now()
            if cremated_dt > now:
                raise _Refusal(
                    "CREMATION_IN_FUTURE",
                    f"cremated_at {cremated_at} is later than current_time {self.config.current_time}.",
                    "cremated_at",
                )
            if filed_dt > now:
                raise _Refusal(
                    "FILED_IN_FUTURE",
                    f"filed_at {filed_at} is later than current_time {self.config.current_time}.",
                    "filed_at",
                )
            if cremated_dt > filed_dt:
                raise _Refusal(
                    "FILED_BEFORE_CREMATION",
                    f"filed_at {filed_at} is earlier than cremated_at {cremated_at}.",
                    "filed_at",
                )

            key = _row_key(filing_id, filing_version)
            if key in self.config.filings:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Cremation record filing {filing_id} version {filing_version} already exists.",
                    "filing_version",
                )
            family = self._filing_versions(filing_id)
            if not family:
                if filing_version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_INVALID",
                        f"Filing {filing_id} has no held versions; the first version must be 1, not {filing_version}.",
                        "filing_version",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "SUPERSEDES_INVALID",
                        f"Version 1 of filing {filing_id} must carry a null supersedes_version; got {supersedes}.",
                        "supersedes_version",
                    )
            else:
                current = family[-1]
                if filing_version != current.filing_version + 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_INVALID",
                        f"filing_version must be {current.filing_version + 1}, the next version after the current {current.filing_version}; got {filing_version}.",
                        "filing_version",
                    )
                if supersedes != current.filing_version:
                    raise _Refusal(
                        "SUPERSEDES_INVALID",
                        f"supersedes_version must equal the current filing_version {current.filing_version}; got {supersedes}.",
                        "supersedes_version",
                    )

            record = ReceivedCremationRecord(
                record_key=key,
                filing_id=filing_id,
                filing_version=filing_version,
                supersedes_version=supersedes,
                cremation_id=cremation_id,
                cremation_version=cremation_version,
                permit_id=permit_id,
                permit_version=permit_version,
                case_ref=case_ref,
                cremated_at=cremated_at,
                retort_id=retort_id,
                cremains_weight_grams=cremains_weight_grams,
                filed_by_staff_id=filed_by_staff_id,
                filed_at=filed_at,
            )

            superseded_booking_ids: List[str] = []
            updated_bookings: Dict[str, PermitBooking] = {}
            for booking in self._bookings_for_filing(filing_id):
                if booking.superseded_at is not None:
                    continue
                stamp = self.config.current_time
                updated_bookings[booking.booking_id] = booking.model_copy(update={
                    "superseded_at": stamp,
                    "superseded_by_filing_version": filing_version,
                })
                superseded_booking_ids.append(booking.booking_id)

            self.config.filings[key] = record
            for booking_id, updated in updated_bookings.items():
                self.config.bookings[booking_id] = updated

            payload = _filing_payload(record, True)
            payload["superseded_booking_ids"] = superseded_booking_ids
            return payload
        except _Refusal as refusal:
            return refusal.payload

    # -------------------------------------------------------------------- decisions

    @tool
    def preview_permit_application(self, application_id: str, application_version: int) -> dict:
        """Compute whether a cited application version can be issued, without writing state.

        Evaluates the citation's currentness, withdrawal, core certificate facts, state file number
        format, release citation, permitted provider for the disposition, and any medical-examiner hold,
        returning ordered defects that map to outcome_reason codes. Corrections are acceptable only while
        the cited version is current and not withdrawn and either no decision exists or the current
        decision is REVISION_REQUIRED; a lapsed revision deadline is reported but never blocks them.

        Args:
            application_id: Application business id to preview.
            application_version: Exact application version to preview.

        Returns:
            An object with is_current, record_action, eligible_for_issuance, ordered defects,
            corrections_acceptable, current_decision, revision_deadline and revision_deadline_passed.
        """
        try:
            application_id = _as_str(application_id, "application_id")
            application_version = _as_int(application_version, "application_version", 1)
            app = self.config.applications.get(_row_key(application_id, application_version))
            if app is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No permit application version matches {application_id} version {application_version}.",
                    "application_version",
                )
            current = self._current_app(application_id)
            is_current = current is not None and current.application_version == application_version
            defects = self._issuance_defects(app)
            decision = self._decision_for_application(application_id)
            corrections_acceptable = (
                is_current
                and app.record_action != "WITHDRAW"
                and (decision is None or decision.outcome == "REVISION_REQUIRED")
            )
            revision_deadline = None
            if decision is not None and decision.outcome == "REVISION_REQUIRED":
                revision_deadline = decision.revision_deadline
            deadline_passed = False
            if revision_deadline is not None:
                deadline_passed = self._today() > _parse_date(revision_deadline, "revision_deadline")
            current_decision = None
            if decision is not None:
                current_decision = {
                    "permit_id": decision.permit_id,
                    "permit_version": decision.permit_version,
                    "outcome": decision.outcome,
                    "outcome_reason": decision.outcome_reason,
                    "permit_number": decision.permit_number,
                    "valid_through": decision.valid_through,
                    "revision_deadline": decision.revision_deadline,
                }
            return {
                "application_id": app.application_id,
                "application_version": app.application_version,
                "is_current": is_current,
                "record_action": app.record_action,
                "eligible_for_issuance": not defects,
                "defects": defects,
                "corrections_acceptable": corrections_acceptable,
                "current_decision": current_decision,
                "revision_deadline": revision_deadline,
                "revision_deadline_passed": deadline_passed,
            }
        except _Refusal as refusal:
            return refusal.payload

    def _resolve_outcome_fields(self, outcome: str, reason: Optional[str], copies: int,
                                vt_raw: Optional[str], issued_dt: datetime):
        """Validate outcome-specific fields and return (permit_number_placeholder, valid_through, deadline)."""
        if outcome == "ISSUED":
            if reason is not None:
                raise _Refusal("OUTCOME_REASON_NOT_ALLOWED", "outcome_reason must be null when outcome is ISSUED.", "outcome_reason")
            if copies < 1:
                raise _Refusal("CERTIFIED_COPIES_REQUIRED", "certified_copies must be at least 1 when outcome is ISSUED.", "certified_copies")
            local_today = _local_date(issued_dt)
            if vt_raw is None:
                return None, _third_month_end(local_today).isoformat(), None
            valid_through = _parse_date(vt_raw, "valid_through")
            if valid_through < local_today:
                raise _Refusal(
                    "VALID_THROUGH_BEFORE_ISSUANCE",
                    f"valid_through {vt_raw} is before the America/New_York issuance date {local_today.isoformat()}.",
                    "valid_through",
                )
            return None, valid_through.isoformat(), None
        if reason is None:
            raise _Refusal("OUTCOME_REASON_REQUIRED", f"outcome {outcome} requires a non-null outcome_reason from {OUTCOME_REASONS}.", "outcome_reason")
        if reason == "MEDICAL_EXAMINER_HOLD" and outcome != "DENIED":
            raise _Refusal("OUTCOME_REASON_NOT_ALLOWED", "MEDICAL_EXAMINER_HOLD is allowed only with outcome DENIED.", "outcome_reason")
        if vt_raw is not None:
            raise _Refusal("VALID_THROUGH_NOT_ALLOWED", "valid_through must be null unless outcome is ISSUED.", "valid_through")
        if copies != 0:
            raise _Refusal("CERTIFIED_COPIES_NOT_ALLOWED", "certified_copies must be 0 unless outcome is ISSUED.", "certified_copies")
        deadline = None
        if outcome == "REVISION_REQUIRED":
            deadline = (_local_date(issued_dt) + timedelta(days=14)).isoformat()
        return None, None, deadline

    @tool
    def record_permit_decision(
        self,
        application_id: str,
        application_version: int,
        outcome: Outcome,
        outcome_reason: Optional[OutcomeReason],
        registrar_id: str,
        certified_copies: int,
        issued_at: str,
        valid_through: Optional[str] = None,
    ) -> dict:
        """Record the registrar's first versioned permit decision for a current application version.

        The cited application version must be current, not WITHDRAW, and undecided; the registrar must be
        active on the roster; issued_at must be no later than current_time and no earlier than the
        application's submitted_at. ISSUED requires a clean issuance gate, certified_copies >= 1, a null
        outcome_reason, and a valid_through on or after the America/New_York issuance date (defaulted to
        the last day of the third calendar month after it). DENIED and REVISION_REQUIRED require a reason,
        no permit number, no validity date and 0 copies; MEDICAL_EXAMINER_HOLD only with DENIED.

        Args:
            application_id: Application business id being decided.
            application_version: Current application version being decided.
            outcome: ISSUED, DENIED, or REVISION_REQUIRED.
            outcome_reason: Null for ISSUED; otherwise a closed reason code (MEDICAL_EXAMINER_HOLD only with DENIED).
            registrar_id: Active registrar or deputy registrar id from list_reference_data.
            certified_copies: Integer >= 1 for ISSUED; 0 for DENIED or REVISION_REQUIRED.
            issued_at: ISO 8601 UTC timestamp ending in Z, no later than current_time and no earlier than submitted_at.
            valid_through: America/New_York calendar date, inclusive; ISSUED only, null otherwise. Omit to default.

        Returns:
            The stored permit version with its allocated permit_id, permit_number and validity date, or an
            error envelope such as APPLICATION_NOT_ELIGIBLE with an errors array and no state change.
        """
        try:
            application_id = _as_str(application_id, "application_id")
            application_version = _as_int(application_version, "application_version", 1)
            outcome = _as_enum(outcome, "outcome", OUTCOMES)
            reason = None if outcome_reason is None else _as_enum(outcome_reason, "outcome_reason", OUTCOME_REASONS)
            registrar_id = _as_str(registrar_id, "registrar_id")
            certified_copies = _as_int(certified_copies, "certified_copies", 0)
            issued_dt = _parse_wire_ts(issued_at, "issued_at")
            vt_raw = _as_opt_str(valid_through, "valid_through")

            if issued_dt > self._now():
                raise _Refusal(
                    "ISSUED_AT_IN_FUTURE",
                    f"issued_at {issued_at} is later than current_time {self.config.current_time}.",
                    "issued_at",
                )
            app = self.config.applications.get(_row_key(application_id, application_version))
            if app is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No permit application version matches {application_id} version {application_version}.",
                    "application_version",
                )
            current = self._current_app(application_id)
            if current is None or current.application_version != application_version:
                current_version = None if current is None else current.application_version
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_CURRENT",
                    f"Application {application_id} version {application_version} is not current; decide the current version {current_version}.",
                    "application_version",
                )
            if app.record_action == "WITHDRAW":
                raise _Refusal(
                    "APPLICATION_WITHDRAWN",
                    f"Application {application_id} version {application_version} is WITHDRAW and cannot be decided as a live application.",
                    "record_action",
                )
            existing = self._decision_for_application(application_id)
            if existing is not None:
                raise _Refusal(
                    "DECISION_ALREADY_EXISTS",
                    f"Application {application_id} already has permit {existing.permit_id} version {existing.permit_version} with outcome {existing.outcome}; use correct_permit_decision for a new version.",
                    "application_id",
                )
            staff = self.config.staff.get(registrar_id)
            if staff is None or not staff.active:
                raise _Refusal(
                    "REGISTRAR_NOT_AVAILABLE",
                    f"registrar_id {registrar_id!r} is not an active registrar or deputy registrar on the roster.",
                    "registrar_id",
                )
            if issued_dt < _parse_wire_ts(app.submitted_at, "submitted_at"):
                raise _Refusal(
                    "ISSUED_BEFORE_APPLICATION",
                    f"issued_at {issued_at} is earlier than the application's submitted_at {app.submitted_at}.",
                    "issued_at",
                )
            if outcome == "ISSUED":
                defects = self._issuance_defects(app)
                if defects:
                    raise _Refusal(
                        "APPLICATION_NOT_ELIGIBLE",
                        "Application does not meet issuance requirements.",
                        "outcome",
                        errors=defects,
                    )

            _, valid_through, revision_deadline = self._resolve_outcome_fields(
                outcome, reason, certified_copies, vt_raw, issued_dt
            )
            local_issue_date = _local_date(issued_dt)
            permit_number = None
            if outcome == "ISSUED":
                permit_number = self._next_permit_number(app.disposition_type, local_issue_date.year)
            permit_id = self._next_permit_id(local_issue_date.year)

            record = PermitDecision(
                record_key=_row_key(permit_id, 1),
                permit_id=permit_id,
                permit_version=1,
                supersedes_version=None,
                application_id=app.application_id,
                application_version=app.application_version,
                case_ref=app.case_ref,
                disposition_type=app.disposition_type,
                outcome=outcome,
                permit_number=permit_number,
                valid_through=valid_through,
                certified_copies=certified_copies,
                outcome_reason=reason,
                issued_at=_fmt_ts(issued_dt),
                registrar_id=registrar_id,
                revision_deadline=revision_deadline,
            )
            self.config.permits[record.record_key] = record
            return _permit_payload(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_permit_decision(
        self,
        permit_id: str,
        supersedes_version: int,
        application_id: str,
        application_version: int,
        outcome: Outcome,
        outcome_reason: Optional[OutcomeReason],
        registrar_id: str,
        certified_copies: int,
        issued_at: str,
        valid_through: Optional[str] = None,
    ) -> dict:
        """Record a corrected permit decision as a new permit_version of the same permit_id.

        supersedes_version must equal the current highest permit_version, application_id must match the
        permit family, and issued_at must be no later than current_time and no earlier than both the
        superseded version's issued_at and the cited application version's submitted_at. A WITHDRAW
        application version can only be answered with DENIED;
        ISSUED and REVISION_REQUIRED must cite the current non-WITHDRAW application version, and a version
        superseding an ISSUED permit may only keep ISSUED or set DENIED. A hold is recorded as DENIED with
        MEDICAL_EXAMINER_HOLD, which voids permit_number and valid_through; re-issuance allocates a new
        permit_number because the voided number is never reused.

        Args:
            permit_id: Permit decision family being corrected, e.g. PMT-2026-0451.
            supersedes_version: The current permit_version being superseded; must be the highest for the permit_id.
            application_id: Must equal the permit's existing application_id.
            application_version: Application version to cite.
            outcome: ISSUED, DENIED, or REVISION_REQUIRED.
            outcome_reason: Null for ISSUED; otherwise a closed reason code (MEDICAL_EXAMINER_HOLD only with DENIED).
            registrar_id: Active registrar or deputy registrar id from list_reference_data.
            certified_copies: Integer >= 1 for ISSUED; 0 for DENIED or REVISION_REQUIRED.
            issued_at: ISO 8601 UTC timestamp ending in Z, no later than current_time and no earlier than the superseded version's issued_at or the cited application version's submitted_at.
            valid_through: America/New_York calendar date, inclusive; ISSUED only, null otherwise. Omit to default.

        Returns:
            The newly stored permit version with its revised outcome, number, validity date and
            revision_deadline, or an error envelope such as SUPERSEDES_VERSION_NOT_CURRENT with no state change.
        """
        try:
            permit_id = _as_str(permit_id, "permit_id")
            supersedes = _as_int(supersedes_version, "supersedes_version", 1)
            application_id = _as_str(application_id, "application_id")
            application_version = _as_int(application_version, "application_version", 1)
            outcome = _as_enum(outcome, "outcome", OUTCOMES)
            reason = None if outcome_reason is None else _as_enum(outcome_reason, "outcome_reason", OUTCOME_REASONS)
            registrar_id = _as_str(registrar_id, "registrar_id")
            certified_copies = _as_int(certified_copies, "certified_copies", 0)
            issued_dt = _parse_wire_ts(issued_at, "issued_at")
            vt_raw = _as_opt_str(valid_through, "valid_through")

            if issued_dt > self._now():
                raise _Refusal(
                    "ISSUED_AT_IN_FUTURE",
                    f"issued_at {issued_at} is later than current_time {self.config.current_time}.",
                    "issued_at",
                )
            current = self._current_permit(permit_id)
            if current is None:
                raise _Refusal(
                    "PERMIT_NOT_FOUND",
                    f"No permit decision family {permit_id} exists.",
                    "permit_id",
                )
            if supersedes != current.permit_version:
                raise _Refusal(
                    "SUPERSEDES_VERSION_NOT_CURRENT",
                    f"supersedes_version must equal the current highest permit_version {current.permit_version}; got {supersedes}.",
                    "supersedes_version",
                )
            if application_id != current.application_id:
                raise _Refusal(
                    "APPLICATION_ID_MISMATCH",
                    f"Permit {permit_id} answers application {current.application_id}; {application_id} needs its own permit.",
                    "application_id",
                )
            app = self.config.applications.get(_row_key(application_id, application_version))
            if app is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No permit application version matches {application_id} version {application_version}.",
                    "application_version",
                )
            staff = self.config.staff.get(registrar_id)
            if staff is None or not staff.active:
                raise _Refusal(
                    "REGISTRAR_NOT_AVAILABLE",
                    f"registrar_id {registrar_id!r} is not an active registrar or deputy registrar on the roster.",
                    "registrar_id",
                )
            if issued_dt < _parse_wire_ts(current.issued_at, "issued_at"):
                raise _Refusal(
                    "ISSUED_AT_BEFORE_PREDECESSOR",
                    f"issued_at {issued_at} is earlier than the superseded version's issued_at {current.issued_at}.",
                    "issued_at",
                )
            if issued_dt < _parse_wire_ts(app.submitted_at, "submitted_at"):
                raise _Refusal(
                    "ISSUED_BEFORE_APPLICATION",
                    f"issued_at {issued_at} is earlier than the cited application version's submitted_at {app.submitted_at}.",
                    "issued_at",
                )
            if app.record_action == "WITHDRAW":
                if outcome != "DENIED":
                    raise _Refusal(
                        "WITHDRAWN_APPLICATION_REQUIRES_DENIAL",
                        f"Application {application_id} version {application_version} is WITHDRAW; the permit can only be closed with outcome DENIED.",
                        "outcome",
                    )
            elif outcome in ("ISSUED", "REVISION_REQUIRED"):
                current_app = self._current_app(application_id)
                if current_app is None or current_app.application_version != application_version:
                    current_version = None if current_app is None else current_app.application_version
                    raise _Refusal(
                        "APPLICATION_VERSION_NOT_CURRENT",
                        f"The cited application version must be the current version {current_version} for outcome {outcome}; got {application_version}.",
                        "application_version",
                    )
            if current.outcome == "ISSUED" and outcome not in ("ISSUED", "DENIED"):
                raise _Refusal(
                    "OUTCOME_NOT_ALLOWED",
                    f"Permit {permit_id} version {current.permit_version} is ISSUED; a later version must keep ISSUED or record DENIED because the issued application is closed to corrections.",
                    "outcome",
                )
            if outcome == "ISSUED":
                defects = self._issuance_defects(app, exclude_permit_id=permit_id)
                if defects:
                    raise _Refusal(
                        "APPLICATION_NOT_ELIGIBLE",
                        "Application does not meet issuance requirements.",
                        "outcome",
                        errors=defects,
                    )

            _, valid_through, revision_deadline = self._resolve_outcome_fields(
                outcome, reason, certified_copies, vt_raw, issued_dt
            )
            local_issue_date = _local_date(issued_dt)
            permit_number = None
            if outcome == "ISSUED":
                if current.outcome == "ISSUED" and current.permit_number:
                    permit_number = current.permit_number
                else:
                    permit_number = self._next_permit_number(app.disposition_type, local_issue_date.year)

            new_version = current.permit_version + 1
            record = PermitDecision(
                record_key=_row_key(permit_id, new_version),
                permit_id=permit_id,
                permit_version=new_version,
                supersedes_version=current.permit_version,
                application_id=app.application_id,
                application_version=app.application_version,
                case_ref=app.case_ref,
                disposition_type=app.disposition_type,
                outcome=outcome,
                permit_number=permit_number,
                valid_through=valid_through,
                certified_copies=certified_copies,
                outcome_reason=reason,
                issued_at=_fmt_ts(issued_dt),
                registrar_id=registrar_id,
                revision_deadline=revision_deadline,
            )
            self.config.permits[record.record_key] = record
            return _permit_payload(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_permit_decision(self, permit_id: str, permit_version: int) -> dict:
        """Produce the flat permit-decision wire for one stored permit version.

        Read-only. Any stored version may be exported, including corrected versions whose
        supersedes_version names a predecessor; the recipient applies highest-version currentness.
        No local audit fields, revision deadline or payload wrapper are included.

        Args:
            permit_id: Permit decision family to export, e.g. PMT-2026-0451.
            permit_version: Exact permit_version to export, integer >= 1.

        Returns:
            The flat decision wire (permit_id, permit_version, supersedes_version, application_id,
            application_version, case_ref, disposition_type, outcome, permit_number, valid_through,
            certified_copies, outcome_reason, issued_at, registrar_id), or an error envelope.
        """
        try:
            permit_id = _as_str(permit_id, "permit_id")
            permit_version = _as_int(permit_version, "permit_version", 1)
            permit = self.config.permits.get(_row_key(permit_id, permit_version))
            if permit is None:
                raise _Refusal(
                    "PERMIT_DECISION_NOT_FOUND",
                    f"No permit decision version matches {permit_id} version {permit_version}.",
                    "permit_version",
                )
            return _permit_wire(permit)
        except _Refusal as refusal:
            return refusal.payload

    # --------------------------------------------------------------------- booking

    @tool
    def book_cremation_record(self, permit_id: str, filing_id: str, filing_version: int) -> dict:
        """Book a current cremation filing version against the permit version it cites.

        The filing version must exist and be current, the supplied permit_id must equal the filing's
        cited permit_id, and the filing version must not already carry a current booking. Authority
        exceptions (missing permit, missing or non-current permit version, non-ISSUED permit,
        disposition mismatch, case_ref mismatch, cremation before issuance, cremation after the
        inclusive America/New_York valid_through date, changed cremation citation) are recorded with
        the booking rather than discarding it; an empty exception list means a clean booking.

        Args:
            permit_id: Permit decision id that must match the filing's cited permit_id.
            filing_id: Cremation filing id to book, e.g. CF-2026-0033.
            filing_version: Filing version to book; must be the current version for the filing_id.

        Returns:
            The stored booking with booking_id, permit_id, permit_version, filing_id, filing_version,
            booked_at, exception_codes and booking_status, or an error envelope such as ALREADY_BOOKED.
        """
        try:
            permit_id = _as_str(permit_id, "permit_id")
            filing_id = _as_str(filing_id, "filing_id")
            filing_version = _as_int(filing_version, "filing_version", 1)

            filing = self.config.filings.get(_row_key(filing_id, filing_version))
            if filing is None:
                raise _Refusal(
                    "FILING_NOT_FOUND",
                    f"No cremation record filing version matches {filing_id} version {filing_version}.",
                    "filing_version",
                )
            current_filing = self._current_filing(filing_id)
            if current_filing is None or current_filing.filing_version != filing_version:
                current_version = None if current_filing is None else current_filing.filing_version
                raise _Refusal(
                    "FILING_VERSION_NOT_CURRENT",
                    f"Filing {filing_id} version {filing_version} is not current; book the current version {current_version}.",
                    "filing_version",
                )
            if permit_id != filing.permit_id:
                raise _Refusal(
                    "PERMIT_ID_MISMATCH",
                    f"Filing {filing_id} version {filing_version} cites permit {filing.permit_id}; got {permit_id}.",
                    "permit_id",
                )
            for booking in self._bookings_for_filing(filing_id):
                if booking.superseded_at is None and booking.filing_version == filing_version:
                    raise _Refusal(
                        "ALREADY_BOOKED",
                        f"A current booking {booking.booking_id} already exists for filing {filing_id} version {filing_version}.",
                        "filing_version",
                    )

            exceptions: List[str] = []
            family = self._permit_versions(filing.permit_id)
            cited = self.config.permits.get(_row_key(filing.permit_id, filing.permit_version))
            if not family:
                exceptions.append("PERMIT_NOT_FOUND")
            elif cited is None:
                exceptions.append("PERMIT_VERSION_NOT_FOUND")
            if cited is not None:
                current_permit = self._current_permit(filing.permit_id)
                if current_permit is None or current_permit.permit_version != cited.permit_version:
                    exceptions.append("PERMIT_VERSION_NOT_CURRENT")
                if cited.outcome != "ISSUED" or not cited.permit_number:
                    exceptions.append("PERMIT_NOT_ISSUED")
                if cited.disposition_type != "CREMATION":
                    exceptions.append("DISPOSITION_TYPE_MISMATCH")
                if cited.case_ref != filing.case_ref:
                    exceptions.append("CASE_REF_MISMATCH")
                if _parse_wire_ts(filing.cremated_at, "cremated_at") < _parse_wire_ts(cited.issued_at, "issued_at"):
                    exceptions.append("CREMATED_BEFORE_PERMIT_ISSUED")
                if cited.valid_through is not None:
                    if _local_date(_parse_wire_ts(filing.cremated_at, "cremated_at")) > _parse_date(cited.valid_through, "valid_through"):
                        exceptions.append("CREMATED_AFTER_VALID_THROUGH")
            if filing.filing_version > 1:
                previous = self.config.filings.get(_row_key(filing.filing_id, filing.filing_version - 1))
                if previous is not None and (
                    previous.cremation_id != filing.cremation_id
                    or previous.cremation_version != filing.cremation_version
                ):
                    exceptions.append("CREMATION_REFERENCE_CHANGED")

            record = PermitBooking(
                booking_id=self._next_booking_id(),
                permit_id=filing.permit_id,
                permit_version=filing.permit_version,
                filing_id=filing.filing_id,
                filing_version=filing.filing_version,
                booked_at=self.config.current_time,
                exception_codes=exceptions,
                superseded_at=None,
                superseded_by_filing_version=None,
            )
            self.config.bookings[record.booking_id] = record
            return {
                "booking_id": record.booking_id,
                "permit_id": record.permit_id,
                "permit_version": record.permit_version,
                "filing_id": record.filing_id,
                "filing_version": record.filing_version,
                "booked_at": record.booked_at,
                "exception_codes": list(record.exception_codes),
                "booking_status": "CURRENT",
            }
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------------ reads

    @tool
    def list_permit_applications(
        self,
        application_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        decedent_name: Optional[str] = None,
        state_file_number: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List retained permit application versions with every received wire field.

        Read-only. Filters by application family, exact case_ref, exact state file number, or a
        case-insensitive decedent-name substring; current_only keeps the highest version per family.
        Results are ordered by application_id then application_version.

        Args:
            application_id: Optional application family id filter.
            case_ref: Optional exact case_ref filter, DEC-YYYY-NNNN.
            decedent_name: Optional case-insensitive substring filter on decedent_name.
            state_file_number: Optional exact state file number filter, VT-YYYY-NNNNNN.
            current_only: When true, return only the highest application_version per application_id.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based result offset, default 0.

        Returns:
            An object with items (each application version plus is_current), total, limit and offset,
            or an INVALID_PAGINATION error envelope.
        """
        try:
            if application_id is not None:
                application_id = _as_str(application_id, "application_id")
            if case_ref is not None:
                case_ref = _as_str(case_ref, "case_ref")
            if decedent_name is not None:
                decedent_name = _as_str(decedent_name, "decedent_name")
            if state_file_number is not None:
                state_file_number = _as_str(state_file_number, "state_file_number")
            current_only = _as_bool(current_only, "current_only")
            limit, offset = self._pagination(limit, offset)

            currents = {a.application_id: a.application_version for a in self._all_current_apps()}
            rows = sorted(self.config.applications.values(), key=lambda a: (a.application_id, a.application_version))
            selected = []
            for app in rows:
                if application_id is not None and app.application_id != application_id:
                    continue
                if case_ref is not None and app.case_ref != case_ref:
                    continue
                if state_file_number is not None and app.state_file_number != state_file_number:
                    continue
                if decedent_name is not None and decedent_name.lower() not in app.decedent_name.lower():
                    continue
                is_current = currents.get(app.application_id) == app.application_version
                if current_only and not is_current:
                    continue
                selected.append(_app_payload(app, is_current))
            window = selected[offset:offset + limit]
            return {"items": window, "total": len(selected), "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_permit_decisions(
        self,
        permit_id: Optional[str] = None,
        application_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        outcome: Optional[Outcome] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List retained permit decision versions with their bookings and disposition evidence.

        Read-only. Each item carries every decision field plus is_current, is_expired,
        application_version_current, disposition_evidenced and the permit's whole booking ledger with
        booking_status. Filters are optional and exact; current_only keeps the highest permit_version per
        family. Results are ordered by permit_id then permit_version.

        Args:
            permit_id: Optional permit family id filter.
            application_id: Optional application id filter.
            case_ref: Optional exact case_ref filter.
            outcome: Optional outcome filter: ISSUED, DENIED, or REVISION_REQUIRED.
            current_only: When true, return only the highest permit_version per permit_id.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based result offset, default 0.

        Returns:
            An object with items (decision fields, flags and a bookings array), total, limit and offset,
            or an INVALID_PAGINATION error envelope.
        """
        try:
            if permit_id is not None:
                permit_id = _as_str(permit_id, "permit_id")
            if application_id is not None:
                application_id = _as_str(application_id, "application_id")
            if case_ref is not None:
                case_ref = _as_str(case_ref, "case_ref")
            if outcome is not None:
                outcome = _as_enum(outcome, "outcome", OUTCOMES)
            current_only = _as_bool(current_only, "current_only")
            limit, offset = self._pagination(limit, offset)

            today = self._today()
            currents = {p.permit_id: p.permit_version for p in self._all_current_permits()}
            app_currents = {a.application_id: a.application_version for a in self._all_current_apps()}
            rows = sorted(self.config.permits.values(), key=lambda p: (p.permit_id, p.permit_version))
            selected = []
            for permit in rows:
                if permit_id is not None and permit.permit_id != permit_id:
                    continue
                if application_id is not None and permit.application_id != application_id:
                    continue
                if case_ref is not None and permit.case_ref != case_ref:
                    continue
                if outcome is not None and permit.outcome != outcome:
                    continue
                is_current = currents.get(permit.permit_id) == permit.permit_version
                if current_only and not is_current:
                    continue
                is_expired = False
                if is_current and permit.outcome == "ISSUED" and permit.valid_through is not None:
                    is_expired = today > _parse_date(permit.valid_through, "valid_through")
                item = _permit_payload(permit)
                item["is_current"] = is_current
                item["is_expired"] = is_expired
                item["application_version_current"] = (
                    app_currents.get(permit.application_id) == permit.application_version
                )
                item["disposition_evidenced"] = self._disposition_evidenced(permit)
                item["bookings"] = [self._booking_view(b) for b in self._bookings_for_permit(permit.permit_id)]
                selected.append(item)
            window = selected[offset:offset + limit]
            return {"items": window, "total": len(selected), "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_cremation_records(
        self,
        filing_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List retained cremation filing versions with every wire field and their booking history.

        Read-only. Each item carries every received filing field plus is_current and the whole booking
        ledger for the filing_id with booking_status. Filters are optional and exact; current_only keeps
        the highest filing_version per family. Results are ordered by filing_id then filing_version.

        Args:
            filing_id: Optional filing family id filter, e.g. CF-2026-0033.
            permit_id: Optional exact permit_id filter.
            case_ref: Optional exact case_ref filter, DEC-YYYY-NNNN.
            current_only: When true, return only the highest filing_version per filing_id.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based result offset, default 0.

        Returns:
            An object with items (filing fields, is_current and a bookings array), total, limit and
            offset, or an INVALID_PAGINATION error envelope.
        """
        try:
            if filing_id is not None:
                filing_id = _as_str(filing_id, "filing_id")
            if permit_id is not None:
                permit_id = _as_str(permit_id, "permit_id")
            if case_ref is not None:
                case_ref = _as_str(case_ref, "case_ref")
            current_only = _as_bool(current_only, "current_only")
            limit, offset = self._pagination(limit, offset)

            currents = {f.filing_id: f.filing_version for f in self._all_current_filings()}
            rows = sorted(self.config.filings.values(), key=lambda f: (f.filing_id, f.filing_version))
            selected = []
            for filing in rows:
                if filing_id is not None and filing.filing_id != filing_id:
                    continue
                if permit_id is not None and filing.permit_id != permit_id:
                    continue
                if case_ref is not None and filing.case_ref != case_ref:
                    continue
                is_current = currents.get(filing.filing_id) == filing.filing_version
                if current_only and not is_current:
                    continue
                item = _filing_payload(filing, is_current)
                item["bookings"] = [self._booking_view(b) for b in self._bookings_for_filing(filing.filing_id)]
                selected.append(item)
            window = selected[offset:offset + limit]
            return {"items": window, "total": len(selected), "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(self) -> dict:
        """Return the registrar's provider registrations, facility rows, staff roster and vocabularies.

        Read-only. Providers drive the DISPOSITION_NOT_PERMITTED check, the roster determines which
        registrar_id may sign decisions, and the vocabularies are the closed code lists used on permit
        decisions and filings.

        Returns:
            An object with providers, facilities, staff and vocabularies arrays covering every closed code
            list this desk matches against.
        """
        providers = sorted(self.config.providers.values(), key=lambda p: p.provider_id)
        facilities = sorted(self.config.facilities.values(), key=lambda f: f.facility_id)
        staff = sorted(self.config.staff.values(), key=lambda s: s.registrar_id)
        return {
            "providers": [
                {
                    "provider_id": p.provider_id,
                    "provider_name": p.provider_name,
                    "provider_type": p.provider_type,
                    "active": p.active,
                    "registration_basis": p.registration_basis,
                }
                for p in providers
            ],
            "facilities": [
                {"facility_id": f.facility_id, "facility_name": f.facility_name} for f in facilities
            ],
            "staff": [
                {
                    "registrar_id": s.registrar_id,
                    "name": s.name,
                    "role": s.role,
                    "active": s.active,
                }
                for s in staff
            ],
            "vocabularies": {
                "record_action": list(RECORD_ACTIONS),
                "disposition_type": list(DISPOSITION_TYPES),
                "outcome": list(OUTCOMES),
                "outcome_reason": list(OUTCOME_REASONS),
                "death_place_type": list(DEATH_PLACE_TYPES),
                "retort_id": list(RETORT_IDS),
            },
        }

    # ------------------------------------------------------------------- small utils

    def _all_current_apps(self) -> List[ReceivedPermitApplication]:
        current: Dict[str, ReceivedPermitApplication] = {}
        for app in self.config.applications.values():
            held = current.get(app.application_id)
            if held is None or app.application_version > held.application_version:
                current[app.application_id] = app
        return [current[k] for k in sorted(current)]

    def _all_current_permits(self) -> List[PermitDecision]:
        current: Dict[str, PermitDecision] = {}
        for permit in self.config.permits.values():
            held = current.get(permit.permit_id)
            if held is None or permit.permit_version > held.permit_version:
                current[permit.permit_id] = permit
        return [current[k] for k in sorted(current)]

    def _all_current_filings(self) -> List[ReceivedCremationRecord]:
        current: Dict[str, ReceivedCremationRecord] = {}
        for filing in self.config.filings.values():
            held = current.get(filing.filing_id)
            if held is None or filing.filing_version > held.filing_version:
                current[filing.filing_id] = filing
        return [current[k] for k in sorted(current)]

    def _pagination(self, limit, offset):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            raise _Refusal(
                "INVALID_PAGINATION",
                f"limit must be between 1 and 200 and offset must be non-negative; got limit {limit!r}.",
                "limit",
            )
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise _Refusal(
                "INVALID_PAGINATION",
                f"limit must be between 1 and 200 and offset must be non-negative; got offset {offset!r}.",
                "offset",
            )
        return limit, offset


TOOL_CLASS = WinooskiCountyVitalRecords
