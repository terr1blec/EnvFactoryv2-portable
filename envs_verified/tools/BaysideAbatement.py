"""BaysideAbatement - the licensed abatement supervisor console for the 2026 Hathaway Mill
redevelopment (project HMR-2026, site SITE-HMR-14).

Bayside Abatement Inc. (ABT-0007) imports Hathaway Mills' versioned abatement work orders and
MassDEP's versioned notification acknowledgements, files and withdraws its ANF-001 / AQ-04
notifications, orders bulk and clearance samples from Harbor Analytical, imports versioned
laboratory reports, records local abatement and waste evidence, and exports versioned abatement
completions to Hathaway Mills.
"""

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import ClassVar, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Time zone handling: every calendar date in this environment is an America/New_York date.
# --------------------------------------------------------------------------------------

try:  # pragma: no cover - tz database is normally present
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - deterministic US Eastern fallback
    _NY_TZ = None

OPENING_TIME = "2026-04-06T13:00:00+00:00"


def _nth_sunday(year: int, month: int, index: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (index - 1))


def _fallback_offset(instant: datetime) -> timezone:
    utc = instant.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    if start <= utc < end:
        return timezone(timedelta(hours=-4))
    return timezone(timedelta(hours=-5))


def _to_local(instant: datetime) -> datetime:
    if _NY_TZ is not None:
        return instant.astimezone(_NY_TZ)
    return instant.astimezone(_fallback_offset(instant))


def _local_date(instant: datetime) -> date:
    return _to_local(instant).date()


def _local_midnight(day: date) -> datetime:
    """The UTC instant of 00:00 America/New_York on ``day``."""
    if _NY_TZ is not None:
        return datetime.combine(day, time(0, 0), tzinfo=_NY_TZ).astimezone(timezone.utc)
    noon = datetime.combine(day, time(12, 0), tzinfo=timezone.utc)
    offset = _fallback_offset(noon)
    return datetime.combine(day, time(0, 0), tzinfo=offset).astimezone(timezone.utc)


# --------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field:
        payload["field"] = field
    return {"error": payload}


