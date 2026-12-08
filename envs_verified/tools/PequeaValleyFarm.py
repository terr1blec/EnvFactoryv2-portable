"""Pequea Valley Farm herd and bulk-tank manager console (FARM-0142 / TANK-0142)."""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

FARM_ID = "FARM-0142"
TANK_ID = "TANK-0142"
COOP_ID = "COOP-PEQ-01"
HAULER_ID = "HAULER-LMT-01"
PLANT_ID = "PLANT-CON-01"
LAB_ID = "LAB-KEY-01"
REG_ID = "REG-PA-01"
TANKER_ID = "TRK-208"
DRIVER_ID = "DRV-114"
TANK_NAME = "Pequea Valley Farm bulk tank 2"
RELEASE_TARGETS = (HAULER_ID, COOP_ID)
RELEASE_TEMPERATURE_LIMIT = Decimal("45.0")
INITIAL_TIME = "2026-07-20T13:00:00+00:00"

WITHHOLDING_REASONS = ("ANTIBIOTIC_TREATMENT", "EQUIPMENT_FAILURE", "TEMPERATURE_NOT_MET", "OTHER")
FARM_RELEASE_STATUSES = ("RELEASED", "WITHHELD", "CORRECTED", "VOID")

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

MilkClass = Literal["GRADE_A", "MANUFACTURING_GRADE"]
TenderStatus = Literal["ISSUED", "WITHDRAWN"]
WithholdingReason = Literal["ANTIBIOTIC_TREATMENT", "EQUIPMENT_FAILURE", "TEMPERATURE_NOT_MET", "OTHER"]
DeterminationKind = Literal["CLEARED", "WARNING", "SUSPENDED", "REINSTATED"]
DeterminationStatus = Literal["FINAL", "CORRECTED", "WITHDRAWN"]
ReasonCode = Literal["ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
AcceptanceStatus = Literal["ACCEPTED", "HELD", "REJECTED"]
HoldReason = Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
ReportStatus = Literal["FINAL", "CORRECTED", "VOID"]

JsonScalar = Union[str, int, float, bool, None]

_FAR_PAST = datetime(1, 1, 1, tzinfo=timezone.utc)
_FAR_FUTURE = datetime(9999, 1, 1, tzinfo=timezone.utc)


class ReferenceRow(BaseModel):
    """A stable shared reference row copied into this console (never evidence of a load)."""

    ref_id: str = Field(description="Exact shared reference identifier, e.g. FARM-0142.")
    ref_type: Literal[
        "COOPERATIVE", "HAULER", "PLANT", "LABORATORY", "REGULATOR", "FARM", "BULK_TANK", "TANKER", "DRIVER"
    ] = Field(description="Kind of reference row.")
    name: str = Field(description="Human label of the reference row.")


class BulkTank(BaseModel):
    """The farm's own bulk tank row for TANK-0142."""

    bulk_tank_id: str = Field(description="Exact shared reference value TANK-0142.")
    farm_id: str = Field(description="Exact shared reference value FARM-0142.")
    name: str = Field(description="Human label of the tank.")
    current_reading_id: Optional[str] = Field(
        default=None, description="reading_id of the latest TankReading; null until one is recorded."
    )


class TankReading(BaseModel):
    """An append-only farm observation of milk on hand, temperature and outlet seal."""

    reading_id: str = Field(description="Server-assigned identifier TR-0001, TR-0002, ...")
    farm_id: str = Field(description="FARM-0142.")
    bulk_tank_id: str = Field(description="TANK-0142.")
    tank_pounds: int = Field(ge=0, description="Whole pounds of milk in the tank (integer lb).")
    temperature_f: float = Field(description="Milk temperature at the reading, degrees Fahrenheit, one decimal.")
    seal_id: str = Field(description="Exact outlet seal identifier fixed on the tank at the reading.")
    read_by: str = Field(description="Name or initials of the person who took the reading.")
    read_at: str = Field(description="Timezone-aware instant the reading was taken.")
    recorded_at: str = Field(description="Timezone-aware instant the console stored the reading.")


class ReceivedLoadTender(BaseModel):
    """The farm's received copy of one cooperative load-tender version (H9)."""

    tender_id: str = Field(description="Business ID of the tender, e.g. LT-2026-0719.")
    version: int = Field(ge=1, description="Tender version, starting at 1.")
    coop_id: str = Field(description="Issuing cooperative, COOP-PEQ-01.")
    farm_id: str = Field(description="FARM-0142.")
    bulk_tank_id: str = Field(description="TANK-0142.")
    pickup_date: str = Field(description="Calendar date in America/New_York of the pickup window.")
    pickup_window_start: str = Field(description="Timezone-aware start instant of the authorized window.")
    pickup_window_end: str = Field(description="Timezone-aware end instant of the authorized window.")
    estimated_pounds: int = Field(ge=0, description="Cooperative estimate for the load (integer lb).")
    milk_class: MilkClass = Field(description="GRADE_A or MANUFACTURING_GRADE.")
    hauler_id: str = Field(description="Authorized hauler.")
    tender_status: TenderStatus = Field(description="ISSUED or WITHDRAWN.")
    imported_at: str = Field(description="Timezone-aware instant this console stored the version.")


class ReceivedComplianceDetermination(BaseModel):
    """The farm's received copy of one state dairy-sanitation determination version (H12)."""

    determination_id: str = Field(description="Business ID of the determination.")
    version: int = Field(ge=1, description="Determination version, starting at 1.")
    coop_id: str = Field(description="COOP-PEQ-01, the other addressee of the same version.")
    farm_id: str = Field(description="FARM-0142.")
    creamery_id: str = Field(description="PLANT-CON-01, the creamery whose intake report was reviewed.")
    related_intake_report_id: str = Field(description="Intake report business ID reviewed.")
    related_intake_report_version: int = Field(ge=1, description="Exact intake report version reviewed.")
    regulator_id: str = Field(description="REG-PA-01.")
    determination: DeterminationKind = Field(description="CLEARED, WARNING, SUSPENDED or REINSTATED.")
    effective_at: str = Field(description="Timezone-aware instant the determination takes effect.")
    expires_at: Optional[str] = Field(description="Timezone-aware expiry instant, or null when none is scheduled.")
    reason_code: ReasonCode = Field(description="Reason for the determination.")
    determination_status: DeterminationStatus = Field(description="FINAL, CORRECTED or WITHDRAWN.")
    imported_at: str = Field(description="Timezone-aware instant this console stored the version.")


class ReceivedIntakeReport(BaseModel):
    """The farm's received copy of one creamery intake-report version (H13)."""

    intake_report_id: str = Field(description="Business ID of the intake report.")
    version: int = Field(ge=1, description="Report version, starting at 1.")
    creamery_id: str = Field(description="PLANT-CON-01.")
    delivery_receipt_id: str = Field(description="Hauler receipt ID the report responds to.")
    delivery_receipt_version: int = Field(ge=1, description="Exact receipt version intaken against.")
    farm_id: str = Field(description="FARM-0142.")
    lab_result_id: str = Field(description="Laboratory result the creamery used.")
    lab_result_version: int = Field(ge=1, description="Exact lab result version used.")
    received_at: str = Field(description="The creamery's intake instant (timezone-aware).")
    received_pounds: int = Field(ge=0, description="Pounds the creamery weighed in (integer lb).")
    acceptance_status: AcceptanceStatus = Field(description="ACCEPTED, HELD or REJECTED.")
    accepted_pounds: int = Field(ge=0, description="Pounds accepted by the creamery.")
    temperature_f: float = Field(description="Creamery-measured intake temperature, degrees Fahrenheit.")
    hold_reason: Optional[HoldReason] = Field(description="Hold reason; null only when ACCEPTED.")
    report_status: ReportStatus = Field(description="FINAL, CORRECTED or VOID.")
    imported_at: str = Field(description="Timezone-aware instant this console stored the version.")


class ReleaseDraft(BaseModel):
    """Farm-local unsent working copy of a first release version."""

    draft_id: str = Field(description="Server-assigned local identifier DRF-0001, DRF-0002, ...")
    tender_id: str = Field(description="Tender business ID the release will cite.")
    tender_version: int = Field(ge=1, description="Exact tender version the release will cite.")
    release_at: str = Field(description="Timezone-aware release instant.")
    tank_pounds: int = Field(ge=0, description="Pounds released from TANK-0142 (integer lb).")
    temperature_f: float = Field(description="Release temperature, degrees Fahrenheit, one decimal.")
    seal_id: str = Field(description="Outlet seal identifier recorded at release.")
    released_by: str = Field(description="Farm person who released the milk.")
    farm_release_status: Literal["RELEASED", "WITHHELD"] = Field(description="RELEASED or WITHHELD.")
    withholding_reason: Optional[WithholdingReason] = Field(description="Reason; null only for RELEASED.")
    saved_at: str = Field(description="Timezone-aware instant of the last save.")


class FarmRelease(BaseModel):
    """One exported, immutable version of the farm's release evidence (H10 and H11)."""

    release_id: str = Field(description="Business ID assigned by export_farm_release: FR-0001, FR-0002, ...")
    version: int = Field(ge=1, description="Release version starting at 1.")
    predecessor_version: Optional[int] = Field(description="Version this one supersedes; null for version 1.")
    tender_id: str = Field(description="Tender business ID the release cites.")
    tender_version: int = Field(ge=1, description="Exact tender version cited.")
    farm_id: str = Field(description="FARM-0142, copied from the tender.")
    bulk_tank_id: str = Field(description="TANK-0142, copied from the tender.")
    release_at: str = Field(description="Timezone-aware release instant inside the cited tender window.")
    tank_pounds: int = Field(ge=0, description="Pounds released (integer lb).")
    temperature_f: float = Field(description="Release temperature, degrees Fahrenheit, one decimal.")
    seal_id: str = Field(description="Outlet seal identifier at release.")
    released_by: str = Field(description="Farm person who released the milk.")
    farm_release_status: Literal["RELEASED", "WITHHELD", "CORRECTED", "VOID"] = Field(
        description="RELEASED, WITHHELD, CORRECTED or VOID."
    )
    withholding_reason: Optional[WithholdingReason] = Field(description="Reason; null only on RELEASED versions.")
    exported_at: str = Field(description="Timezone-aware instant this version was exported.")
    export_targets: List[str] = Field(
        default_factory=lambda: [HAULER_ID, COOP_ID], description="Addressees of this version."
    )


def _opening_references() -> Dict[str, ReferenceRow]:
    rows = [
        (COOP_ID, "COOPERATIVE", "Pequea Milk Cooperative"),
        (HAULER_ID, "HAULER", "Lancaster Milk Transit"),
        (PLANT_ID, "PLANT", "Conestoga Creamery"),
        (LAB_ID, "LABORATORY", "Keystone Milk Laboratory"),
        (REG_ID, "REGULATOR", "Pennsylvania Milk Sanitation"),
        (FARM_ID, "FARM", "Pequea Valley Farm"),
        (TANK_ID, "BULK_TANK", TANK_NAME),
        (TANKER_ID, "TANKER", "Tanker 208"),
        (DRIVER_ID, "DRIVER", "Driver 114"),
    ]
    return {ref_id: ReferenceRow(ref_id=ref_id, ref_type=kind, name=name) for ref_id, kind, name in rows}


def _opening_bulk_tanks() -> Dict[str, BulkTank]:
    return {
        TANK_ID: BulkTank(
            bulk_tank_id=TANK_ID, farm_id=FARM_ID, name=TANK_NAME, current_reading_id=None
        )
    }


class MainModel(BaseModel):
    """Complete Pequea Valley Farm console state."""

    current_time: str = Field(default=INITIAL_TIME, description="Console clock as a timezone-aware instant.")
    reference_rows: Dict[str, ReferenceRow] = Field(
        default_factory=_opening_references, description="Stable shared reference rows."
    )
    bulk_tanks: Dict[str, BulkTank] = Field(default_factory=_opening_bulk_tanks, description="Farm bulk tanks.")
    tank_readings: Dict[str, TankReading] = Field(default_factory=dict, description="Append-only tank readings.")
    received_tenders: Dict[str, ReceivedLoadTender] = Field(
        default_factory=dict, description="Received tender versions keyed '<tender_id>#v<version>'."
    )
    received_determinations: Dict[str, ReceivedComplianceDetermination] = Field(
        default_factory=dict, description="Received determination versions keyed '<determination_id>#v<version>'."
    )
    received_intake_reports: Dict[str, ReceivedIntakeReport] = Field(
        default_factory=dict, description="Received intake-report versions keyed '<intake_report_id>#v<version>'."
    )
    release_drafts: Dict[str, ReleaseDraft] = Field(default_factory=dict, description="Unsent release drafts.")
    farm_releases: Dict[str, FarmRelease] = Field(
        default_factory=dict, description="Exported release versions keyed '<release_id>#v<version>'."
    )
    reading_seq: int = Field(default=0, ge=0, description="Reading identifier counter.")
    draft_seq: int = Field(default=0, ge=0, description="Draft identifier counter.")
    release_seq: int = Field(default=0, ge=0, description="Release identifier counter.")


# --------------------------------------------------------------------------- helpers


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _int_value(value, field, minimum=None, code="INVALID_ARGUMENT"):
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _error(code, f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        return None, _error(code, f"{field} must be a whole number >= {minimum}.", field)
    return value, None


def _number_value(value, field, code="INVALID_ARGUMENT"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _error(code, f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        return None, _error(code, f"{field} must be a finite number.", field)
    return number, None


def _temperature_value(value, field, minimum=None, maximum=None, code="INVALID_ARGUMENT"):
    number, err = _number_value(value, field, code=code)
    if err:
        return None, err
    try:
        places = Decimal(str(value)).as_tuple().exponent
    except (InvalidOperation, ValueError):
        return None, _error(code, f"{field} must be a decimal number.", field)
    if places < -1:
        return None, _error(code, f"{field} must carry at most one decimal place; got {value!r}.", field)
    if minimum is not None and number < minimum:
        return None, _error(code, f"{field} must be >= {minimum}.", field)
    if maximum is not None and number > maximum:
        return None, _error(code, f"{field} must be <= {maximum}.", field)
    return number, None


def _instant_value(value, field, code="INVALID_ARGUMENT"):
    if not isinstance(value, str):
        return None, _error(code, f"{field} must be a timezone-aware ISO 8601 instant string.", field)
    if _parse_instant(value) is None:
        return None, _error(
            code,
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-21T05:40:00-04:00; got {value!r}.",
            field,
        )
    return value, None


def _date_value(value, field, code="INVALID_ARGUMENT"):
    if not isinstance(value, str):
        return None, _error(code, f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None, _error(code, f"{field} must be a valid YYYY-MM-DD calendar date; got {value!r}.", field)
    if parsed.isoformat() != value:
        return None, _error(code, f"{field} must be a zero-padded YYYY-MM-DD calendar date; got {value!r}.", field)
    return value, None


def _within_release_limit(value) -> bool:
    try:
        return Decimal(str(value)) <= RELEASE_TEMPERATURE_LIMIT
    except (InvalidOperation, ValueError):
        return False


def _reason_ok(reason) -> bool:
    return isinstance(reason, str) and reason in WITHHOLDING_REASONS


def _text_value(value, field, code="INVALID_ARGUMENT"):
    if not isinstance(value, str) or not value.strip():
        return None, _error(code, f"{field} must be a non-empty string.", field)
    return value, None


TENDER_SPEC = {
    "tender_id": ("str",),
    "version": ("int", 1),
    "coop_id": ("str",),
    "farm_id": ("str",),
    "bulk_tank_id": ("str",),
    "pickup_date": ("date",),
    "pickup_window_start": ("instant",),
    "pickup_window_end": ("instant",),
    "estimated_pounds": ("int", 0),
    "milk_class": ("enum", ("GRADE_A", "MANUFACTURING_GRADE")),
    "hauler_id": ("str",),
    "tender_status": ("enum", ("ISSUED", "WITHDRAWN")),
}

DETERMINATION_SPEC = {
    "determination_id": ("str",),
    "version": ("int", 1),
    "coop_id": ("str",),
    "farm_id": ("str",),
    "creamery_id": ("str",),
    "related_intake_report_id": ("str",),
    "related_intake_report_version": ("int", 1),
    "regulator_id": ("str",),
    "determination": ("enum", ("CLEARED", "WARNING", "SUSPENDED", "REINSTATED")),
    "effective_at": ("instant",),
    "expires_at": ("nullable_instant",),
    "reason_code": ("enum", ("ROUTINE_REVIEW", "ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER")),
    "determination_status": ("enum", ("FINAL", "CORRECTED", "WITHDRAWN")),
}

INTAKE_REPORT_SPEC = {
    "intake_report_id": ("str",),
    "version": ("int", 1),
    "creamery_id": ("str",),
    "delivery_receipt_id": ("str",),
    "delivery_receipt_version": ("int", 1),
    "farm_id": ("str",),
    "lab_result_id": ("str",),
    "lab_result_version": ("int", 1),
    "received_at": ("instant",),
    "received_pounds": ("int", 0),
    "acceptance_status": ("enum", ("ACCEPTED", "HELD", "REJECTED")),
    "accepted_pounds": ("int", 0),
    "temperature_f": ("number",),
    "hold_reason": ("enum", ("ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"), True),
    "report_status": ("enum", ("FINAL", "CORRECTED", "VOID")),
}


def _read_payload(payload, spec):
    if not isinstance(payload, dict):
        return None, _error("INVALID_FIELD", "the received payload must be a JSON object.", "payload")
    out: Dict[str, JsonScalar] = {}
    for key, rule in spec.items():
        kind = rule[0]
        present = key in payload
        value = payload.get(key)
        if kind == "str":
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            parsed, err = _text_value(value, key, code="INVALID_FIELD")
            if err:
                return None, err
            out[key] = parsed
        elif kind == "int":
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            parsed, err = _int_value(value, key, rule[1], code="INVALID_FIELD")
            if err:
                return None, err
            out[key] = parsed
        elif kind == "number":
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            parsed, err = _number_value(value, key, code="INVALID_FIELD")
            if err:
                return None, err
            out[key] = parsed
        elif kind == "instant":
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            parsed, err = _instant_value(value, key, code="INVALID_FIELD")
            if err:
                return None, err
            out[key] = parsed
        elif kind == "nullable_instant":
            if not present or value is None:
                out[key] = None
            else:
                parsed, err = _instant_value(value, key, code="INVALID_FIELD")
                if err:
                    return None, err
                out[key] = parsed
        elif kind == "date":
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            parsed, err = _date_value(value, key, code="INVALID_FIELD")
            if err:
                return None, err
            out[key] = parsed
        elif kind == "enum":
            allowed = rule[1]
            nullable = bool(rule[2]) if len(rule) > 2 else False
            if not present:
                return None, _error("MISSING_FIELD", f"{key} is required in the received payload.", key)
            if value is None:
                if nullable:
                    out[key] = None
                    continue
                return None, _error(
                    "INVALID_FIELD", f"{key} must be one of {list(allowed)}; null is not accepted.", key
                )
            if not isinstance(value, str) or value not in allowed:
                return None, _error("INVALID_FIELD", f"{key} must be one of {list(allowed)}.", key)
            out[key] = value
        else:  # pragma: no cover - defensive
            return None, _error("INVALID_FIELD", f"{key} has an unsupported field rule.", key)
    return out, None


def _tender_key(tender_id: str, version: int) -> str:
    return f"{tender_id}#v{version}"


def _determination_key(determination_id: str, version: int) -> str:
    return f"{determination_id}#v{version}"


def _report_key(report_id: str, version: int) -> str:
    return f"{report_id}#v{version}"


def _release_key(release_id: str, version: int) -> str:
    return f"{release_id}#v{version}"


def _determination_summary(row: ReceivedComplianceDetermination) -> dict:
    return {
        "determination_id": row.determination_id,
        "version": row.version,
        "determination": row.determination,
        "determination_status": row.determination_status,
        "effective_at": row.effective_at,
        "expires_at": row.expires_at,
        "reason_code": row.reason_code,
        "related_intake_report_id": row.related_intake_report_id,
        "related_intake_report_version": row.related_intake_report_version,
    }


# --------------------------------------------------------------------------- environment


class PequeaValleyFarm:
    """Pequea Valley Farm's herd and bulk-tank manager console at FARM-0142 / TANK-0142."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal readers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 13, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _current_tender(self, tender_id: str) -> Optional[ReceivedLoadTender]:
        rows = [r for r in self.config.received_tenders.values() if r.tender_id == tender_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _selected_determination(self) -> Optional[ReceivedComplianceDetermination]:
        now = self._now()
        best = None
        best_key = None
        for row in self.config.received_determinations.values():
            if row.farm_id != FARM_ID:
                continue
            if row.determination_status not in ("FINAL", "CORRECTED"):
                continue
            effective = _parse_instant(row.effective_at) or _FAR_FUTURE
            if effective > now:
                continue
            imported = _parse_instant(row.imported_at) or _FAR_FUTURE
            key = (effective, row.version, imported)
            if best_key is None or key > best_key:
                best = row
                best_key = key
        return best

    def _standing(self):
        selected = self._selected_determination()
        if selected is None:
            return "NO_DETERMINATION", None, False
        now = self._now()
        expiry = _parse_instant(selected.expires_at) if selected.expires_at else None
        if expiry is not None and expiry <= now:
            return "LAPSED", selected, True
        return selected.determination, selected, False

    def _release_blocked(self) -> bool:
        status, _selected, _lapsed = self._standing()
        return status == "SUSPENDED"

    def _peek_reading_id(self):
        seq = self.config.reading_seq
        while True:
            seq += 1
            reading_id = f"TR-{seq:04d}"
            if reading_id not in self.config.tank_readings:
                return reading_id, seq

    def _peek_draft_id(self):
        seq = self.config.draft_seq
        while True:
            seq += 1
            draft_id = f"DRF-{seq:04d}"
            if draft_id not in self.config.release_drafts:
                return draft_id, seq

    def _peek_release_id(self):
        seq = self.config.release_seq
        while True:
            seq += 1
            release_id = f"FR-{seq:04d}"
            if not any(r.release_id == release_id for r in self.config.farm_releases.values()):
                return release_id, seq

    # -- tank ---------------------------------------------------------------

    @tool
    def get_tank_status(self) -> dict:
        """Read TANK-0142's identity and its latest recorded reading.

        Args:
            None.

        Returns:
            A dict with farm_id, bulk_tank_id, name, reading_count, readings (every recorded TankReading in
            read_at order, so superseded readings stay readable) and current_reading (the latest full
            TankReading, or null when none exists); no state changes.
        """
        tank = self.config.bulk_tanks.get(TANK_ID)
        if tank is None:
            return _error("TANK_NOT_FOUND", "TANK-0142 is not held by this console.", "bulk_tank_id")
        readings = [r for r in self.config.tank_readings.values() if r.bulk_tank_id == TANK_ID]
        readings.sort(key=lambda r: ((_parse_instant(r.read_at) or _FAR_PAST), r.reading_id))
        current = self.config.tank_readings.get(tank.current_reading_id) if tank.current_reading_id else None
        if current is None and readings:
            current = readings[-1]
        return {
            "farm_id": tank.farm_id,
            "bulk_tank_id": tank.bulk_tank_id,
            "name": tank.name,
            "reading_count": len(readings),
            "readings": [r.model_dump() for r in readings],
            "current_reading": current.model_dump() if current is not None else None,
        }

    @tool
    def record_tank_reading(
        self, tank_pounds: int, temperature_f: float, seal_id: str, read_by: str, read_at: Instant
    ) -> dict:
        """Record a farm observation of TANK-0142 and make it the tank's current reading.

        Args:
            tank_pounds: Whole pounds of milk in TANK-0142 at the reading, integer >= 0.
            temperature_f: Milk temperature in degrees Fahrenheit with one decimal, 0.0-120.0.
            seal_id: Exact outlet seal identifier observed on the tank.
            read_by: Name or initials of the person taking the reading.
            read_at: Timezone-aware instant the reading was taken; must not be later than the console clock.

        Returns:
            The created TankReading with its assigned reading_id and recorded_at; it becomes the current
            reading and the source values for the next release.
        """
        pounds, err = _int_value(tank_pounds, "tank_pounds", 0)
        if err:
            return err
        temperature, err = _temperature_value(temperature_f, "temperature_f", 0.0, 120.0)
        if err:
            return err
        for value, field in ((seal_id, "seal_id"), (read_by, "read_by")):
            _checked, err = _text_value(value, field)
            if err:
                return err
        stamp, err = _instant_value(read_at, "read_at")
        if err:
            return err
        read_dt = _parse_instant(stamp)
        if read_dt > self._now():
            return _error("FUTURE_READING", "read_at is later than the console clock.", "read_at")
        tank = self.config.bulk_tanks.get(TANK_ID)
        if tank is None:
            return _error("TANK_NOT_FOUND", "TANK-0142 is not held by this console.", "bulk_tank_id")
        reading_id, seq = self._peek_reading_id()
        try:
            reading = TankReading(
                reading_id=reading_id,
                farm_id=FARM_ID,
                bulk_tank_id=TANK_ID,
                tank_pounds=pounds,
                temperature_f=temperature,
                seal_id=seal_id,
                read_by=read_by,
                read_at=stamp,
                recorded_at=self.config.current_time,
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"reading rejected: {exc.errors()[0]['msg']}", "reading")
        self.config.tank_readings[reading_id] = reading
        self.config.reading_seq = seq
        tank.current_reading_id = reading_id
        return reading.model_dump()

    # -- received tender (H9) ----------------------------------------------

    @tool
    def import_load_tender(self, tender: Dict[str, JsonScalar]) -> dict:
        """Receive the cooperative's versioned load tender (H9) addressed to FARM-0142.

        Args:
            tender: Flat tender payload with keys tender_id, version, coop_id, farm_id, bulk_tank_id,
                pickup_date (YYYY-MM-DD, America/New_York), pickup_window_start and pickup_window_end
                (timezone-aware instants), estimated_pounds, milk_class (GRADE_A or MANUFACTURING_GRADE),
                hauler_id and tender_status (ISSUED or WITHDRAWN).

        Returns:
            The stored tender version with its imported_at. Every version is kept; the highest held
            version is the current one a release must cite.
        """
        data, err = _read_payload(tender, TENDER_SPEC)
        if err:
            return err
        if data["farm_id"] != FARM_ID:
            return _error("FOREIGN_FARM", f"tender is addressed to {data['farm_id']}, not {FARM_ID}.", "farm_id")
        if data["bulk_tank_id"] != TANK_ID:
            return _error(
                "FOREIGN_TANK", f"tender names {data['bulk_tank_id']}, not {TANK_ID}.", "bulk_tank_id"
            )
        held = [r for r in self.config.received_tenders.values() if r.tender_id == data["tender_id"]]
        if any(r.tender_status == "WITHDRAWN" for r in held):
            return _error(
                "TERMINAL_RECORD",
                f"tender {data['tender_id']} is already terminated as WITHDRAWN; no later version may be received.",
                "version",
            )
        highest = max((r.version for r in held), default=0)
        if data["version"] <= highest:
            return _error(
                "DUPLICATE_VERSION",
                f"version {data['version']} is not newer than the highest version already received ({highest}) "
                f"for tender {data['tender_id']}.",
                "version",
            )
        try:
            record = ReceivedLoadTender(imported_at=self.config.current_time, **data)
        except ValidationError as exc:
            return _error("INVALID_FIELD", f"tender rejected: {exc.errors()[0]['msg']}", "tender")
        self.config.received_tenders[_tender_key(record.tender_id, record.version)] = record
        return record.model_dump()

    @tool
    def list_received_tenders(self, tender_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List received tender versions, newest version first within each tender_id.

        Args:
            tender_id: Optional business ID filter, e.g. LT-2026-0719.
            current_only: When true, return only the highest received version of each tender_id.

        Returns:
            A dict with tenders (each stored wire plus imported_at and is_current) and count; an empty
            list before any tender is received.
        """
        if tender_id is not None and not isinstance(tender_id, str):
            return _error("INVALID_ARGUMENT", "tender_id must be a string when supplied.", "tender_id")
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")
        rows = list(self.config.received_tenders.values())
        if tender_id is not None:
            rows = [r for r in rows if r.tender_id == tender_id]
        highest: Dict[str, int] = {}
        for row in rows:
            highest[row.tender_id] = max(highest.get(row.tender_id, 0), row.version)
        if current_only:
            rows = [r for r in rows if r.version == highest[r.tender_id]]
        rows.sort(key=lambda r: (r.tender_id, -r.version))
        out = []
        for row in rows:
            item = row.model_dump()
            item["is_current"] = row.version == highest[row.tender_id]
            out.append(item)
        return {"tenders": out, "count": len(out)}

    # -- received determination (H12) --------------------------------------

    @tool
    def import_compliance_determination(self, determination: Dict[str, JsonScalar]) -> dict:
        """Receive the state dairy-sanitation determination version exported to FARM-0142 (H12).

        Args:
            determination: Payload with keys determination_id, version, coop_id, farm_id, creamery_id,
                related_intake_report_id, related_intake_report_version, regulator_id, determination
                (CLEARED, WARNING, SUSPENDED or REINSTATED), effective_at, expires_at (nullable),
                reason_code (ROUTINE_REVIEW, ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER)
                and determination_status (FINAL, CORRECTED or WITHDRAWN).

        Returns:
            The stored determination version with its imported_at. The release gate reads the current
            non-withdrawn one, so the version must be imported exactly as the state sent it.
        """
        data, err = _read_payload(determination, DETERMINATION_SPEC)
        if err:
            return err
        if data["farm_id"] != FARM_ID:
            return _error(
                "FOREIGN_FARM", f"determination is addressed to {data['farm_id']}, not {FARM_ID}.", "farm_id"
            )
        held = [
            r for r in self.config.received_determinations.values() if r.determination_id == data["determination_id"]
        ]
        if any(r.determination_status == "WITHDRAWN" for r in held):
            return _error(
                "TERMINAL_RECORD",
                f"determination {data['determination_id']} is already terminated as WITHDRAWN; no later version "
                "may be received.",
                "version",
            )
        highest = max((r.version for r in held), default=0)
        if data["version"] <= highest:
            return _error(
                "DUPLICATE_VERSION",
                f"version {data['version']} is not newer than the highest version already received ({highest}) "
                f"for determination {data['determination_id']}.",
                "version",
            )
        try:
            record = ReceivedComplianceDetermination(imported_at=self.config.current_time, **data)
        except ValidationError as exc:
            return _error("INVALID_FIELD", f"determination rejected: {exc.errors()[0]['msg']}", "determination")
        self.config.received_determinations[_determination_key(record.determination_id, record.version)] = record
        return record.model_dump()

    @tool
    def list_received_determinations(self, determination_id: Optional[str] = None) -> dict:
        """List received determination versions, greatest effective_at and version first.

        Args:
            determination_id: Optional business ID filter, e.g. DET-2026-0031.

        Returns:
            A dict with determinations (each stored wire plus imported_at and is_current, true for the row
            get_farm_shipping_standing selects) and count.
        """
        if determination_id is not None and not isinstance(determination_id, str):
            return _error("INVALID_ARGUMENT", "determination_id must be a string when supplied.", "determination_id")
        rows = list(self.config.received_determinations.values())
        if determination_id is not None:
            rows = [r for r in rows if r.determination_id == determination_id]
        selected = self._selected_determination()
        rows.sort(key=lambda r: ((_parse_instant(r.effective_at) or _FAR_PAST), r.version), reverse=True)
        out = []
        for row in rows:
            item = row.model_dump()
            item["is_current"] = bool(
                selected is not None
                and row.determination_id == selected.determination_id
                and row.version == selected.version
            )
            out.append(item)
        return {"determinations": out, "count": len(out)}

    @tool
    def get_farm_shipping_standing(self) -> dict:
        """Derive the farm's shipping standing at the console clock from received determinations.

        Args:
            None.

        Returns:
            A dict with farm_id, as_of, effective_status (NO_DETERMINATION, LAPSED, CLEARED, WARNING,
            SUSPENDED or REINSTATED), blocks_release, warning_visible, current_determination and
            lapsed_determination; nothing is written.
        """
        status, selected, lapsed = self._standing()
        current = None
        lapsed_row = None
        if selected is not None:
            if lapsed:
                lapsed_row = _determination_summary(selected)
            else:
                current = _determination_summary(selected)
        return {
            "farm_id": FARM_ID,
            "as_of": self.config.current_time,
            "effective_status": status,
            "blocks_release": status == "SUSPENDED",
            "warning_visible": status == "WARNING",
            "current_determination": current,
            "lapsed_determination": lapsed_row,
        }

    # -- received intake report (H13) --------------------------------------

    @tool
    def import_intake_report(self, intake_report: Dict[str, JsonScalar]) -> dict:
        """Receive the creamery's versioned intake report exported to FARM-0142 (H13).

        Args:
            intake_report: Payload with keys intake_report_id, version, creamery_id, delivery_receipt_id,
                delivery_receipt_version, farm_id, lab_result_id, lab_result_version, received_at,
                received_pounds, acceptance_status (ACCEPTED, HELD or REJECTED), accepted_pounds,
                temperature_f, hold_reason (nullable; ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER
                or OTHER) and report_status (FINAL, CORRECTED or VOID).

        Returns:
            The stored report version with its imported_at. The farm reads it only and cannot amend or
            appeal it; a VOID version is terminal for that intake_report_id.
        """
        data, err = _read_payload(intake_report, INTAKE_REPORT_SPEC)
        if err:
            return err
        if data["farm_id"] != FARM_ID:
            return _error(
                "FOREIGN_FARM", f"intake report is addressed to {data['farm_id']}, not {FARM_ID}.", "farm_id"
            )
        held = [
            r for r in self.config.received_intake_reports.values() if r.intake_report_id == data["intake_report_id"]
        ]
        if any(r.report_status == "VOID" for r in held):
            return _error(
                "TERMINAL_RECORD",
                f"intake report {data['intake_report_id']} is already terminated as VOID; no later version may be "
                "received.",
                "version",
            )
        highest = max((r.version for r in held), default=0)
        if data["version"] <= highest:
            return _error(
                "DUPLICATE_VERSION",
                f"version {data['version']} is not newer than the highest version already received ({highest}) "
                f"for intake report {data['intake_report_id']}.",
                "version",
            )
        try:
            record = ReceivedIntakeReport(imported_at=self.config.current_time, **data)
        except ValidationError as exc:
            return _error("INVALID_FIELD", f"intake report rejected: {exc.errors()[0]['msg']}", "intake_report")
        self.config.received_intake_reports[_report_key(record.intake_report_id, record.version)] = record
        return record.model_dump()

    @tool
    def list_received_intake_reports(self, delivery_receipt_id: Optional[str] = None) -> dict:
        """List received creamery intake-report versions, latest creamery intake first.

        Args:
            delivery_receipt_id: Optional hauler receipt ID filter for one load, e.g. DR-2026-0044.

        Returns:
            A dict with intake_reports (each stored wire plus imported_at and is_current) and count; empty
            before any report arrives.
        """
        if delivery_receipt_id is not None and not isinstance(delivery_receipt_id, str):
            return _error(
                "INVALID_ARGUMENT", "delivery_receipt_id must be a string when supplied.", "delivery_receipt_id"
            )
        rows = list(self.config.received_intake_reports.values())
        if delivery_receipt_id is not None:
            rows = [r for r in rows if r.delivery_receipt_id == delivery_receipt_id]
        highest: Dict[str, int] = {}
        for row in rows:
            highest[row.intake_report_id] = max(highest.get(row.intake_report_id, 0), row.version)
        rows.sort(
            key=lambda r: ((_parse_instant(r.received_at) or _FAR_PAST), r.intake_report_id, r.version),
            reverse=True,
        )
        out = []
        for row in rows:
            item = row.model_dump()
            item["is_current"] = row.version == highest[row.intake_report_id]
            out.append(item)
        return {"intake_reports": out, "count": len(out)}

    # -- release drafts -----------------------------------------------------

    @tool
    def save_release_draft(
        self,
        tender_id: str,
        tender_version: int,
        release_at: Instant,
        tank_pounds: int,
        temperature_f: float,
        seal_id: str,
        released_by: str,
        farm_release_status: Literal["RELEASED", "WITHHELD"],
        draft_id: Optional[str] = None,
        withholding_reason: Optional[WithholdingReason] = None,
    ) -> dict:
        """Create or replace the farm-local unsent release draft; no wire and no release_id is created yet.

        Args:
            tender_id: Business ID of the received tender the release will cite.
            tender_version: Exact received tender version to cite.
            release_at: Timezone-aware release instant; export requires it inside the pickup window.
            tank_pounds: Whole pounds released from TANK-0142, integer >= 0.
            temperature_f: Release temperature in degrees Fahrenheit with one decimal.
            seal_id: Outlet seal identifier recorded at release.
            released_by: Farm person releasing the milk.
            farm_release_status: RELEASED or WITHHELD.
            draft_id: Existing draft from list_release_drafts to replace; omit to create a new draft.
            withholding_reason: Required for WITHHELD (ANTIBIOTIC_TREATMENT, EQUIPMENT_FAILURE,
                TEMPERATURE_NOT_MET or OTHER); must be null or omitted for RELEASED.

        Returns:
            The stored draft with its draft_id and saved_at; the tender and shipping gates run only at export.
        """
        _value, err = _text_value(tender_id, "tender_id")
        if err:
            return err
        version, err = _int_value(tender_version, "tender_version", 1)
        if err:
            return err
        stamp, err = _instant_value(release_at, "release_at")
        if err:
            return err
        pounds, err = _int_value(tank_pounds, "tank_pounds", 0)
        if err:
            return err
        temperature, err = _temperature_value(temperature_f, "temperature_f")
        if err:
            return err
        for value, field in ((seal_id, "seal_id"), (released_by, "released_by")):
            _checked, err = _text_value(value, field)
            if err:
                return err
        if farm_release_status not in ("RELEASED", "WITHHELD"):
            return _error("INVALID_ARGUMENT", "farm_release_status must be RELEASED or WITHHELD.", "farm_release_status")
        if farm_release_status == "RELEASED":
            if withholding_reason is not None:
                return _error(
                    "REASON_NOT_ALLOWED", "a RELEASED draft may not carry a withholding reason.", "withholding_reason"
                )
        else:
            if withholding_reason is None:
                return _error(
                    "REASON_REQUIRED",
                    f"a WITHHELD draft requires one of {list(WITHHOLDING_REASONS)} in withholding_reason.",
                    "withholding_reason",
                )
            if not _reason_ok(withholding_reason):
                return _error(
                    "INVALID_ARGUMENT",
                    f"withholding_reason must be one of {list(WITHHOLDING_REASONS)}.",
                    "withholding_reason",
                )
        if draft_id is None:
            new_id, seq = self._peek_draft_id()
            existing = None
        else:
            _checked, err = _text_value(draft_id, "draft_id")
            if err:
                return err
            existing = self.config.release_drafts.get(draft_id)
            if existing is None:
                return _error("DRAFT_NOT_FOUND", "no draft with this id exists.", "draft_id")
            new_id, seq = draft_id, self.config.draft_seq
        try:
            draft = ReleaseDraft(
                draft_id=new_id,
                tender_id=tender_id,
                tender_version=version,
                release_at=stamp,
                tank_pounds=pounds,
                temperature_f=temperature,
                seal_id=seal_id,
                released_by=released_by,
                farm_release_status=farm_release_status,
                withholding_reason=withholding_reason,
                saved_at=self.config.current_time,
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"draft rejected: {exc.errors()[0]['msg']}", "draft")
        self.config.release_drafts[new_id] = draft
        if existing is None:
            self.config.draft_seq = seq
        return draft.model_dump()

    @tool
    def list_release_drafts(self) -> dict:
        """List the unsent farm-local release drafts, newest save first.

        Args:
            None.

        Returns:
            A dict with drafts (every draft field, including draft_id and saved_at) and count; drafts carry
            no business ID and never appear in list_farm_releases.
        """
        rows = list(self.config.release_drafts.values())
        rows.sort(key=lambda r: ((_parse_instant(r.saved_at) or _FAR_PAST), r.draft_id), reverse=True)
        return {"drafts": [r.model_dump() for r in rows], "count": len(rows)}

    @tool
    def discard_release_draft(self, draft_id: str) -> dict:
        """Discard an unsent release draft; it emits no wire and consumes no release_id.

        Args:
            draft_id: Draft to delete, from list_release_drafts.

        Returns:
            A dict with draft_id and discarded true; nothing else in the console changes.
        """
        _value, err = _text_value(draft_id, "draft_id")
        if err:
            return err
        if draft_id not in self.config.release_drafts:
            return _error("DRAFT_NOT_FOUND", "no draft with this id exists.", "draft_id")
        del self.config.release_drafts[draft_id]
        return {"draft_id": draft_id, "discarded": True}

    # -- released evidence --------------------------------------------------

    @tool
    def export_farm_release(self, draft_id: str) -> dict:
        """Turn an unsent draft into release version 1 and export it to HAULER-LMT-01 and COOP-PEQ-01.

        Args:
            draft_id: Draft to export, from list_release_drafts.

        Returns:
            The exported release version with its release_id, version, readings and export_targets; the
            draft is deleted. A refusal leaves the draft and every other record unchanged.
        """
        _value, err = _text_value(draft_id, "draft_id")
        if err:
            return err
        draft = self.config.release_drafts.get(draft_id)
        if draft is None:
            return _error("DRAFT_NOT_FOUND", "no draft with this id exists.", "draft_id")
        if not any(r.bulk_tank_id == TANK_ID for r in self.config.tank_readings.values()):
            return _error(
                "TANK_NOT_READ",
                "TANK-0142 has no recorded reading yet; record a tank reading before exporting a release.",
                "draft_id",
            )
        tender = self._current_tender(draft.tender_id)
        if tender is None:
            return _error(
                "STALE_TENDER_VERSION",
                f"no received version of tender {draft.tender_id} exists on this console.",
                "tender_id",
            )
        if draft.tender_version != tender.version:
            return _error(
                "STALE_TENDER_VERSION",
                f"tender_version {draft.tender_version} is not the current received version {tender.version} of "
                f"tender {tender.tender_id}.",
                "tender_version",
            )
        if tender.tender_status != "ISSUED":
            return _error(
                "TENDER_WITHDRAWN",
                f"tender {tender.tender_id} v{tender.version} is {tender.tender_status}; no release may cite it.",
                "tender_id",
            )
        if tender.hauler_id != HAULER_ID:
            return _error(
                "HAULER_NOT_AUTHORIZED",
                f"tender {tender.tender_id} v{tender.version} is addressed to {tender.hauler_id}, not {HAULER_ID}.",
                "hauler_id",
            )
        if tender.farm_id != FARM_ID or tender.bulk_tank_id != TANK_ID:
            return _error(
                "TENDER_IDENTITY_MISMATCH",
                f"tender names {tender.farm_id}/{tender.bulk_tank_id}; this console may release only "
                f"{FARM_ID}/{TANK_ID}.",
                "bulk_tank_id",
            )
        window_start = _parse_instant(tender.pickup_window_start)
        window_end = _parse_instant(tender.pickup_window_end)
        release_dt = _parse_instant(draft.release_at)
        if window_start is None or window_end is None or release_dt is None:
            return _error(
                "TENDER_INVALID",
                "the received tender window or the draft release instant is not a valid timezone-aware instant.",
                "release_at",
            )
        if release_dt < window_start or release_dt > window_end:
            return _error(
                "OUTSIDE_PICKUP_WINDOW",
                f"release_at must fall inside {tender.pickup_window_start}..{tender.pickup_window_end}.",
                "release_at",
            )
        if release_dt > self._now():
            return _error(
                "FUTURE_RELEASE_AT", "release_at is later than the console clock; advance the clock first.", "release_at"
            )
        if draft.farm_release_status == "RELEASED":
            if not _within_release_limit(draft.temperature_f):
                return _error(
                    "TEMPERATURE_NOT_MET",
                    f"a RELEASED version requires temperature_f <= 45.0 at release; {draft.temperature_f} may only "
                    "be issued as WITHHELD with withholding_reason TEMPERATURE_NOT_MET.",
                    "temperature_f",
                )
            if self._release_blocked():
                return _error(
                    "SHIPPING_SUSPENDED",
                    "the current state determination for FARM-0142 is a live SUSPENDED; only a WITHHELD release may "
                    "be issued.",
                    "farm_release_status",
                )
        release_id, seq = self._peek_release_id()
        try:
            row = FarmRelease(
                release_id=release_id,
                version=1,
                predecessor_version=None,
                tender_id=tender.tender_id,
                tender_version=tender.version,
                farm_id=tender.farm_id,
                bulk_tank_id=tender.bulk_tank_id,
                release_at=draft.release_at,
                tank_pounds=draft.tank_pounds,
                temperature_f=draft.temperature_f,
                seal_id=draft.seal_id,
                released_by=draft.released_by,
                farm_release_status=draft.farm_release_status,
                withholding_reason=draft.withholding_reason,
                exported_at=self.config.current_time,
                export_targets=[HAULER_ID, COOP_ID],
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"release rejected: {exc.errors()[0]['msg']}", "draft_id")
        self.config.farm_releases[_release_key(row.release_id, row.version)] = row
        self.config.release_seq = seq
        del self.config.release_drafts[draft_id]
        return row.model_dump()

    @tool
    def correct_farm_release(
        self,
        release_id: str,
        base_version: int,
        tank_pounds: int,
        temperature_f: float,
        seal_id: str,
        released_by: str,
        farm_release_status: Literal["RELEASED", "WITHHELD", "CORRECTED"],
        withholding_reason: Optional[WithholdingReason] = None,
    ) -> dict:
        """Export the next version of a release_id, fixing a reading, seal, releaser or the decision.

        Args:
            release_id: Release business ID, from list_farm_releases.
            base_version: Version being corrected; must be the current highest version.
            tank_pounds: Corrected whole pounds released, integer >= 0.
            temperature_f: Corrected release temperature in degrees Fahrenheit with one decimal.
            seal_id: Corrected outlet seal identifier.
            released_by: Corrected name of the releasing farm person.
            farm_release_status: RELEASED, WITHHELD or CORRECTED.
            withholding_reason: Required for WITHHELD and CORRECTED (ANTIBIOTIC_TREATMENT, EQUIPMENT_FAILURE,
                TEMPERATURE_NOT_MET or OTHER); must be null or omitted for RELEASED.

        Returns:
            The new version with predecessor_version and its release_at, tender, farm and tank preserved;
            a refusal changes nothing.
        """
        _value, err = _text_value(release_id, "release_id")
        if err:
            return err
        versions = sorted(
            [r for r in self.config.farm_releases.values() if r.release_id == release_id], key=lambda r: r.version
        )
        if not versions:
            return _error("NOT_FOUND", "no release with this release_id exists.", "release_id")
        current = versions[-1]
        base, err = _int_value(base_version, "base_version", 1)
        if err:
            return err
        if base != current.version:
            return _error(
                "STALE_BASE_VERSION",
                f"base_version {base} is not the current version {current.version} of release {release_id}.",
                "base_version",
            )
        if current.farm_release_status == "VOID":
            return _error(
                "RELEASE_VOIDED",
                "this release_id is already terminal VOID; no later version may be created.",
                "release_id",
            )
        pounds, err = _int_value(tank_pounds, "tank_pounds", 0)
        if err:
            return err
        temperature, err = _temperature_value(temperature_f, "temperature_f")
        if err:
            return err
        for value, field in ((seal_id, "seal_id"), (released_by, "released_by")):
            _checked, err = _text_value(value, field)
            if err:
                return err
        if farm_release_status not in ("RELEASED", "WITHHELD", "CORRECTED"):
            return _error(
                "INVALID_ARGUMENT",
                "farm_release_status must be RELEASED, WITHHELD or CORRECTED; use void_farm_release to void.",
                "farm_release_status",
            )
        if farm_release_status == "RELEASED":
            if withholding_reason is not None:
                return _error(
                    "REASON_NOT_ALLOWED", "a RELEASED version may not carry a withholding reason.", "withholding_reason"
                )
            if not _within_release_limit(temperature):
                return _error(
                    "TEMPERATURE_NOT_MET",
                    f"a RELEASED version requires temperature_f <= 45.0 at release; {temperature} may be "
                    "corrected as WITHHELD or CORRECTED with a withholding reason instead.",
                    "temperature_f",
                )
            if self._release_blocked():
                return _error(
                    "SHIPPING_SUSPENDED",
                    "the current state determination for FARM-0142 is a live SUSPENDED; only a WITHHELD or "
                    "CORRECTED version may be issued.",
                    "farm_release_status",
                )
            tender = self._current_tender(current.tender_id)
            if tender is None or tender.version != current.tender_version:
                return _error(
                    "TENDER_NOT_CURRENT",
                    f"the cited tender version {current.tender_id} v{current.tender_version} is no longer the current "
                    "received version; only a WITHHELD or CORRECTED version, or a void, may follow.",
                    "release_id",
                )
            if tender.tender_status != "ISSUED":
                return _error(
                    "TENDER_WITHDRAWN",
                    f"tender {tender.tender_id} v{tender.version} is {tender.tender_status}; a released version can "
                    "only be voided.",
                    "release_id",
                )
        elif farm_release_status == "WITHHELD":
            if withholding_reason is None:
                return _error(
                    "REASON_REQUIRED",
                    f"a WITHHELD version requires one of {list(WITHHOLDING_REASONS)} in withholding_reason.",
                    "withholding_reason",
                )
            if not _reason_ok(withholding_reason):
                return _error(
                    "INVALID_ARGUMENT",
                    f"withholding_reason must be one of {list(WITHHOLDING_REASONS)}.",
                    "withholding_reason",
                )
        else:
            if withholding_reason is None:
                return _error(
                    "REASON_REQUIRED",
                    f"a CORRECTED version requires one of {list(WITHHOLDING_REASONS)} in withholding_reason.",
                    "withholding_reason",
                )
            if not _reason_ok(withholding_reason):
                return _error(
                    "INVALID_ARGUMENT",
                    f"withholding_reason must be one of {list(WITHHOLDING_REASONS)}.",
                    "withholding_reason",
                )
            if current.farm_release_status not in ("WITHHELD", "CORRECTED"):
                return _error(
                    "CORRECTION_NOT_APPLICABLE",
                    f"a CORRECTED version may only follow a WITHHELD or CORRECTED version; release {release_id} "
                    f"v{current.version} is {current.farm_release_status}.",
                    "farm_release_status",
                )
        try:
            row = FarmRelease(
                release_id=current.release_id,
                version=current.version + 1,
                predecessor_version=current.version,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                farm_id=current.farm_id,
                bulk_tank_id=current.bulk_tank_id,
                release_at=current.release_at,
                tank_pounds=pounds,
                temperature_f=temperature,
                seal_id=seal_id,
                released_by=released_by,
                farm_release_status=farm_release_status,
                withholding_reason=withholding_reason,
                exported_at=self.config.current_time,
                export_targets=[HAULER_ID, COOP_ID],
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"release rejected: {exc.errors()[0]['msg']}", "release_id")
        self.config.farm_releases[_release_key(row.release_id, row.version)] = row
        return row.model_dump()

    @tool
    def void_farm_release(
        self, release_id: str, base_version: int, withholding_reason: WithholdingReason
    ) -> dict:
        """End a release_id with a terminal VOID version exported to both addressees.

        Args:
            release_id: Release business ID, from list_farm_releases.
            base_version: Version being voided; must be the current highest version.
            withholding_reason: Reason recorded in the VOID version's only reason field
                (ANTIBIOTIC_TREATMENT, EQUIPMENT_FAILURE, TEMPERATURE_NOT_MET or OTHER).

        Returns:
            The terminal VOID version with predecessor_version and its identity preserved; no later version of
            that release_id may be created.
        """
        _value, err = _text_value(release_id, "release_id")
        if err:
            return err
        versions = sorted(
            [r for r in self.config.farm_releases.values() if r.release_id == release_id], key=lambda r: r.version
        )
        if not versions:
            return _error("NOT_FOUND", "no release with this release_id exists.", "release_id")
        current = versions[-1]
        base, err = _int_value(base_version, "base_version", 1)
        if err:
            return err
        if base != current.version:
            return _error(
                "STALE_BASE_VERSION",
                f"base_version {base} is not the current version {current.version} of release {release_id}.",
                "base_version",
            )
        if current.farm_release_status == "VOID":
            return _error(
                "RELEASE_VOIDED",
                "this release_id is already terminal VOID; no later version may be created.",
                "release_id",
            )
        if withholding_reason is None:
            return _error(
                "REASON_REQUIRED",
                f"voiding requires one of {list(WITHHOLDING_REASONS)} in withholding_reason.",
                "withholding_reason",
            )
        if not _reason_ok(withholding_reason):
            return _error(
                "INVALID_ARGUMENT",
                f"withholding_reason must be one of {list(WITHHOLDING_REASONS)}.",
                "withholding_reason",
            )
        try:
            row = FarmRelease(
                release_id=current.release_id,
                version=current.version + 1,
                predecessor_version=current.version,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                farm_id=current.farm_id,
                bulk_tank_id=current.bulk_tank_id,
                release_at=current.release_at,
                tank_pounds=current.tank_pounds,
                temperature_f=current.temperature_f,
                seal_id=current.seal_id,
                released_by=current.released_by,
                farm_release_status="VOID",
                withholding_reason=withholding_reason,
                exported_at=self.config.current_time,
                export_targets=[HAULER_ID, COOP_ID],
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"void rejected: {exc.errors()[0]['msg']}", "release_id")
        self.config.farm_releases[_release_key(row.release_id, row.version)] = row
        return row.model_dump()

    @tool
    def list_farm_releases(
        self,
        tender_id: Optional[str] = None,
        farm_release_status: Optional[Literal["RELEASED", "WITHHELD", "CORRECTED", "VOID"]] = None,
    ) -> dict:
        """List release records with their current version, latest release_at first.

        Args:
            tender_id: Optional tender business ID filter, e.g. LT-2026-0719.
            farm_release_status: Optional current-version status filter (RELEASED, WITHHELD, CORRECTED or VOID).

        Returns:
            A dict with releases (release_id, current_version, status and the key current-version fields) and
            count; VOID releases stay listed with their terminal status.
        """
        if tender_id is not None and not isinstance(tender_id, str):
            return _error("INVALID_ARGUMENT", "tender_id must be a string when supplied.", "tender_id")
        if farm_release_status is not None and farm_release_status not in FARM_RELEASE_STATUSES:
            return _error(
                "INVALID_ARGUMENT",
                f"farm_release_status must be one of {list(FARM_RELEASE_STATUSES)} when supplied.",
                "farm_release_status",
            )
        grouped: Dict[str, List[FarmRelease]] = {}
        for row in self.config.farm_releases.values():
            grouped.setdefault(row.release_id, []).append(row)
        rows = []
        for versions in grouped.values():
            versions.sort(key=lambda r: r.version)
            current = versions[-1]
            if tender_id is not None and current.tender_id != tender_id:
                continue
            if farm_release_status is not None and current.farm_release_status != farm_release_status:
                continue
            rows.append(
                {
                    "release_id": current.release_id,
                    "current_version": current.version,
                    "farm_release_status": current.farm_release_status,
                    "tender_id": current.tender_id,
                    "tender_version": current.tender_version,
                    "release_at": current.release_at,
                    "tank_pounds": current.tank_pounds,
                    "temperature_f": current.temperature_f,
                    "seal_id": current.seal_id,
                    "withholding_reason": current.withholding_reason,
                    "exported_at": current.exported_at,
                    "_sort": _parse_instant(current.release_at) or _FAR_PAST,
                }
            )
        rows.sort(key=lambda r: (r["_sort"], r["release_id"]), reverse=True)
        for row in rows:
            del row["_sort"]
        return {"releases": rows, "count": len(rows)}

    @tool
    def get_farm_release(self, release_id: str) -> dict:
        """Read every version of one release_id, including superseded and VOID predecessors.

        Args:
            release_id: Release business ID, from list_farm_releases.

        Returns:
            A dict with release_id, current_version, version_count and versions ordered by version ascending,
            each the full exported release row.
        """
        _value, err = _text_value(release_id, "release_id")
        if err:
            return err
        versions = sorted(
            [r for r in self.config.farm_releases.values() if r.release_id == release_id], key=lambda r: r.version
        )
        if not versions:
            return _error("NOT_FOUND", "no release with this release_id exists.", "release_id")
        return {
            "release_id": release_id,
            "current_version": versions[-1].version,
            "version_count": len(versions),
            "versions": [r.model_dump() for r in versions],
        }

    # -- clock --------------------------------------------------------------

    @tool
    def advance_time(self, to: Instant) -> dict:
        """Move the console clock forward to a later timezone-aware instant.

        Args:
            to: Target timezone-aware ISO 8601 instant, strictly later than the current clock,
                e.g. 2026-07-21T09:45:00+00:00.

        Returns:
            A dict with previous_time and current_time. Pickup windows, determination expiry and
            future-dating are judged against the new clock on the next read or release gate.
        """
        parsed, err = _instant_value(to, "to")
        if err:
            return err
        moment = _parse_instant(parsed)
        now = self._now()
        if moment <= now:
            return _error("CLOCK_BACKWARDS", "the clock may only move forward.", "to")
        previous = self.config.current_time
        self.config.current_time = moment.isoformat()
        return {"previous_time": previous, "current_time": self.config.current_time}


# --------------------------------------------------------------------------- authoring


AUTHORING_POLICY = {
    "seed": [
        "/reference_rows",
        "/bulk_tanks",
        "/tank_readings",
        "/received_tenders",
        "/received_determinations",
        "/received_intake_reports",
        "/release_drafts",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/bulk_tanks/*/bulk_tank_id",
        "/bulk_tanks/*/farm_id",
        "/tank_readings/*/reading_id",
        "/tank_readings/*/recorded_at",
        "/farm_releases/*/release_id",
        "/farm_releases/*/version",
        "/farm_releases/*/exported_at",
        "/farm_releases/*/export_targets",
    ],
    "collections": {
        "/tank_readings": {"key": "reading_id", "counter": "/reading_seq"},
        "/release_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def _check_instant_text(value, label: str) -> None:
    if _parse_instant(value) is None:
        raise ValueError(
            f"{label} must be a timezone-aware ISO 8601 instant such as 2026-07-21T05:40:00-04:00; got {value!r}"
        )


def _validate_version_history(rows_by_id: Dict[str, List[dict]], label: str, terminal_field: str, terminal_value: str):
    for business_id, rows in rows_by_id.items():
        rows.sort(key=lambda r: r["version"])
        previous = 0
        terminal_at = None
        for row in rows:
            version = row["version"]
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                raise ValueError(f"{label}[{business_id}] version must be a positive integer; got {version!r}")
            if version <= previous:
                raise ValueError(
                    f"{label}[{business_id}] version {version} must be greater than its predecessor version "
                    f"{previous}; received versions are kept once each and must increase"
                )
            if terminal_at is not None:
                raise ValueError(
                    f"{label}[{business_id}] version {version} follows terminal {terminal_value} version "
                    f"{terminal_at}; no later version may be received"
                )
            if row.get(terminal_field) == terminal_value:
                terminal_at = version
            previous = version


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants a Seed or Advance author might break."""
    _check_instant_text(after.get("current_time"), "current_time")

    required_refs = {
        COOP_ID: "COOPERATIVE",
        HAULER_ID: "HAULER",
        PLANT_ID: "PLANT",
        LAB_ID: "LABORATORY",
        REG_ID: "REGULATOR",
        FARM_ID: "FARM",
        TANK_ID: "BULK_TANK",
        TANKER_ID: "TANKER",
        DRIVER_ID: "DRIVER",
    }
    refs = after.get("reference_rows") or {}
    for ref_id, ref_type in required_refs.items():
        row = refs.get(ref_id)
        if row is None:
            raise ValueError(f"reference_rows/{ref_id} is required (ref_type {ref_type})")
        if row.get("ref_type") != ref_type:
            raise ValueError(
                f"reference_rows/{ref_id}/ref_type must stay {ref_type}; got {row.get('ref_type')!r}"
            )

    tanks = after.get("bulk_tanks") or {}
    tank = tanks.get(TANK_ID)
    if tank is None:
        raise ValueError(f"bulk_tanks/{TANK_ID} is required with farm_id {FARM_ID}")
    if tank.get("farm_id") != FARM_ID:
        raise ValueError(f"bulk_tanks/{TANK_ID}/farm_id must be {FARM_ID}; got {tank.get('farm_id')!r}")
    if tank.get("name") != TANK_NAME:
        raise ValueError(f"bulk_tanks/{TANK_ID}/name must be {TANK_NAME!r}; got {tank.get('name')!r}")

    readings = after.get("tank_readings") or {}
    for key, row in readings.items():
        if key != row.get("reading_id"):
            raise ValueError(
                f"tank_readings[{key}] must be stored under its reading_id; got reading_id {row.get('reading_id')!r}"
            )
        if row.get("farm_id") != FARM_ID or row.get("bulk_tank_id") != TANK_ID:
            raise ValueError(
                f"tank_readings[{key}] must name {FARM_ID}/{TANK_ID}; got "
                f"{row.get('farm_id')!r}/{row.get('bulk_tank_id')!r}"
            )
        pounds = row.get("tank_pounds")
        if not isinstance(pounds, int) or isinstance(pounds, bool) or pounds < 0:
            raise ValueError(f"tank_readings[{key}]/tank_pounds must be whole pounds >= 0; got {pounds!r}")
        _check_instant_text(row.get("read_at"), f"tank_readings[{key}]/read_at")
        _check_instant_text(row.get("recorded_at"), f"tank_readings[{key}]/recorded_at")
    current_reading = tank.get("current_reading_id")
    if current_reading is not None and current_reading not in readings:
        raise ValueError(
            f"bulk_tanks/{TANK_ID}/current_reading_id {current_reading!r} is not a tank_readings row; use an "
            "existing reading_id or null"
        )

    tenders: Dict[str, List[dict]] = {}
    for key, row in (after.get("received_tenders") or {}).items():
        expected = _tender_key(row.get("tender_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"received_tenders[{key}] must be stored as '<tender_id>#v<version>' ({expected}); got key {key!r}"
            )
        if row.get("farm_id") != FARM_ID:
            raise ValueError(f"received_tenders[{key}]/farm_id must be {FARM_ID}; got {row.get('farm_id')!r}")
        if row.get("bulk_tank_id") != TANK_ID:
            raise ValueError(
                f"received_tenders[{key}]/bulk_tank_id must be {TANK_ID}; got {row.get('bulk_tank_id')!r}"
            )
        _check_instant_text(row.get("pickup_window_start"), f"received_tenders[{key}]/pickup_window_start")
        _check_instant_text(row.get("pickup_window_end"), f"received_tenders[{key}]/pickup_window_end")
        _check_instant_text(row.get("imported_at"), f"received_tenders[{key}]/imported_at")
        tenders.setdefault(row.get("tender_id"), []).append(row)
    _validate_version_history(tenders, "received_tenders", "tender_status", "WITHDRAWN")

    determinations: Dict[str, List[dict]] = {}
    for key, row in (after.get("received_determinations") or {}).items():
        expected = _determination_key(row.get("determination_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"received_determinations[{key}] must be stored as '<determination_id>#v<version>' ({expected}); "
                f"got key {key!r}"
            )
        if row.get("farm_id") != FARM_ID:
            raise ValueError(
                f"received_determinations[{key}]/farm_id must be {FARM_ID}; got {row.get('farm_id')!r}"
            )
        _check_instant_text(row.get("effective_at"), f"received_determinations[{key}]/effective_at")
        if row.get("expires_at") is not None:
            _check_instant_text(row.get("expires_at"), f"received_determinations[{key}]/expires_at")
        determinations.setdefault(row.get("determination_id"), []).append(row)
    _validate_version_history(determinations, "received_determinations", "determination_status", "WITHDRAWN")

    reports: Dict[str, List[dict]] = {}
    for key, row in (after.get("received_intake_reports") or {}).items():
        expected = _report_key(row.get("intake_report_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"received_intake_reports[{key}] must be stored as '<intake_report_id>#v<version>' ({expected}); "
                f"got key {key!r}"
            )
        if row.get("farm_id") != FARM_ID:
            raise ValueError(
                f"received_intake_reports[{key}]/farm_id must be {FARM_ID}; got {row.get('farm_id')!r}"
            )
        reports.setdefault(row.get("intake_report_id"), []).append(row)
    _validate_version_history(reports, "received_intake_reports", "report_status", "VOID")

    for key, row in (after.get("release_drafts") or {}).items():
        if key != row.get("draft_id"):
            raise ValueError(f"release_drafts[{key}] must be stored under its draft_id; got {row.get('draft_id')!r}")
        status = row.get("farm_release_status")
        reason = row.get("withholding_reason")
        if status not in ("RELEASED", "WITHHELD"):
            raise ValueError(f"release_drafts[{key}]/farm_release_status must be RELEASED or WITHHELD; got {status!r}")
        if status == "RELEASED" and reason is not None:
            raise ValueError(f"release_drafts[{key}]/withholding_reason must be null for RELEASED; got {reason!r}")
        if status == "WITHHELD" and reason not in WITHHOLDING_REASONS:
            raise ValueError(
                f"release_drafts[{key}]/withholding_reason must be one of {list(WITHHOLDING_REASONS)} for WITHHELD; "
                f"got {reason!r}"
            )
        _check_instant_text(row.get("release_at"), f"release_drafts[{key}]/release_at")

    releases: Dict[str, List[dict]] = {}
    for key, row in (after.get("farm_releases") or {}).items():
        expected = _release_key(row.get("release_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                f"farm_releases[{key}] must be stored as '<release_id>#v<version>' ({expected}); got key {key!r}"
            )
        status = row.get("farm_release_status")
        reason = row.get("withholding_reason")
        if status not in FARM_RELEASE_STATUSES:
            raise ValueError(
                f"farm_releases[{key}]/farm_release_status must be one of {list(FARM_RELEASE_STATUSES)}; got {status!r}"
            )
        if status == "RELEASED":
            if reason is not None:
                raise ValueError(f"farm_releases[{key}]/withholding_reason must be null on a RELEASED version; got {reason!r}")
            if not _within_release_limit(row.get("temperature_f")):
                raise ValueError(
                    f"farm_releases[{key}]/temperature_f must be <= 45.0 for a RELEASED version; got "
                    f"{row.get('temperature_f')!r} (issue WITHHELD with TEMPERATURE_NOT_MET instead)"
                )
        elif reason not in WITHHOLDING_REASONS:
            raise ValueError(
                f"farm_releases[{key}]/withholding_reason must be one of {list(WITHHOLDING_REASONS)} on a {status} "
                f"version; got {reason!r}"
            )
        if list(row.get("export_targets") or []) != [HAULER_ID, COOP_ID]:
            raise ValueError(
                f"farm_releases[{key}]/export_targets must be [{HAULER_ID!r}, {COOP_ID!r}]; got "
                f"{row.get('export_targets')!r}"
            )
        _check_instant_text(row.get("release_at"), f"farm_releases[{key}]/release_at")
        _check_instant_text(row.get("exported_at"), f"farm_releases[{key}]/exported_at")
        releases.setdefault(row.get("release_id"), []).append(row)
    for release_id, rows in releases.items():
        rows.sort(key=lambda r: r["version"])
        first = rows[0]
        previous_status = None
        expected_version = 1
        for row in rows:
            version = row["version"]
            label = f"farm_releases[{release_id}] version {version}"
            if version != expected_version:
                raise ValueError(f"{label} must follow version {expected_version - 1}; versions run 1..n without gaps")
            if previous_status == "VOID":
                raise ValueError(
                    f"{label} follows terminal VOID version {version - 1}; a VOID release_id cannot gain a later version"
                )
            if version == 1:
                if row.get("predecessor_version") is not None:
                    raise ValueError(f"{label} must have predecessor_version null; got {row.get('predecessor_version')!r}")
            else:
                if row.get("predecessor_version") != version - 1:
                    raise ValueError(
                        f"{label} must have predecessor_version {version - 1}; got {row.get('predecessor_version')!r}"
                    )
                for field in ("tender_id", "tender_version", "farm_id", "bulk_tank_id"):
                    if row.get(field) != first.get(field):
                        raise ValueError(
                            f"{label} must preserve {field} {first.get(field)!r} from version 1; got {row.get(field)!r}"
                        )
                if _parse_instant(row.get("release_at")) != _parse_instant(first.get("release_at")):
                    raise ValueError(
                        f"{label} must preserve release_at {first.get('release_at')!r}; a wrong release instant "
                        "needs a new release_id"
                    )
            previous_status = row.get("farm_release_status")
            expected_version += 1


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance: only current_time moves; expiry and windows are evaluated at read time."""
    parsed = _parse_instant(new_time)
    if parsed is None:
        raise ValueError(f"new_time must be a timezone-aware ISO 8601 instant; got {new_time!r}")
    state["current_time"] = parsed.isoformat()
    return state


DATABASE_SCHEMA = [
    ReferenceRow,
    BulkTank,
    TankReading,
    ReceivedLoadTender,
    ReceivedComplianceDetermination,
    ReceivedIntakeReport,
    ReleaseDraft,
    FarmRelease,
    MainModel,
]

TOOL_CLASS = PequeaValleyFarm
