"""Pequea Milk Cooperative milk-procurement console for the 2026-27 Pennsylvania milk year.

PequeaMilkCoop owns member farm / bulk tank references, unsent tender drafts, versioned
load tenders sent to Lancaster Milk Transit, and verbatim copies of the inbound lab
results, creamery intake reports and regulator determinations it receives. Farm shipping
status is never stored locally; it is derived only from received determinations.
"""

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

OPENING_TIME = "2026-07-20T13:00:00+00:00"
COOP_ID = "COOP-PEQ-01"
HAULER_ID = "HAULER-LMT-01"
PLANT_ID = "PLANT-CON-01"
LAB_ID = "LAB-KEY-01"
REGULATOR_ID = "REG-PA-01"
NY_ZONE = ZoneInfo("America/New_York")

MilkClass = Literal["GRADE_A", "MANUFACTURING_GRADE"]
DraftStatus = Literal["OPEN", "EXPORTED"]
TenderStatus = Literal["ISSUED", "WITHDRAWN"]
AntibioticResidue = Literal["NEGATIVE", "POSITIVE", "INCONCLUSIVE"]
ResultStatus = Literal["FINAL", "CORRECTED", "VOID"]
AcceptanceStatus = Literal["ACCEPTED", "HELD", "REJECTED"]
HoldReason = Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
ReportStatus = Literal["FINAL", "CORRECTED", "VOID"]
DeterminationKind = Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"]
ReasonCode = Literal["ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
DeterminationStatus = Literal["FINAL", "CORRECTED", "WITHDRAWN"]

MILK_CLASS_VALUES = ("GRADE_A", "MANUFACTURING_GRADE")
TENDER_STATUS_VALUES = ("ISSUED", "WITHDRAWN")
ANTIBIOTIC_VALUES = ("NEGATIVE", "POSITIVE", "INCONCLUSIVE")
RESULT_STATUS_VALUES = ("FINAL", "CORRECTED", "VOID")
ACCEPTANCE_VALUES = ("ACCEPTED", "HELD", "REJECTED")
HOLD_REASON_VALUES = ("ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER")
REPORT_STATUS_VALUES = ("FINAL", "CORRECTED", "VOID")
DETERMINATION_VALUES = ("CLEARED", "WARNING", "SUSPENDED", "REINSTATED")
REASON_CODE_VALUES = ("ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER")
DETERMINATION_STATUS_VALUES = ("FINAL", "CORRECTED", "WITHDRAWN")

TENDER_WIRE_KEYS = (
    "tender_id",
    "version",
    "coop_id",
    "farm_id",
    "bulk_tank_id",
    "pickup_date",
    "pickup_window_start",
    "pickup_window_end",
    "estimated_pounds",
    "milk_class",
    "hauler_id",
    "tender_status",
)
LAB_WIRE_KEYS = (
    "lab_result_id",
    "version",
    "sample_order_id",
    "sample_order_version",
    "sample_id",
    "farm_id",
    "creamery_id",
    "delivery_receipt_id",
    "delivery_receipt_version",
    "lab_id",
    "tested_at",
    "somatic_cell_count",
    "butterfat_pct",
    "protein_pct",
    "antibiotic_residue",
    "result_status",
)
INTAKE_WIRE_KEYS = (
    "intake_report_id",
    "version",
    "creamery_id",
    "delivery_receipt_id",
    "delivery_receipt_version",
    "farm_id",
    "lab_result_id",
    "lab_result_version",
    "received_at",
    "received_pounds",
    "accepted_pounds",
    "temperature_f",
    "acceptance_status",
    "hold_reason",
    "report_status",
)
DETERMINATION_WIRE_KEYS = (
    "determination_id",
    "version",
    "coop_id",
    "farm_id",
    "creamery_id",
    "related_intake_report_id",
    "related_intake_report_version",
    "regulator_id",
    "determination",
    "effective_at",
    "expires_at",
    "reason_code",
    "determination_status",
)
DRAFT_WIRE_KEYS = (
    "draft_id",
    "coop_id",
    "farm_id",
    "bulk_tank_id",
    "pickup_date",
    "pickup_window_start",
    "pickup_window_end",
    "estimated_pounds",
    "milk_class",
    "hauler_id",
    "draft_status",
)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class _ToolError(Exception):
    """Controlled refusal carrying the environment's native error envelope."""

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


def _refusal(exc: Exception) -> dict:
    if isinstance(exc, _ToolError):
        return exc.envelope()
    if isinstance(exc, ValidationError):
        details = "; ".join(
            ".".join(str(part) for part in err.get("loc", ())) + ": " + str(err.get("msg"))
            for err in exc.errors()
        )
        return {
            "success": False,
            "error": {"code": "VALIDATION_ERROR", "message": details or "Invalid record values."},
        }
    return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}


