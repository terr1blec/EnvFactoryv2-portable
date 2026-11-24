"""MesaGrouting - pressure-grouting contractor console for the Ocotillo Dam repair.

The contractor imports versioned repair work orders from the Cebolla Irrigation
District, records drilled holes, grout stages, refusal evidence and toe-seepage
readings, and exports versioned repair completions back to the district.
"""

import math
import re
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DENVER = ZoneInfo("America/Denver")
DAM_ID = "NM-DS-0142"

ORDER_STATUSES = ("FINAL", "CORRECTED", "VOID")
SCOPES = ("PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR")
OBSERVATIONS = ("REFUSAL_HOLD", "HYDROJACKING", "GROUT_ESCAPE", "HEAVE", "STAGE_COMPLETE")
MEASUREMENT_METHODS = ("V_NOTCH_WEIR", "TIMED_VOLUMETRIC")
REFERENCE_TYPES = (
    "DAM_PROJECT",
    "GROUT_PLANT",
    "PERSONNEL",
    "GROUT_MIX",
    "MEASURING_POINT",
    "GROUTING_PROCEDURE",
)
RECORD_TYPES = ("HOLE", "STAGE", "REFUSAL_EVIDENCE", "SEEPAGE_MEASUREMENT")

POOL_LIMIT_WARNING = (
    "WARNING: the post-work seepage reading was taken at a pool elevation above the "
    "repair order's pool elevation limit; this record does not authorize a pool change."
)

REFUSAL_HOLD_MINUTES = Decimal("10")
REFUSAL_MAX_TAKE_CF = Decimal("1.0")
REFUSAL_PRESSURE_MARGIN_PSI = Decimal("10")
REFUSAL_PRESSURE_CAP_PSI = 150

InstantField = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateField = Annotated[str, Field(json_schema_extra={"format": "date"})]


