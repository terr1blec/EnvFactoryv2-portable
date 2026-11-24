"""ConestogaCreamery: raw-milk receiving supervisor console for the 2026-27 Pennsylvania milk year.

The supervisor imports versioned LancasterMilkTransit delivery receipts, records dock intake and
sample orders, imports KeystoneMilkLab results, and exports versioned ACCEPTED / HELD / REJECTED
intake reports to Pennsylvania Milk Sanitation and Pequea Milk Cooperative.
"""

import math
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PLANT_ID = "PLANT-CON-01"
LAB_ID = "LAB-KEY-01"
HAULER_ID = "HAULER-LMT-01"
COOP_ID = "COOP-PEQ-01"
REGULATOR_ID = "REG-PA-01"

RECEIPT_STATUSES = ("DELIVERED", "CORRECTED", "VOID")
SAMPLE_TYPES = ("RAW_MILK", "SILO_COMPOSITE")
TEST_CODES = ("SCC", "BUTTERFAT", "PROTEIN", "ANTIBIOTIC")
PRIORITIES = ("ROUTINE", "PRIORITY")
ORDER_STATUSES = ("SUBMITTED", "CANCELLED", "CORRECTED")
RESIDUES = ("NEGATIVE", "POSITIVE", "INCONCLUSIVE")
RESULT_STATUSES = ("FINAL", "CORRECTED", "VOID")
ACCEPTANCE_STATUSES = ("ACCEPTED", "HELD", "REJECTED")
HOLD_REASONS = ("ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
INTAKE_STATUSES = ("RECORDED", "SUPERSEDED", "VOID")
REF_TYPES = (
    "PLANT",
    "FARM",
    "BULK_TANK",
    "HAULER",
    "TANKER",
    "DRIVER",
    "LABORATORY",
    "REGULATOR",
    "COOPERATIVE",
    "SILO",
)

DATETIME_STR = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------- helpers


class _Refusal(Exception):
    """Internal carrier for a controlled refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload: Dict[str, object] = {"success": False, "error": {"code": code, "message": message}}
        if field:
            self.payload["error"]["field"] = field  # type: ignore[index]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _nonempty_str(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_TYPE", f"{field} must be a non-empty string.", field)
    return value


def _int_at_least(value: object, field: str, minimum: int) -> int:
    if not _is_int(value):
        raise _Refusal("INVALID_TYPE", f"{field} must be a whole number (integer); received {value!r}.", field)
    if value < minimum:  # type: ignore[operator]
        raise _Refusal("OUT_OF_RANGE", f"{field} must be at least {minimum}; received {value}.", field)
    return int(value)  # type: ignore[arg-type]


def _bool_value(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_TYPE", f"{field} must be true or false; received {value!r}.", field)
    return value


def _one_decimal(value: object, field: str) -> float:
    if not _is_number(value):
        raise _Refusal("INVALID_TYPE", f"{field} must be a number of degrees Fahrenheit; received {value!r}.", field)
    number = float(value)  # type: ignore[arg-type]
    if not math.isfinite(number):
        raise _Refusal("INVALID_NUMBER", f"{field} must be a finite number.", field)
    exponent = Decimal(repr(number)).as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -1:
        raise _Refusal("INVALID_PRECISION", f"{field} must carry at most one decimal place; received {value!r}.", field)
    return number


def _two_decimal_pct(value: object, field: str) -> float:
    if not _is_number(value):
        raise _Refusal("INVALID_TYPE", f"{field} must be a percentage number; received {value!r}.", field)
    number = float(value)  # type: ignore[arg-type]
    if not math.isfinite(number):
        raise _Refusal("INVALID_NUMBER", f"{field} must be a finite number.", field)
    if number < 0 or number > 100:
        raise _Refusal("OUT_OF_RANGE", f"{field} must be between 0 and 100 percent; received {value!r}.", field)
    exponent = Decimal(repr(number)).as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise _Refusal("INVALID_PRECISION", f"{field} must carry at most two decimal places; received {value!r}.", field)
    return number


def _enum(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_VALUE", f"{field} must be one of {', '.join(allowed)}; received {value!r}.", field)
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATETIME", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-21T07:38:00-04:00; received {value!r}.",
            field,
        )
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise _Refusal("INVALID_DATETIME", f"{field} must include a timezone offset; received {value!r}.", field)
    return moment


def _instant_or_none(value: object) -> Optional[datetime]:
    try:
        return _parse_instant(value, "instant")
    except _Refusal:
        return None


def _vkey(business_id: str, version: int) -> str:
    return f"{business_id}#v{version}"


def _dt_or_raise(value: object, context: str) -> datetime:
    try:
        return _parse_instant(value, context)
    except _Refusal as refusal:
        raise ValueError(refusal.payload["error"]["message"])  # type: ignore[index]


# --------------------------------------------------------------------------- schema


class ReferenceEntry(BaseModel):
    ref_id: str = Field(
        ...,
        description="Exact reference identifier such as PLANT-CON-01, FARM-0142, TANK-0142, HAULER-LMT-01, TRK-208, DRV-114, LAB-KEY-01, REG-PA-01, COOP-PEQ-01 or a local SILO row.",
    )
    ref_type: Literal[
        "PLANT",
        "FARM",
        "BULK_TANK",
        "HAULER",
        "TANKER",
        "DRIVER",
        "LABORATORY",
        "REGULATOR",
        "COOPERATIVE",
        "SILO",
    ] = Field(..., description="Reference row type used to validate incoming wires.")
    name: str = Field(..., description="Human-readable name of the reference row.")
    active: bool = Field(True, description="True when the row may be used to validate an incoming wire.")


class ReceivingLimit(BaseModel):
    limit_id: str = Field(..., description="Simulator-local threshold row identifier, PMO-RAW-MILK.")
    max_temperature_f: float = Field(
        ...,
        description="Degrees Fahrenheit above which a load requires HELD or REJECTED with TEMPERATURE_EXCURSION.",
    )
    max_somatic_cell_count: int = Field(
        ..., ge=0, description="Producer somatic cell count limit in cells/mL; producer evidence only, never an acceptance blocker."
    )
    beta_lactam_positive_allowed: bool = Field(
        False, description="False when a POSITIVE antibiotic_residue requires REJECTED with ANTIBIOTIC_RESIDUE."
    )


class DeliveryReceiptVersion(BaseModel):
    receipt_id: str = Field(..., description="Hauler business ID of the delivery receipt; a correction keeps the same ID.")
    version: int = Field(..., ge=1, description="Receipt version, starting at 1 and increasing by one for CORRECTED or VOID versions.")
    tender_id: str = Field(..., description="Cooperative load tender ID exactly as sent by the hauler.")
    tender_version: int = Field(..., ge=1, description="Cooperative load tender version exactly as sent by the hauler.")
    farm_id: str = Field(..., description="Farm reference from the receipt wire.")
    bulk_tank_id: str = Field(..., description="Bulk-tank reference from the receipt wire.")
    plant_id: str = Field(..., description="Receiving plant; must equal PLANT-CON-01.")
    hauler_id: str = Field(..., description="Hauling institution; must equal HAULER-LMT-01.")
    tanker_id: str = Field(..., description="Tanker reference from the receipt wire.")
    driver_id: str = Field(..., description="Driver reference from the receipt wire.")
    pickup_at: str = Field(..., description="Timezone-aware farm pickup instant preserved from the receipt wire.")
    delivered_at: str = Field(..., description="Timezone-aware plant delivery instant preserved from the receipt wire.")
    pounds: int = Field(..., ge=0, description="Whole pounds from the hauler wire; never overwritten by the plant scale.")
    temperature_f: float = Field(..., description="Hauler temperature in degrees Fahrenheit with at most one decimal.")
    seal_id: str = Field(..., description="Seal identifier from the hauler wire.")
    receipt_status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(..., description="Receipt status from the hauler wire.")
    received_at: str = Field(..., description="Local instant this version was imported into this console.")
    predecessor_version: Optional[int] = Field(None, description="Prior version for a correction or void; null for version 1.")
    is_current: bool = Field(False, description="True only for the greatest version when that version is not VOID.")
    is_terminal: bool = Field(False, description="True when this row is a terminal VOID; no later version of the ID is accepted.")


class IntakeRecord(BaseModel):
    intake_id: str = Field(..., description="Simulator-local intake row ID generated by the creamery.")
    receipt_id: str = Field(..., description="Delivery receipt business ID this measurement is against.")
    receipt_version: int = Field(..., ge=1, description="Exact delivery receipt version measured against.")
    plant_id: str = Field(..., description="Receiving plant; PLANT-CON-01.")
    received_at: str = Field(..., description="Plant intake event instant recorded at the receiving bay.")
    received_pounds: int = Field(..., ge=0, description="Plant-scale whole pounds; any difference from the hauler pounds is retained.")
    temperature_f: float = Field(..., description="Plant bay temperature in degrees Fahrenheit with at most one decimal.")
    seal_observed_id: str = Field(..., description="Seal identifier observed at the receiving bay.")
    seal_intact: bool = Field(..., description="Supervisor observation; false covers a broken seal or a mismatch with the receipt seal.")
    tanker_id: str = Field(..., description="Tanker observed at the bay.")
    driver_id: str = Field(..., description="Driver observed at the bay.")
    silo_id: str = Field(..., description="Local receiving silo or line reference.")
    intake_status: Literal["RECORDED", "SUPERSEDED", "VOID"] = Field(..., description="Local intake row status.")
    revision: int = Field(..., ge=1, description="1 for the first row; each correction adds one.")
    predecessor_intake_id: Optional[str] = Field(None, description="Prior intake row replaced by this correction; null for the first row.")
    superseded_by_intake_id: Optional[str] = Field(None, description="Replacement intake row ID after a correction; null while RECORDED or if VOID.")
    recorded_at: str = Field(..., description="Local instant this row was created.")
    voided_at: Optional[str] = Field(None, description="Local instant this row was voided; null unless VOID.")


class SampleOrderVersion(BaseModel):
    sample_order_id: str = Field(..., description="Creamery business ID generated on first submission; corrections and cancellation keep it.")
    version: int = Field(..., ge=1, description="Order version, starting at 1 and increasing by one for CORRECTED or CANCELLED versions.")
    creamery_id: str = Field(..., description="Issuing plant; PLANT-CON-01.")
    lab_id: str = Field(..., description="Receiving laboratory; LAB-KEY-01.")
    delivery_receipt_id: str = Field(..., description="Delivery receipt business ID sampled by this order.")
    delivery_receipt_version: int = Field(..., ge=1, description="Exact receipt version sampled; immutable on CORRECTED versions.")
    farm_id: str = Field(..., description="Farm derived from the referenced delivery receipt.")
    sample_type: Literal["RAW_MILK", "SILO_COMPOSITE"] = Field(..., description="Sample type from the closed set.")
    sample_count: int = Field(..., ge=1, description="Integer number of samples, at least 1.")
    collected_at: str = Field(..., description="Timezone-aware collection instant; immutable on CORRECTED versions.")
    requested_tests: List[str] = Field(..., description="Non-empty unique list drawn from SCC, BUTTERFAT, PROTEIN and ANTIBIOTIC.")
    priority: Literal["ROUTINE", "PRIORITY"] = Field(..., description="Routing priority for the laboratory.")
    order_status: Literal["SUBMITTED", "CANCELLED", "CORRECTED"] = Field(..., description="Order status of this version.")
    submitted_at: str = Field(..., description="Local instant this version was exported.")
    predecessor_version: Optional[int] = Field(None, description="Prior version for a correction or cancellation; null for version 1.")
    is_current: bool = Field(False, description="True only for the greatest version when that version is not CANCELLED.")
    is_terminal: bool = Field(False, description="True when this row is a terminal CANCELLED version; no later version is accepted.")


class LabResultVersion(BaseModel):
    lab_result_id: str = Field(..., description="Laboratory business ID; corrections and void keep it.")
    version: int = Field(..., ge=1, description="Result version, starting at 1 and increasing by one for CORRECTED or VOID versions.")
    sample_order_id: str = Field(..., description="Creamery sample order ID this result answers.")
    sample_order_version: int = Field(..., ge=1, description="Exact sample order version tested.")
    sample_id: str = Field(..., description="Laboratory-assigned sample identifier; not present on the sample-order wire.")
    farm_id: str = Field(..., description="Farm reference from the result wire; must match the sample order.")
    creamery_id: str = Field(..., description="Receiving plant; must equal PLANT-CON-01.")
    delivery_receipt_id: str = Field(..., description="Delivery receipt business ID from the result wire.")
    delivery_receipt_version: int = Field(..., ge=1, description="Delivery receipt version from the result wire.")
    lab_id: str = Field(..., description="Testing laboratory; must equal LAB-KEY-01.")
    tested_at: str = Field(..., description="Timezone-aware testing instant; preserved unchanged on CORRECTED versions.")
    somatic_cell_count: int = Field(..., ge=0, description="Integer cells/mL.")
    butterfat_pct: float = Field(..., ge=0, le=100, description="Butterfat percentage 0-100 with at most two decimals.")
    protein_pct: float = Field(..., ge=0, le=100, description="Protein percentage 0-100 with at most two decimals.")
    antibiotic_residue: Literal["NEGATIVE", "POSITIVE", "INCONCLUSIVE"] = Field(..., description="Antibiotic residue interpretation.")
    result_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(..., description="Laboratory result status of this version.")
    received_at: str = Field(..., description="Local instant this version was imported into this console.")
    predecessor_version: Optional[int] = Field(None, description="Prior version for a correction or void; null for version 1.")
    is_current: bool = Field(False, description="True only for the greatest version when that version is not VOID.")
    is_terminal: bool = Field(False, description="True when this row is a terminal VOID; no later version of the ID is accepted.")


class IntakeReportVersion(BaseModel):
    intake_report_id: str = Field(..., description="Creamery business ID generated on the first FINAL report; corrections and void keep it.")
    version: int = Field(..., ge=1, description="Report version, starting at 1 and increasing by one for CORRECTED or VOID versions.")
    creamery_id: str = Field(..., description="Issuing plant; PLANT-CON-01.")
    delivery_receipt_id: str = Field(..., description="Delivery receipt business ID cited by the report.")
    delivery_receipt_version: int = Field(..., ge=1, description="Exact receipt version cited; retained on CORRECTED versions.")
    farm_id: str = Field(..., description="Farm derived from the cited receipt version.")
    lab_result_id: str = Field(..., description="Laboratory result cited as decision evidence.")
    lab_result_version: int = Field(..., ge=1, description="Exact laboratory result version cited.")
    received_at: str = Field(..., description="Plant intake event instant taken from the current intake record.")
    received_pounds: int = Field(..., ge=0, description="Plant-scale whole pounds taken from the current intake record.")
    accepted_pounds: int = Field(..., ge=0, description="Whole pounds accepted; equals received_pounds for ACCEPTED and 0 for HELD or REJECTED.")
    temperature_f: float = Field(..., description="Plant bay temperature in degrees Fahrenheit taken from the current intake record.")
    acceptance_status: Literal["ACCEPTED", "HELD", "REJECTED"] = Field(..., description="Creamery acceptance decision.")
    hold_reason: Optional[Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]] = Field(
        None, description="Null only when ACCEPTED; otherwise the hold or rejection reason."
    )
    report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(..., description="Report status of this version.")
    exported_at: str = Field(..., description="Local instant this version was exported.")
    predecessor_version: Optional[int] = Field(None, description="Prior version for a correction or void; null for version 1.")
    is_current: bool = Field(False, description="True only for the greatest version when that version is not VOID.")
    is_terminal: bool = Field(False, description="True when this row is a terminal VOID; no later version of the ID is accepted.")
    regulator_delivered_at: Optional[str] = Field(None, description="Local instant this version was delivered to REG-PA-01.")
    cooperative_delivered_at: Optional[str] = Field(None, description="Local instant this version was delivered to COOP-PEQ-01.")


DEFAULT_REFERENCES: Dict[str, tuple] = {
    "PLANT-CON-01": ("PLANT", "Conestoga Creamery"),
    "FARM-0142": ("FARM", "Pequea Valley Farm"),
    "TANK-0142": ("BULK_TANK", "Pequea Valley Farm bulk tank 2"),
    "HAULER-LMT-01": ("HAULER", "Lancaster Milk Transit"),
    "TRK-208": ("TANKER", "tanker 208"),
    "DRV-114": ("DRIVER", "driver 114"),
    "LAB-KEY-01": ("LABORATORY", "Keystone Milk Laboratory"),
    "REG-PA-01": ("REGULATOR", "Pennsylvania Milk Sanitation"),
    "COOP-PEQ-01": ("COOPERATIVE", "Pequea Milk Cooperative"),
    "SILO-01": ("SILO", "Conestoga Creamery receiving silo 1"),
    "SILO-02": ("SILO", "Conestoga Creamery receiving silo 2"),
}


def _default_references() -> Dict[str, ReferenceEntry]:
    return {
        ref_id: ReferenceEntry(ref_id=ref_id, ref_type=ref_type, name=name, active=True)
        for ref_id, (ref_type, name) in DEFAULT_REFERENCES.items()
    }


def _default_limits() -> Dict[str, ReceivingLimit]:
    return {
        "PMO-RAW-MILK": ReceivingLimit(
            limit_id="PMO-RAW-MILK",
            max_temperature_f=45.0,
            max_somatic_cell_count=750000,
            beta_lactam_positive_allowed=False,
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        "2026-07-20T13:00:00+00:00",
        description="Current console instant as ISO 8601 with offset; tools stamp new records with it and read 'now' from it.",
    )
    references: Dict[str, ReferenceEntry] = Field(
        default_factory=_default_references,
        description="Read-only shared institution, farm, tank, hauler, tanker, driver, laboratory, regulator, cooperative and local silo rows keyed by ref_id.",
    )
    receiving_limits: Dict[str, ReceivingLimit] = Field(
        default_factory=_default_limits, description="Read-only receiving threshold rows keyed by limit_id."
    )
    delivery_receipts: Dict[str, DeliveryReceiptVersion] = Field(
        default_factory=dict, description="Imported hauler receipt versions keyed by receipt_id#v<version>."
    )
    intake_records: Dict[str, IntakeRecord] = Field(
        default_factory=dict, description="Local dock intake rows keyed by intake_id."
    )
    sample_orders: Dict[str, SampleOrderVersion] = Field(
        default_factory=dict, description="Exported creamery sample-order versions keyed by sample_order_id#v<version>."
    )
    lab_results: Dict[str, LabResultVersion] = Field(
        default_factory=dict, description="Imported laboratory result versions keyed by lab_result_id#v<version>."
    )
    intake_reports: Dict[str, IntakeReportVersion] = Field(
        default_factory=dict, description="Exported intake-report versions keyed by intake_report_id#v<version>."
    )
    intake_seq: int = Field(0, ge=0, description="Last issued local intake row number.")
    sample_order_seq: int = Field(0, ge=0, description="Last issued sample order number.")
    intake_report_seq: int = Field(0, ge=0, description="Last issued intake report number.")


DATABASE_SCHEMA = [
    ReferenceEntry,
    ReceivingLimit,
    DeliveryReceiptVersion,
    IntakeRecord,
    SampleOrderVersion,
    LabResultVersion,
    IntakeReportVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/references",
        "/receiving_limits",
        "/delivery_receipts",
        "/intake_records",
        "/sample_orders",
        "/lab_results",
        "/intake_reports",
    ],
    "advance": [
        "/delivery_receipts",
        "/lab_results",
    ],
    "protected": [
        "/references/*/ref_id",
        "/delivery_receipts/*/receipt_id",
        "/delivery_receipts/*/version",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/version",
        "/lab_results/*/lab_result_id",
        "/lab_results/*/version",
        "/intake_reports/*/intake_report_id",
        "/intake_reports/*/version",
    ],
    "collections": {
        "/references": {"key": "ref_id"},
        "/receiving_limits": {"key": "limit_id"},
        "/intake_records": {"key": "intake_id", "counter": "/intake_seq", "counter_prefix": "IN-"},
    },
}


def _chain_check(rows: dict, id_field: str, status_field: str, terminal: tuple, label: str) -> None:
    groups: Dict[str, List[dict]] = {}
    for row in rows.values():
        groups.setdefault(str(row.get(id_field)), []).append(row)
    for business_id in sorted(groups):
        group = groups[business_id]
        versions = sorted(int(row.get("version")) for row in group)
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"{label} {business_id!r}: stored versions must be contiguous starting at 1; found {versions}. "
                f"Add the missing version or remove the gap."
            )
        latest = max(group, key=lambda row: int(row.get("version")))
        current = [row for row in group if row.get("is_current")]
        if latest.get(status_field) in terminal:
            if current:
                raise ValueError(
                    f"{label} {business_id!r}: version {latest.get('version')} is {latest.get(status_field)}, a terminal status, "
                    f"so no version of this business ID may be current; set is_current false on every version."
                )
        else:
            if len(current) != 1 or int(current[0].get("version")) != int(latest.get("version")):
                raise ValueError(
                    f"{label} {business_id!r}: version {latest.get('version')} is the current version because it is the greatest "
                    f"non-terminal version; set is_current true on that row and false on every other version."
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record invariants of an authored ConestogaCreamery state."""
    refs = after.get("references") or {}
    receipts = after.get("delivery_receipts") or {}
    intakes = after.get("intake_records") or {}
    orders = after.get("sample_orders") or {}
    labs = after.get("lab_results") or {}
    reports = after.get("intake_reports") or {}

    for key, ref in refs.items():
        if ref.get("ref_id") != key:
            raise ValueError(f"reference row {key!r}: ref_id must equal the row key; accepted value is {key!r}.")

    for key, receipt in receipts.items():
        if key != f"{receipt.get('receipt_id')}#v{receipt.get('version')}":
            raise ValueError(
                f"delivery receipt row {key!r}: the key must be receipt_id#v<version>; "
                f"accepted value is {receipt.get('receipt_id')}#v{receipt.get('version')}."
            )
        if receipt.get("plant_id") != PLANT_ID:
            raise ValueError(f"delivery receipt {key!r}: plant_id must be {PLANT_ID}; received {receipt.get('plant_id')!r}.")
        if receipt.get("hauler_id") != HAULER_ID:
            raise ValueError(f"delivery receipt {key!r}: hauler_id must be {HAULER_ID}; received {receipt.get('hauler_id')!r}.")
        for field, wanted in (
            ("farm_id", "FARM"),
            ("bulk_tank_id", "BULK_TANK"),
            ("tanker_id", "TANKER"),
            ("driver_id", "DRIVER"),
        ):
            ref = refs.get(receipt.get(field))
            if ref is None or ref.get("ref_type") != wanted:
                raise ValueError(
                    f"delivery receipt {key!r}: {field} {receipt.get(field)!r} must be an existing {wanted} reference row."
                )
        if _dt_or_raise(receipt.get("pickup_at"), f"delivery receipt {key!r} pickup_at") > _dt_or_raise(
            receipt.get("delivered_at"), f"delivery receipt {key!r} delivered_at"
        ):
            raise ValueError(f"delivery receipt {key!r}: pickup_at must not be later than delivered_at.")

    _chain_check(receipts, "receipt_id", "receipt_status", ("VOID",), "delivery receipt")

    for key, intake in intakes.items():
        if intake.get("intake_id") != key:
            raise ValueError(f"intake record row {key!r}: intake_id must equal the row key; accepted value is {key!r}.")
        if intake.get("plant_id") != PLANT_ID:
            raise ValueError(f"intake record {key!r}: plant_id must be {PLANT_ID}; received {intake.get('plant_id')!r}.")
        receipt = receipts.get(f"{intake.get('receipt_id')}#v{intake.get('receipt_version')}")
        if receipt is None:
            raise ValueError(
                f"intake record {key!r}: receipt_id/receipt_version "
                f"{intake.get('receipt_id')!r}/{intake.get('receipt_version')!r} does not exist; cite an imported delivery "
                f"receipt version such as {sorted(receipts)[0] if receipts else 'DR-...#v1'}."
            )
        if _dt_or_raise(intake.get("received_at"), f"intake record {key!r} received_at") < _dt_or_raise(
            receipt.get("delivered_at"), f"delivery receipt {receipt.get('receipt_id')!r} delivered_at"
        ):
            raise ValueError(f"intake record {key!r}: received_at must not precede the receipt delivered_at.")

    for key, order in orders.items():
        if key != f"{order.get('sample_order_id')}#v{order.get('version')}":
            raise ValueError(
                f"sample order row {key!r}: the key must be sample_order_id#v<version>; "
                f"accepted value is {order.get('sample_order_id')}#v{order.get('version')}."
            )
        if order.get("creamery_id") != PLANT_ID or order.get("lab_id") != LAB_ID:
            raise ValueError(f"sample order {key!r}: creamery_id must be {PLANT_ID} and lab_id must be {LAB_ID}.")
        receipt = receipts.get(f"{order.get('delivery_receipt_id')}#v{order.get('delivery_receipt_version')}")
        if receipt is None:
            raise ValueError(
                f"sample order {key!r}: delivery_receipt_id/version "
                f"{order.get('delivery_receipt_id')!r}/{order.get('delivery_receipt_version')!r} does not exist."
            )
        if order.get("farm_id") != receipt.get("farm_id"):
            raise ValueError(
                f"sample order {key!r}: farm_id must equal the sampled receipt farm_id {receipt.get('farm_id')!r}."
            )

    _chain_check(orders, "sample_order_id", "order_status", ("CANCELLED",), "sample order")

    for key, lab in labs.items():
        if key != f"{lab.get('lab_result_id')}#v{lab.get('version')}":
            raise ValueError(
                f"lab result row {key!r}: the key must be lab_result_id#v<version>; "
                f"accepted value is {lab.get('lab_result_id')}#v{lab.get('version')}."
            )
        if lab.get("creamery_id") != PLANT_ID or lab.get("lab_id") != LAB_ID:
            raise ValueError(f"lab result {key!r}: creamery_id must be {PLANT_ID} and lab_id must be {LAB_ID}.")
        order = orders.get(f"{lab.get('sample_order_id')}#v{lab.get('sample_order_version')}")
        if order is None:
            raise ValueError(
                f"lab result {key!r}: sample_order_id/version "
                f"{lab.get('sample_order_id')!r}/{lab.get('sample_order_version')!r} is not an exported sample order version."
            )
        if (
            lab.get("delivery_receipt_id") != order.get("delivery_receipt_id")
            or lab.get("delivery_receipt_version") != order.get("delivery_receipt_version")
            or lab.get("farm_id") != order.get("farm_id")
        ):
            raise ValueError(
                f"lab result {key!r}: delivery_receipt_id/version and farm_id must match sample order "
                f"{order.get('sample_order_id')!r} version {order.get('version')}."
            )

    _chain_check(labs, "lab_result_id", "result_status", ("VOID",), "lab result")

    for key, report in reports.items():
        if key != f"{report.get('intake_report_id')}#v{report.get('version')}":
            raise ValueError(
                f"intake report row {key!r}: the key must be intake_report_id#v<version>; "
                f"accepted value is {report.get('intake_report_id')}#v{report.get('version')}."
            )
        if report.get("creamery_id") != PLANT_ID:
            raise ValueError(f"intake report {key!r}: creamery_id must be {PLANT_ID}.")
        receipt = receipts.get(f"{report.get('delivery_receipt_id')}#v{report.get('delivery_receipt_version')}")
        if receipt is None:
            raise ValueError(
                f"intake report {key!r}: delivery_receipt_id/version "
                f"{report.get('delivery_receipt_id')!r}/{report.get('delivery_receipt_version')!r} does not exist."
            )
        if report.get("farm_id") != receipt.get("farm_id"):
            raise ValueError(
                f"intake report {key!r}: farm_id must equal the cited receipt farm_id {receipt.get('farm_id')!r}."
            )
        if labs.get(f"{report.get('lab_result_id')}#v{report.get('lab_result_version')}") is None:
            raise ValueError(
                f"intake report {key!r}: lab_result_id/version "
                f"{report.get('lab_result_id')!r}/{report.get('lab_result_version')!r} is not an imported lab result version."
            )
        if int(report.get("accepted_pounds")) > int(report.get("received_pounds")):
            raise ValueError(f"intake report {key!r}: accepted_pounds must not exceed received_pounds.")
        if report.get("acceptance_status") == "ACCEPTED":
            if int(report.get("accepted_pounds")) != int(report.get("received_pounds")):
                raise ValueError(
                    f"intake report {key!r}: accepted_pounds must equal received_pounds "
                    f"{report.get('received_pounds')} when acceptance_status is ACCEPTED."
                )
            if report.get("hold_reason") is not None:
                raise ValueError(f"intake report {key!r}: hold_reason must be null when acceptance_status is ACCEPTED.")
        else:
            if int(report.get("accepted_pounds")) != 0:
                raise ValueError(
                    f"intake report {key!r}: accepted_pounds must be 0 when acceptance_status is "
                    f"{report.get('acceptance_status')}."
                )
            if report.get("hold_reason") is None:
                raise ValueError(
                    f"intake report {key!r}: hold_reason must be one of {', '.join(HOLD_REASONS)} when acceptance_status is "
                    f"{report.get('acceptance_status')}."
                )

    _chain_check(reports, "intake_report_id", "report_status", ("VOID",), "intake report")


# --------------------------------------------------------------------------- environment


class ConestogaCreamery:
    """Conestoga Creamery raw-milk receiving supervisor console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internals

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _require_ref(self, ref_id: object, ref_type: str, field: str) -> str:
        if not isinstance(ref_id, str) or ref_id == "":
            raise _Refusal("INVALID_TYPE", f"{field} must be a non-empty {ref_type} reference identifier.", field)
        ref = self.config.references.get(ref_id)
        if ref is None or not ref.active:
            raise _Refusal(
                "REFERENCE_NOT_FOUND",
                f"{field} {ref_id!r} is not an active {ref_type} reference row; use list_reference_data to discover valid values.",
                field,
            )
        if ref.ref_type != ref_type:
            raise _Refusal(
                "REFERENCE_TYPE_MISMATCH",
                f"{field} {ref_id!r} is a {ref.ref_type} reference, not a {ref_type}.",
                field,
            )
        return ref_id

    def _versions(self, collection: Dict[str, object], business_id: str, field: str) -> List[object]:
        rows = [row for row in collection.values() if getattr(row, field) == business_id]
        rows.sort(key=lambda row: getattr(row, "version"))
        return rows

    def _peek_id(self, prefix: str, counter_field: str, taken: set) -> tuple:
        seq = getattr(self.config, counter_field)
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _current_intake(self, receipt_id: str, receipt_version: int) -> Optional[IntakeRecord]:
        rows = [
            row
            for row in self.config.intake_records.values()
            if row.receipt_id == receipt_id
            and row.receipt_version == receipt_version
            and row.intake_status == "RECORDED"
        ]
        rows.sort(key=lambda row: (row.revision, row.intake_id))
        return rows[-1] if rows else None

    def _active_orders_for(self, receipt_id: str, receipt_version: int) -> List[SampleOrderVersion]:
        groups: Dict[str, List[SampleOrderVersion]] = {}
        for row in self.config.sample_orders.values():
            groups.setdefault(row.sample_order_id, []).append(row)
        active: List[SampleOrderVersion] = []
        for order_id in sorted(groups):
            latest = max(groups[order_id], key=lambda row: row.version)
            if latest.order_status == "CANCELLED":
                continue
            if latest.delivery_receipt_id == receipt_id and latest.delivery_receipt_version == receipt_version:
                active.append(latest)
        return active

    def _current_lab_for_order(self, order: SampleOrderVersion) -> Optional[LabResultVersion]:
        candidates = [
            row
            for row in self.config.lab_results.values()
            if row.is_current
            and row.sample_order_id == order.sample_order_id
            and row.sample_order_version == order.version
        ]
        if not candidates:
            return None
        floor = datetime.min.replace(tzinfo=timezone.utc)

        def sort_key(row: LabResultVersion) -> tuple:
            return (
                _instant_or_none(row.tested_at) or floor,
                _instant_or_none(row.received_at) or floor,
                row.lab_result_id,
            )

        return max(candidates, key=sort_key)

    def _current_receipt_version(self, receipt_id: str) -> Optional[DeliveryReceiptVersion]:
        """Return the current non-VOID version of a receipt business ID, if any."""
        rows = [
            row
            for row in self.config.delivery_receipts.values()
            if row.receipt_id == receipt_id and row.is_current and row.receipt_status != "VOID"
        ]
        rows.sort(key=lambda row: row.version)
        return rows[-1] if rows else None

    def _current_report_for(self, receipt_id: str, receipt_version: int) -> Optional[IntakeReportVersion]:
        rows = [
            row
            for row in self.config.intake_reports.values()
            if row.delivery_receipt_id == receipt_id
            and row.delivery_receipt_version == receipt_version
            and row.is_current
        ]
        rows.sort(key=lambda row: (row.intake_report_id, row.version))
        return rows[-1] if rows else None

    # ---------------------------------------------------------------- serializers

    def _receipt_wire(self, row: DeliveryReceiptVersion) -> Dict[str, object]:
        return {
            "receipt_id": row.receipt_id,
            "version": row.version,
            "tender_id": row.tender_id,
            "tender_version": row.tender_version,
            "farm_id": row.farm_id,
            "bulk_tank_id": row.bulk_tank_id,
            "plant_id": row.plant_id,
            "hauler_id": row.hauler_id,
            "tanker_id": row.tanker_id,
            "driver_id": row.driver_id,
            "pickup_at": row.pickup_at,
            "delivered_at": row.delivered_at,
            "pounds": row.pounds,
            "temperature_f": row.temperature_f,
            "seal_id": row.seal_id,
            "receipt_status": row.receipt_status,
        }

    def _receipt_full(self, row: DeliveryReceiptVersion) -> Dict[str, object]:
        payload = self._receipt_wire(row)
        payload["received_at"] = row.received_at
        payload["predecessor_version"] = row.predecessor_version
        payload["is_current"] = row.is_current
        payload["is_terminal"] = row.is_terminal
        return payload

    def _sample_wire(self, row: SampleOrderVersion) -> Dict[str, object]:
        return {
            "sample_order_id": row.sample_order_id,
            "version": row.version,
            "creamery_id": row.creamery_id,
            "lab_id": row.lab_id,
            "delivery_receipt_id": row.delivery_receipt_id,
            "delivery_receipt_version": row.delivery_receipt_version,
            "farm_id": row.farm_id,
            "sample_type": row.sample_type,
            "sample_count": row.sample_count,
            "collected_at": row.collected_at,
            "requested_tests": list(row.requested_tests),
            "priority": row.priority,
            "order_status": row.order_status,
        }

    def _sample_full(self, row: SampleOrderVersion) -> Dict[str, object]:
        payload = self._sample_wire(row)
        payload["submitted_at"] = row.submitted_at
        payload["predecessor_version"] = row.predecessor_version
        payload["is_current"] = row.is_current
        payload["is_terminal"] = row.is_terminal
        return payload

    def _lab_wire(self, row: LabResultVersion) -> Dict[str, object]:
        return {
            "lab_result_id": row.lab_result_id,
            "version": row.version,
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "sample_id": row.sample_id,
            "farm_id": row.farm_id,
            "creamery_id": row.creamery_id,
            "delivery_receipt_id": row.delivery_receipt_id,
            "delivery_receipt_version": row.delivery_receipt_version,
            "lab_id": row.lab_id,
            "tested_at": row.tested_at,
            "somatic_cell_count": row.somatic_cell_count,
            "butterfat_pct": row.butterfat_pct,
            "protein_pct": row.protein_pct,
            "antibiotic_residue": row.antibiotic_residue,
            "result_status": row.result_status,
        }

    def _lab_full(self, row: LabResultVersion) -> Dict[str, object]:
        payload = self._lab_wire(row)
        payload["received_at"] = row.received_at
        payload["predecessor_version"] = row.predecessor_version
        payload["is_current"] = row.is_current
        payload["is_terminal"] = row.is_terminal
        return payload

    def _report_wire(self, row: IntakeReportVersion) -> Dict[str, object]:
        return {
            "intake_report_id": row.intake_report_id,
            "version": row.version,
            "creamery_id": row.creamery_id,
            "delivery_receipt_id": row.delivery_receipt_id,
            "delivery_receipt_version": row.delivery_receipt_version,
            "farm_id": row.farm_id,
            "lab_result_id": row.lab_result_id,
            "lab_result_version": row.lab_result_version,
            "received_at": row.received_at,
            "received_pounds": row.received_pounds,
            "accepted_pounds": row.accepted_pounds,
            "temperature_f": row.temperature_f,
            "acceptance_status": row.acceptance_status,
            "hold_reason": row.hold_reason,
            "report_status": row.report_status,
        }

    def _intake_full(self, row: IntakeRecord) -> Dict[str, object]:
        return {
            "intake_id": row.intake_id,
            "receipt_id": row.receipt_id,
            "receipt_version": row.receipt_version,
            "plant_id": row.plant_id,
            "received_at": row.received_at,
            "received_pounds": row.received_pounds,
            "temperature_f": row.temperature_f,
            "seal_observed_id": row.seal_observed_id,
            "seal_intact": row.seal_intact,
            "tanker_id": row.tanker_id,
            "driver_id": row.driver_id,
            "silo_id": row.silo_id,
            "intake_status": row.intake_status,
            "revision": row.revision,
            "predecessor_intake_id": row.predecessor_intake_id,
            "superseded_by_intake_id": row.superseded_by_intake_id,
            "recorded_at": row.recorded_at,
            "voided_at": row.voided_at,
        }

    def _evidence_status(self, report: IntakeReportVersion) -> tuple:
        if report.report_status == "VOID":
            return False, ["REPORT_VOID"]
        issues: List[str] = []
        if not report.is_current:
            issues.append("SUPERSEDED_REPORT_VERSION")
        receipt = self.config.delivery_receipts.get(
            _vkey(report.delivery_receipt_id, report.delivery_receipt_version)
        )
        if receipt is None or receipt.receipt_status == "VOID" or not receipt.is_current:
            issues.append("RECEIPT_VERSION_SUPERSEDED")
        intake = self._current_intake(report.delivery_receipt_id, report.delivery_receipt_version)
        if intake is None:
            issues.append("INTAKE_MEASUREMENT_CHANGED")
        elif (
            intake.received_pounds != report.received_pounds
            or float(intake.temperature_f) != float(report.temperature_f)
            or _instant_or_none(intake.received_at) != _instant_or_none(report.received_at)
        ):
            issues.append("INTAKE_MEASUREMENT_CHANGED")
        orders = self._active_orders_for(report.delivery_receipt_id, report.delivery_receipt_version)
        if not orders:
            issues.append("NO_ACTIVE_SAMPLE_ORDER")
        else:
            lab = self._current_lab_for_order(orders[0])
            if lab is None:
                issues.append("NO_CURRENT_LAB_RESULT")
            elif lab.lab_result_id != report.lab_result_id or lab.version != report.lab_result_version:
                issues.append("LAB_RESULT_NOT_CITED")
        return (not issues), issues

    def _report_full(self, row: IntakeReportVersion) -> Dict[str, object]:
        payload = self._report_wire(row)
        payload["predecessor_version"] = row.predecessor_version
        payload["is_current"] = row.is_current
        payload["is_terminal"] = row.is_terminal
        payload["exported_at"] = row.exported_at
        payload["regulator_delivered_at"] = row.regulator_delivered_at
        payload["cooperative_delivered_at"] = row.cooperative_delivered_at
        evidence_current, issues = self._evidence_status(row)
        payload["evidence_current"] = evidence_current
        payload["evidence_issues"] = issues
        return payload

    def _validate_tests(self, value: object, field: str = "requested_tests") -> List[str]:
        if not isinstance(value, list):
            raise _Refusal(
                "INVALID_TYPE",
                f"{field} must be an array of test codes drawn from {', '.join(TEST_CODES)}.",
                field,
            )
        if not value:
            raise _Refusal(
                "EMPTY_LIST", f"{field} must contain at least one test code from {', '.join(TEST_CODES)}.", field
            )
        seen: List[str] = []
        for item in value:
            if not isinstance(item, str) or item not in TEST_CODES:
                raise _Refusal(
                    "INVALID_VALUE", f"{field} entries must be among {', '.join(TEST_CODES)}; received {item!r}.", field
                )
            if item in seen:
                raise _Refusal(
                    "DUPLICATE_VALUE", f"{field} entries must be unique; {item!r} appears more than once.", field
                )
            seen.append(item)
        return seen

    def _validate_decision(
        self,
        acceptance_status: str,
        hold_reason: Optional[str],
        residue: str,
        seal_broken: bool,
        temperature_f: float,
    ) -> None:
        limit = self.config.receiving_limits.get("PMO-RAW-MILK")
        max_temperature = float(limit.max_temperature_f) if limit is not None else 45.0
        temperature_exceeds = Decimal(repr(float(temperature_f))) > Decimal(repr(max_temperature))
        if residue == "POSITIVE":
            if acceptance_status != "REJECTED" or hold_reason != "ANTIBIOTIC_RESIDUE":
                raise _Refusal(
                    "DECISION_CONFLICT",
                    "A POSITIVE antibiotic_residue result requires acceptance_status REJECTED with hold_reason "
                    "ANTIBIOTIC_RESIDUE.",
                    "acceptance_status",
                )
            return
        if residue == "INCONCLUSIVE":
            if acceptance_status != "HELD" or hold_reason != "ANTIBIOTIC_RESIDUE":
                raise _Refusal(
                    "DECISION_CONFLICT",
                    "An INCONCLUSIVE antibiotic_residue result requires acceptance_status HELD with hold_reason "
                    "ANTIBIOTIC_RESIDUE pending confirmatory evidence.",
                    "acceptance_status",
                )
            return
        if seal_broken:
            if acceptance_status != "HELD" or hold_reason != "SEAL_TAMPER":
                raise _Refusal(
                    "DECISION_CONFLICT",
                    "A broken or mismatched bay seal requires acceptance_status HELD with hold_reason SEAL_TAMPER.",
                    "acceptance_status",
                )
            return
        if temperature_exceeds:
            if acceptance_status == "ACCEPTED":
                raise _Refusal(
                    "DECISION_CONFLICT",
                    f"temperature_f {temperature_f} exceeds the {max_temperature} F receiving limit, so the load cannot be "
                    f"ACCEPTED; use HELD or REJECTED with hold_reason TEMPERATURE_EXCURSION.",
                    "acceptance_status",
                )
            if hold_reason != "TEMPERATURE_EXCURSION":
                raise _Refusal(
                    "DECISION_CONFLICT",
                    f"temperature_f {temperature_f} exceeds the {max_temperature} F receiving limit, so hold_reason must be "
                    f"TEMPERATURE_EXCURSION.",
                    "hold_reason",
                )
            return
        if acceptance_status == "ACCEPTED":
            if hold_reason is not None:
                raise _Refusal(
                    "HOLD_REASON_NOT_ALLOWED", "hold_reason must be null when acceptance_status is ACCEPTED.", "hold_reason"
                )
        else:
            if hold_reason is None:
                raise _Refusal(
                    "HOLD_REASON_REQUIRED",
                    f"hold_reason must be one of {', '.join(HOLD_REASONS)} when acceptance_status is {acceptance_status}.",
                    "hold_reason",
                )

    # ---------------------------------------------------------------- inbound custody

    @tool
    def import_delivery_receipt(
        self,
        receipt_id: str,
        version: int,
        tender_id: str,
        tender_version: int,
        farm_id: str,
        bulk_tank_id: str,
        plant_id: str,
        hauler_id: str,
        tanker_id: str,
        driver_id: str,
        pickup_at: DATETIME_STR,
        delivered_at: DATETIME_STR,
        pounds: int,
        temperature_f: float,
        seal_id: str,
        receipt_status: Literal["DELIVERED", "CORRECTED", "VOID"],
    ) -> dict:
        """Import a LancasterMilkTransit delivery-receipt wire version addressed to PLANT-CON-01.

        The receipt is hauler custody evidence, never an acceptance decision, and every wire value is
        stored verbatim for later readback. A new receipt_id must start at version 1 with status
        DELIVERED; each later version must be exactly the latest version plus one with status CORRECTED
        or VOID and must keep tender, farm, tank, plant, hauler, tanker, driver, pickup_at and
        delivered_at unchanged. Exact duplicates and any version after a terminal VOID are refused with
        no write.

        Args:
            receipt_id: Hauler business ID; a correction keeps the same ID.
            version: 1 for a new receipt, otherwise exactly the latest stored version plus one.
            tender_id: Cooperative load tender ID exactly as sent by the hauler.
            tender_version: Cooperative load tender version exactly as sent by the hauler.
            farm_id: Farm reference that must exist as a FARM row.
            bulk_tank_id: Bulk-tank reference that must exist as a BULK_TANK row.
            plant_id: Must be PLANT-CON-01.
            hauler_id: Must be HAULER-LMT-01.
            tanker_id: Tanker reference that must exist as a TANKER row.
            driver_id: Driver reference that must exist as a DRIVER row.
            pickup_at: Farm pickup instant, timezone-aware ISO 8601.
            delivered_at: Plant delivery instant, timezone-aware ISO 8601, not later than current_time.
            pounds: Whole pounds (integer lb) from the hauler wire.
            temperature_f: Hauler temperature in degrees Fahrenheit with at most one decimal.
            seal_id: Non-empty seal identifier from the hauler wire.
            receipt_status: DELIVERED for a new receipt, otherwise CORRECTED or VOID.

        Returns:
            The stored version with every wire key plus received_at, predecessor_version, is_current and
            is_terminal, or a refusal object carrying an error code and message.
        """
        try:
            receipt_id = _nonempty_str(receipt_id, "receipt_id")
            version = _int_at_least(version, "version", 1)
            tender_id = _nonempty_str(tender_id, "tender_id")
            tender_version = _int_at_least(tender_version, "tender_version", 1)
            farm_id = _nonempty_str(farm_id, "farm_id")
            bulk_tank_id = _nonempty_str(bulk_tank_id, "bulk_tank_id")
            plant_id = _nonempty_str(plant_id, "plant_id")
            hauler_id = _nonempty_str(hauler_id, "hauler_id")
            tanker_id = _nonempty_str(tanker_id, "tanker_id")
            driver_id = _nonempty_str(driver_id, "driver_id")
            seal_id = _nonempty_str(seal_id, "seal_id")
            receipt_status = _enum(receipt_status, "receipt_status", RECEIPT_STATUSES)
            if plant_id != PLANT_ID:
                raise _Refusal(
                    "PLANT_MISMATCH",
                    f"plant_id must be {PLANT_ID}; this console cannot accept a delivery addressed to {plant_id!r}.",
                    "plant_id",
                )
            if hauler_id != HAULER_ID:
                raise _Refusal(
                    "HAULER_MISMATCH",
                    f"hauler_id must be {HAULER_ID}; this console cannot accept a receipt from {hauler_id!r}.",
                    "hauler_id",
                )
            self._require_ref(farm_id, "FARM", "farm_id")
            self._require_ref(bulk_tank_id, "BULK_TANK", "bulk_tank_id")
            self._require_ref(tanker_id, "TANKER", "tanker_id")
            self._require_ref(driver_id, "DRIVER", "driver_id")
            pickup_moment = _parse_instant(pickup_at, "pickup_at")
            delivered_moment = _parse_instant(delivered_at, "delivered_at")
            if pickup_moment > delivered_moment:
                raise _Refusal("PICKUP_AFTER_DELIVERY", "pickup_at must not be later than delivered_at.", "pickup_at")
            if delivered_moment > self._now_dt():
                raise _Refusal(
                    "FUTURE_DELIVERY",
                    f"delivered_at {delivered_at} is later than current_time {self._now()}.",
                    "delivered_at",
                )
            pounds = _int_at_least(pounds, "pounds", 0)
            temperature_f = _one_decimal(temperature_f, "temperature_f")

            existing = self._versions(self.config.delivery_receipts, receipt_id, "receipt_id")
            predecessor_version: Optional[int] = None
            if not existing:
                if version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE",
                        f"receipt_id {receipt_id!r} has no stored version, so version must be 1; received {version}.",
                        "version",
                    )
                if receipt_status != "DELIVERED":
                    raise _Refusal(
                        "STATUS_SEQUENCE",
                        f"a new receipt_id must start with receipt_status DELIVERED; received {receipt_status}.",
                        "receipt_status",
                    )
            else:
                latest = existing[-1]
                if latest.is_terminal:  # type: ignore[union-attr]
                    raise _Refusal(
                        "RECEIPT_TERMINAL",
                        f"delivery receipt {receipt_id!r} ended with a terminal VOID at version "
                        f"{latest.version}; no later version may be created.",  # type: ignore[union-attr]
                        "receipt_id",
                    )
                identity_matches = (
                    latest.tender_id == tender_id  # type: ignore[union-attr]
                    and latest.tender_version == tender_version  # type: ignore[union-attr]
                    and latest.farm_id == farm_id  # type: ignore[union-attr]
                    and latest.bulk_tank_id == bulk_tank_id  # type: ignore[union-attr]
                    and latest.plant_id == plant_id  # type: ignore[union-attr]
                    and latest.hauler_id == hauler_id  # type: ignore[union-attr]
                    and latest.tanker_id == tanker_id  # type: ignore[union-attr]
                    and latest.driver_id == driver_id  # type: ignore[union-attr]
                    and _instant_or_none(latest.pickup_at) == pickup_moment  # type: ignore[union-attr]
                    and _instant_or_none(latest.delivered_at) == delivered_moment  # type: ignore[union-attr]
                )
                if version == latest.version:  # type: ignore[union-attr]
                    same = (
                        identity_matches
                        and latest.pounds == pounds  # type: ignore[union-attr]
                        and float(latest.temperature_f) == temperature_f  # type: ignore[union-attr]
                        and latest.seal_id == seal_id  # type: ignore[union-attr]
                        and latest.receipt_status == receipt_status  # type: ignore[union-attr]
                    )
                    if same:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"delivery receipt {receipt_id!r} version {version} is already stored with identical values; "
                            f"nothing was written.",
                            "version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"delivery receipt {receipt_id!r} version {version} is already stored with different values; "
                        f"a change requires version {latest.version + 1}.",  # type: ignore[union-attr]
                        "version",
                    )
                if version < latest.version:  # type: ignore[union-attr]
                    raise _Refusal(
                        "STALE_VERSION",
                        f"delivery receipt {receipt_id!r} version {version} is older than the stored version "
                        f"{latest.version}; use version {latest.version + 1} for a correction.",  # type: ignore[union-attr]
                        "version",
                    )
                if version != latest.version + 1:  # type: ignore[union-attr]
                    raise _Refusal(
                        "VERSION_SEQUENCE",
                        f"delivery receipt {receipt_id!r} must be version {latest.version + 1}; received {version}.",  # type: ignore[union-attr]
                        "version",
                    )
                if receipt_status not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "STATUS_SEQUENCE",
                        f"a later version of delivery receipt {receipt_id!r} must be CORRECTED or VOID; received "
                        f"{receipt_status}.",
                        "receipt_status",
                    )
                if not identity_matches:
                    raise _Refusal(
                        "IDENTITY_CHANGED",
                        f"a correction of delivery receipt {receipt_id!r} must keep tender_id, tender_version, farm_id, "
                        f"bulk_tank_id, plant_id, hauler_id, tanker_id, driver_id, pickup_at and delivered_at identical to "
                        f"version {latest.version}; only pounds, temperature_f, seal_id and receipt_status may change.",  # type: ignore[union-attr]
                        "receipt_id",
                    )
                predecessor_version = latest.version  # type: ignore[union-attr]

            row = DeliveryReceiptVersion(
                receipt_id=receipt_id,
                version=version,
                tender_id=tender_id,
                tender_version=tender_version,
                farm_id=farm_id,
                bulk_tank_id=bulk_tank_id,
                plant_id=plant_id,
                hauler_id=hauler_id,
                tanker_id=tanker_id,
                driver_id=driver_id,
                pickup_at=pickup_at,
                delivered_at=delivered_at,
                pounds=pounds,
                temperature_f=temperature_f,
                seal_id=seal_id,
                receipt_status=receipt_status,
                received_at=self._now(),
                predecessor_version=predecessor_version,
                is_current=receipt_status != "VOID",
                is_terminal=receipt_status == "VOID",
            )
            for prior in existing:
                prior.is_current = False  # type: ignore[union-attr]
            self.config.delivery_receipts[_vkey(receipt_id, version)] = row
            return self._receipt_full(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_delivery_receipts(
        self,
        receipt_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = True,
    ) -> dict:
        """List imported hauler delivery-receipt versions retained by this console.

        Filters combine with AND; version selects one stored version. Every wire value is returned with
        received_at, predecessor_version, is_current and is_terminal so superseded and voided history
        stays readable.

        Args:
            receipt_id: Exact receipt business ID filter.
            farm_id: Exact farm reference filter.
            version: Exact stored receipt version filter.
            include_history: True returns every stored version; false returns only is_current rows.

        Returns:
            An object with a receipts array ordered by receipt_id then version ascending and a count; an
            unmatched filter returns an empty array rather than an error.
        """
        try:
            if receipt_id is not None:
                receipt_id = _nonempty_str(receipt_id, "receipt_id")
            if farm_id is not None:
                farm_id = _nonempty_str(farm_id, "farm_id")
            if version is not None:
                version = _int_at_least(version, "version", 1)
            rows = list(self.config.delivery_receipts.values())
            if receipt_id is not None:
                rows = [row for row in rows if row.receipt_id == receipt_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            if not include_history:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.receipt_id, row.version))
            return {"receipts": [self._receipt_full(row) for row in rows], "count": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    # ---------------------------------------------------------------- intake and sampling

    @tool
    def record_dock_intake(
        self,
        receipt_id: str,
        receipt_version: int,
        received_at: DATETIME_STR,
        received_pounds: int,
        temperature_f: float,
        seal_observed_id: str,
        seal_intact: bool,
        tanker_id: str,
        driver_id: str,
        silo_id: str,
    ) -> dict:
        """Record the plant's own bay measurement against a current delivered receipt version.

        The named receipt version must be the current non-VOID version addressed to PLANT-CON-01, the
        bay instant must fall between the receipt delivered_at and current_time, and no RECORDED intake
        row may already exist for that receipt version. The plant performs its own measurement: the
        hauler pounds are never overwritten and a seal mismatch is retained, not corrected.

        Args:
            receipt_id: Imported delivery receipt business ID.
            receipt_version: Exact current delivery receipt version received against.
            received_at: Plant intake instant, timezone-aware ISO 8601.
            received_pounds: Plant-scale whole pounds, integer at least 0.
            temperature_f: Plant bay temperature in degrees Fahrenheit with at most one decimal.
            seal_observed_id: Non-empty seal identifier observed at the bay.
            seal_intact: True only when the observed seal is intact and matches the receipt seal.
            tanker_id: Tanker observed at the bay; must resolve to a TANKER row.
            driver_id: Driver observed at the bay; must resolve to a DRIVER row.
            silo_id: Receiving silo or line; must resolve to a SILO row.

        Returns:
            The new RECORDED intake row with its intake_id, revision 1 and every recorded measurement,
            or a refusal object carrying an error code and message.
        """
        try:
            receipt_id = _nonempty_str(receipt_id, "receipt_id")
            receipt_version = _int_at_least(receipt_version, "receipt_version", 1)
            received_pounds = _int_at_least(received_pounds, "received_pounds", 0)
            temperature_f = _one_decimal(temperature_f, "temperature_f")
            seal_observed_id = _nonempty_str(seal_observed_id, "seal_observed_id")
            seal_intact = _bool_value(seal_intact, "seal_intact")
            self._require_ref(tanker_id, "TANKER", "tanker_id")
            self._require_ref(driver_id, "DRIVER", "driver_id")
            self._require_ref(silo_id, "SILO", "silo_id")
            received_moment = _parse_instant(received_at, "received_at")
            receipt = self.config.delivery_receipts.get(_vkey(receipt_id, receipt_version))
            if receipt is None:
                raise _Refusal(
                    "RECEIPT_VERSION_NOT_FOUND",
                    f"delivery receipt {receipt_id!r} version {receipt_version} has not been imported; import the hauler "
                    f"wire first.",
                    "receipt_version",
                )
            if not receipt.is_current:
                raise _Refusal(
                    "RECEIPT_VERSION_NOT_CURRENT",
                    f"delivery receipt {receipt_id!r} version {receipt_version} is not the current version; record intake "
                    f"against the current non-VOID version.",
                    "receipt_version",
                )
            if receipt.receipt_status not in ("DELIVERED", "CORRECTED"):
                raise _Refusal(
                    "RECEIPT_NOT_DELIVERED",
                    f"delivery receipt {receipt_id!r} version {receipt_version} is {receipt.receipt_status}; intake requires "
                    f"DELIVERED or CORRECTED custody evidence.",
                    "receipt_version",
                )
            if receipt.plant_id != PLANT_ID:
                raise _Refusal(
                    "PLANT_MISMATCH", f"delivery receipt {receipt_id!r} is addressed to {receipt.plant_id!r}.", "receipt_id"
                )
            if received_moment < _parse_instant(receipt.delivered_at, "delivered_at"):
                raise _Refusal(
                    "INTAKE_BEFORE_DELIVERY",
                    f"received_at {received_at} precedes the receipt delivered_at {receipt.delivered_at}.",
                    "received_at",
                )
            if received_moment > self._now_dt():
                raise _Refusal(
                    "FUTURE_INTAKE", f"received_at {received_at} is later than current_time {self._now()}.", "received_at"
                )
            if self._current_intake(receipt_id, receipt_version) is not None:
                raise _Refusal(
                    "INTAKE_EXISTS",
                    f"delivery receipt {receipt_id!r} version {receipt_version} already has a current RECORDED intake row; "
                    f"correct or void that row instead.",
                    "receipt_id",
                )
            intake_id, next_seq = self._peek_id("IN", "intake_seq", set(self.config.intake_records.keys()))
            row = IntakeRecord(
                intake_id=intake_id,
                receipt_id=receipt_id,
                receipt_version=receipt_version,
                plant_id=PLANT_ID,
                received_at=received_at,
                received_pounds=received_pounds,
                temperature_f=temperature_f,
                seal_observed_id=seal_observed_id,
                seal_intact=seal_intact,
                tanker_id=tanker_id,
                driver_id=driver_id,
                silo_id=silo_id,
                intake_status="RECORDED",
                revision=1,
                predecessor_intake_id=None,
                superseded_by_intake_id=None,
                recorded_at=self._now(),
                voided_at=None,
            )
            self.config.intake_records[intake_id] = row
            self.config.intake_seq = next_seq
            return self._intake_full(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_intake_record(
        self,
        intake_id: str,
        received_pounds: Optional[int] = None,
        temperature_f: Optional[float] = None,
        seal_observed_id: Optional[str] = None,
        seal_intact: Optional[bool] = None,
        silo_id: Optional[str] = None,
    ) -> dict:
        """Correct measured values on the current dock intake row, keeping the prior row as history.

        The intake row must be the current RECORDED row and at least one different value must be
        supplied. A new row is created with revision plus one and a predecessor link while the prior row
        becomes SUPERSEDED. Receipt identity, received_at, tanker and driver cannot change here: a wrong
        receipt, tanker or driver requires void_intake_record and a fresh intake record. Already exported
        intake reports are never rewritten.

        Args:
            intake_id: Current RECORDED intake row to correct.
            received_pounds: Corrected plant-scale whole pounds, integer at least 0.
            temperature_f: Corrected bay temperature in degrees Fahrenheit with at most one decimal.
            seal_observed_id: Corrected observed seal identifier.
            seal_intact: Corrected seal-intact observation.
            silo_id: Corrected receiving silo or line; must resolve to a SILO row.

        Returns:
            The replacement intake row with its new intake_id, revision, predecessor_intake_id and the
            full measurement set, or a refusal object carrying an error code and message.
        """
        try:
            intake_id = _nonempty_str(intake_id, "intake_id")
            prior = self.config.intake_records.get(intake_id)
            if prior is None:
                raise _Refusal(
                    "INTAKE_NOT_FOUND",
                    f"intake row {intake_id!r} does not exist; use list_intake_records to discover current rows.",
                    "intake_id",
                )
            if prior.intake_status != "RECORDED":
                raise _Refusal(
                    "INTAKE_NOT_CURRENT",
                    f"intake row {intake_id!r} is {prior.intake_status}; only a current RECORDED row can be corrected.",
                    "intake_id",
                )
            updates: Dict[str, object] = {}
            if received_pounds is not None:
                updates["received_pounds"] = _int_at_least(received_pounds, "received_pounds", 0)
            if temperature_f is not None:
                updates["temperature_f"] = _one_decimal(temperature_f, "temperature_f")
            if seal_observed_id is not None:
                updates["seal_observed_id"] = _nonempty_str(seal_observed_id, "seal_observed_id")
            if seal_intact is not None:
                updates["seal_intact"] = _bool_value(seal_intact, "seal_intact")
            if silo_id is not None:
                updates["silo_id"] = self._require_ref(silo_id, "SILO", "silo_id")
            if not updates:
                raise _Refusal(
                    "MISSING_UPDATE",
                    "supply at least one of received_pounds, temperature_f, seal_observed_id, seal_intact or silo_id.",
                    None,
                )
            changed = {key: value for key, value in updates.items() if getattr(prior, key) != value}
            if not changed:
                raise _Refusal(
                    "NO_CHANGE",
                    f"intake row {intake_id!r} already holds the supplied values; nothing was changed.",
                    None,
                )
            values = {
                "receipt_id": prior.receipt_id,
                "receipt_version": prior.receipt_version,
                "plant_id": prior.plant_id,
                "received_at": prior.received_at,
                "received_pounds": prior.received_pounds,
                "temperature_f": prior.temperature_f,
                "seal_observed_id": prior.seal_observed_id,
                "seal_intact": prior.seal_intact,
                "tanker_id": prior.tanker_id,
                "driver_id": prior.driver_id,
                "silo_id": prior.silo_id,
            }
            values.update(changed)
            new_id, next_seq = self._peek_id("IN", "intake_seq", set(self.config.intake_records.keys()))
            row = IntakeRecord(
                intake_id=new_id,
                receipt_id=str(values["receipt_id"]),
                receipt_version=int(values["receipt_version"]),  # type: ignore[arg-type]
                plant_id=str(values["plant_id"]),
                received_at=str(values["received_at"]),
                received_pounds=int(values["received_pounds"]),  # type: ignore[arg-type]
                temperature_f=float(values["temperature_f"]),  # type: ignore[arg-type]
                seal_observed_id=str(values["seal_observed_id"]),
                seal_intact=bool(values["seal_intact"]),
                tanker_id=str(values["tanker_id"]),
                driver_id=str(values["driver_id"]),
                silo_id=str(values["silo_id"]),
                intake_status="RECORDED",
                revision=prior.revision + 1,
                predecessor_intake_id=prior.intake_id,
                superseded_by_intake_id=None,
                recorded_at=self._now(),
                voided_at=None,
            )
            prior.intake_status = "SUPERSEDED"
            prior.superseded_by_intake_id = new_id
            self.config.intake_records[new_id] = row
            self.config.intake_seq = next_seq
            return self._intake_full(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_intake_record(self, intake_id: str) -> dict:
        """Retire a current dock intake row so a correct record can be created for the receipt version.

        Every measured value is retained for audit and nothing is deleted; the row becomes VOID with a
        voided_at stamp. Already exported intake reports are not rewritten or voided here: if a report
        cited the wrong identity, void it through export_intake_report.

        Args:
            intake_id: Current RECORDED intake row to retire.

        Returns:
            The voided intake row with intake_status VOID and voided_at set, or a refusal object carrying
            an error code and message.
        """
        try:
            intake_id = _nonempty_str(intake_id, "intake_id")
            row = self.config.intake_records.get(intake_id)
            if row is None:
                raise _Refusal(
                    "INTAKE_NOT_FOUND",
                    f"intake row {intake_id!r} does not exist; use list_intake_records to discover current rows.",
                    "intake_id",
                )
            if row.intake_status != "RECORDED":
                raise _Refusal(
                    "INTAKE_NOT_CURRENT",
                    f"intake row {intake_id!r} is already {row.intake_status}; only a current RECORDED row can be voided.",
                    "intake_id",
                )
            row.intake_status = "VOID"
            row.voided_at = self._now()
            return self._intake_full(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_sample_order(
        self,
        order_status: Literal["SUBMITTED", "CORRECTED", "CANCELLED"],
        sample_order_id: Optional[str] = None,
        delivery_receipt_id: Optional[str] = None,
        delivery_receipt_version: Optional[int] = None,
        sample_type: Optional[Literal["RAW_MILK", "SILO_COMPOSITE"]] = None,
        sample_count: Optional[int] = None,
        collected_at: Optional[DATETIME_STR] = None,
        requested_tests: Optional[List[str]] = None,
        priority: Optional[Literal["ROUTINE", "PRIORITY"]] = None,
    ) -> dict:
        """Produce the ConestogaCreamery to KeystoneMilkLab sample-order wire for a new, corrected or cancelled order.

        SUBMITTED creates a new sample_order_id at version 1 and requires delivery_receipt_id,
        delivery_receipt_version, sample_type, sample_count, collected_at, requested_tests and priority;
        the named receipt version must be current at this plant with no other active order. CORRECTED
        requires sample_order_id plus at least one changed sample_type, sample_count, requested_tests or
        priority and keeps the sampled receipt identity and collected_at. CANCELLED is terminal and ends
        the business ID; a terminal order accepts no later version.

        Args:
            order_status: SUBMITTED for a new order, CORRECTED for a changed order, CANCELLED to end it.
            sample_order_id: Required for CORRECTED and CANCELLED; omit for SUBMITTED.
            delivery_receipt_id: Required for SUBMITTED; omit for CORRECTED and CANCELLED.
            delivery_receipt_version: Required for SUBMITTED; omit for CORRECTED and CANCELLED.
            sample_type: RAW_MILK or SILO_COMPOSITE; required for SUBMITTED.
            sample_count: Integer number of samples at least 1; required for SUBMITTED.
            collected_at: Collection instant, timezone-aware ISO 8601, at or after delivered_at and not later than current_time; required for SUBMITTED.
            requested_tests: Non-empty unique list of SCC, BUTTERFAT, PROTEIN, ANTIBIOTIC; required for SUBMITTED.
            priority: ROUTINE or PRIORITY; required for SUBMITTED.

        Returns:
            Exactly the exported sample-order wire object with sample_order_id, version, order_status and
            the sampled load and test plan, or a refusal object carrying an error code and message.
        """
        try:
            order_status = _enum(order_status, "order_status", ORDER_STATUSES)
            for field, value in (
                ("sample_order_id", sample_order_id),
                ("delivery_receipt_id", delivery_receipt_id),
                ("collected_at", collected_at),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_TYPE", f"{field} must be a string; received {value!r}.", field)
            for field, value in (("delivery_receipt_version", delivery_receipt_version), ("sample_count", sample_count)):
                if value is not None and not _is_int(value):
                    raise _Refusal("INVALID_TYPE", f"{field} must be a whole number; received {value!r}.", field)
            if sample_type is not None:
                sample_type = _enum(sample_type, "sample_type", SAMPLE_TYPES)
            if priority is not None:
                priority = _enum(priority, "priority", PRIORITIES)
            tests: Optional[List[str]] = None
            if requested_tests is not None:
                tests = self._validate_tests(requested_tests)

            if order_status == "SUBMITTED":
                if sample_order_id is not None:
                    raise _Refusal(
                        "UNEXPECTED_PARAMETER",
                        "sample_order_id must be omitted for order_status SUBMITTED; a new business ID is allocated.",
                        "sample_order_id",
                    )
                missing = [
                    field
                    for field, value in (
                        ("delivery_receipt_id", delivery_receipt_id),
                        ("delivery_receipt_version", delivery_receipt_version),
                        ("sample_type", sample_type),
                        ("sample_count", sample_count),
                        ("collected_at", collected_at),
                        ("requested_tests", tests),
                        ("priority", priority),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "MISSING_PARAMETER",
                        f"order_status SUBMITTED requires {', '.join(missing)}.",
                        missing[0],
                    )
                receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
                receipt_version = _int_at_least(delivery_receipt_version, "delivery_receipt_version", 1)
                sample_count = _int_at_least(sample_count, "sample_count", 1)
                collected_moment = _parse_instant(collected_at, "collected_at")
                receipt = self.config.delivery_receipts.get(_vkey(receipt_id, receipt_version))
                if receipt is None:
                    raise _Refusal(
                        "RECEIPT_VERSION_NOT_FOUND",
                        f"delivery receipt {receipt_id!r} version {receipt_version} has not been imported.",
                        "delivery_receipt_id",
                    )
                if not receipt.is_current or receipt.receipt_status not in ("DELIVERED", "CORRECTED"):
                    raise _Refusal(
                        "RECEIPT_VERSION_NOT_CURRENT",
                        f"delivery receipt {receipt_id!r} version {receipt_version} is not the current delivered version; "
                        f"sample the current DELIVERED or CORRECTED version.",
                        "delivery_receipt_version",
                    )
                if receipt.plant_id != PLANT_ID:
                    raise _Refusal(
                        "PLANT_MISMATCH",
                        f"delivery receipt {receipt_id!r} is addressed to {receipt.plant_id!r}, not {PLANT_ID}.",
                        "delivery_receipt_id",
                    )
                if self._active_orders_for(receipt_id, receipt_version):
                    raise _Refusal(
                        "ORDER_EXISTS",
                        f"delivery receipt {receipt_id!r} version {receipt_version} already has an active sample order; "
                        f"correct or cancel that order instead of opening a second one.",
                        "delivery_receipt_id",
                    )
                if collected_moment < _parse_instant(receipt.delivered_at, "delivered_at"):
                    raise _Refusal(
                        "COLLECTION_BEFORE_DELIVERY",
                        f"collected_at {collected_at} precedes the receipt delivered_at {receipt.delivered_at}.",
                        "collected_at",
                    )
                if collected_moment > self._now_dt():
                    raise _Refusal(
                        "FUTURE_COLLECTION",
                        f"collected_at {collected_at} is later than current_time {self._now()}.",
                        "collected_at",
                    )
                new_id, next_seq = self._peek_id(
                    "SO", "sample_order_seq", {row.sample_order_id for row in self.config.sample_orders.values()}
                )
                row = SampleOrderVersion(
                    sample_order_id=new_id,
                    version=1,
                    creamery_id=PLANT_ID,
                    lab_id=LAB_ID,
                    delivery_receipt_id=receipt_id,
                    delivery_receipt_version=receipt_version,
                    farm_id=receipt.farm_id,
                    sample_type=sample_type,  # type: ignore[arg-type]
                    sample_count=sample_count,
                    collected_at=collected_at,  # type: ignore[arg-type]
                    requested_tests=tests or [],
                    priority=priority,  # type: ignore[arg-type]
                    order_status="SUBMITTED",
                    submitted_at=self._now(),
                    predecessor_version=None,
                    is_current=True,
                    is_terminal=False,
                )
                self.config.sample_orders[_vkey(new_id, 1)] = row
                self.config.sample_order_seq = next_seq
                return self._sample_wire(row)

            sample_order_id = _nonempty_str(sample_order_id, "sample_order_id")
            if delivery_receipt_id is not None or delivery_receipt_version is not None or collected_at is not None:
                raise _Refusal(
                    "UNEXPECTED_PARAMETER",
                    f"order_status {order_status} keeps the sampled receipt identity and collected_at; omit "
                    f"delivery_receipt_id, delivery_receipt_version and collected_at.",
                    "delivery_receipt_id",
                )
            existing = self._versions(self.config.sample_orders, sample_order_id, "sample_order_id")
            if not existing:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    f"sample order {sample_order_id!r} does not exist; use list_sample_orders to discover exported orders.",
                    "sample_order_id",
                )
            latest = existing[-1]
            if latest.is_terminal:  # type: ignore[union-attr]
                raise _Refusal(
                    "ORDER_TERMINAL",
                    f"sample order {sample_order_id!r} ended with a terminal CANCELLED version; no later version may be "
                    f"created.",
                    "sample_order_id",
                )
            new_version = latest.version + 1  # type: ignore[union-attr]
            new_type = sample_type if sample_type is not None else latest.sample_type  # type: ignore[union-attr]
            new_count = (
                _int_at_least(sample_count, "sample_count", 1) if sample_count is not None else latest.sample_count  # type: ignore[union-attr]
            )
            new_tests = tests if tests is not None else list(latest.requested_tests)  # type: ignore[union-attr]
            new_priority = priority if priority is not None else latest.priority  # type: ignore[union-attr]

            if order_status == "CORRECTED":
                if (
                    new_type == latest.sample_type  # type: ignore[union-attr]
                    and new_count == latest.sample_count  # type: ignore[union-attr]
                    and new_tests == list(latest.requested_tests)  # type: ignore[union-attr]
                    and new_priority == latest.priority  # type: ignore[union-attr]
                ):
                    raise _Refusal(
                        "NO_CHANGE",
                        f"sample order {sample_order_id!r} already holds the supplied sample plan; supply at least one "
                        f"changed sample_type, sample_count, requested_tests or priority.",
                        None,
                    )
            else:
                if any(
                    value is not None
                    for value in (sample_type, sample_count, tests, priority)
                ):
                    raise _Refusal(
                        "UNEXPECTED_PARAMETER",
                        f"order_status CANCELLED accepts only sample_order_id; the latest wire values are copied.",
                        "order_status",
                    )

            row = SampleOrderVersion(
                sample_order_id=sample_order_id,
                version=new_version,
                creamery_id=PLANT_ID,
                lab_id=LAB_ID,
                delivery_receipt_id=latest.delivery_receipt_id,  # type: ignore[union-attr]
                delivery_receipt_version=latest.delivery_receipt_version,  # type: ignore[union-attr]
                farm_id=latest.farm_id,  # type: ignore[union-attr]
                sample_type=new_type,
                sample_count=new_count,
                collected_at=latest.collected_at,  # type: ignore[union-attr]
                requested_tests=new_tests,
                priority=new_priority,
                order_status=order_status,
                submitted_at=self._now(),
                predecessor_version=latest.version,  # type: ignore[union-attr]
                is_current=order_status == "CORRECTED",
                is_terminal=order_status == "CANCELLED",
            )
            for prior in existing:
                prior.is_current = False  # type: ignore[union-attr]
            self.config.sample_orders[_vkey(sample_order_id, new_version)] = row
            return self._sample_wire(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        delivery_receipt_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List creamery sample-order versions exported to KeystoneMilkLab.

        Filters combine with AND and every wire value is returned with submitted_at,
        predecessor_version, is_current and is_terminal so corrected and cancelled history stays
        readable.

        Args:
            sample_order_id: Exact sample-order business ID filter.
            delivery_receipt_id: Exact delivery receipt business ID filter.
            farm_id: Exact farm reference filter.
            include_history: True returns every stored version; false returns only is_current rows.

        Returns:
            An object with a sample_orders array ordered by sample_order_id then version ascending and a
            count; an unmatched filter returns an empty array rather than an error.
        """
        try:
            if sample_order_id is not None:
                sample_order_id = _nonempty_str(sample_order_id, "sample_order_id")
            if delivery_receipt_id is not None:
                delivery_receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
            if farm_id is not None:
                farm_id = _nonempty_str(farm_id, "farm_id")
            rows = list(self.config.sample_orders.values())
            if sample_order_id is not None:
                rows = [row for row in rows if row.sample_order_id == sample_order_id]
            if delivery_receipt_id is not None:
                rows = [row for row in rows if row.delivery_receipt_id == delivery_receipt_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if not include_history:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.sample_order_id, row.version))
            return {"sample_orders": [self._sample_full(row) for row in rows], "count": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    # ---------------------------------------------------------------- analytical evidence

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
        tested_at: DATETIME_STR,
        somatic_cell_count: int,
        butterfat_pct: float,
        protein_pct: float,
        antibiotic_residue: Literal["NEGATIVE", "POSITIVE", "INCONCLUSIVE"],
        result_status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Import a KeystoneMilkLab result wire version as analytical evidence for a creamery sample order.

        The referenced sample_order_id and sample_order_version must be an exported order version whose
        business is not terminal CANCELLED, and its delivery receipt id, version and farm must match the
        result. A new lab_result_id starts at version 1 with status FINAL; later versions must be exactly
        the latest version plus one with status CORRECTED or VOID and must keep the sample, load and
        tested_at identity unchanged. Laboratory values are stored verbatim and never edited here; exact
        duplicates and any version after a terminal VOID are refused with no write.

        Args:
            lab_result_id: Laboratory business ID; corrections keep it.
            version: 1 for a new result, otherwise exactly the latest stored version plus one.
            sample_order_id: Creamery sample order ID this result answers.
            sample_order_version: Exact exported sample order version tested.
            sample_id: Laboratory-assigned sample identifier.
            farm_id: Farm reference that must match the sample order.
            creamery_id: Must be PLANT-CON-01.
            delivery_receipt_id: Delivery receipt business ID that must match the sample order.
            delivery_receipt_version: Delivery receipt version that must match the sample order.
            lab_id: Must be LAB-KEY-01.
            tested_at: Testing instant, timezone-aware ISO 8601, at or after collected_at and not later than current_time.
            somatic_cell_count: Integer cells/mL, at least 0.
            butterfat_pct: Butterfat percentage 0-100 with at most two decimals.
            protein_pct: Protein percentage 0-100 with at most two decimals.
            antibiotic_residue: NEGATIVE, POSITIVE or INCONCLUSIVE.
            result_status: FINAL for a new result, otherwise CORRECTED or VOID.

        Returns:
            The stored version with every wire key plus received_at, predecessor_version, is_current and
            is_terminal, or a refusal object carrying an error code and message.
        """
        try:
            lab_result_id = _nonempty_str(lab_result_id, "lab_result_id")
            version = _int_at_least(version, "version", 1)
            sample_order_id = _nonempty_str(sample_order_id, "sample_order_id")
            sample_order_version = _int_at_least(sample_order_version, "sample_order_version", 1)
            sample_id = _nonempty_str(sample_id, "sample_id")
            farm_id = _nonempty_str(farm_id, "farm_id")
            creamery_id = _nonempty_str(creamery_id, "creamery_id")
            delivery_receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
            delivery_receipt_version = _int_at_least(delivery_receipt_version, "delivery_receipt_version", 1)
            lab_id = _nonempty_str(lab_id, "lab_id")
            antibiotic_residue = _enum(antibiotic_residue, "antibiotic_residue", RESIDUES)
            result_status = _enum(result_status, "result_status", RESULT_STATUSES)
            if creamery_id != PLANT_ID:
                raise _Refusal(
                    "CREAMERY_MISMATCH",
                    f"creamery_id must be {PLANT_ID}; received {creamery_id!r}.",
                    "creamery_id",
                )
            if lab_id != LAB_ID:
                raise _Refusal("LAB_MISMATCH", f"lab_id must be {LAB_ID}; received {lab_id!r}.", "lab_id")
            tested_moment = _parse_instant(tested_at, "tested_at")
            if tested_moment > self._now_dt():
                raise _Refusal(
                    "FUTURE_TEST", f"tested_at {tested_at} is later than current_time {self._now()}.", "tested_at"
                )
            somatic_cell_count = _int_at_least(somatic_cell_count, "somatic_cell_count", 0)
            butterfat_pct = _two_decimal_pct(butterfat_pct, "butterfat_pct")
            protein_pct = _two_decimal_pct(protein_pct, "protein_pct")
            order = self.config.sample_orders.get(_vkey(sample_order_id, sample_order_version))
            if order is None:
                raise _Refusal(
                    "SAMPLE_ORDER_NOT_FOUND",
                    f"sample order {sample_order_id!r} version {sample_order_version} is not an exported order version.",
                    "sample_order_id",
                )
            if order.order_status == "CANCELLED":
                raise _Refusal(
                    "SAMPLE_ORDER_CANCELLED",
                    f"sample order {sample_order_id!r} version {sample_order_version} is CANCELLED and cannot carry a "
                    f"result.",
                    "sample_order_id",
                )
            business = self._versions(self.config.sample_orders, sample_order_id, "sample_order_id")[-1]
            if business.is_terminal:  # type: ignore[union-attr]
                raise _Refusal(
                    "SAMPLE_ORDER_CANCELLED",
                    f"sample order {sample_order_id!r} ended with a terminal CANCELLED version; no result can answer it.",
                    "sample_order_id",
                )
            if (
                delivery_receipt_id != order.delivery_receipt_id
                or delivery_receipt_version != order.delivery_receipt_version
            ):
                raise _Refusal(
                    "RECEIPT_MISMATCH",
                    f"delivery_receipt_id/version must match sample order {sample_order_id!r} version "
                    f"{sample_order_version}: {order.delivery_receipt_id}/{order.delivery_receipt_version}.",
                    "delivery_receipt_id",
                )
            if farm_id != order.farm_id:
                raise _Refusal(
                    "FARM_MISMATCH",
                    f"farm_id must match sample order {sample_order_id!r} version {sample_order_version}: {order.farm_id}.",
                    "farm_id",
                )
            if tested_moment < _parse_instant(order.collected_at, "collected_at"):
                raise _Refusal(
                    "TEST_BEFORE_COLLECTION",
                    f"tested_at {tested_at} precedes the order collected_at {order.collected_at}.",
                    "tested_at",
                )

            existing = self._versions(self.config.lab_results, lab_result_id, "lab_result_id")
            predecessor_version: Optional[int] = None
            if not existing:
                if version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE",
                        f"lab_result_id {lab_result_id!r} has no stored version, so version must be 1; received {version}.",
                        "version",
                    )
                if result_status != "FINAL":
                    raise _Refusal(
                        "STATUS_SEQUENCE",
                        f"a new lab_result_id must start with result_status FINAL; received {result_status}.",
                        "result_status",
                    )
            else:
                latest = existing[-1]
                if latest.is_terminal:  # type: ignore[union-attr]
                    raise _Refusal(
                        "RESULT_TERMINAL",
                        f"lab result {lab_result_id!r} ended with a terminal VOID at version "
                        f"{latest.version}; no later version may be created.",  # type: ignore[union-attr]
                        "lab_result_id",
                    )
                identity_matches = (
                    latest.sample_order_id == sample_order_id  # type: ignore[union-attr]
                    and latest.sample_order_version == sample_order_version  # type: ignore[union-attr]
                    and latest.sample_id == sample_id  # type: ignore[union-attr]
                    and latest.farm_id == farm_id  # type: ignore[union-attr]
                    and latest.creamery_id == creamery_id  # type: ignore[union-attr]
                    and latest.delivery_receipt_id == delivery_receipt_id  # type: ignore[union-attr]
                    and latest.delivery_receipt_version == delivery_receipt_version  # type: ignore[union-attr]
                    and latest.lab_id == lab_id  # type: ignore[union-attr]
                    and _instant_or_none(latest.tested_at) == tested_moment  # type: ignore[union-attr]
                )
                if version == latest.version:  # type: ignore[union-attr]
                    same = (
                        identity_matches
                        and latest.somatic_cell_count == somatic_cell_count  # type: ignore[union-attr]
                        and float(latest.butterfat_pct) == butterfat_pct  # type: ignore[union-attr]
                        and float(latest.protein_pct) == protein_pct  # type: ignore[union-attr]
                        and latest.antibiotic_residue == antibiotic_residue  # type: ignore[union-attr]
                        and latest.result_status == result_status  # type: ignore[union-attr]
                    )
                    if same:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"lab result {lab_result_id!r} version {version} is already stored with identical values; "
                            f"nothing was written.",
                            "version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"lab result {lab_result_id!r} version {version} is already stored with different values; "
                        f"a change requires version {latest.version + 1}.",  # type: ignore[union-attr]
                        "version",
                    )
                if version < latest.version:  # type: ignore[union-attr]
                    raise _Refusal(
                        "STALE_VERSION",
                        f"lab result {lab_result_id!r} version {version} is older than the stored version "
                        f"{latest.version}; use version {latest.version + 1}.",  # type: ignore[union-attr]
                        "version",
                    )
                if version != latest.version + 1:  # type: ignore[union-attr]
                    raise _Refusal(
                        "VERSION_SEQUENCE",
                        f"lab result {lab_result_id!r} must be version {latest.version + 1}; received {version}.",  # type: ignore[union-attr]
                        "version",
                    )
                if result_status not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "STATUS_SEQUENCE",
                        f"a later version of lab result {lab_result_id!r} must be CORRECTED or VOID; received "
                        f"{result_status}.",
                        "result_status",
                    )
                if not identity_matches:
                    raise _Refusal(
                        "IDENTITY_CHANGED",
                        f"a correction of lab result {lab_result_id!r} must keep sample_order_id, sample_order_version, "
                        f"sample_id, farm_id, creamery_id, delivery_receipt_id, delivery_receipt_version, lab_id and "
                        f"tested_at identical to version {latest.version}; only analyte values, antibiotic_residue and "
                        f"result_status may change.",  # type: ignore[union-attr]
                        "lab_result_id",
                    )
                predecessor_version = latest.version  # type: ignore[union-attr]

            row = LabResultVersion(
                lab_result_id=lab_result_id,
                version=version,
                sample_order_id=sample_order_id,
                sample_order_version=sample_order_version,
                sample_id=sample_id,
                farm_id=farm_id,
                creamery_id=creamery_id,
                delivery_receipt_id=delivery_receipt_id,
                delivery_receipt_version=delivery_receipt_version,
                lab_id=lab_id,
                tested_at=tested_at,
                somatic_cell_count=somatic_cell_count,
                butterfat_pct=butterfat_pct,
                protein_pct=protein_pct,
                antibiotic_residue=antibiotic_residue,  # type: ignore[arg-type]
                result_status=result_status,  # type: ignore[arg-type]
                received_at=self._now(),
                predecessor_version=predecessor_version,
                is_current=result_status != "VOID",
                is_terminal=result_status == "VOID",
            )
            for prior in existing:
                prior.is_current = False  # type: ignore[union-attr]
            self.config.lab_results[_vkey(lab_result_id, version)] = row
            return self._lab_full(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        delivery_receipt_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List laboratory result versions received from KeystoneMilkLab.

        Filters combine with AND and every wire value is returned with received_at,
        predecessor_version, is_current and is_terminal so FINAL, CORRECTED and VOID history stays
        readable.

        Args:
            lab_result_id: Exact laboratory result business ID filter.
            sample_order_id: Exact sample-order business ID filter.
            delivery_receipt_id: Exact delivery receipt business ID filter.
            farm_id: Exact farm reference filter.
            include_history: True returns every stored version; false returns only is_current rows.

        Returns:
            An object with a lab_results array ordered by lab_result_id then version ascending and a
            count; an unmatched filter returns an empty array rather than an error.
        """
        try:
            if lab_result_id is not None:
                lab_result_id = _nonempty_str(lab_result_id, "lab_result_id")
            if sample_order_id is not None:
                sample_order_id = _nonempty_str(sample_order_id, "sample_order_id")
            if delivery_receipt_id is not None:
                delivery_receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
            if farm_id is not None:
                farm_id = _nonempty_str(farm_id, "farm_id")
            rows = list(self.config.lab_results.values())
            if lab_result_id is not None:
                rows = [row for row in rows if row.lab_result_id == lab_result_id]
            if sample_order_id is not None:
                rows = [row for row in rows if row.sample_order_id == sample_order_id]
            if delivery_receipt_id is not None:
                rows = [row for row in rows if row.delivery_receipt_id == delivery_receipt_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if not include_history:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.lab_result_id, row.version))
            return {"lab_results": [self._lab_full(row) for row in rows], "count": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    # ---------------------------------------------------------------- decision and outflow

    @tool
    def export_intake_report(
        self,
        report_status: Literal["FINAL", "CORRECTED", "VOID"],
        intake_report_id: Optional[str] = None,
        delivery_receipt_id: Optional[str] = None,
        delivery_receipt_version: Optional[int] = None,
        acceptance_status: Optional[Literal["ACCEPTED", "HELD", "REJECTED"]] = None,
        hold_reason: Optional[
            Literal["ANTIBIOTIC_RESIDUE", "TEMPERATURE_EXCURSION", "SEAL_TAMPER", "OTHER"]
        ] = None,
    ) -> dict:
        """Export a creamery intake report to PennsylvaniaMilkSanitation and PequeaMilkCooperative.

        FINAL creates a new intake_report_id at version 1 and requires delivery_receipt_id and
        delivery_receipt_version for a current delivered receipt version that has a current RECORDED
        intake record, a single active sample order and a current non-VOID lab result for that order
        current version; no current report may already exist for it. CORRECTED adds a version under the
        same ID citing the current evidence and keeps the receipt identity and received_at, but is refused with
        RECEIPT_VOID once the receipt business has no current non-VOID version (the report may then only be
        voided and a new intake_report_id issued after a new receipt ID arrives); VOID is terminal. Every
        version is delivered to both REG-PA-01 and COOP-PEQ-01 in the same call.
        accepted_pounds is derived as received_pounds for ACCEPTED and 0 for HELD or REJECTED, and
        hold_reason is null only for ACCEPTED. A POSITIVE residue requires REJECTED with
        ANTIBIOTIC_RESIDUE, INCONCLUSIVE requires HELD with ANTIBIOTIC_RESIDUE, a broken or mismatched
        seal requires HELD with SEAL_TAMPER, and a temperature above the receiving limit requires HELD or
        REJECTED with TEMPERATURE_EXCURSION; SCC, butterfat and protein never constrain acceptance.

        Args:
            report_status: FINAL for a new report, CORRECTED for a changed report, VOID to end it.
            intake_report_id: Required for CORRECTED and VOID; omit for FINAL.
            delivery_receipt_id: Required for FINAL; omit for CORRECTED and VOID.
            delivery_receipt_version: Required for FINAL; omit for CORRECTED and VOID.
            acceptance_status: ACCEPTED, HELD or REJECTED; required for FINAL and CORRECTED, omit for VOID.
            hold_reason: Null only for ACCEPTED, otherwise ANTIBIOTIC_RESIDUE, TEMPERATURE_EXCURSION, SEAL_TAMPER or OTHER; required for FINAL and CORRECTED, omit for VOID.

        Returns:
            Exactly the exported intake-report wire object with intake_report_id, version, report_status,
            the cited receipt and lab evidence, received and accepted pounds and the decision, or a
            refusal object carrying an error code and message.
        """
        try:
            report_status = _enum(report_status, "report_status", REPORT_STATUSES)
            if intake_report_id is not None and not isinstance(intake_report_id, str):
                raise _Refusal("INVALID_TYPE", "intake_report_id must be a string.", "intake_report_id")
            if delivery_receipt_id is not None and not isinstance(delivery_receipt_id, str):
                raise _Refusal("INVALID_TYPE", "delivery_receipt_id must be a string.", "delivery_receipt_id")
            if delivery_receipt_version is not None and not _is_int(delivery_receipt_version):
                raise _Refusal("INVALID_TYPE", "delivery_receipt_version must be a whole number.", "delivery_receipt_version")
            if acceptance_status is not None:
                acceptance_status = _enum(acceptance_status, "acceptance_status", ACCEPTANCE_STATUSES)
            if hold_reason is not None:
                hold_reason = _enum(hold_reason, "hold_reason", HOLD_REASONS)

            if report_status == "FINAL":
                if intake_report_id is not None:
                    raise _Refusal(
                        "UNEXPECTED_PARAMETER",
                        "intake_report_id must be omitted for report_status FINAL; a new business ID is allocated.",
                        "intake_report_id",
                    )
                missing = [
                    field
                    for field, value in (
                        ("delivery_receipt_id", delivery_receipt_id),
                        ("delivery_receipt_version", delivery_receipt_version),
                        ("acceptance_status", acceptance_status),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "MISSING_PARAMETER", f"report_status FINAL requires {', '.join(missing)}.", missing[0]
                    )
                receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
                receipt_version = _int_at_least(delivery_receipt_version, "delivery_receipt_version", 1)
                receipt = self.config.delivery_receipts.get(_vkey(receipt_id, receipt_version))
                if receipt is None:
                    raise _Refusal(
                        "RECEIPT_VERSION_NOT_FOUND",
                        f"delivery receipt {receipt_id!r} version {receipt_version} has not been imported.",
                        "delivery_receipt_id",
                    )
                if not receipt.is_current:
                    raise _Refusal(
                        "RECEIPT_VERSION_NOT_CURRENT",
                        f"delivery receipt {receipt_id!r} version {receipt_version} is not the current version; report "
                        f"against the current non-VOID version.",
                        "delivery_receipt_version",
                    )
                if receipt.receipt_status == "VOID":
                    raise _Refusal(
                        "RECEIPT_VOID", f"delivery receipt {receipt_id!r} version {receipt_version} is VOID.", "receipt_id"
                    )
                if receipt.plant_id != PLANT_ID:
                    raise _Refusal(
                        "PLANT_MISMATCH",
                        f"delivery receipt {receipt_id!r} is addressed to {receipt.plant_id!r}, not {PLANT_ID}.",
                        "delivery_receipt_id",
                    )
                intake = self._current_intake(receipt_id, receipt_version)
                if intake is None:
                    raise _Refusal(
                        "NO_CURRENT_INTAKE",
                        f"delivery receipt {receipt_id!r} version {receipt_version} has no current RECORDED intake row; "
                        f"record dock intake first.",
                        "delivery_receipt_id",
                    )
                orders = self._active_orders_for(receipt_id, receipt_version)
                if not orders:
                    raise _Refusal(
                        "NO_ACTIVE_SAMPLE_ORDER",
                        f"delivery receipt {receipt_id!r} version {receipt_version} has no active sample order; export a "
                        f"sample order to {LAB_ID} first.",
                        "delivery_receipt_id",
                    )
                if len(orders) > 1:
                    raise _Refusal(
                        "AMBIGUOUS_SAMPLE_ORDER",
                        f"delivery receipt {receipt_id!r} version {receipt_version} has {len(orders)} active sample "
                        f"orders; exactly one may support a decision.",
                        "delivery_receipt_id",
                    )
                order = orders[0]
                lab = self._current_lab_for_order(order)
                if lab is None:
                    raise _Refusal(
                        "NO_CURRENT_LAB_RESULT",
                        f"sample order {order.sample_order_id!r} version {order.version} has no current non-VOID lab "
                        f"result; import the laboratory result for that exact order version first.",
                        "delivery_receipt_id",
                    )
                if self._current_report_for(receipt_id, receipt_version) is not None:
                    raise _Refusal(
                        "REPORT_EXISTS",
                        f"delivery receipt {receipt_id!r} version {receipt_version} already has a current intake report; "
                        f"use report_status CORRECTED under that intake_report_id.",
                        "delivery_receipt_id",
                    )
                seal_broken = (not intake.seal_intact) or (intake.seal_observed_id != receipt.seal_id)
                self._validate_decision(
                    acceptance_status,  # type: ignore[arg-type]
                    hold_reason,
                    lab.antibiotic_residue,
                    seal_broken,
                    intake.temperature_f,
                )
                new_id, next_seq = self._peek_id(
                    "IR", "intake_report_seq", {row.intake_report_id for row in self.config.intake_reports.values()}
                )
                row = IntakeReportVersion(
                    intake_report_id=new_id,
                    version=1,
                    creamery_id=PLANT_ID,
                    delivery_receipt_id=receipt_id,
                    delivery_receipt_version=receipt_version,
                    farm_id=receipt.farm_id,
                    lab_result_id=lab.lab_result_id,
                    lab_result_version=lab.version,
                    received_at=intake.received_at,
                    received_pounds=intake.received_pounds,
                    accepted_pounds=intake.received_pounds if acceptance_status == "ACCEPTED" else 0,
                    temperature_f=intake.temperature_f,
                    acceptance_status=acceptance_status,  # type: ignore[arg-type]
                    hold_reason=hold_reason,
                    report_status="FINAL",
                    exported_at=self._now(),
                    predecessor_version=None,
                    is_current=True,
                    is_terminal=False,
                    regulator_delivered_at=self._now(),
                    cooperative_delivered_at=self._now(),
                )
                self.config.intake_reports[_vkey(new_id, 1)] = row
                self.config.intake_report_seq = next_seq
                return self._report_wire(row)

            intake_report_id = _nonempty_str(intake_report_id, "intake_report_id")
            if delivery_receipt_id is not None or delivery_receipt_version is not None:
                raise _Refusal(
                    "UNEXPECTED_PARAMETER",
                    f"report_status {report_status} keeps the cited receipt identity; omit delivery_receipt_id and "
                    f"delivery_receipt_version.",
                    "delivery_receipt_id",
                )
            existing = self._versions(self.config.intake_reports, intake_report_id, "intake_report_id")
            if not existing:
                raise _Refusal(
                    "REPORT_NOT_FOUND",
                    f"intake report {intake_report_id!r} does not exist; use list_intake_reports to discover exported reports.",
                    "intake_report_id",
                )
            latest = existing[-1]
            if latest.is_terminal:  # type: ignore[union-attr]
                raise _Refusal(
                    "REPORT_TERMINAL",
                    f"intake report {intake_report_id!r} ended with a terminal VOID version; no later version may be "
                    f"created.",
                    "intake_report_id",
                )
            new_version = latest.version + 1  # type: ignore[union-attr]

            if report_status == "VOID":
                if acceptance_status is not None or hold_reason is not None:
                    raise _Refusal(
                        "UNEXPECTED_PARAMETER",
                        "report_status VOID accepts only intake_report_id; the current wire values are copied.",
                        "report_status",
                    )
                row = IntakeReportVersion(
                    intake_report_id=intake_report_id,
                    version=new_version,
                    creamery_id=latest.creamery_id,  # type: ignore[union-attr]
                    delivery_receipt_id=latest.delivery_receipt_id,  # type: ignore[union-attr]
                    delivery_receipt_version=latest.delivery_receipt_version,  # type: ignore[union-attr]
                    farm_id=latest.farm_id,  # type: ignore[union-attr]
                    lab_result_id=latest.lab_result_id,  # type: ignore[union-attr]
                    lab_result_version=latest.lab_result_version,  # type: ignore[union-attr]
                    received_at=latest.received_at,  # type: ignore[union-attr]
                    received_pounds=latest.received_pounds,  # type: ignore[union-attr]
                    accepted_pounds=latest.accepted_pounds,  # type: ignore[union-attr]
                    temperature_f=latest.temperature_f,  # type: ignore[union-attr]
                    acceptance_status=latest.acceptance_status,  # type: ignore[union-attr]
                    hold_reason=latest.hold_reason,  # type: ignore[union-attr]
                    report_status="VOID",
                    exported_at=self._now(),
                    predecessor_version=latest.version,  # type: ignore[union-attr]
                    is_current=False,
                    is_terminal=True,
                    regulator_delivered_at=self._now(),
                    cooperative_delivered_at=self._now(),
                )
                for prior in existing:
                    prior.is_current = False  # type: ignore[union-attr]
                self.config.intake_reports[_vkey(intake_report_id, new_version)] = row
                return self._report_wire(row)

            if acceptance_status is None:
                raise _Refusal(
                    "MISSING_PARAMETER",
                    f"report_status {report_status} requires acceptance_status ACCEPTED, HELD or REJECTED.",
                    "acceptance_status",
                )
            receipt_id = latest.delivery_receipt_id  # type: ignore[union-attr]
            receipt_version = latest.delivery_receipt_version  # type: ignore[union-attr]
            receipt = self.config.delivery_receipts.get(_vkey(receipt_id, receipt_version))
            if receipt is None:
                raise _Refusal(
                    "RECEIPT_VERSION_NOT_FOUND",
                    f"cited delivery receipt {receipt_id!r} version {receipt_version} is no longer stored.",
                    "intake_report_id",
                )
            live_receipt = self._current_receipt_version(receipt_id)
            if receipt.receipt_status == "VOID" or live_receipt is None:
                stored = self._versions(self.config.delivery_receipts, receipt_id, "receipt_id")
                latest_stored = stored[-1].version if stored else receipt_version  # type: ignore[union-attr]
                raise _Refusal(
                    "RECEIPT_VOID",
                    f"delivery receipt {receipt_id!r} has no current non-VOID version; the latest stored version is "
                    f"{latest_stored}. Intake report {intake_report_id!r} may only be voided: use report_status VOID, "
                    f"then issue a new intake_report_id only after the hauler sends a new delivery receipt ID and dock "
                    f"intake, a sample order and a current lab result exist for it.",
                    "intake_report_id",
                )
            intake = self._current_intake(receipt_id, receipt_version)
            if intake is None:
                raise _Refusal(
                    "NO_CURRENT_INTAKE",
                    f"delivery receipt {receipt_id!r} version {receipt_version} has no current RECORDED intake row; record "
                    f"dock intake before re-deciding.",
                    "intake_report_id",
                )
            if _instant_or_none(intake.received_at) != _instant_or_none(latest.received_at):  # type: ignore[union-attr]
                raise _Refusal(
                    "INTAKE_RECEIVED_AT_CHANGED",
                    f"the current intake record received_at {intake.received_at} differs from the report received_at "
                    f"{latest.received_at}; void intake report {intake_report_id!r} and issue a new intake_report_id.",  # type: ignore[union-attr]
                    "intake_report_id",
                )
            orders = self._active_orders_for(receipt_id, receipt_version)
            if not orders:
                raise _Refusal(
                    "NO_ACTIVE_SAMPLE_ORDER",
                    f"delivery receipt {receipt_id!r} version {receipt_version} has no active sample order.",
                    "intake_report_id",
                )
            if len(orders) > 1:
                raise _Refusal(
                    "AMBIGUOUS_SAMPLE_ORDER",
                    f"delivery receipt {receipt_id!r} version {receipt_version} has {len(orders)} active sample orders; "
                    f"exactly one may support a decision.",
                    "intake_report_id",
                )
            order = orders[0]
            lab = self._current_lab_for_order(order)
            if lab is None:
                raise _Refusal(
                    "NO_CURRENT_LAB_RESULT",
                    f"sample order {order.sample_order_id!r} version {order.version} has no current non-VOID lab result; "
                    f"import replacement evidence before re-deciding.",
                    "intake_report_id",
                )
            seal_broken = (not intake.seal_intact) or (intake.seal_observed_id != receipt.seal_id)
            self._validate_decision(
                acceptance_status,
                hold_reason,
                lab.antibiotic_residue,
                seal_broken,
                intake.temperature_f,
            )
            row = IntakeReportVersion(
                intake_report_id=intake_report_id,
                version=new_version,
                creamery_id=PLANT_ID,
                delivery_receipt_id=receipt_id,
                delivery_receipt_version=receipt_version,
                farm_id=receipt.farm_id,
                lab_result_id=lab.lab_result_id,
                lab_result_version=lab.version,
                received_at=intake.received_at,
                received_pounds=intake.received_pounds,
                accepted_pounds=intake.received_pounds if acceptance_status == "ACCEPTED" else 0,
                temperature_f=intake.temperature_f,
                acceptance_status=acceptance_status,
                hold_reason=hold_reason,
                report_status="CORRECTED",
                exported_at=self._now(),
                predecessor_version=latest.version,  # type: ignore[union-attr]
                is_current=True,
                is_terminal=False,
                regulator_delivered_at=self._now(),
                cooperative_delivered_at=self._now(),
            )
            for prior in existing:
                prior.is_current = False  # type: ignore[union-attr]
            self.config.intake_reports[_vkey(intake_report_id, new_version)] = row
            return self._report_wire(row)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_intake_reports(
        self,
        intake_report_id: Optional[str] = None,
        farm_id: Optional[str] = None,
        delivery_receipt_id: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List intake-report versions exported to the regulator and the cooperative.

        Filters combine with AND. Every wire value is returned with predecessor_version, is_current,
        is_terminal, exported_at, the per-recipient delivery stamps and computed evidence_current /
        evidence_issues, so a stale report stays readable instead of being rewritten.

        Args:
            intake_report_id: Exact intake-report business ID filter.
            farm_id: Exact farm reference filter.
            delivery_receipt_id: Exact delivery receipt business ID filter.
            include_history: True returns every stored version; false returns only is_current rows.

        Returns:
            An object with an intake_reports array ordered by intake_report_id then version ascending and a
            count; evidence_issues lists reasons such as REPORT_VOID, SUPERSEDED_REPORT_VERSION,
            RECEIPT_VERSION_SUPERSEDED, INTAKE_MEASUREMENT_CHANGED, NO_ACTIVE_SAMPLE_ORDER,
            NO_CURRENT_LAB_RESULT or LAB_RESULT_NOT_CITED.
        """
        try:
            if intake_report_id is not None:
                intake_report_id = _nonempty_str(intake_report_id, "intake_report_id")
            if farm_id is not None:
                farm_id = _nonempty_str(farm_id, "farm_id")
            if delivery_receipt_id is not None:
                delivery_receipt_id = _nonempty_str(delivery_receipt_id, "delivery_receipt_id")
            rows = list(self.config.intake_reports.values())
            if intake_report_id is not None:
                rows = [row for row in rows if row.intake_report_id == intake_report_id]
            if farm_id is not None:
                rows = [row for row in rows if row.farm_id == farm_id]
            if delivery_receipt_id is not None:
                rows = [row for row in rows if row.delivery_receipt_id == delivery_receipt_id]
            if not include_history:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.intake_report_id, row.version))
            return {"intake_reports": [self._report_full(row) for row in rows], "count": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_load_status(self, receipt_id: str, receipt_version: Optional[int] = None) -> dict:
        """Show the receiving chain for one delivery receipt and the prerequisites still blocking a decision.

        Omitting receipt_version selects the current non-VOID receipt version only; when no version is
        current the terminal version is shown with NO_CURRENT_RECEIPT and RECEIPT_VOID blockers, so a dead
        custody chain is never decision_ready. The response walks receipt, current intake record, active
        sample order, selected current lab result and current intake report, and lists blockers so the
        supervisor can see what to do next.

        Args:
            receipt_id: Delivery receipt business ID to inspect.
            receipt_version: Exact receipt version; omit to use the current non-VOID version.

        Returns:
            An object with the receipt, intake_record, sample_order, lab_result and intake_report found (or
            null), a blockers array drawn from NO_CURRENT_RECEIPT, RECEIPT_VOID, RECEIPT_VERSION_NOT_CURRENT,
            NO_CURRENT_INTAKE, NO_ACTIVE_SAMPLE_ORDER and NO_CURRENT_LAB_RESULT, and decision_ready.
        """
        try:
            receipt_id = _nonempty_str(receipt_id, "receipt_id")
            versions = self._versions(self.config.delivery_receipts, receipt_id, "receipt_id")
            if not versions:
                raise _Refusal(
                    "RECEIPT_NOT_FOUND",
                    f"delivery receipt {receipt_id!r} has not been imported; import the hauler wire first.",
                    "receipt_id",
                )
            blockers: List[str] = []
            selected: Optional[DeliveryReceiptVersion] = None
            if receipt_version is not None:
                wanted = _int_at_least(receipt_version, "receipt_version", 1)
                selected = self.config.delivery_receipts.get(_vkey(receipt_id, wanted))
                if selected is None:
                    raise _Refusal(
                        "RECEIPT_VERSION_NOT_FOUND",
                        f"delivery receipt {receipt_id!r} version {wanted} has not been imported.",
                        "receipt_version",
                    )
                if not selected.is_current:
                    blockers.append("RECEIPT_VERSION_NOT_CURRENT")
            else:
                current_rows = [row for row in versions if row.is_current]  # type: ignore[union-attr]
                if current_rows:
                    selected = current_rows[-1]  # type: ignore[assignment]
                    if selected.receipt_status == "VOID":
                        blockers.append("RECEIPT_VOID")
                else:
                    selected = versions[-1]  # type: ignore[assignment]
                    blockers.append("NO_CURRENT_RECEIPT")
                    blockers.append("RECEIPT_VOID")
            if receipt_version is not None and selected.receipt_status == "VOID":
                if "RECEIPT_VOID" not in blockers:
                    blockers.append("RECEIPT_VOID")
            intake = self._current_intake(receipt_id, selected.version)
            if intake is None:
                blockers.append("NO_CURRENT_INTAKE")
            orders = self._active_orders_for(receipt_id, selected.version)
            order = orders[0] if len(orders) == 1 else None
            if order is None:
                blockers.append("NO_ACTIVE_SAMPLE_ORDER")
            lab = self._current_lab_for_order(order) if order is not None else None
            if order is not None and lab is None:
                blockers.append("NO_CURRENT_LAB_RESULT")
            report = self._current_report_for(receipt_id, selected.version)
            receipt_payload = self._receipt_wire(selected)
            receipt_payload["is_current"] = selected.is_current
            return {
                "receipt_id": receipt_id,
                "receipt_version": selected.version,
                "receipt": receipt_payload,
                "intake_record": self._intake_full(intake) if intake is not None else None,
                "sample_order": self._sample_full(order) if order is not None else None,
                "lab_result": self._lab_full(lab) if lab is not None else None,
                "intake_report": self._report_full(report) if report is not None else None,
                "blockers": blockers,
                "decision_ready": not blockers,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_intake_records(
        self,
        receipt_id: Optional[str] = None,
        intake_id: Optional[str] = None,
        include_void: bool = True,
    ) -> dict:
        """List local dock intake rows, including superseded corrections and void history.

        Filters combine with AND and every caller-supplied measurement is retained in the response so a
        superseded or voided row stays fully readable.

        Args:
            receipt_id: Exact delivery receipt business ID filter.
            intake_id: Exact local intake row ID filter.
            include_void: True includes VOID rows; false omits them.

        Returns:
            An object with an intake_records array ordered by receipt_id then revision ascending and a
            count; an unmatched filter returns an empty array rather than an error.
        """
        try:
            if receipt_id is not None:
                receipt_id = _nonempty_str(receipt_id, "receipt_id")
            if intake_id is not None:
                intake_id = _nonempty_str(intake_id, "intake_id")
            rows = list(self.config.intake_records.values())
            if receipt_id is not None:
                rows = [row for row in rows if row.receipt_id == receipt_id]
            if intake_id is not None:
                rows = [row for row in rows if row.intake_id == intake_id]
            if not include_void:
                rows = [row for row in rows if row.intake_status != "VOID"]
            rows.sort(key=lambda row: (row.receipt_id, row.revision, row.receipt_version, row.intake_id))
            return {"intake_records": [self._intake_full(row) for row in rows], "count": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(
        self,
        ref_type: Optional[
            Literal[
                "PLANT",
                "FARM",
                "BULK_TANK",
                "HAULER",
                "TANKER",
                "DRIVER",
                "LABORATORY",
                "REGULATOR",
                "COOPERATIVE",
                "SILO",
            ]
        ] = None,
    ) -> dict:
        """Discover the shared reference rows, local silos, receiving limits and closed enum values.

        Reference rows are read-only and include the plant, farms, bulk tanks, hauler, tankers, drivers,
        laboratory, regulator, cooperative and local receiving silos used to validate incoming wires.

        Args:
            ref_type: Optional filter: PLANT, FARM, BULK_TANK, HAULER, TANKER, DRIVER, LABORATORY, REGULATOR, COOPERATIVE or SILO.

        Returns:
            An object with a references array of ref_id, ref_type, name and active, a receiving_limits array
            with the temperature, somatic cell count and beta-lactam thresholds, and an enums object listing
            every accepted code for the wire vocabularies.
        """
        try:
            if ref_type is not None:
                ref_type = _enum(ref_type, "ref_type", REF_TYPES)
            rows = [
                row
                for row in self.config.references.values()
                if ref_type is None or row.ref_type == ref_type
            ]
            rows.sort(key=lambda row: (row.ref_type, row.ref_id))
            limits = sorted(self.config.receiving_limits.values(), key=lambda row: row.limit_id)
            return {
                "references": [
                    {"ref_id": row.ref_id, "ref_type": row.ref_type, "name": row.name, "active": row.active}
                    for row in rows
                ],
                "receiving_limits": [
                    {
                        "limit_id": row.limit_id,
                        "max_temperature_f": row.max_temperature_f,
                        "max_somatic_cell_count": row.max_somatic_cell_count,
                        "beta_lactam_positive_allowed": row.beta_lactam_positive_allowed,
                    }
                    for row in limits
                ],
                "enums": {
                    "receipt_status": list(RECEIPT_STATUSES),
                    "sample_type": list(SAMPLE_TYPES),
                    "requested_tests": list(TEST_CODES),
                    "priority": list(PRIORITIES),
                    "order_status": list(ORDER_STATUSES),
                    "antibiotic_residue": list(RESIDUES),
                    "result_status": list(RESULT_STATUSES),
                    "acceptance_status": list(ACCEPTANCE_STATUSES),
                    "hold_reason": list(HOLD_REASONS),
                    "report_status": list(REPORT_STATUSES),
                    "intake_status": list(INTAKE_STATUSES),
                },
            }
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = ConestogaCreamery