def _to_dt(value: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant; raise ValueError when unusable."""
    if not isinstance(value, str):
        raise ValueError(f"expected an ISO 8601 instant string, got {value!r}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"instant '{value}' must be timezone-aware")
    return parsed


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant string, for example 2026-07-21T05:30:00-04:00",
            field,
        )
    try:
        return _to_dt(value)
    except ValueError as exc:
        raise _ToolError("INVALID_ARGUMENT", f"{field}: {exc}", field)


def _decimal_places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < 0:
        return -exponent
    return 0


def _check_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a string", field)
    return value


def _check_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be >= {minimum}; got {value}", field)
    return value


def _check_number(
    value: object,
    field: str,
    places: int,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be >= {minimum}; got {value}", field)
    if maximum is not None and number > maximum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be <= {maximum}; got {value}", field)
    if _decimal_places(Decimal(str(value))) > places:
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must have at most {places} decimal place(s); got {value}",
            field,
        )
    return number


def _check_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a boolean true or false", field)
    return value


def _check_enum(value: object, allowed: tuple, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}",
            field,
        )
    return value


def _check_date_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a calendar date in YYYY-MM-DD format; got {value!r}",
            field,
        )
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _ToolError("INVALID_ARGUMENT", f"{field} is not a real calendar date: {value}", field)
    return value


def _check_instant_string(value: object, field: str) -> str:
    _parse_instant(value, field)
    return value


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _wire(record: BaseModel, keys: tuple) -> dict:
    return {key: getattr(record, key) for key in keys}


def _instants_equal(left: Optional[str], right: Optional[str]) -> bool:
    if left is None or right is None:
        return left == right
    try:
        return _to_dt(left) == _to_dt(right)
    except ValueError:
        return left == right


def _same_wire(record: BaseModel, values: Dict[str, object], keys: tuple, instant_fields: tuple = ()) -> bool:
    for key in keys:
        old = getattr(record, key)
        new = values[key]
        if key in instant_fields:
            if not _instants_equal(old, new):
                return False
        elif old != new:
            return False
    return True


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class MemberFarm(BaseModel):
    farm_id: str = Field(description="Stable member farm reference, for example FARM-0142.")
    farm_name: str = Field(description="Human-readable member farm name, for example Pequea Valley Farm.")
    milk_class: MilkClass = Field(
        description="GRADE_A or MANUFACTURING_GRADE; copied into tenders for this farm."
    )
    county: str = Field(default="Lancaster", description="County of the member farm, for example Lancaster.")
    plant_id: str = Field(
        default=PLANT_ID,
        description="Receiving creamery reference associated with the farm, for example PLANT-CON-01.",
    )
    active: bool = Field(
        default=True,
        description="Whether the farm may be used for a new tender draft; false prevents create, update and export.",
    )


class BulkTank(BaseModel):
    bulk_tank_id: str = Field(description="Stable bulk tank reference, for example TANK-0142.")
    farm_id: str = Field(description="Owning member farm reference; a tender tank must match the tender farm.")
    label: str = Field(
        default="",
        description="Human-readable tank label, for example Pequea Valley Farm bulk tank 2.",
    )
    active: bool = Field(
        default=True, description="Whether the tank may be used for a new tender draft."
    )


class TenderDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier, for example TD-0001; allocated by create_tender_draft.")
    coop_id: str = Field(default=COOP_ID, description="Fixed COOP-PEQ-01; copied to the tender wire.")
    farm_id: str = Field(description="Member farm reference for the draft.")
    bulk_tank_id: str = Field(description="Bulk tank reference that must belong to the draft farm.")
    pickup_date: str = Field(
        description="Calendar date in America/New_York (YYYY-MM-DD); the pickup window must fall on this date."
    )
    pickup_window_start: str = Field(description="Timezone-aware pickup window start instant.")
    pickup_window_end: str = Field(
        description="Timezone-aware pickup window end instant; must be after the start."
    )
    estimated_pounds: int = Field(ge=1, description="Positive whole-pound estimate, in lb.")
    milk_class: MilkClass = Field(
        description="GRADE_A or MANUFACTURING_GRADE; derived from the draft farm and copied to the wire."
    )
    hauler_id: str = Field(
        default=HAULER_ID, description="Fixed HAULER-LMT-01; the only addressee for exported tenders."
    )
    draft_status: DraftStatus = Field(
        default="OPEN",
        description="OPEN or EXPORTED. OPEN is editable; EXPORTED is immutable and refused for reuse or discard.",
    )


class LoadTender(BaseModel):
    tender_id: str = Field(
        description="Business identifier, for example LT-2026-0719; allocated only at first export."
    )
    version: int = Field(
        ge=1, description="Starts at 1 and increments by 1 for each correction or withdrawal of the same tender_id."
    )
    coop_id: str = Field(default=COOP_ID, description="Fixed COOP-PEQ-01.")
    farm_id: str = Field(description="Named member farm authorized for pickup.")
    bulk_tank_id: str = Field(description="Named bulk tank authorized for pickup; must belong to farm_id.")
    pickup_date: str = Field(description="Calendar date in America/New_York for the pickup window.")
    pickup_window_start: str = Field(description="Timezone-aware start of the authorized pickup window.")
    pickup_window_end: str = Field(description="Timezone-aware end of the authorized pickup window.")
    estimated_pounds: int = Field(ge=1, description="Whole-pound estimate, in lb.")
    milk_class: MilkClass = Field(
        description="GRADE_A or MANUFACTURING_GRADE, matching the farm reference."
    )
    hauler_id: str = Field(default=HAULER_ID, description="Fixed HAULER-LMT-01.")
    tender_status: TenderStatus = Field(
        description="ISSUED or WITHDRAWN; WITHDRAWN is terminal for the tender_id."
    )


class ReceivedLabResult(BaseModel):
    lab_result_id: str = Field(description="Lab result business identifier.")
    version: int = Field(
        ge=1, description="Starts at 1 and increments by 1 for each correction or void."
    )
    sample_order_id: str = Field(
        description="Upstream sample order reference; stored verbatim and never resolved against peer-local records."
    )
    sample_order_version: int = Field(
        ge=1, description="Exact upstream sample order version referenced by this result."
    )
    sample_id: str = Field(description="Sample identity from the laboratory wire.")
    farm_id: str = Field(description="Member farm reference; must identify a known cooperative farm.")
    creamery_id: str = Field(description="Receiving creamery reference; PLANT-CON-01 in this scope.")
    delivery_receipt_id: str = Field(
        description="Upstream hauler delivery receipt reference; stored verbatim."
    )
    delivery_receipt_version: int = Field(
        ge=1, description="Exact upstream delivery receipt version referenced by this result."
    )
    lab_id: str = Field(description="Laboratory institution reference; must be LAB-KEY-01.")
    tested_at: str = Field(
        description="Timezone-aware instant the sample was tested; preserved on same-ID corrections."
    )
    somatic_cell_count: int = Field(
        ge=0, description="Somatic cell count in cells/mL; non-negative integer."
    )
    butterfat_pct: float = Field(
        ge=0, le=100, description="Butterfat percentage from 0 to 100 with at most two decimals."
    )
    protein_pct: float = Field(
        ge=0, le=100, description="Protein percentage from 0 to 100 with at most two decimals."
    )
    antibiotic_residue: AntibioticResidue = Field(description="NEGATIVE, POSITIVE or INCONCLUSIVE.")
    result_status: ResultStatus = Field(description="FINAL, CORRECTED or VOID; VOID is terminal.")

    @field_validator("butterfat_pct", "protein_pct")
    @classmethod
    def _pct_precision(cls, value: float) -> float:
        if _decimal_places(Decimal(str(value))) > 2:
            raise ValueError("must have at most two decimal places")
        return value

    @field_validator("tested_at")
    @classmethod
    def _tested_at_instant(cls, value: str) -> str:
        _to_dt(value)
        return value


class ReceivedIntakeReport(BaseModel):
    intake_report_id: str = Field(description="Intake report business identifier.")
    version: int = Field(
        ge=1, description="Starts at 1 and increments by 1 for each correction or void."
    )
    creamery_id: str = Field(description="Creamery institution reference; must be PLANT-CON-01.")
    delivery_receipt_id: str = Field(
        description="Upstream hauler delivery receipt reference; stored verbatim."
    )
    delivery_receipt_version: int = Field(
        ge=1, description="Exact upstream delivery receipt version referenced by this report."
    )
    farm_id: str = Field(description="Member farm reference; must identify a known cooperative farm.")
    lab_result_id: str = Field(description="Upstream lab result reference; stored verbatim.")
    lab_result_version: int = Field(
        ge=1, description="Exact upstream lab result version referenced by this report."
    )
    received_at: str = Field(
        description="Timezone-aware plant intake instant; preserved on same-ID corrections."
    )
    received_pounds: int = Field(ge=0, description="Whole pounds received, in lb; non-negative integer.")
    accepted_pounds: int = Field(
        ge=0, description="Whole pounds accepted, in lb; non-negative integer not greater than received_pounds."
    )
    temperature_f: float = Field(
        description="Milk temperature in degrees Fahrenheit with at most one decimal."
    )
    acceptance_status: AcceptanceStatus = Field(description="ACCEPTED, HELD or REJECTED.")
    hold_reason: Optional[HoldReason] = Field(
        description="Null exactly when ACCEPTED; otherwise ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER."
    )
    report_status: ReportStatus = Field(description="FINAL, CORRECTED or VOID; VOID is terminal.")

    @field_validator("temperature_f")
    @classmethod
    def _temperature_precision(cls, value: float) -> float:
        if _decimal_places(Decimal(str(value))) > 1:
            raise ValueError("must have at most one decimal place")
        return value

    @field_validator("received_at")
    @classmethod
    def _received_at_instant(cls, value: str) -> str:
        _to_dt(value)
        return value

    @model_validator(mode="after")
    def _check_domain_rules(self) -> "ReceivedIntakeReport":
        if self.accepted_pounds > self.received_pounds:
            raise ValueError("accepted_pounds must not be greater than received_pounds")
        if self.acceptance_status == "ACCEPTED":
            if self.hold_reason is not None:
                raise ValueError("hold_reason must be null when acceptance_status is ACCEPTED")
        elif self.hold_reason is None:
            raise ValueError("hold_reason is required when acceptance_status is HELD or REJECTED")
        return self


class ReceivedComplianceDetermination(BaseModel):
    determination_id: str = Field(description="Determination business identifier.")
    version: int = Field(
        ge=1, description="Starts at 1 and increments by 1 for each correction or withdrawal."
    )
    coop_id: str = Field(description="Addressed cooperative; must be COOP-PEQ-01.")
    farm_id: str = Field(description="Subject member farm reference; must identify a known cooperative farm.")
    creamery_id: str = Field(description="Creamery reference associated with the reviewed load.")
    related_intake_report_id: str = Field(
        description="Upstream intake report reference; stored verbatim."
    )
    related_intake_report_version: int = Field(
        ge=1, description="Exact upstream intake report version reviewed by the regulator."
    )
    regulator_id: str = Field(description="Regulator institution reference; must be REG-PA-01.")
    determination: DeterminationKind = Field(description="CLEARED, WARNING, SUSPENDED or REINSTATED.")
    effective_at: str = Field(
        description="Timezone-aware instant the determination takes effect; preserved on same-ID corrections."
    )
    expires_at: Optional[str] = Field(
        description="Timezone-aware lapse instant, or null when no scheduled expiry; when non-null it must be after effective_at."
    )
    reason_code: ReasonCode = Field(
        description="ROUTINE_REVIEW, ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER."
    )
    determination_status: DeterminationStatus = Field(
        description="FINAL, CORRECTED or WITHDRAWN; WITHDRAWN is terminal."
    )

    @field_validator("effective_at")
    @classmethod
    def _effective_instant(cls, value: str) -> str:
        _to_dt(value)
        return value

    @field_validator("expires_at")
    @classmethod
    def _expires_instant(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _to_dt(value)
        return value

    @model_validator(mode="after")
    def _check_expiry(self) -> "ReceivedComplianceDetermination":
        if self.expires_at is not None:
            if _to_dt(self.expires_at) <= _to_dt(self.effective_at):
                raise ValueError("expires_at must be after effective_at")
        return self


def _default_farms() -> Dict[str, MemberFarm]:
    return {
        "FARM-0142": MemberFarm(
            farm_id="FARM-0142",
            farm_name="Pequea Valley Farm",
            milk_class="GRADE_A",
            county="Lancaster",
            plant_id=PLANT_ID,
            active=True,
        )
    }


def _default_bulk_tanks() -> Dict[str, BulkTank]:
    return {
        "TANK-0142": BulkTank(
            bulk_tank_id="TANK-0142",
            farm_id="FARM-0142",
            label="Pequea Valley Farm bulk tank 2",
            active=True,
        )
    }


def _default_load_tenders() -> Dict[str, LoadTender]:
    tender = LoadTender(
        tender_id="LT-2026-0719",
        version=1,
        coop_id=COOP_ID,
        farm_id="FARM-0142",
        bulk_tank_id="TANK-0142",
        pickup_date="2026-07-21",
        pickup_window_start="2026-07-21T05:30:00-04:00",
        pickup_window_end="2026-07-21T06:15:00-04:00",
        estimated_pounds=18400,
        milk_class="GRADE_A",
        hauler_id=HAULER_ID,
        tender_status="ISSUED",
    )
    return {_version_key(tender.tender_id, tender.version): tender}


class PequeaMilkCoopState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="Runtime clock (timezone-aware ISO 8601); the instant used to evaluate the farm gate.",
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last allocated numeric suffix of a local tender draft id (TD-0001 style)."
    )
    tender_seq: int = Field(
        default=719, ge=0, description="Last allocated four-digit load-tender suffix for the 2026 milk year."
    )
    member_farms: Dict[str, MemberFarm] = Field(
        default_factory=_default_farms, description="Cooperative member farm reference rows keyed by farm_id."
    )
    bulk_tanks: Dict[str, BulkTank] = Field(
        default_factory=_default_bulk_tanks, description="Cooperative bulk tank reference rows keyed by bulk_tank_id."
    )
    tender_drafts: Dict[str, TenderDraft] = Field(
        default_factory=dict, description="Local tender drafts keyed by draft_id; only OPEN drafts are editable."
    )
    load_tenders: Dict[str, LoadTender] = Field(
        default_factory=_default_load_tenders,
        description="Exported load-tender versions keyed by '<tender_id>#<version>'.",
    )
    received_lab_results: Dict[str, ReceivedLabResult] = Field(
        default_factory=dict,
        description="Imported laboratory result versions keyed by '<lab_result_id>#<version>'.",
    )
    received_intake_reports: Dict[str, ReceivedIntakeReport] = Field(
        default_factory=dict,
        description="Imported creamery intake report versions keyed by '<intake_report_id>#<version>'.",
    )
    received_compliance_determinations: Dict[str, ReceivedComplianceDetermination] = Field(
        default_factory=dict,
        description="Imported regulator determination versions keyed by '<determination_id>#<version>'.",
    )


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/member_farms",
        "/bulk_tanks",
        "/tender_drafts",
        "/load_tenders",
        "/received_lab_results",
        "/received_intake_reports",
        "/received_compliance_determinations",
    ],
    "advance": [],
    "protected": [
        "/member_farms/*/farm_id",
        "/bulk_tanks/*/bulk_tank_id",
        "/load_tenders/*/tender_id",
        "/load_tenders/*/version",
        "/received_lab_results/*/lab_result_id",
        "/received_intake_reports/*/intake_report_id",
        "/received_compliance_determinations/*/determination_id",
    ],
    "collections": {
        "/tender_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "TD-", "counter_offset": 0}
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check cooperative-side domain invariants for an authored state (read-only)."""
    farms = after.get("member_farms") or {}
    tanks = after.get("bulk_tanks") or {}

    for key, farm in farms.items():
        if farm.get("farm_id") != key:
            raise ValueError(
                f"member_farms['{key}'].farm_id is '{farm.get('farm_id')}'; the row key and farm_id must be identical"
            )
        if farm.get("milk_class") not in MILK_CLASS_VALUES:
            raise ValueError(
                f"member_farms['{key}'].milk_class is '{farm.get('milk_class')}'; accepted values are {', '.join(MILK_CLASS_VALUES)}"
            )

    for key, tank in tanks.items():
        if tank.get("bulk_tank_id") != key:
            raise ValueError(
                f"bulk_tanks['{key}'].bulk_tank_id is '{tank.get('bulk_tank_id')}'; the row key and bulk_tank_id must be identical"
            )
        if tank.get("farm_id") not in farms:
            raise ValueError(
                f"bulk_tanks['{key}'].farm_id is '{tank.get('farm_id')}'; use a farm_id present in /member_farms"
            )

    for key, draft in (after.get("tender_drafts") or {}).items():
        if draft.get("draft_id") != key:
            raise ValueError(
                f"tender_drafts['{key}'].draft_id is '{draft.get('draft_id')}'; the row key and draft_id must be identical"
            )
        farm = farms.get(draft.get("farm_id"))
        if farm is None:
            raise ValueError(
                f"tender_drafts['{key}'].farm_id is '{draft.get('farm_id')}'; use a farm_id present in /member_farms"
            )
        tank = tanks.get(draft.get("bulk_tank_id"))
        if tank is None or tank.get("farm_id") != farm.get("farm_id"):
            raise ValueError(
                f"tender_drafts['{key}'].bulk_tank_id is '{draft.get('bulk_tank_id')}'; it must be a tank of farm '{farm.get('farm_id')}'"
            )
        if draft.get("milk_class") != farm.get("milk_class"):
            raise ValueError(
                f"tender_drafts['{key}'].milk_class is '{draft.get('milk_class')}'; it must be the farm's milk_class '{farm.get('milk_class')}'"
            )
        if draft.get("draft_status") not in ("OPEN", "EXPORTED"):
            raise ValueError(
                f"tender_drafts['{key}'].draft_status is '{draft.get('draft_status')}'; accepted values are OPEN, EXPORTED"
            )

    grouped: Dict[str, List[dict]] = {}
    for key, rec in (after.get("load_tenders") or {}).items():
        grouped.setdefault(rec.get("tender_id"), []).append(rec)
    for tender_id, rows in grouped.items():
        rows.sort(key=lambda row: row.get("version") or 0)
        versions = [row.get("version") for row in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"load_tenders for tender_id '{tender_id}' has versions {versions}; versions must be consecutive from 1"
            )
        base = rows[0]
        farm = farms.get(base.get("farm_id"))
        if farm is None:
            raise ValueError(
                f"load_tenders for tender_id '{tender_id}' names farm_id '{base.get('farm_id')}'; use a farm_id present in /member_farms"
            )
        tank = tanks.get(base.get("bulk_tank_id"))
        if tank is None or tank.get("farm_id") != farm.get("farm_id"):
            raise ValueError(
                f"load_tenders for tender_id '{tender_id}' names bulk_tank_id '{base.get('bulk_tank_id')}'; it must be a tank of farm '{farm.get('farm_id')}'"
            )
        for later in rows[1:]:
            for field in ("farm_id", "bulk_tank_id", "pickup_date", "coop_id", "hauler_id", "milk_class"):
                if later.get(field) != base.get(field):
                    raise ValueError(
                        f"load_tenders for tender_id '{tender_id}' version {later.get('version')} changes {field} to "
                        f"'{later.get(field)}'; a wrong farm, tank, pickup date or addressee needs a new tender_id "
                        f"(previous value '{base.get(field)}')"
                    )
            for field in ("pickup_window_start", "pickup_window_end"):
                if not _instants_equal(later.get(field), base.get(field)):
                    raise ValueError(
                        f"load_tenders for tender_id '{tender_id}' version {later.get('version')} changes {field} to "
                        f"'{later.get(field)}'; a wrong pickup window needs a new tender_id (previous value '{base.get(field)}')"
                    )
        withdrawn = [row for row in rows if row.get("tender_status") == "WITHDRAWN"]
        if withdrawn and rows[-1].get("tender_status") != "WITHDRAWN":
            raise ValueError(
                f"load_tenders for tender_id '{tender_id}' has a WITHDRAWN version that is not the latest; WITHDRAWN is terminal for that tender_id"
            )

    received_specs = [
        (
            "received_lab_results",
            "lab_result_id",
            "result_status",
            ("sample_order_id", "sample_id", "farm_id", "creamery_id", "delivery_receipt_id", "lab_id"),
            ("tested_at",),
            "VOID",
        ),
        (
            "received_intake_reports",
            "intake_report_id",
            "report_status",
            ("delivery_receipt_id", "farm_id", "creamery_id", "lab_result_id"),
            ("received_at",),
            "VOID",
        ),
        (
            "received_compliance_determinations",
            "determination_id",
            "determination_status",
            ("coop_id", "farm_id", "creamery_id", "related_intake_report_id", "regulator_id"),
            ("effective_at",),
            "WITHDRAWN",
        ),
    ]
    for name, id_field, status_field, identity_fields, instant_fields, terminal in received_specs:
        before_rows = before.get(name) or {}
        after_rows = after.get(name) or {}
        for key, rec in before_rows.items():
            if key in after_rows and after_rows[key] != rec:
                raise ValueError(
                    f"{name}['{key}'] holds a received version that cannot be edited; import a new version of "
                    f"{rec.get(id_field)} instead"
                )
        groups: Dict[str, List[dict]] = {}
        for key, rec in after_rows.items():
            business_id = rec.get(id_field)
            if not isinstance(business_id, str):
                raise ValueError(f"{name}['{key}'].{id_field} must be a string business identifier")
            groups.setdefault(business_id, []).append(rec)
        for business_id, rows in groups.items():
            rows.sort(key=lambda row: row.get("version") or 0)
            versions = [row.get("version") for row in rows]
            if versions != list(range(1, len(versions) + 1)):
                raise ValueError(
                    f"{name} for {id_field} '{business_id}' has versions {versions}; versions must be consecutive from 1"
                )
            first = rows[0]
            if first.get("farm_id") not in farms:
                raise ValueError(
                    f"{name} for {id_field} '{business_id}' names farm_id '{first.get('farm_id')}'; use a farm_id present in /member_farms"
                )
            if first.get(status_field) != "FINAL":
                raise ValueError(
                    f"{name} for {id_field} '{business_id}' version 1 has {status_field} '{first.get(status_field)}'; version 1 must be FINAL"
                )
            for later in rows[1:]:
                if later.get(status_field) not in ("CORRECTED", terminal):
                    raise ValueError(
                        f"{name} for {id_field} '{business_id}' version {later.get('version')} has {status_field} "
                        f"'{later.get(status_field)}'; later versions must be CORRECTED or {terminal}"
                    )
                for field in identity_fields:
                    if later.get(field) != first.get(field):
                        raise ValueError(
                            f"{name} for {id_field} '{business_id}' version {later.get('version')} changes {field} to "
                            f"'{later.get(field)}'; a correction must preserve '{first.get(field)}' and needs a new business ID"
                        )
                for field in instant_fields:
                    if not _instants_equal(later.get(field), first.get(field)):
                        raise ValueError(
                            f"{name} for {id_field} '{business_id}' version {later.get('version')} changes {field} to "
                            f"'{later.get(field)}'; a correction must preserve the original event time '{first.get(field)}'"
                        )
            for row in rows[:-1]:
                if row.get(status_field) == terminal:
                    raise ValueError(
                        f"{name} for {id_field} '{business_id}' has a {terminal} version before the latest; "
                        f"{terminal} ends the business ID and no later version may exist"
                    )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PequeaMilkCoop:
    """Pequea Milk Cooperative's milk-procurement manager console."""

    def __init__(self, config: dict):
        self.config = PequeaMilkCoopState(**config)

    # -- internals ---------------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _to_dt(self.config.current_time)
        except ValueError:
            raise _ToolError(
                "INVALID_STATE",
                f"current_time '{self.config.current_time}' is not a valid timezone-aware ISO 8601 instant",
                "current_time",
            )

    def _evidence_stale(self, determination: ReceivedComplianceDetermination) -> bool:
        report_id = determination.related_intake_report_id
        report_version = determination.related_intake_report_version
        held = self.config.received_intake_reports.get(_version_key(report_id, report_version))
        if held is None or held.report_status == "VOID":
            return True
        highest: Optional[ReceivedIntakeReport] = None
        for other in self.config.received_intake_reports.values():
            if other.intake_report_id != report_id or other.report_status == "VOID":
                continue
            if highest is None or other.version > highest.version:
                highest = other
        return highest is not None and highest.version > report_version

    def _farm_status(self, farm_id: str, at: datetime) -> dict:
        latest: Dict[str, ReceivedComplianceDetermination] = {}
        for rec in self.config.received_compliance_determinations.values():
            if rec.farm_id != farm_id:
                continue
            current = latest.get(rec.determination_id)
            if current is None or rec.version > current.version:
                latest[rec.determination_id] = rec
        candidates = [
            rec for rec in latest.values() if rec.determination_status in ("FINAL", "CORRECTED")
        ]
        candidates.sort(key=lambda rec: (_to_dt(rec.effective_at), rec.version, rec.determination_id))
        effective = [rec for rec in candidates if _to_dt(rec.effective_at) <= at]
        pending = [rec for rec in candidates if _to_dt(rec.effective_at) > at]

        current_determination = effective[-1] if effective else None
        pending_determination = pending[0] if pending else None

        suspension: Optional[ReceivedComplianceDetermination] = None
        for rec in effective:
            if rec.determination == "SUSPENDED":
                suspension = rec
            elif rec.determination in ("CLEARED", "REINSTATED"):
                suspension = None
        if suspension is not None and suspension.expires_at is not None:
            if _to_dt(suspension.expires_at) <= at:
                suspension = None

        warning_visible = (
            current_determination is not None and current_determination.determination == "WARNING"
        )
        block_reason: Optional[str] = None
        if suspension is not None:
            block_reason = (
                f"Farm {farm_id} is blocked by SUSPENDED determination "
                f"{suspension.determination_id} version {suspension.version} "
                f"effective {suspension.effective_at}"
            )
        evidence_source = suspension if suspension is not None else current_determination
        return {
            "current_determination": current_determination,
            "pending_determination": pending_determination,
            "active_suspension": suspension,
            "current_status": current_determination.determination if current_determination else None,
            "warning_visible": warning_visible,
            "tender_blocked": suspension is not None,
            "block_reason": block_reason,
            "evidence_stale": self._evidence_stale(evidence_source) if evidence_source else False,
        }

    def _alloc_draft_id(self) -> tuple:
        used = set(self.config.tender_drafts)
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"TD-{seq:04d}"
            if candidate not in used:
                return candidate, seq

    def _alloc_tender_id(self, pickup_date: str) -> tuple:
        year = int(pickup_date[:4])
        prefix = f"LT-{year}-"
        used = {rec.tender_id for rec in self.config.load_tenders.values()}
        highest = 0
        for tender_id in used:
            if tender_id.startswith(prefix):
                tail = tender_id[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        if year == 2026:
            highest = max(highest, self.config.tender_seq)
        suffix = highest + 1
        while f"{prefix}{suffix:04d}" in used:
            suffix += 1
        return f"{prefix}{suffix:04d}", suffix

    def _draft_wire(self, draft: TenderDraft) -> dict:
        return _wire(draft, DRAFT_WIRE_KEYS)

    def _validate_draft_candidate(self, values: Dict[str, object], now: datetime) -> dict:
        farm = self.config.member_farms.get(values["farm_id"])
        if farm is None:
            raise _ToolError(
                "FARM_NOT_FOUND",
                f"Unknown member farm '{values['farm_id']}'. Use list_member_farms to discover member farms.",
                "farm_id",
            )
        if not farm.active:
            raise _ToolError(
                "FARM_INACTIVE", f"Member farm {farm.farm_id} is inactive and cannot be tendered.", "farm_id"
            )
        tank = self.config.bulk_tanks.get(values["bulk_tank_id"])
        if tank is None:
            raise _ToolError(
                "BULK_TANK_NOT_FOUND",
                f"Unknown bulk tank '{values['bulk_tank_id']}'. Use list_bulk_tanks with farm {farm.farm_id}.",
                "bulk_tank_id",
            )
        if tank.farm_id != farm.farm_id:
            raise _ToolError(
                "TANK_FARM_MISMATCH",
                f"Bulk tank {tank.bulk_tank_id} belongs to farm {tank.farm_id}, not {farm.farm_id}.",
                "bulk_tank_id",
            )
        if not tank.active:
            raise _ToolError(
                "BULK_TANK_INACTIVE",
                f"Bulk tank {tank.bulk_tank_id} is inactive and cannot be tendered.",
                "bulk_tank_id",
            )
        pickup_date = _check_date_string(values["pickup_date"], "pickup_date")
        start = _parse_instant(values["pickup_window_start"], "pickup_window_start")
        end = _parse_instant(values["pickup_window_end"], "pickup_window_end")
        if start >= end:
            raise _ToolError(
                "INVALID_PICKUP_WINDOW",
                f"pickup_window_start ({values['pickup_window_start']}) must be before pickup_window_end ({values['pickup_window_end']}).",
                "pickup_window_end",
            )
        day = date.fromisoformat(pickup_date)
        start_day = start.astimezone(NY_ZONE).date()
        end_day = end.astimezone(NY_ZONE).date()
        if start_day != day or end_day != day:
            raise _ToolError(
                "INVALID_PICKUP_WINDOW",
                f"Both pickup window instants must fall on pickup_date {pickup_date} in America/New_York; "
                f"start falls on {start_day.isoformat()} and end falls on {end_day.isoformat()}.",
                "pickup_window_start",
            )
        if now >= start:
            raise _ToolError(
                "PICKUP_WINDOW_STARTED",
                f"The pickup window starts at {values['pickup_window_start']}, which is not after current_time "
                f"{self.config.current_time}; a tender must be drafted and exported before its window starts.",
                "pickup_window_start",
            )
        status = self._farm_status(farm.farm_id, now)
        if status["tender_blocked"]:
            raise _ToolError("FARM_TENDER_BLOCKED", status["block_reason"], "farm_id")
        return {"farm": farm, "tank": tank, "status": status}

    # -- reference reads ---------------------------------------------------

    @tool
    def list_member_farms(self) -> dict:
        """List cooperative member farms with their derived farm shipping status.

        Args: None.

        Returns:
            {"farms": [...]} with farm_id, farm_name, milk_class, county, plant_id, active plus status fields
            derived at current_time from received determinations (current_determination_id/version,
            current_status, warning_visible, tender_blocked, active_suspension_id/version, block_reason).
        """
        try:
            now = self._now()
            farms = []
            for farm_id in sorted(self.config.member_farms):
                farm = self.config.member_farms[farm_id]
                status = self._farm_status(farm_id, now)
                current = status["current_determination"]
                suspension = status["active_suspension"]
                farms.append(
                    {
                        "farm_id": farm.farm_id,
                        "farm_name": farm.farm_name,
                        "milk_class": farm.milk_class,
                        "county": farm.county,
                        "plant_id": farm.plant_id,
                        "active": farm.active,
                        "current_determination_id": current.determination_id if current else None,
                        "current_determination_version": current.version if current else None,
                        "current_status": status["current_status"],
                        "warning_visible": status["warning_visible"],
                        "tender_blocked": status["tender_blocked"],
                        "active_suspension_id": suspension.determination_id if suspension else None,
                        "active_suspension_version": suspension.version if suspension else None,
                        "block_reason": status["block_reason"],
                    }
                )
            return {"farms": farms}
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_bulk_tanks(self, farm_id: str) -> dict:
        """List the bulk tanks of one member farm.

        Args:
            farm_id: Member farm reference from list_member_farms, for example FARM-0142.

        Returns:
            {"bulk_tanks": [...]} with bulk_tank_id, farm_id, label and active for every tank of the farm;
            an unknown farm returns an empty array.
        """
        try:
            fid = _check_str(farm_id, "farm_id")
            rows = []
            for tank in self.config.bulk_tanks.values():
                if tank.farm_id != fid:
                    continue
                rows.append(
                    {
                        "bulk_tank_id": tank.bulk_tank_id,
                        "farm_id": tank.farm_id,
                        "label": tank.label,
                        "active": tank.active,
                    }
                )
            rows.sort(key=lambda row: row["bulk_tank_id"])
            return {"bulk_tanks": rows}
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_counterparties(self) -> dict:
        """List the stable institution references used on tenders and inbound wires.

        Args: None.

        Returns:
            {"counterparties": [...]} with institution_id, name and role for the cooperative, hauler,
            creamery, laboratory and regulator.
        """
        return {
            "counterparties": [
                {"institution_id": COOP_ID, "name": "Pequea Milk Cooperative", "role": "cooperative"},
                {"institution_id": HAULER_ID, "name": "Lancaster Milk Transit", "role": "hauler"},
                {"institution_id": PLANT_ID, "name": "Conestoga Creamery", "role": "creamery"},
                {"institution_id": LAB_ID, "name": "Keystone Milk Laboratory", "role": "laboratory"},
                {"institution_id": REGULATOR_ID, "name": "Pennsylvania Milk Sanitation", "role": "regulator"},
            ]
        }

    @tool
    def get_farm_status(
        self,
        farm_id: str,
        evaluation_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Preview the farm shipping gate derived from received regulator determinations.

        Args:
            farm_id: Member farm reference from list_member_farms, for example FARM-0142.
            evaluation_time: Timezone-aware ISO 8601 instant at which to evaluate the gate; defaults to
                current_time when omitted. Future instants only preview, nothing is persisted.

        Returns:
            farm_id, milk_class, active, evaluation_time, current_determination, pending_determination,
            active_suspension, current_status, warning_visible, tender_blocked, block_reason and evidence_stale.
        """
        try:
            fid = _check_str(farm_id, "farm_id")
            farm = self.config.member_farms.get(fid)
            if farm is None:
                raise _ToolError(
                    "FARM_NOT_FOUND",
                    f"Unknown member farm '{fid}'. Use list_member_farms to discover member farms.",
                    "farm_id",
                )
            if evaluation_time is None:
                at = self._now()
                at_text = self.config.current_time
            else:
                at = _parse_instant(evaluation_time, "evaluation_time")
                at_text = evaluation_time
            status = self._farm_status(fid, at)
            current = status["current_determination"]
            pending = status["pending_determination"]
            suspension = status["active_suspension"]
            return {
                "farm_id": fid,
                "milk_class": farm.milk_class,
                "active": farm.active,
                "evaluation_time": at_text,
                "current_determination": _wire(current, DETERMINATION_WIRE_KEYS) if current else None,
                "pending_determination": _wire(pending, DETERMINATION_WIRE_KEYS) if pending else None,
                "active_suspension": _wire(suspension, DETERMINATION_WIRE_KEYS) if suspension else None,
                "current_status": status["current_status"],
                "warning_visible": status["warning_visible"],
                "tender_blocked": status["tender_blocked"],
                "block_reason": status["block_reason"],
                "evidence_stale": status["evidence_stale"],
            }
        except Exception as exc:
            return _refusal(exc)

    # -- tender drafts -----------------------------------------------------

    @tool
    def create_tender_draft(
        self,
        farm_id: str,
        bulk_tank_id: str,
        pickup_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        pickup_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pickup_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        estimated_pounds: int,
    ) -> dict:
        """Save an unsent tender draft for a farm, tank and pickup window.

        Args:
            farm_id: Member farm reference from list_member_farms, for example FARM-0142; the farm must be
                active and not blocked by a current SUSPENDED determination.
            bulk_tank_id: Bulk tank reference from list_bulk_tanks for the same farm, for example TANK-0142.
            pickup_date: Calendar date (YYYY-MM-DD) in America/New_York that both window instants must fall on.
            pickup_window_start: Timezone-aware ISO 8601 instant, after current_time and before the end.
            pickup_window_end: Timezone-aware ISO 8601 instant, after the start and on pickup_date.
            estimated_pounds: Positive whole-pound estimate in lb.

        Returns:
            The OPEN draft (draft_id, coop_id, farm_id, bulk_tank_id, pickup_date, window instants,
            estimated_pounds, milk_class, hauler_id, draft_status) plus warning_visible; no tender_id is consumed.
        """
        try:
            fid = _check_str(farm_id, "farm_id")
            tank_id = _check_str(bulk_tank_id, "bulk_tank_id")
            pdate = _check_date_string(pickup_date, "pickup_date")
            start = _check_instant_string(pickup_window_start, "pickup_window_start")
            end = _check_instant_string(pickup_window_end, "pickup_window_end")
            pounds = _check_int(estimated_pounds, "estimated_pounds", minimum=1)
            now = self._now()
            values = {
                "farm_id": fid,
                "bulk_tank_id": tank_id,
                "pickup_date": pdate,
                "pickup_window_start": start,
                "pickup_window_end": end,
                "estimated_pounds": pounds,
            }
            resolved = self._validate_draft_candidate(values, now)
            farm = resolved["farm"]
            draft_id, seq = self._alloc_draft_id()
            draft = TenderDraft(
                draft_id=draft_id,
                coop_id=COOP_ID,
                farm_id=farm.farm_id,
                bulk_tank_id=tank_id,
                pickup_date=pdate,
                pickup_window_start=start,
                pickup_window_end=end,
                estimated_pounds=pounds,
                milk_class=farm.milk_class,
                hauler_id=HAULER_ID,
                draft_status="OPEN",
            )
            drafts = dict(self.config.tender_drafts)
            drafts[draft_id] = draft
            self.config.tender_drafts = drafts
            self.config.draft_seq = seq
            payload = self._draft_wire(draft)
            payload["warning_visible"] = resolved["status"]["warning_visible"]
            return payload
        except Exception as exc:
            return _refusal(exc)

    @tool
    def update_tender_draft(
        self,
        draft_id: str,
        farm_id: Optional[str] = None,
        bulk_tank_id: Optional[str] = None,
        pickup_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        pickup_window_start: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        pickup_window_end: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        estimated_pounds: Optional[int] = None,
    ) -> dict:
        """Correct an OPEN tender draft before any wire or tender business ID exists.

        Args:
            draft_id: OPEN draft identifier from create_tender_draft or list_tender_drafts.
            farm_id: Replacement member farm reference; omit to keep the current value.
            bulk_tank_id: Replacement bulk tank reference; omit to keep the current value. It must belong to
                the resulting farm, so supply it together with farm_id when changing farms.
            pickup_date: Replacement calendar date (YYYY-MM-DD) in America/New_York; omit to keep it.
            pickup_window_start: Replacement timezone-aware window start instant; omit to keep it.
            pickup_window_end: Replacement timezone-aware window end instant; omit to keep it.
            estimated_pounds: Replacement positive whole-pound estimate in lb; omit to keep it.

        Returns:
            The updated OPEN draft with the same fields as create_tender_draft plus warning_visible; the
            complete result is revalidated, including the farm gate and the still-future window.
        """
        try:
            did = _check_str(draft_id, "draft_id")
            draft = self.config.tender_drafts.get(did)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"Unknown tender draft '{did}'. Use list_tender_drafts to see OPEN drafts.",
                    "draft_id",
                )
            if draft.draft_status != "OPEN":
                raise _ToolError(
                    "DRAFT_EXPORTED",
                    f"Tender draft {did} was already exported and is immutable; export a new version of its tender instead.",
                    "draft_id",
                )
            supplied = {
                "farm_id": farm_id,
                "bulk_tank_id": bulk_tank_id,
                "pickup_date": pickup_date,
                "pickup_window_start": pickup_window_start,
                "pickup_window_end": pickup_window_end,
                "estimated_pounds": estimated_pounds,
            }
            if all(value is None for value in supplied.values()):
                raise _ToolError(
                    "NO_CHANGES",
                    "Supply at least one of farm_id, bulk_tank_id, pickup_date, pickup_window_start, "
                    "pickup_window_end or estimated_pounds.",
                    "draft_id",
                )
            values = {
                "farm_id": draft.farm_id,
                "bulk_tank_id": draft.bulk_tank_id,
                "pickup_date": draft.pickup_date,
                "pickup_window_start": draft.pickup_window_start,
                "pickup_window_end": draft.pickup_window_end,
                "estimated_pounds": draft.estimated_pounds,
            }
            if farm_id is not None:
                values["farm_id"] = _check_str(farm_id, "farm_id")
            if bulk_tank_id is not None:
                values["bulk_tank_id"] = _check_str(bulk_tank_id, "bulk_tank_id")
            if pickup_date is not None:
                values["pickup_date"] = _check_date_string(pickup_date, "pickup_date")
            if pickup_window_start is not None:
                values["pickup_window_start"] = _check_instant_string(
                    pickup_window_start, "pickup_window_start"
                )
            if pickup_window_end is not None:
                values["pickup_window_end"] = _check_instant_string(pickup_window_end, "pickup_window_end")
            if estimated_pounds is not None:
                values["estimated_pounds"] = _check_int(estimated_pounds, "estimated_pounds", minimum=1)
            now = self._now()
            resolved = self._validate_draft_candidate(values, now)
            farm = resolved["farm"]
            updated = draft.model_copy(
                update={
                    "farm_id": farm.farm_id,
                    "bulk_tank_id": values["bulk_tank_id"],
                    "pickup_date": values["pickup_date"],
                    "pickup_window_start": values["pickup_window_start"],
                    "pickup_window_end": values["pickup_window_end"],
                    "estimated_pounds": values["estimated_pounds"],
                    "milk_class": farm.milk_class,
                }
            )
            TenderDraft(**updated.model_dump())
            drafts = dict(self.config.tender_drafts)
            drafts[did] = updated
            self.config.tender_drafts = drafts
            payload = self._draft_wire(updated)
            payload["warning_visible"] = resolved["status"]["warning_visible"]
            return payload
        except Exception as exc:
            return _refusal(exc)

    @tool
    def discard_tender_draft(self, draft_id: str) -> dict:
        """Discard an unsent OPEN tender draft without consuming a tender ID or creating a wire.

        Args:
            draft_id: OPEN draft identifier from create_tender_draft or list_tender_drafts.

        Returns:
            {"draft_id": ..., "discarded": true}; the draft leaves no version and no audit wire behind.
        """
        try:
            did = _check_str(draft_id, "draft_id")
            draft = self.config.tender_drafts.get(did)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"Unknown tender draft '{did}'. Use list_tender_drafts to see OPEN drafts.",
                    "draft_id",
                )
            if draft.draft_status != "OPEN":
                raise _ToolError(
                    "DRAFT_EXPORTED",
                    f"Tender draft {did} was already exported and cannot be discarded; withdraw its tender instead.",
                    "draft_id",
                )
            drafts = dict(self.config.tender_drafts)
            del drafts[did]
            self.config.tender_drafts = drafts
            return {"draft_id": did, "discarded": True}
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_tender_drafts(self) -> dict:
        """List editable OPEN tender drafts with their farm gate state.

        Args: None.

        Returns:
            {"drafts": [...]} ordered by draft_id with every draft field plus warning_visible,
            tender_blocked and block_reason computed at current_time; EXPORTED drafts are not listed.
        """
        try:
            now = self._now()
            rows = []
            for draft_id in sorted(self.config.tender_drafts):
                draft = self.config.tender_drafts[draft_id]
                if draft.draft_status != "OPEN":
                    continue
                status = self._farm_status(draft.farm_id, now)
                payload = self._draft_wire(draft)
                payload["warning_visible"] = status["warning_visible"]
                payload["tender_blocked"] = status["tender_blocked"]
                payload["block_reason"] = status["block_reason"]
                rows.append(payload)
            return {"drafts": rows}
        except Exception as exc:
            return _refusal(exc)

    # -- load tenders ------------------------------------------------------

    @tool
    def export_load_tender(
        self,
        draft_id: Optional[str] = None,
        tender_id: Optional[str] = None,
        withdraw: bool = False,
        estimated_pounds: Optional[int] = None,
    ) -> dict:
        """Emit the load-tender wire to Lancaster Milk Transit for a new draft, a correction or a withdrawal.

        Args:
            draft_id: OPEN draft identifier for a first export; provide exactly one of draft_id or tender_id.
            tender_id: Existing tender business ID (for example LT-2026-0719) for a correction or withdrawal.
            withdraw: False exports an ISSUED version; true exports a terminal WITHDRAWN version. Default false.
            estimated_pounds: Replacement positive whole-pound estimate in lb for an ISSUED correction only;
                it must differ from the current version and must be omitted for a new draft or a withdrawal.

        Returns:
            Exactly the 12 wire fields (tender_id, version, coop_id, farm_id, bulk_tank_id, pickup_date,
            pickup_window_start, pickup_window_end, estimated_pounds, milk_class, hauler_id, tender_status).
        """
        try:
            withdraw_flag = _check_bool(withdraw, "withdraw")
            if (draft_id is None) == (tender_id is None):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "Provide exactly one of draft_id or tender_id.",
                    "draft_id",
                )
            now = self._now()
            if draft_id is not None:
                did = _check_str(draft_id, "draft_id")
                if withdraw_flag:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "withdraw true requires tender_id; an unsent draft is discarded with discard_tender_draft.",
                        "withdraw",
                    )
                if estimated_pounds is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "estimated_pounds must be omitted when exporting a new draft; correct the draft with "
                        "update_tender_draft first.",
                        "estimated_pounds",
                    )
                draft = self.config.tender_drafts.get(did)
                if draft is None:
                    raise _ToolError(
                        "DRAFT_NOT_FOUND",
                        f"Unknown tender draft '{did}'. Use list_tender_drafts to see OPEN drafts.",
                        "draft_id",
                    )
                if draft.draft_status != "OPEN":
                    raise _ToolError(
                        "DRAFT_EXPORTED",
                        f"Tender draft {did} was already exported; export a correction or withdrawal against its tender_id.",
                        "draft_id",
                    )
                values = {
                    "farm_id": draft.farm_id,
                    "bulk_tank_id": draft.bulk_tank_id,
                    "pickup_date": draft.pickup_date,
                    "pickup_window_start": draft.pickup_window_start,
                    "pickup_window_end": draft.pickup_window_end,
                    "estimated_pounds": draft.estimated_pounds,
                }
                resolved = self._validate_draft_candidate(values, now)
                farm = resolved["farm"]
                new_id, suffix = self._alloc_tender_id(values["pickup_date"])
                record = LoadTender(
                    tender_id=new_id,
                    version=1,
                    coop_id=COOP_ID,
                    farm_id=farm.farm_id,
                    bulk_tank_id=draft.bulk_tank_id,
                    pickup_date=draft.pickup_date,
                    pickup_window_start=draft.pickup_window_start,
                    pickup_window_end=draft.pickup_window_end,
                    estimated_pounds=draft.estimated_pounds,
                    milk_class=farm.milk_class,
                    hauler_id=HAULER_ID,
                    tender_status="ISSUED",
                )
                tenders = dict(self.config.load_tenders)
                tenders[_version_key(record.tender_id, record.version)] = record
                drafts = dict(self.config.tender_drafts)
                drafts[did] = draft.model_copy(update={"draft_status": "EXPORTED"})
                self.config.load_tenders = tenders
                self.config.tender_drafts = drafts
                if int(draft.pickup_date[:4]) == 2026:
                    self.config.tender_seq = suffix
                return _wire(record, TENDER_WIRE_KEYS)

            tid = _check_str(tender_id, "tender_id")
            versions = [rec for rec in self.config.load_tenders.values() if rec.tender_id == tid]
            if not versions:
                raise _ToolError(
                    "TENDER_NOT_FOUND",
                    f"Unknown load tender '{tid}'. Use list_load_tenders to see stored tenders.",
                    "tender_id",
                )
            versions.sort(key=lambda rec: rec.version)
            latest = versions[-1]
            if latest.tender_status == "WITHDRAWN":
                raise _ToolError(
                    "TENDER_TERMINAL",
                    f"Load tender {tid} version {latest.version} is WITHDRAWN; that tender_id is terminal and no "
                    f"later version may be created. Draft a new tender for the farm.",
                    "tender_id",
                )
            start = _parse_instant(latest.pickup_window_start, "pickup_window_start")
            if now >= start:
                raise _ToolError(
                    "PICKUP_WINDOW_STARTED",
                    f"Load tender {tid} version {latest.version} has pickup_window_start "
                    f"{latest.pickup_window_start}, which is not after current_time {self.config.current_time}; "
                    f"no correction or withdrawal is possible at that tender_id.",
                    "tender_id",
                )
            if withdraw_flag:
                if estimated_pounds is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "estimated_pounds must be omitted for a withdrawal.",
                        "estimated_pounds",
                    )
                record = latest.model_copy(
                    update={"version": latest.version + 1, "tender_status": "WITHDRAWN"}
                )
            else:
                if estimated_pounds is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "estimated_pounds is required for an ISSUED correction of an existing tender.",
                        "estimated_pounds",
                    )
                pounds = _check_int(estimated_pounds, "estimated_pounds", minimum=1)
                if pounds == latest.estimated_pounds:
                    raise _ToolError(
                        "NO_CHANGE",
                        f"estimated_pounds {pounds} equals the current value on version {latest.version}; "
                        f"supply a different estimate to export a correction.",
                        "estimated_pounds",
                    )
                record = latest.model_copy(
                    update={
                        "version": latest.version + 1,
                        "estimated_pounds": pounds,
                        "tender_status": "ISSUED",
                    }
                )
            LoadTender(**record.model_dump())
            tenders = dict(self.config.load_tenders)
            tenders[_version_key(record.tender_id, record.version)] = record
            self.config.load_tenders = tenders
            return _wire(record, TENDER_WIRE_KEYS)
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_load_tenders(self, tender_id: Optional[str] = None, farm_id: Optional[str] = None) -> dict:
        """Read stored load-tender versions with wire values and current or terminal state.

        Args:
            tender_id: Optional tender business ID (for example LT-2026-0719) to read every version of it.
            farm_id: Optional member farm reference to read every tender version naming that farm.

        Returns:
            {"tenders": [...]} ordered by tender_id then version; each row carries the 12 wire fields plus
            is_current (that version is the highest and ISSUED) and is_terminal (highest version WITHDRAWN).
        """
        try:
            wanted_id = _check_str(tender_id, "tender_id") if tender_id is not None else None
            wanted_farm = _check_str(farm_id, "farm_id") if farm_id is not None else None
            grouped: Dict[str, List[LoadTender]] = {}
            for rec in self.config.load_tenders.values():
                if wanted_id is not None and rec.tender_id != wanted_id:
                    continue
                if wanted_farm is not None and rec.farm_id != wanted_farm:
                    continue
                grouped.setdefault(rec.tender_id, []).append(rec)
            rows = []
            for business_id in sorted(grouped):
                versions = sorted(grouped[business_id], key=lambda rec: rec.version)
                latest = versions[-1]
                is_terminal = latest.tender_status == "WITHDRAWN"
                for rec in versions:
                    payload = _wire(rec, TENDER_WIRE_KEYS)
                    payload["is_current"] = rec.version == latest.version and latest.tender_status == "ISSUED"
                    payload["is_terminal"] = is_terminal
                    rows.append(payload)
            return {"tenders": rows}
        except Exception as exc:
            return _refusal(exc)

    # -- inbound: laboratory results ---------------------------------------

    @tool
    def import_lab_result(
        self,
        lab_result_id: str,
        version: int,
        sample_order_id: str,
        sample_order_version: int,
        sample_id: str,
        farm_id: str,
        creamery_id: str,
        delivery_receipt_id: str,
        delivery_receipt_version: int,
        lab_id: str,
        tested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        somatic_cell_count: int,
        butterfat_pct: float,
        protein_pct: float,
        antibiotic_residue: AntibioticResidue,
        result_status: ResultStatus,
    ) -> dict:
        """Receive a Keystone Milk Laboratory result wire verbatim; the parameters are the wire keys.

        Args:
            lab_result_id: Lab result business identifier from the laboratory wire.
            version: Version starting at 1; later corrections or a void must use the previous version plus 1.
            sample_order_id: Upstream sample order reference, stored verbatim.
            sample_order_version: Exact upstream sample order version referenced by the result.
            sample_id: Sample identity from the laboratory wire.
            farm_id: Known member farm reference, for example FARM-0142.
            creamery_id: Must be PLANT-CON-01.
            delivery_receipt_id: Upstream delivery receipt reference, stored verbatim.
            delivery_receipt_version: Exact upstream delivery receipt version referenced by the result.
            lab_id: Must be LAB-KEY-01.
            tested_at: Timezone-aware test instant, not later than current_time; preserved on corrections.
            somatic_cell_count: Somatic cell count in cells/mL; non-negative integer.
            butterfat_pct: Butterfat percentage 0-100 with at most two decimals.
            protein_pct: Protein percentage 0-100 with at most two decimals.
            antibiotic_residue: NEGATIVE, POSITIVE or INCONCLUSIVE.
            result_status: FINAL for version 1, then CORRECTED or VOID; VOID is terminal.

        Returns:
            {"imported": true, "is_current": bool, "record": {...16 wire fields...}}; use
            list_received_lab_results to read every stored version.
        """
        try:
            rid = _check_str(lab_result_id, "lab_result_id")
            ver = _check_int(version, "version", minimum=1)
            order_id = _check_str(sample_order_id, "sample_order_id")
            order_version = _check_int(sample_order_version, "sample_order_version", minimum=1)
            sample = _check_str(sample_id, "sample_id")
            fid = _check_str(farm_id, "farm_id")
            cid = _check_str(creamery_id, "creamery_id")
            receipt_id = _check_str(delivery_receipt_id, "delivery_receipt_id")
            receipt_version = _check_int(delivery_receipt_version, "delivery_receipt_version", minimum=1)
            lab = _check_str(lab_id, "lab_id")
            tested = _check_instant_string(tested_at, "tested_at")
            scc = _check_int(somatic_cell_count, "somatic_cell_count", minimum=0)
            fat = _check_number(butterfat_pct, "butterfat_pct", 2, minimum=0, maximum=100)
            protein = _check_number(protein_pct, "protein_pct", 2, minimum=0, maximum=100)
            antibiotic = _check_enum(antibiotic_residue, ANTIBIOTIC_VALUES, "antibiotic_residue")
            status = _check_enum(result_status, RESULT_STATUS_VALUES, "result_status")

            if cid != PLANT_ID:
                raise _ToolError(
                    "WRONG_CREAMERY",
                    f"creamery_id must be {PLANT_ID}; got '{cid}'.",
                    "creamery_id",
                )
            if lab != LAB_ID:
                raise _ToolError("WRONG_LAB", f"lab_id must be {LAB_ID}; got '{lab}'.", "lab_id")
            if fid not in self.config.member_farms:
                raise _ToolError(
                    "FARM_NOT_FOUND",
                    f"Unknown member farm '{fid}'. Use list_member_farms to discover member farms.",
                    "farm_id",
                )
            now = self._now()
            if _to_dt(tested) > now:
                raise _ToolError(
                    "EVENT_IN_FUTURE",
                    f"tested_at {tested} is later than current_time {self.config.current_time}; a result cannot be "
                    f"received before it was tested.",
                    "tested_at",
                )

            values: Dict[str, object] = {
                "lab_result_id": rid,
                "version": ver,
                "sample_order_id": order_id,
                "sample_order_version": order_version,
                "sample_id": sample,
                "farm_id": fid,
                "creamery_id": cid,
                "delivery_receipt_id": receipt_id,
                "delivery_receipt_version": receipt_version,
                "lab_id": lab,
                "tested_at": tested,
                "somatic_cell_count": scc,
                "butterfat_pct": fat,
                "protein_pct": protein,
                "antibiotic_residue": antibiotic,
                "result_status": status,
            }
            key = _version_key(rid, ver)
            existing = self.config.received_lab_results.get(key)
            if existing is not None:
                if _same_wire(existing, values, LAB_WIRE_KEYS, ("tested_at",)):
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        f"Lab result {rid} version {ver} is already stored with identical values; no new copy was written.",
                        "version",
                    )
                raise _ToolError(
                    "VERSION_OUT_OF_ORDER",
                    f"Lab result {rid} version {ver} is already stored with different values; a correction must use "
                    f"the next version number.",
                    "version",
                )
            rows = sorted(
                [
                    rec
                    for rec in self.config.received_lab_results.values()
                    if rec.lab_result_id == rid
                ],
                key=lambda rec: rec.version,
            )
            if not rows:
                if ver != 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Lab result {rid} has no stored versions; the first import must be version 1, not {ver}.",
                        "version",
                    )
                if status != "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"The first version of lab result {rid} must be FINAL; got '{status}'.",
                        "result_status",
                    )
            else:
                latest = rows[-1]
                if latest.result_status == "VOID":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"Lab result {rid} version {latest.version} is VOID; that lab_result_id is terminal and no "
                        f"later version may be imported.",
                        "lab_result_id",
                    )
                if ver != latest.version + 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Lab result {rid} is at version {latest.version}; the next import must be version "
                        f"{latest.version + 1}, not {ver}.",
                        "version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"A later version of lab result {rid} must be CORRECTED or VOID; got '{status}'.",
                        "result_status",
                    )
                for field in (
                    "sample_order_id",
                    "sample_id",
                    "farm_id",
                    "creamery_id",
                    "delivery_receipt_id",
                    "lab_id",
                ):
                    if getattr(latest, field) != values[field]:
                        raise _ToolError(
                            "IMMUTABLE_FIELD_CHANGED",
                            f"A correction of lab result {rid} must preserve {field} '{getattr(latest, field)}'; "
                            f"got '{values[field]}'. A wrong sample identity needs a new lab_result_id.",
                            field,
                        )
                if not _instants_equal(latest.tested_at, tested):
                    raise _ToolError(
                        "IMMUTABLE_FIELD_CHANGED",
                        f"A correction of lab result {rid} must preserve tested_at '{latest.tested_at}'; got "
                        f"'{tested}'. A wrong event time needs a new lab_result_id.",
                        "tested_at",
                    )

            record = ReceivedLabResult(**values)
            store = dict(self.config.received_lab_results)
            store[key] = record
            self.config.received_lab_results = store
            highest = max(rec.version for rec in store.values() if rec.lab_result_id == rid)
            return {
                "imported": True,
                "is_current": record.version == highest and record.result_status in ("FINAL", "CORRECTED"),
                "record": _wire(record, LAB_WIRE_KEYS),
            }
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_received_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read stored laboratory result versions with every received wire field.

        Args:
            lab_result_id: Optional lab result business ID to read every version of one result.
            farm_id: Optional member farm reference to read every stored result for that farm.
            version: Optional exact version filter.

        Returns:
            {"lab_results": [...]} ordered by lab_result_id then version; each row carries the 16 wire fields
            plus is_current (highest version and FINAL or CORRECTED); a latest VOID leaves no current version.
        """
        try:
            wanted_id = _check_str(lab_result_id, "lab_result_id") if lab_result_id is not None else None
            wanted_farm = _check_str(farm_id, "farm_id") if farm_id is not None else None
            wanted_version = _check_int(version, "version", minimum=1) if version is not None else None
            rows = []
            for rec in self.config.received_lab_results.values():
                if wanted_id is not None and rec.lab_result_id != wanted_id:
                    continue
                if wanted_farm is not None and rec.farm_id != wanted_farm:
                    continue
                if wanted_version is not None and rec.version != wanted_version:
                    continue
                rows.append(rec)
            rows.sort(key=lambda rec: (rec.lab_result_id, rec.version))
            highest: Dict[str, int] = {}
            for rec in self.config.received_lab_results.values():
                highest[rec.lab_result_id] = max(highest.get(rec.lab_result_id, 0), rec.version)
            payloads = []
            for rec in rows:
                payload = _wire(rec, LAB_WIRE_KEYS)
                payload["is_current"] = (
                    rec.version == highest[rec.lab_result_id]
                    and rec.result_status in ("FINAL", "CORRECTED")
                )
                payloads.append(payload)
            return {"lab_results": payloads}
        except Exception as exc:
            return _refusal(exc)

    # -- inbound: intake reports -------------------------------------------

    @tool
    def import_intake_report(
        self,
        intake_report_id: str,
        version: int,
        creamery_id: str,
        delivery_receipt_id: str,
        delivery_receipt_version: int,
        farm_id: str,
        lab_result_id: str,
        lab_result_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        received_pounds: int,
        accepted_pounds: int,
        temperature_f: float,
        acceptance_status: AcceptanceStatus,
        hold_reason: Optional[HoldReason],
        report_status: ReportStatus,
    ) -> dict:
        """Receive a Conestoga Creamery intake report wire verbatim; the parameters are the wire keys.

        Args:
            intake_report_id: Intake report business identifier from the creamery wire.
            version: Version starting at 1; later corrections or a void must use the previous version plus 1.
            creamery_id: Must be PLANT-CON-01.
            delivery_receipt_id: Upstream delivery receipt reference, stored verbatim.
            delivery_receipt_version: Exact upstream delivery receipt version referenced by the report.
            farm_id: Known member farm reference, for example FARM-0142.
            lab_result_id: Upstream lab result reference, stored verbatim.
            lab_result_version: Exact upstream lab result version referenced by the report.
            received_at: Timezone-aware plant intake instant, not later than current_time; preserved on corrections.
            received_pounds: Whole pounds received, non-negative integer.
            accepted_pounds: Whole pounds accepted, non-negative and not greater than received_pounds.
            temperature_f: Milk temperature in degrees Fahrenheit with at most one decimal.
            acceptance_status: ACCEPTED, HELD or REJECTED.
            hold_reason: Null exactly when ACCEPTED; otherwise ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION,
                SEAL_TAMPER or OTHER.
            report_status: FINAL for version 1, then CORRECTED or VOID; VOID is terminal.

        Returns:
            {"imported": true, "is_current": bool, "record": {...15 wire fields...}}; HELD and REJECTED stay
            visible and never change the farm shipping gate.
        """
        try:
            rid = _check_str(intake_report_id, "intake_report_id")
            ver = _check_int(version, "version", minimum=1)
            cid = _check_str(creamery_id, "creamery_id")
            receipt_id = _check_str(delivery_receipt_id, "delivery_receipt_id")
            receipt_version = _check_int(delivery_receipt_version, "delivery_receipt_version", minimum=1)
            fid = _check_str(farm_id, "farm_id")
            lab_result = _check_str(lab_result_id, "lab_result_id")
            lab_version = _check_int(lab_result_version, "lab_result_version", minimum=1)
            received = _check_instant_string(received_at, "received_at")
            received_pounds_value = _check_int(received_pounds, "received_pounds", minimum=0)
            accepted_pounds_value = _check_int(accepted_pounds, "accepted_pounds", minimum=0)
            temperature = _check_number(temperature_f, "temperature_f", 1)
            acceptance = _check_enum(acceptance_status, ACCEPTANCE_VALUES, "acceptance_status")
            if hold_reason is None:
                hold = None
            else:
                hold = _check_enum(hold_reason, HOLD_REASON_VALUES, "hold_reason")
            status = _check_enum(report_status, REPORT_STATUS_VALUES, "report_status")

            if cid != PLANT_ID:
                raise _ToolError(
                    "WRONG_CREAMERY",
                    f"creamery_id must be {PLANT_ID}; got '{cid}'.",
                    "creamery_id",
                )
            if fid not in self.config.member_farms:
                raise _ToolError(
                    "FARM_NOT_FOUND",
                    f"Unknown member farm '{fid}'. Use list_member_farms to discover member farms.",
                    "farm_id",
                )
            if accepted_pounds_value > received_pounds_value:
                raise _ToolError(
                    "INVALID_POUNDS",
                    f"accepted_pounds {accepted_pounds_value} must not exceed received_pounds "
                    f"{received_pounds_value}.",
                    "accepted_pounds",
                )
            if acceptance == "ACCEPTED" and hold is not None:
                raise _ToolError(
                    "INVALID_HOLD_REASON",
                    f"hold_reason must be null when acceptance_status is ACCEPTED; got '{hold}'.",
                    "hold_reason",
                )
            if acceptance != "ACCEPTED" and hold is None:
                raise _ToolError(
                    "INVALID_HOLD_REASON",
                    f"hold_reason is required when acceptance_status is {acceptance}; accepted values are "
                    f"{', '.join(HOLD_REASON_VALUES)}.",
                    "hold_reason",
                )
            now = self._now()
            if _to_dt(received) > now:
                raise _ToolError(
                    "EVENT_IN_FUTURE",
                    f"received_at {received} is later than current_time {self.config.current_time}; intake cannot be "
                    f"recorded before it happened.",
                    "received_at",
                )

            values: Dict[str, object] = {
                "intake_report_id": rid,
                "version": ver,
                "creamery_id": cid,
                "delivery_receipt_id": receipt_id,
                "delivery_receipt_version": receipt_version,
                "farm_id": fid,
                "lab_result_id": lab_result,
                "lab_result_version": lab_version,
                "received_at": received,
                "received_pounds": received_pounds_value,
                "accepted_pounds": accepted_pounds_value,
                "temperature_f": temperature,
                "acceptance_status": acceptance,
                "hold_reason": hold,
                "report_status": status,
            }
            key = _version_key(rid, ver)
            existing = self.config.received_intake_reports.get(key)
            if existing is not None:
                if _same_wire(existing, values, INTAKE_WIRE_KEYS, ("received_at",)):
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        f"Intake report {rid} version {ver} is already stored with identical values; no new copy was written.",
                        "version",
                    )
                raise _ToolError(
                    "VERSION_OUT_OF_ORDER",
                    f"Intake report {rid} version {ver} is already stored with different values; a correction must "
                    f"use the next version number.",
                    "version",
                )
            rows = sorted(
                [
                    rec
                    for rec in self.config.received_intake_reports.values()
                    if rec.intake_report_id == rid
                ],
                key=lambda rec: rec.version,
            )
            if not rows:
                if ver != 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Intake report {rid} has no stored versions; the first import must be version 1, not {ver}.",
                        "version",
                    )
                if status != "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"The first version of intake report {rid} must be FINAL; got '{status}'.",
                        "report_status",
                    )
            else:
                latest = rows[-1]
                if latest.report_status == "VOID":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"Intake report {rid} version {latest.version} is VOID; that intake_report_id is terminal and "
                        f"no later version may be imported.",
                        "intake_report_id",
                    )
                if ver != latest.version + 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Intake report {rid} is at version {latest.version}; the next import must be version "
                        f"{latest.version + 1}, not {ver}.",
                        "version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"A later version of intake report {rid} must be CORRECTED or VOID; got '{status}'.",
                        "report_status",
                    )
                for field in ("delivery_receipt_id", "farm_id", "creamery_id", "lab_result_id"):
                    if getattr(latest, field) != values[field]:
                        raise _ToolError(
                            "IMMUTABLE_FIELD_CHANGED",
                            f"A correction of intake report {rid} must preserve {field} '{getattr(latest, field)}'; "
                            f"got '{values[field]}'. A wrong load or farm identity needs a new intake_report_id.",
                            field,
                        )
                if not _instants_equal(latest.received_at, received):
                    raise _ToolError(
                        "IMMUTABLE_FIELD_CHANGED",
                        f"A correction of intake report {rid} must preserve received_at '{latest.received_at}'; got "
                        f"'{received}'. A wrong event time needs a new intake_report_id.",
                        "received_at",
                    )

            record = ReceivedIntakeReport(**values)
            store = dict(self.config.received_intake_reports)
            store[key] = record
            self.config.received_intake_reports = store
            highest = max(rec.version for rec in store.values() if rec.intake_report_id == rid)
            return {
                "imported": True,
                "is_current": record.version == highest and record.report_status in ("FINAL", "CORRECTED"),
                "record": _wire(record, INTAKE_WIRE_KEYS),
            }
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_received_intake_reports(
        self,
        intake_report_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read stored creamery intake report versions with every received wire field.

        Args:
            intake_report_id: Optional intake report business ID to read every version of one report.
            farm_id: Optional member farm reference to read every stored report for that farm.
            version: Optional exact version filter.

        Returns:
            {"intake_reports": [...]} ordered by intake_report_id then version; each row carries the 15 wire
            fields plus is_current (highest version and FINAL or CORRECTED). HELD and REJECTED stay unchanged.
        """
        try:
            wanted_id = (
                _check_str(intake_report_id, "intake_report_id") if intake_report_id is not None else None
            )
            wanted_farm = _check_str(farm_id, "farm_id") if farm_id is not None else None
            wanted_version = _check_int(version, "version", minimum=1) if version is not None else None
            rows = []
            for rec in self.config.received_intake_reports.values():
                if wanted_id is not None and rec.intake_report_id != wanted_id:
                    continue
                if wanted_farm is not None and rec.farm_id != wanted_farm:
                    continue
                if wanted_version is not None and rec.version != wanted_version:
                    continue
                rows.append(rec)
            rows.sort(key=lambda rec: (rec.intake_report_id, rec.version))
            highest: Dict[str, int] = {}
            for rec in self.config.received_intake_reports.values():
                highest[rec.intake_report_id] = max(highest.get(rec.intake_report_id, 0), rec.version)
            payloads = []
            for rec in rows:
                payload = _wire(rec, INTAKE_WIRE_KEYS)
                payload["is_current"] = (
                    rec.version == highest[rec.intake_report_id]
                    and rec.report_status in ("FINAL", "CORRECTED")
                )
                payloads.append(payload)
            return {"intake_reports": payloads}
        except Exception as exc:
            return _refusal(exc)

    # -- inbound: compliance determinations --------------------------------

    @tool
    def import_compliance_determination(
        self,
        determination_id: str,
        version: int,
        coop_id: str,
        farm_id: str,
        creamery_id: str,
        related_intake_report_id: str,
        related_intake_report_version: int,
        regulator_id: str,
        determination: DeterminationKind,
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        expires_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        reason_code: ReasonCode,
        determination_status: DeterminationStatus,
    ) -> dict:
        """Receive a Pennsylvania Milk Sanitation determination wire verbatim; the parameters are the wire keys.

        Args:
            determination_id: Determination business identifier from the regulator wire.
            version: Version starting at 1; corrections or a withdrawal must use the previous version plus 1.
            coop_id: Addressed cooperative; must be COOP-PEQ-01.
            farm_id: Known member farm reference, for example FARM-0142.
            creamery_id: Creamery reference associated with the reviewed load.
            related_intake_report_id: Upstream intake report reference, stored verbatim.
            related_intake_report_version: Exact upstream intake report version reviewed by the regulator.
            regulator_id: Must be REG-PA-01.
            determination: CLEARED, WARNING, SUSPENDED or REINSTATED.
            effective_at: Timezone-aware instant the determination takes effect; may be in the future and then
                stays pending; preserved on corrections.
            expires_at: Timezone-aware lapse instant strictly after effective_at, or null for no expiry.
            reason_code: ROUTINE_REVIEW, ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER.
            determination_status: FINAL for version 1, then CORRECTED or WITHDRAWN; WITHDRAWN is terminal.

        Returns:
            {"imported": true, "is_current_version", "is_farm_current", "is_blocking_suspension",
            "evidence_stale", "record": {...13 wire fields...}}; a SUSPENDED result blocks new tenders for the farm.
        """
        try:
            did = _check_str(determination_id, "determination_id")
            ver = _check_int(version, "version", minimum=1)
            cid = _check_str(coop_id, "coop_id")
            fid = _check_str(farm_id, "farm_id")
            creamery = _check_str(creamery_id, "creamery_id")
            report_id = _check_str(related_intake_report_id, "related_intake_report_id")
            report_version = _check_int(
                related_intake_report_version, "related_intake_report_version", minimum=1
            )
            regulator = _check_str(regulator_id, "regulator_id")
            kind = _check_enum(determination, DETERMINATION_VALUES, "determination")
            effective = _check_instant_string(effective_at, "effective_at")
            if expires_at is None:
                expires = None
            else:
                expires = _check_instant_string(expires_at, "expires_at")
            reason = _check_enum(reason_code, REASON_CODE_VALUES, "reason_code")
            status = _check_enum(determination_status, DETERMINATION_STATUS_VALUES, "determination_status")

            if cid != COOP_ID:
                raise _ToolError(
                    "WRONG_RECIPIENT",
                    f"coop_id must be {COOP_ID}; this console only accepts determinations addressed to the Pequea "
                    f"Milk Cooperative.",
                    "coop_id",
                )
            if regulator != REGULATOR_ID:
                raise _ToolError(
                    "WRONG_REGULATOR",
                    f"regulator_id must be {REGULATOR_ID}; got '{regulator}'.",
                    "regulator_id",
                )
            if fid not in self.config.member_farms:
                raise _ToolError(
                    "FARM_NOT_FOUND",
                    f"Unknown member farm '{fid}'. Use list_member_farms to discover member farms.",
                    "farm_id",
                )
            if expires is not None and _to_dt(expires) <= _to_dt(effective):
                raise _ToolError(
                    "INVALID_EXPIRY",
                    f"expires_at {expires} must be after effective_at {effective}.",
                    "expires_at",
                )
            held_report = self.config.received_intake_reports.get(
                _version_key(report_id, report_version)
            )
            if held_report is not None and _to_dt(effective) < _to_dt(held_report.received_at):
                raise _ToolError(
                    "INVALID_EFFECTIVE_AT",
                    f"effective_at {effective} must not precede received_at {held_report.received_at} of intake "
                    f"report {report_id} version {report_version}.",
                    "effective_at",
                )

            values: Dict[str, object] = {
                "determination_id": did,
                "version": ver,
                "coop_id": cid,
                "farm_id": fid,
                "creamery_id": creamery,
                "related_intake_report_id": report_id,
                "related_intake_report_version": report_version,
                "regulator_id": regulator,
                "determination": kind,
                "effective_at": effective,
                "expires_at": expires,
                "reason_code": reason,
                "determination_status": status,
            }
            key = _version_key(did, ver)
            existing = self.config.received_compliance_determinations.get(key)
            if existing is not None:
                if _same_wire(existing, values, DETERMINATION_WIRE_KEYS, ("effective_at", "expires_at")):
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        f"Determination {did} version {ver} is already stored with identical values; no new copy was written.",
                        "version",
                    )
                raise _ToolError(
                    "VERSION_OUT_OF_ORDER",
                    f"Determination {did} version {ver} is already stored with different values; a correction must "
                    f"use the next version number.",
                    "version",
                )
            rows = sorted(
                [
                    rec
                    for rec in self.config.received_compliance_determinations.values()
                    if rec.determination_id == did
                ],
                key=lambda rec: rec.version,
            )
            if not rows:
                if ver != 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Determination {did} has no stored versions; the first import must be version 1, not {ver}.",
                        "version",
                    )
                if status != "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"The first version of determination {did} must be FINAL; got '{status}'.",
                        "determination_status",
                    )
            else:
                latest = rows[-1]
                if latest.determination_status == "WITHDRAWN":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"Determination {did} version {latest.version} is WITHDRAWN; that determination_id is "
                        f"terminal and no later version may be imported.",
                        "determination_id",
                    )
                if ver != latest.version + 1:
                    raise _ToolError(
                        "VERSION_OUT_OF_ORDER",
                        f"Determination {did} is at version {latest.version}; the next import must be version "
                        f"{latest.version + 1}, not {ver}.",
                        "version",
                    )
                if status not in ("CORRECTED", "WITHDRAWN"):
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"A later version of determination {did} must be CORRECTED or WITHDRAWN; got '{status}'.",
                        "determination_status",
                    )
                for field in (
                    "coop_id",
                    "farm_id",
                    "creamery_id",
                    "related_intake_report_id",
                    "regulator_id",
                ):
                    if getattr(latest, field) != values[field]:
                        raise _ToolError(
                            "IMMUTABLE_FIELD_CHANGED",
                            f"A correction of determination {did} must preserve {field} '{getattr(latest, field)}'; "
                            f"got '{values[field]}'. A wrong farm or reviewed load needs a new determination_id.",
                            field,
                        )
                if not _instants_equal(latest.effective_at, effective):
                    raise _ToolError(
                        "IMMUTABLE_FIELD_CHANGED",
                        f"A correction of determination {did} must preserve effective_at '{latest.effective_at}'; "
                        f"got '{effective}'. A wrong effective time needs a new determination_id.",
                        "effective_at",
                    )

            record = ReceivedComplianceDetermination(**values)
            store = dict(self.config.received_compliance_determinations)
            store[key] = record
            self.config.received_compliance_determinations = store
            now = self._now()
            farm_status = self._farm_status(fid, now)
            current = farm_status["current_determination"]
            suspension = farm_status["active_suspension"]
            highest = max(rec.version for rec in store.values() if rec.determination_id == did)
            return {
                "imported": True,
                "is_current_version": record.version == highest
                and record.determination_status in ("FINAL", "CORRECTED"),
                "is_farm_current": current is not None
                and current.determination_id == did
                and current.version == record.version,
                "is_blocking_suspension": suspension is not None
                and suspension.determination_id == did
                and suspension.version == record.version,
                "evidence_stale": self._evidence_stale(record),
                "record": _wire(record, DETERMINATION_WIRE_KEYS),
            }
        except Exception as exc:
            return _refusal(exc)

    @tool
    def list_received_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read stored regulator determination versions with every wire field and gate flags.

        Args:
            determination_id: Optional determination business ID to read every version of one determination.
            farm_id: Optional member farm reference to read every stored determination for that farm.
            version: Optional exact version filter.

        Returns:
            {"determinations": [...]} ordered by farm_id, effective_at descending, determination_id then version;
            each row carries the 13 wire fields plus is_current_version, is_farm_current,
            is_blocking_suspension and evidence_stale evaluated at current_time.
        """
        try:
            wanted_id = (
                _check_str(determination_id, "determination_id") if determination_id is not None else None
            )
            wanted_farm = _check_str(farm_id, "farm_id") if farm_id is not None else None
            wanted_version = _check_int(version, "version", minimum=1) if version is not None else None
            rows = []
            for rec in self.config.received_compliance_determinations.values():
                if wanted_id is not None and rec.determination_id != wanted_id:
                    continue
                if wanted_farm is not None and rec.farm_id != wanted_farm:
                    continue
                if wanted_version is not None and rec.version != wanted_version:
                    continue
                rows.append(rec)
            rows.sort(
                key=lambda rec: (
                    rec.farm_id,
                    -_to_dt(rec.effective_at).timestamp(),
                    rec.determination_id,
                    rec.version,
                )
            )
            highest: Dict[str, int] = {}
            for rec in self.config.received_compliance_determinations.values():
                highest[rec.determination_id] = max(highest.get(rec.determination_id, 0), rec.version)
            now = self._now()
            statuses: Dict[str, dict] = {}
            for rec in rows:
                if rec.farm_id not in statuses:
                    statuses[rec.farm_id] = self._farm_status(rec.farm_id, now)
            payloads = []
            for rec in rows:
                status = statuses[rec.farm_id]
                current = status["current_determination"]
                suspension = status["active_suspension"]
                payload = _wire(rec, DETERMINATION_WIRE_KEYS)
                payload["is_current_version"] = (
                    rec.version == highest[rec.determination_id]
                    and rec.determination_status in ("FINAL", "CORRECTED")
                )
                payload["is_farm_current"] = (
                    current is not None
                    and current.determination_id == rec.determination_id
                    and current.version == rec.version
                )
                payload["is_blocking_suspension"] = (
                    suspension is not None
                    and suspension.determination_id == rec.determination_id
                    and suspension.version == rec.version
                )
                payload["evidence_stale"] = self._evidence_stale(rec)
                payloads.append(payload)
            return {"determinations": payloads}
        except Exception as exc:
            return _refusal(exc)


DATABASE_SCHEMA = [
    MemberFarm,
    BulkTank,
    TenderDraft,
    LoadTender,
    ReceivedLabResult,
    ReceivedIntakeReport,
    ReceivedComplianceDetermination,
    PequeaMilkCoopState,
]

TOOL_CLASS = PequeaMilkCoop