# ---------------------------------------------------------------------------
# refusals
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """Controlled, non-mutating refusal shaped like the environment error envelope."""

    def __init__(self, error: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.error = error
        self.message = message
        self.field = field

    def response(self) -> dict:
        payload = {"success": False, "error": self.error, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return payload


# ---------------------------------------------------------------------------
# argument validation helpers
# ---------------------------------------------------------------------------
def _integer(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}.", field)
    return value


def _optional_integer(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _integer(value, field, minimum)


def _number(value, field: str, minimum: Optional[float] = None, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_value", f"{field} must be a finite number.", field)
    if positive and number <= 0:
        raise _Refusal("invalid_value", f"{field} must be greater than zero.", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}.", field)
    return number


def _optional_number(value, field: str, minimum: Optional[float] = None) -> Optional[float]:
    if value is None:
        return None
    return _number(value, field, minimum=minimum)


def _text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string.", field)
    if value == "":
        raise _Refusal("invalid_value", f"{field} must not be empty.", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string or null.", field)
    return value


def _boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_type", f"{field} must be a boolean.", field)
    return value


def _enum(value, allowed: Tuple[str, ...], field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string.", field)
    if value not in allowed:
        raise _Refusal("invalid_value", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _strict_instant(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("an ISO 8601 date-time string is required")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid ISO 8601 instant {value!r}") from exc
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"instant {value!r} must include a timezone offset")
    return moment


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a timezone-aware ISO 8601 date-time string.", field)
    try:
        return _strict_instant(value)
    except ValueError as exc:
        raise _Refusal("invalid_datetime", f"{field}: {exc}.", field)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _Refusal("invalid_date", f"{field} is not a valid calendar date.", field) from exc


def _dec(value) -> Decimal:
    return Decimal(str(value))


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ReceivedRepairWorkOrder(BaseModel):
    """Peer-owned repair work order version received from CebollaIrrigation."""

    repair_order_id: str = Field(description="Business ID supplied by CebollaIrrigation.")
    version: int = Field(ge=1, description="Version of this business ID; highest received is current.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status of this version.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty only on a VOID version.")
    dam_id: str = Field(description="Dam subject; NM-DS-0142 only.")
    deficiency_id: str = Field(description="Deficiency subject of the ordered repair.")
    determination_id: str = Field(description="State determination cited by the order.")
    determination_version: int = Field(ge=1, description="Version of the cited determination.")
    scope: Literal["PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"] = Field(description="Ordered repair scope.")
    planned_grout_holes: int = Field(ge=0, description="Planned minimum hole count.")
    target_grout_volume_cf: float = Field(ge=0, description="Planning target in cubic feet; not a cap.")
    mobilization_date: str = Field(description="America/Denver calendar date for mobilization.")
    completion_deadline: str = Field(description="America/Denver calendar date the repair is due.")
    pool_elevation_limit_ft: Optional[float] = Field(default=None, description="Reservoir pool limit in feet NAVD88, or null.")
    received_at: str = Field(description="Local import instant, timezone-aware ISO 8601.")


class GroutHole(BaseModel):
    """Contractor-owned drilled hole log."""

    hole_record_id: str = Field(description="Local key used by stage, refusal and void tools.")
    repair_order_id: str = Field(description="Repair order business ID the hole was drilled under.")
    repair_order_version: int = Field(ge=1, description="Order version in force when the hole was recorded.")
    hole_id: str = Field(description="Contractor designation such as GH-01.")
    station: str = Field(description="Dam-axis station such as 3+80.")
    offset_ft: float = Field(description="Offset from the work line in decimal feet.")
    inclination_deg: float = Field(description="Inclination from vertical in decimal degrees.")
    diameter_in: float = Field(description="Drilled diameter in decimal inches.")
    depth_ft: float = Field(description="Drilled depth in decimal feet.")
    rig_id: str = Field(description="Drill rig reference ID.")
    crew_id: str = Field(description="Drilling crew personnel reference ID.")
    drilled_at: str = Field(description="Timezone-aware ISO 8601 instant of drilling.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE contributes to aggregates.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty after voiding.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided.")


class GroutStage(BaseModel):
    """Contractor-owned stage-by-stage injection record."""

    stage_id: str = Field(description="Local stage key.")
    hole_record_id: str = Field(description="Parent hole local key.")
    from_depth_ft: float = Field(description="Top of the grouted interval.")
    to_depth_ft: float = Field(description="Bottom of the grouted interval.")
    packer_depth_ft: float = Field(description="Packer seating depth in decimal feet.")
    grout_mix_id: str = Field(description="Grout mix reference ID.")
    water_cement_ratio: float = Field(description="Water:cement ratio derived from the mix reference.")
    grout_volume_cf: float = Field(description="Grout volume placed in decimal cubic feet.")
    injection_pressure_psi: int = Field(ge=0, description="Gauge injection pressure held in integer psi.")
    injection_start: str = Field(description="Timezone-aware ISO 8601 injection start instant.")
    injection_end: str = Field(description="Timezone-aware ISO 8601 injection end instant.")
    end_observation: Literal[
        "REFUSAL_HOLD", "HYDROJACKING", "GROUT_ESCAPE", "HEAVE", "STAGE_COMPLETE"
    ] = Field(description="End-of-stage observation.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE contributes to aggregates.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty after voiding.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided.")


class RefusalEvidence(BaseModel):
    """Contractor-owned per-hole refusal endpoint record."""

    refusal_id: str = Field(description="Local refusal-evidence key.")
    hole_record_id: str = Field(description="Parent hole local key.")
    stage_id: str = Field(description="Final active stage the evidence applies to.")
    refusal_pressure_psi: int = Field(ge=0, description="Gauge pressure held at refusal in integer psi.")
    hold_duration_minutes: float = Field(description="Pressure-hold duration in decimal minutes.")
    take_rate_cf_per_10min: float = Field(description="Observed take rate in cubic feet per 10 minutes.")
    evaluated_design_pressure_psi: int = Field(ge=0, description="Computed local design pressure for audit.")
    criterion_met: bool = Field(description="True only when the local refusal rule is satisfied.")
    recorded_at: str = Field(description="Timezone-aware ISO 8601 instant the evidence was recorded.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE contributes to the export flag.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty after voiding.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided.")


class SeepageMeasurement(BaseModel):
    """Contractor-owned downstream toe seepage reading."""

    measurement_id: str = Field(description="Local seepage-reading key.")
    repair_order_id: str = Field(description="Repair order business ID the reading supports.")
    measuring_point_id: str = Field(description="Toe weir or measuring-point reference ID.")
    measured_at: str = Field(description="Timezone-aware ISO 8601 instant of the reading.")
    flow_gpm: float = Field(ge=0, description="Measured flow in decimal gallons per minute.")
    measurement_method: Literal["V_NOTCH_WEIR", "TIMED_VOLUMETRIC"] = Field(description="Measurement method used.")
    pool_elevation_ft: float = Field(description="Observed reservoir pool elevation in feet NAVD88.")
    observer_id: str = Field(description="Personnel reference ID of the observer.")
    rainfall_prior_24h: bool = Field(description="True when rain fell in the prior 24 hours.")
    other_drains_flowing: bool = Field(description="True when other drains were flowing.")
    recorded_at: str = Field(description="Timezone-aware ISO 8601 instant the reading was appended.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE contributes to the seepage gate.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty after voiding.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided.")


class RepairCompletion(BaseModel):
    """Contractor-owned exported repair completion version."""

    completion_id: str = Field(description="Completion business ID reused only across versions of one scope.")
    version: int = Field(ge=1, description="Version of this completion.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced; null on version 1.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status of this version.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty only on a VOID version.")
    repair_order_id: str = Field(description="Received repair order business ID cited.")
    repair_order_version: int = Field(ge=1, description="Received order version cited.")
    dam_id: str = Field(description="Dam subject; NM-DS-0142 only.")
    work_start_date: str = Field(description="America/Denver calendar date of first actual field work.")
    work_end_date: str = Field(description="America/Denver calendar date of last actual field work.")
    grout_holes_drilled: int = Field(ge=0, description="Derived count of active hole records.")
    grout_volume_cf: float = Field(ge=0, description="Derived sum of active stage volumes, one decimal.")
    max_injection_pressure_psi: int = Field(ge=0, description="Derived maximum active stage pressure.")
    refusal_criteria_met: bool = Field(description="Derived refusal attestation for every active hole.")
    seepage_after_gpm: float = Field(ge=0, description="Derived latest post-work toe-seepage flow.")
    notes: str = Field(description="Wire free text for refusal basis, extra holes and pool context.")
    exported_at: str = Field(description="Local audit instant this version was created.")


class EquipmentRow(BaseModel):
    """One grout-plant equipment reference row."""

    equipment_id: str = Field(description="Equipment lookup ID.")
    equipment_type: str = Field(description="Equipment description.")
    calibration_id: Optional[str] = Field(default=None, description="Calibration reference ID, when calibrated.")


class ReferenceDetails(BaseModel):
    """Type-specific attributes of a local reference row."""

    dam_id: Optional[str] = None
    dam_name: Optional[str] = None
    owner_id: Optional[str] = None
    owner_name: Optional[str] = None
    hazard_class: Optional[str] = None
    crest_elevation_ft: Optional[float] = None
    normal_pool_elevation_ft: Optional[float] = None
    height_ft: Optional[int] = None
    length_ft: Optional[int] = None
    spillway_type: Optional[str] = None
    plant_name: Optional[str] = None
    equipment: List[EquipmentRow] = Field(default_factory=list)
    name: Optional[str] = None
    role: Optional[str] = None
    water_cement_ratio: Optional[float] = None
    description: Optional[str] = None
    location: Optional[str] = None
    notch_size_in: Optional[float] = None
    range_gpm: Optional[List[float]] = None
    hold_minutes: Optional[float] = None
    max_take_rate_cf_per_10min: Optional[float] = None
    pressure_margin_psi: Optional[float] = None
    pressure_cap_psi: Optional[float] = None
    stage_length_ft: Optional[float] = None


class ReferenceItem(BaseModel):
    """Static local reference row."""

    reference_type: Literal[
        "DAM_PROJECT",
        "GROUT_PLANT",
        "PERSONNEL",
        "GROUT_MIX",
        "MEASURING_POINT",
        "GROUTING_PROCEDURE",
    ] = Field(description="Reference table.")
    reference_id: str = Field(description="Stable lookup ID used as a tool parameter.")
    display_name: str = Field(description="Human-readable name.")
    details: ReferenceDetails = Field(description="Type-specific attributes.")


def _build_reference_items() -> Dict[str, ReferenceItem]:
    rows: List[ReferenceItem] = [
        ReferenceItem(
            reference_type="DAM_PROJECT",
            reference_id=DAM_ID,
            display_name="Ocotillo Dam",
            details=ReferenceDetails(
                dam_id=DAM_ID,
                dam_name="Ocotillo Dam",
                owner_id="OID-014",
                owner_name="Cebolla Irrigation District",
                hazard_class="HIGH",
                crest_elevation_ft=6116.0,
                normal_pool_elevation_ft=6113.5,
                height_ft=42,
                length_ft=1150,
                spillway_type="uncontrolled ogee",
            ),
        ),
        ReferenceItem(
            reference_type="GROUT_PLANT",
            reference_id="MG-PLANT-01",
            display_name="Mesa Grouting Batch Plant 01",
            details=ReferenceDetails(
                plant_name="Mesa Grouting Batch Plant 01, Ocotillo Dam staging area",
                equipment=[
                    EquipmentRow(
                        equipment_id="MG-MIX-01",
                        equipment_type="High-shear colloidal grout mixer",
                        calibration_id="CAL-MIX-01",
                    ),
                    EquipmentRow(
                        equipment_id="MG-PUMP-01",
                        equipment_type="Progressive-cavity grout pump with pressure recorder",
                        calibration_id="CAL-PUMP-01",
                    ),
                    EquipmentRow(
                        equipment_id="MG-RIG-01",
                        equipment_type="Rotary drill rig",
                        calibration_id="CAL-RIG-01",
                    ),
                    EquipmentRow(
                        equipment_id="MG-PACKER-01",
                        equipment_type="Mechanical packers, 2 in to 3 in holes",
                    ),
                    EquipmentRow(
                        equipment_id="MG-GAUGE-01",
                        equipment_type="Injection pressure gauge, 0-200 psi",
                        calibration_id="CAL-GAUGE-2026-01",
                    ),
                    EquipmentRow(
                        equipment_id="MG-WEIR-01",
                        equipment_type="V-notch weir set at toe station 3+80",
                        calibration_id="CAL-WEIR-01",
                    ),
                    EquipmentRow(
                        equipment_id="MG-BUCKET-01",
                        equipment_type="Timed volumetric bucket for sub-gpm flows",
                        calibration_id="CAL-BUCKET-01",
                    ),
                ],
            ),
        ),
        ReferenceItem(
            reference_type="PERSONNEL",
            reference_id="MG-SUP-01",
            display_name="Mesa Grouting Superintendent",
            details=ReferenceDetails(name="Mesa Grouting Superintendent", role="Superintendent"),
        ),
        ReferenceItem(
            reference_type="PERSONNEL",
            reference_id="MG-CREW-A",
            display_name="Drilling Crew A",
            details=ReferenceDetails(name="Drilling Crew A", role="Driller and helper"),
        ),
        ReferenceItem(
            reference_type="PERSONNEL",
            reference_id="MG-CREW-B",
            display_name="Drilling Crew B",
            details=ReferenceDetails(name="Drilling Crew B", role="Driller and helper"),
        ),
        ReferenceItem(
            reference_type="PERSONNEL",
            reference_id="MG-OPS-01",
            display_name="Pump and Mixer Operator",
            details=ReferenceDetails(name="Pump and Mixer Operator", role="Pump and mixer operator"),
        ),
        ReferenceItem(
            reference_type="PERSONNEL",
            reference_id="MG-QA-01",
            display_name="QA Technician and Recorder",
            details=ReferenceDetails(name="QA Technician and Recorder", role="QA technician and recorder"),
        ),
        ReferenceItem(
            reference_type="GROUT_MIX",
            reference_id="MG-MIX-A",
            display_name="Mix A - 5:1 start mix",
            details=ReferenceDetails(
                water_cement_ratio=5.0,
                description="High-mobility start mix at 5:1 water:cement by volume for initial take.",
            ),
        ),
        ReferenceItem(
            reference_type="GROUT_MIX",
            reference_id="MG-MIX-B",
            display_name="Mix B - 2:1 mix",
            details=ReferenceDetails(
                water_cement_ratio=2.0,
                description="Thickened 2:1 water:cement mix used as take declines.",
            ),
        ),
        ReferenceItem(
            reference_type="GROUT_MIX",
            reference_id="MG-MIX-C",
            display_name="Mix C - 0.8:1 stable mix",
            details=ReferenceDetails(
                water_cement_ratio=0.8,
                description="Stable 0.8:1 water:cement mix used at the refusal stage.",
            ),
        ),
        ReferenceItem(
            reference_type="MEASURING_POINT",
            reference_id="TW-3+80",
            display_name="Toe weir at station 3+80",
            details=ReferenceDetails(
                location="Downstream toe, station 3+80, at deficiency OD-2026-03",
                notch_size_in=3.0,
                range_gpm=[0.05, 5.0],
            ),
        ),
        ReferenceItem(
            reference_type="GROUTING_PROCEDURE",
            reference_id="MG-PROC-01",
            display_name="Mesa Grouting pressure-grouting procedure",
            details=ReferenceDetails(
                hold_minutes=10.0,
                max_take_rate_cf_per_10min=1.0,
                pressure_margin_psi=10.0,
                pressure_cap_psi=150.0,
                stage_length_ft=10.0,
                description=(
                    "Refusal requires holding the design pressure for 10 minutes with grout take below "
                    "1.0 cf per 10 minutes; design pressure is min(150 psi, packer depth in feet + 10 psi)."
                ),
            ),
        ),
    ]
    return {f"{row.reference_type}:{row.reference_id}": row for row in rows}


class MainModel(BaseModel):
    """Complete MesaGrouting console state."""

    current_time: str = Field(default="2026-03-02T15:00:00+00:00", description="Current state instant.")
    repair_orders: Dict[str, ReceivedRepairWorkOrder] = Field(
        default_factory=dict, description="Received repair work order versions keyed by business ID and version."
    )
    grout_holes: Dict[str, GroutHole] = Field(default_factory=dict, description="Drilled hole records keyed by hole_record_id.")
    grout_stages: Dict[str, GroutStage] = Field(default_factory=dict, description="Grout stage records keyed by stage_id.")
    refusal_evidence: Dict[str, RefusalEvidence] = Field(
        default_factory=dict, description="Refusal evidence keyed by refusal_id."
    )
    seepage_measurements: Dict[str, SeepageMeasurement] = Field(
        default_factory=dict, description="Seepage readings keyed by measurement_id."
    )
    repair_completions: Dict[str, RepairCompletion] = Field(
        default_factory=dict, description="Repair completion versions keyed by business ID and version."
    )
    reference_items: Dict[str, ReferenceItem] = Field(
        default_factory=_build_reference_items, description="Static local reference rows."
    )
    hole_seq: int = Field(default=0, ge=0, description="Hole record ID counter.")
    stage_seq: int = Field(default=0, ge=0, description="Stage ID counter.")
    refusal_seq: int = Field(default=0, ge=0, description="Refusal evidence ID counter.")
    seepage_seq: int = Field(default=0, ge=0, description="Seepage measurement ID counter.")
    completion_seq: int = Field(default=0, ge=0, description="Repair completion ID counter.")


# ---------------------------------------------------------------------------
# authoring policy and invariants
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/repair_orders",
        "/repair_completions",
        "/hole_seq",
        "/stage_seq",
        "/refusal_seq",
        "/seepage_seq",
        "/completion_seq",
    ],
    "collections": {
        "/grout_holes": {"key": "hole_record_id"},
        "/grout_stages": {"key": "stage_id"},
        "/refusal_evidence": {"key": "refusal_id"},
        "/seepage_measurements": {"key": "measurement_id"},
    },
}


def _authoring_instant(value, label: str) -> datetime:
    try:
        return _strict_instant(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a timezone-aware ISO 8601 instant: {exc}.") from exc


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check MesaGrouting domain invariants for an authored state (no mutation)."""
    before = before or {}
    after = after or {}
    old_time = _authoring_instant(before.get("current_time"), "before.current_time")
    new_time = _authoring_instant(after.get("current_time"), "after.current_time")
    if new_time < old_time:
        raise ValueError("current_time cannot move backwards during authoring.")
    for counter in ("hole_seq", "stage_seq", "refusal_seq", "seepage_seq", "completion_seq"):
        if int(after.get(counter, 0)) < int(before.get(counter, 0)):
            raise ValueError(f"{counter} cannot decrease during authoring.")

    for collection in ("repair_orders", "repair_completions"):
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(f"{collection} row {key} is a committed version and cannot be removed by authoring.")
            if current[key] != row:
                raise ValueError(f"{collection} row {key} is a committed version and cannot be edited by authoring.")

    orders = after.get("repair_orders") or {}
    by_business: Dict[str, List[dict]] = {}
    for row in orders.values():
        by_business.setdefault(row["repair_order_id"], []).append(row)
    for business_id, rows in by_business.items():
        rows.sort(key=lambda item: item["version"])
        for index, row in enumerate(rows, start=1):
            if row["version"] != index:
                raise ValueError(
                    f"repair order {business_id} versions must run contiguously from 1; found version "
                    f"{row['version']} where {index} was expected."
                )
            if index == 1 and (row.get("prior_version") is not None or row["status"] != "FINAL"):
                raise ValueError(f"repair order {business_id} version 1 must be FINAL with prior_version null.")
            if index > 1 and row.get("prior_version") != index - 1:
                raise ValueError(
                    f"repair order {business_id} version {row['version']} must name prior_version "
                    f"{index - 1}, found {row.get('prior_version')}."
                )
            if row["status"] == "VOID" and not (row.get("void_reason") or "").strip():
                raise ValueError(f"repair order {business_id} version {row['version']} is VOID without a void_reason.")
        for row in rows[:-1]:
            if row["status"] == "VOID":
                raise ValueError(
                    f"repair order {business_id} version {row['version']} is VOID; no later version may follow it."
                )

    completions = after.get("repair_completions") or {}
    completion_by_business: Dict[str, List[dict]] = {}
    for row in completions.values():
        completion_by_business.setdefault(row["completion_id"], []).append(row)
    for business_id, rows in completion_by_business.items():
        rows.sort(key=lambda item: item["version"])
        for index, row in enumerate(rows, start=1):
            if row["version"] != index:
                raise ValueError(
                    f"repair completion {business_id} versions must run contiguously from 1; found version "
                    f"{row['version']} where {index} was expected."
                )
            if index == 1 and (row.get("prior_version") is not None or row["status"] != "FINAL"):
                raise ValueError(f"repair completion {business_id} version 1 must be FINAL with prior_version null.")
            if index > 1 and row.get("prior_version") != index - 1:
                raise ValueError(
                    f"repair completion {business_id} version {row['version']} must name prior_version "
                    f"{index - 1}, found {row.get('prior_version')}."
                )
            if row["status"] == "VOID" and not (row.get("void_reason") or "").strip():
                raise ValueError(f"repair completion {business_id} version {row['version']} is VOID without a void_reason.")
            if row["repair_order_id"] not in by_business:
                raise ValueError(
                    f"repair completion {business_id} version {row['version']} cites repair order "
                    f"{row['repair_order_id']}, which is not stored."
                )
            order_versions = {item["version"] for item in by_business[row["repair_order_id"]]}
            if row["repair_order_version"] not in order_versions:
                raise ValueError(
                    f"repair completion {business_id} version {row['version']} cites repair order version "
                    f"{row['repair_order_version']}, which was never received."
                )
        for row in rows[:-1]:
            if row["status"] == "VOID":
                raise ValueError(
                    f"repair completion {business_id} version {row['version']} is VOID; no later version may follow it."
                )

    holes = after.get("grout_holes") or {}
    for hole in holes.values():
        if hole["repair_order_id"] not in by_business:
            raise ValueError(
                f"grout hole {hole['hole_record_id']} cites repair order {hole['repair_order_id']}, which is not stored."
            )
        order_versions = {item["version"] for item in by_business[hole["repair_order_id"]]}
        if hole["repair_order_version"] not in order_versions:
            raise ValueError(
                f"grout hole {hole['hole_record_id']} cites repair order version "
                f"{hole['repair_order_version']}, which was never received."
            )

    stages = after.get("grout_stages") or {}
    for stage in stages.values():
        hole = holes.get(stage["hole_record_id"])
        if hole is None:
            raise ValueError(
                f"grout stage {stage['stage_id']} cites hole {stage['hole_record_id']}, which is not stored."
            )
        if _dec(stage["from_depth_ft"]) < 0 or _dec(stage["to_depth_ft"]) > _dec(hole["depth_ft"]):
            raise ValueError(
                f"grout stage {stage['stage_id']} interval {stage['from_depth_ft']}-{stage['to_depth_ft']} ft "
                f"lies outside hole {hole['hole_id']} depth {hole['depth_ft']} ft."
            )
        if _dec(stage["to_depth_ft"]) <= _dec(stage["from_depth_ft"]):
            raise ValueError(
                f"grout stage {stage['stage_id']} must end below where it starts (from {stage['from_depth_ft']} ft)."
            )
    active_by_hole: Dict[str, List[dict]] = {}
    for stage in stages.values():
        if stage["status"] == "ACTIVE":
            active_by_hole.setdefault(stage["hole_record_id"], []).append(stage)
    for hole_key, rows in active_by_hole.items():
        rows.sort(key=lambda item: item["from_depth_ft"])
        for earlier, later in zip(rows, rows[1:]):
            if _dec(later["from_depth_ft"]) < _dec(earlier["to_depth_ft"]):
                raise ValueError(
                    f"grout stages {earlier['stage_id']} and {later['stage_id']} overlap in hole {hole_key}."
                )

    for refusal in (after.get("refusal_evidence") or {}).values():
        if refusal["hole_record_id"] not in holes:
            raise ValueError(
                f"refusal evidence {refusal['refusal_id']} cites hole {refusal['hole_record_id']}, which is not stored."
            )
        if refusal["stage_id"] not in stages:
            raise ValueError(
                f"refusal evidence {refusal['refusal_id']} cites stage {refusal['stage_id']}, which is not stored."
            )
    for reading in (after.get("seepage_measurements") or {}).values():
        if reading["repair_order_id"] not in by_business:
            raise ValueError(
                f"seepage reading {reading['measurement_id']} cites repair order "
                f"{reading['repair_order_id']}, which is not stored."
            )


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------
def _wire_order(row: ReceivedRepairWorkOrder) -> dict:
    return {
        "repair_order_id": row.repair_order_id,
        "version": row.version,
        "prior_version": row.prior_version,
        "status": row.status,
        "void_reason": row.void_reason,
        "dam_id": row.dam_id,
        "deficiency_id": row.deficiency_id,
        "determination_id": row.determination_id,
        "determination_version": row.determination_version,
        "scope": row.scope,
        "planned_grout_holes": row.planned_grout_holes,
        "target_grout_volume_cf": row.target_grout_volume_cf,
        "mobilization_date": row.mobilization_date,
        "completion_deadline": row.completion_deadline,
        "pool_elevation_limit_ft": row.pool_elevation_limit_ft,
    }


def _hole_row(row: GroutHole) -> dict:
    return {
        "hole_record_id": row.hole_record_id,
        "repair_order_id": row.repair_order_id,
        "repair_order_version": row.repair_order_version,
        "hole_id": row.hole_id,
        "station": row.station,
        "offset_ft": row.offset_ft,
        "inclination_deg": row.inclination_deg,
        "diameter_in": row.diameter_in,
        "depth_ft": row.depth_ft,
        "rig_id": row.rig_id,
        "crew_id": row.crew_id,
        "drilled_at": row.drilled_at,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _stage_row(row: GroutStage, hole: Optional[GroutHole]) -> dict:
    return {
        "stage_id": row.stage_id,
        "hole_record_id": row.hole_record_id,
        "hole_id": hole.hole_id if hole is not None else None,
        "repair_order_id": hole.repair_order_id if hole is not None else None,
        "from_depth_ft": row.from_depth_ft,
        "to_depth_ft": row.to_depth_ft,
        "packer_depth_ft": row.packer_depth_ft,
        "grout_mix_id": row.grout_mix_id,
        "water_cement_ratio": row.water_cement_ratio,
        "grout_volume_cf": row.grout_volume_cf,
        "injection_pressure_psi": row.injection_pressure_psi,
        "injection_start": row.injection_start,
        "injection_end": row.injection_end,
        "end_observation": row.end_observation,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _refusal_row(row: RefusalEvidence, hole: Optional[GroutHole]) -> dict:
    return {
        "refusal_id": row.refusal_id,
        "hole_record_id": row.hole_record_id,
        "hole_id": hole.hole_id if hole is not None else None,
        "stage_id": row.stage_id,
        "refusal_pressure_psi": row.refusal_pressure_psi,
        "hold_duration_minutes": row.hold_duration_minutes,
        "take_rate_cf_per_10min": row.take_rate_cf_per_10min,
        "evaluated_design_pressure_psi": row.evaluated_design_pressure_psi,
        "criterion_met": row.criterion_met,
        "recorded_at": row.recorded_at,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _seepage_row(row: SeepageMeasurement, role: str) -> dict:
    return {
        "measurement_id": row.measurement_id,
        "repair_order_id": row.repair_order_id,
        "measuring_point_id": row.measuring_point_id,
        "measured_at": row.measured_at,
        "flow_gpm": row.flow_gpm,
        "measurement_method": row.measurement_method,
        "pool_elevation_ft": row.pool_elevation_ft,
        "observer_id": row.observer_id,
        "rainfall_prior_24h": row.rainfall_prior_24h,
        "other_drains_flowing": row.other_drains_flowing,
        "recorded_at": row.recorded_at,
        "reading_role": role,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _completion_wire(row: RepairCompletion) -> dict:
    return {
        "completion_id": row.completion_id,
        "version": row.version,
        "prior_version": row.prior_version,
        "status": row.status,
        "void_reason": row.void_reason,
        "repair_order_id": row.repair_order_id,
        "repair_order_version": row.repair_order_version,
        "dam_id": row.dam_id,
        "work_start_date": row.work_start_date,
        "work_end_date": row.work_end_date,
        "grout_holes_drilled": row.grout_holes_drilled,
        "grout_volume_cf": row.grout_volume_cf,
        "max_injection_pressure_psi": row.max_injection_pressure_psi,
        "refusal_criteria_met": row.refusal_criteria_met,
        "seepage_after_gpm": row.seepage_after_gpm,
        "notes": row.notes,
    }


def _reference_row(item: ReferenceItem) -> dict:
    details = item.details.model_dump(exclude_none=True)
    if not details.get("equipment"):
        details.pop("equipment", None)
    return {
        "reference_type": item.reference_type,
        "reference_id": item.reference_id,
        "display_name": item.display_name,
        "details": details,
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MesaGrouting:
    """Pressure-grouting contractor superintendency console for Ocotillo Dam."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        return _strict_instant(self.config.current_time)

    def _now_text(self) -> str:
        return self._now().isoformat()

    def _denver_date(self, moment: datetime) -> date:
        return moment.astimezone(DENVER).date()

    def _order_versions(self, repair_order_id: str) -> List[ReceivedRepairWorkOrder]:
        rows = [r for r in self.config.repair_orders.values() if r.repair_order_id == repair_order_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_order_version(self, repair_order_id: str) -> Optional[ReceivedRepairWorkOrder]:
        rows = self._order_versions(repair_order_id)
        return rows[-1] if rows else None

    def _version_in_force_at(
        self, repair_order_id: str, moment: date
    ) -> Optional[ReceivedRepairWorkOrder]:
        """Highest received version of the order already received on the given America/Denver date."""
        in_force: Optional[ReceivedRepairWorkOrder] = None
        for version in self._order_versions(repair_order_id):
            if self._denver_date(_strict_instant(version.received_at)) <= moment:
                in_force = version
        return in_force

    def _authorizing_order(
        self, repair_order_id: str, required_version: Optional[int] = None
    ) -> ReceivedRepairWorkOrder:
        current = self._current_order_version(repair_order_id)
        if current is None:
            raise _Refusal(
                "unknown_repair_order",
                f"No repair work order {repair_order_id} has been received.",
                "repair_order_id",
            )
        if required_version is not None and required_version != current.version:
            raise _Refusal(
                "order_not_current",
                f"Repair order {repair_order_id} version {required_version} is not the current received "
                f"version ({current.version}).",
                "repair_order_version",
            )
        if current.status == "VOID":
            raise _Refusal(
                "order_void",
                f"Repair order {repair_order_id} version {current.version} is VOID and authorizes no further work.",
                "repair_order_id",
            )
        if current.dam_id != DAM_ID:
            raise _Refusal(
                "order_wrong_dam",
                f"Repair order {repair_order_id} concerns dam {current.dam_id}; this console works only on {DAM_ID}.",
                "dam_id",
            )
        if current.scope != "PRESSURE_GROUT":
            raise _Refusal(
                "scope_not_authorized",
                f"Repair order {repair_order_id} scope is {current.scope}; only PRESSURE_GROUT authorizes "
                "pressure-grouting work here.",
                "repair_order_id",
            )
        return current

    def _allocate(self, prefix: str, seq_attr: str, taken: set, width: int = 4) -> Tuple[str, int]:
        sequence = getattr(self.config, seq_attr)
        while True:
            sequence += 1
            candidate = f"{prefix}-{sequence:0{width}d}"
            if candidate not in taken:
                return candidate, sequence

    def _equipment_ids(self) -> set:
        ids = set()
        for item in self.config.reference_items.values():
            if item.reference_type == "GROUT_PLANT":
                for equipment in item.details.equipment:
                    ids.add(equipment.equipment_id)
        return ids

    def _personnel_ids(self) -> List[str]:
        return [
            item.reference_id
            for item in self.config.reference_items.values()
            if item.reference_type == "PERSONNEL"
        ]

    def _reference(self, reference_type: str, reference_id: str) -> Optional[ReferenceItem]:
        for item in self.config.reference_items.values():
            if item.reference_type == reference_type and item.reference_id == reference_id:
                return item
        return None

    # -- derived evidence ---------------------------------------------------
    def _active_holes(self, repair_order_id: str) -> List[GroutHole]:
        rows = [
            h
            for h in self.config.grout_holes.values()
            if h.repair_order_id == repair_order_id and h.status == "ACTIVE"
        ]
        rows.sort(key=lambda h: (h.hole_id, h.hole_record_id))
        return rows

    def _hole_stages(self, hole_record_id: str, active_only: bool = True) -> List[GroutStage]:
        rows = [s for s in self.config.grout_stages.values() if s.hole_record_id == hole_record_id]
        if active_only:
            rows = [s for s in rows if s.status == "ACTIVE"]
        rows.sort(key=lambda s: (s.from_depth_ft, s.stage_id))
        return rows

    def _active_stages(self, repair_order_id: str) -> List[GroutStage]:
        hole_ids = [h.hole_record_id for h in self._active_holes(repair_order_id)]
        allowed = set(hole_ids)
        rows = [
            s
            for s in self.config.grout_stages.values()
            if s.hole_record_id in allowed and s.status == "ACTIVE"
        ]
        rows.sort(key=lambda s: (s.hole_record_id, s.from_depth_ft, s.stage_id))
        return rows

    def _final_stage(self, hole_record_id: str) -> Optional[GroutStage]:
        stages = self._hole_stages(hole_record_id, active_only=True)
        if not stages:
            return None
        return max(stages, key=lambda s: (s.to_depth_ft, s.from_depth_ft, s.stage_id))

    def _active_refusal(self, hole_record_id: str) -> Optional[RefusalEvidence]:
        rows = [
            r
            for r in self.config.refusal_evidence.values()
            if r.hole_record_id == hole_record_id and r.status == "ACTIVE"
        ]
        rows.sort(key=lambda r: r.refusal_id)
        return rows[-1] if rows else None

    def _refusal_flag(self, repair_order_id: str) -> bool:
        holes = self._active_holes(repair_order_id)
        if not holes:
            return False
        for hole in holes:
            final = self._final_stage(hole.hole_record_id)
            if final is None:
                return False
            evidence = self._active_refusal(hole.hole_record_id)
            if evidence is None or evidence.stage_id != final.stage_id or not evidence.criterion_met:
                return False
        return True

    def _stage_window(self, repair_order_id: str) -> Tuple[Optional[datetime], Optional[datetime]]:
        stages = self._active_stages(repair_order_id)
        if not stages:
            return None, None
        first_start = min(_strict_instant(s.injection_start) for s in stages)
        last_end = max(_strict_instant(s.injection_end) for s in stages)
        return first_start, last_end

    def _reading_role(self, reading: SeepageMeasurement) -> str:
        first_start, last_end = self._stage_window(reading.repair_order_id)
        if first_start is None or last_end is None:
            return "INTERIM"
        measured = _strict_instant(reading.measured_at)
        if measured < first_start:
            return "BASELINE"
        if measured > last_end:
            return "POST_WORK"
        return "INTERIM"

    def _seepage_selection(self, repair_order_id: str) -> Dict[str, Optional[SeepageMeasurement]]:
        first_start, last_end = self._stage_window(repair_order_id)
        readings = [
            m
            for m in self.config.seepage_measurements.values()
            if m.repair_order_id == repair_order_id and m.status == "ACTIVE"
        ]
        readings.sort(
            key=lambda m: (_strict_instant(m.measured_at), _strict_instant(m.recorded_at), m.measurement_id)
        )
        if first_start is None or last_end is None:
            return {"baseline": None, "post_work": None}
        baselines = [m for m in readings if _strict_instant(m.measured_at) < first_start]
        posts = [m for m in readings if _strict_instant(m.measured_at) > last_end]
        points = [m.measuring_point_id for m in baselines]
        matched = [m for m in posts if m.measuring_point_id in points]
        if not matched:
            return {"baseline": None, "post_work": None}
        latest = matched[-1]
        same_point = [m for m in baselines if m.measuring_point_id == latest.measuring_point_id]
        return {"baseline": same_point[-1] if same_point else None, "post_work": latest}

    # -- completion derivation ---------------------------------------------
    def _completion_values(
        self, order: ReceivedRepairWorkOrder, start: date, end: date, base_notes: str
    ) -> dict:
        holes = self._active_holes(order.repair_order_id)
        if not holes:
            raise _Refusal(
                "completion_gate_failed",
                f"No active drilled hole is recorded for repair order {order.repair_order_id}.",
                "grout_holes_drilled",
            )
        for hole in holes:
            if not self._hole_stages(hole.hole_record_id):
                raise _Refusal(
                    "completion_gate_failed",
                    f"Hole {hole.hole_id} has no active grout stage; grout or void the hole before attesting completion.",
                    "grout_holes_drilled",
                )
        if len(holes) < order.planned_grout_holes:
            raise _Refusal(
                "completion_gate_failed",
                f"{len(holes)} active holes were drilled but repair order {order.repair_order_id} version "
                f"{order.version} requires at least {order.planned_grout_holes}.",
                "grout_holes_drilled",
            )
        if end < start:
            raise _Refusal("invalid_work_dates", "work_end_date must not precede work_start_date.", "work_end_date")
        today = self._denver_date(self._now())
        in_force = self._version_in_force_at(order.repair_order_id, start)
        if in_force is None:
            earliest = self._order_versions(order.repair_order_id)[0]
            earliest_date = self._denver_date(_strict_instant(earliest.received_at))
            raise _Refusal(
                "invalid_work_dates",
                f"work_start_date {start.isoformat()} precedes the receipt of repair order "
                f"{order.repair_order_id} version {earliest.version} on {earliest_date.isoformat()}.",
                "work_start_date",
            )
        if (
            in_force.status == "VOID"
            or in_force.scope != "PRESSURE_GROUT"
            or in_force.dam_id != DAM_ID
        ):
            raise _Refusal(
                "invalid_work_dates",
                f"work_start_date {start.isoformat()} falls under repair order {order.repair_order_id} version "
                f"{in_force.version}, which does not authorize pressure-grouting work on {DAM_ID}.",
                "work_start_date",
            )
        if end > today:
            raise _Refusal(
                "invalid_work_dates",
                f"work_end_date {end.isoformat()} is after the current America/Denver date {today.isoformat()}.",
                "work_end_date",
            )
        notes_text = base_notes or ""
        deadline = _parse_date(order.completion_deadline, "completion_deadline")
        if end > deadline and not notes_text.strip():
            raise _Refusal(
                "completion_gate_failed",
                f"work_end_date {end.isoformat()} is after the completion deadline "
                f"{order.completion_deadline}; explain the late completion in notes.",
                "notes",
            )
        if len(holes) > order.planned_grout_holes and not notes_text.strip():
            raise _Refusal(
                "completion_gate_failed",
                f"{len(holes)} active holes exceed the {order.planned_grout_holes} planned; explain the extra "
                "holes in notes.",
                "notes",
            )
        stages = self._active_stages(order.repair_order_id)
        total = Decimal("0")
        for stage in stages:
            total += _dec(stage.grout_volume_cf)
        volume = float(total.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        max_pressure = max(s.injection_pressure_psi for s in stages)
        selection = self._seepage_selection(order.repair_order_id)
        if selection["baseline"] is None or selection["post_work"] is None:
            raise _Refusal(
                "completion_gate_failed",
                "A post-work seepage reading at the baseline measuring point after the last active stage is required.",
                "seepage_after_gpm",
            )
        latest = selection["post_work"]
        final_notes = notes_text
        limit = order.pool_elevation_limit_ft
        if limit is not None and latest.pool_elevation_ft > limit:
            if POOL_LIMIT_WARNING not in final_notes:
                final_notes = f"{POOL_LIMIT_WARNING} {final_notes}".strip() if final_notes else POOL_LIMIT_WARNING
        return {
            "repair_order_id": order.repair_order_id,
            "repair_order_version": order.version,
            "dam_id": order.dam_id,
            "work_start_date": start.isoformat(),
            "work_end_date": end.isoformat(),
            "grout_holes_drilled": len(holes),
            "grout_volume_cf": volume,
            "max_injection_pressure_psi": max_pressure,
            "refusal_criteria_met": self._refusal_flag(order.repair_order_id),
            "seepage_after_gpm": latest.flow_gpm,
            "notes": final_notes,
        }

    # -- tools --------------------------------------------------------------
    @tool
    def import_repair_work_order(
        self,
        repair_order_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        deficiency_id: str,
        determination_id: str,
        determination_version: int,
        scope: Literal["PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"],
        planned_grout_holes: int,
        target_grout_volume_cf: float,
        mobilization_date: DateField,
        completion_deadline: DateField,
        pool_elevation_limit_ft: Optional[float],
    ) -> dict:
        """Receive and store a versioned repair work order from Cebolla Irrigation District.

        Every received version of a business ID is kept verbatim; the highest version is current and a
        VOID version is terminal. Only the current non-VOID PRESSURE_GROUT version for NM-DS-0142
        authorizes local work and is cited by export_repair_completion.

        Args:
            repair_order_id: Repair order business ID supplied by the district, for example RW-2026-0002.
            version: Version of this business ID; 1 for a new ID, otherwise exactly current version + 1.
            prior_version: Null on version 1; otherwise the version being replaced (the current version).
            status: FINAL on a first issue, CORRECTED on a reissue of the same business ID, VOID on withdrawal.
            void_reason: Null unless status is VOID; non-empty withdrawal reason on a VOID version.
            dam_id: Dam subject; must be NM-DS-0142.
            deficiency_id: Deficiency subject cited by the order, for example OD-2026-03.
            determination_id: State determination identifier cited by the order.
            determination_version: Version of the cited determination; at least 1.
            scope: PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR; only PRESSURE_GROUT authorizes work here.
            planned_grout_holes: Planned minimum hole count for the ordered scope; at least 0.
            target_grout_volume_cf: Planning target in cubic feet; a target, not a cap.
            mobilization_date: America/Denver calendar date for mobilization, YYYY-MM-DD.
            completion_deadline: America/Denver calendar date the ordered repair is due, YYYY-MM-DD.
            pool_elevation_limit_ft: Reservoir pool limit in feet NAVD88, or null when no limit applies.

        Returns:
            The stored version with exactly the wire keys (no local receipt instant). Reuse the business ID
            and version when citing the order elsewhere; list_repair_work_orders exposes receipt times.
        """
        try:
            business_id = _text(repair_order_id, "repair_order_id")
            order_version = _integer(version, "version", 1)
            replaces = _optional_integer(prior_version, "prior_version", 1)
            order_status = _enum(status, ORDER_STATUSES, "status")
            reason = _optional_text(void_reason, "void_reason")
            dam = _text(dam_id, "dam_id")
            deficiency = _text(deficiency_id, "deficiency_id")
            determination = _text(determination_id, "determination_id")
            determination_ver = _integer(determination_version, "determination_version", 1)
            order_scope = _enum(scope, SCOPES, "scope")
            planned = _integer(planned_grout_holes, "planned_grout_holes", 0)
            target = _number(target_grout_volume_cf, "target_grout_volume_cf", minimum=0)
            _parse_date(mobilization_date, "mobilization_date")
            _parse_date(completion_deadline, "completion_deadline")
            limit = _optional_number(pool_elevation_limit_ft, "pool_elevation_limit_ft")

            if dam != DAM_ID:
                raise _Refusal(
                    "wrong_dam",
                    f"dam_id {dam} is not {DAM_ID}; this console records only Ocotillo Dam work.",
                    "dam_id",
                )

            wire = {
                "repair_order_id": business_id,
                "version": order_version,
                "prior_version": replaces,
                "status": order_status,
                "void_reason": reason,
                "dam_id": dam,
                "deficiency_id": deficiency,
                "determination_id": determination,
                "determination_version": determination_ver,
                "scope": order_scope,
                "planned_grout_holes": planned,
                "target_grout_volume_cf": target,
                "mobilization_date": mobilization_date,
                "completion_deadline": completion_deadline,
                "pool_elevation_limit_ft": limit,
            }

            key = f"{business_id}#{order_version}"
            stored = self.config.repair_orders.get(key)
            if stored is not None:
                if stored.model_dump(exclude={"received_at"}) == wire:
                    raise _Refusal(
                        "duplicate_import",
                        f"Repair work order {business_id} version {order_version} is already stored with "
                        "identical content.",
                        "version",
                    )
                raise _Refusal(
                    "version_already_stored",
                    f"Repair work order {business_id} version {order_version} is already stored with different "
                    "content; a change must arrive as a later version.",
                    "version",
                )

            versions = self._order_versions(business_id)
            if not versions:
                if order_version != 1:
                    raise _Refusal(
                        "invalid_version",
                        f"Repair work order {business_id} is not held yet; it must start at version 1, not "
                        f"{order_version}.",
                        "version",
                    )
                if replaces is not None:
                    raise _Refusal(
                        "invalid_prior_version",
                        f"Version 1 of repair work order {business_id} must have prior_version null.",
                        "prior_version",
                    )
                if order_status != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"Version 1 of repair work order {business_id} must be FINAL.",
                        "status",
                    )
                if reason is not None:
                    raise _Refusal(
                        "invalid_void_reason",
                        f"void_reason must be null on FINAL version 1 of repair work order {business_id}.",
                        "void_reason",
                    )
            else:
                current = versions[-1]
                if current.status == "VOID":
                    raise _Refusal(
                        "order_void",
                        f"Repair work order {business_id} version {current.version} is VOID; the business ID is "
                        "terminal and accepts no later version.",
                        "version",
                    )
                if order_version != current.version + 1:
                    raise _Refusal(
                        "invalid_version",
                        f"Repair work order {business_id} current version is {current.version}; the next accepted "
                        f"version is {current.version + 1}, not {order_version}.",
                        "version",
                    )
                if replaces != current.version:
                    raise _Refusal(
                        "invalid_prior_version",
                        f"Repair work order {business_id} version {order_version} must name prior_version "
                        f"{current.version}, not {replaces}.",
                        "prior_version",
                    )
                if order_status == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"A later version of repair work order {business_id} must be CORRECTED or VOID, not FINAL.",
                        "status",
                    )
                if order_status == "VOID":
                    if not (reason or "").strip():
                        raise _Refusal(
                            "invalid_void_reason",
                            f"Repair work order {business_id} version {order_version} is VOID and needs a "
                            "non-empty void_reason.",
                            "void_reason",
                        )
                else:
                    if reason is not None:
                        raise _Refusal(
                            "invalid_void_reason",
                            f"void_reason must be null on CORRECTED version {order_version} of repair work order "
                            f"{business_id}.",
                            "void_reason",
                        )
                    for field_name, new_value, old_value in (
                        ("dam_id", dam, current.dam_id),
                        ("deficiency_id", deficiency, current.deficiency_id),
                        ("determination_id", determination, current.determination_id),
                        ("scope", order_scope, current.scope),
                    ):
                        if new_value != old_value:
                            raise _Refusal(
                                "immutable_subject",
                                f"A correction cannot change {field_name} on repair work order {business_id} "
                                f"(held {old_value}, received {new_value}); withdraw the business ID with a VOID "
                                "version and use a new business ID.",
                                field_name,
                            )

            record = ReceivedRepairWorkOrder(**wire, received_at=self._now_text())
            self.config.repair_orders[key] = record
            return _wire_order(record)
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_repair_work_orders(self, repair_order_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List the repair work order versions received from Cebolla Irrigation District.

        Args:
            repair_order_id: Optional business ID filter such as RW-2026-0002; omit to list every received order.
            current_only: When true return only the highest version of each business ID; default false returns
                every received version.

        Returns:
            A repair_work_orders list ordered by repair_order_id then version, each row carrying every wire key
            plus received_at and is_current. The current non-VOID row governs local work and is cited on export.
        """
        try:
            business_id = _optional_text(repair_order_id, "repair_order_id")
            only_current = _boolean(current_only, "current_only")
            rows = sorted(
                self.config.repair_orders.values(), key=lambda r: (r.repair_order_id, r.version)
            )
            if business_id is not None:
                rows = [r for r in rows if r.repair_order_id == business_id]
            latest: Dict[str, int] = {}
            for row in rows:
                latest[row.repair_order_id] = max(latest.get(row.repair_order_id, 0), row.version)
            if only_current:
                rows = [r for r in rows if r.version == latest[r.repair_order_id]]
            out = []
            for row in rows:
                payload = _wire_order(row)
                payload["received_at"] = row.received_at
                payload["is_current"] = row.version == latest[row.repair_order_id]
                out.append(payload)
            return {"repair_work_orders": out}
        except _Refusal as exc:
            return exc.response()

    @tool
    def record_hole_drilling(
        self,
        repair_order_id: str,
        repair_order_version: int,
        hole_id: str,
        station: str,
        offset_ft: float,
        inclination_deg: float,
        diameter_in: float,
        depth_ft: float,
        rig_id: str,
        crew_id: str,
        drilled_at: InstantField,
    ) -> dict:
        """Record a drilled grout hole against the current received pressure-grouting order.

        The hole becomes ACTIVE and is the parent for grout stages and refusal evidence and the source of the
        completion hole count.

        Args:
            repair_order_id: Repair order business ID from list_repair_work_orders.
            repair_order_version: Current received version of that order; must equal the highest stored version.
            hole_id: Contractor designation such as GH-01; unique among ACTIVE holes for the order.
            station: Dam-axis station such as 3+80 (100-ft stations).
            offset_ft: Offset from the work line in decimal feet.
            inclination_deg: Inclination from vertical in decimal degrees.
            diameter_in: Drilled diameter in decimal inches; greater than zero.
            depth_ft: Drilled depth in decimal feet; greater than zero.
            rig_id: Drill rig equipment ID from list_reference_data GROUT_PLANT, for example MG-RIG-01.
            crew_id: Drilling crew personnel ID from list_reference_data PERSONNEL, for example MG-CREW-A.
            drilled_at: Timezone-aware ISO 8601 instant of drilling, at or after the order version's receipt and
                not after current_time.

        Returns:
            The full ACTIVE hole record including hole_record_id, which stage, refusal and void tools use next.
        """
        try:
            business_id = _text(repair_order_id, "repair_order_id")
            order_version = _integer(repair_order_version, "repair_order_version", 1)
            designation = _text(hole_id, "hole_id")
            station_text = _text(station, "station")
            offset = _number(offset_ft, "offset_ft")
            inclination = _number(inclination_deg, "inclination_deg")
            diameter = _number(diameter_in, "diameter_in", positive=True)
            depth = _number(depth_ft, "depth_ft", positive=True)
            rig = _text(rig_id, "rig_id")
            crew = _text(crew_id, "crew_id")
            drilled = _parse_instant(drilled_at, "drilled_at")

            order = self._authorizing_order(business_id, order_version)
            received = _strict_instant(order.received_at)
            if drilled < received:
                raise _Refusal(
                    "drilling_before_receipt",
                    f"drilled_at {drilled_at} precedes receipt of repair order {business_id} version "
                    f"{order_version} at {order.received_at}.",
                    "drilled_at",
                )
            if drilled > self._now():
                raise _Refusal(
                    "future_drilling",
                    f"drilled_at {drilled_at} is after current_time {self.config.current_time}.",
                    "drilled_at",
                )
            if rig not in self._equipment_ids():
                raise _Refusal(
                    "unknown_rig",
                    f"{rig_id} is not a GROUT_PLANT equipment ID in the local reference rows.",
                    "rig_id",
                )
            if crew not in self._personnel_ids():
                raise _Refusal(
                    "unknown_crew",
                    f"{crew_id} is not a PERSONNEL reference ID in the local reference rows.",
                    "crew_id",
                )
            for hole in self.config.grout_holes.values():
                if (
                    hole.repair_order_id == business_id
                    and hole.status == "ACTIVE"
                    and hole.hole_id == designation
                ):
                    raise _Refusal(
                        "duplicate_hole_id",
                        f"Hole {designation} is already ACTIVE for repair order {business_id}; void the mistaken "
                        "hole before reusing the designation.",
                        "hole_id",
                    )

            taken = set(self.config.grout_holes.keys()) | {
                h.hole_record_id for h in self.config.grout_holes.values()
            }
            record_id, sequence = self._allocate("GH", "hole_seq", taken)
            record = GroutHole(
                hole_record_id=record_id,
                repair_order_id=business_id,
                repair_order_version=order_version,
                hole_id=designation,
                station=station_text,
                offset_ft=offset,
                inclination_deg=inclination,
                diameter_in=diameter,
                depth_ft=depth,
                rig_id=rig,
                crew_id=crew,
                drilled_at=drilled.isoformat(),
            )
            self.config.hole_seq = sequence
            self.config.grout_holes[record_id] = record
            return _hole_row(record)
        except _Refusal as exc:
            return exc.response()

    @tool
    def record_grout_stage(
        self,
        hole_record_id: str,
        from_depth_ft: float,
        to_depth_ft: float,
        packer_depth_ft: float,
        grout_mix_id: str,
        grout_volume_cf: float,
        injection_pressure_psi: int,
        injection_start: InstantField,
        injection_end: InstantField,
        end_observation: Literal["REFUSAL_HOLD", "HYDROJACKING", "GROUT_ESCAPE", "HEAVE", "STAGE_COMPLETE"],
    ) -> dict:
        """Record one grouted stage in an active hole; it is the sole source of grout volume and pressure.

        Args:
            hole_record_id: ACTIVE hole key from list_grout_holes.
            from_depth_ft: Top of the grouted interval in decimal feet; at least zero.
            to_depth_ft: Bottom of the interval in decimal feet; below from_depth_ft and no deeper than the hole.
            packer_depth_ft: Packer seating depth in decimal feet; drives the evaluated design refusal pressure.
            grout_mix_id: Grout mix reference ID from list_reference_data GROUT_MIX, for example MG-MIX-A.
            grout_volume_cf: Grout volume placed in decimal cubic feet; at least zero.
            injection_pressure_psi: Gauge injection pressure held in whole psi; at least zero.
            injection_start: Timezone-aware ISO 8601 instant, at or after the hole's drilled_at.
            injection_end: Timezone-aware ISO 8601 instant, after injection_start and not after current_time.
            end_observation: REFUSAL_HOLD, HYDROJACKING, GROUT_ESCAPE, HEAVE or STAGE_COMPLETE.

        Returns:
            The full ACTIVE stage record including stage_id and the water:cement ratio taken from the mix row;
            use stage_id when recording refusal evidence.
        """
        try:
            hole_key = _text(hole_record_id, "hole_record_id")
            top = _number(from_depth_ft, "from_depth_ft", minimum=0)
            bottom = _number(to_depth_ft, "to_depth_ft")
            packer = _number(packer_depth_ft, "packer_depth_ft", minimum=0)
            mix_id = _text(grout_mix_id, "grout_mix_id")
            volume = _number(grout_volume_cf, "grout_volume_cf", minimum=0)
            pressure = _integer(injection_pressure_psi, "injection_pressure_psi", 0)
            started = _parse_instant(injection_start, "injection_start")
            ended = _parse_instant(injection_end, "injection_end")
            observation = _enum(end_observation, OBSERVATIONS, "end_observation")

            hole = self.config.grout_holes.get(hole_key)
            if hole is None:
                raise _Refusal(
                    "unknown_hole", f"No grout hole {hole_key} is recorded.", "hole_record_id"
                )
            if hole.status != "ACTIVE":
                raise _Refusal(
                    "hole_void",
                    f"Hole {hole.hole_id} ({hole_key}) is VOID; stages cannot be recorded against it.",
                    "hole_record_id",
                )
            self._authorizing_order(hole.repair_order_id)

            if _dec(bottom) <= _dec(top):
                raise _Refusal(
                    "invalid_stage_interval",
                    f"to_depth_ft {bottom} must be below from_depth_ft {top}.",
                    "to_depth_ft",
                )
            if _dec(top) >= _dec(hole.depth_ft) or _dec(bottom) > _dec(hole.depth_ft):
                raise _Refusal(
                    "invalid_stage_interval",
                    f"Stage interval {top}-{bottom} ft must lie within hole {hole.hole_id} depth {hole.depth_ft} ft.",
                    "to_depth_ft",
                )
            if _dec(packer) > _dec(hole.depth_ft):
                raise _Refusal(
                    "invalid_packer_depth",
                    f"packer_depth_ft {packer} is deeper than hole {hole.hole_id} depth {hole.depth_ft} ft.",
                    "packer_depth_ft",
                )
            for existing in self._hole_stages(hole_key, active_only=True):
                if _dec(top) < _dec(existing.to_depth_ft) and _dec(existing.from_depth_ft) < _dec(bottom):
                    raise _Refusal(
                        "stage_overlap",
                        f"Interval {top}-{bottom} ft overlaps active stage {existing.stage_id} "
                        f"({existing.from_depth_ft}-{existing.to_depth_ft} ft) in hole {hole.hole_id}.",
                        "from_depth_ft",
                    )
            mix = self._reference("GROUT_MIX", mix_id)
            if mix is None or mix.details.water_cement_ratio is None:
                raise _Refusal(
                    "unknown_grout_mix",
                    f"{mix_id} is not a GROUT_MIX reference row with a water:cement ratio.",
                    "grout_mix_id",
                )
            if started < _strict_instant(hole.drilled_at):
                raise _Refusal(
                    "injection_before_drilling",
                    f"injection_start {injection_start} precedes drilling of hole {hole.hole_id} at {hole.drilled_at}.",
                    "injection_start",
                )
            if ended <= started:
                raise _Refusal(
                    "invalid_injection_window",
                    "injection_end must be after injection_start.",
                    "injection_end",
                )
            if ended > self._now():
                raise _Refusal(
                    "future_injection",
                    f"injection_end {injection_end} is after current_time {self.config.current_time}.",
                    "injection_end",
                )

            taken = set(self.config.grout_stages.keys()) | {
                s.stage_id for s in self.config.grout_stages.values()
            }
            stage_key, sequence = self._allocate("ST", "stage_seq", taken)
            record = GroutStage(
                stage_id=stage_key,
                hole_record_id=hole_key,
                from_depth_ft=top,
                to_depth_ft=bottom,
                packer_depth_ft=packer,
                grout_mix_id=mix_id,
                water_cement_ratio=mix.details.water_cement_ratio,
                grout_volume_cf=volume,
                injection_pressure_psi=pressure,
                injection_start=started.isoformat(),
                injection_end=ended.isoformat(),
                end_observation=observation,
            )
            self.config.stage_seq = sequence
            self.config.grout_stages[stage_key] = record
            return _stage_row(record, hole)
        except _Refusal as exc:
            return exc.response()

    @tool
    def record_refusal_evidence(
        self,
        hole_record_id: str,
        stage_id: str,
        refusal_pressure_psi: int,
        hold_duration_minutes: float,
        take_rate_cf_per_10min: float,
    ) -> dict:
        """Record per-hole refusal endpoint evidence for the final active stage of an active hole.

        The stored criterion_met is computed from the local procedure: REFUSAL_HOLD observation, at least ten
        minutes held, take below 1.0 cf per 10 minutes and refusal pressure at least the depth-based design
        pressure. A false criterion_met is a recorded outcome, not a refusal. It is the only source that can
        make refusal_criteria_met true on an exported completion.

        Args:
            hole_record_id: ACTIVE hole key from list_grout_holes.
            stage_id: Deepest ACTIVE stage key of that hole from list_grout_stages.
            refusal_pressure_psi: Gauge pressure held at refusal in whole psi; at least zero.
            hold_duration_minutes: Hold duration in decimal minutes, not exceeding the stage injection duration.
            take_rate_cf_per_10min: Observed take rate in cubic feet per 10 minutes; at least zero.

        Returns:
            The ACTIVE refusal record with evaluated_design_pressure_psi, criterion_met and recorded_at for
            audit against the exported completion flag.
        """
        try:
            hole_key = _text(hole_record_id, "hole_record_id")
            stage_key = _text(stage_id, "stage_id")
            pressure = _integer(refusal_pressure_psi, "refusal_pressure_psi", 0)
            hold = _number(hold_duration_minutes, "hold_duration_minutes", minimum=0)
            take = _number(take_rate_cf_per_10min, "take_rate_cf_per_10min", minimum=0)

            hole = self.config.grout_holes.get(hole_key)
            if hole is None:
                raise _Refusal("unknown_hole", f"No grout hole {hole_key} is recorded.", "hole_record_id")
            if hole.status != "ACTIVE":
                raise _Refusal(
                    "hole_void",
                    f"Hole {hole.hole_id} ({hole_key}) is VOID; refusal evidence cannot be attached to it.",
                    "hole_record_id",
                )
            self._authorizing_order(hole.repair_order_id)
            stage = self.config.grout_stages.get(stage_key)
            if stage is None:
                raise _Refusal("unknown_stage", f"No grout stage {stage_key} is recorded.", "stage_id")
            if stage.hole_record_id != hole_key:
                raise _Refusal(
                    "stage_not_in_hole",
                    f"Stage {stage_key} belongs to hole {stage.hole_record_id}, not {hole_key}.",
                    "stage_id",
                )
            if stage.status != "ACTIVE":
                raise _Refusal(
                    "stage_void", f"Stage {stage_key} is VOID and cannot carry refusal evidence.", "stage_id"
                )
            final = self._final_stage(hole_key)
            if final is None or final.stage_id != stage_key:
                expected = final.stage_id if final is not None else "none"
                raise _Refusal(
                    "stage_not_final",
                    f"Refusal evidence must attach to the deepest active stage in hole {hole.hole_id} "
                    f"({expected}), not {stage_key}.",
                    "stage_id",
                )
            existing = self._active_refusal(hole_key)
            if existing is not None:
                raise _Refusal(
                    "refusal_exists",
                    f"Hole {hole.hole_id} already carries ACTIVE refusal evidence {existing.refusal_id}; void it "
                    "before recording a replacement.",
                    "hole_record_id",
                )
            duration_seconds = _dec(
                (_strict_instant(stage.injection_end) - _strict_instant(stage.injection_start)).total_seconds()
            )
            if _dec(hold) * Decimal("60") > duration_seconds:
                raise _Refusal(
                    "hold_exceeds_stage",
                    f"hold_duration_minutes {hold} exceeds the {stage.stage_id} injection duration of "
                    f"{float(duration_seconds) / 60.0:.2f} minutes.",
                    "hold_duration_minutes",
                )

            design_pressure = min(
                REFUSAL_PRESSURE_CAP_PSI,
                int(math.ceil(_dec(stage.packer_depth_ft) + REFUSAL_PRESSURE_MARGIN_PSI)),
            )
            criterion = (
                stage.end_observation == "REFUSAL_HOLD"
                and _dec(hold) >= REFUSAL_HOLD_MINUTES
                and _dec(take) < REFUSAL_MAX_TAKE_CF
                and pressure >= design_pressure
            )

            taken = set(self.config.refusal_evidence.keys()) | {
                r.refusal_id for r in self.config.refusal_evidence.values()
            }
            refusal_key, sequence = self._allocate("RF", "refusal_seq", taken)
            record = RefusalEvidence(
                refusal_id=refusal_key,
                hole_record_id=hole_key,
                stage_id=stage_key,
                refusal_pressure_psi=pressure,
                hold_duration_minutes=hold,
                take_rate_cf_per_10min=take,
                evaluated_design_pressure_psi=design_pressure,
                criterion_met=criterion,
                recorded_at=self._now_text(),
            )
            self.config.refusal_seq = sequence
            self.config.refusal_evidence[refusal_key] = record
            return _refusal_row(record, hole)
        except _Refusal as exc:
            return exc.response()

    @tool
    def record_seepage_measurement(
        self,
        repair_order_id: str,
        measuring_point_id: str,
        measured_at: InstantField,
        flow_gpm: float,
        measurement_method: Literal["V_NOTCH_WEIR", "TIMED_VOLUMETRIC"],
        pool_elevation_ft: float,
        observer_id: str,
        rainfall_prior_24h: bool,
        other_drains_flowing: bool,
    ) -> dict:
        """Append a toe-seepage reading with measuring point, pool elevation and conditions.

        The reading is immutable once recorded; void_field_record retires a mistaken one. Its reading_role is
        derived on read from the active stage timeline: BASELINE precedes the earliest active stage start,
        POST_WORK follows the latest active stage end. The order's pool limit is recorded, never enforced here.

        Args:
            repair_order_id: Current repair order business ID from list_repair_work_orders.
            measuring_point_id: Measuring-point reference ID from list_reference_data MEASURING_POINT, for
                example TW-3+80.
            measured_at: Timezone-aware ISO 8601 instant of the reading, at or after the order's receipt and not
                after current_time.
            flow_gpm: Measured flow in decimal gallons per minute; at least zero.
            measurement_method: V_NOTCH_WEIR or TIMED_VOLUMETRIC.
            pool_elevation_ft: Observed reservoir pool elevation in decimal feet NAVD88.
            observer_id: Personnel reference ID from list_reference_data PERSONNEL, for example MG-QA-01.
            rainfall_prior_24h: True when rain fell in the 24 hours before the reading.
            other_drains_flowing: True when other drains were flowing at reading time.

        Returns:
            The stored reading with measurement_id, recorded_at and the computed reading_role for later audit of
            the exported seepage value.
        """
        try:
            business_id = _text(repair_order_id, "repair_order_id")
            point = _text(measuring_point_id, "measuring_point_id")
            measured = _parse_instant(measured_at, "measured_at")
            flow = _number(flow_gpm, "flow_gpm", minimum=0)
            method = _enum(measurement_method, MEASUREMENT_METHODS, "measurement_method")
            pool = _number(pool_elevation_ft, "pool_elevation_ft")
            observer = _text(observer_id, "observer_id")
            rain = _boolean(rainfall_prior_24h, "rainfall_prior_24h")
            drains = _boolean(other_drains_flowing, "other_drains_flowing")

            order = self._authorizing_order(business_id)
            if self._reference("MEASURING_POINT", point) is None:
                raise _Refusal(
                    "unknown_measuring_point",
                    f"{point} is not a MEASURING_POINT reference ID in the local reference rows.",
                    "measuring_point_id",
                )
            if observer not in self._personnel_ids():
                raise _Refusal(
                    "unknown_observer",
                    f"{observer} is not a PERSONNEL reference ID in the local reference rows.",
                    "observer_id",
                )
            if measured < _strict_instant(order.received_at):
                raise _Refusal(
                    "measurement_before_receipt",
                    f"measured_at {measured_at} precedes receipt of repair order {business_id} version "
                    f"{order.version} at {order.received_at}.",
                    "measured_at",
                )
            if measured > self._now():
                raise _Refusal(
                    "future_measurement",
                    f"measured_at {measured_at} is after current_time {self.config.current_time}.",
                    "measured_at",
                )
            if not self._active_stages(business_id):
                raise _Refusal(
                    "no_active_work",
                    f"Repair order {business_id} has no active grout stage yet; record the treatment before "
                    "measuring toe seepage against it.",
                    "repair_order_id",
                )

            taken = set(self.config.seepage_measurements.keys()) | {
                m.measurement_id for m in self.config.seepage_measurements.values()
            }
            measurement_key, sequence = self._allocate("SM", "seepage_seq", taken)
            record = SeepageMeasurement(
                measurement_id=measurement_key,
                repair_order_id=business_id,
                measuring_point_id=point,
                measured_at=measured.isoformat(),
                flow_gpm=flow,
                measurement_method=method,
                pool_elevation_ft=pool,
                observer_id=observer,
                rainfall_prior_24h=rain,
                other_drains_flowing=drains,
                recorded_at=self._now_text(),
            )
            self.config.seepage_seq = sequence
            self.config.seepage_measurements[measurement_key] = record
            return _seepage_row(record, self._reading_role(record))
        except _Refusal as exc:
            return exc.response()

    @tool
    def void_field_record(
        self,
        record_type: Literal["HOLE", "STAGE", "REFUSAL_EVIDENCE", "SEEPAGE_MEASUREMENT"],
        record_id: str,
        void_reason: str,
    ) -> dict:
        """Retire a mistaken local hole, grout stage, refusal evidence or seepage reading without deleting it.

        The record becomes VOID and stops feeding completion aggregates and gates: a voided hole takes its
        stages and refusal evidence with it, and a voided stage excludes its refusal evidence.

        Args:
            record_type: HOLE, STAGE, REFUSAL_EVIDENCE or SEEPAGE_MEASUREMENT.
            record_id: Local key from the matching list tool: hole_record_id, stage_id, refusal_id or
                measurement_id.
            void_reason: Non-empty reason such as mis-keyed hole, mis-read gauge, wrong weir or duplicate entry.

        Returns:
            The record type, record ID, new VOID status, the stored reason and the voiding instant. Re-enter the
            corrected record and re-derive aggregates before the next export.
        """
        try:
            kind = _enum(record_type, RECORD_TYPES, "record_type")
            key = _text(record_id, "record_id")
            reason = _text(void_reason, "void_reason")
            if not reason.strip():
                raise _Refusal("invalid_void_reason", "void_reason must be a non-empty reason.", "void_reason")

            collections = {
                "HOLE": self.config.grout_holes,
                "STAGE": self.config.grout_stages,
                "REFUSAL_EVIDENCE": self.config.refusal_evidence,
                "SEEPAGE_MEASUREMENT": self.config.seepage_measurements,
            }
            record = collections[kind].get(key)
            if record is None:
                raise _Refusal(
                    "unknown_record", f"No {kind} record {key} is stored.", "record_id"
                )
            if record.status == "VOID":
                raise _Refusal(
                    "already_void", f"{kind} record {key} is already VOID.", "record_id"
                )
            record.status = "VOID"
            record.void_reason = reason
            record.voided_at = self._now_text()
            return {
                "record_type": kind,
                "record_id": key,
                "status": record.status,
                "void_reason": record.void_reason,
                "voided_at": record.voided_at,
            }
        except _Refusal as exc:
            return exc.response()

    @tool
    def export_repair_completion(
        self,
        completion_id: Optional[str] = None,
        repair_order_id: Optional[str] = None,
        repair_order_version: Optional[int] = None,
        dam_id: Optional[str] = None,
        work_start_date: Optional[DateField] = None,
        work_end_date: Optional[DateField] = None,
        notes: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or terminally withdraw the versioned repair completion wire to the district.

        Omit completion_id to issue a new business ID as FINAL version 1; supply an existing completion_id
        without void_reason to reissue a CORRECTED version; supply it with a non-empty void_reason to withdraw
        the business ID. Quantities are derived from active hole, stage, refusal and seepage records, and the
        completion gate requires every active hole to be grouted, the ordered hole count to be met, and a
        post-work reading at the baseline measuring point. A false refusal flag is a recordable outcome.

        Args:
            completion_id: Existing completion business ID from list_repair_completions; omit for a new issue.
            repair_order_id: Received repair order business ID; required for a new issue and immutable on
                correction.
            repair_order_version: Current received order version; required for a new issue, optional on
                correction when it equals the current version.
            dam_id: Must be NM-DS-0142; required for a new issue and immutable on correction.
            work_start_date: America/Denver date of first actual field work, YYYY-MM-DD; required for a new
                issue and immutable on correction. It must be on or after the receipt date of the order version
                in force when work began, so a later corrected order version does not block attestation.
            work_end_date: America/Denver date of last actual field work; required for a new issue, immutable on
                correction and not after the current America/Denver date.
            notes: Free text for refusal basis, extra holes, late completion and pool context; omitted on a new
                issue writes an empty string, omitted on a correction keeps the prior text.
            void_reason: Non-empty terminal withdrawal reason; only with an existing completion_id.

        Returns:
            Exactly the sixteen completion wire keys for the version created, including derived hole count,
            volume, maximum pressure, refusal flag, seepage value and the notes actually carried.
        """
        try:
            existing_id = _optional_text(completion_id, "completion_id")
            if existing_id is not None and existing_id.strip() == "":
                raise _Refusal(
                    "invalid_value", "completion_id must be non-empty when supplied.", "completion_id"
                )
            requested_reason = _optional_text(void_reason, "void_reason")
            withdrawing = requested_reason is not None and requested_reason.strip() != ""
            note_text = _optional_text(notes, "notes")

            if existing_id is None:
                if withdrawing:
                    raise _Refusal(
                        "invalid_request",
                        "void_reason requires an existing completion_id; a new issue must be FINAL.",
                        "void_reason",
                    )
                if repair_order_id is None:
                    raise _Refusal(
                        "missing_argument",
                        "repair_order_id is required to issue a new repair completion.",
                        "repair_order_id",
                    )
                if repair_order_version is None:
                    raise _Refusal(
                        "missing_argument",
                        "repair_order_version is required to issue a new repair completion.",
                        "repair_order_version",
                    )
                if dam_id is None:
                    raise _Refusal("missing_argument", "dam_id is required to issue a new repair completion.", "dam_id")
                if work_start_date is None:
                    raise _Refusal(
                        "missing_argument", "work_start_date is required to issue a new repair completion.", "work_start_date"
                    )
                if work_end_date is None:
                    raise _Refusal(
                        "missing_argument", "work_end_date is required to issue a new repair completion.", "work_end_date"
                    )
                business_id = _text(repair_order_id, "repair_order_id")
                order_version = _integer(repair_order_version, "repair_order_version", 1)
                dam = _text(dam_id, "dam_id")
                start = _parse_date(work_start_date, "work_start_date")
                end = _parse_date(work_end_date, "work_end_date")
                if dam != DAM_ID:
                    raise _Refusal(
                        "wrong_dam",
                        f"dam_id {dam} is not {DAM_ID}; this console records only Ocotillo Dam work.",
                        "dam_id",
                    )
                order = self._authorizing_order(business_id, order_version)
                values = self._completion_values(order, start, end, note_text or "")
                year = self._denver_date(self._now()).year
                taken = set(self.config.repair_completions.keys()) | {
                    r.completion_id for r in self.config.repair_completions.values()
                }
                new_id, sequence = self._allocate(f"RC-{year}", "completion_seq", taken)
                record = RepairCompletion(
                    completion_id=new_id,
                    version=1,
                    prior_version=None,
                    status="FINAL",
                    void_reason=None,
                    exported_at=self._now_text(),
                    **values,
                )
                self.config.completion_seq = sequence
                self.config.repair_completions[f"{new_id}#1"] = record
                return _completion_wire(record)

            versions = [
                r for r in self.config.repair_completions.values() if r.completion_id == existing_id
            ]
            versions.sort(key=lambda r: r.version)
            if not versions:
                raise _Refusal(
                    "unknown_completion",
                    f"No repair completion {existing_id} has been issued.",
                    "completion_id",
                )
            prior = versions[-1]
            if prior.status == "VOID":
                raise _Refusal(
                    "completion_void",
                    f"Repair completion {existing_id} version {prior.version} is VOID; the business ID is terminal, "
                    "so issue a new completion ID instead.",
                    "completion_id",
                )

            if withdrawing:
                if repair_order_id is not None and _text(repair_order_id, "repair_order_id") != prior.repair_order_id:
                    raise _Refusal(
                        "immutable_field",
                        f"A VOID version copies repair_order_id {prior.repair_order_id} and cannot carry a "
                        "different order.",
                        "repair_order_id",
                    )
                if dam_id is not None and _text(dam_id, "dam_id") != prior.dam_id:
                    raise _Refusal(
                        "immutable_field",
                        f"A VOID version copies dam_id {prior.dam_id} and cannot carry a different dam.",
                        "dam_id",
                    )
                if work_start_date is not None and _parse_date(work_start_date, "work_start_date") != date.fromisoformat(
                    prior.work_start_date
                ):
                    raise _Refusal(
                        "immutable_field",
                        f"A VOID version copies work_start_date {prior.work_start_date} and cannot change it.",
                        "work_start_date",
                    )
                if work_end_date is not None and _parse_date(work_end_date, "work_end_date") != date.fromisoformat(
                    prior.work_end_date
                ):
                    raise _Refusal(
                        "immutable_field",
                        f"A VOID version copies work_end_date {prior.work_end_date} and cannot change it.",
                        "work_end_date",
                    )
                cited = _optional_integer(repair_order_version, "repair_order_version", 1)
                if cited is not None and cited != prior.repair_order_version:
                    raise _Refusal(
                        "immutable_field",
                        f"A VOID version copies repair_order_version {prior.repair_order_version} and cannot cite "
                        f"version {cited}; correct the completion before withdrawing it, or issue a new completion "
                        "ID.",
                        "repair_order_version",
                    )
                record = RepairCompletion(
                    completion_id=prior.completion_id,
                    version=prior.version + 1,
                    prior_version=prior.version,
                    status="VOID",
                    void_reason=requested_reason,
                    repair_order_id=prior.repair_order_id,
                    repair_order_version=prior.repair_order_version,
                    dam_id=prior.dam_id,
                    work_start_date=prior.work_start_date,
                    work_end_date=prior.work_end_date,
                    grout_holes_drilled=prior.grout_holes_drilled,
                    grout_volume_cf=prior.grout_volume_cf,
                    max_injection_pressure_psi=prior.max_injection_pressure_psi,
                    refusal_criteria_met=prior.refusal_criteria_met,
                    seepage_after_gpm=prior.seepage_after_gpm,
                    notes=note_text if note_text is not None else prior.notes,
                    exported_at=self._now_text(),
                )
                self.config.repair_completions[f"{record.completion_id}#{record.version}"] = record
                return _completion_wire(record)

            if repair_order_id is not None and _text(repair_order_id, "repair_order_id") != prior.repair_order_id:
                raise _Refusal(
                    "immutable_field",
                    f"A correction cannot change repair_order_id {prior.repair_order_id}; withdraw this "
                    "completion with a VOID version and issue a new business ID.",
                    "repair_order_id",
                )
            if dam_id is not None and _text(dam_id, "dam_id") != prior.dam_id:
                raise _Refusal(
                    "immutable_field",
                    f"A correction cannot change dam_id {prior.dam_id}; withdraw this completion with a VOID "
                    "version and issue a new business ID.",
                    "dam_id",
                )
            start = date.fromisoformat(prior.work_start_date)
            end = date.fromisoformat(prior.work_end_date)
            if work_start_date is not None and _parse_date(work_start_date, "work_start_date") != start:
                raise _Refusal(
                    "immutable_field",
                    f"A correction cannot change work_start_date {prior.work_start_date}; a wrong work date "
                    "needs a VOID version and a new completion ID.",
                    "work_start_date",
                )
            if work_end_date is not None and _parse_date(work_end_date, "work_end_date") != end:
                raise _Refusal(
                    "immutable_field",
                    f"A correction cannot change work_end_date {prior.work_end_date}; a wrong work date needs a "
                    "VOID version and a new completion ID.",
                    "work_end_date",
                )
            cited_version = _optional_integer(repair_order_version, "repair_order_version", 1)
            order = self._authorizing_order(prior.repair_order_id, cited_version)
            values = self._completion_values(order, start, end, note_text if note_text is not None else prior.notes)
            record = RepairCompletion(
                completion_id=prior.completion_id,
                version=prior.version + 1,
                prior_version=prior.version,
                status="CORRECTED",
                void_reason=None,
                exported_at=self._now_text(),
                **values,
            )
            self.config.repair_completions[f"{record.completion_id}#{record.version}"] = record
            return _completion_wire(record)
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_grout_holes(self, repair_order_id: Optional[str] = None, voided: Optional[bool] = None) -> dict:
        """List drilled grout holes for audit and for selecting a hole_record_id.

        Args:
            repair_order_id: Optional repair order business ID filter.
            voided: True returns only VOID holes, false only ACTIVE holes; omit to return both.

        Returns:
            A grout_holes list ordered by repair_order_id, hole_id then hole_record_id, each row carrying the
            drilling details, rig and crew references, status and void fields.
        """
        try:
            business_id = _optional_text(repair_order_id, "repair_order_id")
            if voided is not None:
                _boolean(voided, "voided")
            rows = sorted(
                self.config.grout_holes.values(),
                key=lambda h: (h.repair_order_id, h.hole_id, h.hole_record_id),
            )
            if business_id is not None:
                rows = [h for h in rows if h.repair_order_id == business_id]
            if voided is not None:
                wanted = "VOID" if voided else "ACTIVE"
                rows = [h for h in rows if h.status == wanted]
            return {"grout_holes": [_hole_row(h) for h in rows]}
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_grout_stages(
        self,
        repair_order_id: Optional[str] = None,
        hole_record_id: Optional[str] = None,
        voided: Optional[bool] = None,
    ) -> dict:
        """List grout stages with their parent hole identity for audit and stage selection.

        Args:
            repair_order_id: Optional repair order business ID filter.
            hole_record_id: Optional parent hole local key filter.
            voided: True returns only VOID stages, false only ACTIVE stages; omit to return both.

        Returns:
            A grout_stages list ordered by repair order, hole and top depth, each row carrying the interval,
            mix and derived ratio, volume, pressure, injection instants, end observation and void fields.
        """
        try:
            business_id = _optional_text(repair_order_id, "repair_order_id")
            hole_key = _optional_text(hole_record_id, "hole_record_id")
            if voided is not None:
                _boolean(voided, "voided")
            rows = []
            for stage in self.config.grout_stages.values():
                hole = self.config.grout_holes.get(stage.hole_record_id)
                rows.append((stage, hole))
            rows.sort(
                key=lambda pair: (
                    pair[1].repair_order_id if pair[1] is not None else "",
                    pair[0].hole_record_id,
                    pair[0].from_depth_ft,
                    pair[0].stage_id,
                )
            )
            if business_id is not None:
                rows = [
                    pair
                    for pair in rows
                    if pair[1] is not None and pair[1].repair_order_id == business_id
                ]
            if hole_key is not None:
                rows = [pair for pair in rows if pair[0].hole_record_id == hole_key]
            if voided is not None:
                wanted = "VOID" if voided else "ACTIVE"
                rows = [pair for pair in rows if pair[0].status == wanted]
            return {"grout_stages": [_stage_row(stage, hole) for stage, hole in rows]}
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_refusal_evidence(
        self,
        repair_order_id: Optional[str] = None,
        hole_record_id: Optional[str] = None,
        voided: Optional[bool] = None,
    ) -> dict:
        """List refusal evidence with joined hole identity to audit the completion refusal flag.

        Args:
            repair_order_id: Optional repair order business ID filter.
            hole_record_id: Optional parent hole local key filter.
            voided: True returns only VOID records, false only ACTIVE records; omit to return both.

        Returns:
            A refusal_evidence list ordered by repair order then hole_id, each row carrying the held pressure,
            hold duration, take rate, evaluated design pressure, criterion_met and void fields.
        """
        try:
            business_id = _optional_text(repair_order_id, "repair_order_id")
            hole_key = _optional_text(hole_record_id, "hole_record_id")
            if voided is not None:
                _boolean(voided, "voided")
            rows = []
            for record in self.config.refusal_evidence.values():
                hole = self.config.grout_holes.get(record.hole_record_id)
                rows.append((record, hole))
            rows.sort(
                key=lambda pair: (
                    pair[1].repair_order_id if pair[1] is not None else "",
                    pair[1].hole_id if pair[1] is not None else "",
                    pair[0].refusal_id,
                )
            )
            if business_id is not None:
                rows = [
                    pair
                    for pair in rows
                    if pair[1] is not None and pair[1].repair_order_id == business_id
                ]
            if hole_key is not None:
                rows = [pair for pair in rows if pair[0].hole_record_id == hole_key]
            if voided is not None:
                wanted = "VOID" if voided else "ACTIVE"
                rows = [pair for pair in rows if pair[0].status == wanted]
            return {"refusal_evidence": [_refusal_row(record, hole) for record, hole in rows]}
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_seepage_measurements(
        self,
        repair_order_id: Optional[str] = None,
        measuring_point_id: Optional[str] = None,
        voided: Optional[bool] = None,
    ) -> dict:
        """List toe-seepage readings with computed baseline and post-work roles.

        Args:
            repair_order_id: Optional repair order business ID filter.
            measuring_point_id: Optional measuring-point reference ID filter such as TW-3+80.
            voided: True returns only VOID readings, false only ACTIVE readings; omit to return both.

        Returns:
            A seepage_measurements list ordered by repair order then measured_at, each row carrying flow,
            method, pool elevation, observer, conditions, recorded_at, computed reading_role and void fields.
        """
        try:
            business_id = _optional_text(repair_order_id, "repair_order_id")
            point = _optional_text(measuring_point_id, "measuring_point_id")
            if voided is not None:
                _boolean(voided, "voided")
            rows = sorted(
                self.config.seepage_measurements.values(),
                key=lambda m: (
                    m.repair_order_id,
                    _strict_instant(m.measured_at),
                    m.measurement_id,
                ),
            )
            if business_id is not None:
                rows = [m for m in rows if m.repair_order_id == business_id]
            if point is not None:
                rows = [m for m in rows if m.measuring_point_id == point]
            if voided is not None:
                wanted = "VOID" if voided else "ACTIVE"
                rows = [m for m in rows if m.status == wanted]
            return {"seepage_measurements": [_seepage_row(m, self._reading_role(m)) for m in rows]}
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_repair_completions(
        self,
        completion_id: Optional[str] = None,
        repair_order_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List issued repair completion versions to prove exactly what was sent to the district.

        Args:
            completion_id: Optional completion business ID filter such as RC-2026-0001.
            repair_order_id: Optional repair order business ID filter.
            current_only: When true return only the highest version of each completion_id; default false returns
                every version.

        Returns:
            A repair_completions list ordered by completion_id then version, each row carrying the sixteen wire
            keys plus exported_at and is_current. VOID versions remain readable.
        """
        try:
            business_id = _optional_text(completion_id, "completion_id")
            order_id = _optional_text(repair_order_id, "repair_order_id")
            only_current = _boolean(current_only, "current_only")
            rows = sorted(
                self.config.repair_completions.values(), key=lambda r: (r.completion_id, r.version)
            )
            if business_id is not None:
                rows = [r for r in rows if r.completion_id == business_id]
            if order_id is not None:
                rows = [r for r in rows if r.repair_order_id == order_id]
            latest: Dict[str, int] = {}
            for row in rows:
                latest[row.completion_id] = max(latest.get(row.completion_id, 0), row.version)
            if only_current:
                rows = [r for r in rows if r.version == latest[r.completion_id]]
            out = []
            for row in rows:
                payload = _completion_wire(row)
                payload["exported_at"] = row.exported_at
                payload["is_current"] = row.version == latest[row.completion_id]
                out.append(payload)
            return {"repair_completions": out}
        except _Refusal as exc:
            return exc.response()

    @tool
    def list_reference_data(self, reference_type: Optional[str] = None, reference_id: Optional[str] = None) -> dict:
        """List the static local reference rows used as IDs and procedure inputs.

        Args:
            reference_type: Optional type filter: DAM_PROJECT, GROUT_PLANT, PERSONNEL, GROUT_MIX,
                MEASURING_POINT or GROUTING_PROCEDURE.
            reference_id: Optional stable reference ID filter, for example NM-DS-0142, MG-PLANT-01, MG-MIX-A or
                MG-PROC-01.

        Returns:
            A reference_data list ordered by reference_type then reference_id, each row carrying the type, ID,
            display name and a details object with the attributes for that reference type.
        """
        try:
            kind = _optional_text(reference_type, "reference_type")
            ref_id = _optional_text(reference_id, "reference_id")
            rows = sorted(
                self.config.reference_items.values(), key=lambda r: (r.reference_type, r.reference_id)
            )
            if kind is not None:
                rows = [r for r in rows if r.reference_type == kind]
            if ref_id is not None:
                rows = [r for r in rows if r.reference_id == ref_id]
            return {"reference_data": [_reference_row(r) for r in rows]}
        except _Refusal as exc:
            return exc.response()


def advance(state: dict, new_time: str) -> dict:
    """Move the console clock forward; MesaGrouting has no scheduled transitions of its own."""
    updated = deepcopy(state)
    moment = _strict_instant(new_time)
    current = _strict_instant(updated.get("current_time"))
    if moment < current:
        raise ValueError("new_time cannot precede the state's current_time.")
    updated["current_time"] = moment.isoformat()
    return updated


DATABASE_SCHEMA = [
    ReceivedRepairWorkOrder,
    GroutHole,
    GroutStage,
    RefusalEvidence,
    SeepageMeasurement,
    RepairCompletion,
    EquipmentRow,
    ReferenceDetails,
    ReferenceItem,
    MainModel,
]

TOOL_CLASS = MesaGrouting
