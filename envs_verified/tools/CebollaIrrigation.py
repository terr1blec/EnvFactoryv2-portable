"""Cebolla Irrigation District — dam-safety coordinator console for Ocotillo Dam (NM-DS-0142)."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Fixed shared identities and vocabularies
# --------------------------------------------------------------------------------------

DAM_ID = "NM-DS-0142"
DAM_NAME = "Ocotillo Dam"
OWNER_ID = "OID-014"
OWNER_NAME = "Cebolla Irrigation District"
DATUM = "NAVD88"

_METHODS = ("SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE")
_FINDING_CODES = ("UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER")
_RECOMMENDED_ACTIONS = ("MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR")
_DETERMINATION_TYPES = ("ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR", "DEFICIENCY_CLOSED")
_REPAIR_SCOPES = ("PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR")
_STATUSES = ("FINAL", "CORRECTED", "VOID")

_WO_PATTERN = re.compile(r"^WO-2026-(\d{4})$")
_DSF_PATTERN = re.compile(r"^DSF-2026-(\d{4})$")
_RW_PATTERN = re.compile(r"^RW-2026-(\d{4})$")
_VR_PATTERN = re.compile(r"^VR-2026-(\d{4})$")
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

_DOCUMENT_TYPES: Dict[str, Tuple[str, str]] = {
    "inspection_work_order": ("inspection_work_orders", "work_order_id"),
    "underwater_inspection_report": ("inspection_reports", "report_id"),
    "engineering_assessment": ("engineering_assessments", "assessment_id"),
    "inspection_filing": ("inspection_filings", "filing_id"),
    "compliance_determination": ("compliance_determinations", "determination_id"),
    "repair_work_order": ("repair_work_orders", "repair_order_id"),
    "repair_completion": ("repair_completions", "completion_id"),
    "verification_request": ("verification_requests", "verification_request_id"),
}


# --------------------------------------------------------------------------------------
# Time zone (America/Denver) and time / number helpers
# --------------------------------------------------------------------------------------

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


try:  # pragma: no cover - zoneinfo ships with modern Python
    from zoneinfo import ZoneInfo

    _DENVER: tzinfo = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - fallback when no tz database is installed

    class _MountainTime(tzinfo):
        """US Mountain timekeeping: MST (UTC-7) with MDT (UTC-6) in US daylight time."""

        @staticmethod
        def _bounds(year: int) -> Tuple[date, date]:
            return (_nth_weekday(year, 3, 6, 2), _nth_weekday(year, 11, 6, 1))

        def utcoffset(self, dt):
            day = dt.date() if dt is not None else date(2026, 1, 1)
            start, end = self._bounds(day.year)
            return timedelta(hours=-6) if start <= day < end else timedelta(hours=-7)

        def dst(self, dt):
            return timedelta(hours=1) if self.utcoffset(dt) == timedelta(hours=-6) else timedelta(0)

        def tzname(self, dt):
            return "MDT" if self.dst(dt) else "MST"

    _DENVER = _MountainTime()


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


class ToolError(Exception):
    """A refused tool call; the payload is the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _validation_payload(exc: Exception) -> dict:
    """Turn a Pydantic validation failure into the native refusal envelope."""
    detail = ""
    errors = getattr(exc, "errors", None)
    if callable(errors):
        try:
            first = errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            detail = f"{location}: {first.get('msg', '')}" if location else str(first.get("msg", ""))
        except Exception:  # pragma: no cover - defensive formatting only
            detail = ""
    message = "A supplied wire value is not valid"
    if detail:
        message = f"{message} ({detail})"
    return {"success": False, "error": {"code": "INVALID_ARGUMENT", "message": message + "."}}


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _parse_opt_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_PATTERN.match(value):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a calendar date in YYYY-MM-DD format; got {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError("INVALID_ARGUMENT", f"{field} is not a real calendar date: {value!r}.", field)


def _parse_int(
    value: object,
    field: str,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON integer, not a numeric string or other JSON type; got {value!r}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {value}.", field)
    if maximum is not None and value > maximum:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be at most {maximum}; got {value}.", field)
    return value


def _parse_number(value: object, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number, not a JSON boolean; got {value!r}.",
            field,
        )
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ToolError(
                "INVALID_ARGUMENT",
                f"{field} must be a finite number; NaN and infinity are not accepted, got {value!r}.",
                field,
            )
        number = value
    elif isinstance(value, int):
        try:
            number = float(value)
        except OverflowError:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"{field} must be a finite JSON number; the integer {value!r} is too large to represent.",
                field,
            ) from None
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise ToolError("INVALID_ARGUMENT", f"{field} must be a finite number; got {value!r}.", field)
        try:
            number = float(value)
        except (OverflowError, ValueError):
            raise ToolError("INVALID_ARGUMENT", f"{field} must be a finite number; got {value!r}.", field) from None
    elif isinstance(value, str):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number, not numeric text; got {value!r}.",
            field,
        )
    else:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number; got {value!r}.",
            field,
        )
    if not math.isfinite(number):
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a finite number; NaN and infinity are not accepted, got {number!r}.",
            field,
        )
    if minimum is not None and number < minimum:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {number}.", field)
    return number


def _parse_opt_number(value: object, field: str, minimum: Optional[float] = None) -> Optional[float]:
    if value is None:
        return None
    return _parse_number(value, field, minimum)


def _parse_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a JSON boolean; got {value!r}.", field)
    return value


def _parse_methods(value: object) -> List[str]:
    if not isinstance(value, list) or not value:
        raise ToolError(
            "INVALID_ARGUMENT",
            "required_methods must be a non-empty array drawn from SONAR_PROFILE, UNDERWATER_VIDEO and DIVER_TACTILE.",
            "required_methods",
        )
    methods: List[str] = []
    for item in value:
        if item not in _METHODS:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"required_methods contains {item!r}; allowed values are SONAR_PROFILE, UNDERWATER_VIDEO, DIVER_TACTILE.",
                "required_methods",
            )
        if item not in methods:
            methods.append(item)
    return methods


def _parse_enum(value: object, field: str, allowed: Tuple[str, ...]) -> str:
    if value not in allowed:
        raise ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return str(value)


def _parse_findings(value: object) -> List[dict]:
    if not isinstance(value, list):
        raise ToolError(
            "INVALID_ARGUMENT",
            "findings must be an array of objects with finding_code, station, description and condition_rating.",
            "findings",
        )
    parsed: List[dict] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise ToolError(
                "INVALID_ARGUMENT",
                f"findings[{index}] must be an object with finding_code, station, description and condition_rating.",
                "findings",
            )
        parsed.append(
            {
                "finding_code": _parse_enum(raw.get("finding_code"), f"findings[{index}].finding_code", _FINDING_CODES),
                "station": _require_text(raw.get("station"), f"findings[{index}].station"),
                "description": _require_text(raw.get("description"), f"findings[{index}].description"),
                "condition_rating": _parse_int(raw.get("condition_rating"), f"findings[{index}].condition_rating", 1, 5),
            }
        )
    return parsed


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class OutletGate(BaseModel):
    """An outlet-works gate or bulkhead at the dam."""

    gate_id: str = Field(description="Local gate identifier.")
    name: str = Field(description="Human-readable gate name.")
    type: Literal["SLIDE_GATE", "BULKHEAD"] = Field(description="Gate type.")
    operator: Literal["MANUAL", "ELECTRIC", "HYDRAULIC"] = Field(description="Operator type.")
    purpose: str = Field(description="Operational purpose of the gate.")
    status: Literal["OPERABLE", "AVAILABLE", "INOPERABLE"] = Field(description="Current equipment status.")


class Dam(BaseModel):
    """District-owned reference record for Ocotillo Dam and its outlet gates."""

    dam_id: str = Field(description="State dam number, NM-DS-0142.")
    dam_name: str = Field(description="Display name, Ocotillo Dam.")
    owner_id: str = Field(description="Owner identifier, OID-014.")
    owner_name: str = Field(description="Owner name, Cebolla Irrigation District.")
    hazard_class: Literal["HIGH", "SIGNIFICANT", "LOW"] = Field(description="State hazard classification.")
    size_class: Literal["Small", "Intermediate", "Large"] = Field(description="Size classification from dam height.")
    dam_type: Literal["EARTHEN_EMBANKMENT"] = Field(description="Dam type.")
    year_completed: int = Field(description="Year of completion.")
    height_ft: float = Field(description="Structural height in decimal feet.")
    length_ft: float = Field(description="Crest length in decimal feet.")
    spillway_type: Literal["UNCONTROLLED_OGEE"] = Field(description="Spillway type.")
    spillway_crest_elevation_ft: float = Field(description="Spillway crest elevation, decimal feet on NAVD88.")
    normal_pool_elevation_ft: float = Field(description="Normal operating pool, decimal feet on NAVD88.")
    datum: Literal["NAVD88"] = Field(description="Vertical datum.")
    outlet_gates: List[OutletGate] = Field(default_factory=list, description="Outlet-work gate records.")


class RuleCurvePoint(BaseModel):
    """One seasonal pool-target point of the district rule curve."""

    period_start: str = Field(description="America/Denver calendar date the period starts.")
    period_end: str = Field(description="America/Denver calendar date the period ends.")
    target_pool_elevation_ft: float = Field(description="Target pool elevation, decimal feet on NAVD88.")


class ReservoirRuleCurve(BaseModel):
    """District operating reference of seasonal pool targets."""

    dam_id: str = Field(description="State dam number.")
    datum: Literal["NAVD88"] = Field(description="Vertical datum.")
    points: List[RuleCurvePoint] = Field(default_factory=list, description="Seasonal target points.")