def _validation_message(exc: ValidationError) -> str:
    parts: List[str] = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(piece) for piece in err.get("loc", ()))
        msg = str(err.get("msg", "invalid value"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) if parts else "state validation failed"


# --------------------------------------------------------------------------------------
# JSON value helpers
# --------------------------------------------------------------------------------------


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _ToolError("VALIDATION_ERROR", f"{field} is not a valid calendar date", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a timezone-aware ISO-8601 instant", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an ISO-8601 instant", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError("VALIDATION_ERROR", f"{field} must include a time zone offset", field)
    return parsed.astimezone(timezone.utc)


def _check_date(value, field: str):
    try:
        _parse_date(value, field)
    except _ToolError as exc:
        raise ValueError(exc.message)
    return value


def _check_instant(value, field: str):
    try:
        _parse_instant(value, field)
    except _ToolError as exc:
        raise ValueError(exc.message)
    return value


def _p_str(p: dict, name: str, allow_empty: bool = False) -> str:
    value = p.get(name)
    if value is None:
        raise _ToolError("VALIDATION_ERROR", f"{name} is required and may not be null", name)
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a string", name)
    if not allow_empty and not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{name} must not be empty", name)
    return value


def _p_opt_str(p: dict, name: str, allow_empty: bool = False) -> Optional[str]:
    value = p.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a string", name)
    if not allow_empty and not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{name} must not be empty", name)
    return value


def _p_nullable_str(p: dict, name: str) -> Optional[str]:
    value = p.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a string or null", name)
    return value


def _p_int(p: dict, name: str, minimum: Optional[int] = None) -> int:
    value = p.get(name)
    if value is None:
        raise _ToolError("VALIDATION_ERROR", f"{name} is required and may not be null", name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be an integer", name)
    if minimum is not None and value < minimum:
        raise _ToolError("VALIDATION_ERROR", f"{name} must be at least {minimum}", name)
    return value


def _p_nullable_int(p: dict, name: str, minimum: Optional[int] = None) -> Optional[int]:
    value = p.get(name)
    if value is None:
        return None
    return _p_int(p, name, minimum)


def _number_value(p: dict, name: str) -> float:
    value = p.get(name)
    if value is None:
        raise _ToolError("VALIDATION_ERROR", f"{name} is required and may not be null", name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a number", name)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a finite number", name)
    return number


def _p_number(p: dict, name: str, minimum: Optional[float] = None, maximum: Optional[float] = None) -> float:
    number = _number_value(p, name)
    if minimum is not None and number < minimum:
        raise _ToolError("VALIDATION_ERROR", f"{name} must be at least {minimum}", name)
    if maximum is not None and number > maximum:
        raise _ToolError("VALIDATION_ERROR", f"{name} must be at most {maximum}", name)
    return number


def _p_nullable_number(p: dict, name: str, minimum: Optional[float] = None) -> Optional[float]:
    if p.get(name) is None:
        return None
    return _p_number(p, name, minimum=minimum)


def _p_bool(p: dict, name: str) -> bool:
    value = p.get(name)
    if not isinstance(value, bool):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be a boolean", name)
    return value


def _p_enum(p: dict, name: str, allowed: Tuple[str, ...]) -> str:
    value = _p_str(p, name)
    if value not in allowed:
        raise _ToolError("VALIDATION_ERROR", f"{name} must be one of {', '.join(allowed)}", name)
    return value


def _p_opt_enum(p: dict, name: str, allowed: Tuple[str, ...]) -> Optional[str]:
    value = p.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError("VALIDATION_ERROR", f"{name} must be one of {', '.join(allowed)}", name)
    return value


def _p_date(p: dict, name: str) -> date:
    return _parse_date(_p_str(p, name), name)


def _p_instant(p: dict, name: str) -> datetime:
    value = p.get(name)
    if value is None:
        raise _ToolError("VALIDATION_ERROR", f"{name} is required and may not be null", name)
    return _parse_instant(value, name)


def _p_opt_instant(p: dict, name: str) -> Optional[datetime]:
    value = p.get(name)
    if value is None:
        return None
    return _parse_instant(value, name)


def _p_str_list(p: dict, name: str) -> List[str]:
    value = p.get(name)
    if not isinstance(value, list):
        raise _ToolError("VALIDATION_ERROR", f"{name} must be an array of strings", name)
    items: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _ToolError("VALIDATION_ERROR", f"{name} must contain only strings", name)
        items.append(item)
    return items


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------


class TemporalRecord(BaseModel):
    """Base model that validates calendar-date and instant string fields on load."""

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ()
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _validate_temporal_fields(self):
        for name in self.DATE_FIELDS:
            value = getattr(self, name, None)
            if value is not None:
                _check_date(value, name)
        for name in self.INSTANT_FIELDS:
            value = getattr(self, name, None)
            if value is not None:
                _check_instant(value, name)
        return self


class ReferenceRegister(TemporalRecord):
    """Static lookups shared by every validation and gate in this console."""

    project_id: str = Field(default="HMR-2026", description="Project ID, HMR-2026.")
    site_id: str = Field(default="SITE-HMR-14", description="Site ID, 14 Hathaway Street, Fall River MA.")
    owner_party_id: str = Field(default="OWN-0014", description="Hathaway Mills LLC.")
    contractor_party_id: str = Field(default="ABT-0007", description="Bayside Abatement Inc.")
    contractor_certification_expiry: str = Field(
        default="2027-03-31",
        description="Massachusetts asbestos contractor certification expiry as an America/New_York calendar date.",
    )
    lab_id: str = Field(default="LAB-0142", description="Harbor Analytical Laboratories.")
    lab_license_expiry: str = Field(
        default="2027-06-30",
        description="Massachusetts asbestos analytical-service licence expiry as an America/New_York calendar date.",
    )
    agency_id: str = Field(default="MADEP-ASB", description="MassDEP Asbestos Program, Southeast Regional Office.")
    supervisor_id: str = Field(default="SUP-0142", description="The signed-in licensed asbestos supervisor.")
    supervisor_license_expiry: str = Field(
        default="2027-05-31",
        description="Licensed asbestos supervisor licence expiry as an America/New_York calendar date.",
    )
    massdep_closure_dates: List[str] = Field(
        default_factory=lambda: [
            "2026-01-01",
            "2026-01-19",
            "2026-02-16",
            "2026-04-20",
            "2026-05-25",
            "2026-06-19",
            "2026-07-03",
            "2026-09-07",
            "2026-10-12",
            "2026-11-11",
            "2026-11-26",
            "2026-12-25",
        ],
        description="America/New_York dates on which MassDEP is closed for business and which do not count as working days.",
    )
    notification_lead_working_days: int = Field(
        default=10,
        ge=1,
        description="MassDEP open days required strictly between the filing date and the notified work start date.",
    )

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = (
        "contractor_certification_expiry",
        "lab_license_expiry",
        "supervisor_license_expiry",
    )

    @model_validator(mode="after")
    def _validate_closures(self):
        for value in self.massdep_closure_dates:
            _check_date(value, "massdep_closure_dates")
        return self


class AbatementWorkOrder(TemporalRecord):
    """A received Hathaway Mills abatement work order version."""

    work_order_id: str = Field(description="Hathaway Mills' business ID for the abatement work order.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version for the ID is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["ISSUED", "CANCELLED"] = Field(description="ISSUED or CANCELLED; CANCELLED is terminal.")
    project_id: str = Field(description="HMR-2026.")
    site_id: str = Field(description="SITE-HMR-14.")
    owner_party_id: str = Field(description="OWN-0014, Hathaway Mills LLC.")
    contractor_party_id: str = Field(description="ABT-0007, Bayside Abatement Inc.")
    permit_decision_id: str = Field(
        description="The city permit decision ID cited by the owner; recorded but not adjudicated by Bayside."
    )
    permit_decision_version: int = Field(ge=1, description="The exact cited city permit decision version.")
    scope: str = Field(description="Owner-supplied abatement scope; Bayside never edits it.")
    work_start_date: str = Field(description="Owner's planned abatement start as an America/New_York calendar date.")
    work_end_date: str = Field(description="Owner's planned abatement end as an America/New_York calendar date.")
    notification_required: bool = Field(description="Whether the owner requires a state notification for this work.")
    issued_at: str = Field(description="Instant the work order was issued by Hathaway Mills.")

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ("work_start_date", "work_end_date")
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("issued_at",)

    @model_validator(mode="after")
    def _validate_order_window(self):
        if date.fromisoformat(self.work_start_date) > date.fromisoformat(self.work_end_date):
            raise ValueError("work_start_date must not be after work_end_date")
        return self


class AbatementNotification(TemporalRecord):
    """A filed MassDEP ANF-001 / AQ-04 notification version."""

    notification_id: str = Field(description="Bayside business ID for the notification; reused for corrections and withdrawal.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.")
    work_order_id: str = Field(description="The work order this filing cites.")
    work_order_version: int = Field(ge=1, description="The exact work-order version cited at filing time.")
    contractor_party_id: str = Field(description="ABT-0007, derived from the work order.")
    site_id: str = Field(description="SITE-HMR-14, derived from the work order.")
    project_id: str = Field(description="HMR-2026, derived from the work order.")
    notification_date: str = Field(description="America/New_York calendar date the notification is filed.")
    work_start_date: str = Field(description="First date of the notified abatement window as an America/New_York date.")
    work_end_date: str = Field(description="Last date of the notified abatement window as an America/New_York date.")
    abatement_method: str = Field(description="Open method string such as WET_REMOVAL or GLOVE_BAG.")
    submitted_at: str = Field(description="Instant the filing was submitted.")

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ("notification_date", "work_start_date", "work_end_date")
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("submitted_at",)

    @model_validator(mode="after")
    def _validate_notified_window(self):
        if date.fromisoformat(self.work_start_date) > date.fromisoformat(self.work_end_date):
            raise ValueError("work_start_date must not be after work_end_date")
        return self


class NotificationAcknowledgement(TemporalRecord):
    """A received MassDEP acknowledgement for one exact notification version."""

    acknowledgement_id: str = Field(description="State acknowledgement business ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"] = Field(description="ACCEPTED, CONDITIONAL or REJECTED.")
    notification_id: str = Field(description="The notification ID being acknowledged.")
    notification_version: int = Field(ge=1, description="The exact notification version being acknowledged.")
    received_date: str = Field(description="MassDEP receipt date as an America/New_York calendar date.")
    conditions: List[str] = Field(default_factory=list, description="Condition strings; empty when none.")
    agency_id: str = Field(description="MADEP-ASB.")
    issued_at: str = Field(description="Instant the acknowledgement was issued.")

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ("received_date",)
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("issued_at",)


class SampleOrder(TemporalRecord):
    """A Bayside sample order version (BULK or AIR) sent to Harbor Analytical."""

    sample_order_id: str = Field(description="Bayside business ID for the sample order.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["OPEN", "CANCELLED"] = Field(description="OPEN or CANCELLED; CANCELLED is terminal.")
    work_order_id: str = Field(description="The work order cited by the sample order.")
    work_order_version: int = Field(ge=1, description="The exact work-order version cited at order time.")
    contractor_party_id: str = Field(description="ABT-0007, derived from the work order.")
    lab_id: str = Field(description="LAB-0142, Harbor Analytical Laboratories.")
    sample_type: Literal["BULK", "AIR"] = Field(description="BULK or AIR.")
    material_count: Optional[int] = Field(
        default=None, ge=1, description="Count of bulk materials, >=1, present only on BULK orders; null for AIR."
    )
    sample_count: Optional[int] = Field(
        default=None, ge=1, description="Count of air samples, >=1, present only on AIR orders; null for BULK."
    )
    requested_at: str = Field(description="Instant the order was first requested; preserved on later versions.")
    due_date: str = Field(description="Commercial turnaround request date as an America/New_York calendar date.")
    site_id: str = Field(description="SITE-HMR-14, derived from the work order.")

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ("due_date",)
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("requested_at",)

    @model_validator(mode="after")
    def _validate_counts(self):
        if self.sample_type == "BULK":
            if self.material_count is None:
                raise ValueError("material_count is required on a BULK sample order")
            if self.sample_count is not None:
                raise ValueError("sample_count must be absent on a BULK sample order")
        else:
            if self.sample_count is None:
                raise ValueError("sample_count is required on an AIR sample order")
            if self.material_count is not None:
                raise ValueError("material_count must be absent on an AIR sample order")
        return self


class BulkLabReport(TemporalRecord):
    """A received Harbor Analytical bulk (PLM) report version."""

    report_id: str = Field(description="Laboratory report business ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID; VOID is terminal.")
    sample_order_id: str = Field(description="The bulk sample order analyzed.")
    sample_order_version: int = Field(ge=1, description="The exact sample-order version analyzed.")
    sample_type: Literal["BULK"] = Field(description="BULK.")
    lab_id: str = Field(description="LAB-0142.")
    material: str = Field(description="Material analyzed; non-null for BULK reports.")
    result: Literal["POSITIVE", "NEGATIVE"] = Field(description="POSITIVE or NEGATIVE.")
    percent_asbestos: float = Field(
        ge=0, le=100, allow_inf_nan=False, description="Asbestos percentage 0-100 inclusive, stored as received."
    )
    fibers_per_cc: Optional[float] = Field(default=None, description="Null for BULK reports.")
    method: str = Field(description="Laboratory method, typically PLM.")
    analyzed_at: str = Field(description="Instant the laboratory analyzed the sample.")

    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("analyzed_at",)

    @model_validator(mode="after")
    def _validate_bulk_nulls(self):
        if self.fibers_per_cc is not None:
            raise ValueError("fibers_per_cc must be null on a BULK report")
        return self


class ClearanceReport(TemporalRecord):
    """A received Harbor Analytical clearance air report version."""

    report_id: str = Field(description="Laboratory report business ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["PASS", "FAIL", "VOID"] = Field(description="PASS, FAIL or VOID; VOID is terminal.")
    sample_order_id: str = Field(description="The AIR sample order analyzed.")
    sample_order_version: int = Field(ge=1, description="The exact sample-order version analyzed.")
    sample_type: Literal["AIR"] = Field(description="AIR.")
    lab_id: str = Field(description="LAB-0142.")
    material: Optional[str] = Field(default=None, description="Null for AIR reports.")
    result: Literal["PASS", "FAIL"] = Field(description="PASS or FAIL.")
    percent_asbestos: Optional[float] = Field(default=None, description="Null for AIR reports.")
    fibers_per_cc: float = Field(
        ge=0, allow_inf_nan=False, description="Airborne fiber concentration >= 0, stored as received."
    )
    method: str = Field(description="Laboratory method, typically TEM or PCM.")
    analyzed_at: str = Field(description="Instant the laboratory analyzed the sample.")

    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("analyzed_at",)

    @model_validator(mode="after")
    def _validate_air_nulls(self):
        if self.material is not None:
            raise ValueError("material must be null on an AIR report")
        if self.percent_asbestos is not None:
            raise ValueError("percent_asbestos must be null on an AIR report")
        return self


class AbatementCompletion(TemporalRecord):
    """A Bayside abatement completion version exported to Hathaway Mills."""

    completion_id: str = Field(description="Bayside business ID for the completion.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    status: Literal["COMPLETE", "CORRECTED"] = Field(description="COMPLETE on version 1, CORRECTED on later versions.")
    work_order_id: str = Field(description="The work order being completed.")
    work_order_version: int = Field(ge=1, description="The exact current work-order version cited.")
    contractor_party_id: str = Field(description="ABT-0007, derived from the work order.")
    clearance_report_id: str = Field(description="The cited clearance report ID.")
    clearance_report_version: int = Field(ge=1, description="The exact current clearance report version cited.")
    completed_at: str = Field(description="Instant the completion is declared.")
    waste_manifest_count: int = Field(
        ge=0, description="Derived count of ACTIVE waste shipment records for the work order; >= 0."
    )
    site_id: str = Field(description="SITE-HMR-14, derived from the work order.")

    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("completed_at",)


class LocalAbatementEvidence(TemporalRecord):
    """Bayside's local evidence of preparation, containment, supervision and visual inspection."""

    evidence_id: str = Field(description="Bayside local evidence ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1; on later versions the immediately prior version."
    )
    work_order_id: str = Field(description="The work order covered.")
    work_order_version: int = Field(ge=1, description="The current ISSUED work-order version covered.")
    supervisor_id: str = Field(description="SUP-0142, the signed-in licensed asbestos supervisor.")
    work_performed_start_date: str = Field(description="America/New_York date work actually began.")
    work_performed_end_date: str = Field(description="America/New_York date work actually ended.")
    pressure_differential_in_wc: float = Field(
        allow_inf_nan=False, description="Containment pressure in inches of water; completion requires -0.02 or more negative."
    )
    air_changes_per_hour: float = Field(
        allow_inf_nan=False, description="Containment air changes per hour; completion requires at least 4."
    )
    visual_inspection_no_debris: bool = Field(
        description="Whether the independent project-monitor visual inspection found no visible debris."
    )
    visual_inspection_by: str = Field(
        description="Name or role of the independent project monitor who performed the visual inspection."
    )
    satisfied_ack_conditions: List[str] = Field(
        default_factory=list, description="CONDITIONAL acknowledgement condition strings satisfied locally; empty when none."
    )
    recorded_at: str = Field(description="Instant this evidence version was recorded.")

    DATE_FIELDS: ClassVar[Tuple[str, ...]] = ("work_performed_start_date", "work_performed_end_date")
    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("recorded_at",)

    @model_validator(mode="after")
    def _validate_evidence_window(self):
        if date.fromisoformat(self.work_performed_start_date) > date.fromisoformat(self.work_performed_end_date):
            raise ValueError("work_performed_start_date must not be after work_performed_end_date")
        return self


class WasteShipment(TemporalRecord):
    """A local record of one off-site asbestos waste load."""

    shipment_id: str = Field(description="Bayside local waste shipment ID.")
    work_order_id: str = Field(description="The work order that generated the waste.")
    work_order_version: int = Field(ge=1, description="The work-order version in effect when the shipment was recorded.")
    shipped_at: str = Field(description="Instant the waste left the site.")
    quantity_tons: float = Field(ge=0, allow_inf_nan=False, description="Waste quantity in tons, >= 0.")
    transporter: str = Field(description="Waste transporter name.")
    disposal_site: str = Field(description="Off-site disposal facility name.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID; VOID is terminal.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided; null while ACTIVE.")

    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("shipped_at", "voided_at")


class MainModel(TemporalRecord):
    """Complete Bayside Abatement console state."""

    current_time: str = Field(default=OPENING_TIME, description="Current simulation instant (ISO-8601, timezone aware).")
    reference: ReferenceRegister = Field(default_factory=ReferenceRegister, description="Static reference lookups.")
    abatement_work_orders: Dict[str, AbatementWorkOrder] = Field(
        default_factory=dict, description="Received work-order versions keyed by '<work_order_id>#<version>'."
    )
    notifications: Dict[str, AbatementNotification] = Field(
        default_factory=dict, description="Filed notification versions keyed by '<notification_id>#<version>'."
    )
    notification_acknowledgements: Dict[str, NotificationAcknowledgement] = Field(
        default_factory=dict, description="Received acknowledgement versions keyed by '<acknowledgement_id>#<version>'."
    )
    sample_orders: Dict[str, SampleOrder] = Field(
        default_factory=dict, description="Sample-order versions keyed by '<sample_order_id>#<version>'."
    )
    bulk_lab_reports: Dict[str, BulkLabReport] = Field(
        default_factory=dict, description="Received bulk lab report versions keyed by '<report_id>#<version>'."
    )
    clearance_reports: Dict[str, ClearanceReport] = Field(
        default_factory=dict, description="Received clearance report versions keyed by '<report_id>#<version>'."
    )
    abatement_completions: Dict[str, AbatementCompletion] = Field(
        default_factory=dict, description="Exported completion versions keyed by '<completion_id>#<version>'."
    )
    abatement_evidence: Dict[str, LocalAbatementEvidence] = Field(
        default_factory=dict, description="Local abatement evidence versions keyed by '<evidence_id>#<version>'."
    )
    waste_shipments: Dict[str, WasteShipment] = Field(
        default_factory=dict, description="Waste shipment records keyed by shipment ID."
    )
    notification_seq: int = Field(default=0, ge=0, description="Allocator counter for generated notification IDs.")
    sample_order_seq: int = Field(default=0, ge=0, description="Allocator counter for generated sample-order IDs.")
    completion_seq: int = Field(default=0, ge=0, description="Allocator counter for generated completion IDs.")
    evidence_seq: int = Field(default=0, ge=0, description="Allocator counter for generated evidence IDs.")
    shipment_seq: int = Field(default=0, ge=0, description="Allocator counter for generated waste shipment IDs.")

    INSTANT_FIELDS: ClassVar[Tuple[str, ...]] = ("current_time",)


DATABASE_SCHEMA = [
    ReferenceRegister,
    AbatementWorkOrder,
    AbatementNotification,
    NotificationAcknowledgement,
    SampleOrder,
    BulkLabReport,
    ClearanceReport,
    AbatementCompletion,
    LocalAbatementEvidence,
    WasteShipment,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/notifications",
        "/sample_orders",
        "/abatement_evidence",
        "/waste_shipments",
        "/abatement_completions",
    ],
    "advance": [
        "/abatement_work_orders",
        "/notification_acknowledgements",
        "/bulk_lab_reports",
        "/clearance_reports",
    ],
    "protected": [
        "/reference",
        "/notifications/*/notification_id",
        "/notifications/*/version",
        "/abatement_completions/*/completion_id",
        "/abatement_completions/*/version",
    ],
    "collections": {},
}


_CHECK_FIELDS = {
    "work_order_current_issued": "work_order_version",
    "notification_submitted": "work_order_id",
    "acknowledgement_current": "work_order_id",
    "ack_conditions_satisfied": "satisfied_ack_conditions",
    "evidence_current": "work_order_version",
    "evidence_in_notified_window": "work_performed_end_date",
    "containment_and_visual_checks": "work_order_id",
    "clearance_report_current_pass": "clearance_report_version",
    "clearance_linked_to_work_order": "clearance_report_id",
    "completion_timing": "completed_at",
    "licenses_current": "completed_at",
}

_COUNTERS = ("notification_seq", "sample_order_seq", "completion_seq", "evidence_seq", "shipment_seq")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed / Advance authoring of this environment (pure, never mutates)."""
    if "reference" in before and before.get("reference") != after.get("reference"):
        raise ValueError(
            "/reference is read-only shared reference data; Seed may add records but may not "
            "rewrite project, site, party, laboratory, agency, supervisor, closure-date or lead values"
        )

    for counter in _COUNTERS:
        if int(after.get(counter) or 0) < int(before.get(counter) or 0):
            raise ValueError(
                f"/{counter} may not decrease ({before.get(counter)} -> {after.get(counter)}); "
                "the allocator counter is runtime owned and only ever increases"
            )

    work_orders = after.get("abatement_work_orders") or {}
    order_versions: Dict[str, List[int]] = {}
    for row in work_orders.values():
        order_versions.setdefault(row.get("work_order_id"), []).append(row.get("version"))

    def require_order(row: dict, label: str) -> None:
        wo_id = row.get("work_order_id")
        wo_version = row.get("work_order_version")
        if wo_version not in order_versions.get(wo_id, []):
            known = sorted(v for v in order_versions.get(wo_id, []) if v is not None)
            raise ValueError(
                f"{label} cites work order {wo_id} version {wo_version}, which does not exist in this state; "
                f"existing versions of {wo_id} are {known}. Author the work-order version first."
            )

    notifications = after.get("notifications") or {}
    notification_versions: Dict[str, List[int]] = {}
    for row in notifications.values():
        require_order(row, f"notification {row.get('notification_id')} version {row.get('version')}")
        notification_versions.setdefault(row.get("notification_id"), []).append(row.get("version"))

    for row in (after.get("notification_acknowledgements") or {}).values():
        nid, nver = row.get("notification_id"), row.get("notification_version")
        if nver not in notification_versions.get(nid, []):
            raise ValueError(
                f"acknowledgement {row.get('acknowledgement_id')} version {row.get('version')} answers "
                f"notification {nid} version {nver}, which does not exist; existing versions of {nid} are "
                f"{sorted(v for v in notification_versions.get(nid, []) if v is not None)}"
            )

    sample_orders = after.get("sample_orders") or {}
    order_types: Dict[str, Dict[int, str]] = {}
    for row in sample_orders.values():
        require_order(row, f"sample order {row.get('sample_order_id')} version {row.get('version')}")
        order_types.setdefault(row.get("sample_order_id"), {})[row.get("version")] = row.get("sample_type")

    for collection_name, expected_type in (("bulk_lab_reports", "BULK"), ("clearance_reports", "AIR")):
        for row in (after.get(collection_name) or {}).values():
            so_id = row.get("sample_order_id")
            so_version = row.get("sample_order_version")
            actual_type = order_types.get(so_id, {}).get(so_version)
            if actual_type != expected_type:
                raise ValueError(
                    f"{collection_name} report {row.get('report_id')} version {row.get('version')} cites sample order "
                    f"{so_id} version {so_version} of type {actual_type}, but a {expected_type} report requires an "
                    f"{expected_type} sample-order version that exists in this state"
                )

    for row in (after.get("abatement_evidence") or {}).values():
        require_order(row, f"abatement evidence {row.get('evidence_id')} version {row.get('version')}")

    for row in (after.get("waste_shipments") or {}).values():
        require_order(row, f"waste shipment {row.get('shipment_id')}")

    clearance_versions: Dict[str, List[int]] = {}
    for row in (after.get("clearance_reports") or {}).values():
        clearance_versions.setdefault(row.get("report_id"), []).append(row.get("version"))

    for row in (after.get("abatement_completions") or {}).values():
        require_order(row, f"abatement completion {row.get('completion_id')} version {row.get('version')}")
        report_id = row.get("clearance_report_id")
        report_version = row.get("clearance_report_version")
        if report_version not in clearance_versions.get(report_id, []):
            raise ValueError(
                f"abatement completion {row.get('completion_id')} version {row.get('version')} cites clearance report "
                f"{report_id} version {report_version}, which does not exist; existing versions of {report_id} are "
                f"{sorted(v for v in clearance_versions.get(report_id, []) if v is not None)}"
            )


class BaysideAbatement:
    """Bayside Abatement Inc.'s licensed abatement supervisor console for HMR-2026."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------------------------------------------------------------
    # internal helpers
    # ----------------------------------------------------------------------------------

    def _state(self) -> dict:
        return self.config.model_dump()

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    @staticmethod
    def _key(business_id: str, version: int) -> str:
        return f"{business_id}#{version}"

    @staticmethod
    def _versions(collection: Dict[str, dict], id_field: str, business_id: str) -> List[dict]:
        rows = [row for row in collection.values() if row.get(id_field) == business_id]
        rows.sort(key=lambda row: row.get("version", 0))
        return rows

    @staticmethod
    def _current_rows(collection: Dict[str, dict], id_field: str) -> List[dict]:
        latest: Dict[str, dict] = {}
        for row in collection.values():
            business_id = row.get(id_field)
            current = latest.get(business_id)
            if current is None or row.get("version", 0) > current.get("version", 0):
                latest[business_id] = row
        return sorted(latest.values(), key=lambda row: (row.get(id_field) or "", row.get("version", 0)))

    def _current_issued_work_order(self, state: dict, work_order_id: str, work_order_version: int) -> dict:
        rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        if not rows:
            raise _ToolError(
                "NOT_FOUND", f"work order {work_order_id} does not exist; import it first", "work_order_id"
            )
        current = rows[-1]
        if work_order_version != current["version"]:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"work order {work_order_id} version {work_order_version} is not the current version "
                f"{current['version']}",
                "work_order_version",
            )
        if current["status"] != "ISSUED":
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"work order {work_order_id} version {current['version']} is CANCELLED; no new notification "
                "filing, sample order or first completion is authorized (only a corrected version of an "
                "already exported completion may proceed)",
                "work_order_id",
            )
        return current

    def _current_work_order_for_local_record(
        self, state: dict, work_order_id: str, work_order_version: int
    ) -> dict:
        """Resolve the work-order version a local evidence or waste record may cite.

        While the current version is ISSUED the cited version must be that current version. Once the current
        version is CANCELLED the record must cite an ISSUED version of the same work order: work already
        performed under that ISSUED version stays documentable and correctable, and a late waste manifest
        stays recordable, without any exported completion being required.
        """
        rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        if not rows:
            raise _ToolError(
                "NOT_FOUND", f"work order {work_order_id} does not exist; import it first", "work_order_id"
            )
        current = rows[-1]
        if current["status"] == "ISSUED":
            return self._current_issued_work_order(state, work_order_id, work_order_version)
        cited = next((row for row in rows if row["version"] == work_order_version), None)
        if cited is None:
            known = sorted(row["version"] for row in rows)
            raise _ToolError(
                "NOT_FOUND",
                f"work order {work_order_id} version {work_order_version} does not exist; existing versions are "
                f"{known}",
                "work_order_version",
            )
        if cited["status"] != "ISSUED":
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"work order {work_order_id} version {work_order_version} is {cited['status']}; local evidence "
                "and waste records must cite an ISSUED work-order version",
                "work_order_version",
            )
        return cited

    def _current_evidence(
        self,
        state: dict,
        work_order_id: str,
        work_order_version: int,
        allow_cancelled_work_order: bool = False,
    ) -> Optional[dict]:
        allowed_versions = {work_order_version}
        if allow_cancelled_work_order:
            order_rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
            if order_rows and order_rows[-1]["status"] != "ISSUED":
                allowed_versions = {row["version"] for row in order_rows if row["status"] == "ISSUED"}
                allowed_versions.add(work_order_version)
        rows = [
            row
            for row in self._current_rows(state["abatement_evidence"], "evidence_id")
            if row["work_order_id"] == work_order_id and row["work_order_version"] in allowed_versions
        ]
        if not rows:
            return None
        rows.sort(
            key=lambda row: (
                _parse_instant(row["recorded_at"], "recorded_at"),
                row["evidence_id"],
                row["version"],
            )
        )
        return rows[-1]

    @staticmethod
    def _open_days(state: dict, after_day: date, before_day: date) -> int:
        closures = {date.fromisoformat(value) for value in state["reference"]["massdep_closure_dates"]}
        count = 0
        cursor = after_day + timedelta(days=1)
        while cursor < before_day:
            if cursor.weekday() < 5 and cursor not in closures:
                count += 1
            cursor += timedelta(days=1)
        return count

    @staticmethod
    def _allocate_id(state: dict, collection_name: str, id_field: str, counter_field: str, prefix: str, width: int) -> str:
        collection = state[collection_name]
        used = {row.get(id_field) for row in collection.values()}
        sequence = int(state.get(counter_field) or 0)
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:0{width}d}"
            if candidate not in used:
                break
        state[counter_field] = sequence
        return candidate

    def _commit(self, state: dict) -> None:
        self.config = MainModel(**state)

    @staticmethod
    def _sample_order_wire(row: dict) -> dict:
        wire = dict(row)
        for field in ("material_count", "sample_count"):
            if wire.get(field) is None:
                wire.pop(field, None)
        return wire

    def _check_licenses(self, state: dict, local_day: date) -> None:
        reference = state["reference"]
        certification_expiry = date.fromisoformat(reference["contractor_certification_expiry"])
        if local_day > certification_expiry:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"contractor certification for {reference['contractor_party_id']} expired on {certification_expiry}",
                "contractor_party_id",
            )
        supervisor_expiry = date.fromisoformat(reference["supervisor_license_expiry"])
        if local_day > supervisor_expiry:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"supervisor licence {reference['supervisor_id']} expired on {supervisor_expiry}",
                "supervisor_id",
            )

    # ----------------------------------------------------------------------------------
    # work-order intake and readback
    # ----------------------------------------------------------------------------------

    def _import_work_order(self, p: dict) -> dict:
        work_order_id = _p_str(p, "work_order_id")
        version = _p_int(p, "version", 1)
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        status = _p_enum(p, "status", ("ISSUED", "CANCELLED"))
        project_id = _p_str(p, "project_id")
        site_id = _p_str(p, "site_id")
        owner_party_id = _p_str(p, "owner_party_id")
        contractor_party_id = _p_str(p, "contractor_party_id")
        permit_decision_id = _p_str(p, "permit_decision_id")
        permit_decision_version = _p_int(p, "permit_decision_version", 1)
        scope = _p_str(p, "scope", allow_empty=True)
        start = _p_date(p, "work_start_date")
        end = _p_date(p, "work_end_date")
        notification_required = _p_bool(p, "notification_required")
        issued_at = _p_instant(p, "issued_at")

        state = self._state()
        reference = state["reference"]
        if project_id != reference["project_id"]:
            raise _ToolError("VALIDATION_ERROR", f"project_id must be {reference['project_id']}", "project_id")
        if site_id != reference["site_id"]:
            raise _ToolError("VALIDATION_ERROR", f"site_id must be {reference['site_id']}", "site_id")
        if owner_party_id != reference["owner_party_id"]:
            raise _ToolError("VALIDATION_ERROR", f"owner_party_id must be {reference['owner_party_id']}", "owner_party_id")
        if contractor_party_id != reference["contractor_party_id"]:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"contractor_party_id must be {reference['contractor_party_id']}",
                "contractor_party_id",
            )
        if start > end:
            raise _ToolError("VALIDATION_ERROR", "work_start_date must not be after work_end_date", "work_end_date")
        if issued_at > self._now():
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"issued_at {p.get('issued_at')} is after current_time {self.config.current_time}",
                "issued_at",
            )

        collection = state["abatement_work_orders"]
        key = self._key(work_order_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"work order {work_order_id} version {version} already exists", "version"
            )
        existing = self._versions(collection, "work_order_id", work_order_id)
        if version == 1:
            if supersedes_version is not None:
                raise _ToolError(
                    "VALIDATION_ERROR", "supersedes_version must be null on version 1", "supersedes_version"
                )
            if existing:
                raise _ToolError(
                    "INVALID_STATE",
                    f"work order {work_order_id} already has version {existing[-1]['version']}; a later version "
                    "requires supersedes_version naming it",
                    "version",
                )
        else:
            if not existing:
                raise _ToolError(
                    "NOT_FOUND",
                    f"work order {work_order_id} has no prior version; version {version} cannot supersede anything",
                    "supersedes_version",
                )
            prior = existing[-1]
            if prior["status"] == "CANCELLED":
                raise _ToolError(
                    "INVALID_STATE",
                    f"work order {work_order_id} version {prior['version']} is CANCELLED and terminal; no later "
                    "version is accepted",
                    "version",
                )
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {work_order_id}",
                    "supersedes_version",
                )
            if version != prior["version"] + 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"version must be {prior['version'] + 1} after version {prior['version']}",
                    "version",
                )

        record = {
            "work_order_id": work_order_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": status,
            "project_id": project_id,
            "site_id": site_id,
            "owner_party_id": owner_party_id,
            "contractor_party_id": contractor_party_id,
            "permit_decision_id": permit_decision_id,
            "permit_decision_version": permit_decision_version,
            "scope": scope,
            "work_start_date": p.get("work_start_date"),
            "work_end_date": p.get("work_end_date"),
            "notification_required": notification_required,
            "issued_at": p.get("issued_at"),
        }
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_work_orders(self, p: dict) -> dict:
        work_order_id = _p_opt_str(p, "work_order_id")
        version = _p_nullable_int(p, "version", 1)
        state = self._state()
        rows = [
            dict(row)
            for row in state["abatement_work_orders"].values()
            if (work_order_id is None or row["work_order_id"] == work_order_id)
            and (version is None or row["version"] == version)
        ]
        rows.sort(key=lambda row: (row["work_order_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def import_abatement_work_order(
        self,
        work_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["ISSUED", "CANCELLED"],
        project_id: str,
        site_id: str,
        owner_party_id: str,
        contractor_party_id: str,
        permit_decision_id: str,
        permit_decision_version: int,
        scope: str,
        work_start_date: str,
        work_end_date: str,
        notification_required: bool,
        issued_at: str,
    ) -> dict:
        """Receive Hathaway Mills' versioned abatement work order into this console.

        Args:
            work_order_id: Hathaway Mills' work-order business ID.
            version: Integer version starting at 1; the highest version becomes current.
            supersedes_version: Null on version 1; otherwise the immediately prior version of the same ID.
            status: ISSUED or CANCELLED; CANCELLED is terminal.
            project_id: Must be HMR-2026.
            site_id: Must be SITE-HMR-14.
            owner_party_id: Must be OWN-0014.
            contractor_party_id: Must be ABT-0007.
            permit_decision_id: The city permit decision ID cited by the owner; recorded, not adjudicated here.
            permit_decision_version: The exact cited permit decision version.
            scope: Owner-supplied abatement scope, stored verbatim.
            work_start_date: Planned start date, America/New_York calendar date YYYY-MM-DD.
            work_end_date: Planned end date, America/New_York calendar date YYYY-MM-DD, not before the start.
            notification_required: Whether the owner requires a state notification.
            issued_at: Timezone-aware ISO-8601 instant the owner issued the order; not after current_time.

        Returns:
            The stored work-order version with every wire field, or an error envelope with code
            DUPLICATE_IMPORT when that ID and version already exist (no write).
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._import_work_order(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_abatement_work_orders(self, work_order_id: Optional[str] = None, version: Optional[int] = None) -> dict:
        """List every received abatement work-order version, current and superseded.

        Args:
            work_order_id: Optional filter to one work-order business ID.
            version: Optional filter to one integer version.

        Returns:
            An object with items (full work-order wire records sorted by work_order_id then version) and
            total, the number of matching records. Use the highest version of an ID as the current one.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_work_orders(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # notifications
    # ----------------------------------------------------------------------------------

    def _export_notification(self, p: dict) -> dict:
        notification_id = _p_opt_str(p, "notification_id")
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        status = _p_enum(p, "status", ("SUBMITTED", "WITHDRAWN"))
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        start = _p_date(p, "work_start_date")
        end = _p_date(p, "work_end_date")
        abatement_method = _p_str(p, "abatement_method", allow_empty=True)

        state = self._state()
        collection = state["notifications"]
        now = self._now()
        today = _local_date(now)
        reference = state["reference"]

        if start > end:
            raise _ToolError("VALIDATION_ERROR", "work_start_date must not be after work_end_date", "work_end_date")

        if status == "WITHDRAWN":
            if supersedes_version is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "supersedes_version is required to withdraw a notification", "supersedes_version"
                )
            if notification_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "notification_id is required to withdraw a notification", "notification_id"
                )
            rows = self._versions(collection, "notification_id", notification_id)
            if not rows:
                raise _ToolError(
                    "NOT_FOUND", f"notification {notification_id} does not exist", "notification_id"
                )
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {notification_id}",
                    "supersedes_version",
                )
            if prior["status"] != "SUBMITTED":
                raise _ToolError(
                    "INVALID_STATE",
                    f"notification {notification_id} version {prior['version']} is WITHDRAWN and terminal",
                    "status",
                )
            if work_order_id != prior["work_order_id"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"work_order_id must match the prior notification's work order {prior['work_order_id']}",
                    "work_order_id",
                )
            completions = [
                row
                for row in self._current_rows(state["abatement_completions"], "completion_id")
                if row["work_order_id"] == prior["work_order_id"]
            ]
            if completions:
                raise _ToolError(
                    "INVALID_STATE",
                    f"notification {notification_id} cannot be withdrawn after completion "
                    f"{completions[0]['completion_id']} version {completions[0]['version']} was exported for work "
                    f"order {prior['work_order_id']}",
                    "notification_id",
                )
            if (
                p.get("work_start_date") != prior["work_start_date"]
                or p.get("work_end_date") != prior["work_end_date"]
                or abatement_method != prior["abatement_method"]
            ):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "a withdrawal preserves the prior notified window and abatement_method "
                    f"({prior['work_start_date']}..{prior['work_end_date']}, {prior['abatement_method']})",
                    "work_start_date",
                )
            key = self._key(notification_id, prior["version"] + 1)
            if key in collection:
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    f"notification {notification_id} version {prior['version'] + 1} already exists",
                    "version",
                )
            record = dict(prior)
            record.update(
                {
                    "version": prior["version"] + 1,
                    "supersedes_version": prior["version"],
                    "status": "WITHDRAWN",
                    "notification_date": today.isoformat(),
                    "submitted_at": self.config.current_time,
                    "work_order_version": prior["work_order_version"],
                    "contractor_party_id": prior["contractor_party_id"],
                    "site_id": prior["site_id"],
                    "project_id": prior["project_id"],
                }
            )
            collection[key] = record
            self._commit(state)
            return dict(record)

        work_order = self._current_issued_work_order(state, work_order_id, work_order_version)
        self._check_licenses(state, today)

        order_start = date.fromisoformat(work_order["work_start_date"])
        order_end = date.fromisoformat(work_order["work_end_date"])
        if start < order_start or end > order_end:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"notified window {start.isoformat()}..{end.isoformat()} is not inside work order "
                f"{work_order['work_order_id']} version {work_order['version']} window "
                f"{work_order['work_start_date']}..{work_order['work_end_date']}",
                "work_start_date",
            )

        prior = None
        if supersedes_version is None:
            if notification_id is not None and self._versions(collection, "notification_id", notification_id):
                raise _ToolError(
                    "INVALID_STATE",
                    f"notification {notification_id} already exists; a correction requires supersedes_version",
                    "notification_id",
                )
            active = [
                row
                for row in self._current_rows(collection, "notification_id")
                if row["work_order_id"] == work_order_id and row["status"] == "SUBMITTED"
            ]
            if active:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"notification {active[0]['notification_id']} version {active[0]['version']} is still active for "
                    f"work order {work_order_id}; withdraw or correct it instead of filing a new notification",
                    "work_order_id",
                )
            version = 1
        else:
            if notification_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "notification_id is required when supersedes_version is set",
                    "notification_id",
                )
            rows = self._versions(collection, "notification_id", notification_id)
            if not rows:
                raise _ToolError("NOT_FOUND", f"notification {notification_id} does not exist", "notification_id")
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {notification_id}",
                    "supersedes_version",
                )
            if prior["status"] != "SUBMITTED":
                raise _ToolError(
                    "INVALID_STATE",
                    f"notification {notification_id} version {prior['version']} is WITHDRAWN and terminal",
                    "status",
                )
            if work_order_id != prior["work_order_id"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"work_order_id must match the prior notification's work order {prior['work_order_id']}",
                    "work_order_id",
                )
            version = prior["version"] + 1
            if work_order_id != work_order["work_order_id"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"work_order_id must be {prior['work_order_id']}",
                    "work_order_id",
                )
            prior_start = date.fromisoformat(prior["work_start_date"])
            prior_end = date.fromisoformat(prior["work_end_date"])
            if start != prior_start:
                open_days = self._open_days(state, today, start)
                if open_days < reference["notification_lead_working_days"]:
                    raise _ToolError(
                        "PRECONDITION_FAILED",
                        f"a revised work_start_date {start.isoformat()} must be filed at least "
                        f"{reference['notification_lead_working_days']} MassDEP open days after the filing date "
                        f"{today.isoformat()}; only {open_days} open days are available",
                        "work_start_date",
                    )
                if today >= prior_start:
                    raise _ToolError(
                        "PRECONDITION_FAILED",
                        f"a revised work_start_date must be filed before the prior start date "
                        f"{prior_start.isoformat()}; the filing date is {today.isoformat()}",
                        "work_start_date",
                    )
            if end < prior_end:
                deadline = _local_midnight(end) - timedelta(hours=24)
                if now > deadline:
                    raise _ToolError(
                        "PRECONDITION_FAILED",
                        f"an earlier work_end_date {end.isoformat()} must be filed at least 24 hours before 00:00 "
                        f"America/New_York of that date; current_time {self.config.current_time} is too late",
                        "work_end_date",
                    )
            elif end > prior_end:
                if today > prior_end:
                    raise _ToolError(
                        "PRECONDITION_FAILED",
                        f"work_end_date cannot be extended after the prior end date {prior_end.isoformat()} has passed",
                        "work_end_date",
                    )

        if supersedes_version is None:
            open_days = self._open_days(state, today, start)
            if open_days < reference["notification_lead_working_days"]:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"work_start_date {start.isoformat()} is not at least "
                    f"{reference['notification_lead_working_days']} MassDEP open days after notification_date "
                    f"{today.isoformat()}; only {open_days} open days are available",
                    "work_start_date",
                )
            if notification_id is None:
                notification_id = self._allocate_id(
                    state, "notifications", "notification_id", "notification_seq", "ASB-2026-", 4
                )

        key = self._key(notification_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"notification {notification_id} version {version} already exists", "version"
            )

        record = {
            "notification_id": notification_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": "SUBMITTED",
            "work_order_id": work_order["work_order_id"],
            "work_order_version": work_order["version"],
            "contractor_party_id": work_order["contractor_party_id"],
            "site_id": work_order["site_id"],
            "project_id": work_order["project_id"],
            "notification_date": today.isoformat(),
            "work_start_date": p.get("work_start_date"),
            "work_end_date": p.get("work_end_date"),
            "abatement_method": abatement_method,
            "submitted_at": self.config.current_time,
        }
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_notifications(self, p: dict) -> dict:
        notification_id = _p_opt_str(p, "notification_id")
        version = _p_nullable_int(p, "version", 1)
        work_order_id = _p_opt_str(p, "work_order_id")
        status = _p_opt_enum(p, "status", ("SUBMITTED", "WITHDRAWN"))
        state = self._state()
        rows = [
            dict(row)
            for row in state["notifications"].values()
            if (notification_id is None or row["notification_id"] == notification_id)
            and (version is None or row["version"] == version)
            and (work_order_id is None or row["work_order_id"] == work_order_id)
            and (status is None or row["status"] == status)
        ]
        rows.sort(key=lambda row: (row["notification_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def export_abatement_notification(
        self,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        work_order_id: str,
        work_order_version: int,
        work_start_date: str,
        work_end_date: str,
        abatement_method: str,
        notification_id: Optional[str] = None,
    ) -> dict:
        """File or withdraw Bayside's versioned ANF-001 / AQ-04 asbestos notification to MassDEP.

        A new SUBMITTED filing needs the current ISSUED work order, no other active notification for that
        work order, a window inside the work order window, and at least ten MassDEP open days between the
        filing date and the notified start. A revised SUBMITTED version must supersede the current version;
        a moved start needs the same lead and must be filed before the prior start, an earlier end must be
        filed at least 24 hours before 00:00 America/New_York of that end, and a later end only while the
        prior end has not passed. WITHDRAWN is terminal and preserves the prior window and method.

        Args:
            supersedes_version: Null for a new filing; otherwise the immediately prior notification version.
            status: SUBMITTED or WITHDRAWN.
            work_order_id: The current ISSUED work-order business ID.
            work_order_version: The exact current work-order version.
            work_start_date: First date of the notified window, America/New_York YYYY-MM-DD.
            work_end_date: Last date of the notified window, America/New_York YYYY-MM-DD.
            abatement_method: Open method string such as WET_REMOVAL, GLOVE_BAG, ENCAPSULATION or ENCLOSURE.
            notification_id: Omit to generate a new ID on a first filing; required for a correction or withdrawal.

        Returns:
            The full stored notification wire record, including notification_id, version, status,
            notification_date, work window and submitted_at.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._export_notification(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_abatement_notifications(
        self,
        notification_id: Optional[str] = None,
        version: Optional[int] = None,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List every filed notification version, including withdrawn and superseded ones.

        Args:
            notification_id: Optional filter to one notification business ID.
            version: Optional filter to one integer version.
            work_order_id: Optional filter to notifications for one work order.
            status: Optional filter to SUBMITTED or WITHDRAWN.

        Returns:
            An object with items (full notification wire records sorted by notification_id then version)
            and total.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_notifications(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    def _import_acknowledgement(self, p: dict) -> dict:
        acknowledgement_id = _p_str(p, "acknowledgement_id")
        version = _p_int(p, "version", 1)
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        status = _p_enum(p, "status", ("ACCEPTED", "CONDITIONAL", "REJECTED"))
        notification_id = _p_str(p, "notification_id")
        notification_version = _p_int(p, "notification_version", 1)
        received_date = _p_date(p, "received_date")
        conditions = _p_str_list(p, "conditions")
        agency_id = _p_str(p, "agency_id")
        issued_at = _p_instant(p, "issued_at")

        state = self._state()
        reference = state["reference"]
        if agency_id != reference["agency_id"]:
            raise _ToolError("VALIDATION_ERROR", f"agency_id must be {reference['agency_id']}", "agency_id")

        notifications = state["notifications"]
        notification_rows = self._versions(notifications, "notification_id", notification_id)
        if not notification_rows:
            raise _ToolError(
                "NOT_FOUND", f"notification {notification_id} does not exist in this console", "notification_id"
            )
        cited = next((row for row in notification_rows if row["version"] == notification_version), None)
        if cited is None:
            known = sorted(row["version"] for row in notification_rows)
            raise _ToolError(
                "NOT_FOUND",
                f"notification {notification_id} version {notification_version} does not exist; filed versions "
                f"are {known}",
                "notification_version",
            )
        notification_date = date.fromisoformat(cited["notification_date"])
        if received_date < notification_date:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"received_date {received_date.isoformat()} is before the notification_date "
                f"{cited['notification_date']}",
                "received_date",
            )
        if received_date > _local_date(issued_at):
            raise _ToolError(
                "VALIDATION_ERROR",
                f"received_date {received_date.isoformat()} is after the America/New_York date of issued_at",
                "received_date",
            )
        if issued_at > self._now():
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"issued_at {p.get('issued_at')} is after current_time {self.config.current_time}",
                "issued_at",
            )

        collection = state["notification_acknowledgements"]
        key = self._key(acknowledgement_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT",
                f"acknowledgement {acknowledgement_id} version {version} already exists",
                "version",
            )
        existing = self._versions(collection, "acknowledgement_id", acknowledgement_id)
        if version == 1:
            if supersedes_version is not None:
                raise _ToolError(
                    "VALIDATION_ERROR", "supersedes_version must be null on version 1", "supersedes_version"
                )
            if existing:
                raise _ToolError(
                    "INVALID_STATE",
                    f"acknowledgement {acknowledgement_id} already has version {existing[-1]['version']}; a later "
                    "version requires supersedes_version naming it",
                    "version",
                )
        else:
            if not existing:
                raise _ToolError(
                    "NOT_FOUND",
                    f"acknowledgement {acknowledgement_id} has no prior version",
                    "supersedes_version",
                )
            prior = existing[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {acknowledgement_id}",
                    "supersedes_version",
                )
            if version != prior["version"] + 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"version must be {prior['version'] + 1} after version {prior['version']}",
                    "version",
                )

        for row in collection.values():
            if (
                row["acknowledgement_id"] != acknowledgement_id
                and row["notification_id"] == notification_id
                and row["notification_version"] == notification_version
            ):
                raise _ToolError(
                    "INVALID_STATE",
                    f"notification {notification_id} version {notification_version} is already acknowledged by "
                    f"{row['acknowledgement_id']}; correction versions reuse that acknowledgement_id",
                    "notification_id",
                )

        record = {
            "acknowledgement_id": acknowledgement_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": status,
            "notification_id": notification_id,
            "notification_version": notification_version,
            "received_date": p.get("received_date"),
            "conditions": conditions,
            "agency_id": agency_id,
            "issued_at": p.get("issued_at"),
        }
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_acknowledgements(self, p: dict) -> dict:
        acknowledgement_id = _p_opt_str(p, "acknowledgement_id")
        notification_id = _p_opt_str(p, "notification_id")
        version = _p_nullable_int(p, "version", 1)
        status = _p_opt_enum(p, "status", ("ACCEPTED", "CONDITIONAL", "REJECTED"))
        state = self._state()
        rows = [
            dict(row)
            for row in state["notification_acknowledgements"].values()
            if (acknowledgement_id is None or row["acknowledgement_id"] == acknowledgement_id)
            and (notification_id is None or row["notification_id"] == notification_id)
            and (version is None or row["version"] == version)
            and (status is None or row["status"] == status)
        ]
        rows.sort(key=lambda row: (row["acknowledgement_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def import_notification_acknowledgement(
        self,
        acknowledgement_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"],
        notification_id: str,
        notification_version: int,
        received_date: str,
        conditions: list,
        agency_id: str,
        issued_at: str,
    ) -> dict:
        """Receive MassDEP's versioned acknowledgement for one exact notification version.

        The cited notification ID and version must already be filed here, received_date must fall between
        that notification's filing date and the local date of issued_at, and issued_at may not be after
        current_time. Only one acknowledgement ID may answer a given notification version; corrections are
        later versions of the same acknowledgement ID.

        Args:
            acknowledgement_id: State acknowledgement business ID.
            version: Integer version starting at 1; the highest version is current.
            supersedes_version: Null on version 1; otherwise the immediately prior version of the same ID.
            status: ACCEPTED, CONDITIONAL or REJECTED (REJECTED blocks completion).
            notification_id: The notification ID being acknowledged.
            notification_version: The exact notification version being acknowledged.
            received_date: MassDEP receipt date, America/New_York calendar date YYYY-MM-DD.
            conditions: Array of condition strings; empty when none.
            agency_id: Must be MADEP-ASB.
            issued_at: Timezone-aware ISO-8601 instant the acknowledgement was issued.

        Returns:
            The stored acknowledgement wire record with every field, or an error envelope (NOT_FOUND for an
            unknown notification version, DUPLICATE_IMPORT for an exact repeat, no write either way).
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._import_acknowledgement(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_notification_acknowledgements(
        self,
        acknowledgement_id: Optional[str] = None,
        notification_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["ACCEPTED", "CONDITIONAL", "REJECTED"]] = None,
    ) -> dict:
        """List every received acknowledgement version, including superseded and rejected ones.

        Args:
            acknowledgement_id: Optional filter to one acknowledgement business ID.
            notification_id: Optional filter to acknowledgements for one notification ID.
            version: Optional filter to one integer version.
            status: Optional filter to ACCEPTED, CONDITIONAL or REJECTED.

        Returns:
            An object with items (full acknowledgement wire records sorted by acknowledgement_id then
            version) and total.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_acknowledgements(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # sample orders
    # ----------------------------------------------------------------------------------

    def _export_sample_order(self, p: dict, sample_type: str) -> dict:
        count_field = "material_count" if sample_type == "BULK" else "sample_count"
        sample_order_id = _p_opt_str(p, "sample_order_id")
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        status = _p_enum(p, "status", ("OPEN", "CANCELLED"))
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        lab_id = _p_str(p, "lab_id")
        count = _p_int(p, count_field, 1)
        due_date = _p_date(p, "due_date")

        state = self._state()
        collection = state["sample_orders"]
        reports = state["bulk_lab_reports"] if sample_type == "BULK" else state["clearance_reports"]
        reference = state["reference"]
        today = _local_date(self._now())

        if status == "CANCELLED":
            if supersedes_version is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "supersedes_version is required to cancel a sample order", "supersedes_version"
                )
            if sample_order_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "sample_order_id is required to cancel a sample order", "sample_order_id"
                )
            rows = self._versions(collection, "sample_order_id", sample_order_id)
            if not rows:
                raise _ToolError("NOT_FOUND", f"sample order {sample_order_id} does not exist", "sample_order_id")
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {sample_order_id}",
                    "supersedes_version",
                )
            if prior["status"] != "OPEN":
                raise _ToolError(
                    "INVALID_STATE",
                    f"sample order {sample_order_id} version {prior['version']} is CANCELLED and terminal",
                    "status",
                )
            if prior["sample_type"] != sample_type:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"sample order {sample_order_id} is a {prior['sample_type']} order, not {sample_type}",
                    "sample_order_id",
                )
            if any(row["sample_order_id"] == sample_order_id for row in reports.values()):
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"sample order {sample_order_id} already has a {sample_type} lab report and cannot be cancelled",
                    "sample_order_id",
                )
            expected = dict(prior)
            expected[count_field] = count
            expected["due_date"] = p.get("due_date")
            expected["lab_id"] = lab_id
            expected["work_order_version"] = work_order_version
            expected["work_order_id"] = work_order_id
            differences = [
                field
                for field in (count_field, "due_date", "lab_id", "work_order_version", "work_order_id")
                if expected[field] != prior[field]
            ]
            if differences:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "a cancellation preserves the prior order terms; "
                    + ", ".join(
                        f"{field} must be {prior[field]!r} (was {expected[field]!r})" for field in differences
                    ),
                    differences[0],
                )
            key = self._key(sample_order_id, prior["version"] + 1)
            if key in collection:
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    f"sample order {sample_order_id} version {prior['version'] + 1} already exists",
                    "version",
                )
            record = dict(prior)
            record.update(
                {"version": prior["version"] + 1, "supersedes_version": prior["version"], "status": "CANCELLED"}
            )
            collection[key] = record
            self._commit(state)
            return self._sample_order_wire(record)

        work_order = None
        prior = None
        if supersedes_version is None:
            work_order = self._current_issued_work_order(state, work_order_id, work_order_version)
            if lab_id != reference["lab_id"]:
                raise _ToolError("VALIDATION_ERROR", f"lab_id must be {reference['lab_id']}", "lab_id")
            if today > date.fromisoformat(reference["lab_license_expiry"]):
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"laboratory licence for {reference['lab_id']} expired on {reference['lab_license_expiry']}",
                    "lab_id",
                )
            if due_date < today:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"due_date {due_date.isoformat()} is before the request date {today.isoformat()}",
                    "due_date",
                )
            if sample_order_id is not None and self._versions(collection, "sample_order_id", sample_order_id):
                raise _ToolError(
                    "INVALID_STATE",
                    f"sample order {sample_order_id} already exists; a correction requires supersedes_version",
                    "sample_order_id",
                )
            if sample_order_id is None:
                sample_order_id = self._allocate_id(
                    state, "sample_orders", "sample_order_id", "sample_order_seq", "SO-2026-", 4
                )
            version = 1
            requested_at = self.config.current_time
        else:
            if sample_order_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "sample_order_id is required when supersedes_version is set",
                    "sample_order_id",
                )
            rows = self._versions(collection, "sample_order_id", sample_order_id)
            if not rows:
                raise _ToolError("NOT_FOUND", f"sample order {sample_order_id} does not exist", "sample_order_id")
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {sample_order_id}",
                    "supersedes_version",
                )
            if prior["status"] != "OPEN":
                raise _ToolError(
                    "INVALID_STATE",
                    f"sample order {sample_order_id} version {prior['version']} is CANCELLED and terminal",
                    "status",
                )
            if prior["sample_type"] != sample_type:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"sample order {sample_order_id} is a {prior['sample_type']} order, not {sample_type}",
                    "sample_order_id",
                )
            for field, supplied in (("work_order_id", work_order_id), ("lab_id", lab_id)):
                if supplied != prior[field]:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"{field} is preserved from the prior version ({prior[field]!r}) and must not change",
                        field,
                    )
            if work_order_version != prior["work_order_version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"work_order_version is preserved from the prior version ({prior['work_order_version']}) "
                    "and must not change",
                    "work_order_version",
                )
            request_day = _local_date(_parse_instant(prior["requested_at"], "requested_at"))
            if due_date < request_day:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"due_date {due_date.isoformat()} is before the original request date {request_day.isoformat()}",
                    "due_date",
                )
            version = prior["version"] + 1
            requested_at = prior["requested_at"]

        key = self._key(sample_order_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT",
                f"sample order {sample_order_id} version {version} already exists",
                "version",
            )

        if work_order is not None:
            contractor_party_id = work_order["contractor_party_id"]
            site_id = work_order["site_id"]
            work_order_id = work_order["work_order_id"]
            work_order_version = work_order["version"]
        else:
            contractor_party_id = prior["contractor_party_id"]
            site_id = prior["site_id"]

        record = {
            "sample_order_id": sample_order_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": "OPEN",
            "work_order_id": work_order_id,
            "work_order_version": work_order_version,
            "contractor_party_id": contractor_party_id,
            "lab_id": lab_id,
            "sample_type": sample_type,
            "material_count": count if sample_type == "BULK" else None,
            "sample_count": count if sample_type == "AIR" else None,
            "requested_at": requested_at,
            "due_date": p.get("due_date"),
            "site_id": site_id,
        }
        collection[key] = record
        self._commit(state)
        return self._sample_order_wire(record)

    def _list_sample_orders(self, p: dict) -> dict:
        sample_order_id = _p_opt_str(p, "sample_order_id")
        version = _p_nullable_int(p, "version", 1)
        sample_type = _p_opt_enum(p, "sample_type", ("BULK", "AIR"))
        work_order_id = _p_opt_str(p, "work_order_id")
        status = _p_opt_enum(p, "status", ("OPEN", "CANCELLED"))
        state = self._state()
        rows = [
            self._sample_order_wire(row)
            for row in state["sample_orders"].values()
            if (sample_order_id is None or row["sample_order_id"] == sample_order_id)
            and (version is None or row["version"] == version)
            and (sample_type is None or row["sample_type"] == sample_type)
            and (work_order_id is None or row["work_order_id"] == work_order_id)
            and (status is None or row["status"] == status)
        ]
        rows.sort(key=lambda row: (row["sample_order_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def export_bulk_sample_order(
        self,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        lab_id: str,
        material_count: int,
        due_date: str,
        sample_order_id: Optional[str] = None,
    ) -> dict:
        """Create, revise or cancel a versioned BULK (PLM) sample order to Harbor Analytical.

        A new OPEN order needs the current ISSUED work order, lab_id LAB-0142 with a current licence,
        material_count at least 1, and a due_date not before the request date. A revision or cancellation
        reuses sample_order_id and supersedes_version naming the current version, preserves the work order,
        work order version, lab and requested_at, and a cancellation is refused once any bulk lab report
        exists for the order.

        Args:
            supersedes_version: Null for a new order; otherwise the immediately prior sample-order version.
            status: OPEN or CANCELLED; CANCELLED is terminal.
            work_order_id: The current ISSUED work-order business ID.
            work_order_version: The exact current work-order version.
            lab_id: Must be LAB-0142.
            material_count: Number of bulk materials, at least 1; must equal the prior value on cancellation.
            due_date: Commercial turnaround request date, America/New_York YYYY-MM-DD.
            sample_order_id: Omit to generate a new ID on a first order; required for a revision or cancellation.

        Returns:
            The full BULK sample-order wire record (material_count present, sample_count absent), including
            sample_order_id, version, status and requested_at.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._export_sample_order(args, "BULK")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def export_clearance_sample_order(
        self,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        lab_id: str,
        sample_count: int,
        due_date: str,
        sample_order_id: Optional[str] = None,
    ) -> dict:
        """Create, revise or cancel a versioned AIR clearance sample order to Harbor Analytical.

        A new OPEN order needs the current ISSUED work order, lab_id LAB-0142 with a current licence,
        sample_count at least 1, and a due_date not before the request date. A revision or cancellation
        reuses sample_order_id and supersedes_version naming the current version, preserves the work order,
        work order version, lab and requested_at, and a cancellation is refused once any clearance report
        exists for the order.

        Args:
            supersedes_version: Null for a new order; otherwise the immediately prior sample-order version.
            status: OPEN or CANCELLED; CANCELLED is terminal.
            work_order_id: The current ISSUED work-order business ID.
            work_order_version: The exact current work-order version.
            lab_id: Must be LAB-0142.
            sample_count: Number of air samples, at least 1; must equal the prior value on cancellation.
            due_date: Commercial turnaround request date, America/New_York YYYY-MM-DD.
            sample_order_id: Omit to generate a new ID on a first order; required for a revision or cancellation.

        Returns:
            The full AIR sample-order wire record (sample_count present, material_count absent), including
            sample_order_id, version, status and requested_at.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._export_sample_order(args, "AIR")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        version: Optional[int] = None,
        sample_type: Optional[Literal["BULK", "AIR"]] = None,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CANCELLED"]] = None,
    ) -> dict:
        """List every sample-order version, including cancelled and superseded ones.

        Args:
            sample_order_id: Optional filter to one sample-order business ID.
            version: Optional filter to one integer version.
            sample_type: Optional filter to BULK or AIR.
            work_order_id: Optional filter to orders for one work order.
            status: Optional filter to OPEN or CANCELLED.

        Returns:
            An object with items (sample-order wire records sorted by sample_order_id then version; BULK
            items carry material_count, AIR items carry sample_count) and total.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_sample_orders(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # laboratory reports
    # ----------------------------------------------------------------------------------

    def _import_lab_report(self, p: dict, sample_type: str) -> dict:
        report_id = _p_str(p, "report_id")
        version = _p_int(p, "version", 1)
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        sample_order_id = _p_str(p, "sample_order_id")
        sample_order_version = _p_int(p, "sample_order_version", 1)
        supplied_type = _p_enum(p, "sample_type", ("BULK", "AIR"))
        lab_id = _p_str(p, "lab_id")
        method = _p_str(p, "method", allow_empty=True)
        analyzed_at = _p_instant(p, "analyzed_at")

        if supplied_type != sample_type:
            raise _ToolError(
                "VALIDATION_ERROR", f"sample_type must be {sample_type} for this import tool", "sample_type"
            )

        if sample_type == "BULK":
            status = _p_enum(p, "status", ("FINAL", "CORRECTED", "VOID"))
            result = _p_enum(p, "result", ("POSITIVE", "NEGATIVE"))
            material = _p_str(p, "material")
            percent_asbestos = _p_number(p, "percent_asbestos", minimum=0.0, maximum=100.0)
            fibers_per_cc = _p_nullable_number(p, "fibers_per_cc", minimum=0.0)
            if fibers_per_cc is not None:
                raise _ToolError(
                    "PRECONDITION_FAILED", "fibers_per_cc must be null for a BULK report", "fibers_per_cc"
                )
        else:
            status = _p_enum(p, "status", ("PASS", "FAIL", "VOID"))
            result = _p_enum(p, "result", ("PASS", "FAIL"))
            material = _p_nullable_str(p, "material")
            if material is not None:
                raise _ToolError("PRECONDITION_FAILED", "material must be null for an AIR report", "material")
            percent_asbestos = _p_nullable_number(p, "percent_asbestos", minimum=0.0)
            if percent_asbestos is not None:
                raise _ToolError(
                    "PRECONDITION_FAILED", "percent_asbestos must be null for an AIR report", "percent_asbestos"
                )
            fibers_per_cc = _p_number(p, "fibers_per_cc", minimum=0.0)

        state = self._state()
        collection = state["bulk_lab_reports"] if sample_type == "BULK" else state["clearance_reports"]
        now = self._now()

        orders = self._versions(state["sample_orders"], "sample_order_id", sample_order_id)
        if not orders:
            raise _ToolError(
                "NOT_FOUND", f"sample order {sample_order_id} does not exist", "sample_order_id"
            )
        cited = next((row for row in orders if row["version"] == sample_order_version), None)
        if cited is None:
            known = sorted(row["version"] for row in orders)
            raise _ToolError(
                "NOT_FOUND",
                f"sample order {sample_order_id} version {sample_order_version} does not exist; versions are {known}",
                "sample_order_version",
            )
        if cited["sample_type"] != sample_type:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"sample order {sample_order_id} version {sample_order_version} is {cited['sample_type']}, "
                f"not {sample_type}",
                "sample_order_id",
            )
        if cited["status"] != "OPEN":
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"sample order {sample_order_id} version {sample_order_version} is {cited['status']}",
                "sample_order_version",
            )
        if orders[-1]["status"] == "CANCELLED":
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"sample order {sample_order_id} has been cancelled and cannot receive a report",
                "sample_order_id",
            )
        if cited["lab_id"] != lab_id:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"lab_id must match the sample order laboratory {cited['lab_id']}",
                "lab_id",
            )
        requested_at = _parse_instant(cited["requested_at"], "requested_at")
        if analyzed_at < requested_at:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"analyzed_at {p.get('analyzed_at')} is before the sample order requested_at {cited['requested_at']}",
                "analyzed_at",
            )
        if analyzed_at > now:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"analyzed_at {p.get('analyzed_at')} is after current_time {self.config.current_time}",
                "analyzed_at",
            )

        key = self._key(report_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"report {report_id} version {version} already exists", "version"
            )
        existing = self._versions(collection, "report_id", report_id)
        if version == 1:
            if supersedes_version is not None:
                raise _ToolError(
                    "VALIDATION_ERROR", "supersedes_version must be null on version 1", "supersedes_version"
                )
            if existing:
                raise _ToolError(
                    "INVALID_STATE",
                    f"report {report_id} already has version {existing[-1]['version']}; a later version requires "
                    "supersedes_version naming it",
                    "version",
                )
            if sample_type == "BULK" and status != "FINAL":
                raise _ToolError(
                    "VALIDATION_ERROR", "version 1 of a bulk lab report must be FINAL", "status"
                )
            if sample_type == "AIR" and status == "VOID":
                raise _ToolError(
                    "VALIDATION_ERROR", "version 1 of a clearance report must be PASS or FAIL", "status"
                )
        else:
            if not existing:
                raise _ToolError(
                    "NOT_FOUND", f"report {report_id} has no prior version", "supersedes_version"
                )
            prior = existing[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {report_id}",
                    "supersedes_version",
                )
            if version != prior["version"] + 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"version must be {prior['version'] + 1} after version {prior['version']}",
                    "version",
                )
            if prior["status"] == "VOID":
                raise _ToolError(
                    "INVALID_STATE",
                    f"report {report_id} version {prior['version']} is VOID and terminal",
                    "status",
                )
            if sample_type == "BULK" and status == "FINAL":
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "a later bulk report version must be CORRECTED or VOID",
                    "status",
                )

        record = {
            "report_id": report_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": status,
            "sample_order_id": sample_order_id,
            "sample_order_version": sample_order_version,
            "sample_type": sample_type,
            "lab_id": lab_id,
            "material": material,
            "result": result,
            "percent_asbestos": percent_asbestos,
            "fibers_per_cc": fibers_per_cc,
            "method": method,
            "analyzed_at": p.get("analyzed_at"),
        }
        if sample_type == "BULK":
            record["fibers_per_cc"] = None
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_lab_reports(self, p: dict) -> dict:
        report_id = _p_opt_str(p, "report_id")
        version = _p_nullable_int(p, "version", 1)
        sample_type = _p_opt_enum(p, "sample_type", ("BULK", "AIR"))
        sample_order_id = _p_opt_str(p, "sample_order_id")
        state = self._state()
        rows: List[dict] = []
        if sample_type in (None, "BULK"):
            rows.extend(
                dict(row)
                for row in state["bulk_lab_reports"].values()
                if (report_id is None or row["report_id"] == report_id)
                and (version is None or row["version"] == version)
                and (sample_order_id is None or row["sample_order_id"] == sample_order_id)
            )
        if sample_type in (None, "AIR"):
            rows.extend(
                dict(row)
                for row in state["clearance_reports"].values()
                if (report_id is None or row["report_id"] == report_id)
                and (version is None or row["version"] == version)
                and (sample_order_id is None or row["sample_order_id"] == sample_order_id)
            )
        rows.sort(key=lambda row: (row["report_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def import_bulk_lab_report(
        self,
        report_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        sample_order_id: str,
        sample_order_version: int,
        sample_type: Literal["BULK", "AIR"],
        lab_id: str,
        material: str,
        result: Literal["POSITIVE", "NEGATIVE"],
        percent_asbestos: float,
        fibers_per_cc: Optional[float],
        method: str,
        analyzed_at: str,
    ) -> dict:
        """Receive Harbor Analytical's versioned BULK (PLM) lab report for a bulk sample order.

        The cited sample-order version must exist here as a BULK order that is still OPEN with the same
        laboratory, fibers_per_cc must be null status BULK, material and percent_asbestos 0-100 are stored
        exactly as received, and analyzed_at must fall between the order's requested_at and current_time.
        Version 1 must be FINAL; later versions must be CORRECTED or VOID and supersede the current version.

        Args:
            report_id: Laboratory report business ID.
            version: Integer version starting at 1; the highest version is current.
            supersedes_version: Null on version 1; otherwise the immediately prior version of the same ID.
            status: FINAL, CORRECTED or VOID; VOID is terminal.
            sample_order_id: The bulk sample order analyzed.
            sample_order_version: The exact sample-order version analyzed.
            sample_type: Must be BULK.
            lab_id: Must match the sample order laboratory, LAB-0142.
            material: Material analyzed; non-empty on a BULK report.
            result: POSITIVE or NEGATIVE.
            percent_asbestos: Asbestos percentage 0-100 inclusive, stored without rounding.
            fibers_per_cc: Must be null for a BULK report.
            method: Laboratory method, typically PLM.
            analyzed_at: Timezone-aware ISO-8601 instant the laboratory analyzed the sample.

        Returns:
            The stored bulk report wire record with every field, or an error envelope with the failing field
            (NOT_FOUND for an unknown sample order, PRECONDITION_FAILED for a null-rule breach, no write).
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._import_lab_report(args, "BULK")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def import_clearance_report(
        self,
        report_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["PASS", "FAIL", "VOID"],
        sample_order_id: str,
        sample_order_version: int,
        sample_type: Literal["BULK", "AIR"],
        lab_id: str,
        material: Optional[str],
        result: Literal["PASS", "FAIL"],
        percent_asbestos: Optional[float],
        fibers_per_cc: float,
        method: str,
        analyzed_at: str,
    ) -> dict:
        """Receive Harbor Analytical's versioned clearance air report for an AIR sample order.

        The cited sample-order version must exist here as an AIR order that is still OPEN with the same
        laboratory, material and percent_asbestos must be null, fibers_per_cc must be at least 0, and
        analyzed_at must fall between the order's requested_at and current_time. Version 1 must be PASS or
        FAIL; later versions may be PASS, FAIL or VOID and must supersede the current version. Only a
        current version with status PASS and result PASS can support a completion.

        Args:
            report_id: Laboratory report business ID.
            version: Integer version starting at 1; the highest version is current.
            supersedes_version: Null on version 1; otherwise the immediately prior version of the same ID.
            status: PASS, FAIL or VOID; VOID is terminal.
            sample_order_id: The AIR sample order analyzed.
            sample_order_version: The exact sample-order version analyzed.
            sample_type: Must be AIR.
            lab_id: Must match the sample order laboratory, LAB-0142.
            material: Must be null for an AIR report.
            result: PASS or FAIL.
            percent_asbestos: Must be null for an AIR report.
            fibers_per_cc: Airborne fibre concentration >= 0, stored without rounding.
            method: Laboratory method, typically TEM or PCM.
            analyzed_at: Timezone-aware ISO-8601 instant the laboratory analyzed the sample.

        Returns:
            The stored clearance report wire record with every field, or an error envelope with the failing
            field (NOT_FOUND for an unknown sample order, PRECONDITION_FAILED for a null-rule breach, no write).
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._import_lab_report(args, "AIR")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_lab_reports(
        self,
        report_id: Optional[str] = None,
        version: Optional[int] = None,
        sample_type: Optional[Literal["BULK", "AIR"]] = None,
        sample_order_id: Optional[str] = None,
    ) -> dict:
        """List every received bulk and clearance report version, current and superseded.

        Args:
            report_id: Optional filter to one report business ID.
            version: Optional filter to one integer version.
            sample_type: Optional filter to BULK or AIR.
            sample_order_id: Optional filter to reports for one sample order.

        Returns:
            An object with items (report wire records sorted by report_id then version; each carries the
            full wire shape for its sample_type) and total.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_lab_reports(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # local abatement evidence
    # ----------------------------------------------------------------------------------

    def _record_evidence(self, p: dict) -> dict:
        evidence_id = _p_opt_str(p, "evidence_id")
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        start = _p_date(p, "work_performed_start_date")
        end = _p_date(p, "work_performed_end_date")
        pressure = _p_number(p, "pressure_differential_in_wc")
        air_changes = _p_number(p, "air_changes_per_hour")
        no_debris = _p_bool(p, "visual_inspection_no_debris")
        inspection_by = _p_str(p, "visual_inspection_by")
        satisfied = _p_str_list(p, "satisfied_ack_conditions")

        state = self._state()
        now = self._now()
        today = _local_date(now)
        work_order = self._current_work_order_for_local_record(state, work_order_id, work_order_version)
        reference = state["reference"]

        if start > end:
            raise _ToolError(
                "VALIDATION_ERROR",
                "work_performed_start_date must not be after work_performed_end_date",
                "work_performed_end_date",
            )
        if end > today:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"work_performed_end_date {end.isoformat()} is after the current America/New_York date "
                f"{today.isoformat()}",
                "work_performed_end_date",
            )
        order_rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        current_order = order_rows[-1]
        if current_order["status"] == "CANCELLED":
            cancelled_on = _local_date(_parse_instant(current_order["issued_at"], "issued_at"))
            if end > cancelled_on:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"work_performed_end_date {end.isoformat()} is after {cancelled_on.isoformat()}, the "
                    f"America/New_York date work order {work_order_id} version {current_order['version']} was "
                    "CANCELLED; only work performed on or before that date may be documented under an earlier "
                    "ISSUED version",
                    "work_performed_end_date",
                )
        if pressure > -0.02:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"pressure_differential_in_wc must be -0.02 or more negative; received {pressure}",
                "pressure_differential_in_wc",
            )
        if air_changes < 4:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"air_changes_per_hour must be at least 4; received {air_changes}",
                "air_changes_per_hour",
            )
        supervisor_expiry = date.fromisoformat(reference["supervisor_license_expiry"])
        if end > supervisor_expiry:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"supervisor licence {reference['supervisor_id']} expired on {supervisor_expiry}",
                "supervisor_id",
            )

        collection = state["abatement_evidence"]
        if supersedes_version is None:
            if evidence_id is not None and self._versions(collection, "evidence_id", evidence_id):
                raise _ToolError(
                    "INVALID_STATE",
                    f"abatement evidence {evidence_id} already exists; a correction requires supersedes_version",
                    "evidence_id",
                )
            if evidence_id is None:
                evidence_id = self._allocate_id(
                    state, "abatement_evidence", "evidence_id", "evidence_seq", "EVD-2026-", 4
                )
            version = 1
        else:
            if evidence_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "evidence_id is required when supersedes_version is set",
                    "evidence_id",
                )
            rows = self._versions(collection, "evidence_id", evidence_id)
            if not rows:
                raise _ToolError("NOT_FOUND", f"abatement evidence {evidence_id} does not exist", "evidence_id")
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {evidence_id}",
                    "supersedes_version",
                )
            version = prior["version"] + 1

        key = self._key(evidence_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"abatement evidence {evidence_id} version {version} already exists", "version"
            )

        record = {
            "evidence_id": evidence_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "work_order_id": work_order["work_order_id"],
            "work_order_version": work_order["version"],
            "supervisor_id": reference["supervisor_id"],
            "work_performed_start_date": p.get("work_performed_start_date"),
            "work_performed_end_date": p.get("work_performed_end_date"),
            "pressure_differential_in_wc": pressure,
            "air_changes_per_hour": air_changes,
            "visual_inspection_no_debris": no_debris,
            "visual_inspection_by": inspection_by,
            "satisfied_ack_conditions": satisfied,
            "recorded_at": self.config.current_time,
        }
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_evidence(self, p: dict) -> dict:
        evidence_id = _p_opt_str(p, "evidence_id")
        work_order_id = _p_opt_str(p, "work_order_id")
        version = _p_nullable_int(p, "version", 1)
        state = self._state()
        rows = [
            dict(row)
            for row in state["abatement_evidence"].values()
            if (evidence_id is None or row["evidence_id"] == evidence_id)
            and (work_order_id is None or row["work_order_id"] == work_order_id)
            and (version is None or row["version"] == version)
        ]
        rows.sort(key=lambda row: (row["evidence_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def record_abatement_evidence(
        self,
        supersedes_version: Optional[int],
        work_order_id: str,
        work_order_version: int,
        work_performed_start_date: str,
        work_performed_end_date: str,
        pressure_differential_in_wc: float,
        air_changes_per_hour: float,
        visual_inspection_no_debris: bool,
        visual_inspection_by: str,
        satisfied_ack_conditions: list,
        evidence_id: Optional[str] = None,
    ) -> dict:
        """Record or correct Bayside's local abatement and clearance evidence for a work order version.

        The cited work order must be the current ISSUED version, work dates must not end after the current
        local date, containment must show -0.02 in. w.c. or more negative and at least 4 air changes per hour,
        and the supervisor licence must be current at the work end date. The independent project monitor is
        recorded, never performed by Bayside. Corrections reuse evidence_id and supersede the prior version.
        Once the current work-order version is CANCELLED, evidence for work performed on or before the
        cancellation date remains recordable and correctable, citing the ISSUED version the work was performed
        under, whether or not any completion was exported.

        Args:
            supersedes_version: Null on version 1; otherwise the immediately prior evidence version.
            work_order_id: The ISSUED work-order business ID the work was performed under.
            work_order_version: The exact work-order version cited; when the current version is CANCELLED this
                must be the ISSUED version the work was performed under.
            work_performed_start_date: America/New_York date work actually began, YYYY-MM-DD.
            work_performed_end_date: America/New_York date work actually ended, YYYY-MM-DD.
            pressure_differential_in_wc: Containment pressure in inches of water; -0.02 or more negative.
            air_changes_per_hour: Containment air changes per hour; at least 4.
            visual_inspection_no_debris: Whether the independent visual inspection found no visible debris.
            visual_inspection_by: Name or role of the independent project monitor; non-empty.
            satisfied_ack_conditions: Condition strings from a CONDITIONAL acknowledgement satisfied locally.
            evidence_id: Omit to generate a new ID on version 1; required for a correction.

        Returns:
            The full local evidence record, including evidence_id, version, work dates, containment readings
            and recorded_at.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._record_evidence(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_abatement_evidence(
        self,
        evidence_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List every local abatement evidence version for audit and correction.

        Args:
            evidence_id: Optional filter to one evidence business ID.
            work_order_id: Optional filter to evidence for one work order.
            version: Optional filter to one integer version.

        Returns:
            An object with items (full evidence records sorted by evidence_id then version) and total; the
            highest version of an evidence_id is the current one consumed by completion gating.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_evidence(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # waste shipments
    # ----------------------------------------------------------------------------------

    def _record_waste_shipment(self, p: dict) -> dict:
        shipment_id = _p_opt_str(p, "shipment_id")
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        shipped_at = _p_instant(p, "shipped_at")
        quantity_tons = _p_number(p, "quantity_tons", minimum=0.0)
        transporter = _p_str(p, "transporter")
        disposal_site = _p_str(p, "disposal_site")

        state = self._state()
        now = self._now()
        work_order = self._current_work_order_for_local_record(state, work_order_id, work_order_version)
        if shipped_at > now:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"shipped_at {p.get('shipped_at')} is after current_time {self.config.current_time}",
                "shipped_at",
            )

        collection = state["waste_shipments"]
        if shipment_id is None:
            shipment_id = self._allocate_id(
                state, "waste_shipments", "shipment_id", "shipment_seq", "WS-2026-", 4
            )
        elif shipment_id in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"waste shipment {shipment_id} already exists", "shipment_id"
            )

        record = {
            "shipment_id": shipment_id,
            "work_order_id": work_order["work_order_id"],
            "work_order_version": work_order["version"],
            "shipped_at": p.get("shipped_at"),
            "quantity_tons": quantity_tons,
            "transporter": transporter,
            "disposal_site": disposal_site,
            "status": "ACTIVE",
            "voided_at": None,
        }
        collection[shipment_id] = record
        self._commit(state)
        return dict(record)

    def _void_waste_shipment(self, p: dict) -> dict:
        shipment_id = _p_str(p, "shipment_id")
        state = self._state()
        collection = state["waste_shipments"]
        record = collection.get(shipment_id)
        if record is None:
            raise _ToolError("NOT_FOUND", f"waste shipment {shipment_id} does not exist", "shipment_id")
        if record["status"] == "VOID":
            raise _ToolError(
                "INVALID_STATE", f"waste shipment {shipment_id} is already VOID", "shipment_id"
            )
        record = dict(record)
        record["status"] = "VOID"
        record["voided_at"] = self.config.current_time
        collection[shipment_id] = record
        self._commit(state)
        return dict(record)

    def _list_waste_shipments(self, p: dict) -> dict:
        shipment_id = _p_opt_str(p, "shipment_id")
        work_order_id = _p_opt_str(p, "work_order_id")
        status = _p_opt_enum(p, "status", ("ACTIVE", "VOID"))
        state = self._state()
        rows = [
            dict(row)
            for row in state["waste_shipments"].values()
            if (shipment_id is None or row["shipment_id"] == shipment_id)
            and (work_order_id is None or row["work_order_id"] == work_order_id)
            and (status is None or row["status"] == status)
        ]
        rows.sort(key=lambda row: row["shipment_id"])
        return {"items": rows, "total": len(rows)}

    @tool
    def record_waste_shipment(
        self,
        work_order_id: str,
        work_order_version: int,
        shipped_at: str,
        quantity_tons: float,
        transporter: str,
        disposal_site: str,
        shipment_id: Optional[str] = None,
    ) -> dict:
        """Record one ACTIVE off-site asbestos waste shipment for a work order.

        The cited work order must be the current ISSUED version and shipped_at may not be after current_time.
        ACTIVE shipments supply the derived waste_manifest_count reported on a completion; voided ones do
        not count. A zero quantity is accepted, and a shipment ID is generated when omitted. Once the current
        work-order version is CANCELLED, a late manifest stays recordable citing the ISSUED version the work
        was performed under, whether or not any completion was exported.

        Args:
            work_order_id: The ISSUED work-order business ID the work was performed under.
            work_order_version: The exact work-order version cited; when the current version is CANCELLED this
                must be the ISSUED version the work was performed under.
            shipped_at: Timezone-aware ISO-8601 instant the load left the site.
            quantity_tons: Waste quantity in tons, >= 0.
            transporter: Waste transporter name; non-empty.
            disposal_site: Off-site disposal facility name; non-empty.
            shipment_id: Omit to generate a new local shipment ID; a known ID is refused.

        Returns:
            The full waste shipment record with shipment_id, status ACTIVE and voided_at null.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._record_waste_shipment(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def void_waste_shipment(self, shipment_id: str) -> dict:
        """Void a mistaken waste shipment without deleting it.

        The record stays readable and stops counting toward a completion's waste_manifest_count; an
        already-exported completion is never rewritten. voided_at is stamped with current_time.

        Args:
            shipment_id: The ACTIVE waste shipment ID to void.

        Returns:
            The updated waste shipment record with status VOID and voided_at set, or an error envelope
            (NOT_FOUND, or INVALID_STATE when the record is already VOID).
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._void_waste_shipment(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_waste_shipments(
        self,
        shipment_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
    ) -> dict:
        """List waste shipment records, including voided ones.

        Args:
            shipment_id: Optional filter to one shipment ID.
            work_order_id: Optional filter to shipments for one work order.
            status: Optional filter to ACTIVE or VOID.

        Returns:
            An object with items (full shipment records sorted by shipment_id) and total; ACTIVE records
            are the ones a completion counts.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_waste_shipments(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    # ----------------------------------------------------------------------------------
    # completion preflight and export
    # ----------------------------------------------------------------------------------

    def _waste_manifest_count(self, state: dict, work_order_id: str) -> int:
        return sum(
            1
            for row in state["waste_shipments"].values()
            if row["work_order_id"] == work_order_id and row["status"] == "ACTIVE"
        )

    def _completion_checks(
        self,
        state: dict,
        work_order_id: str,
        work_order_version: int,
        clearance_report_id: Optional[str],
        clearance_report_version: Optional[int],
        completed_at: Optional[datetime],
        allow_cancelled_work_order: bool = False,
    ) -> Tuple[List[dict], int]:
        checks: List[dict] = []

        def add(name: str, passed: bool, detail: str) -> None:
            checks.append({"check": name, "passed": bool(passed), "detail": detail})

        now = self._now()
        reference = state["reference"]

        work_order_rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        if not work_order_rows:
            add("work_order_current_issued", False, f"work order {work_order_id} does not exist")
        else:
            current = work_order_rows[-1]
            cited_order = next((row for row in work_order_rows if row["version"] == work_order_version), None)
            if current["status"] != "ISSUED" and allow_cancelled_work_order and cited_order is not None:
                add(
                    "work_order_current_issued",
                    True,
                    f"work order {work_order_id} v{work_order_version} of a work order whose current version "
                    f"v{current['version']} is {current['status']}; a corrected version of an already exported "
                    "completion may still be exported",
                )
            elif work_order_version != current["version"]:
                add(
                    "work_order_current_issued",
                    False,
                    f"work order {work_order_id} version {work_order_version} is not the current version "
                    f"{current['version']}",
                )
            elif current["status"] != "ISSUED":
                add(
                    "work_order_current_issued",
                    False,
                    f"work order {work_order_id} version {current['version']} is {current['status']}; only "
                    "ISSUED authorizes a completion; export a corrected version of an already exported "
                    "completion instead",
                )
            else:
                add(
                    "work_order_current_issued",
                    True,
                    f"work order {work_order_id} v{work_order_version} is current and ISSUED",
                )

        notification: Optional[dict] = None
        active = [
            row
            for row in self._current_rows(state["notifications"], "notification_id")
            if row["work_order_id"] == work_order_id and row["status"] == "SUBMITTED"
        ]
        if not active:
            add(
                "notification_submitted",
                False,
                f"no current SUBMITTED notification exists for work order {work_order_id}",
            )
        elif len(active) > 1:
            add(
                "notification_submitted",
                False,
                "more than one current SUBMITTED notification exists for work order "
                f"{work_order_id}: " + ", ".join(sorted(row["notification_id"] for row in active)),
            )
        else:
            notification = active[0]
            add(
                "notification_submitted",
                True,
                f"notification {notification['notification_id']} v{notification['version']} is SUBMITTED",
            )

        acknowledgement: Optional[dict] = None
        if notification is None:
            add("acknowledgement_current", False, "no SUBMITTED notification is available to acknowledge")
        else:
            acks = [
                row
                for row in self._current_rows(state["notification_acknowledgements"], "acknowledgement_id")
                if row["notification_id"] == notification["notification_id"]
                and row["notification_version"] == notification["version"]
            ]
            if not acks:
                add(
                    "acknowledgement_current",
                    False,
                    f"no current acknowledgement exists for notification {notification['notification_id']} "
                    f"v{notification['version']}",
                )
            else:
                acks.sort(key=lambda row: row["acknowledgement_id"])
                acknowledgement = acks[0]
                if acknowledgement["status"] not in ("ACCEPTED", "CONDITIONAL"):
                    add(
                        "acknowledgement_current",
                        False,
                        f"acknowledgement {acknowledgement['acknowledgement_id']} "
                        f"v{acknowledgement['version']} is {acknowledgement['status']}",
                    )
                else:
                    add(
                        "acknowledgement_current",
                        True,
                        f"acknowledgement {acknowledgement['acknowledgement_id']} "
                        f"v{acknowledgement['version']} is {acknowledgement['status']}",
                    )

        evidence = self._current_evidence(
            state, work_order_id, work_order_version, allow_cancelled_work_order
        )
        if evidence is None:
            add(
                "evidence_current",
                False,
                f"no current abatement evidence exists for work order {work_order_id} v{work_order_version}",
            )
        else:
            add(
                "evidence_current",
                True,
                f"evidence {evidence['evidence_id']} v{evidence['version']} covers work order "
                f"{work_order_id} v{evidence['work_order_version']}",
            )

        if acknowledgement is None or evidence is None:
            add(
                "ack_conditions_satisfied",
                False,
                "cannot evaluate: a current acknowledgement or current local evidence is missing",
            )
        else:
            satisfied = set(evidence["satisfied_ack_conditions"])
            outstanding = [condition for condition in acknowledgement["conditions"] if condition not in satisfied]
            if outstanding:
                add(
                    "ack_conditions_satisfied",
                    False,
                    "unsatisfied acknowledgement conditions: " + "; ".join(outstanding),
                )
            else:
                add(
                    "ack_conditions_satisfied",
                    True,
                    "every acknowledgement condition is recorded as satisfied in the current local evidence",
                )

        if evidence is None or notification is None:
            add(
                "evidence_in_notified_window",
                False,
                "cannot evaluate: a current notification or current local evidence is missing",
            )
        else:
            performed_start = date.fromisoformat(evidence["work_performed_start_date"])
            performed_end = date.fromisoformat(evidence["work_performed_end_date"])
            notified_start = date.fromisoformat(notification["work_start_date"])
            notified_end = date.fromisoformat(notification["work_end_date"])
            if performed_start < notified_start or performed_end > notified_end:
                add(
                    "evidence_in_notified_window",
                    False,
                    f"work performed {evidence['work_performed_start_date']}.."
                    f"{evidence['work_performed_end_date']} is outside the notified window "
                    f"{notification['work_start_date']}..{notification['work_end_date']}",
                )
            else:
                add(
                    "evidence_in_notified_window",
                    True,
                    f"work performed {evidence['work_performed_start_date']}.."
                    f"{evidence['work_performed_end_date']} is inside the notified window",
                )

        if evidence is None:
            add("containment_and_visual_checks", False, "no current local evidence to evaluate")
        else:
            problems: List[str] = []
            if evidence["pressure_differential_in_wc"] > -0.02:
                problems.append(
                    f"pressure {evidence['pressure_differential_in_wc']} in. w.c. is not -0.02 or more negative"
                )
            if evidence["air_changes_per_hour"] < 4:
                problems.append(f"{evidence['air_changes_per_hour']} air changes per hour is below 4")
            if not evidence["visual_inspection_no_debris"]:
                problems.append("the independent visual inspection did not record no visible debris")
            if problems:
                add("containment_and_visual_checks", False, "; ".join(problems))
            else:
                add(
                    "containment_and_visual_checks",
                    True,
                    "containment readings and the independent visual inspection pass",
                )

        clearance: Optional[dict] = None
        if clearance_report_id is None or clearance_report_version is None:
            add(
                "clearance_report_current_pass",
                False,
                "clearance_report_id and clearance_report_version must both be supplied",
            )
        else:
            report_rows = self._versions(state["clearance_reports"], "report_id", clearance_report_id)
            if not report_rows:
                add(
                    "clearance_report_current_pass",
                    False,
                    f"clearance report {clearance_report_id} does not exist",
                )
            else:
                current_report = report_rows[-1]
                if clearance_report_version != current_report["version"]:
                    add(
                        "clearance_report_current_pass",
                        False,
                        f"clearance report {clearance_report_id} version {clearance_report_version} is not the "
                        f"current version {current_report['version']}",
                    )
                elif current_report["status"] != "PASS" or current_report["result"] != "PASS":
                    add(
                        "clearance_report_current_pass",
                        False,
                        f"clearance report {clearance_report_id} v{current_report['version']} is status "
                        f"{current_report['status']} with result {current_report['result']}; a current PASS with "
                        "result PASS is required",
                    )
                else:
                    clearance = current_report
                    add(
                        "clearance_report_current_pass",
                        True,
                        f"clearance report {clearance_report_id} v{clearance_report_version} is a current PASS",
                    )

        if clearance is None:
            add(
                "clearance_linked_to_work_order",
                False,
                "cannot evaluate: no citable current PASS clearance report",
            )
        else:
            linked_orders = self._versions(
                state["sample_orders"], "sample_order_id", clearance["sample_order_id"]
            )
            linked = next(
                (row for row in linked_orders if row["version"] == clearance["sample_order_version"]), None
            )
            if linked is None:
                add(
                    "clearance_linked_to_work_order",
                    False,
                    f"clearance report {clearance['report_id']} cites sample order "
                    f"{clearance['sample_order_id']} version {clearance['sample_order_version']}, which does not "
                    "exist",
                )
            elif linked["sample_type"] != "AIR":
                add(
                    "clearance_linked_to_work_order",
                    False,
                    f"sample order {linked['sample_order_id']} v{linked['version']} is {linked['sample_type']}, "
                    "not AIR",
                )
            elif linked["work_order_id"] != work_order_id:
                add(
                    "clearance_linked_to_work_order",
                    False,
                    f"sample order {linked['sample_order_id']} v{linked['version']} belongs to work order "
                    f"{linked['work_order_id']}, not {work_order_id}",
                )
            else:
                add(
                    "clearance_linked_to_work_order",
                    True,
                    f"AIR sample order {linked['sample_order_id']} v{linked['version']} covers work order "
                    f"{work_order_id}",
                )

        effective_completed_at = completed_at if completed_at is not None else now
        timing_problems: List[str] = []
        if effective_completed_at > now:
            timing_problems.append(
                f"completed_at is after current_time {self.config.current_time}"
            )
        if clearance is not None:
            analyzed_at = _parse_instant(clearance["analyzed_at"], "analyzed_at")
            if effective_completed_at < analyzed_at:
                timing_problems.append(
                    f"completed_at is before the clearance report analyzed_at {clearance['analyzed_at']}"
                )
        if evidence is not None:
            performed_end = date.fromisoformat(evidence["work_performed_end_date"])
            if effective_completed_at < _local_midnight(performed_end):
                timing_problems.append(
                    f"completed_at is before the local work end date {evidence['work_performed_end_date']}"
                )
        if notification is not None:
            notified_start = date.fromisoformat(notification["work_start_date"])
            if effective_completed_at < _local_midnight(notified_start):
                timing_problems.append(
                    f"completed_at is before the notified work start date {notification['work_start_date']}"
                )
        if timing_problems:
            add("completion_timing", False, "; ".join(timing_problems))
        else:
            add("completion_timing", True, "completed_at follows its source events and current_time")

        local_day = _local_date(effective_completed_at)
        licence_problems: List[str] = []
        certification_expiry = date.fromisoformat(reference["contractor_certification_expiry"])
        if local_day > certification_expiry:
            licence_problems.append(
                f"contractor certification for {reference['contractor_party_id']} expired on {certification_expiry}"
            )
        supervisor_expiry = date.fromisoformat(reference["supervisor_license_expiry"])
        if local_day > supervisor_expiry:
            licence_problems.append(
                f"supervisor licence {reference['supervisor_id']} expired on {supervisor_expiry}"
            )
        if licence_problems:
            add("licenses_current", False, "; ".join(licence_problems))
        else:
            add(
                "licenses_current",
                True,
                f"contractor certification and supervisor licence are current on {local_day.isoformat()}",
            )

        return checks, self._waste_manifest_count(state, work_order_id)

    def _preview_completion(self, p: dict) -> dict:
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        clearance_report_id = _p_opt_str(p, "clearance_report_id")
        clearance_report_version = _p_nullable_int(p, "clearance_report_version", 1)
        completed_at = _p_opt_instant(p, "completed_at")

        state = self._state()
        rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        if not rows or not any(row["version"] == work_order_version for row in rows):
            raise _ToolError(
                "NOT_FOUND",
                f"work order {work_order_id} version {work_order_version} does not exist",
                "work_order_version",
            )
        current_completions = [
            row
            for row in self._current_rows(state["abatement_completions"], "completion_id")
            if row["work_order_id"] == work_order_id
        ]
        checks, waste_count = self._completion_checks(
            state,
            work_order_id,
            work_order_version,
            clearance_report_id,
            clearance_report_version,
            completed_at,
            allow_cancelled_work_order=bool(current_completions),
        )
        return {
            "can_export": all(check["passed"] for check in checks),
            "checks": checks,
            "waste_manifest_count": waste_count,
        }

    def _export_completion(self, p: dict) -> dict:
        completion_id = _p_opt_str(p, "completion_id")
        supersedes_version = _p_nullable_int(p, "supersedes_version", 1)
        work_order_id = _p_str(p, "work_order_id")
        work_order_version = _p_int(p, "work_order_version", 1)
        clearance_report_id = _p_str(p, "clearance_report_id")
        clearance_report_version = _p_int(p, "clearance_report_version", 1)
        completed_at = _p_instant(p, "completed_at")

        state = self._state()
        now = self._now()
        if completed_at > now:
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"completed_at {p.get('completed_at')} is after current_time {self.config.current_time}",
                "completed_at",
            )
        work_order_rows = self._versions(state["abatement_work_orders"], "work_order_id", work_order_id)
        if not work_order_rows or not any(row["version"] == work_order_version for row in work_order_rows):
            raise _ToolError(
                "NOT_FOUND",
                f"work order {work_order_id} version {work_order_version} does not exist",
                "work_order_version",
            )
        work_order = next(row for row in work_order_rows if row["version"] == work_order_version)

        checks, waste_count = self._completion_checks(
            state,
            work_order_id,
            work_order_version,
            clearance_report_id,
            clearance_report_version,
            completed_at,
            allow_cancelled_work_order=supersedes_version is not None,
        )
        failed = [check for check in checks if not check["passed"]]
        if failed:
            first = failed[0]
            raise _ToolError(
                "PRECONDITION_FAILED",
                f"{first['check']}: {first['detail']}",
                _CHECK_FIELDS.get(first["check"]),
            )

        collection = state["abatement_completions"]
        if supersedes_version is None:
            if completion_id is not None and self._versions(collection, "completion_id", completion_id):
                raise _ToolError(
                    "INVALID_STATE",
                    f"completion {completion_id} already exists; a correction requires supersedes_version",
                    "completion_id",
                )
            current = [
                row
                for row in self._current_rows(collection, "completion_id")
                if row["work_order_id"] == work_order_id
            ]
            if current:
                raise _ToolError(
                    "PRECONDITION_FAILED",
                    f"completion {current[0]['completion_id']} version {current[0]['version']} is already current "
                    f"for work order {work_order_id}; export a correction instead",
                    "work_order_id",
                )
            if completion_id is None:
                completion_id = self._allocate_id(
                    state, "abatement_completions", "completion_id", "completion_seq", "ABC-2026-", 4
                )
            version = 1
            status = "COMPLETE"
        else:
            if completion_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "completion_id is required when supersedes_version is set",
                    "completion_id",
                )
            rows = self._versions(collection, "completion_id", completion_id)
            if not rows:
                raise _ToolError("NOT_FOUND", f"completion {completion_id} does not exist", "completion_id")
            prior = rows[-1]
            if supersedes_version != prior["version"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"supersedes_version must be {prior['version']}, the current version of {completion_id}",
                    "supersedes_version",
                )
            if work_order_id != prior["work_order_id"]:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"work_order_id must match the prior completion's work order {prior['work_order_id']}",
                    "work_order_id",
                )
            version = prior["version"] + 1
            status = "CORRECTED"

        key = self._key(completion_id, version)
        if key in collection:
            raise _ToolError(
                "DUPLICATE_IMPORT", f"completion {completion_id} version {version} already exists", "version"
            )

        record = {
            "completion_id": completion_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "status": status,
            "work_order_id": work_order["work_order_id"],
            "work_order_version": work_order["version"],
            "contractor_party_id": work_order["contractor_party_id"],
            "clearance_report_id": clearance_report_id,
            "clearance_report_version": clearance_report_version,
            "completed_at": p.get("completed_at"),
            "waste_manifest_count": waste_count,
            "site_id": work_order["site_id"],
        }
        collection[key] = record
        self._commit(state)
        return dict(record)

    def _list_completions(self, p: dict) -> dict:
        completion_id = _p_opt_str(p, "completion_id")
        version = _p_nullable_int(p, "version", 1)
        work_order_id = _p_opt_str(p, "work_order_id")
        state = self._state()
        rows = [
            dict(row)
            for row in state["abatement_completions"].values()
            if (completion_id is None or row["completion_id"] == completion_id)
            and (version is None or row["version"] == version)
            and (work_order_id is None or row["work_order_id"] == work_order_id)
        ]
        rows.sort(key=lambda row: (row["completion_id"], row["version"]))
        return {"items": rows, "total": len(rows)}

    @tool
    def preview_abatement_completion(
        self,
        work_order_id: str,
        work_order_version: int,
        clearance_report_id: Optional[str] = None,
        clearance_report_version: Optional[int] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Read-only preflight of every gate export_abatement_completion enforces.

        Evaluates the work order, the active notification, its current acknowledgement and conditions, the
        current local evidence and notified window, the cited clearance report version, the AIR sample-order
        linkage, completion timing and licence currency. Nothing is written and no time-driven effect is
        applied.

        Args:
            work_order_id: The work-order business ID to evaluate.
            work_order_version: The exact work-order version proposed for the completion.
            clearance_report_id: Optional clearance report ID proposed for citation.
            clearance_report_version: Optional exact clearance report version proposed for citation.
            completed_at: Optional proposed completion instant (ISO-8601, offset required); defaults to current_time.

        Returns:
            An object with can_export (boolean), checks (each with check, passed and detail, in gate order)
            and waste_manifest_count, the derived ACTIVE waste shipment count for the work order.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._preview_completion(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def export_abatement_completion(
        self,
        supersedes_version: Optional[int],
        work_order_id: str,
        work_order_version: int,
        clearance_report_id: str,
        clearance_report_version: int,
        completed_at: str,
        completion_id: Optional[str] = None,
    ) -> dict:
        """Export Bayside's versioned abatement completion to Hathaway Mills once every gate passes.

        Requires the current ISSUED work order version, exactly one current SUBMITTED notification for it,
        that notification's current acknowledgement ACCEPTED or CONDITIONAL with all its conditions recorded
        as satisfied in the current local evidence, work performed inside the notified window with passing
        containment and visual checks, and the cited clearance report ID and version being the current
        version of that report with status PASS and result PASS linked through an AIR sample order to the
        same work order. completed_at may not be after current_time nor before its source events.
        waste_manifest_count is derived from ACTIVE waste shipments and is never supplied by the caller.

        Args:
            supersedes_version: Null for a first completion; otherwise the immediately prior completion version.
            work_order_id: The current ISSUED work-order business ID.
            work_order_version: The exact current work-order version cited.
            clearance_report_id: The current PASS clearance report ID to cite.
            clearance_report_version: The exact current clearance report version to cite.
            completed_at: Timezone-aware ISO-8601 instant the completion is declared.
            completion_id: Omit to generate a new ID on version 1; required for a correction.

        Returns:
            The full completion wire record (completion_id, version, status, cited work order and clearance
            report versions, completed_at and derived waste_manifest_count), or an error envelope naming the
            first failing prerequisite; nothing is written on refusal.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._export_completion(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))

    @tool
    def list_abatement_completions(
        self,
        completion_id: Optional[str] = None,
        version: Optional[int] = None,
        work_order_id: Optional[str] = None,
    ) -> dict:
        """List every exported completion version, including corrected and superseded ones.

        Args:
            completion_id: Optional filter to one completion business ID.
            version: Optional filter to one integer version.
            work_order_id: Optional filter to completions for one work order.

        Returns:
            An object with items (full completion wire records sorted by completion_id then version) and
            total; the highest version of an ID is the current completion.
        """
        args = dict(locals())
        args.pop("self", None)
        try:
            return self._list_completions(args)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            return _error("VALIDATION_ERROR", _validation_message(exc))


TOOL_CLASS = BaysideAbatement
