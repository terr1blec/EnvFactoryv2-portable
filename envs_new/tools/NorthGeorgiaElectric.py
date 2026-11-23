"""North Georgia Electric Membership Corporation interconnection console.

Athens Solarize 2026 rooftop-photovoltaic program, distributed-generation
interconnection engineering desk for project SOL-2026-0042 on feeder ATH-FDR-12.

This module holds the complete persistent state of the console (received
peer-owned wires plus NGE's own versioned interconnection decisions) and the
public tools the signed-in interconnection engineer uses.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed vocabularies (shared contract enums; never extended here)
# ---------------------------------------------------------------------------

PERMIT_STATUSES = ("APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED")
LIVE_PERMIT_STATUSES = ("APPROVED", "APPROVED_WITH_CONDITIONS")
TERMINAL_PERMIT_STATUSES = ("WITHDRAWN", "EXPIRED")
SCOPES = ("ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE")
REPORT_STATUSES = ("PASS", "FAIL", "VOID")
INSPECTION_TYPES = ("ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE")
APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_STATUSES = ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL", "DENIED", "WITHDRAWN")

OPENING_TIME = "2026-05-04T13:00:00+00:00"

# ---------------------------------------------------------------------------
# Time zone handling (America/New_York for every calendar date)
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depends on the host tz database
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


def _nth_sunday(year: int, month: int, n: int) -> date:
    """Return the n-th Sunday of a month."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _local_date(instant: datetime) -> date:
    """Return the America/New_York calendar date of a UTC instant."""
    if _EASTERN is not None:
        return instant.astimezone(_EASTERN).date()
    utc = instant.astimezone(timezone.utc)
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset = -4 if dst_start <= utc < dst_end else -5
    return (utc + timedelta(hours=offset)).date()


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MIN_INSTANT = datetime(1, 1, 1, tzinfo=timezone.utc)