class InspectionWorkOrder(BaseModel):
    """One version of a district periodic underwater inspection work order wire."""

    work_order_id: str = Field(description="Business identifier WO-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    dam_name: str = Field(description="Display dam name.")
    inspection_type: Literal["PERIODIC_UNDERWATER"] = Field(description="Inspection type.")
    issued_date: str = Field(description="America/Denver date first issued; retained on corrections.")
    inspection_window_start: str = Field(description="Scheduled start date, America/Denver.")
    inspection_window_end: str = Field(description="Scheduled end date, America/Denver.")
    target_pool_elevation_ft: float = Field(
        allow_inf_nan=False, description="Target pool elevation, decimal feet on NAVD88."
    )
    required_methods: List[Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"]] = Field(
        description="Required underwater inspection methods."
    )
    owner_contact: str = Field(description="District contact text.")


class FindingItem(BaseModel):
    """One underwater inspection finding."""

    finding_code: Literal["UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER"] = Field(
        description="Finding code."
    )
    station: str = Field(description="Station notation, e.g. 3+80.")
    description: str = Field(description="Observed condition text.")
    condition_rating: int = Field(ge=1, le=5, description="Condition rating 1-5.")


class UnderwaterInspectionReport(BaseModel):
    """One version of a received Stillwater Diving underwater inspection report wire."""

    report_id: str = Field(description="Business identifier UW-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    work_order_id: str = Field(description="Cited inspection work order identifier.")
    work_order_version: int = Field(ge=1, description="Cited work order version.")
    dam_id: str = Field(description="State dam number.")
    inspection_date: str = Field(description="America/Denver date of the dive inspection.")
    pool_elevation_ft: float = Field(
        allow_inf_nan=False, description="Pool elevation during inspection, decimal feet on NAVD88."
    )
    visibility_ft: float = Field(allow_inf_nan=False, description="Underwater visibility, decimal feet.")
    findings: List[FindingItem] = Field(description="Zero or more findings.")
    deficiency_recommended: bool = Field(description="Dive firm deficiency recommendation flag.")
    report_date: str = Field(description="America/Denver date the report was issued.")
    prepared_by: str = Field(description="Preparer text from the dive firm.")


class EngineeringAssessment(BaseModel):
    """One version of a received Cottonwood Engineering assessment wire."""

    assessment_id: str = Field(description="Business identifier EA-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    report_id: str = Field(description="Cited underwater inspection report identifier.")
    report_version: int = Field(ge=1, description="Cited report version.")
    deficiency_id: str = Field(description="Engineer-assigned deficiency identifier.")
    deficiency_rating: int = Field(ge=1, le=5, description="Deficiency rating 1-5.")
    potential_failure_mode: str = Field(description="Engineer failure-mode text.")
    recommended_action: Literal["MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"] = Field(
        description="Recommended action."
    )
    required_action_by: str = Field(description="America/Denver date the action is required by.")
    interim_pool_restriction_ft: Optional[float] = Field(
        allow_inf_nan=False, description="Interim pool restriction, decimal feet on NAVD88; null when none."
    )
    assessment_date: str = Field(description="America/Denver assessment date.")


class InspectionFiling(BaseModel):
    """One version of the district periodic inspection filing wire."""

    filing_id: str = Field(description="Business identifier DSF-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL or VOID; a filing is never corrected in place.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    owner_id: str = Field(description="Owner identifier.")
    filing_type: Literal["PERIODIC_INSPECTION"] = Field(description="Filing type.")
    report_id: str = Field(description="Cited underwater inspection report identifier.")
    report_version: int = Field(ge=1, description="Cited report version.")
    assessment_id: str = Field(description="Cited engineering assessment identifier.")
    assessment_version: int = Field(ge=1, description="Cited assessment version.")
    inspection_date: str = Field(description="Inspection date copied from the cited report.")
    submitted_date: str = Field(description="America/Denver date first submitted; retained on VOID.")


class ComplianceDetermination(BaseModel):
    """One version of a received Dam Safety Bureau compliance determination wire."""

    determination_id: str = Field(description="Business identifier DSD-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    owner_id: str = Field(description="Owner identifier.")
    filing_id: str = Field(description="Cited inspection filing identifier.")
    filing_version: int = Field(ge=1, description="Cited filing version.")
    deficiency_id: Optional[str] = Field(description="Deficiency identifier; null only on ACCEPTED with no deficiency.")
    determination_type: Literal["ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR", "DEFICIENCY_CLOSED"] = Field(
        description="Determination type."
    )
    required_action: Optional[str] = Field(description="Required action text; null for ACCEPTED and DEFICIENCY_CLOSED.")
    required_action_due_date: Optional[str] = Field(
        description="America/Denver due date; null for ACCEPTED and DEFICIENCY_CLOSED."
    )
    pool_restriction_elevation_ft: Optional[float] = Field(
        allow_inf_nan=False,
        description="Pool restriction elevation, decimal feet on NAVD88; null when no restriction applies.",
    )
    determination_date: str = Field(description="America/Denver determination date.")


class RepairWorkOrder(BaseModel):
    """One version of a district repair work order wire."""

    repair_order_id: str = Field(description="Business identifier RW-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    deficiency_id: str = Field(description="Deficiency named by the ORDER_TO_REPAIR determination.")
    determination_id: str = Field(description="Cited compliance determination identifier.")
    determination_version: int = Field(ge=1, description="Cited determination version.")
    scope: Literal["PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"] = Field(description="Repair scope.")
    planned_grout_holes: int = Field(ge=1, description="Planned grout hole count.")
    target_grout_volume_cf: float = Field(
        allow_inf_nan=False, description="Planning grout volume, decimal cubic feet; not an acceptance limit."
    )
    mobilization_date: str = Field(description="America/Denver mobilization date.")
    completion_deadline: str = Field(description="America/Denver completion deadline.")
    pool_elevation_limit_ft: Optional[float] = Field(
        default=None,
        allow_inf_nan=False,
        description="Pool elevation limit derived from the determination; null when none.",
    )


class RepairCompletion(BaseModel):
    """One version of a received Mesa Grouting repair completion wire."""

    completion_id: str = Field(description="Business identifier RC-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    repair_order_id: str = Field(description="Cited repair work order identifier.")
    repair_order_version: int = Field(ge=1, description="Cited repair order version.")
    dam_id: str = Field(description="State dam number.")
    work_start_date: str = Field(description="America/Denver work start date.")
    work_end_date: str = Field(description="America/Denver work end date.")
    grout_holes_drilled: int = Field(ge=0, description="Actual drilled hole count.")
    grout_volume_cf: float = Field(allow_inf_nan=False, description="Actual grout volume, decimal cubic feet.")
    max_injection_pressure_psi: int = Field(ge=0, description="Maximum injection pressure, integer psi.")
    refusal_criteria_met: bool = Field(description="Contractor-reported refusal status.")
    seepage_after_gpm: float = Field(allow_inf_nan=False, description="Post-work seepage, decimal gallons per minute.")
    notes: str = Field(description="Contractor text.")


class VerificationRequest(BaseModel):
    """One version of a district verification request wire."""

    verification_request_id: str = Field(description="Business identifier VR-2026-NNNN.")
    version: int = Field(ge=1, description="Version of this business identifier.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOID.")
    dam_id: str = Field(description="State dam number.")
    deficiency_id: str = Field(description="Deficiency to verify.")
    completion_id: str = Field(description="Cited repair completion identifier.")
    completion_version: int = Field(ge=1, description="Cited completion version.")
    determination_id: str = Field(description="Cited ORDER_TO_REPAIR determination identifier.")
    determination_version: int = Field(ge=1, description="Cited determination version.")
    requested_verification_date: str = Field(description="America/Denver requested verification date.")
    requested_scope: str = Field(description="Verification scope text.")


class InspectionWorkOrderDoc(BaseModel):
    """All stored versions of one inspection work order business identifier."""

    work_order_id: str = Field(description="Business identifier.")
    versions: List[InspectionWorkOrder] = Field(default_factory=list, description="Versions in ascending order.")


class InspectionReportDoc(BaseModel):
    """All stored versions of one underwater inspection report business identifier."""

    report_id: str = Field(description="Business identifier.")
    versions: List[UnderwaterInspectionReport] = Field(default_factory=list, description="Versions in ascending order.")


class EngineeringAssessmentDoc(BaseModel):
    """All stored versions of one engineering assessment business identifier."""

    assessment_id: str = Field(description="Business identifier.")
    versions: List[EngineeringAssessment] = Field(default_factory=list, description="Versions in ascending order.")


class InspectionFilingDoc(BaseModel):
    """All stored versions of one inspection filing business identifier."""

    filing_id: str = Field(description="Business identifier.")
    versions: List[InspectionFiling] = Field(default_factory=list, description="Versions in ascending order.")


class ComplianceDeterminationDoc(BaseModel):
    """All stored versions of one compliance determination business identifier."""

    determination_id: str = Field(description="Business identifier.")
    versions: List[ComplianceDetermination] = Field(default_factory=list, description="Versions in ascending order.")


class RepairWorkOrderDoc(BaseModel):
    """All stored versions of one repair work order business identifier."""

    repair_order_id: str = Field(description="Business identifier.")
    versions: List[RepairWorkOrder] = Field(default_factory=list, description="Versions in ascending order.")


class RepairCompletionDoc(BaseModel):
    """All stored versions of one repair completion business identifier."""

    completion_id: str = Field(description="Business identifier.")
    versions: List[RepairCompletion] = Field(default_factory=list, description="Versions in ascending order.")


class VerificationRequestDoc(BaseModel):
    """All stored versions of one verification request business identifier."""

    verification_request_id: str = Field(description="Business identifier.")
    versions: List[VerificationRequest] = Field(default_factory=list, description="Versions in ascending order.")


def _opening_dams() -> Dict[str, Dam]:
    dam = Dam(
        dam_id=DAM_ID,
        dam_name=DAM_NAME,
        owner_id=OWNER_ID,
        owner_name=OWNER_NAME,
        hazard_class="HIGH",
        size_class="Intermediate",
        dam_type="EARTHEN_EMBANKMENT",
        year_completed=1913,
        height_ft=42.0,
        length_ft=1150.0,
        spillway_type="UNCONTROLLED_OGEE",
        spillway_crest_elevation_ft=6116.0,
        normal_pool_elevation_ft=6113.5,
        datum=DATUM,
        outlet_gates=[
            OutletGate(
                gate_id="OUTLET-GATE-1",
                name="Upstream outlet slide gate",
                type="SLIDE_GATE",
                operator="MANUAL",
                purpose="Regulate outlet releases and drawdown",
                status="OPERABLE",
            ),
            OutletGate(
                gate_id="BULKHEAD-1",
                name="Outlet conduit bulkhead",
                type="BULKHEAD",
                operator="MANUAL",
                purpose="Dewater conduit for inspection and repair",
                status="AVAILABLE",
            ),
        ],
    )
    return {dam.dam_id: dam}


def _opening_rule_curves() -> Dict[str, ReservoirRuleCurve]:
    curve = ReservoirRuleCurve(
        dam_id=DAM_ID,
        datum=DATUM,
        points=[
            RuleCurvePoint(period_start="2026-03-01", period_end="2026-10-31", target_pool_elevation_ft=6113.5),
            RuleCurvePoint(period_start="2026-11-01", period_end="2027-02-28", target_pool_elevation_ft=6113.0),
        ],
    )
    return {curve.dam_id: curve}


def _opening_inspection_work_orders() -> Dict[str, InspectionWorkOrderDoc]:
    wire = InspectionWorkOrder(
        work_order_id="WO-2026-0011",
        version=1,
        prior_version=None,
        status="FINAL",
        void_reason=None,
        dam_id=DAM_ID,
        dam_name=DAM_NAME,
        inspection_type="PERIODIC_UNDERWATER",
        issued_date="2026-03-02",
        inspection_window_start="2026-04-06",
        inspection_window_end="2026-05-15",
        target_pool_elevation_ft=6111.0,
        required_methods=["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"],
        owner_contact="Dam Safety Coordinator, Cebolla Irrigation District",
    )
    return {wire.work_order_id: InspectionWorkOrderDoc(work_order_id=wire.work_order_id, versions=[wire])}


class CebollaIrrigationState(BaseModel):
    """Complete district state: references, versioned documents and business-ID counters."""

    current_time: str = Field(
        default="2026-03-02T15:00:00+00:00",
        description="Current instant as a timezone-aware ISO 8601 string; the runtime advances it.",
    )
    dams: Dict[str, Dam] = Field(default_factory=_opening_dams, description="Dam reference rows keyed by dam_id.")
    rule_curves: Dict[str, ReservoirRuleCurve] = Field(
        default_factory=_opening_rule_curves, description="Rule curves keyed by dam_id."
    )
    inspection_work_orders: Dict[str, InspectionWorkOrderDoc] = Field(
        default_factory=_opening_inspection_work_orders, description="District inspection work orders."
    )
    inspection_reports: Dict[str, InspectionReportDoc] = Field(
        default_factory=dict, description="Received underwater inspection reports."
    )
    engineering_assessments: Dict[str, EngineeringAssessmentDoc] = Field(
        default_factory=dict, description="Received engineering assessments."
    )
    inspection_filings: Dict[str, InspectionFilingDoc] = Field(
        default_factory=dict, description="District periodic inspection filings."
    )
    compliance_determinations: Dict[str, ComplianceDeterminationDoc] = Field(
        default_factory=dict, description="Received compliance determinations."
    )
    repair_work_orders: Dict[str, RepairWorkOrderDoc] = Field(
        default_factory=dict, description="District repair work orders."
    )
    repair_completions: Dict[str, RepairCompletionDoc] = Field(
        default_factory=dict, description="Received repair completions."
    )
    verification_requests: Dict[str, VerificationRequestDoc] = Field(
        default_factory=dict, description="District verification requests."
    )
    work_order_seq: int = Field(default=11, description="Last issued WO-2026-#### number.")
    filing_seq: int = Field(default=0, description="Last issued DSF-2026-#### number.")
    repair_order_seq: int = Field(default=0, description="Last issued RW-2026-#### number.")
    verification_request_seq: int = Field(default=0, description="Last issued VR-2026-#### number.")


DATABASE_SCHEMA = [
    OutletGate,
    Dam,
    RuleCurvePoint,
    ReservoirRuleCurve,
    InspectionWorkOrder,
    FindingItem,
    UnderwaterInspectionReport,
    EngineeringAssessment,
    InspectionFiling,
    ComplianceDetermination,
    RepairWorkOrder,
    RepairCompletion,
    VerificationRequest,
    InspectionWorkOrderDoc,
    InspectionReportDoc,
    EngineeringAssessmentDoc,
    InspectionFilingDoc,
    ComplianceDeterminationDoc,
    RepairWorkOrderDoc,
    RepairCompletionDoc,
    VerificationRequestDoc,
    CebollaIrrigationState,
]


# --------------------------------------------------------------------------------------
# Authoring policy and domain validation for Seed / Advance
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/dams",
        "/rule_curves",
        "/inspection_work_orders",
        "/inspection_reports",
        "/engineering_assessments",
        "/inspection_filings",
        "/compliance_determinations",
        "/repair_work_orders",
        "/repair_completions",
        "/verification_requests",
    ],
    "advance": [
        "/inspection_reports",
        "/engineering_assessments",
        "/compliance_determinations",
        "/repair_completions",
    ],
    "protected": [
        "/dams/*/dam_id",
        "/dams/*/owner_id",
        "/dams/*/dam_name",
        "/rule_curves/*/dam_id",
    ],
    "collections": {
        "/inspection_work_orders": {
            "key": "work_order_id",
            "counter": "/work_order_seq",
            "counter_prefix": "WO-2026-",
            "counter_pattern": r"^WO-2026-(\d{4})$",
            "counter_offset": 0,
        },
        "/inspection_reports": {"key": "report_id"},
        "/engineering_assessments": {"key": "assessment_id"},
        "/inspection_filings": {
            "key": "filing_id",
            "counter": "/filing_seq",
            "counter_prefix": "DSF-2026-",
            "counter_pattern": r"^DSF-2026-(\d{4})$",
            "counter_offset": 0,
        },
        "/compliance_determinations": {"key": "determination_id"},
        "/repair_work_orders": {
            "key": "repair_order_id",
            "counter": "/repair_order_seq",
            "counter_prefix": "RW-2026-",
            "counter_pattern": r"^RW-2026-(\d{4})$",
            "counter_offset": 0,
        },
        "/repair_completions": {"key": "completion_id"},
        "/verification_requests": {
            "key": "verification_request_id",
            "counter": "/verification_request_seq",
            "counter_prefix": "VR-2026-",
            "counter_pattern": r"^VR-2026-(\d{4})$",
            "counter_offset": 0,
        },
    },
}

_ID_FIELDS = {
    "inspection_work_orders": "work_order_id",
    "inspection_reports": "report_id",
    "engineering_assessments": "assessment_id",
    "inspection_filings": "filing_id",
    "compliance_determinations": "determination_id",
    "repair_work_orders": "repair_order_id",
    "repair_completions": "completion_id",
    "verification_requests": "verification_request_id",
}

_CITATION_RULES = (
    ("inspection_reports", (("work_order_id", "work_order_version", "inspection_work_orders"),)),
    ("engineering_assessments", (("report_id", "report_version", "inspection_reports"),)),
    (
        "inspection_filings",
        (
            ("report_id", "report_version", "inspection_reports"),
            ("assessment_id", "assessment_version", "engineering_assessments"),
        ),
    ),
    ("compliance_determinations", (("filing_id", "filing_version", "inspection_filings"),)),
    ("repair_work_orders", (("determination_id", "determination_version", "compliance_determinations"),)),
    ("repair_completions", (("repair_order_id", "repair_order_version", "repair_work_orders"),)),
    (
        "verification_requests",
        (
            ("completion_id", "completion_version", "repair_completions"),
            ("determination_id", "determination_version", "compliance_determinations"),
        ),
    ),
)


def _check_version_chain(collection: str, business_id: str, versions: List[dict]) -> None:
    expected = 1
    terminal_void = False
    for version in versions:
        if terminal_void:
            raise ValueError(
                f"{collection}/{business_id}: version {expected - 1} is VOID and terminal; "
                "append no version after it — issue a new business ID instead."
            )
        if version.get("version") != expected:
            raise ValueError(
                f"{collection}/{business_id}: versions must run 1..n with no gaps; expected version "
                f"{expected}, got {version.get('version')!r}."
            )
        if expected == 1:
            if version.get("prior_version") is not None:
                raise ValueError(f"{collection}/{business_id}/version 1: prior_version must be null.")
            if version.get("status") != "FINAL":
                raise ValueError(
                    f"{collection}/{business_id}/version 1: status must be FINAL, got {version.get('status')!r}."
                )
        else:
            if version.get("prior_version") != expected - 1:
                raise ValueError(
                    f"{collection}/{business_id}/version {expected}: prior_version must name the replaced "
                    f"version {expected - 1}, got {version.get('prior_version')!r}."
                )
            if version.get("status") not in ("CORRECTED", "VOID"):
                raise ValueError(
                    f"{collection}/{business_id}/version {expected}: status must be CORRECTED or VOID, "
                    f"got {version.get('status')!r}."
                )
        if version.get("status") == "VOID":
            reason = version.get("void_reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(
                    f"{collection}/{business_id}/version {expected}/void_reason: a VOID version needs a "
                    f"non-empty reason, got {reason!r}."
                )
            terminal_void = True
        elif version.get("void_reason") is not None:
            raise ValueError(
                f"{collection}/{business_id}/version {expected}/void_reason: must be null unless status is VOID, "
                f"got {version.get('void_reason')!r}."
            )
        expected += 1


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate district domain invariants for Seed/Advance authoring; never mutates its inputs."""

    dams = after.get("dams") or {}
    dam = dams.get(DAM_ID)
    if not isinstance(dam, dict):
        raise ValueError(f"dams: the shared reference row {DAM_ID} must remain in state.")
    for key, row in dams.items():
        if not isinstance(row, dict) or row.get("dam_id") != key:
            raise ValueError(
                f"dams/{key}/dam_id: the field must equal the collection key {key!r}; "
                f"got {row.get('dam_id') if isinstance(row, dict) else row!r}."
            )
    shared = {
        "dam_name": DAM_NAME,
        "owner_id": OWNER_ID,
        "owner_name": OWNER_NAME,
        "hazard_class": "HIGH",
        "spillway_crest_elevation_ft": 6116.0,
        "normal_pool_elevation_ft": 6113.5,
        "datum": DATUM,
    }
    for field, expected in shared.items():
        if dam.get(field) != expected:
            raise ValueError(
                f"dams/{DAM_ID}/{field}: the shared Ocotillo Dam value must stay {expected!r}; "
                f"got {dam.get(field)!r}."
            )

    for collection, id_field in _ID_FIELDS.items():
        after_docs = after.get(collection) or {}
        before_docs = before.get(collection) or {}
        for business_id, doc in after_docs.items():
            if not isinstance(doc, dict):
                raise ValueError(f"{collection}/{business_id}: each entry must hold {id_field} and versions.")
            if doc.get(id_field) != business_id:
                raise ValueError(
                    f"{collection}/{business_id}/{id_field}: must equal the collection key {business_id!r}; "
                    f"got {doc.get(id_field)!r}."
                )
            versions = doc.get("versions") or []
            _check_version_chain(collection, business_id, versions)
            committed = ((before_docs.get(business_id) or {}).get("versions")) or []
            if versions[: len(committed)] != committed:
                raise ValueError(
                    f"{collection}/{business_id}: committed versions must be kept unchanged; append a new "
                    "CORRECTED/VOID version instead of editing history."
                )
            for version in versions:
                if version.get("dam_id") != DAM_ID:
                    raise ValueError(
                        f"{collection}/{business_id}/version {version.get('version')}/dam_id: every district "
                        f"document carries {DAM_ID}; got {version.get('dam_id')!r}."
                    )

    for collection, references in _CITATION_RULES:
        for business_id, doc in (after.get(collection) or {}).items():
            if not isinstance(doc, dict):
                continue
            for version in doc.get("versions") or []:
                for id_field, version_field, target_collection in references:
                    cited_id = version.get(id_field)
                    cited_version = version.get(version_field)
                    target = (after.get(target_collection) or {}).get(cited_id)
                    held = [v.get("version") for v in ((target or {}).get("versions") or [])]
                    if not target:
                        raise ValueError(
                            f"{collection}/{business_id}/version {version.get('version')}/{id_field}: cites "
                            f"{cited_id!r}, which is not held in {target_collection}."
                        )
                    if cited_version not in held:
                        raise ValueError(
                            f"{collection}/{business_id}/version {version.get('version')}/{id_field}: cites "
                            f"{cited_id!r} version {cited_version}, but {target_collection} holds versions {held}."
                        )

    for business_id, doc in (after.get("compliance_determinations") or {}).items():
        for version in (doc.get("versions") or []):
            filing = ((after.get("inspection_filings") or {}).get(version.get("filing_id")) or {})
            filing_versions = [v for v in (filing.get("versions") or []) if v.get("version") == version.get("filing_version")]
            if filing_versions and version.get("owner_id") != filing_versions[0].get("owner_id"):
                raise ValueError(
                    f"compliance_determinations/{business_id}/version {version.get('version')}/owner_id: must match "
                    f"the cited filing owner {filing_versions[0].get('owner_id')!r}; got {version.get('owner_id')!r}."
                )


# --------------------------------------------------------------------------------------
# Tool class
# --------------------------------------------------------------------------------------

class CebollaIrrigation:
    """Dam-safety coordinator console for the Cebolla Irrigation District at Ocotillo Dam."""

    def __init__(self, config: dict):
        self.config = CebollaIrrigationState(**config)

    # ---------------------------------------------------------------- helpers

    def _today(self) -> date:
        return _parse_instant(self.config.current_time).astimezone(_DENVER).date()

    def _dam(self, dam_id: object) -> Dam:
        key = _require_text(dam_id, "dam_id")
        dam = self.config.dams.get(key)
        if dam is None:
            raise ToolError(
                "NOT_FOUND",
                f"No dam reference row exists for dam_id {key!r}; this district owns only {DAM_ID}.",
                "dam_id",
            )
        return dam

    def _next_id(
        self,
        prefix: str,
        counter_attr: str,
        collection_attr: str,
        pattern: "re.Pattern[str]",
    ) -> Tuple[str, int]:
        highest = getattr(self.config, counter_attr)
        for business_id in getattr(self.config, collection_attr).keys():
            match = pattern.match(business_id)
            if match:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        return f"{prefix}{number:04d}", number

    def _current_version(self, collection: dict, business_id: str, id_field: str):
        doc = collection.get(business_id)
        if doc is None or not doc.versions:
            raise ToolError(
                "NOT_FOUND",
                f"No {id_field} {business_id!r} is held; source the identifier from list_documents.",
                id_field,
            )
        return doc.versions[-1]

    def _held_version(self, collection: dict, business_id: str, version: int, id_field: str, version_field: str):
        doc = collection.get(business_id)
        if doc is None or not doc.versions:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"{id_field} {business_id!r} is not held by this district; the citing record cannot be accepted.",
                id_field,
            )
        for held in doc.versions:
            if held.version == version:
                if held.status == "VOID":
                    raise ToolError(
                        "MISSING_PREREQUISITE",
                        f"{id_field} {business_id!r} version {version} is VOID; cite a non-VOID version or a new "
                        "business identifier.",
                        version_field,
                    )
                return held
        raise ToolError(
            "MISSING_PREREQUISITE",
            f"{id_field} {business_id!r} version {version} is not held; {id_field} {business_id!r} holds versions "
            f"{[v.version for v in doc.versions]}.",
            version_field,
        )

    def _chain_position(
        self,
        collection: dict,
        business_id: object,
        version: object,
        prior_version: object,
        status: object,
        void_reason: object,
        id_field: str,
    ) -> Tuple[str, int, Optional[int]]:
        business = _require_text(business_id, id_field)
        number = _parse_int(version, "version", 1)
        doc = collection.get(business)
        held = [] if doc is None else doc.versions
        if any(entry.version == number for entry in held):
            raise ToolError(
                "DUPLICATE_IMPORT",
                f"{id_field} {business!r} version {number} has already been imported; no write occurred.",
                id_field,
            )
        status_value = _parse_enum(status, "status", _STATUSES)
        if status_value == "VOID":
            if not isinstance(void_reason, str) or not void_reason.strip():
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "void_reason must be a non-empty string when status is VOID.",
                    "void_reason",
                )
        elif void_reason is not None:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"void_reason must be null unless status is VOID; got {void_reason!r}.",
                "void_reason",
            )
        prior = None if prior_version is None else _parse_int(prior_version, "prior_version", 1)
        if not held:
            if number != 1:
                raise ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"{id_field} {business!r} has no earlier version here, so the first received version must be "
                    f"version 1 FINAL; got version {number}.",
                    "version",
                )
            if prior is not None:
                raise ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"{id_field} {business!r} version 1 must have prior_version null; got {prior}.",
                    "prior_version",
                )
            if status_value != "FINAL":
                raise ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"{id_field} {business!r} version 1 must be FINAL; got {status_value}.",
                    "status",
                )
            return business, number, prior
        current = held[-1]
        if current.status == "VOID":
            raise ToolError(
                "VERSION_CHAIN_INVALID",
                f"{id_field} {business!r} version {current.version} is VOID and terminal; no later version can be "
                "imported, a new business identifier is required.",
                "version",
            )
        if number != current.version + 1:
            raise ToolError(
                "VERSION_CHAIN_INVALID",
                f"{id_field} {business!r} holds version {current.version}; the next version must be "
                f"{current.version + 1}, got {number}.",
                "version",
            )
        if prior != current.version:
            raise ToolError(
                "VERSION_CHAIN_INVALID",
                f"{id_field} {business!r} version {number} must name the replaced version {current.version} in "
                f"prior_version; got {prior!r}.",
                "prior_version",
            )
        if status_value not in ("CORRECTED", "VOID"):
            raise ToolError(
                "VERSION_CHAIN_INVALID",
                f"{id_field} {business!r} version {number} must be CORRECTED or VOID; got {status_value}.",
                "status",
            )
        return business, number, prior

    @staticmethod
    def _assert_finite(payload: dict) -> None:
        """Refuse any NaN or infinite numeric value before it can be written or returned."""
        for name, value in payload.items():
            if isinstance(value, bool):
                continue
            if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"{name} must be a finite number; NaN and infinity are not accepted, got {value!r}.",
                    name,
                )

    def _append(
        self,
        collection_attr: str,
        doc_cls,
        id_field: str,
        business_id: str,
        wire,
        version,
    ) -> dict:
        payload = wire.model_dump()
        self._assert_finite(payload)
        collection = getattr(self.config, collection_attr)
        existing = collection.get(business_id)
        previous = list(existing.versions) if existing is not None else []
        collection[business_id] = doc_cls(**{id_field: business_id, "versions": previous + [wire]})
        return payload

    # ---------------------------------------------------------------- exports

    @tool
    def export_inspection_work_order(
        self,
        change_kind: Literal["ISSUE", "CORRECT", "VOID"],
        work_order_id: Optional[str] = None,
        dam_id: Optional[str] = None,
        inspection_window_start: Optional[DateStr] = None,
        inspection_window_end: Optional[DateStr] = None,
        target_pool_elevation_ft: Optional[float] = None,
        required_methods: Optional[List[str]] = None,
        owner_contact: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or void the district's periodic underwater inspection work order to Stillwater Diving.

        ISSUE requires dam_id, both inspection window dates, the target pool elevation, the required methods and
        the owner contact, and stores FINAL version 1 under a new WO-2026-NNNN identifier. CORRECT re-exports an
        existing identifier as CORRECTED with carried-forward content and retains the issue date; the dam and
        inspection type cannot change. VOID withdraws the current version with a reason.

        Args:
            change_kind: ISSUE, CORRECT or VOID.
            work_order_id: Existing identifier from list_documents; required for CORRECT and VOID.
            dam_id: State dam number NM-DS-0142; required on ISSUE.
            inspection_window_start: Scheduled start, YYYY-MM-DD in America/Denver; required on ISSUE.
            inspection_window_end: Scheduled end, YYYY-MM-DD; required on ISSUE and not before the start.
            target_pool_elevation_ft: Target pool elevation, decimal feet on NAVD88; required on ISSUE.
            required_methods: Non-empty subset of SONAR_PROFILE, UNDERWATER_VIDEO, DIVER_TACTILE.
            owner_contact: District contact text; required on ISSUE.
            void_reason: Non-empty reason; required only on VOID.

        Returns:
            The complete stored wire for the new version: work_order_id, version, prior_version, status,
            void_reason, dam_id, dam_name, inspection_type, issued_date, both window dates, target pool elevation,
            required_methods and owner_contact.
        """
        try:
            if change_kind == "ISSUE":
                return self._issue_work_order(
                    dam_id,
                    inspection_window_start,
                    inspection_window_end,
                    target_pool_elevation_ft,
                    required_methods,
                    owner_contact,
                )
            if change_kind == "CORRECT":
                return self._correct_work_order(
                    work_order_id,
                    dam_id,
                    inspection_window_start,
                    inspection_window_end,
                    target_pool_elevation_ft,
                    required_methods,
                    owner_contact,
                )
            if change_kind == "VOID":
                return self._void_work_order(work_order_id, void_reason)
            raise ToolError(
                "INVALID_ARGUMENT",
                "change_kind must be ISSUE, CORRECT or VOID.",
                "change_kind",
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    def _issue_work_order(
        self,
        dam_id: object,
        inspection_window_start: object,
        inspection_window_end: object,
        target_pool_elevation_ft: object,
        required_methods: object,
        owner_contact: object,
    ) -> dict:
        dam = self._dam(dam_id)
        start = _parse_date(inspection_window_start, "inspection_window_start")
        end = _parse_date(inspection_window_end, "inspection_window_end")
        if end < start:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"inspection_window_end ({end.isoformat()}) must not precede inspection_window_start "
                f"({start.isoformat()}).",
                "inspection_window_end",
            )
        pool = _parse_number(target_pool_elevation_ft, "target_pool_elevation_ft", 0.0)
        methods = _parse_methods(required_methods)
        contact = _require_text(owner_contact, "owner_contact")
        new_id, number = self._next_id("WO-2026-", "work_order_seq", "inspection_work_orders", _WO_PATTERN)
        issued = self._today().isoformat()
        wire = InspectionWorkOrder(
            work_order_id=new_id,
            version=1,
            prior_version=None,
            status="FINAL",
            void_reason=None,
            dam_id=dam.dam_id,
            dam_name=dam.dam_name,
            inspection_type="PERIODIC_UNDERWATER",
            issued_date=issued,
            inspection_window_start=start.isoformat(),
            inspection_window_end=end.isoformat(),
            target_pool_elevation_ft=pool,
            required_methods=methods,
            owner_contact=contact,
        )
        payload = self._append(
            "inspection_work_orders", InspectionWorkOrderDoc, "work_order_id", new_id, wire, 1
        )
        self.config.work_order_seq = number
        return payload

    def _correct_work_order(
        self,
        work_order_id: object,
        dam_id: object,
        inspection_window_start: object,
        inspection_window_end: object,
        target_pool_elevation_ft: object,
        required_methods: object,
        owner_contact: object,
    ) -> dict:
        wo_id = _require_text(work_order_id, "work_order_id")
        current = self._current_version(self.config.inspection_work_orders, wo_id, "work_order_id")
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Inspection work order {wo_id!r} version {current.version} is VOID and terminal; export a new "
                "business ID instead of correcting it.",
                "work_order_id",
            )
        if dam_id is not None and dam_id != current.dam_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Inspection work order {wo_id!r} names dam {current.dam_id!r}; a wrong dam is retired by exporting a "
                "VOID version of this identifier and issuing a new business ID.",
                "dam_id",
            )
        if inspection_window_start is None:
            start = date.fromisoformat(current.inspection_window_start)
        else:
            start = _parse_date(inspection_window_start, "inspection_window_start")
        if inspection_window_end is None:
            end = date.fromisoformat(current.inspection_window_end)
        else:
            end = _parse_date(inspection_window_end, "inspection_window_end")
        if end < start:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"inspection_window_end ({end.isoformat()}) must not precede inspection_window_start "
                f"({start.isoformat()}).",
                "inspection_window_end",
            )
        pool = (
            current.target_pool_elevation_ft
            if target_pool_elevation_ft is None
            else _parse_number(target_pool_elevation_ft, "target_pool_elevation_ft", 0.0)
        )
        methods = current.required_methods if required_methods is None else _parse_methods(required_methods)
        contact = current.owner_contact if owner_contact is None else _require_text(owner_contact, "owner_contact")
        wire = InspectionWorkOrder(
            work_order_id=wo_id,
            version=current.version + 1,
            prior_version=current.version,
            status="CORRECTED",
            void_reason=None,
            dam_id=current.dam_id,
            dam_name=current.dam_name,
            inspection_type=current.inspection_type,
            issued_date=current.issued_date,
            inspection_window_start=start.isoformat(),
            inspection_window_end=end.isoformat(),
            target_pool_elevation_ft=pool,
            required_methods=methods,
            owner_contact=contact,
        )
        return self._append(
            "inspection_work_orders", InspectionWorkOrderDoc, "work_order_id", wo_id, wire, wire.version
        )

    def _void_work_order(self, work_order_id: object, void_reason: object) -> dict:
        wo_id = _require_text(work_order_id, "work_order_id")
        reason = _require_text(void_reason, "void_reason")
        current = self._current_version(self.config.inspection_work_orders, wo_id, "work_order_id")
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Inspection work order {wo_id!r} version {current.version} is already VOID and terminal.",
                "work_order_id",
            )
        wire = InspectionWorkOrder(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "VOID",
                "void_reason": reason,
            }
        )
        return self._append(
            "inspection_work_orders", InspectionWorkOrderDoc, "work_order_id", wo_id, wire, wire.version
        )

    @tool
    def export_inspection_filing(
        self,
        change_kind: Literal["ISSUE", "VOID"],
        filing_id: Optional[str] = None,
        report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        assessment_id: Optional[str] = None,
        assessment_version: Optional[int] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue or void the district's periodic inspection filing to the Dam Safety Bureau.

        ISSUE requires the cited report and assessment to be the current non-VOID versions held here and the
        assessment to cite that same report version; it derives owner_id, filing_type, inspection_date and the
        America/Denver submitted_date and stores FINAL version 1 under a new DSF-2026-NNNN identifier. A filing
        carries only citations and dates and is never corrected in place: a wrong citation is retired by VOID
        plus a new ISSUE.

        Args:
            change_kind: ISSUE or VOID.
            filing_id: Existing identifier from list_documents; required for VOID.
            report_id: Current received underwater inspection report identifier; required on ISSUE.
            report_version: Current version of that report; required on ISSUE.
            assessment_id: Current received engineering assessment identifier; required on ISSUE.
            assessment_version: Current version of that assessment; required on ISSUE.
            void_reason: Non-empty reason; required only on VOID.

        Returns:
            The complete stored wire: filing_id, version, prior_version, status, void_reason, dam_id, owner_id,
            filing_type, the cited report and assessment identifiers with versions, inspection_date and
            submitted_date.
        """
        try:
            if change_kind == "ISSUE":
                return self._issue_filing(report_id, report_version, assessment_id, assessment_version)
            if change_kind == "VOID":
                return self._void_filing(filing_id, void_reason)
            raise ToolError(
                "INVALID_ARGUMENT",
                "change_kind must be ISSUE or VOID; a filing carries only citations and dates, so a wrong citation is "
                "retired by VOID plus a new ISSUE rather than a correction.",
                "change_kind",
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    def _issue_filing(
        self,
        report_id: object,
        report_version: object,
        assessment_id: object,
        assessment_version: object,
    ) -> dict:
        rpt_id = _require_text(report_id, "report_id")
        rpt_ver = _parse_int(report_version, "report_version", 1)
        asmt_id = _require_text(assessment_id, "assessment_id")
        asmt_ver = _parse_int(assessment_version, "assessment_version", 1)
        report_current = self._current_version(self.config.inspection_reports, rpt_id, "report_id")
        if report_current.version != rpt_ver:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Report {rpt_id!r} holds version {report_current.version} as current; cite that version, not "
                f"{rpt_ver}.",
                "report_version",
            )
        if report_current.status == "VOID":
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Report {rpt_id!r} version {rpt_ver} is VOID; a filing cannot cite withdrawn evidence.",
                "report_id",
            )
        assessment_current = self._current_version(
            self.config.engineering_assessments, asmt_id, "assessment_id"
        )
        if assessment_current.version != asmt_ver:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Assessment {asmt_id!r} holds version {assessment_current.version} as current; cite that version, "
                f"not {asmt_ver}.",
                "assessment_version",
            )
        if assessment_current.status == "VOID":
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Assessment {asmt_id!r} version {asmt_ver} is VOID; a filing cannot cite withdrawn evidence.",
                "assessment_id",
            )
        if assessment_current.report_id != rpt_id or assessment_current.report_version != rpt_ver:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Assessment {asmt_id!r} version {asmt_ver} cites report {assessment_current.report_id!r} version "
                f"{assessment_current.report_version}; a filing must cite an assessment that cites the report it "
                "cites.",
                "assessment_id",
            )
        if report_current.dam_id != DAM_ID or assessment_current.dam_id != DAM_ID:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Both the report and the assessment must concern {DAM_ID}.",
                "report_id",
            )
        dam = self._dam(DAM_ID)
        new_id, number = self._next_id("DSF-2026-", "filing_seq", "inspection_filings", _DSF_PATTERN)
        wire = InspectionFiling(
            filing_id=new_id,
            version=1,
            prior_version=None,
            status="FINAL",
            void_reason=None,
            dam_id=dam.dam_id,
            owner_id=dam.owner_id,
            filing_type="PERIODIC_INSPECTION",
            report_id=rpt_id,
            report_version=rpt_ver,
            assessment_id=asmt_id,
            assessment_version=asmt_ver,
            inspection_date=report_current.inspection_date,
            submitted_date=self._today().isoformat(),
        )
        payload = self._append("inspection_filings", InspectionFilingDoc, "filing_id", new_id, wire, 1)
        self.config.filing_seq = number
        return payload

    def _void_filing(self, filing_id: object, void_reason: object) -> dict:
        fl_id = _require_text(filing_id, "filing_id")
        reason = _require_text(void_reason, "void_reason")
        current = self._current_version(self.config.inspection_filings, fl_id, "filing_id")
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Filing {fl_id!r} version {current.version} is already VOID and terminal.",
                "filing_id",
            )
        wire = InspectionFiling(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "VOID",
                "void_reason": reason,
            }
        )
        return self._append("inspection_filings", InspectionFilingDoc, "filing_id", fl_id, wire, wire.version)

    @tool
    def export_repair_work_order(
        self,
        change_kind: Literal["ISSUE", "CORRECT", "VOID"],
        repair_order_id: Optional[str] = None,
        deficiency_id: Optional[str] = None,
        determination_id: Optional[str] = None,
        determination_version: Optional[int] = None,
        scope: Optional[Literal["PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"]] = None,
        planned_grout_holes: Optional[int] = None,
        target_grout_volume_cf: Optional[float] = None,
        mobilization_date: Optional[DateStr] = None,
        completion_deadline: Optional[DateStr] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or void the district's repair work order to Mesa Grouting.

        ISSUE requires a current received non-VOID determination of type ORDER_TO_REPAIR that names the deficiency
        and is the selected determination for it; mobilization must not precede the determination date and the
        completion deadline must not exceed its required-action due date. The pool elevation limit is derived from
        that determination. CORRECT re-exports with the same citation and scope, changing only quantities and dates.
        VOID withdraws the current version with a reason.

        Args:
            change_kind: ISSUE, CORRECT or VOID.
            repair_order_id: Existing identifier from list_documents; required for CORRECT and VOID.
            deficiency_id: Deficiency named by the order; required on ISSUE.
            determination_id: Current ORDER_TO_REPAIR determination identifier; required on ISSUE.
            determination_version: Current version of that determination; required on ISSUE.
            scope: PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR; required on ISSUE.
            planned_grout_holes: Planned hole count, integer >= 1; required on ISSUE.
            target_grout_volume_cf: Planning grout volume in decimal cubic feet, above zero; not an acceptance limit.
            mobilization_date: America/Denver mobilization date YYYY-MM-DD; required on ISSUE.
            completion_deadline: America/Denver deadline YYYY-MM-DD; required on ISSUE.
            void_reason: Non-empty reason; required only on VOID.

        Returns:
            The stored wire: repair_order_id, version, prior_version, status, void_reason, dam_id, deficiency_id,
            the cited determination version, scope, planned holes, target volume, both dates and
            pool_elevation_limit_ft.
        """
        try:
            if change_kind == "ISSUE":
                return self._issue_repair_order(
                    deficiency_id,
                    determination_id,
                    determination_version,
                    scope,
                    planned_grout_holes,
                    target_grout_volume_cf,
                    mobilization_date,
                    completion_deadline,
                )
            if change_kind == "CORRECT":
                return self._correct_repair_order(
                    repair_order_id,
                    deficiency_id,
                    determination_id,
                    determination_version,
                    scope,
                    planned_grout_holes,
                    target_grout_volume_cf,
                    mobilization_date,
                    completion_deadline,
                )
            if change_kind == "VOID":
                return self._void_repair_order(repair_order_id, void_reason)
            raise ToolError("INVALID_ARGUMENT", "change_kind must be ISSUE, CORRECT or VOID.", "change_kind")
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    def _selected_determination(self, deficiency_id: str) -> Optional[ComplianceDetermination]:
        candidates: List[ComplianceDetermination] = []
        for doc in self.config.compliance_determinations.values():
            if not doc.versions:
                continue
            current = doc.versions[-1]
            if current.status == "VOID" or current.deficiency_id != deficiency_id:
                continue
            candidates.append(current)
        if not candidates:
            return None
        candidates.sort(key=lambda d: (d.determination_date, d.version, d.determination_id))
        return candidates[-1]

    def _require_repair_authority(self, deficiency_id: str, determination_id: str, determination_version: int):
        determination = self._held_version(
            self.config.compliance_determinations,
            determination_id,
            determination_version,
            "determination_id",
            "determination_version",
        )
        if determination.dam_id != DAM_ID:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Determination {determination_id!r} concerns {determination.dam_id!r}, not {DAM_ID}.",
                "determination_id",
            )
        if determination.determination_type != "ORDER_TO_REPAIR":
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Determination {determination_id!r} version {determination_version} is "
                f"{determination.determination_type}; only ORDER_TO_REPAIR authorizes a repair work order.",
                "determination_id",
            )
        if determination.deficiency_id != deficiency_id:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Determination {determination_id!r} names deficiency {determination.deficiency_id!r}, not "
                f"{deficiency_id!r}.",
                "deficiency_id",
            )
        selected = self._selected_determination(deficiency_id)
        if selected is None or selected.determination_id != determination_id or selected.version != determination_version:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Determination {determination_id!r} version {determination_version} is not the selected current "
                f"determination for deficiency {deficiency_id!r}.",
                "determination_id",
            )
        return determination

    def _check_repair_dates(self, determination, mobilization: date, deadline: date) -> None:
        determination_date = date.fromisoformat(determination.determination_date)
        if mobilization < determination_date:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"mobilization_date ({mobilization.isoformat()}) must not precede the determination date "
                f"({determination_date.isoformat()}).",
                "mobilization_date",
            )
        if deadline < mobilization:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"completion_deadline ({deadline.isoformat()}) must not precede mobilization_date "
                f"({mobilization.isoformat()}).",
                "completion_deadline",
            )
        if determination.required_action_due_date is not None:
            due = date.fromisoformat(determination.required_action_due_date)
            if deadline > due:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"completion_deadline ({deadline.isoformat()}) must not exceed the determination's required "
                    f"action due date ({due.isoformat()}).",
                    "completion_deadline",
                )

    def _issue_repair_order(
        self,
        deficiency_id: object,
        determination_id: object,
        determination_version: object,
        scope: object,
        planned_grout_holes: object,
        target_grout_volume_cf: object,
        mobilization_date: object,
        completion_deadline: object,
    ) -> dict:
        deficiency = _require_text(deficiency_id, "deficiency_id")
        det_id = _require_text(determination_id, "determination_id")
        det_ver = _parse_int(determination_version, "determination_version", 1)
        determination = self._require_repair_authority(deficiency, det_id, det_ver)
        scope_value = _parse_enum(scope, "scope", _REPAIR_SCOPES)
        holes = _parse_int(planned_grout_holes, "planned_grout_holes", 1)
        target = _parse_number(target_grout_volume_cf, "target_grout_volume_cf", 0.0)
        if target <= 0.0:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"target_grout_volume_cf must be greater than zero; got {target}.",
                "target_grout_volume_cf",
            )
        mobilization = _parse_date(mobilization_date, "mobilization_date")
        deadline = _parse_date(completion_deadline, "completion_deadline")
        self._check_repair_dates(determination, mobilization, deadline)
        new_id, number = self._next_id("RW-2026-", "repair_order_seq", "repair_work_orders", _RW_PATTERN)
        wire = RepairWorkOrder(
            repair_order_id=new_id,
            version=1,
            prior_version=None,
            status="FINAL",
            void_reason=None,
            dam_id=DAM_ID,
            deficiency_id=deficiency,
            determination_id=det_id,
            determination_version=det_ver,
            scope=scope_value,
            planned_grout_holes=holes,
            target_grout_volume_cf=target,
            mobilization_date=mobilization.isoformat(),
            completion_deadline=deadline.isoformat(),
            pool_elevation_limit_ft=determination.pool_restriction_elevation_ft,
        )
        payload = self._append("repair_work_orders", RepairWorkOrderDoc, "repair_order_id", new_id, wire, 1)
        self.config.repair_order_seq = number
        return payload

    def _correct_repair_order(
        self,
        repair_order_id: object,
        deficiency_id: object,
        determination_id: object,
        determination_version: object,
        scope: object,
        planned_grout_holes: object,
        target_grout_volume_cf: object,
        mobilization_date: object,
        completion_deadline: object,
    ) -> dict:
        ro_id = _require_text(repair_order_id, "repair_order_id")
        current = self._current_version(self.config.repair_work_orders, ro_id, "repair_order_id")
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} version {current.version} is VOID and terminal; issue a new business ID.",
                "repair_order_id",
            )
        if deficiency_id is not None and deficiency_id != current.deficiency_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} names deficiency {current.deficiency_id!r}; a wrong deficiency subject "
                "is retired by VOID plus a new business ID.",
                "deficiency_id",
            )
        if determination_id is not None and determination_id != current.determination_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} cites determination {current.determination_id!r}; a different citation "
                "is retired by VOID plus a new business ID.",
                "determination_id",
            )
        if determination_version is not None and determination_version != current.determination_version:
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} cites determination version {current.determination_version}; a "
                "different citation is retired by VOID plus a new business ID.",
                "determination_version",
            )
        if scope is not None and scope != current.scope:
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} has scope {current.scope}; a different scope is retired by VOID plus a "
                "new business ID.",
                "scope",
            )
        determination = self._require_repair_authority(
            current.deficiency_id, current.determination_id, current.determination_version
        )
        holes = (
            current.planned_grout_holes
            if planned_grout_holes is None
            else _parse_int(planned_grout_holes, "planned_grout_holes", 1)
        )
        if target_grout_volume_cf is None:
            target = current.target_grout_volume_cf
        else:
            target = _parse_number(target_grout_volume_cf, "target_grout_volume_cf", 0.0)
            if target <= 0.0:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"target_grout_volume_cf must be greater than zero; got {target}.",
                    "target_grout_volume_cf",
                )
        mobilization = (
            date.fromisoformat(current.mobilization_date)
            if mobilization_date is None
            else _parse_date(mobilization_date, "mobilization_date")
        )
        deadline = (
            date.fromisoformat(current.completion_deadline)
            if completion_deadline is None
            else _parse_date(completion_deadline, "completion_deadline")
        )
        self._check_repair_dates(determination, mobilization, deadline)
        wire = RepairWorkOrder(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "CORRECTED",
                "void_reason": None,
                "planned_grout_holes": holes,
                "target_grout_volume_cf": target,
                "mobilization_date": mobilization.isoformat(),
                "completion_deadline": deadline.isoformat(),
                "pool_elevation_limit_ft": determination.pool_restriction_elevation_ft,
            }
        )
        return self._append("repair_work_orders", RepairWorkOrderDoc, "repair_order_id", ro_id, wire, wire.version)

    def _void_repair_order(self, repair_order_id: object, void_reason: object) -> dict:
        ro_id = _require_text(repair_order_id, "repair_order_id")
        reason = _require_text(void_reason, "void_reason")
        current = self._current_version(self.config.repair_work_orders, ro_id, "repair_order_id")
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Repair work order {ro_id!r} version {current.version} is already VOID and terminal.",
                "repair_order_id",
            )
        wire = RepairWorkOrder(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "VOID",
                "void_reason": reason,
            }
        )
        return self._append("repair_work_orders", RepairWorkOrderDoc, "repair_order_id", ro_id, wire, wire.version)

    @tool
    def export_verification_request(
        self,
        change_kind: Literal["ISSUE", "CORRECT", "VOID"],
        verification_request_id: Optional[str] = None,
        deficiency_id: Optional[str] = None,
        completion_id: Optional[str] = None,
        completion_version: Optional[int] = None,
        determination_id: Optional[str] = None,
        determination_version: Optional[int] = None,
        requested_verification_date: Optional[DateStr] = None,
        requested_scope: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or void the district's request that Cottonwood Engineering verify a completed repair.

        ISSUE requires the cited completion to be the current non-VOID version held here whose work end date has
        arrived, whose cited repair order is still current and names the same deficiency and determination, and a
        current non-VOID ORDER_TO_REPAIR determination for that deficiency. The requested date must not precede the
        work end date or today in America/Denver. CORRECT may change only the scope text or a future-dated
        requested date. VOID withdraws the current version with a reason.

        Args:
            change_kind: ISSUE, CORRECT or VOID.
            verification_request_id: Existing identifier from list_documents; required for CORRECT and VOID.
            deficiency_id: Deficiency to verify; required on ISSUE.
            completion_id: Current received repair completion identifier; required on ISSUE.
            completion_version: Current version of that completion; required on ISSUE.
            determination_id: Current ORDER_TO_REPAIR determination identifier; required on ISSUE.
            determination_version: Current version of that determination; required on ISSUE.
            requested_verification_date: Requested date YYYY-MM-DD in America/Denver; required on ISSUE.
            requested_scope: Verification scope text; required on ISSUE.
            void_reason: Non-empty reason; required only on VOID.

        Returns:
            The complete stored wire: verification_request_id, version, prior_version, status, void_reason, dam_id,
            deficiency_id, the cited completion and determination with versions, requested_verification_date and
            requested_scope.
        """
        try:
            if change_kind == "ISSUE":
                return self._issue_verification_request(
                    deficiency_id,
                    completion_id,
                    completion_version,
                    determination_id,
                    determination_version,
                    requested_verification_date,
                    requested_scope,
                )
            if change_kind == "CORRECT":
                return self._correct_verification_request(
                    verification_request_id,
                    deficiency_id,
                    completion_id,
                    completion_version,
                    determination_id,
                    determination_version,
                    requested_verification_date,
                    requested_scope,
                )
            if change_kind == "VOID":
                return self._void_verification_request(verification_request_id, void_reason)
            raise ToolError("INVALID_ARGUMENT", "change_kind must be ISSUE, CORRECT or VOID.", "change_kind")
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    def _require_verifiable_completion(self, completion_id: str, completion_version: int) -> RepairCompletion:
        completion = self._held_version(
            self.config.repair_completions,
            completion_id,
            completion_version,
            "completion_id",
            "completion_version",
        )
        current = self.config.repair_completions[completion_id].versions[-1]
        if current.version != completion_version:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair completion {completion_id!r} holds version {current.version} as current; cite that version, "
                f"not {completion_version}.",
                "completion_version",
            )
        if completion.dam_id != DAM_ID:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair completion {completion_id!r} concerns {completion.dam_id!r}, not {DAM_ID}.",
                "completion_id",
            )
        order = self._current_version(
            self.config.repair_work_orders, completion.repair_order_id, "repair_order_id"
        )
        if order.status == "VOID":
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair completion {completion_id!r} cites repair work order {completion.repair_order_id!r}, whose "
                "current version is VOID; no verification can be requested against a withdrawn order.",
                "completion_id",
            )
        if order.version != completion.repair_order_version:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair completion {completion_id!r} cites repair work order {completion.repair_order_id!r} version "
                f"{completion.repair_order_version}, but version {order.version} is current; the completion is not "
                "against the active order.",
                "completion_id",
            )
        if date.fromisoformat(completion.work_end_date) > self._today():
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair completion {completion_id!r} reports work ending {completion.work_end_date}, which has not "
                f"yet arrived in America/Denver ({self._today().isoformat()}); the district accepts a completion only "
                "after the work is physically finished.",
                "completion_id",
            )
        return completion

    def _require_verification_authority(
        self, deficiency_id: str, determination_id: str, determination_version: int, completion: RepairCompletion
    ) -> ComplianceDetermination:
        determination = self._require_repair_authority(deficiency_id, determination_id, determination_version)
        if completion.repair_order_id != "" and (
            determination.determination_id != determination_id or determination.version != determination_version
        ):  # pragma: no cover - defensive
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Determination {determination_id!r} version {determination_version} is not the cited order authority.",
                "determination_id",
            )
        return determination

    def _check_requested_date(
        self, requested: date, completion: RepairCompletion, enforce_today: bool
    ) -> None:
        work_end = date.fromisoformat(completion.work_end_date)
        if requested < work_end:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"requested_verification_date ({requested.isoformat()}) must not precede the completion's work end "
                f"date ({work_end.isoformat()}).",
                "requested_verification_date",
            )
        today = self._today()
        if enforce_today and requested < today:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"requested_verification_date ({requested.isoformat()}) must not precede today in America/Denver "
                f"({today.isoformat()}); only a correction that carries the unchanged earlier date forward may keep "
                "a past date.",
                "requested_verification_date",
            )

    def _issue_verification_request(
        self,
        deficiency_id: object,
        completion_id: object,
        completion_version: object,
        determination_id: object,
        determination_version: object,
        requested_verification_date: object,
        requested_scope: object,
    ) -> dict:
        deficiency = _require_text(deficiency_id, "deficiency_id")
        comp_id = _require_text(completion_id, "completion_id")
        comp_ver = _parse_int(completion_version, "completion_version", 1)
        det_id = _require_text(determination_id, "determination_id")
        det_ver = _parse_int(determination_version, "determination_version", 1)
        completion = self._require_verifiable_completion(comp_id, comp_ver)
        order = self._current_version(
            self.config.repair_work_orders, completion.repair_order_id, "repair_order_id"
        )
        if order.deficiency_id != deficiency:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair work order {order.repair_order_id!r} behind completion {comp_id!r} names deficiency "
                f"{order.deficiency_id!r}, not {deficiency!r}.",
                "deficiency_id",
            )
        if order.determination_id != det_id or order.determination_version != det_ver:
            raise ToolError(
                "MISSING_PREREQUISITE",
                f"Repair work order {order.repair_order_id!r} cites determination {order.determination_id!r} version "
                f"{order.determination_version}; the verification request must cite the same authority.",
                "determination_id",
            )
        self._require_verification_authority(deficiency, det_id, det_ver, completion)
        requested = _parse_date(requested_verification_date, "requested_verification_date")
        self._check_requested_date(requested, completion, enforce_today=True)
        scope_text = _require_text(requested_scope, "requested_scope")
        new_id, number = self._next_id(
            "VR-2026-", "verification_request_seq", "verification_requests", _VR_PATTERN
        )
        wire = VerificationRequest(
            verification_request_id=new_id,
            version=1,
            prior_version=None,
            status="FINAL",
            void_reason=None,
            dam_id=DAM_ID,
            deficiency_id=deficiency,
            completion_id=comp_id,
            completion_version=comp_ver,
            determination_id=det_id,
            determination_version=det_ver,
            requested_verification_date=requested.isoformat(),
            requested_scope=scope_text,
        )
        payload = self._append(
            "verification_requests", VerificationRequestDoc, "verification_request_id", new_id, wire, 1
        )
        self.config.verification_request_seq = number
        return payload

    def _correct_verification_request(
        self,
        verification_request_id: object,
        deficiency_id: object,
        completion_id: object,
        completion_version: object,
        determination_id: object,
        determination_version: object,
        requested_verification_date: object,
        requested_scope: object,
    ) -> dict:
        vr_id = _require_text(verification_request_id, "verification_request_id")
        current = self._current_version(
            self.config.verification_requests, vr_id, "verification_request_id"
        )
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} version {current.version} is VOID and terminal; issue a new business "
                "ID instead.",
                "verification_request_id",
            )
        if deficiency_id is not None and deficiency_id != current.deficiency_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} concerns deficiency {current.deficiency_id!r}; a wrong deficiency "
                "subject is retired by VOID plus a new business ID.",
                "deficiency_id",
            )
        if completion_id is not None and completion_id != current.completion_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} cites completion {current.completion_id!r}; a different citation is "
                "retired by VOID plus a new business ID.",
                "completion_id",
            )
        if completion_version is not None and completion_version != current.completion_version:
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} cites completion version {current.completion_version}; a different "
                "citation is retired by VOID plus a new business ID.",
                "completion_version",
            )
        if determination_id is not None and determination_id != current.determination_id:
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} cites determination {current.determination_id!r}; a different "
                "citation is retired by VOID plus a new business ID.",
                "determination_id",
            )
        if determination_version is not None and determination_version != current.determination_version:
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} cites determination version {current.determination_version}; a "
                "different citation is retired by VOID plus a new business ID.",
                "determination_version",
            )
        completion = self._require_verifiable_completion(current.completion_id, current.completion_version)
        self._require_verification_authority(
            current.deficiency_id, current.determination_id, current.determination_version, completion
        )
        if requested_verification_date is None:
            requested = date.fromisoformat(current.requested_verification_date)
            changed = False
        else:
            requested = _parse_date(requested_verification_date, "requested_verification_date")
            changed = requested.isoformat() != current.requested_verification_date
        self._check_requested_date(requested, completion, enforce_today=changed)
        scope_text = current.requested_scope if requested_scope is None else _require_text(requested_scope, "requested_scope")
        wire = VerificationRequest(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "CORRECTED",
                "void_reason": None,
                "requested_verification_date": requested.isoformat(),
                "requested_scope": scope_text,
            }
        )
        return self._append(
            "verification_requests", VerificationRequestDoc, "verification_request_id", vr_id, wire, wire.version
        )

    def _void_verification_request(self, verification_request_id: object, void_reason: object) -> dict:
        vr_id = _require_text(verification_request_id, "verification_request_id")
        reason = _require_text(void_reason, "void_reason")
        current = self._current_version(
            self.config.verification_requests, vr_id, "verification_request_id"
        )
        if current.status == "VOID":
            raise ToolError(
                "INVALID_CHANGE",
                f"Verification request {vr_id!r} version {current.version} is already VOID and terminal.",
                "verification_request_id",
            )
        wire = VerificationRequest(
            **{
                **current.model_dump(),
                "version": current.version + 1,
                "prior_version": current.version,
                "status": "VOID",
                "void_reason": reason,
            }
        )
        return self._append(
            "verification_requests", VerificationRequestDoc, "verification_request_id", vr_id, wire, wire.version
        )

    # ---------------------------------------------------------------- imports

    @tool
    def import_inspection_report(
        self,
        report_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        work_order_id: str,
        work_order_version: int,
        dam_id: str,
        inspection_date: DateStr,
        pool_elevation_ft: float,
        visibility_ft: float,
        findings: List[Dict[str, Union[str, int]]],
        deficiency_recommended: bool,
        report_date: DateStr,
        prepared_by: str,
    ) -> dict:
        """Receive a Stillwater Diving underwater inspection report wire and store the version verbatim.

        The cited work order and version must already be held here and must not be VOID, dam_id must match it, the
        inspection date must not precede the work order issue date, and the report date must be on or after the
        inspection date and no later than today in America/Denver. The first version of a business ID must be
        FINAL version 1; later versions must be CORRECTED or VOID, increment by one and name the replaced version.
        An exact duplicate of a held business ID and version is refused without any write.

        Args:
            report_id: Business identifier UW-2026-NNNN.
            version: Integer >= 1 counting versions of this business ID.
            prior_version: Null on version 1, otherwise the replaced version.
            status: FINAL, CORRECTED or VOID.
            void_reason: Null unless status is VOID, then a non-empty reason.
            work_order_id: Cited inspection work order identifier from export_inspection_work_order.
            work_order_version: Cited work order version.
            dam_id: State dam number NM-DS-0142.
            inspection_date: Dive inspection date, YYYY-MM-DD in America/Denver.
            pool_elevation_ft: Pool elevation during the dive, decimal feet on NAVD88.
            visibility_ft: Underwater visibility in decimal feet.
            findings: Array of objects with finding_code, station, description and condition_rating 1-5.
            deficiency_recommended: Dive firm recommendation flag.
            report_date: Report date, YYYY-MM-DD in America/Denver.
            prepared_by: Preparer text.

        Returns:
            The stored wire with every received key and value, including version, status, the cited work order
            version, inspection date, pool elevation, visibility, findings, recommendation flag and report date.
        """
        try:
            business, number, prior = self._chain_position(
                self.config.inspection_reports,
                report_id,
                version,
                prior_version,
                status,
                void_reason,
                "report_id",
            )
            wo_id = _require_text(work_order_id, "work_order_id")
            wo_ver = _parse_int(work_order_version, "work_order_version", 1)
            work_order = self._held_version(
                self.config.inspection_work_orders, wo_id, wo_ver, "work_order_id", "work_order_version"
            )
            dam = self._dam(dam_id)
            if dam.dam_id != work_order.dam_id:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"dam_id {dam.dam_id!r} does not match work order {wo_id!r}, which concerns "
                    f"{work_order.dam_id!r}.",
                    "dam_id",
                )
            inspected = _parse_date(inspection_date, "inspection_date")
            issued = date.fromisoformat(work_order.issued_date)
            if inspected < issued:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"inspection_date ({inspected.isoformat()}) must not precede the work order issued_date "
                    f"({issued.isoformat()}).",
                    "inspection_date",
                )
            pool = _parse_number(pool_elevation_ft, "pool_elevation_ft", 0.0)
            visibility = _parse_number(visibility_ft, "visibility_ft", 0.0)
            parsed_findings = _parse_findings(findings)
            recommended = _parse_bool(deficiency_recommended, "deficiency_recommended")
            reported = _parse_date(report_date, "report_date")
            if reported < inspected:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"report_date ({reported.isoformat()}) must be on or after inspection_date "
                    f"({inspected.isoformat()}).",
                    "report_date",
                )
            today = self._today()
            if reported > today:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"report_date ({reported.isoformat()}) cannot be later than the district's current date "
                    f"({today.isoformat()}) in America/Denver.",
                    "report_date",
                )
            preparer = _require_text(prepared_by, "prepared_by")
            wire = UnderwaterInspectionReport(
                report_id=business,
                version=number,
                prior_version=prior,
                status=status,
                void_reason=void_reason,
                work_order_id=wo_id,
                work_order_version=wo_ver,
                dam_id=dam.dam_id,
                inspection_date=inspected.isoformat(),
                pool_elevation_ft=pool,
                visibility_ft=visibility,
                findings=[FindingItem(**item) for item in parsed_findings],
                deficiency_recommended=recommended,
                report_date=reported.isoformat(),
                prepared_by=preparer,
            )
            return self._append(
                "inspection_reports", InspectionReportDoc, "report_id", business, wire, number
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def import_engineering_assessment(
        self,
        assessment_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        report_id: str,
        report_version: int,
        deficiency_id: str,
        deficiency_rating: int,
        potential_failure_mode: str,
        recommended_action: Literal["MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"],
        required_action_by: DateStr,
        interim_pool_restriction_ft: Optional[float],
        assessment_date: DateStr,
    ) -> dict:
        """Receive a Cottonwood Engineering assessment wire and store the version verbatim.

        The cited report and version must already be held here and must not be VOID, dam_id must match it, and the
        assessment date must be on or after the cited report date and no later than today in America/Denver.
        Version-chain rules match the other import tools; an exact duplicate business ID and version is refused
        without any write.

        Args:
            assessment_id: Business identifier EA-2026-NNNN.
            version: Integer >= 1 counting versions of this business ID.
            prior_version: Null on version 1, otherwise the replaced version.
            status: FINAL, CORRECTED or VOID.
            void_reason: Null unless status is VOID, then a non-empty reason.
            dam_id: State dam number NM-DS-0142.
            report_id: Cited underwater inspection report identifier held here.
            report_version: Cited report version.
            deficiency_id: Engineer-assigned deficiency identifier.
            deficiency_rating: Integer 1-5.
            potential_failure_mode: Engineer failure-mode text.
            recommended_action: MONITOR, PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR.
            required_action_by: Action-required-by date, YYYY-MM-DD in America/Denver.
            interim_pool_restriction_ft: Interim pool restriction in decimal feet on NAVD88, or null for none.
            assessment_date: Assessment date, YYYY-MM-DD in America/Denver.

        Returns:
            The stored wire with every received key and value, including the cited report version, deficiency
            identifier and rating, failure mode, recommended action, due date, interim restriction and date.
        """
        try:
            business, number, prior = self._chain_position(
                self.config.engineering_assessments,
                assessment_id,
                version,
                prior_version,
                status,
                void_reason,
                "assessment_id",
            )
            rpt_id = _require_text(report_id, "report_id")
            rpt_ver = _parse_int(report_version, "report_version", 1)
            report = self._held_version(
                self.config.inspection_reports, rpt_id, rpt_ver, "report_id", "report_version"
            )
            dam = self._dam(dam_id)
            if dam.dam_id != report.dam_id:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"dam_id {dam.dam_id!r} does not match report {rpt_id!r}, which concerns {report.dam_id!r}.",
                    "dam_id",
                )
            deficiency = _require_text(deficiency_id, "deficiency_id")
            rating = _parse_int(deficiency_rating, "deficiency_rating", 1, 5)
            failure_mode = _require_text(potential_failure_mode, "potential_failure_mode")
            action = _parse_enum(recommended_action, "recommended_action", _RECOMMENDED_ACTIONS)
            required_by = _parse_date(required_action_by, "required_action_by")
            interim = _parse_opt_number(interim_pool_restriction_ft, "interim_pool_restriction_ft", 0.0)
            assessed = _parse_date(assessment_date, "assessment_date")
            reported = date.fromisoformat(report.report_date)
            if assessed < reported:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"assessment_date ({assessed.isoformat()}) must be on or after the cited report_date "
                    f"({reported.isoformat()}).",
                    "assessment_date",
                )
            today = self._today()
            if assessed > today:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"assessment_date ({assessed.isoformat()}) cannot be later than the district's current date "
                    f"({today.isoformat()}) in America/Denver.",
                    "assessment_date",
                )
            wire = EngineeringAssessment(
                assessment_id=business,
                version=number,
                prior_version=prior,
                status=status,
                void_reason=void_reason,
                dam_id=dam.dam_id,
                report_id=rpt_id,
                report_version=rpt_ver,
                deficiency_id=deficiency,
                deficiency_rating=rating,
                potential_failure_mode=failure_mode,
                recommended_action=action,
                required_action_by=required_by.isoformat(),
                interim_pool_restriction_ft=interim,
                assessment_date=assessed.isoformat(),
            )
            return self._append(
                "engineering_assessments", EngineeringAssessmentDoc, "assessment_id", business, wire, number
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def import_compliance_determination(
        self,
        determination_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        owner_id: str,
        filing_id: str,
        filing_version: int,
        deficiency_id: Optional[str],
        determination_type: Literal["ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR", "DEFICIENCY_CLOSED"],
        required_action: Optional[str],
        required_action_due_date: Optional[DateStr],
        pool_restriction_elevation_ft: Optional[float],
        determination_date: DateStr,
    ) -> dict:
        """Receive a Dam Safety Bureau compliance determination wire and store the version verbatim.

        The cited filing and version must already be held here and must not be VOID, and dam_id and owner_id must
        match that filing. The determination date must be on or after the filing submitted date and no later than
        today in America/Denver. deficiency_id may be null only on an ACCEPTED determination, and required_action
        and its due date must be null for ACCEPTED and DEFICIENCY_CLOSED. Version-chain rules match the other import
        tools; an exact duplicate business ID and version is refused without any write.

        Args:
            determination_id: Business identifier DSD-2026-NNNN.
            version: Integer >= 1 counting versions of this business ID.
            prior_version: Null on version 1, otherwise the replaced version.
            status: FINAL, CORRECTED or VOID.
            void_reason: Null unless status is VOID, then a non-empty reason.
            dam_id: State dam number NM-DS-0142.
            owner_id: Owner identifier OID-014.
            filing_id: Cited district inspection filing identifier.
            filing_version: Cited filing version.
            deficiency_id: Deficiency identifier; null only on ACCEPTED with no deficiency.
            determination_type: ACCEPTED, NOTICE_OF_DEFICIENCY, ORDER_TO_REPAIR or DEFICIENCY_CLOSED.
            required_action: Required action text; null for ACCEPTED and DEFICIENCY_CLOSED.
            required_action_due_date: Due date YYYY-MM-DD; null for ACCEPTED and DEFICIENCY_CLOSED.
            pool_restriction_elevation_ft: Restriction elevation in decimal feet on NAVD88, or null for none.
            determination_date: Determination date, YYYY-MM-DD in America/Denver.

        Returns:
            The stored wire with every received key and value, including the cited filing version, deficiency
            identifier, determination type, required action and due date, pool restriction and date.
        """
        try:
            business, number, prior = self._chain_position(
                self.config.compliance_determinations,
                determination_id,
                version,
                prior_version,
                status,
                void_reason,
                "determination_id",
            )
            fl_id = _require_text(filing_id, "filing_id")
            fl_ver = _parse_int(filing_version, "filing_version", 1)
            filing = self._held_version(
                self.config.inspection_filings, fl_id, fl_ver, "filing_id", "filing_version"
            )
            dam = self._dam(dam_id)
            owner = _require_text(owner_id, "owner_id")
            if dam.dam_id != filing.dam_id:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"dam_id {dam.dam_id!r} does not match filing {fl_id!r}, which concerns {filing.dam_id!r}.",
                    "dam_id",
                )
            if owner != filing.owner_id:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"owner_id {owner!r} does not match filing {fl_id!r}, which names owner {filing.owner_id!r}.",
                    "owner_id",
                )
            determination_type_value = _parse_enum(
                determination_type, "determination_type", _DETERMINATION_TYPES
            )
            deficiency = _parse_opt_text(deficiency_id, "deficiency_id")
            if determination_type_value != "ACCEPTED" and deficiency is None:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"deficiency_id may be null only on an ACCEPTED determination; {determination_type_value} must "
                    "name a deficiency.",
                    "deficiency_id",
                )
            action = _parse_opt_text(required_action, "required_action")
            due_text = (
                None
                if required_action_due_date is None
                else _parse_date(required_action_due_date, "required_action_due_date").isoformat()
            )
            if determination_type_value in ("ACCEPTED", "DEFICIENCY_CLOSED") and (
                action is not None or due_text is not None
            ):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"required_action and required_action_due_date must both be null for "
                    f"{determination_type_value} determinations.",
                    "required_action",
                )
            restriction = _parse_opt_number(
                pool_restriction_elevation_ft, "pool_restriction_elevation_ft", 0.0
            )
            determined = _parse_date(determination_date, "determination_date")
            submitted = date.fromisoformat(filing.submitted_date)
            if determined < submitted:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"determination_date ({determined.isoformat()}) must be on or after the filing submitted_date "
                    f"({submitted.isoformat()}).",
                    "determination_date",
                )
            today = self._today()
            if determined > today:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"determination_date ({determined.isoformat()}) cannot be later than the district's current date "
                    f"({today.isoformat()}) in America/Denver.",
                    "determination_date",
                )
            wire = ComplianceDetermination(
                determination_id=business,
                version=number,
                prior_version=prior,
                status=status,
                void_reason=void_reason,
                dam_id=dam.dam_id,
                owner_id=owner,
                filing_id=fl_id,
                filing_version=fl_ver,
                deficiency_id=deficiency,
                determination_type=determination_type_value,
                required_action=action,
                required_action_due_date=due_text,
                pool_restriction_elevation_ft=restriction,
                determination_date=determined.isoformat(),
            )
            return self._append(
                "compliance_determinations",
                ComplianceDeterminationDoc,
                "determination_id",
                business,
                wire,
                number,
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def import_repair_completion(
        self,
        completion_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        repair_order_id: str,
        repair_order_version: int,
        dam_id: str,
        work_start_date: DateStr,
        work_end_date: DateStr,
        grout_holes_drilled: int,
        grout_volume_cf: float,
        max_injection_pressure_psi: int,
        refusal_criteria_met: bool,
        seepage_after_gpm: float,
        notes: str,
    ) -> dict:
        """Receive a Mesa Grouting repair completion wire once the work is physically finished.

        The cited repair order and version must already be held here and must not be VOID, and dam_id must match
        it. Work must start no earlier than that order's mobilization date and end on or after the start date and
        no later than today in America/Denver, so a completion is accepted only after the work is finished. A late
        finish relative to the deadline and a grout volume above the planning target are both accepted and
        retained. Version-chain rules match the other import tools; an exact duplicate is refused without a write.

        Args:
            completion_id: Business identifier RC-2026-NNNN.
            version: Integer >= 1 counting versions of this business ID.
            prior_version: Null on version 1, otherwise the replaced version.
            status: FINAL, CORRECTED or VOID.
            void_reason: Null unless status is VOID, then a non-empty reason.
            repair_order_id: Cited repair work order identifier from export_repair_work_order.
            repair_order_version: Cited repair order version.
            dam_id: State dam number NM-DS-0142.
            work_start_date: Work start date, YYYY-MM-DD in America/Denver.
            work_end_date: Work end date, YYYY-MM-DD in America/Denver; not later than today.
            grout_holes_drilled: Actual drilled hole count.
            grout_volume_cf: Actual grout volume in decimal cubic feet.
            max_injection_pressure_psi: Maximum injection pressure in integer psi.
            refusal_criteria_met: Contractor-reported refusal status.
            seepage_after_gpm: Post-work seepage in decimal gallons per minute.
            notes: Contractor notes text, retained verbatim.

        Returns:
            The stored wire with every received key and value, including the cited repair order version, work dates,
            drilled holes, grout volume, injection pressure, refusal flag, post-work seepage and notes.
        """
        try:
            business, number, prior = self._chain_position(
                self.config.repair_completions,
                completion_id,
                version,
                prior_version,
                status,
                void_reason,
                "completion_id",
            )
            ro_id = _require_text(repair_order_id, "repair_order_id")
            ro_ver = _parse_int(repair_order_version, "repair_order_version", 1)
            order = self._held_version(
                self.config.repair_work_orders, ro_id, ro_ver, "repair_order_id", "repair_order_version"
            )
            dam = self._dam(dam_id)
            if dam.dam_id != order.dam_id:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"dam_id {dam.dam_id!r} does not match repair work order {ro_id!r}, which concerns "
                    f"{order.dam_id!r}.",
                    "dam_id",
                )
            started = _parse_date(work_start_date, "work_start_date")
            ended = _parse_date(work_end_date, "work_end_date")
            mobilized = date.fromisoformat(order.mobilization_date)
            if started < mobilized:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"work_start_date ({started.isoformat()}) must not precede the repair order mobilization_date "
                    f"({mobilized.isoformat()}).",
                    "work_start_date",
                )
            if ended < started:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"work_end_date ({ended.isoformat()}) must be on or after work_start_date "
                    f"({started.isoformat()}).",
                    "work_end_date",
                )
            today = self._today()
            if ended > today:
                raise ToolError(
                    "MISSING_PREREQUISITE",
                    f"work_end_date ({ended.isoformat()}) has not yet arrived in America/Denver "
                    f"({today.isoformat()}); the district accepts a completion only after the work is physically "
                    "finished.",
                    "work_end_date",
                )
            holes = _parse_int(grout_holes_drilled, "grout_holes_drilled", 0)
            volume = _parse_number(grout_volume_cf, "grout_volume_cf", 0.0)
            pressure = _parse_int(max_injection_pressure_psi, "max_injection_pressure_psi", 0)
            refusal = _parse_bool(refusal_criteria_met, "refusal_criteria_met")
            seepage = _parse_number(seepage_after_gpm, "seepage_after_gpm", 0.0)
            if not isinstance(notes, str):
                raise ToolError("INVALID_ARGUMENT", f"notes must be a string; got {notes!r}.", "notes")
            note_text = notes
            wire = RepairCompletion(
                completion_id=business,
                version=number,
                prior_version=prior,
                status=status,
                void_reason=void_reason,
                repair_order_id=ro_id,
                repair_order_version=ro_ver,
                dam_id=dam.dam_id,
                work_start_date=started.isoformat(),
                work_end_date=ended.isoformat(),
                grout_holes_drilled=holes,
                grout_volume_cf=volume,
                max_injection_pressure_psi=pressure,
                refusal_criteria_met=refusal,
                seepage_after_gpm=seepage,
                notes=note_text,
            )
            return self._append(
                "repair_completions", RepairCompletionDoc, "completion_id", business, wire, number
            )
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    # ---------------------------------------------------------------- reads

    @tool
    def list_documents(
        self,
        document_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List current business IDs and statuses for produced and received documents.

        Returns one row per business identifier for the requested document type, or for all eight types when
        omitted. Withdrawn business identifiers stay listed because every version remains readable. Rows are
        ordered by document type then business identifier and paginated with limit and offset.

        Args:
            document_type: Optional filter: inspection_work_order, underwater_inspection_report,
                engineering_assessment, inspection_filing, compliance_determination, repair_work_order,
                repair_completion or verification_request.
            limit: Maximum rows to return; default 50.
            offset: Zero-based row offset; default 0.

        Returns:
            documents (rows with document_type, business_id, current_version, current_status, dam_id), plus the
            echoed limit and offset and the total row count before pagination.
        """
        try:
            page_limit = _parse_int(limit, "limit", 1)
            page_offset = _parse_int(offset, "offset", 0)
            if document_type is None:
                types = sorted(_DOCUMENT_TYPES)
            else:
                if document_type not in _DOCUMENT_TYPES:
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        "document_type must be one of " + ", ".join(sorted(_DOCUMENT_TYPES)) + ".",
                        "document_type",
                    )
                types = [document_type]
            rows: List[dict] = []
            for doc_type in types:
                collection_attr, _ = _DOCUMENT_TYPES[doc_type]
                collection = getattr(self.config, collection_attr)
                for business_id in sorted(collection):
                    doc = collection[business_id]
                    if not doc.versions:
                        continue
                    current = doc.versions[-1]
                    rows.append(
                        {
                            "document_type": doc_type,
                            "business_id": business_id,
                            "current_version": current.version,
                            "current_status": current.status,
                            "dam_id": getattr(current, "dam_id", None),
                        }
                    )
            rows.sort(key=lambda row: (row["document_type"], row["business_id"]))
            return {
                "documents": rows[page_offset : page_offset + page_limit],
                "limit": page_limit,
                "offset": page_offset,
                "total": len(rows),
            }
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def get_document(self, document_type: str, business_id: str) -> dict:
        """Read every stored version of one business document and flag citation mismatches.

        Returns the highest stored version as current, every version as a complete wire object in ascending
        version order, and citation_mismatches for the current version: peer or district records that cite an
        upstream version which is missing, withdrawn or no longer current stay readable and are flagged rather than
        rewritten.

        Args:
            document_type: One of inspection_work_order, underwater_inspection_report, engineering_assessment,
                inspection_filing, compliance_determination, repair_work_order, repair_completion or
                verification_request.
            business_id: Business identifier from list_documents or a prior export or import.

        Returns:
            document_type, business_id, current_version, current_status, versions (complete wire objects) and
            citation_mismatches (cited_document_type, cited_id, cited_version, current_version, reason).
        """
        try:
            if document_type not in _DOCUMENT_TYPES:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "document_type must be one of " + ", ".join(sorted(_DOCUMENT_TYPES)) + ".",
                    "document_type",
                )
            key = _require_text(business_id, "business_id")
            collection_attr, id_field = _DOCUMENT_TYPES[document_type]
            collection = getattr(self.config, collection_attr)
            doc = collection.get(key)
            if doc is None or not doc.versions:
                raise ToolError(
                    "NOT_FOUND",
                    f"No {document_type} with {id_field} {key!r} is held; discover identifiers with list_documents.",
                    "business_id",
                )
            versions = sorted(doc.versions, key=lambda entry: entry.version)
            current = versions[-1]
            return {
                "document_type": document_type,
                "business_id": key,
                "current_version": current.version,
                "current_status": current.status,
                "versions": [entry.model_dump() for entry in versions],
                "citation_mismatches": self._citation_mismatches(document_type, current),
            }
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    def _citation_mismatches(self, document_type: str, current) -> List[dict]:
        references: List[Tuple[str, str, int]] = []
        if document_type == "underwater_inspection_report":
            references.append(("inspection_work_order", current.work_order_id, current.work_order_version))
        elif document_type == "engineering_assessment":
            references.append(
                ("underwater_inspection_report", current.report_id, current.report_version)
            )
        elif document_type == "inspection_filing":
            references.append(("underwater_inspection_report", current.report_id, current.report_version))
            references.append(("engineering_assessment", current.assessment_id, current.assessment_version))
        elif document_type == "compliance_determination":
            references.append(("inspection_filing", current.filing_id, current.filing_version))
        elif document_type == "repair_work_order":
            references.append(
                ("compliance_determination", current.determination_id, current.determination_version)
            )
        elif document_type == "repair_completion":
            references.append(("repair_work_order", current.repair_order_id, current.repair_order_version))
        elif document_type == "verification_request":
            references.append(("repair_completion", current.completion_id, current.completion_version))
            references.append(
                ("compliance_determination", current.determination_id, current.determination_version)
            )
        mismatches: List[dict] = []
        for cited_type, cited_id, cited_version in references:
            collection_attr, _ = _DOCUMENT_TYPES[cited_type]
            collection = getattr(self.config, collection_attr)
            target = collection.get(cited_id)
            entry = {
                "cited_document_type": cited_type,
                "cited_id": cited_id,
                "cited_version": cited_version,
                "current_version": None,
                "reason": None,
            }
            if target is None or not target.versions:
                entry["reason"] = "MISSING"
                mismatches.append(entry)
                continue
            latest = target.versions[-1]
            entry["current_version"] = latest.version
            held = next((v for v in target.versions if v.version == cited_version), None)
            if held is None:
                entry["reason"] = "VERSION_NOT_HELD"
                mismatches.append(entry)
                continue
            if held.status == "VOID":
                entry["reason"] = "CITED_VERSION_VOID"
                mismatches.append(entry)
                continue
            if latest.version != cited_version:
                entry["reason"] = "SUPERSEDED"
                mismatches.append(entry)
                continue
        return mismatches

    @tool
    def get_dam(self, dam_id: str) -> dict:
        """Read the district's fixed Ocotillo Dam and outlet-gate reference record.

        Args:
            dam_id: State dam number; this district owns only NM-DS-0142.

        Returns:
            The single dam row: dam_id, dam_name, owner_id, owner_name, hazard_class, size_class, dam_type,
            year_completed, height_ft, length_ft, spillway_type, spillway_crest_elevation_ft,
            normal_pool_elevation_ft, datum and outlet_gates.
        """
        try:
            return self._dam(dam_id).model_dump()
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def get_rule_curve(self, dam_id: str) -> dict:
        """Read the district's seasonal pool-target rule curve.

        Args:
            dam_id: State dam number; this district owns only NM-DS-0142.

        Returns:
            dam_id, datum and points, each with period_start, period_end (America/Denver calendar dates) and
            target_pool_elevation_ft on NAVD88.
        """
        try:
            dam = self._dam(dam_id)
            curve = self.config.rule_curves.get(dam.dam_id)
            if curve is None:
                raise ToolError(
                    "NOT_FOUND",
                    f"No rule curve is held for dam_id {dam.dam_id!r}.",
                    "dam_id",
                )
            return curve.model_dump()
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def get_operating_restriction(self, dam_id: str) -> dict:
        """Report the reservoir elevation currently binding outlet-gate operations.

        For each deficiency the current non-VOID determination with the greatest determination date (ties by
        highest version then identifier) decides whether a restriction is in force: ORDER_TO_REPAIR and
        NOTICE_OF_DEFICIENCY with a non-null pool restriction bind at that elevation, while DEFICIENCY_CLOSED and
        ACCEPTED end the restriction. The effective limit is the lower of today's rule-curve target and every
        binding restriction. No rounding is applied.

        Args:
            dam_id: State dam number; this district owns only NM-DS-0142.

        Returns:
            dam_id, evaluated_at, rule_curve_target_elevation_ft, restriction_in_force, the lowest binding
            elevation with its source determination and deficiency, and effective_pool_limit_elevation_ft.
        """
        try:
            dam = self._dam(dam_id)
            today = self._today()
            target: Optional[float] = None
            curve = self.config.rule_curves.get(dam.dam_id)
            if curve is not None:
                for point in sorted(curve.points, key=lambda p: p.period_start):
                    if date.fromisoformat(point.period_start) <= today <= date.fromisoformat(point.period_end):
                        target = point.target_pool_elevation_ft
                        break
            by_deficiency: Dict[str, List[ComplianceDetermination]] = {}
            for doc in self.config.compliance_determinations.values():
                if not doc.versions:
                    continue
                current = doc.versions[-1]
                if current.status == "VOID" or current.deficiency_id is None:
                    continue
                by_deficiency.setdefault(current.deficiency_id, []).append(current)
            bindings: List[ComplianceDetermination] = []
            for candidates in by_deficiency.values():
                candidates.sort(key=lambda d: (d.determination_date, d.version, d.determination_id))
                chosen = candidates[-1]
                if (
                    chosen.determination_type in ("ORDER_TO_REPAIR", "NOTICE_OF_DEFICIENCY")
                    and chosen.pool_restriction_elevation_ft is not None
                ):
                    bindings.append(chosen)
            binding: Optional[ComplianceDetermination] = None
            if bindings:
                bindings.sort(
                    key=lambda d: (
                        _dec(d.pool_restriction_elevation_ft),
                        d.determination_date,
                        d.version,
                        d.determination_id,
                    )
                )
                binding = bindings[0]
            effective: Optional[float] = None
            if binding is not None and target is not None:
                effective = float(
                    min(_dec(binding.pool_restriction_elevation_ft), _dec(target))
                )
            elif binding is not None:
                effective = binding.pool_restriction_elevation_ft
            elif target is not None:
                effective = target
            evaluated = _parse_instant(self.config.current_time).astimezone(timezone.utc)
            return {
                "dam_id": dam.dam_id,
                "evaluated_at": evaluated.isoformat().replace("+00:00", "Z"),
                "rule_curve_target_elevation_ft": target,
                "restriction_in_force": binding is not None,
                "binding_pool_elevation_ft": (
                    binding.pool_restriction_elevation_ft if binding is not None else None
                ),
                "source_determination_id": binding.determination_id if binding is not None else None,
                "source_determination_version": binding.version if binding is not None else None,
                "deficiency_id": binding.deficiency_id if binding is not None else None,
                "effective_pool_limit_elevation_ft": effective,
            }
        except ToolError as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)


TOOL_CLASS = CebollaIrrigation