class _Refusal(Exception):
    """A controlled refusal; no state has been written when this is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# Input contract helpers (tool arguments are decoded JSON, never coerced here)
# ---------------------------------------------------------------------------


def _req_text(value, field: str) -> str:
    if value is None:
        raise _Refusal("INVALID_TYPE", f"{field} is required and must be a non-empty string.", field)
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string, received {type(value).__name__}.", field)
    if not value.strip():
        raise _Refusal("INVALID_VALUE", f"{field} must be a non-empty string.", field)
    return value


def _opt_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string or null, received {type(value).__name__}.", field)
    return value


def _nonempty_text(value, field: str) -> str:
    text = _opt_text(value, field)
    if text is None or not text.strip():
        raise _Refusal("INVALID_VALUE", f"{field} must be a non-empty string.", field)
    return text


def _as_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_TYPE", f"{field} must be an integer, received {type(value).__name__}.", field)
    if value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be an integer >= {minimum}, received {value}.", field)
    return value


def _opt_int(value, field: str, minimum: int = 1) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field, minimum)


def _as_decimal(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_TYPE",
            f"{field} must be a JSON number of decimal kW, received {type(value).__name__}.",
            field,
        )
    try:
        number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    except (InvalidOperation, ValueError):
        raise _Refusal("INVALID_VALUE", f"{field} must be a finite number.", field)
    if not number.is_finite():
        raise _Refusal("INVALID_VALUE", f"{field} must be a finite number.", field)
    if abs(number) > Decimal("1000000000"):
        raise _Refusal("INVALID_VALUE", f"{field} must be within +/-1000000000 kW.", field)
    return number


def _opt_decimal(value, field: str) -> Optional[Decimal]:
    if value is None:
        return None
    return _as_decimal(value, field)


def _dec(value) -> Decimal:
    """Exact decimal view of a stored number."""
    if isinstance(value, bool):
        return Decimal(0)
    if isinstance(value, float):
        return Decimal(repr(value))
    return Decimal(value)


def _as_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string, received {type(value).__name__}.", field)
    if value not in allowed:
        raise _Refusal("INVALID_VALUE", f"{field} has an unsupported value {value!r}.", field)
    return value


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp string.", field)
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp with a UTC offset, received {value!r}.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must carry a UTC offset (for example 2026-05-20T15:45:00Z).", field)
    return parsed.astimezone(timezone.utc)


def _parse_instant_loose(value) -> datetime:
    try:
        return _parse_instant(value, "timestamp")
    except _Refusal:
        return _MIN_INSTANT


def _parse_calendar_date(value, field: str) -> Optional[date]:
    if value is None:
        return None
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date or null.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a valid calendar date: {value!r}.", field)


def _date_passed(value, now: datetime) -> bool:
    """True when a YYYY-MM-DD validity/expiry date is before today in America/New_York."""
    if value is None:
        return False
    try:
        boundary = date.fromisoformat(str(value).strip())
    except ValueError:
        return True
    return _local_date(now) > boundary


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class SiteUtilityBinding(BaseModel):
    """Seeded read-only binding of project, site, jurisdiction, utility, feeder and zone."""

    project_id: str = Field(default="SOL-2026-0042", description="Business project identifier.")
    site_id: str = Field(default="SITE-ATH-118", description="Site identifier.")
    site_name: str = Field(default="Holly Hill Professional Center", description="Site name.")
    site_address: str = Field(
        default="118 Holly Hill Drive, Athens, GA 30605", description="Site street address."
    )
    jurisdiction_id: str = Field(
        default="GA-CC-ATH", description="Permit-granting jurisdiction (Clarke County Building Department)."
    )
    utility_id: str = Field(
        default="NGE-ATH-01", description="Utility (North Georgia Electric Membership Corporation)."
    )
    program_id: str = Field(default="ATH-SOLAR-2026", description="Interconnection program identifier.")
    feeder_id: str = Field(default="ATH-FDR-12", description="Feeder serving the site.")
    time_zone: str = Field(
        default="America/New_York", description="IANA zone used for every calendar date and local comparison."
    )


class FeederRecord(BaseModel):
    """Simulator-local feeder engineering reference used to screen applications."""

    feeder_id: str = Field(default="ATH-FDR-12", description="Feeder business key.")
    substation: str = Field(default="Holly Hill Substation", description="Substation name (simulator-local).")
    voltage_class: str = Field(default="12.47 kV", description="Voltage class (simulator-local).")
    aggregate_existing_dg_kw: float = Field(
        default=318.0, ge=0.0, description="Aggregate existing distributed-generation kW AC (simulator-local)."
    )
    available_capacity_kw: float = Field(
        default=72.0, ge=0.0, description="Available hosting capacity in kW AC bounding approvable size (simulator-local)."
    )
    screening_basis: str = Field(
        default="Simulator-local available hosting capacity; not a published NGE figure.",
        description="Statement identifying the capacity figure as simulator-local.",
    )


class ReceivedPermitDecision(BaseModel):
    """Immutable copy of a Clarke County Building Department permit-decision wire."""

    project_id: str = Field(default="", description="Business project identifier from the wire.")
    application_id: str = Field(default="", description="Permit application identifier cited by the decision.")
    application_version: int = Field(default=1, ge=1, description="Permit application version cited.")
    permit_id: str = Field(default="", description="Permit document identifier.")
    permit_version: int = Field(default=1, ge=1, description="Permit document version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior permit_version of the same permit_id, or null on version 1."
    )
    status: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"] = Field(
        default="APPROVED", description="Permit decision status."
    )
    site_id: str = Field(default="", description="Site identifier from the wire.")
    scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"] = Field(
        default="ROOFTOP_SOLAR_PV", description="Permitted scope of work."
    )
    approved_system_size_kw_dc: Optional[float] = Field(
        default=None, description="Approved DC size in decimal kW; null for DENIED, WITHDRAWN or EXPIRED."
    )
    approved_system_size_kw_ac: Optional[float] = Field(
        default=None, description="Approved AC size in decimal kW; null for DENIED, WITHDRAWN or EXPIRED."
    )
    conditions: Optional[str] = Field(default=None, description="Nullable condition text preserved verbatim.")
    issued_at: str = Field(default="", description="ISO 8601 UTC permit issuance timestamp.")
    expires_on: Optional[str] = Field(default=None, description="YYYY-MM-DD permit expiry date, or null.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp (outside the wire).")


class ReceivedInspectionReport(BaseModel):
    """Immutable copy of a Piedmont Electrical Inspection report wire."""

    project_id: str = Field(default="", description="Business project identifier from the wire.")
    site_id: str = Field(default="", description="Site identifier from the wire.")
    inspection_id: str = Field(default="", description="Inspection report document identifier.")
    report_version: int = Field(default=1, ge=1, description="Report version for the inspection_id, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior report_version of the same inspection_id, or null on version 1."
    )
    status: Literal["PASS", "FAIL", "VOID"] = Field(default="PASS", description="Inspection report status.")
    request_id: str = Field(default="", description="Installer inspection request identifier cited by the report.")
    request_version: int = Field(default=1, ge=1, description="Installer inspection request version cited.")
    permit_id: str = Field(default="", description="Permit identifier the inspection was performed against.")
    permit_version: int = Field(default=1, ge=1, description="Permit version the inspection was performed against.")
    inspection_type: Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"] = Field(
        default="FINAL_ELECTRICAL", description="Inspection type."
    )
    inspected_at: str = Field(default="", description="ISO 8601 UTC inspection timestamp.")
    findings: Optional[str] = Field(default=None, description="Nullable findings text preserved verbatim.")
    inspector_license: str = Field(default="", description="Inspector license identifier copied from the wire.")
    valid_through: Optional[str] = Field(default=None, description="YYYY-MM-DD report validity date, or null.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp (outside the wire).")


class ReceivedInterconnectionApplication(BaseModel):
    """Immutable copy of an AthensSolarWorks interconnection-application wire."""

    project_id: str = Field(default="", description="Business project identifier from the wire.")
    application_id: str = Field(default="", description="Interconnection application document identifier.")
    application_version: int = Field(default=1, ge=1, description="Application version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior application_version of the same application_id, or null."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="Application status.")
    site_id: str = Field(default="", description="Site identifier from the wire.")
    utility_id: str = Field(default="", description="Utility identifier from the wire (NGE-ATH-01).")
    feeder_id: str = Field(default="", description="Feeder identifier from the wire (ATH-FDR-12).")
    permit_id: str = Field(default="", description="Permit identifier relied on by the application.")
    permit_version: int = Field(default=1, ge=1, description="Permit version relied on by the application.")
    inspection_id: str = Field(default="", description="Inspection report identifier relied on by the application.")
    report_version: int = Field(default=1, ge=1, description="Inspection report version relied on by the application.")
    system_size_kw_dc: float = Field(default=0.0, description="Requested DC size in decimal kW.")
    system_size_kw_ac: float = Field(default=0.0, description="Requested AC size in decimal kW.")
    inverter_model: str = Field(default="", description="Inverter model copied from the wire.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC application submission timestamp.")
    notes: Optional[str] = Field(default=None, description="Nullable installer notes preserved verbatim; never evidence.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp (outside the wire).")


class InterconnectionDecision(BaseModel):
    """NGE-owned versioned permission-to-operate, conditional approval, denial or withdrawal."""

    project_id: str = Field(default="", description="Business project identifier copied from the application.")
    utility_id: str = Field(default="", description="Utility identifier copied from the application.")
    application_id: str = Field(default="", description="Interconnection application identifier cited.")
    application_version: int = Field(default=1, ge=1, description="Exact application version governed.")
    decision_id: str = Field(default="", description="Decision document identifier.")
    decision_version: int = Field(default=1, ge=1, description="Decision version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior decision_version of the same decision_id, or null on version 1."
    )
    status: Literal["APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL", "DENIED", "WITHDRAWN"] = Field(
        default="APPROVED_TO_OPERATE", description="Interconnection decision status."
    )
    site_id: str = Field(default="", description="Site identifier copied from the application.")
    feeder_id: str = Field(default="", description="Feeder identifier copied from the application.")
    approved_system_size_kw_ac: Optional[float] = Field(
        default=None, description="Approved AC size in decimal kW; null for DENIED or WITHDRAWN."
    )
    conditions: Optional[str] = Field(
        default=None, description="Nullable condition text; required for CONDITIONAL_APPROVAL, null otherwise."
    )
    granted_at: str = Field(default="", description="ISO 8601 UTC decision event timestamp.")
    expires_on: Optional[str] = Field(default=None, description="YYYY-MM-DD decision expiry date, or null.")
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Local withdrawal reason text (outside the wire)."
    )
    denial_reason: Optional[str] = Field(default=None, description="Local denial reason text (outside the wire).")

    def wire(self) -> dict:
        """Return exactly the shared interconnection-decision wire keys."""
        return {
            "project_id": self.project_id,
            "utility_id": self.utility_id,
            "application_id": self.application_id,
            "application_version": self.application_version,
            "decision_id": self.decision_id,
            "decision_version": self.decision_version,
            "supersedes_version": self.supersedes_version,
            "status": self.status,
            "site_id": self.site_id,
            "feeder_id": self.feeder_id,
            "approved_system_size_kw_ac": self.approved_system_size_kw_ac,
            "conditions": self.conditions,
            "granted_at": self.granted_at,
            "expires_on": self.expires_on,
        }


def _seed_site_bindings() -> Dict[str, SiteUtilityBinding]:
    row = SiteUtilityBinding()
    return {row.site_id: row}


def _seed_feeders() -> Dict[str, FeederRecord]:
    row = FeederRecord()
    return {row.feeder_id: row}


class NorthGeorgiaElectricModel(BaseModel):
    """Complete persistent state of the North Georgia Electric interconnection console."""

    current_time: str = Field(
        default=OPENING_TIME, description="Runtime-owned ISO 8601 UTC clock for the console."
    )
    site_bindings: Dict[str, SiteUtilityBinding] = Field(
        default_factory=_seed_site_bindings, description="Seeded read-only project/site/utility/feeder bindings."
    )
    feeders: Dict[str, FeederRecord] = Field(
        default_factory=_seed_feeders, description="Seeded simulator-local feeder capacity records."
    )
    received_permit_decisions: Dict[str, ReceivedPermitDecision] = Field(
        default_factory=dict, description="Received Clarke County permit decisions keyed by permit_id@permit_version."
    )
    received_inspection_reports: Dict[str, ReceivedInspectionReport] = Field(
        default_factory=dict, description="Received inspection reports keyed by inspection_id@report_version."
    )
    received_interconnection_applications: Dict[str, ReceivedInterconnectionApplication] = Field(
        default_factory=dict, description="Received interconnection applications keyed by application_id@application_version."
    )
    interconnection_decisions: Dict[str, InterconnectionDecision] = Field(
        default_factory=dict, description="NGE interconnection decisions keyed by decision_id@decision_version."
    )


DATABASE_SCHEMA = [
    SiteUtilityBinding,
    FeederRecord,
    ReceivedPermitDecision,
    ReceivedInspectionReport,
    ReceivedInterconnectionApplication,
    InterconnectionDecision,
    NorthGeorgiaElectricModel,
]


# ---------------------------------------------------------------------------
# Authoring policy and domain validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/site_bindings", "/feeders"],
    "advance": [
        "/received_permit_decisions",
        "/received_inspection_reports",
        "/received_interconnection_applications",
    ],
    "protected": ["/interconnection_decisions"],
    "collections": {},
}


def _check_version_chain(rows: dict, row: dict, id_field: str, version_field: str, supersedes_field: str, label: str) -> None:
    doc_id = row.get(id_field)
    version = row.get(version_field)
    supersedes = row.get(supersedes_field)
    if version == 1:
        if supersedes is not None:
            raise ValueError(
                f"{label} {doc_id} version 1 must set {supersedes_field} to null; received {supersedes!r}."
            )
        return
    expected = (version or 0) - 1
    if supersedes != expected:
        raise ValueError(
            f"{label} {doc_id} version {version} must set {supersedes_field} to {expected}; received {supersedes!r}."
        )
    predecessor_present = any(
        other.get(id_field) == doc_id and other.get(version_field) == expected for other in rows.values()
    )
    if not predecessor_present:
        raise ValueError(
            f"{label} {doc_id} version {version} requires the immediately prior {id_field} {doc_id} "
            f"{version_field} {expected} to be present."
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks the wire version chains or decision shape rules."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")

    permits = after.get("received_permit_decisions") or {}
    for row in permits.values():
        _check_version_chain(permits, row, "permit_id", "permit_version", "supersedes_version", "Permit decision")
        status = row.get("status")
        dc = row.get("approved_system_size_kw_dc")
        ac = row.get("approved_system_size_kw_ac")
        if status in TERMINAL_PERMIT_STATUSES or status == "DENIED":
            if dc is not None or ac is not None:
                raise ValueError(
                    f"Permit decision {row.get('permit_id')} version {row.get('permit_version')} has status {status} "
                    "and must leave approved_system_size_kw_dc and approved_system_size_kw_ac null."
                )
        else:
            for name, value in (("approved_system_size_kw_dc", dc), ("approved_system_size_kw_ac", ac)):
                if value is None or float(value) <= 0:
                    raise ValueError(
                        f"Permit decision {row.get('permit_id')} version {row.get('permit_version')} has status "
                        f"{status} and requires a positive {name}; received {value!r}."
                    )

    reports = after.get("received_inspection_reports") or {}
    for row in reports.values():
        _check_version_chain(reports, row, "inspection_id", "report_version", "supersedes_version", "Inspection report")

    applications = after.get("received_interconnection_applications") or {}
    for row in applications.values():
        _check_version_chain(
            applications, row, "application_id", "application_version", "supersedes_version", "Interconnection application"
        )
        for name in ("system_size_kw_dc", "system_size_kw_ac"):
            value = row.get(name)
            if value is None or float(value) <= 0:
                raise ValueError(
                    f"Interconnection application {row.get('application_id')} version "
                    f"{row.get('application_version')} requires a positive {name}; received {value!r}."
                )

    decisions = after.get("interconnection_decisions") or {}
    for row in decisions.values():
        _check_version_chain(decisions, row, "decision_id", "decision_version", "supersedes_version", "Interconnection decision")
        status = row.get("status")
        ac = row.get("approved_system_size_kw_ac")
        conditions = row.get("conditions")
        if status in ("DENIED", "WITHDRAWN"):
            if ac is not None:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} has "
                    f"status {status} and must leave approved_system_size_kw_ac null; received {ac!r}."
                )
            if conditions is not None:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} has "
                    f"status {status} and must leave conditions null."
                )
        elif status == "APPROVED_TO_OPERATE":
            if ac is None or float(ac) <= 0:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} is "
                    "APPROVED_TO_OPERATE and requires a positive approved_system_size_kw_ac."
                )
            if conditions is not None:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} is "
                    "APPROVED_TO_OPERATE and must leave conditions null."
                )
        elif status == "CONDITIONAL_APPROVAL":
            if ac is None or float(ac) <= 0:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} is "
                    "CONDITIONAL_APPROVAL and requires a positive approved_system_size_kw_ac."
                )
            if not conditions:
                raise ValueError(
                    f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} is "
                    "CONDITIONAL_APPROVAL and requires non-empty conditions."
                )
        cited = any(
            app.get("application_id") == row.get("application_id")
            and app.get("application_version") == row.get("application_version")
            for app in applications.values()
        )
        if not cited:
            raise ValueError(
                f"Interconnection decision {row.get('decision_id')} version {row.get('decision_version')} cites "
                f"application {row.get('application_id')} version {row.get('application_version')}, which is not present."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class NorthGeorgiaElectric:
    """North Georgia Electric distributed-generation interconnection console."""

    def __init__(self, config: dict):
        self.config = NorthGeorgiaElectricModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _binding(self) -> SiteUtilityBinding:
        bindings = self.config.site_bindings
        if not bindings:
            raise _Refusal("NO_BINDING", "No site-utility binding is configured for this console.", "site_id")
        for key in sorted(bindings):
            if key == "SITE-ATH-118":
                return bindings[key]
        return bindings[sorted(bindings)[0]]

    def _require_project(self, project_id) -> str:
        value = _req_text(project_id, "project_id")
        bound = self._binding().project_id
        if value != bound:
            raise _Refusal(
                "PROJECT_MISMATCH",
                f"project_id must be {bound} for this console; received {value!r}.",
                "project_id",
            )
        return value

    @staticmethod
    def _permit_key(permit_id: str, permit_version: int) -> str:
        return f"{permit_id}@{permit_version}"

    @staticmethod
    def _report_key(inspection_id: str, report_version: int) -> str:
        return f"{inspection_id}@{report_version}"

    @staticmethod
    def _application_key(application_id: str, application_version: int) -> str:
        return f"{application_id}@{application_version}"

    @staticmethod
    def _decision_key(decision_id: str, decision_version: int) -> str:
        return f"{decision_id}@{decision_version}"

    def _permit_row(self, app: ReceivedInterconnectionApplication) -> Optional[ReceivedPermitDecision]:
        return self.config.received_permit_decisions.get(self._permit_key(app.permit_id, app.permit_version))

    def _inspection_row(self, app: ReceivedInterconnectionApplication) -> Optional[ReceivedInspectionReport]:
        return self.config.received_inspection_reports.get(self._report_key(app.inspection_id, app.report_version))

    def _permit_versions(self, permit_id: str) -> List[ReceivedPermitDecision]:
        rows = [r for r in self.config.received_permit_decisions.values() if r.permit_id == permit_id]
        return sorted(rows, key=lambda r: r.permit_version)

    def _is_current_permit(self, row: ReceivedPermitDecision) -> bool:
        versions = self._permit_versions(row.permit_id)
        if not versions:
            return False
        top = versions[-1]
        return top.permit_version == row.permit_version and row.status not in TERMINAL_PERMIT_STATUSES

    def _current_report_for_type(
        self, project_id: str, inspection_type: str
    ) -> Optional[ReceivedInspectionReport]:
        """Current version of the latest report document of one inspection type (may be VOID)."""
        documents: Dict[str, ReceivedInspectionReport] = {}
        for row in self.config.received_inspection_reports.values():
            if row.project_id != project_id or row.inspection_type != inspection_type:
                continue
            current = documents.get(row.inspection_id)
            if current is None or row.report_version > current.report_version:
                documents[row.inspection_id] = row
        best: Optional[ReceivedInspectionReport] = None
        best_key = None
        for row in documents.values():
            key = (_parse_instant_loose(row.inspected_at), row.report_version, row.inspection_id)
            if best_key is None or key > best_key:
                best_key = key
                best = row
        return best

    def _is_current_report(self, row: ReceivedInspectionReport) -> bool:
        current = self._current_report_for_type(row.project_id, row.inspection_type)
        if current is None:
            return False
        return (
            current.inspection_id == row.inspection_id
            and current.report_version == row.report_version
            and current.status != "VOID"
        )

    def _feeder_available(self, feeder_id: str) -> Optional[Decimal]:
        feeder = self.config.feeders.get(feeder_id)
        if feeder is None:
            return None
        return _dec(feeder.available_capacity_kw)

    def _latest_decisions(self) -> Dict[str, InterconnectionDecision]:
        latest: Dict[str, InterconnectionDecision] = {}
        for row in self.config.interconnection_decisions.values():
            current = latest.get(row.decision_id)
            if current is None or row.decision_version > current.decision_version:
                latest[row.decision_id] = row
        return latest

    def _decision_rows(self, decision_id: str) -> List[InterconnectionDecision]:
        rows = [r for r in self.config.interconnection_decisions.values() if r.decision_id == decision_id]
        return sorted(rows, key=lambda r: r.decision_version)

    def _application_top_version(self, application_id: str) -> Optional[int]:
        versions = [
            r.application_version
            for r in self.config.received_interconnection_applications.values()
            if r.application_id == application_id
        ]
        return max(versions) if versions else None

    def _evidence_issues(self, app: ReceivedInterconnectionApplication) -> List[Dict[str, str]]:
        """Reasons the exact application version cannot support a decision right now."""
        issues: List[Dict[str, str]] = []
        now = self._now()

        if app.status == "WITHDRAWN":
            issues.append(
                {
                    "code": "APPLICATION_WITHDRAWN",
                    "message": (
                        f"Interconnection application {app.application_id} version {app.application_version} is "
                        "WITHDRAWN and cannot support a decision."
                    ),
                    "field": "application_version",
                }
            )
        else:
            top = self._application_top_version(app.application_id)
            if top is not None and app.application_version != top:
                issues.append(
                    {
                        "code": "APPLICATION_VERSION_SUPERSEDED",
                        "message": (
                            f"Interconnection application {app.application_id} version {app.application_version} is "
                            f"superseded by version {top}."
                        ),
                        "field": "application_version",
                    }
                )

        permit = self._permit_row(app)
        if permit is None:
            issues.append(
                {
                    "code": "PERMIT_NOT_RECEIVED",
                    "message": (
                        f"Cited permit decision {app.permit_id} version {app.permit_version} has not been received."
                    ),
                    "field": "permit_version",
                }
            )
        else:
            if not self._is_current_permit(permit):
                issues.append(
                    {
                        "code": "PERMIT_VERSION_SUPERSEDED",
                        "message": (
                            f"Cited permit {permit.permit_id} version {permit.permit_version} is not current "
                            f"(status {permit.status}; a later version may exist)."
                        ),
                        "field": "permit_version",
                    }
                )
            if permit.status not in LIVE_PERMIT_STATUSES:
                issues.append(
                    {
                        "code": "PERMIT_NOT_APPROVED",
                        "message": (
                            f"Cited permit {permit.permit_id} version {permit.permit_version} is {permit.status}; "
                            "APPROVED or APPROVED_WITH_CONDITIONS is required."
                        ),
                        "field": "status",
                    }
                )
            if _date_passed(permit.expires_on, now):
                issues.append(
                    {
                        "code": "PERMIT_EXPIRED",
                        "message": (
                            f"Cited permit {permit.permit_id} version {permit.permit_version} expired on "
                            f"{permit.expires_on}."
                        ),
                        "field": "expires_on",
                    }
                )
            if permit.approved_system_size_kw_ac is None or _dec(permit.approved_system_size_kw_ac) <= 0:
                issues.append(
                    {
                        "code": "PERMIT_SIZE_NOT_APPROVED",
                        "message": (
                            f"Cited permit {permit.permit_id} version {permit.permit_version} carries no approved "
                            "AC system size."
                        ),
                        "field": "approved_system_size_kw_ac",
                    }
                )

        report = self._inspection_row(app)
        if report is None:
            issues.append(
                {
                    "code": "INSPECTION_NOT_RECEIVED",
                    "message": (
                        f"Cited inspection report {app.inspection_id} version {app.report_version} has not been received."
                    ),
                    "field": "report_version",
                }
            )
        else:
            if not self._is_current_report(report):
                issues.append(
                    {
                        "code": "INSPECTION_NOT_CURRENT",
                        "message": (
                            f"Cited inspection report {report.inspection_id} version {report.report_version} is not "
                            f"the current {report.inspection_type} report."
                        ),
                        "field": "report_version",
                    }
                )
            if report.status != "PASS":
                issues.append(
                    {
                        "code": "INSPECTION_NOT_PASS",
                        "message": (
                            f"Cited inspection report {report.inspection_id} version {report.report_version} is "
                            f"{report.status}; a current PASS report is required."
                        ),
                        "field": "status",
                    }
                )
            if _date_passed(report.valid_through, now):
                issues.append(
                    {
                        "code": "INSPECTION_EXPIRED",
                        "message": (
                            f"Cited inspection report {report.inspection_id} version {report.report_version} was valid "
                            f"through {report.valid_through}."
                        ),
                        "field": "valid_through",
                    }
                )
            if report.permit_id != app.permit_id or report.permit_version != app.permit_version:
                issues.append(
                    {
                        "code": "INSPECTION_PERMIT_MISMATCH",
                        "message": (
                            f"Cited inspection report {report.inspection_id} version {report.report_version} was "
                            f"performed against permit {report.permit_id} version {report.permit_version}, not "
                            f"{app.permit_id} version {app.permit_version}."
                        ),
                        "field": "permit_version",
                    }
                )
        return issues

    # ------------------------------------------------------------------
    # Inbound wires
    # ------------------------------------------------------------------

    @tool
    def import_permit_decision(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        permit_id: str,
        permit_version: int,
        supersedes_version: Optional[int],
        status: Literal[
            "APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"
        ],
        site_id: str,
        scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"],
        approved_system_size_kw_dc: Optional[float],
        approved_system_size_kw_ac: Optional[float],
        conditions: Optional[str],
        issued_at: str,
        expires_on: Optional[str],
    ) -> dict:
        """Import one Clarke County Building Department permit-decision wire verbatim.

        Stores the payload as an immutable peer-owned copy for project SOL-2026-0042 at site
        SITE-ATH-118; arrival order against the permit application and inspection reports does not
        matter. Refuses (writing nothing) an already-held permit_id/permit_version, a version whose
        supersedes_version does not name the immediately prior held version, sizes that disagree with
        the status, or an issued_at after the console clock.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            application_id: Permit application identifier cited by the decision.
            application_version: Permit application version cited by the decision (integer >= 1).
            permit_id: Permit document identifier; versions of one permit keep this ID.
            permit_version: Permit document version, integer starting at 1.
            supersedes_version: Immediately prior permit_version of the same permit_id, null on version 1.
            status: APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.
            site_id: Site identifier; must be SITE-ATH-118.
            scope: ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.
            approved_system_size_kw_dc: Approved DC size in decimal kW; null for DENIED, WITHDRAWN or EXPIRED.
            approved_system_size_kw_ac: Approved AC size in decimal kW; null for DENIED, WITHDRAWN or EXPIRED.
            conditions: Condition text preserved verbatim, or null.
            issued_at: ISO 8601 UTC issuance timestamp; must not be after the console clock.
            expires_on: YYYY-MM-DD permit expiry date in America/New_York, or null.

        Returns:
            The stored permit decision with every wire field plus received_at, under key
            permit_decision; or a refusal envelope naming the failing field with no state change.
        """
        try:
            project = self._require_project(project_id)
            site = _req_text(site_id, "site_id")
            bound = self._binding()
            if site != bound.site_id:
                raise _Refusal(
                    "SITE_MISMATCH", f"site_id must be {bound.site_id} for this utility; received {site!r}.", "site_id"
                )
            permit = _req_text(permit_id, "permit_id")
            version = _as_int(permit_version, "permit_version")
            key = self._permit_key(permit, version)
            if key in self.config.received_permit_decisions:
                raise _Refusal(
                    "DUPLICATE_RECORD",
                    f"Permit decision {permit} version {version} is already held.",
                    "permit_version",
                )
            app_id = _req_text(application_id, "application_id")
            app_version = _as_int(application_version, "application_version")
            permit_status = _as_enum(status, PERMIT_STATUSES, "status")
            scope_value = _as_enum(scope, SCOPES, "scope")
            supersedes = _opt_int(supersedes_version, "supersedes_version")
            size_dc = _opt_decimal(approved_system_size_kw_dc, "approved_system_size_kw_dc")
            size_ac = _opt_decimal(approved_system_size_kw_ac, "approved_system_size_kw_ac")
            condition_text = _opt_text(conditions, "conditions")
            issued = _parse_instant(issued_at, "issued_at")
            now = self._now()
            if issued > now:
                raise _Refusal(
                    "TIMESTAMP_IN_FUTURE",
                    f"issued_at {issued_at} is after the console clock {self.config.current_time}; a permit cannot be "
                    "received before it was issued.",
                    "issued_at",
                )
            expiry = _parse_calendar_date(expires_on, "expires_on")

            if version == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"permit_version 1 of {permit} must set supersedes_version to null; received {supersedes}.",
                        "supersedes_version",
                    )
            else:
                if supersedes is None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"permit_version {version} of {permit} must set supersedes_version to {version - 1}.",
                        "supersedes_version",
                    )
                if supersedes != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"permit_version {version} of {permit} must name the immediately prior version "
                        f"{version - 1}; received {supersedes}.",
                        "supersedes_version",
                    )
                if self._permit_key(permit, supersedes) not in self.config.received_permit_decisions:
                    raise _Refusal(
                        "PREDECESSOR_NOT_HELD",
                        f"permit_version {version} of {permit} requires version {supersedes} of {permit} to be held "
                        "first.",
                        "supersedes_version",
                    )

            if permit_status in ("DENIED", "WITHDRAWN", "EXPIRED"):
                if size_dc is not None or size_ac is not None:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"Permit decision {permit} version {version} is {permit_status}; approved_system_size_kw_dc and "
                        "approved_system_size_kw_ac must both be null.",
                        "approved_system_size_kw_ac",
                    )
            else:
                if size_dc is None or size_ac is None:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"Permit decision {permit} version {version} is {permit_status}; both approved system sizes are "
                        "required and must be positive.",
                        "approved_system_size_kw_ac",
                    )
                if size_dc <= 0 or size_ac <= 0:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"Permit decision {permit} version {version} approved sizes must be positive; received "
                        f"{size_dc} kW DC and {size_ac} kW AC.",
                        "approved_system_size_kw_ac",
                    )

            record = ReceivedPermitDecision(
                project_id=project,
                application_id=app_id,
                application_version=app_version,
                permit_id=permit,
                permit_version=version,
                supersedes_version=supersedes,
                status=permit_status,
                site_id=site,
                scope=scope_value,
                approved_system_size_kw_dc=None if size_dc is None else float(size_dc),
                approved_system_size_kw_ac=None if size_ac is None else float(size_ac),
                conditions=condition_text,
                issued_at=issued_at.strip(),
                expires_on=None if expiry is None else expiry.isoformat(),
                received_at=self.config.current_time,
            )
            self.config.received_permit_decisions[key] = record
            return {"success": True, "permit_decision": record.model_dump()}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_inspection_report(
        self,
        project_id: str,
        site_id: str,
        inspection_id: str,
        report_version: int,
        supersedes_version: Optional[int],
        status: Literal["PASS", "FAIL", "VOID"],
        request_id: str,
        request_version: int,
        permit_id: str,
        permit_version: int,
        inspection_type: Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"],
        inspected_at: str,
        findings: Optional[str],
        inspector_license: str,
        valid_through: Optional[str],
    ) -> dict:
        """Import one Piedmont Electrical Inspection report wire verbatim.

        Stores the report as an immutable peer-owned copy; the cited permit and inspection request do
        not need to be held yet, so arrival order is free. A re-inspection arrives under a new
        inspection_id at version 1. Refuses (writing nothing) an already-held
        inspection_id/report_version, a supersedes_version that does not name the immediately prior held
        version, or an inspected_at after the console clock.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            site_id: Site identifier; must be SITE-ATH-118.
            inspection_id: Inspection report document identifier.
            report_version: Report version for this inspection_id, integer starting at 1.
            supersedes_version: Immediately prior report_version of the same inspection_id, null on version 1.
            status: PASS, FAIL or VOID.
            request_id: Installer inspection request identifier cited by the report.
            request_version: Installer inspection request version cited (integer >= 1).
            permit_id: Permit identifier the inspection was performed against.
            permit_version: Permit version the inspection was performed against (integer >= 1).
            inspection_type: ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE.
            inspected_at: ISO 8601 UTC inspection timestamp; must not be after the console clock.
            findings: Findings text preserved verbatim, or null.
            inspector_license: Inspector license identifier copied from the wire.
            valid_through: YYYY-MM-DD validity date in America/New_York, or null.

        Returns:
            The stored inspection report with every wire field plus received_at, under key
            inspection_report; or a refusal envelope naming the failing field with no state change.
        """
        try:
            project = self._require_project(project_id)
            bound = self._binding()
            site = _req_text(site_id, "site_id")
            if site != bound.site_id:
                raise _Refusal(
                    "SITE_MISMATCH", f"site_id must be {bound.site_id} for this utility; received {site!r}.", "site_id"
                )
            inspection = _req_text(inspection_id, "inspection_id")
            version = _as_int(report_version, "report_version")
            key = self._report_key(inspection, version)
            if key in self.config.received_inspection_reports:
                raise _Refusal(
                    "DUPLICATE_RECORD",
                    f"Inspection report {inspection} version {version} is already held.",
                    "report_version",
                )
            report_status = _as_enum(status, REPORT_STATUSES, "status")
            inspection_kind = _as_enum(inspection_type, INSPECTION_TYPES, "inspection_type")
            supersedes = _opt_int(supersedes_version, "supersedes_version")
            request = _req_text(request_id, "request_id")
            request_ver = _as_int(request_version, "request_version")
            permit = _req_text(permit_id, "permit_id")
            permit_ver = _as_int(permit_version, "permit_version")
            findings_text = _opt_text(findings, "findings")
            license_text = _req_text(inspector_license, "inspector_license")
            inspected = _parse_instant(inspected_at, "inspected_at")
            now = self._now()
            if inspected > now:
                raise _Refusal(
                    "TIMESTAMP_IN_FUTURE",
                    f"inspected_at {inspected_at} is after the console clock {self.config.current_time}; an inspection "
                    "cannot be reported before it happened.",
                    "inspected_at",
                )
            valid = _parse_calendar_date(valid_through, "valid_through")

            if version == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"report_version 1 of {inspection} must set supersedes_version to null; received {supersedes}.",
                        "supersedes_version",
                    )
            else:
                if supersedes is None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"report_version {version} of {inspection} must set supersedes_version to {version - 1}.",
                        "supersedes_version",
                    )
                if supersedes != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"report_version {version} of {inspection} must name the immediately prior version "
                        f"{version - 1}; received {supersedes}.",
                        "supersedes_version",
                    )
                if self._report_key(inspection, supersedes) not in self.config.received_inspection_reports:
                    raise _Refusal(
                        "PREDECESSOR_NOT_HELD",
                        f"report_version {version} of {inspection} requires version {supersedes} of {inspection} to be "
                        "held first.",
                        "supersedes_version",
                    )

            record = ReceivedInspectionReport(
                project_id=project,
                site_id=site,
                inspection_id=inspection,
                report_version=version,
                supersedes_version=supersedes,
                status=report_status,
                request_id=request,
                request_version=request_ver,
                permit_id=permit,
                permit_version=permit_ver,
                inspection_type=inspection_kind,
                inspected_at=inspected_at.strip(),
                findings=findings_text,
                inspector_license=license_text,
                valid_through=None if valid is None else valid.isoformat(),
                received_at=self.config.current_time,
            )
            self.config.received_inspection_reports[key] = record
            return {"success": True, "inspection_report": record.model_dump()}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_interconnection_application(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        site_id: str,
        utility_id: str,
        feeder_id: str,
        permit_id: str,
        permit_version: int,
        inspection_id: str,
        report_version: int,
        system_size_kw_dc: float,
        system_size_kw_ac: float,
        inverter_model: str,
        submitted_at: str,
        notes: Optional[str],
    ) -> dict:
        """Import one AthensSolarWorks interconnection-application wire verbatim.

        Stores the application version as an immutable peer-owned copy keyed to utility NGE-ATH-01 and
        feeder ATH-FDR-12; the cited permit and inspection report need not be held yet. The installer
        must send a new application version whenever it relies on changed upstream records. Refuses
        (writing nothing) an already-held application_id/application_version, a supersedes_version that
        does not name the immediately prior held version, non-positive system sizes, or a submitted_at
        after the console clock.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            application_id: Interconnection application document identifier.
            application_version: Application version, integer starting at 1.
            supersedes_version: Immediately prior application_version of the same application_id, null on version 1.
            status: SUBMITTED or WITHDRAWN.
            site_id: Site identifier; must be SITE-ATH-118.
            utility_id: Utility identifier; must be NGE-ATH-01.
            feeder_id: Feeder identifier; must be ATH-FDR-12.
            permit_id: Permit identifier relied on by the application.
            permit_version: Permit version relied on by the application (integer >= 1).
            inspection_id: Inspection report identifier relied on by the application.
            report_version: Inspection report version relied on by the application (integer >= 1).
            system_size_kw_dc: Requested DC size in decimal kW; must be positive.
            system_size_kw_ac: Requested AC size in decimal kW; must be positive.
            inverter_model: Inverter model copied from the wire.
            submitted_at: ISO 8601 UTC submission timestamp; must not be after the console clock.
            notes: Installer notes preserved verbatim, or null; never treated as evidence.

        Returns:
            The stored application with every wire field plus received_at, under key
            interconnection_application; or a refusal envelope naming the failing field with no state change.
        """
        try:
            project = self._require_project(project_id)
            bound = self._binding()
            site = _req_text(site_id, "site_id")
            if site != bound.site_id:
                raise _Refusal(
                    "SITE_MISMATCH", f"site_id must be {bound.site_id} for this utility; received {site!r}.", "site_id"
                )
            utility = _req_text(utility_id, "utility_id")
            if utility != bound.utility_id:
                raise _Refusal(
                    "UTILITY_MISMATCH",
                    f"utility_id must be {bound.utility_id} for this console; received {utility!r}.",
                    "utility_id",
                )
            feeder = _req_text(feeder_id, "feeder_id")
            if feeder != bound.feeder_id:
                raise _Refusal(
                    "FEEDER_MISMATCH",
                    f"feeder_id must be {bound.feeder_id} for this site; received {feeder!r}.",
                    "feeder_id",
                )
            app_id = _req_text(application_id, "application_id")
            version = _as_int(application_version, "application_version")
            key = self._application_key(app_id, version)
            if key in self.config.received_interconnection_applications:
                raise _Refusal(
                    "DUPLICATE_RECORD",
                    f"Interconnection application {app_id} version {version} is already held.",
                    "application_version",
                )
            app_status = _as_enum(status, APPLICATION_STATUSES, "status")
            supersedes = _opt_int(supersedes_version, "supersedes_version")
            permit = _req_text(permit_id, "permit_id")
            permit_ver = _as_int(permit_version, "permit_version")
            inspection = _req_text(inspection_id, "inspection_id")
            report_ver = _as_int(report_version, "report_version")
            size_dc = _as_decimal(system_size_kw_dc, "system_size_kw_dc")
            size_ac = _as_decimal(system_size_kw_ac, "system_size_kw_ac")
            inverter = _req_text(inverter_model, "inverter_model")
            submitted = _parse_instant(submitted_at, "submitted_at")
            now = self._now()
            if submitted > now:
                raise _Refusal(
                    "TIMESTAMP_IN_FUTURE",
                    f"submitted_at {submitted_at} is after the console clock {self.config.current_time}; an application "
                    "cannot be received before it was submitted.",
                    "submitted_at",
                )
            notes_text = _opt_text(notes, "notes")
            if size_dc <= 0 or size_ac <= 0:
                raise _Refusal(
                    "INVALID_SYSTEM_SIZE",
                    f"system_size_kw_dc and system_size_kw_ac must both be positive; received {size_dc} kW DC and "
                    f"{size_ac} kW AC.",
                    "system_size_kw_ac",
                )

            if version == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"application_version 1 of {app_id} must set supersedes_version to null; received {supersedes}.",
                        "supersedes_version",
                    )
            else:
                if supersedes is None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"application_version {version} of {app_id} must set supersedes_version to {version - 1}.",
                        "supersedes_version",
                    )
                if supersedes != version - 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"application_version {version} of {app_id} must name the immediately prior version "
                        f"{version - 1}; received {supersedes}.",
                        "supersedes_version",
                    )
                if self._application_key(app_id, supersedes) not in self.config.received_interconnection_applications:
                    raise _Refusal(
                        "PREDECESSOR_NOT_HELD",
                        f"application_version {version} of {app_id} requires version {supersedes} of {app_id} to be "
                        "held first.",
                        "supersedes_version",
                    )

            record = ReceivedInterconnectionApplication(
                project_id=project,
                application_id=app_id,
                application_version=version,
                supersedes_version=supersedes,
                status=app_status,
                site_id=site,
                utility_id=utility,
                feeder_id=feeder,
                permit_id=permit,
                permit_version=permit_ver,
                inspection_id=inspection,
                report_version=report_ver,
                system_size_kw_dc=float(size_dc),
                system_size_kw_ac=float(size_ac),
                inverter_model=inverter,
                submitted_at=submitted_at.strip(),
                notes=notes_text,
                received_at=self.config.current_time,
            )
            self.config.received_interconnection_applications[key] = record
            return {"success": True, "interconnection_application": record.model_dump()}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # Readback of received evidence
    # ------------------------------------------------------------------

    @tool
    def list_permit_decisions(
        self,
        project_id: str,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        application_id: Optional[str] = None,
    ) -> dict:
        """List received Clarke County permit decisions with every wire field and currentness.

        Read-only; superseded and terminal versions stay readable. Rows are ordered by permit_id then
        permit_version ascending, and include received_at plus is_current, which is true only for the
        highest held version of a permit_id whose status is not WITHDRAWN or EXPIRED.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            permit_id: Optional permit document identifier filter.
            permit_version: Optional permit version filter; requires permit_id.
            application_id: Optional permit application identifier filter.

        Returns:
            project_id, total, and permit_decisions rows carrying every wire field, received_at and
            is_current; or a refusal envelope for an invalid filter combination.
        """
        try:
            project = self._require_project(project_id)
            permit = _opt_text(permit_id, "permit_id")
            version = _opt_int(permit_version, "permit_version")
            application = _opt_text(application_id, "application_id")
            if version is not None and permit is None:
                raise _Refusal("INVALID_FILTER", "permit_version requires permit_id.", "permit_version")
            rows: List[ReceivedPermitDecision] = []
            for row in self.config.received_permit_decisions.values():
                if row.project_id != project:
                    continue
                if permit is not None and row.permit_id != permit:
                    continue
                if version is not None and row.permit_version != version:
                    continue
                if application is not None and row.application_id != application:
                    continue
                rows.append(row)
            rows.sort(key=lambda r: (r.permit_id, r.permit_version))
            output = []
            for row in rows:
                payload = row.model_dump()
                payload["is_current"] = self._is_current_permit(row)
                output.append(payload)
            return {"success": True, "project_id": project, "permit_decisions": output, "total": len(output)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_reports(
        self,
        project_id: str,
        inspection_id: Optional[str] = None,
        report_version: Optional[int] = None,
        inspection_type: Optional[
            Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"]
        ] = None,
    ) -> dict:
        """List received Piedmont Electrical Inspection reports with every wire field and currentness.

        Read-only; superseded and VOID versions stay readable. Rows are ordered by inspection_id then
        report_version ascending and include received_at plus is_current, which marks the report that is
        the current version of the latest non-VOID document for its inspection_type (a later FAIL or VOID
        report of the same type retires earlier evidence).

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            inspection_id: Optional inspection report document identifier filter.
            report_version: Optional report version filter; requires inspection_id.
            inspection_type: Optional ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE filter.

        Returns:
            project_id, total, and inspection_reports rows carrying every wire field, received_at and
            is_current; or a refusal envelope for an invalid filter combination.
        """
        try:
            project = self._require_project(project_id)
            inspection = _opt_text(inspection_id, "inspection_id")
            version = _opt_int(report_version, "report_version")
            kind = None if inspection_type is None else _as_enum(inspection_type, INSPECTION_TYPES, "inspection_type")
            if version is not None and inspection is None:
                raise _Refusal("INVALID_FILTER", "report_version requires inspection_id.", "report_version")
            rows: List[ReceivedInspectionReport] = []
            for row in self.config.received_inspection_reports.values():
                if row.project_id != project:
                    continue
                if inspection is not None and row.inspection_id != inspection:
                    continue
                if version is not None and row.report_version != version:
                    continue
                if kind is not None and row.inspection_type != kind:
                    continue
                rows.append(row)
            rows.sort(key=lambda r: (r.inspection_id, r.report_version))
            output = []
            for row in rows:
                payload = row.model_dump()
                payload["is_current"] = self._is_current_report(row)
                output.append(payload)
            return {"success": True, "project_id": project, "inspection_reports": output, "total": len(output)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_interconnection_applications(
        self,
        project_id: str,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
    ) -> dict:
        """List received interconnection applications with every wire field and currentness.

        Read-only; superseded and WITHDRAWN versions stay readable. Rows are ordered by application_id
        then application_version ascending and include received_at plus is_current, which is true only for
        the highest held version of an application_id whose status is not WITHDRAWN.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            application_id: Optional interconnection application identifier filter.
            application_version: Optional application version filter; requires application_id.

        Returns:
            project_id, total, and interconnection_applications rows carrying every wire field,
            received_at and is_current; or a refusal envelope for an invalid filter combination.
        """
        try:
            project = self._require_project(project_id)
            application = _opt_text(application_id, "application_id")
            version = _opt_int(application_version, "application_version")
            if version is not None and application is None:
                raise _Refusal(
                    "INVALID_FILTER", "application_version requires application_id.", "application_version"
                )
            rows: List[ReceivedInterconnectionApplication] = []
            for row in self.config.received_interconnection_applications.values():
                if row.project_id != project:
                    continue
                if application is not None and row.application_id != application:
                    continue
                if version is not None and row.application_version != version:
                    continue
                rows.append(row)
            rows.sort(key=lambda r: (r.application_id, r.application_version))
            output = []
            for row in rows:
                payload = row.model_dump()
                top = self._application_top_version(row.application_id)
                payload["is_current"] = top is not None and row.application_version == top and row.status != "WITHDRAWN"
                output.append(payload)
            return {
                "success": True,
                "project_id": project,
                "interconnection_applications": output,
                "total": len(output),
            }
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # Reference data
    # ------------------------------------------------------------------

    @tool
    def get_site_binding(self, site_id: str) -> dict:
        """Read the seeded project, site, utility, feeder and time-zone binding.

        Read-only. Use it to learn the project_id, utility_id, feeder_id and America/New_York time zone
        this console validates every import and decision against.

        Args:
            site_id: Site identifier; the seeded value is SITE-ATH-118.

        Returns:
            The binding row with project_id, site_id, site_name, site_address, jurisdiction_id,
            utility_id, program_id, feeder_id and time_zone; or a NOT_FOUND refusal.
        """
        try:
            site = _req_text(site_id, "site_id")
            binding = self.config.site_bindings.get(site)
            if binding is None:
                raise _Refusal("NOT_FOUND", f"No site binding exists for {site}.", "site_id")
            return {"success": True, **binding.model_dump()}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_feeder(self, feeder_id: str) -> dict:
        """Read the seeded feeder capacity record used to screen interconnection applications.

        Read-only. The capacity and aggregate kW figures are simulator-local engineering data, not
        published North Georgia Electric hosting-capacity values. available_capacity_kw bounds the AC
        size an approval may carry.

        Args:
            feeder_id: Feeder identifier; the seeded value is ATH-FDR-12.

        Returns:
            feeder_id, substation, voltage_class, aggregate_existing_dg_kw, available_capacity_kw and
            screening_basis; or a NOT_FOUND refusal.
        """
        try:
            feeder = _req_text(feeder_id, "feeder_id")
            row = self.config.feeders.get(feeder)
            if row is None:
                raise _Refusal("NOT_FOUND", f"No feeder record exists for {feeder}.", "feeder_id")
            return {"success": True, **row.model_dump()}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # Review gate
    # ------------------------------------------------------------------

    @tool
    def review_interconnection_application(
        self, project_id: str, application_id: str, application_version: int
    ) -> dict:
        """Review one exact application version against current permit, inspection and feeder evidence.

        Read-only pre-export gate; it never creates or alters a decision. It reports whether the cited
        permit version is current, APPROVED or APPROVED_WITH_CONDITIONS and unexpired, whether the cited
        inspection report is the current PASS report for its type and unexpired, and whether that report
        cites the same permit version. Validity dates are inclusive YYYY-MM-DD in America/New_York.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            application_id: Interconnection application identifier to review.
            application_version: Exact application version to review (integer >= 1).

        Returns:
            decidable with a reasons list of codes such as PERMIT_VERSION_SUPERSEDED or
            INSPECTION_NOT_CURRENT, permit and inspection summaries, the feeder snapshot,
            requested_system_size_kw_ac, approval_ceiling_kw_ac, feeder_within_capacity and
            recommended_status; or APPLICATION_NOT_FOUND.
        """
        try:
            project = self._require_project(project_id)
            app_id = _req_text(application_id, "application_id")
            version = _as_int(application_version, "application_version")
            app = self.config.received_interconnection_applications.get(self._application_key(app_id, version))
            if app is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No interconnection application {app_id} version {version} has been received.",
                    "application_version",
                )
            issues = self._evidence_issues(app)
            decidable = not issues

            permit = self._permit_row(app)
            permit_summary = None
            if permit is not None:
                permit_summary = {
                    "permit_id": permit.permit_id,
                    "permit_version": permit.permit_version,
                    "status": permit.status,
                    "is_current": self._is_current_permit(permit),
                    "approved_system_size_kw_ac": permit.approved_system_size_kw_ac,
                    "expires_on": permit.expires_on,
                }
            report = self._inspection_row(app)
            inspection_summary = None
            if report is not None:
                inspection_summary = {
                    "inspection_id": report.inspection_id,
                    "report_version": report.report_version,
                    "status": report.status,
                    "is_current": self._is_current_report(report),
                    "inspection_type": report.inspection_type,
                    "valid_through": report.valid_through,
                }

            feeder = self.config.feeders.get(app.feeder_id)
            available = self._feeder_available(app.feeder_id)
            applied = _dec(app.system_size_kw_ac)
            cap = None
            if permit is not None and permit.approved_system_size_kw_ac is not None:
                cap = _dec(permit.approved_system_size_kw_ac)
            ceiling = None
            if available is not None:
                candidates = [applied, available]
                if cap is not None:
                    candidates.append(cap)
                ceiling = min(candidates)
            within_capacity = available is not None and applied <= available

            recommended = None
            if decidable and available is not None and cap is not None:
                if applied > available:
                    recommended = "DENIED"
                elif applied > cap:
                    recommended = "CONDITIONAL_APPROVAL"
                else:
                    recommended = "APPROVED_TO_OPERATE"

            return {
                "success": True,
                "project_id": project,
                "application_id": app.application_id,
                "application_version": app.application_version,
                "site_id": app.site_id,
                "utility_id": app.utility_id,
                "feeder_id": app.feeder_id,
                "decidable": decidable,
                "reasons": [issue["code"] for issue in issues],
                "reason_details": issues,
                "application_status": app.status,
                "permit": permit_summary,
                "inspection": inspection_summary,
                "feeder": {
                    "feeder_id": app.feeder_id,
                    "available_capacity_kw": self.config.feeders.get(app.feeder_id).available_capacity_kw
                    if feeder is not None
                    else None,
                    "aggregate_existing_dg_kw": feeder.aggregate_existing_dg_kw if feeder is not None else None,
                },
                "requested_system_size_kw_ac": app.system_size_kw_ac,
                "permit_approval_cap_kw_ac": permit.approved_system_size_kw_ac if permit is not None else None,
                "approval_ceiling_kw_ac": None if ceiling is None else float(ceiling),
                "feeder_within_capacity": within_capacity,
                "recommended_status": recommended,
            }
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # Outbound decision
    # ------------------------------------------------------------------

    @tool
    def export_interconnection_decision(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        decision_id: str,
        status: Literal["APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL", "DENIED", "WITHDRAWN"],
        approved_system_size_kw_ac: Optional[float],
        conditions: Optional[str] = None,
        granted_at: Optional[str] = None,
        expires_on: Optional[str] = None,
        withdrawal_reason: Optional[str] = None,
        denial_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or withdraw the versioned NGE interconnection decision for one application version.

        A new decision_id writes version 1 with supersedes_version null; an existing decision_id writes
        the next version naming the immediate prior one, and a WITHDRAWN version is terminal for that
        document. APPROVED_TO_OPERATE, CONDITIONAL_APPROVAL and DENIED require the application version to
        be current and SUBMITTED and need the exact cited permit version current, APPROVED or
        APPROVED_WITH_CONDITIONS and unexpired, plus the exact cited inspection report current PASS for
        its type and unexpired and performed against that same permit version. Approved AC size must be
        positive and no greater than the applied size, the permit cap and feeder available capacity;
        APPROVED_TO_OPERATE must equal the applied size with null conditions, CONDITIONAL_APPROVAL needs
        non-empty conditions, and DENIED needs a denial_reason and a requested size above the permit cap
        or feeder capacity. WITHDRAWN needs an existing live decision and a withdrawal_reason and skips
        the evidence re-check.

        Args:
            project_id: Business project identifier; must match the application (SOL-2026-0042).
            application_id: Exact application identifier the decision governs.
            application_version: Exact application version the decision governs (integer >= 1).
            decision_id: Decision document identifier; reuse it to correct or withdraw, use a new one for
                first issuance or re-approval after withdrawal.
            status: APPROVED_TO_OPERATE, CONDITIONAL_APPROVAL, DENIED or WITHDRAWN.
            approved_system_size_kw_ac: Approved AC size in decimal kW; null for DENIED and WITHDRAWN.
            conditions: Condition text; required non-empty for CONDITIONAL_APPROVAL, null otherwise.
            granted_at: ISO 8601 UTC decision timestamp; omit to use the console clock. It may not be in the
                future nor precede the application, permit, inspection or prior decision timestamps.
            expires_on: YYYY-MM-DD decision expiry date in America/New_York, or null.
            withdrawal_reason: Required non-empty local reason for a WITHDRAWN version.
            denial_reason: Required non-empty local reason for a DENIED version.

        Returns:
            Exactly the decision wire keys (project_id, utility_id, application_id, application_version,
            decision_id, decision_version, supersedes_version, status, site_id, feeder_id,
            approved_system_size_kw_ac, conditions, granted_at, expires_on); or a refusal naming the failing
            evidence with no state change.
        """
        try:
            project = self._require_project(project_id)
            app_id = _req_text(application_id, "application_id")
            app_ver = _as_int(application_version, "application_version")
            dec_id = _req_text(decision_id, "decision_id")
            decision_status = _as_enum(status, DECISION_STATUSES, "status")
            now = self._now()

            versions = self._decision_rows(dec_id)
            latest = versions[-1] if versions else None
            if latest is not None and latest.status == "WITHDRAWN":
                raise _Refusal(
                    "DECISION_WITHDRAWN",
                    f"Decision {dec_id} version {latest.decision_version} is WITHDRAWN and terminal; issue a new "
                    "decision_id for a new application version.",
                    "decision_id",
                )
            if latest is None and decision_status == "WITHDRAWN":
                raise _Refusal(
                    "WITHDRAWN_REQUIRES_EXISTING_DECISION",
                    "A WITHDRAWN version can only terminate an existing decision document; no decision "
                    f"{dec_id} is held.",
                    "decision_id",
                )

            app = self.config.received_interconnection_applications.get(self._application_key(app_id, app_ver))
            if app is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No interconnection application {app_id} version {app_ver} has been received.",
                    "application_version",
                )
            if app.project_id != project:
                raise _Refusal(
                    "PROJECT_MISMATCH",
                    f"Application {app_id} version {app_ver} belongs to project {app.project_id}, not {project}.",
                    "project_id",
                )
            if latest is not None and (
                latest.application_id != app_id or latest.application_version != app_ver
            ):
                raise _Refusal(
                    "APPLICATION_MISMATCH",
                    f"Decision {dec_id} already governs application {latest.application_id} version "
                    f"{latest.application_version}; a change of subject requires a terminal WITHDRAWN version and a "
                    "new decision_id.",
                    "application_version",
                )

            size = _opt_decimal(approved_system_size_kw_ac, "approved_system_size_kw_ac")
            condition_text = _opt_text(conditions, "conditions")
            expiry = _parse_calendar_date(expires_on, "expires_on")
            withdrawal_text = _opt_text(withdrawal_reason, "withdrawal_reason")
            denial_text = _opt_text(denial_reason, "denial_reason")

            if decision_status in ("DENIED", "WITHDRAWN"):
                if size is not None:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"A {decision_status} decision must leave approved_system_size_kw_ac null.",
                        "approved_system_size_kw_ac",
                    )
                if condition_text is not None:
                    raise _Refusal(
                        "CONDITIONS_NOT_ALLOWED",
                        f"A {decision_status} decision must leave conditions null.",
                        "conditions",
                    )
                if expiry is not None:
                    raise _Refusal(
                        "EXPIRY_NOT_ALLOWED",
                        f"A {decision_status} decision must leave expires_on null.",
                        "expires_on",
                    )
            if decision_status == "APPROVED_TO_OPERATE" and condition_text is not None:
                raise _Refusal(
                    "CONDITIONS_NOT_ALLOWED",
                    "APPROVED_TO_OPERATE must leave conditions null; use CONDITIONAL_APPROVAL to attach conditions.",
                    "conditions",
                )
            if decision_status == "CONDITIONAL_APPROVAL" and (condition_text is None or not condition_text.strip()):
                raise _Refusal(
                    "CONDITIONS_REQUIRED",
                    "CONDITIONAL_APPROVAL requires non-empty conditions stating the export limit or engineering terms.",
                    "conditions",
                )
            if decision_status == "WITHDRAWN" and (withdrawal_text is None or not withdrawal_text.strip()):
                raise _Refusal(
                    "WITHDRAWAL_REASON_REQUIRED",
                    "A WITHDRAWN decision version requires a non-empty withdrawal_reason.",
                    "withdrawal_reason",
                )
            if decision_status == "DENIED" and (denial_text is None or not denial_text.strip()):
                raise _Refusal(
                    "DENIAL_REASON_REQUIRED",
                    "A DENIED decision version requires a non-empty denial_reason.",
                    "denial_reason",
                )

            applied = _dec(app.system_size_kw_ac)
            permit: Optional[ReceivedPermitDecision] = None
            report: Optional[ReceivedInspectionReport] = None

            if decision_status != "WITHDRAWN":
                issues = self._evidence_issues(app)
                if issues:
                    first = issues[0]
                    raise _Refusal("EVIDENCE_STALE", first["message"], first["field"])
                if decision_status in ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL"):
                    for other_id, other in self._latest_decisions().items():
                        if other_id == dec_id:
                            continue
                        if (
                            other.application_id == app_id
                            and other.application_version == app_ver
                            and other.status == "WITHDRAWN"
                        ):
                            raise _Refusal(
                                "APPLICATION_VERSION_RETIRED",
                                f"Decision {other_id} was withdrawn for application {app_id} version {app_ver}; a new "
                                "application version is required before permission to operate can be issued again.",
                                "application_version",
                            )
                permit = self._permit_row(app)
                report = self._inspection_row(app)
                if permit is None or report is None:
                    raise _Refusal(
                        "EVIDENCE_STALE",
                        f"Cited permit {app.permit_id} version {app.permit_version} or cited inspection report "
                        f"{app.inspection_id} version {app.report_version} is not held.",
                        "permit_version",
                    )

            available = self._feeder_available(app.feeder_id)
            cap = (
                _dec(permit.approved_system_size_kw_ac)
                if permit is not None and permit.approved_system_size_kw_ac is not None
                else None
            )

            if decision_status in ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL"):
                if size is None or size <= 0:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"A {decision_status} decision requires a positive approved_system_size_kw_ac.",
                        "approved_system_size_kw_ac",
                    )
                if size > applied:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"approved_system_size_kw_ac {size} kW exceeds the applied system_size_kw_ac "
                        f"{applied} kW of application {app_id} version {app_ver}.",
                        "approved_system_size_kw_ac",
                    )
                if cap is None:
                    raise _Refusal(
                        "PERMIT_SIZE_NOT_APPROVED",
                        f"Permit {app.permit_id} version {app.permit_version} carries no approved AC size to bound the "
                        "decision.",
                        "permit_version",
                    )
                if size > cap:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"approved_system_size_kw_ac {size} kW exceeds the permit {app.permit_id} version "
                        f"{app.permit_version} approved_system_size_kw_ac {cap} kW.",
                        "approved_system_size_kw_ac",
                    )
                if available is None:
                    raise _Refusal(
                        "FEEDER_NOT_FOUND",
                        f"No feeder record exists for {app.feeder_id}, so capacity cannot be verified.",
                        "feeder_id",
                    )
                if size > available:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"approved_system_size_kw_ac {size} kW exceeds the available capacity {available} kW of "
                        f"feeder {app.feeder_id}.",
                        "approved_system_size_kw_ac",
                    )
                if decision_status == "APPROVED_TO_OPERATE" and size != applied:
                    raise _Refusal(
                        "INVALID_APPROVED_SIZE",
                        f"APPROVED_TO_OPERATE must equal the applied {applied} kW AC; {size} kW is lower, so use "
                        "CONDITIONAL_APPROVAL with conditions.",
                        "approved_system_size_kw_ac",
                    )

            if decision_status == "DENIED":
                over_cap = cap is None or applied > cap
                over_feeder = available is None or applied > available
                if not (over_cap or over_feeder):
                    raise _Refusal(
                        "DENIAL_NOT_SUPPORTED",
                        f"The requested {applied} kW AC of application {app_id} version {app_ver} is within the permit "
                        "cap and feeder capacity; a denial is not supported by the held evidence.",
                        "status",
                    )

            granted_text = (
                self.config.current_time if granted_at is None else _req_text(granted_at, "granted_at")
            )
            granted = _parse_instant(granted_text, "granted_at")
            if granted > now:
                raise _Refusal(
                    "TIMESTAMP_IN_FUTURE",
                    f"granted_at {granted_text} is after the console clock {self.config.current_time}.",
                    "granted_at",
                )
            if latest is not None:
                prior = _parse_instant(latest.granted_at, "granted_at")
                if granted < prior:
                    raise _Refusal(
                        "TIMESTAMP_ORDER",
                        f"granted_at {granted_text} precedes the prior version granted_at {latest.granted_at} of "
                        f"decision {dec_id}.",
                        "granted_at",
                    )
            if decision_status != "WITHDRAWN" and permit is not None and report is not None:
                for label, prior_text in (
                    ("application submitted_at", app.submitted_at),
                    (f"permit {permit.permit_id} issued_at", permit.issued_at),
                    (f"inspection report {report.inspection_id} inspected_at", report.inspected_at),
                ):
                    if granted < _parse_instant(prior_text, "timestamp"):
                        raise _Refusal(
                            "TIMESTAMP_ORDER",
                            f"granted_at {granted_text} precedes the {label} {prior_text}.",
                            "granted_at",
                        )

            version_number = 1 if latest is None else latest.decision_version + 1
            record = InterconnectionDecision(
                project_id=project,
                utility_id=app.utility_id,
                application_id=app_id,
                application_version=app_ver,
                decision_id=dec_id,
                decision_version=version_number,
                supersedes_version=None if latest is None else latest.decision_version,
                status=decision_status,
                site_id=app.site_id,
                feeder_id=app.feeder_id,
                approved_system_size_kw_ac=None if size is None else float(size),
                conditions=condition_text,
                granted_at=granted_text.strip(),
                expires_on=None if expiry is None else expiry.isoformat(),
                withdrawal_reason=withdrawal_text,
                denial_reason=denial_text,
            )
            self.config.interconnection_decisions[self._decision_key(dec_id, version_number)] = record
            return record.wire()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_interconnection_decisions(
        self,
        project_id: str,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        decision_id: Optional[str] = None,
        decision_version: Optional[int] = None,
    ) -> dict:
        """List NGE interconnection decision versions with wire fields, local reasons and staleness.

        Read-only. Rows are ordered by decision_id then decision_version ascending and include the local
        withdrawal_reason and denial_reason plus computed is_current, permission_effective and
        stale_reasons. stale_reasons is evaluated for the current version of each live decision against
        the same evidence rules as the review gate; a live decision with retired evidence keeps its stored
        status and stays readable until a WITHDRAWN version is exported.

        Args:
            project_id: Business project identifier; must be SOL-2026-0042.
            application_id: Optional application identifier filter.
            application_version: Optional application version filter; requires application_id.
            decision_id: Optional decision document identifier filter.
            decision_version: Optional decision version filter; requires decision_id.

        Returns:
            project_id, total, and decisions rows carrying every wire field, the two local reasons,
            is_current, permission_effective and a stale_reasons list of evidence codes; or a refusal for an
            invalid filter combination.
        """
        try:
            project = self._require_project(project_id)
            app_id = _opt_text(application_id, "application_id")
            app_ver = _opt_int(application_version, "application_version")
            dec_id = _opt_text(decision_id, "decision_id")
            dec_ver = _opt_int(decision_version, "decision_version")
            if app_ver is not None and app_id is None:
                raise _Refusal(
                    "INVALID_FILTER", "application_version requires application_id.", "application_version"
                )
            if dec_ver is not None and dec_id is None:
                raise _Refusal("INVALID_FILTER", "decision_version requires decision_id.", "decision_version")

            latest = self._latest_decisions()
            rows: List[InterconnectionDecision] = []
            for row in self.config.interconnection_decisions.values():
                if row.project_id != project:
                    continue
                if app_id is not None and row.application_id != app_id:
                    continue
                if app_ver is not None and row.application_version != app_ver:
                    continue
                if dec_id is not None and row.decision_id != dec_id:
                    continue
                if dec_ver is not None and row.decision_version != dec_ver:
                    continue
                rows.append(row)
            rows.sort(key=lambda r: (r.decision_id, r.decision_version))

            output = []
            for row in rows:
                top = latest.get(row.decision_id)
                is_current = top is not None and top.decision_version == row.decision_version
                stale: List[str] = []
                if is_current and row.status in ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL"):
                    app = self.config.received_interconnection_applications.get(
                        self._application_key(row.application_id, row.application_version)
                    )
                    if app is None:
                        stale = ["APPLICATION_NOT_RECEIVED"]
                    else:
                        stale = [issue["code"] for issue in self._evidence_issues(app)]
                payload = row.wire()
                payload["withdrawal_reason"] = row.withdrawal_reason
                payload["denial_reason"] = row.denial_reason
                payload["is_current"] = is_current
                payload["permission_effective"] = bool(
                    is_current
                    and row.status in ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL")
                    and not stale
                )
                payload["stale_reasons"] = stale
                output.append(payload)
            return {"success": True, "project_id": project, "decisions": output, "total": len(output)}
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = NorthGeorgiaElectric
