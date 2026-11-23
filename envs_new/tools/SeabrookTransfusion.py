import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Shared NorthCoastBlood reference codes (facility / product / ABO-Rh / panel / sign codes)
# --------------------------------------------------------------------------------------
HOSPITAL_ID = "SMC-SEABROOK"
COURIER_ID = "CCC-DISPATCH"
PRODUCT_CODES = ("RBC", "FFP", "PLT")
ABO_RH_CODES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
PRIORITIES = ("ROUTINE", "STAT")
ORDER_STATUSES = ("DRAFT", "SENT", "CANCELLED", "FULFILLED")
SHIPMENT_STATUSES = ("PACKED", "IN_TRANSIT", "DELIVERED", "CANCELLED", "EXCEPTION")
DELIVERY_CONDITIONS = ("ACCEPTABLE", "EXCURSION", "REJECTED")
DELIVERY_STATUSES = ("DELIVERED", "VOID")
SEVERITIES = ("MILD", "MODERATE", "SEVERE")
REACTION_RECORD_STATUSES = ("DRAFT", "REPORTED", "CORRECTED", "VOID")
SIGN_CODES = (
    "FEVER",
    "CHILLS",
    "RIGORS",
    "URTICARIA",
    "PRURITUS",
    "DYSPNEA",
    "HYPOXIA",
    "HYPOTENSION",
    "TACHYCARDIA",
    "NAUSEA",
    "PAIN",
    "HEMOGLOBINURIA",
    "OLIGURIA",
)
DISPOSITIONS = ("IN_STOCK", "QUARANTINED", "TRANSFUSED")
HOLD_REASONS = (
    "EXCURSION",
    "REJECTED",
    "DELIVERY_VOID",
    "SHIPMENT_SUPERSEDED",
    "SHIPMENT_EXCEPTION",
    "SHIPMENT_CANCELLED",
)

# Recipient ABO/Rh -> donor ABO/Rh codes that may be transfused (local simulator matrix).
COMPATIBLE_DONORS = {
    "O-": ("O-",),
    "O+": ("O-", "O+"),
    "A-": ("O-", "A-"),
    "A+": ("O-", "O+", "A-", "A+"),
    "B-": ("O-", "B-"),
    "B+": ("O-", "O+", "B-", "B+"),
    "AB-": ("O-", "A-", "B-", "AB-"),
    "AB+": tuple(ABO_RH_CODES),
}

ProductCode = Literal["RBC", "FFP", "PLT"]
AboRh = Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
Priority = Literal["ROUTINE", "STAT"]
OrderStatus = Literal["DRAFT", "SENT", "CANCELLED", "FULFILLED"]
ShipmentStatus = Literal["PACKED", "IN_TRANSIT", "DELIVERED", "CANCELLED", "EXCEPTION"]
DeliveryCondition = Literal["ACCEPTABLE", "EXCURSION", "REJECTED"]
DeliveryStatus = Literal["DELIVERED", "VOID"]
ReactionSeverity = Literal["MILD", "MODERATE", "SEVERE"]
ReactionRecordStatus = Literal["DRAFT", "REPORTED", "CORRECTED", "VOID"]
SignCode = Literal[
    "FEVER",
    "CHILLS",
    "RIGORS",
    "URTICARIA",
    "PRURITUS",
    "DYSPNEA",
    "HYPOXIA",
    "HYPOTENSION",
    "TACHYCARDIA",
    "NAUSEA",
    "PAIN",
    "HEMOGLOBINURIA",
    "OLIGURIA",
]
Disposition = Literal["IN_STOCK", "QUARANTINED", "TRANSFUSED"]
HoldReason = Literal[
    "EXCURSION",
    "REJECTED",
    "DELIVERY_VOID",
    "SHIPMENT_SUPERSEDED",
    "SHIPMENT_EXCEPTION",
    "SHIPMENT_CANCELLED",
]


# --------------------------------------------------------------------------------------
# Deterministic America/Los_Angeles calendar helpers (US Pacific DST rules, no wall clock)
# --------------------------------------------------------------------------------------
def _parse_utc(value: str) -> datetime:
    """Parse an ISO 8601 timestamp that carries a UTC offset (or Z) into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 UTC timestamp string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z")
    if parsed.tzinfo is None:
        raise ValueError("must include a UTC offset or Z suffix")
    return parsed.astimezone(timezone.utc)


def _fmt_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_date(value: str) -> date:
    """Parse a YYYY-MM-DD calendar date (America/Los_Angeles dates are plain calendar dates)."""
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD calendar date string")
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError("must use the YYYY-MM-DD calendar-date format")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{text!r} is not a real calendar date")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _pacific_local(moment: datetime) -> datetime:
    """Convert an aware UTC instant to America/Los_Angeles local time using US DST rules."""
    year = moment.year
    dst_start = datetime.combine(
        _nth_sunday(year, 3, 2), time(2, 0), tzinfo=timezone(timedelta(hours=-8))
    ).astimezone(timezone.utc)
    dst_end = datetime.combine(
        _nth_sunday(year, 11, 1), time(2, 0), tzinfo=timezone(timedelta(hours=-7))
    ).astimezone(timezone.utc)
    if dst_start <= moment < dst_end:
        return moment.astimezone(timezone(timedelta(hours=-7)))
    return moment.astimezone(timezone(timedelta(hours=-8)))


def _pacific_date(value: str) -> date:
    return _pacific_local(_parse_utc(value)).date()


def _same_instant(first: str, second: str) -> bool:
    try:
        return _parse_utc(first) == _parse_utc(second)
    except ValueError:
        return False


def _canonical_utc(value: str) -> str:
    """Normalize an accepted ISO 8601 UTC timestamp to the canonical ...Z wire form before storing it."""
    return _fmt_utc(_parse_utc(value))


# --------------------------------------------------------------------------------------
# Small validation helpers
# --------------------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _pred_dict(predecessor) -> Optional[dict]:
    if predecessor is None:
        return None
    return predecessor.model_dump()


def _check_predecessor(value, id_key: str, business_id: str, version: int, model_cls):
    """Validate a predecessor object against the versioned-record correction policy."""
    if version == 1:
        if value is not None:
            return None, _err(
                "invalid_predecessor",
                f"predecessor must be null on version 1; version 1 has no prior version.",
                "predecessor",
            )
        return None, None
    if not isinstance(value, dict):
        return None, _err(
            "invalid_predecessor",
            f"version {version} requires predecessor {{{id_key!r}: {business_id!r}, 'version': {version - 1}}}.",
            "predecessor",
        )
    if set(value.keys()) != {id_key, "version"}:
        return None, _err(
            "invalid_predecessor",
            f"predecessor must carry exactly {id_key} and version.",
            "predecessor",
        )
    if value.get(id_key) != business_id:
        return None, _err(
            "invalid_predecessor",
            f"predecessor {id_key} must be {business_id!r}, the same business record.",
            "predecessor",
        )
    prev_version = value.get("version")
    if not _is_int(prev_version) or prev_version != version - 1:
        return None, _err(
            "invalid_predecessor",
            f"predecessor version must be {version - 1}.",
            "predecessor",
        )
    return model_cls(**{id_key: business_id, "version": prev_version}), None


def _validate_signs(signs):
    if not isinstance(signs, list) or not signs:
        return None, _err(
            "invalid_signs",
            "signs must be a non-empty array of clinical signs from the local catalog.",
            "signs",
        )
    cleaned: List[str] = []
    for index, sign in enumerate(signs):
        if not isinstance(sign, str) or sign not in SIGN_CODES:
            return None, _err(
                "invalid_signs",
                f"signs[{index}] must be one of {', '.join(SIGN_CODES)}; got {sign!r}.",
                "signs",
            )
        if sign in cleaned:
            return None, _err("invalid_signs", f"signs lists {sign!r} more than once.", "signs")
        cleaned.append(sign)
    return cleaned, None


# --------------------------------------------------------------------------------------
# Pydantic v2 state models
# --------------------------------------------------------------------------------------
class OrderPredecessor(BaseModel):
    order_id: str = Field(default="", description="Business ID of the prior ComponentOrder version.")
    version: int = Field(default=1, ge=1, description="Prior version number of the same order_id.")


class ShipmentPredecessor(BaseModel):
    shipment_id: str = Field(default="", description="Business ID of the prior Shipment version.")
    version: int = Field(default=1, ge=1, description="Prior version number of the same shipment_id.")


class DeliveryPredecessor(BaseModel):
    delivery_id: str = Field(default="", description="Business ID of the prior DeliveryConfirmation version.")
    version: int = Field(default=1, ge=1, description="Prior version number of the same delivery_id.")


class ReactionPredecessor(BaseModel):
    reaction_id: str = Field(default="", description="Business ID of the prior TransfusionReaction version.")
    version: int = Field(default=1, ge=1, description="Prior version number of the same reaction_id.")


class ShipmentComponent(BaseModel):
    unit_id: str = Field(default="", description="Blood center unit key, preserved verbatim from the wire.")
    product_code: ProductCode = Field(default="RBC", description="Component product code: RBC, FFP, or PLT.")
    abo_rh: AboRh = Field(default="O+", description="ABO/Rh code of the unit.")
    expiration_date: str = Field(
        default="2026-12-31",
        description="Local calendar date YYYY-MM-DD through which the unit remains usable.",
    )
    storage_temp_c: float = Field(default=0.0, description="Storage temperature in degrees Celsius.")


class ComponentOrder(BaseModel):
    order_id: str = Field(default="", description="Business ID BO-YYYY-NNNN, fixed across versions.")
    version: int = Field(default=1, ge=1, description="Version, integer starting at 1.")
    predecessor: Optional[OrderPredecessor] = Field(
        default=None, description="null on version 1; otherwise the prior order version."
    )
    hospital_id: str = Field(default=HOSPITAL_ID, description="Hospital facility code SMC-SEABROOK.")
    requested_for: str = Field(
        default="2026-07-20",
        description="Local calendar date YYYY-MM-DD in America/Los_Angeles the units are needed for.",
    )
    product_code: ProductCode = Field(default="RBC", description="RBC, FFP, or PLT; fixed under the order_id.")
    abo_rh: AboRh = Field(default="O+", description="ABO/Rh code; fixed under the order_id.")
    quantity: int = Field(default=1, ge=1, description="Positive integer units requested.")
    priority: Priority = Field(default="ROUTINE", description="ROUTINE or STAT.")
    status: OrderStatus = Field(
        default="DRAFT",
        description="DRAFT locally; SENT or CANCELLED on the exported wire; FULFILLED set locally on acceptance.",
    )
    sent_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC export instant; absent until the version is exported."
    )
    exported: bool = Field(default=False, description="True once export_component_order emitted this version.")


class ReceivedShipment(BaseModel):
    shipment_id: str = Field(default="", description="Shipment business ID from the blood center's wire.")
    version: int = Field(default=1, ge=1, description="Version, integer starting at 1; highest is current.")
    predecessor: Optional[ShipmentPredecessor] = Field(
        default=None, description="null on version 1; otherwise the prior shipment version."
    )
    order_id: str = Field(default="", description="ComponentOrder business ID this shipment fulfils.")
    order_version: int = Field(default=1, ge=1, description="ComponentOrder version authorized by this shipment.")
    hospital_id: str = Field(default=HOSPITAL_ID, description="Hospital facility code SMC-SEABROOK.")
    courier_id: str = Field(default=COURIER_ID, description="Courier facility code CCC-DISPATCH.")
    packed_at: str = Field(default="", description="ISO 8601 UTC packing instant.")
    total_units: int = Field(default=0, ge=0, description="Integer unit count; equals the length of components.")
    components: List[ShipmentComponent] = Field(
        default_factory=list, description="Listed units with product, ABO/Rh, expiration date and storage temperature."
    )
    status: ShipmentStatus = Field(
        default="PACKED", description="PACKED, IN_TRANSIT, DELIVERED, CANCELLED, or EXCEPTION."
    )


class ReceivedDelivery(BaseModel):
    delivery_id: str = Field(default="", description="Delivery business ID from the courier's wire.")
    version: int = Field(default=1, ge=1, description="Version, integer starting at 1; highest is current.")
    predecessor: Optional[DeliveryPredecessor] = Field(
        default=None, description="null on version 1; otherwise the prior delivery version."
    )
    shipment_id: str = Field(default="", description="Shipment business ID delivered.")
    shipment_version: int = Field(default=1, ge=1, description="Shipment version delivered.")
    hospital_id: str = Field(default=HOSPITAL_ID, description="Hospital facility code SMC-SEABROOK.")
    courier_id: str = Field(default=COURIER_ID, description="Courier facility code CCC-DISPATCH.")
    delivered_at: str = Field(default="", description="ISO 8601 UTC delivery instant; fixed under the delivery_id.")
    temperature_min_c: float = Field(default=0.0, description="Minimum observed temperature in degrees Celsius.")
    temperature_max_c: float = Field(default=0.0, description="Maximum observed temperature in degrees Celsius.")
    condition: DeliveryCondition = Field(
        default="ACCEPTABLE", description="ACCEPTABLE, EXCURSION, or REJECTED."
    )
    status: DeliveryStatus = Field(default="DELIVERED", description="DELIVERED or VOID.")


class BloodInventoryUnit(BaseModel):
    unit_id: str = Field(default="", description="Blood center unit key preserved from the Shipment wire.")
    product_code: ProductCode = Field(default="RBC", description="Component product code from the shipment.")
    abo_rh: AboRh = Field(default="O+", description="ABO/Rh code from the shipment component.")
    expiration_date: str = Field(default="2026-12-31", description="Local calendar date YYYY-MM-DD; usable through it.")
    storage_temp_c: float = Field(default=0.0, description="Receipt storage temperature in degrees Celsius.")
    shipment_id: str = Field(default="", description="Source shipment business ID.")
    shipment_version: int = Field(default=1, ge=1, description="Source shipment version.")
    order_id: str = Field(default="", description="Source component-order business ID.")
    order_version: int = Field(default=1, ge=1, description="Source component-order version.")
    delivery_id: str = Field(default="", description="Delivery confirmation used for this acceptance.")
    delivery_version: int = Field(default=1, ge=1, description="Delivery confirmation version used for this acceptance.")
    accepted_at: str = Field(default="", description="ISO 8601 UTC acceptance instant.")
    disposition: Disposition = Field(
        default="IN_STOCK", description="IN_STOCK, QUARANTINED, or TRANSFUSED."
    )
    hold_reason: Optional[HoldReason] = Field(
        default=None,
        description="Present only when QUARANTINED: EXCURSION, REJECTED, DELIVERY_VOID, SHIPMENT_SUPERSEDED, "
        "SHIPMENT_EXCEPTION, or SHIPMENT_CANCELLED.",
    )


class Patient(BaseModel):
    patient_id: str = Field(default="", description="Local hospital patient identifier; never transmitted on a wire.")
    abo_rh: AboRh = Field(default="O+", description="Patient ABO/Rh used for the compatibility check.")


class TransfusionRecord(BaseModel):
    transfusion_id: str = Field(default="", description="Business ID TX-YYYY-NNNN generated on transfusion.")
    unit_id: str = Field(default="", description="Transfused inventory unit.")
    patient_id: str = Field(default="", description="Local patient recipient.")
    transfused_at: str = Field(default="", description="ISO 8601 UTC administration instant supplied by the operator.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC recording instant equal to current_time.")
    order_id: str = Field(default="", description="ComponentOrder business ID captured from the unit.")
    shipment_id: str = Field(default="", description="Shipment business ID captured from the unit.")
    shipment_version: int = Field(default=1, ge=1, description="Shipment version captured from the unit.")


class TransfusionReaction(BaseModel):
    reaction_id: str = Field(default="", description="Business ID AR-YYYY-NNNN, fixed for this reaction report.")
    version: int = Field(default=1, ge=1, description="Version, integer starting at 1.")
    predecessor: Optional[ReactionPredecessor] = Field(
        default=None, description="null on version 1; otherwise the prior reaction version."
    )
    unit_id: str = Field(default="", description="Actually transfused unit; fixed under the reaction_id.")
    order_id: str = Field(default="", description="ComponentOrder business ID captured from the transfusion.")
    shipment_id: str = Field(default="", description="Shipment business ID captured from the transfusion.")
    shipment_version: int = Field(default=1, ge=1, description="Shipment version captured from the transfusion.")
    hospital_id: str = Field(default=HOSPITAL_ID, description="Hospital facility code SMC-SEABROOK.")
    transfused_at: str = Field(default="", description="ISO 8601 UTC transfusion instant from the TransfusionRecord.")
    reaction_at: str = Field(default="", description="ISO 8601 UTC reaction onset instant; fixed once exported.")
    signs: List[SignCode] = Field(default_factory=list, description="Non-empty list of local clinical signs.")
    severity: ReactionSeverity = Field(default="MILD", description="MILD, MODERATE, or SEVERE.")
    status: ReactionRecordStatus = Field(
        default="DRAFT", description="DRAFT locally; REPORTED, CORRECTED, or VOID on the exported wire."
    )
    exported: bool = Field(default=False, description="True once export_transfusion_reaction emitted this version.")


def _default_patients() -> Dict[str, Patient]:
    chart = [
        Patient(patient_id="P-2026-0101", abo_rh="A+"),
        Patient(patient_id="P-2026-0102", abo_rh="O+"),
        Patient(patient_id="P-2026-0103", abo_rh="B+"),
        Patient(patient_id="P-2026-0104", abo_rh="AB+"),
        Patient(patient_id="P-2026-0105", abo_rh="O-"),
        Patient(patient_id="P-2026-0106", abo_rh="A-"),
        Patient(patient_id="P-2026-0107", abo_rh="B-"),
        Patient(patient_id="P-2026-0108", abo_rh="AB-"),
    ]
    return {row.patient_id: row for row in chart}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO 8601 UTC instant the desk operates at; the runtime advances it and tools read it.",
    )
    order_seq: int = Field(default=0, ge=0, description="Counter for BO-YYYY-NNNN component-order IDs.")
    transfusion_seq: int = Field(default=0, ge=0, description="Counter for TX-YYYY-NNNN transfusion IDs.")
    reaction_seq: int = Field(default=0, ge=0, description="Counter for AR-YYYY-NNNN reaction IDs.")
    patients: Dict[str, Patient] = Field(
        default_factory=_default_patients, description="Local patient chart keyed by patient_id."
    )
    component_orders: Dict[str, List[ComponentOrder]] = Field(
        default_factory=dict, description="Component-order versions keyed by order_id, oldest version first."
    )
    shipments: Dict[str, List[ReceivedShipment]] = Field(
        default_factory=dict, description="Imported Shipment wire versions keyed by shipment_id."
    )
    deliveries: Dict[str, List[ReceivedDelivery]] = Field(
        default_factory=dict, description="Imported DeliveryConfirmation wire versions keyed by delivery_id."
    )
    inventory: Dict[str, BloodInventoryUnit] = Field(
        default_factory=dict, description="Hospital blood inventory keyed by unit_id."
    )
    transfusions: Dict[str, TransfusionRecord] = Field(
        default_factory=dict, description="Transfusion records keyed by transfusion_id."
    )
    reactions: Dict[str, List[TransfusionReaction]] = Field(
        default_factory=dict, description="Reaction-report versions keyed by reaction_id."
    )


AUTHORING_POLICY = {
    "seed": ["/patients"],
    "advance": [],
    "protected": ["/current_time", "/order_seq", "/transfusion_seq", "/reaction_seq"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks version chains or domain links (never mutates inputs)."""
    patients = after.get("patients") or {}
    for patient_id, patient in patients.items():
        if patient.get("patient_id") != patient_id:
            raise ValueError(
                f"patients[{patient_id}].patient_id must equal its key; got {patient.get('patient_id')!r}"
            )
        if patient.get("abo_rh") not in ABO_RH_CODES:
            raise ValueError(
                f"patients[{patient_id}].abo_rh must be one of {', '.join(ABO_RH_CODES)}; "
                f"got {patient.get('abo_rh')!r}"
            )

    orders = after.get("component_orders") or {}
    for order_id, versions in orders.items():
        if not versions:
            raise ValueError(f"component_orders[{order_id}] must hold at least one version row")
        rows = sorted(versions, key=lambda row: row.get("version", 0))
        fixed = {(row.get("product_code"), row.get("abo_rh"), row.get("hospital_id")) for row in rows}
        if len(fixed) != 1:
            raise ValueError(
                f"component_orders[{order_id}] must keep product_code, abo_rh and hospital_id fixed across "
                f"versions; found {sorted(fixed)}"
            )
        seen_order_versions: List[int] = []
        for row in rows:
            if row.get("order_id") != order_id:
                raise ValueError(f"component_orders[{order_id}].order_id must equal its key; got {row.get('order_id')!r}")
            row_version = row.get("version")
            if not _is_int(row_version) or row_version < 1:
                raise ValueError(
                    f"component_orders[{order_id}] version must be an integer of at least 1; got {row_version!r}"
                )
            if row_version in seen_order_versions:
                raise ValueError(f"component_orders[{order_id}] repeats version {row_version}")
            seen_order_versions.append(row_version)
            expected = None if row_version == 1 else {"order_id": order_id, "version": row_version - 1}
            if row.get("predecessor") != expected:
                raise ValueError(
                    f"component_orders[{order_id}] version {row_version}.predecessor must be {expected}; "
                    f"got {row.get('predecessor')}"
                )

    shipments = after.get("shipments") or {}
    for shipment_id, versions in shipments.items():
        rows = sorted(versions, key=lambda row: row.get("version", 0))
        if len({row.get("shipment_id") for row in rows}) != 1:
            raise ValueError(f"shipments[{shipment_id}] rows must all carry shipment_id {shipment_id!r}")
        fixed = {(row.get("order_id"), row.get("order_version"), row.get("hospital_id"), row.get("courier_id")) for row in rows}
        if len(fixed) != 1:
            raise ValueError(
                f"shipments[{shipment_id}] must keep order_id, order_version, hospital_id and courier_id fixed "
                f"across versions; found {sorted(fixed)}"
            )
        seen_shipment_versions: List[int] = []
        for row in rows:
            row_version = row.get("version")
            if not _is_int(row_version) or row_version < 1:
                raise ValueError(
                    f"shipments[{shipment_id}] version must be an integer of at least 1; got {row_version!r}"
                )
            if row_version in seen_shipment_versions:
                raise ValueError(f"shipments[{shipment_id}] repeats version {row_version}")
            seen_shipment_versions.append(row_version)
            expected = None if row_version == 1 else {"shipment_id": shipment_id, "version": row_version - 1}
            if row.get("predecessor") != expected:
                raise ValueError(
                    f"shipments[{shipment_id}] version {row_version}.predecessor must be {expected}; "
                    f"got {row.get('predecessor')}"
                )
            components = row.get("components") or []
            if row.get("total_units") != len(components):
                raise ValueError(
                    f"shipments[{shipment_id}] version {row_version}.total_units must equal the number of components "
                    f"({len(components)}); got {row.get('total_units')}"
                )
            unit_ids = [component.get("unit_id") for component in components]
            if len(unit_ids) != len(set(unit_ids)):
                raise ValueError(f"shipments[{shipment_id}] version {row_version}.components repeats a unit_id")

    deliveries = after.get("deliveries") or {}
    for delivery_id, versions in deliveries.items():
        rows = sorted(versions, key=lambda row: row.get("version", 0))
        fixed = {
            (row.get("shipment_id"), row.get("shipment_version"), row.get("hospital_id")) for row in rows
        }
        if len(fixed) != 1:
            raise ValueError(
                f"deliveries[{delivery_id}] must keep shipment_id, shipment_version and hospital_id fixed across "
                f"versions; found {sorted(fixed)}"
            )
        delivery_times = [row.get("delivered_at") for row in rows]
        if any(not _same_instant(delivery_times[0], stamp) for stamp in delivery_times):
            raise ValueError(
                f"deliveries[{delivery_id}] must keep the same delivered_at instant across versions; "
                f"found {delivery_times}"
            )
        seen_delivery_versions: List[int] = []
        for row in rows:
            if row.get("delivery_id") != delivery_id:
                raise ValueError(f"deliveries[{delivery_id}].delivery_id must equal its key; got {row.get('delivery_id')!r}")
            row_version = row.get("version")
            if not _is_int(row_version) or row_version < 1:
                raise ValueError(
                    f"deliveries[{delivery_id}] version must be an integer of at least 1; got {row_version!r}"
                )
            if row_version in seen_delivery_versions:
                raise ValueError(f"deliveries[{delivery_id}] repeats version {row_version}")
            seen_delivery_versions.append(row_version)
            expected = None if row_version == 1 else {"delivery_id": delivery_id, "version": row_version - 1}
            if row.get("predecessor") != expected:
                raise ValueError(
                    f"deliveries[{delivery_id}] version {row_version}.predecessor must be {expected}; "
                    f"got {row.get('predecessor')}"
                )
            if row.get("temperature_min_c") > row.get("temperature_max_c"):
                raise ValueError(
                    f"deliveries[{delivery_id}] version {row_version}.temperature_min_c must not exceed "
                    f"temperature_max_c; got {row.get('temperature_min_c')} > {row.get('temperature_max_c')}"
                )
    inventory = after.get("inventory") or {}
    for unit_id, unit in inventory.items():
        if unit.get("unit_id") != unit_id:
            raise ValueError(f"inventory[{unit_id}].unit_id must equal its key; got {unit.get('unit_id')!r}")
        if unit.get("disposition") == "QUARANTINED" and unit.get("hold_reason") not in HOLD_REASONS:
            raise ValueError(
                f"inventory[{unit_id}].hold_reason is required when disposition is QUARANTINED and must be one of "
                f"{', '.join(HOLD_REASONS)}; got {unit.get('hold_reason')!r}"
            )
        if unit.get("disposition") != "QUARANTINED" and unit.get("hold_reason") is not None:
            raise ValueError(
                f"inventory[{unit_id}].hold_reason must be absent unless disposition is QUARANTINED; "
                f"got {unit.get('hold_reason')!r} with disposition {unit.get('disposition')!r}"
            )
        if unit.get("disposition") not in DISPOSITIONS:
            raise ValueError(
                f"inventory[{unit_id}].disposition must be one of {', '.join(DISPOSITIONS)}; "
                f"got {unit.get('disposition')!r}"
            )
        if not any(
            shipment.get("version") == unit.get("shipment_version")
            for shipment in shipments.get(unit.get("shipment_id"), [])
        ):
            raise ValueError(
                f"inventory[{unit_id}] references shipment {unit.get('shipment_id')} version "
                f"{unit.get('shipment_version')}, which is not stored"
            )

    transfusions = after.get("transfusions") or {}
    for transfusion_id, record in transfusions.items():
        if record.get("transfusion_id") != transfusion_id:
            raise ValueError(
                f"transfusions[{transfusion_id}].transfusion_id must equal its key; "
                f"got {record.get('transfusion_id')!r}"
            )
        unit = inventory.get(record.get("unit_id"))
        if unit is None:
            raise ValueError(
                f"transfusions[{transfusion_id}].unit_id {record.get('unit_id')!r} is not an inventory unit"
            )
        if unit.get("disposition") != "TRANSFUSED":
            raise ValueError(
                f"transfusions[{transfusion_id}] requires inventory unit {record.get('unit_id')} disposition "
                f"TRANSFUSED; got {unit.get('disposition')!r}"
            )
        if (unit.get("shipment_id"), unit.get("shipment_version")) != (
            record.get("shipment_id"),
            record.get("shipment_version"),
        ):
            raise ValueError(
                f"transfusions[{transfusion_id}] must capture shipment {unit.get('shipment_id')} version "
                f"{unit.get('shipment_version')} from the unit"
            )
        if record.get("patient_id") not in patients:
            raise ValueError(
                f"transfusions[{transfusion_id}].patient_id {record.get('patient_id')!r} is not on the local chart"
            )

    reactions = after.get("reactions") or {}
    for reaction_id, versions in reactions.items():
        rows = sorted(versions, key=lambda row: row.get("version", 0))
        seen_reaction_versions: List[int] = []
        for row in rows:
            if row.get("reaction_id") != reaction_id:
                raise ValueError(f"reactions[{reaction_id}].reaction_id must equal its key; got {row.get('reaction_id')!r}")
            row_version = row.get("version")
            if not _is_int(row_version) or row_version < 1:
                raise ValueError(
                    f"reactions[{reaction_id}] version must be an integer of at least 1; got {row_version!r}"
                )
            if row_version in seen_reaction_versions:
                raise ValueError(f"reactions[{reaction_id}] repeats version {row_version}")
            seen_reaction_versions.append(row_version)
            expected = None if row_version == 1 else {"reaction_id": reaction_id, "version": row_version - 1}
            if row.get("predecessor") != expected:
                raise ValueError(
                    f"reactions[{reaction_id}] version {row_version}.predecessor must be {expected}; "
                    f"got {row.get('predecessor')}"
                )
            if row.get("hospital_id") != HOSPITAL_ID:
                raise ValueError(
                    f"reactions[{reaction_id}] version {row_version}.hospital_id must be {HOSPITAL_ID}; "
                    f"got {row.get('hospital_id')!r}"
                )
            match = None
            for record in transfusions.values():
                if record.get("unit_id") == row.get("unit_id") and _same_instant(
                    record.get("transfused_at", ""), row.get("transfused_at", "")
                ):
                    match = record
                    break
            if match is None:
                raise ValueError(
                    f"reactions[{reaction_id}] version {row_version}.unit_id {row.get('unit_id')!r} with transfused_at "
                    f"{row.get('transfused_at')!r} has no recorded transfusion"
                )
            for field_name in ("order_id", "shipment_id", "shipment_version", "transfused_at"):
                if row.get(field_name) != match.get(field_name):
                    raise ValueError(
                        f"reactions[{reaction_id}] version {row_version}.{field_name} must match transfusion "
                        f"{match.get('transfusion_id')} value {match.get(field_name)!r}; got {row.get(field_name)!r}"
                    )


# --------------------------------------------------------------------------------------
# Serializers for the public response contract
# --------------------------------------------------------------------------------------
def _order_wire(record: ComponentOrder) -> dict:
    payload = {
        "order_id": record.order_id,
        "version": record.version,
        "predecessor": _pred_dict(record.predecessor),
        "hospital_id": record.hospital_id,
        "requested_for": record.requested_for,
        "product_code": record.product_code,
        "abo_rh": record.abo_rh,
        "quantity": record.quantity,
        "priority": record.priority,
        "status": record.status,
    }
    if record.sent_at is not None:
        payload["sent_at"] = record.sent_at
    return payload


def _shipment_wire(record: ReceivedShipment) -> dict:
    return {
        "shipment_id": record.shipment_id,
        "version": record.version,
        "predecessor": _pred_dict(record.predecessor),
        "order_id": record.order_id,
        "order_version": record.order_version,
        "hospital_id": record.hospital_id,
        "courier_id": record.courier_id,
        "packed_at": record.packed_at,
        "total_units": record.total_units,
        "components": [component.model_dump() for component in record.components],
        "status": record.status,
    }


def _delivery_wire(record: ReceivedDelivery) -> dict:
    return {
        "delivery_id": record.delivery_id,
        "version": record.version,
        "predecessor": _pred_dict(record.predecessor),
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "hospital_id": record.hospital_id,
        "courier_id": record.courier_id,
        "delivered_at": record.delivered_at,
        "temperature_min_c": record.temperature_min_c,
        "temperature_max_c": record.temperature_max_c,
        "condition": record.condition,
        "status": record.status,
    }


def _reaction_wire(record: TransfusionReaction) -> dict:
    return {
        "reaction_id": record.reaction_id,
        "version": record.version,
        "predecessor": _pred_dict(record.predecessor),
        "unit_id": record.unit_id,
        "order_id": record.order_id,
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "hospital_id": record.hospital_id,
        "transfused_at": record.transfused_at,
        "reaction_at": record.reaction_at,
        "signs": list(record.signs),
        "severity": record.severity,
        "status": record.status,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class SeabrookTransfusion:
    """Seabrook Medical Center transfusion service (SMC-SEABROOK) desk state and tools."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------- internal helpers ----------------------------
    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _local_today(self) -> date:
        return _pacific_date(self.config.current_time)

    def _next_order_id(self) -> str:
        year = self._local_today().year
        seq = self.config.order_seq
        while True:
            seq += 1
            candidate = f"BO-{year}-{seq:04d}"
            if candidate not in self.config.component_orders:
                break
        self.config.order_seq = seq
        return candidate

    def _next_transfusion_id(self) -> str:
        year = self._local_today().year
        seq = self.config.transfusion_seq
        while True:
            seq += 1
            candidate = f"TX-{year}-{seq:04d}"
            if candidate not in self.config.transfusions:
                break
        self.config.transfusion_seq = seq
        return candidate

    def _next_reaction_id(self) -> str:
        year = self._local_today().year
        seq = self.config.reaction_seq
        while True:
            seq += 1
            candidate = f"AR-{year}-{seq:04d}"
            if candidate not in self.config.reactions:
                break
        self.config.reaction_seq = seq
        return candidate

    def _source_current(self, unit: BloodInventoryUnit) -> bool:
        shipments = self.config.shipments.get(unit.shipment_id) or []
        if not shipments:
            return False
        current_shipment = max(shipments, key=lambda row: row.version)
        if current_shipment.version != unit.shipment_version:
            return False
        deliveries = self.config.deliveries.get(unit.delivery_id) or []
        if not deliveries:
            return False
        current_delivery = max(deliveries, key=lambda row: row.version)
        return (
            current_delivery.status == "DELIVERED"
            and current_delivery.condition == "ACCEPTABLE"
            and current_delivery.shipment_version == unit.shipment_version
        )

    def _inventory_wire(self, unit: BloodInventoryUnit) -> dict:
        expired = self._local_today() > _parse_date(unit.expiration_date)
        source_current = self._source_current(unit)
        payload = {
            "unit_id": unit.unit_id,
            "product_code": unit.product_code,
            "abo_rh": unit.abo_rh,
            "expiration_date": unit.expiration_date,
            "storage_temp_c": unit.storage_temp_c,
            "shipment_id": unit.shipment_id,
            "shipment_version": unit.shipment_version,
            "order_id": unit.order_id,
            "order_version": unit.order_version,
            "delivery_id": unit.delivery_id,
            "delivery_version": unit.delivery_version,
            "accepted_at": unit.accepted_at,
            "disposition": unit.disposition,
        }
        if unit.hold_reason is not None:
            payload["hold_reason"] = unit.hold_reason
        payload["expired"] = expired
        payload["source_current"] = source_current
        payload["available_for_transfusion"] = (
            unit.disposition == "IN_STOCK" and not expired and source_current
        )
        return payload

    def _matching_transfusion(self, record: TransfusionReaction) -> Optional[TransfusionRecord]:
        for transfusion in self.config.transfusions.values():
            if (
                transfusion.unit_id == record.unit_id
                and transfusion.order_id == record.order_id
                and transfusion.shipment_id == record.shipment_id
                and transfusion.shipment_version == record.shipment_version
                and _same_instant(transfusion.transfused_at, record.transfused_at)
            ):
                return transfusion
        return None

    # ---------------------------- component orders ----------------------------
    @tool
    def create_component_order(
        self,
        hospital_id: str,
        requested_for: str,
        product_code: ProductCode,
        abo_rh: AboRh,
        quantity: int,
        priority: Priority,
    ) -> dict:
        """Create an unsent component-order draft for the hospital's own blood need (no peer write yet).

        Args:
            hospital_id: Must be SMC-SEABROOK, the hospital's own facility code.
            requested_for: Calendar date YYYY-MM-DD in America/Los_Angeles, not before today's local date.
            product_code: RBC, FFP, or PLT.
            abo_rh: One of A+, A-, B+, B-, AB+, AB-, O+, O-.
            quantity: Positive integer number of units.
            priority: ROUTINE or STAT.

        Returns:
            The new draft order: order_id, version 1, predecessor null, the fixed hospital/product/ABO values,
            quantity, priority, status DRAFT and exported false. The order_id feeds update_component_order and
            export_component_order.
        """
        if not _is_text(hospital_id) or hospital_id != HOSPITAL_ID:
            return _err(
                "invalid_hospital_id",
                f"hospital_id must be {HOSPITAL_ID}, this hospital's own facility code.",
                "hospital_id",
            )
        if not _is_text(product_code) or product_code not in PRODUCT_CODES:
            return _err("invalid_product_code", "product_code must be RBC, FFP, or PLT.", "product_code")
        if not _is_text(abo_rh) or abo_rh not in ABO_RH_CODES:
            return _err(
                "invalid_abo_rh",
                "abo_rh must be one of A+, A-, B+, B-, AB+, AB-, O+, O-.",
                "abo_rh",
            )
        if not _is_int(quantity) or quantity <= 0:
            return _err("invalid_quantity", "quantity must be a positive integer.", "quantity")
        if not _is_text(priority) or priority not in PRIORITIES:
            return _err("invalid_priority", "priority must be ROUTINE or STAT.", "priority")
        try:
            requested = _parse_date(requested_for)
        except ValueError as exc:
            return _err("invalid_requested_for", f"requested_for {requested_for!r}: {exc}", "requested_for")
        today = self._local_today()
        if requested < today:
            return _err(
                "invalid_requested_for",
                f"requested_for must not be before the current America/Los_Angeles date {today.isoformat()}.",
                "requested_for",
            )
        order_id = self._next_order_id()
        record = ComponentOrder(
            order_id=order_id,
            version=1,
            predecessor=None,
            hospital_id=HOSPITAL_ID,
            requested_for=requested.isoformat(),
            product_code=product_code,
            abo_rh=abo_rh,
            quantity=quantity,
            priority=priority,
            status="DRAFT",
            sent_at=None,
            exported=False,
        )
        self.config.component_orders.setdefault(order_id, []).append(record)
        return _order_wire(record)

    @tool
    def update_component_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        requested_for: Optional[str] = None,
        priority: Optional[Priority] = None,
        discard: bool = False,
    ) -> dict:
        """Correct or discard the current unsent order version, or stage a versioned correction of a sent order.

        Args:
            order_id: ComponentOrder business ID from create_component_order or list_component_orders.
            quantity: New positive integer quantity; optional.
            requested_for: New calendar date YYYY-MM-DD in America/Los_Angeles, not before today; optional.
            priority: New priority ROUTINE or STAT; optional.
            discard: If true, discard the current unexported version instead of editing it; default false.

        Returns:
            The edited or newly staged version (predecessor names the prior version). With discard true it
            returns {order_id, discarded: true, record}, where record is the remaining current version or null.
            product_code, abo_rh and hospital_id cannot be changed; cancel and reissue instead.
        """
        if not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be a ComponentOrder business ID.", "order_id")
        versions = self.config.component_orders.get(order_id)
        if not versions:
            return _err("order_not_found", f"No component order with order_id {order_id!r}.", "order_id")
        if not isinstance(discard, bool):
            return _err("invalid_discard", "discard must be true or false.", "discard")
        current = max(versions, key=lambda row: row.version)

        new_quantity = current.quantity
        if quantity is not None:
            if not _is_int(quantity) or quantity <= 0:
                return _err("invalid_quantity", "quantity must be a positive integer.", "quantity")
            new_quantity = quantity
        new_requested = current.requested_for
        if requested_for is not None:
            try:
                parsed = _parse_date(requested_for)
            except ValueError as exc:
                return _err(
                    "invalid_requested_for", f"requested_for {requested_for!r}: {exc}", "requested_for"
                )
            today = self._local_today()
            if parsed < today:
                return _err(
                    "invalid_requested_for",
                    f"requested_for must not be before the current America/Los_Angeles date {today.isoformat()}.",
                    "requested_for",
                )
            new_requested = parsed.isoformat()
        new_priority = current.priority
        if priority is not None:
            if not _is_text(priority) or priority not in PRIORITIES:
                return _err("invalid_priority", "priority must be ROUTINE or STAT.", "priority")
            new_priority = priority

        if discard:
            if current.exported:
                return _err(
                    "nothing_to_discard",
                    f"order {order_id} version {current.version} is already exported and cannot be discarded; "
                    "stage a correction or cancellation instead.",
                    "discard",
                )
            versions.remove(current)
            if not versions:
                del self.config.component_orders[order_id]
                return {"order_id": order_id, "discarded": True, "record": None}
            remaining = max(versions, key=lambda row: row.version)
            return {"order_id": order_id, "discarded": True, "record": _order_wire(remaining)}

        if quantity is None and requested_for is None and priority is None:
            return _err(
                "no_changes",
                "Supply at least one of quantity, requested_for, or priority, or set discard=true.",
                None,
            )

        if current.status in ("CANCELLED", "FULFILLED"):
            return _err(
                "order_closed",
                f"order {order_id} version {current.version} is {current.status}; a CANCELLED or FULFILLED order "
                "cannot be corrected - issue a new order_id instead.",
                "order_id",
            )
        try:
            ComponentOrder(
                order_id=order_id,
                version=current.version,
                predecessor=_pred_dict(current.predecessor),
                hospital_id=current.hospital_id,
                requested_for=new_requested,
                product_code=current.product_code,
                abo_rh=current.abo_rh,
                quantity=new_quantity,
                priority=new_priority,
                status=current.status,
                sent_at=current.sent_at,
                exported=current.exported,
            )
        except ValidationError:
            return _err(
                "invalid_value",
                "the resulting order version is not a valid record; quantity must be a positive integer, priority "
                "must be ROUTINE or STAT, and product_code, abo_rh and hospital_id stay fixed.",
                None,
            )
        if not current.exported:
            current.quantity = new_quantity
            current.requested_for = new_requested
            current.priority = new_priority
            return _order_wire(current)
        staged = ComponentOrder(
            order_id=order_id,
            version=current.version + 1,
            predecessor=OrderPredecessor(order_id=order_id, version=current.version),
            hospital_id=current.hospital_id,
            requested_for=new_requested,
            product_code=current.product_code,
            abo_rh=current.abo_rh,
            quantity=new_quantity,
            priority=new_priority,
            status="DRAFT",
            sent_at=None,
            exported=False,
        )
        versions.append(staged)
        versions.sort(key=lambda row: row.version)
        return _order_wire(staged)

    @tool
    def cancel_component_order(self, order_id: str) -> dict:
        """Stage a CANCELLED version of an exported SENT order; export_component_order must then send it.

        Args:
            order_id: Exported ComponentOrder business ID to withdraw.

        Returns:
            The staged cancellation: same order_id with version+1, predecessor naming the prior version, the
            unchanged wire fields, status CANCELLED and exported false. Local drafts are discarded instead, and
            FULFILLED or already-cancelled orders are refused.
        """
        if not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be a ComponentOrder business ID.", "order_id")
        versions = self.config.component_orders.get(order_id)
        if not versions:
            return _err("order_not_found", f"No component order with order_id {order_id!r}.", "order_id")
        current = max(versions, key=lambda row: row.version)
        if current.status == "DRAFT" and not current.exported:
            return _err(
                "order_not_sent",
                f"order {order_id} version {current.version} is an unexported draft; discard it with "
                "update_component_order(discard=true).",
                "order_id",
            )
        if current.status == "CANCELLED" and not current.exported:
            return _err(
                "cancellation_staged",
                f"order {order_id} version {current.version} already stages a CANCELLED wire; call "
                "export_component_order to send it.",
                "order_id",
            )
        if not current.exported or current.status != "SENT":
            return _err(
                "order_not_cancellable",
                f"order {order_id} version {current.version} is {current.status} (exported={current.exported}); "
                "only an exported SENT version can be cancelled.",
                "order_id",
            )
        staged = ComponentOrder(
            order_id=order_id,
            version=current.version + 1,
            predecessor=OrderPredecessor(order_id=order_id, version=current.version),
            hospital_id=current.hospital_id,
            requested_for=current.requested_for,
            product_code=current.product_code,
            abo_rh=current.abo_rh,
            quantity=current.quantity,
            priority=current.priority,
            status="CANCELLED",
            sent_at=None,
            exported=False,
        )
        versions.append(staged)
        versions.sort(key=lambda row: row.version)
        return _order_wire(staged)

    @tool
    def export_component_order(self, order_id: str) -> dict:
        """Emit the current unsent order version to NorthCoastBloodBank as the exact flat wire.

        Args:
            order_id: ComponentOrder business ID whose current unexported version should be sent.

        Returns:
            The wire with order_id, version, predecessor, hospital_id, requested_for, product_code, abo_rh,
            quantity, priority, status (SENT for a draft, CANCELLED for a staged cancellation) and sent_at set
            to the current instant. Already exported versions and expired requested_for dates are refused.
        """
        if not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be a ComponentOrder business ID.", "order_id")
        versions = self.config.component_orders.get(order_id)
        if not versions:
            return _err("order_not_found", f"No component order with order_id {order_id!r}.", "order_id")
        current = max(versions, key=lambda row: row.version)
        if current.exported:
            return _err(
                "already_exported",
                f"order {order_id} version {current.version} has already been exported; stage a correction or "
                "cancellation to send a new version.",
                "order_id",
            )
        if current.status == "DRAFT":
            try:
                requested = _parse_date(current.requested_for)
            except ValueError as exc:
                return _err(
                    "invalid_requested_for", f"requested_for {current.requested_for!r}: {exc}", "requested_for"
                )
            today = self._local_today()
            if requested < today:
                return _err(
                    "invalid_requested_for",
                    f"requested_for {current.requested_for} is before the current America/Los_Angeles date "
                    f"{today.isoformat()}; update the order before exporting.",
                    "requested_for",
                )
            current.status = "SENT"
        elif current.status != "CANCELLED":
            return _err(
                "order_not_exportable",
                f"order {order_id} version {current.version} has status {current.status}; only a DRAFT or staged "
                "CANCELLED version can be exported.",
                "order_id",
            )
        current.sent_at = _fmt_utc(self._now())
        current.exported = True
        return _order_wire(current)

    @tool
    def list_component_orders(
        self,
        order_id: Optional[str] = None,
        status: Optional[OrderStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read every component-order version and draft, newest versions included, with status and export flag.

        Args:
            order_id: Optional ComponentOrder business ID filter.
            status: Optional status filter: DRAFT, SENT, CANCELLED, or FULFILLED.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} where each item carries the eleven order wire fields plus exported;
            sent_at is present only on exported versions. Items are ordered by order_id then version.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        if status is not None and (not _is_text(status) or status not in ORDER_STATUSES):
            return _err("invalid_status", "status must be DRAFT, SENT, CANCELLED, or FULFILLED.", "status")
        if order_id is not None and not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be a ComponentOrder business ID.", "order_id")
        rows: List[ComponentOrder] = []
        for business_id in sorted(self.config.component_orders):
            if order_id is not None and business_id != order_id:
                continue
            for record in sorted(self.config.component_orders[business_id], key=lambda row: row.version):
                if status is not None and record.status != status:
                    continue
                rows.append(record)
        page = rows[offset : offset + limit]
        items = []
        for record in page:
            item = _order_wire(record)
            item["exported"] = record.exported
            items.append(item)
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    # ---------------------------- inbound wires ----------------------------
    @tool
    def import_component_shipment(
        self,
        shipment_id: str,
        version: int,
        predecessor: Optional[Dict[str, Union[str, int]]],
        order_id: str,
        order_version: int,
        hospital_id: str,
        courier_id: str,
        packed_at: str,
        total_units: int,
        components: List[Dict[str, Union[str, int, float]]],
        status: ShipmentStatus,
    ) -> dict:
        """Import one version of the blood center's Shipment wire exactly as received, storing every version.

        Args:
            shipment_id: Shipment business ID from the wire.
            version: Integer version starting at 1.
            predecessor: Null on version 1; otherwise {"shipment_id": shipment_id, "version": version-1}.
            order_id: ComponentOrder business ID this shipment fulfils.
            order_version: ComponentOrder version authorized by this shipment.
            hospital_id: Must be SMC-SEABROOK.
            courier_id: Courier facility code; CCC-DISPATCH on the shared wire.
            packed_at: ISO 8601 UTC packing instant.
            total_units: Integer unit count; must equal the number of components.
            components: Array of {unit_id, product_code, abo_rh, expiration_date, storage_temp_c}.
            status: PACKED, IN_TRANSIT, DELIVERED, CANCELLED, or EXCEPTION.

        Returns:
            The stored wire with every field preserved. The highest version becomes current; a late lower version
            stays readable history, an exact duplicate is refused without a write, packing before the referenced
            order version's sent_at is refused, and a current superseding, CANCELLED, or EXCEPTION version
            quarantines not-yet-transfused units from that shipment.
        """
        if not _is_text(shipment_id):
            return _err("invalid_shipment_id", "shipment_id must be the Shipment business ID.", "shipment_id")
        if not _is_int(version) or version < 1:
            return _err("invalid_version", "version must be an integer of at least 1.", "version")
        predecessor_model, predecessor_error = _check_predecessor(
            predecessor, "shipment_id", shipment_id, version, ShipmentPredecessor
        )
        if predecessor_error is not None:
            return predecessor_error
        if not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be the ComponentOrder business ID.", "order_id")
        if not _is_int(order_version) or order_version < 1:
            return _err("invalid_order_version", "order_version must be an integer of at least 1.", "order_version")
        if not _is_text(hospital_id) or hospital_id != HOSPITAL_ID:
            return _err("invalid_hospital_id", f"hospital_id must be {HOSPITAL_ID}.", "hospital_id")
        if not _is_text(courier_id) or courier_id != COURIER_ID:
            return _err("invalid_courier_id", f"courier_id must be {COURIER_ID}.", "courier_id")
        try:
            packed_dt = _parse_utc(packed_at)
        except ValueError as exc:
            return _err("invalid_packed_at", f"packed_at {packed_at!r}: {exc}", "packed_at")
        authorised_order = next(
            (row for row in (self.config.component_orders.get(order_id) or []) if row.version == order_version),
            None,
        )
        if authorised_order is not None:
            if not authorised_order.exported or authorised_order.sent_at is None:
                return _err(
                    "order_not_sent",
                    f"component order {order_id} version {order_version} has not been exported, so no shipment can "
                    "fulfil it.",
                    "order_version",
                )
            try:
                order_sent_dt = _parse_utc(authorised_order.sent_at)
            except ValueError:
                return _err(
                    "invalid_sent_at",
                    f"component order {order_id} version {order_version} carries no valid sent_at; re-export it.",
                    "order_version",
                )
            if packed_dt < order_sent_dt:
                return _err(
                    "shipment_before_order",
                    f"packed_at {packed_at} precedes sent_at {authorised_order.sent_at} of component order "
                    f"{order_id} version {order_version}; a shipment cannot be packed before the order was sent.",
                    "packed_at",
                )
        if not _is_int(total_units) or total_units < 1:
            return _err("invalid_total_units", "total_units must be a positive integer.", "total_units")
        if not isinstance(components, list):
            return _err("invalid_components", "components must be an array of component objects.", "components")
        if total_units != len(components):
            return _err(
                "invalid_total_units",
                f"total_units {total_units} must equal the number of components ({len(components)}).",
                "total_units",
            )
        expected_keys = {"unit_id", "product_code", "abo_rh", "expiration_date", "storage_temp_c"}
        parsed_components: List[ShipmentComponent] = []
        seen_units: List[str] = []
        for index, component in enumerate(components):
            if not isinstance(component, dict):
                return _err("invalid_components", f"components[{index}] must be an object.", "components")
            if set(component.keys()) != expected_keys:
                return _err(
                    "invalid_components",
                    f"components[{index}] must carry exactly unit_id, product_code, abo_rh, expiration_date and "
                    f"storage_temp_c; got {sorted(component.keys())}.",
                    "components",
                )
            unit_id = component["unit_id"]
            if not _is_text(unit_id):
                return _err("invalid_components", f"components[{index}].unit_id must be a non-empty string.", "components")
            if unit_id in seen_units:
                return _err("invalid_components", f"components repeats unit_id {unit_id!r}.", "components")
            code = component["product_code"]
            if not _is_text(code) or code not in PRODUCT_CODES:
                return _err(
                    "invalid_components",
                    f"components[{index}].product_code must be RBC, FFP, or PLT; got {code!r}.",
                    "components",
                )
            abo = component["abo_rh"]
            if not _is_text(abo) or abo not in ABO_RH_CODES:
                return _err(
                    "invalid_components",
                    f"components[{index}].abo_rh must be one of A+, A-, B+, B-, AB+, AB-, O+, O-; got {abo!r}.",
                    "components",
                )
            try:
                expiration = _parse_date(component["expiration_date"])
            except ValueError as exc:
                return _err(
                    "invalid_components",
                    f"components[{index}].expiration_date {component['expiration_date']!r}: {exc}",
                    "components",
                )
            temperature = component["storage_temp_c"]
            if not _is_number(temperature):
                return _err(
                    "invalid_components",
                    f"components[{index}].storage_temp_c must be a finite number of degrees Celsius.",
                    "components",
                )
            seen_units.append(unit_id)
            parsed_components.append(
                ShipmentComponent(
                    unit_id=unit_id,
                    product_code=code,
                    abo_rh=abo,
                    expiration_date=expiration.isoformat(),
                    storage_temp_c=float(temperature),
                )
            )
        if not _is_text(status) or status not in SHIPMENT_STATUSES:
            return _err(
                "invalid_status",
                "status must be PACKED, IN_TRANSIT, DELIVERED, CANCELLED, or EXCEPTION.",
                "status",
            )

        existing = self.config.shipments.get(shipment_id) or []
        if any(row.version == version for row in existing):
            return _err(
                "duplicate_import",
                f"shipment {shipment_id} version {version} has already been imported.",
                "version",
            )
        for prior in existing:
            if prior.order_id != order_id or prior.order_version != order_version:
                return _err(
                    "fixed_field_mismatch",
                    f"shipment {shipment_id} version {prior.version} fixes order_id {prior.order_id!r} and "
                    f"order_version {prior.order_version}; a wrong order cancels the shipment and issues a new "
                    "shipment_id.",
                    "order_id",
                )
            if prior.hospital_id != hospital_id or prior.courier_id != courier_id:
                return _err(
                    "fixed_field_mismatch",
                    f"shipment {shipment_id} version {prior.version} fixes hospital_id {prior.hospital_id!r} and "
                    f"courier_id {prior.courier_id!r}.",
                    "courier_id",
                )
        record = ReceivedShipment(
            shipment_id=shipment_id,
            version=version,
            predecessor=predecessor_model,
            order_id=order_id,
            order_version=order_version,
            hospital_id=hospital_id,
            courier_id=courier_id,
            packed_at=_fmt_utc(packed_dt),
            total_units=total_units,
            components=parsed_components,
            status=status,
        )
        existing.append(record)
        existing.sort(key=lambda row: row.version)
        self.config.shipments[shipment_id] = existing

        if max(row.version for row in existing) == version:
            for unit in self.config.inventory.values():
                if unit.disposition == "TRANSFUSED" or unit.shipment_id != shipment_id:
                    continue
                if unit.shipment_version < version:
                    unit.disposition = "QUARANTINED"
                    unit.hold_reason = "SHIPMENT_SUPERSEDED"
                elif unit.shipment_version == version and status == "CANCELLED":
                    unit.disposition = "QUARANTINED"
                    unit.hold_reason = "SHIPMENT_CANCELLED"
                elif unit.shipment_version == version and status == "EXCEPTION":
                    unit.disposition = "QUARANTINED"
                    unit.hold_reason = "SHIPMENT_EXCEPTION"
        return _shipment_wire(record)

    @tool
    def import_delivery_confirmation(
        self,
        delivery_id: str,
        version: int,
        predecessor: Optional[Dict[str, Union[str, int]]],
        shipment_id: str,
        shipment_version: int,
        hospital_id: str,
        courier_id: str,
        delivered_at: str,
        temperature_min_c: float,
        temperature_max_c: float,
        condition: DeliveryCondition,
        status: DeliveryStatus,
    ) -> dict:
        """Import one version of the courier's DeliveryConfirmation wire exactly as received.

        Args:
            delivery_id: Delivery business ID from the wire.
            version: Integer version starting at 1.
            predecessor: Null on version 1; otherwise {"delivery_id": delivery_id, "version": version-1}.
            shipment_id: Shipment business ID delivered.
            shipment_version: Shipment version delivered.
            hospital_id: Must be SMC-SEABROOK.
            courier_id: Courier facility code; CCC-DISPATCH on the shared wire.
            delivered_at: ISO 8601 UTC delivery instant.
            temperature_min_c: Minimum observed temperature in degrees Celsius.
            temperature_max_c: Maximum observed temperature in degrees Celsius.
            condition: ACCEPTABLE, EXCURSION, or REJECTED.
            status: DELIVERED or VOID.

        Returns:
            The stored wire with every field preserved. The highest version becomes current; a duplicate, a
            delivered_at after the current instant, or a delivery preceding its shipment's packing or the
            referenced order version's sent_at is refused without a write, and a current VOID, EXCURSION, or
            REJECTED version quarantines not-yet-transfused units from that delivery until a fresh
            record_unit_acceptance restores them.
        """
        if not _is_text(delivery_id):
            return _err("invalid_delivery_id", "delivery_id must be the DeliveryConfirmation business ID.", "delivery_id")
        if not _is_int(version) or version < 1:
            return _err("invalid_version", "version must be an integer of at least 1.", "version")
        predecessor_model, predecessor_error = _check_predecessor(
            predecessor, "delivery_id", delivery_id, version, DeliveryPredecessor
        )
        if predecessor_error is not None:
            return predecessor_error
        if not _is_text(shipment_id):
            return _err("invalid_shipment_id", "shipment_id must be the Shipment business ID.", "shipment_id")
        if not _is_int(shipment_version) or shipment_version < 1:
            return _err(
                "invalid_shipment_version", "shipment_version must be an integer of at least 1.", "shipment_version"
            )
        if not _is_text(hospital_id) or hospital_id != HOSPITAL_ID:
            return _err("invalid_hospital_id", f"hospital_id must be {HOSPITAL_ID}.", "hospital_id")
        if not _is_text(courier_id) or courier_id != COURIER_ID:
            return _err("invalid_courier_id", f"courier_id must be {COURIER_ID}.", "courier_id")
        try:
            delivered_dt = _parse_utc(delivered_at)
        except ValueError as exc:
            return _err("invalid_delivered_at", f"delivered_at {delivered_at!r}: {exc}", "delivered_at")
        if delivered_dt > self._now():
            return _err(
                "invalid_delivered_at",
                f"delivered_at {delivered_at} is after the current instant {self.config.current_time}; a delivery "
                "confirmation cannot take effect in the future.",
                "delivered_at",
            )
        shipped_row = next(
            (row for row in (self.config.shipments.get(shipment_id) or []) if row.version == shipment_version),
            None,
        )
        if shipped_row is not None:
            try:
                shipped_packed_dt = _parse_utc(shipped_row.packed_at)
            except ValueError:
                shipped_packed_dt = None
            if shipped_packed_dt is not None and delivered_dt < shipped_packed_dt:
                return _err(
                    "delivery_before_packing",
                    f"delivered_at {delivered_at} precedes packed_at {shipped_row.packed_at} of shipment "
                    f"{shipment_id} version {shipment_version}.",
                    "delivered_at",
                )
            shipped_order = next(
                (
                    row
                    for row in (self.config.component_orders.get(shipped_row.order_id) or [])
                    if row.version == shipped_row.order_version
                ),
                None,
            )
            if shipped_order is not None and shipped_order.sent_at is not None:
                try:
                    shipped_order_sent_dt = _parse_utc(shipped_order.sent_at)
                except ValueError:
                    shipped_order_sent_dt = None
                if shipped_order_sent_dt is not None and delivered_dt < shipped_order_sent_dt:
                    return _err(
                        "delivery_before_order",
                        f"delivered_at {delivered_at} precedes sent_at {shipped_order.sent_at} of component order "
                        f"{shipped_row.order_id} version {shipped_row.order_version}; a unit cannot be delivered "
                        "before the order authorizing it was sent.",
                        "delivered_at",
                    )
        if not _is_number(temperature_min_c):
            return _err("invalid_temperature_min_c", "temperature_min_c must be a finite number of degrees Celsius.", "temperature_min_c")
        if not _is_number(temperature_max_c):
            return _err("invalid_temperature_max_c", "temperature_max_c must be a finite number of degrees Celsius.", "temperature_max_c")
        if float(temperature_min_c) > float(temperature_max_c):
            return _err(
                "invalid_temperature_range",
                f"temperature_min_c ({temperature_min_c}) must not exceed temperature_max_c ({temperature_max_c}).",
                "temperature_min_c",
            )
        if not _is_text(condition) or condition not in DELIVERY_CONDITIONS:
            return _err("invalid_condition", "condition must be ACCEPTABLE, EXCURSION, or REJECTED.", "condition")
        if not _is_text(status) or status not in DELIVERY_STATUSES:
            return _err("invalid_status", "status must be DELIVERED or VOID.", "status")

        existing = self.config.deliveries.get(delivery_id) or []
        if any(row.version == version for row in existing):
            return _err(
                "duplicate_import",
                f"delivery {delivery_id} version {version} has already been imported.",
                "version",
            )
        for prior in existing:
            if prior.shipment_id != shipment_id or prior.shipment_version != shipment_version:
                return _err(
                    "fixed_field_mismatch",
                    f"delivery {delivery_id} version {prior.version} fixes shipment_id {prior.shipment_id!r} and "
                    f"shipment_version {prior.shipment_version}; a wrong shipment voids the delivery and issues a "
                    "new delivery_id.",
                    "shipment_id",
                )
            if prior.hospital_id != hospital_id:
                return _err(
                    "fixed_field_mismatch",
                    f"delivery {delivery_id} version {prior.version} fixes hospital_id {prior.hospital_id!r}.",
                    "hospital_id",
                )
            if not _same_instant(prior.delivered_at, delivered_at):
                return _err(
                    "fixed_field_mismatch",
                    f"delivery {delivery_id} version {prior.version} fixes delivered_at {prior.delivered_at}; a wrong "
                    "delivery time voids the delivery and issues a new delivery_id.",
                    "delivered_at",
                )
        record = ReceivedDelivery(
            delivery_id=delivery_id,
            version=version,
            predecessor=predecessor_model,
            shipment_id=shipment_id,
            shipment_version=shipment_version,
            hospital_id=hospital_id,
            courier_id=courier_id,
            delivered_at=_fmt_utc(delivered_dt),
            temperature_min_c=float(temperature_min_c),
            temperature_max_c=float(temperature_max_c),
            condition=condition,
            status=status,
        )
        existing.append(record)
        existing.sort(key=lambda row: row.version)
        self.config.deliveries[delivery_id] = existing

        if max(row.version for row in existing) == version:
            hold_reason = None
            if status == "VOID":
                hold_reason = "DELIVERY_VOID"
            elif condition == "EXCURSION":
                hold_reason = "EXCURSION"
            elif condition == "REJECTED":
                hold_reason = "REJECTED"
            if hold_reason is not None:
                for unit in self.config.inventory.values():
                    if unit.disposition == "TRANSFUSED" or unit.delivery_id != delivery_id:
                        continue
                    unit.disposition = "QUARANTINED"
                    unit.hold_reason = hold_reason
        return _delivery_wire(record)

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported Shipment versions with every wire field and a currentness flag.

        Args:
            shipment_id: Optional Shipment business ID filter.
            order_id: Optional ComponentOrder business ID filter.
            current_only: If true, return only the highest version of each shipment_id; default false.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} where each item carries the eleven shipment wire fields plus is_current.
            Items are ordered by shipment_id then version; a late lower version appears as non-current history.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        if not isinstance(current_only, bool):
            return _err("invalid_current_only", "current_only must be true or false.", "current_only")
        if shipment_id is not None and not _is_text(shipment_id):
            return _err("invalid_shipment_id", "shipment_id must be a Shipment business ID.", "shipment_id")
        if order_id is not None and not _is_text(order_id):
            return _err("invalid_order_id", "order_id must be a ComponentOrder business ID.", "order_id")
        rows = []
        for business_id in sorted(self.config.shipments):
            if shipment_id is not None and business_id != shipment_id:
                continue
            versions = sorted(self.config.shipments[business_id], key=lambda row: row.version)
            newest = max(versions, key=lambda row: row.version).version
            for record in versions:
                if order_id is not None and record.order_id != order_id:
                    continue
                if current_only and record.version != newest:
                    continue
                rows.append((record, record.version == newest))
        page = rows[offset : offset + limit]
        items = []
        for record, is_current in page:
            item = _shipment_wire(record)
            item["is_current"] = is_current
            items.append(item)
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported DeliveryConfirmation versions with every wire field and the currentness flag.

        Args:
            delivery_id: Optional DeliveryConfirmation business ID filter.
            shipment_id: Optional Shipment business ID filter.
            current_only: If true, return only the highest version of each delivery_id; default false.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} where each item carries the twelve delivery wire fields plus is_current.
            Items are ordered by delivery_id then version; the highest version is the custody evidence in force.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        if not isinstance(current_only, bool):
            return _err("invalid_current_only", "current_only must be true or false.", "current_only")
        if delivery_id is not None and not _is_text(delivery_id):
            return _err("invalid_delivery_id", "delivery_id must be a DeliveryConfirmation business ID.", "delivery_id")
        if shipment_id is not None and not _is_text(shipment_id):
            return _err("invalid_shipment_id", "shipment_id must be a Shipment business ID.", "shipment_id")
        rows = []
        for business_id in sorted(self.config.deliveries):
            if delivery_id is not None and business_id != delivery_id:
                continue
            versions = sorted(self.config.deliveries[business_id], key=lambda row: row.version)
            newest = max(versions, key=lambda row: row.version).version
            for record in versions:
                if shipment_id is not None and record.shipment_id != shipment_id:
                    continue
                if current_only and record.version != newest:
                    continue
                rows.append((record, record.version == newest))
        page = rows[offset : offset + limit]
        items = []
        for record, is_current in page:
            item = _delivery_wire(record)
            item["is_current"] = is_current
            items.append(item)
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    # ---------------------------- acceptance and inventory ----------------------------
    @tool
    def record_unit_acceptance(self, delivery_id: str, unit_id: str) -> dict:
        """Record the hospital's per-unit acceptance or hold from a current delivery and current shipment.

        Args:
            delivery_id: Current DeliveryConfirmation business ID from import_delivery_confirmation or
                list_delivery_confirmations.
            unit_id: Unit to accept, which must be listed on the current shipment version the delivery covers.

        Returns:
            The BloodInventoryUnit with disposition IN_STOCK when the delivery is ACCEPTABLE and status DELIVERED,
            or QUARANTINED with hold_reason EXCURSION, REJECTED, or SHIPMENT_EXCEPTION (a hold is a successful
            result). IN_STOCK acceptance also sets that order version FULFILLED locally. A delivery that is not yet
            effective, or a shipment packed or delivered before the referenced order version's sent_at, is refused.
        """
        if not _is_text(delivery_id):
            return _err("invalid_delivery_id", "delivery_id must be a DeliveryConfirmation business ID.", "delivery_id")
        if not _is_text(unit_id):
            return _err("invalid_unit_id", "unit_id must be the blood center unit key.", "unit_id")
        versions = self.config.deliveries.get(delivery_id)
        if not versions:
            return _err(
                "delivery_not_found",
                f"No imported delivery confirmation with delivery_id {delivery_id!r}.",
                "delivery_id",
            )
        delivery = max(versions, key=lambda row: row.version)
        if delivery.status != "DELIVERED":
            return _err(
                "delivery_void",
                f"delivery {delivery_id} version {delivery.version} has status {delivery.status}; custody cannot be "
                "recorded from a voided confirmation.",
                "delivery_id",
            )
        shipments = self.config.shipments.get(delivery.shipment_id) or []
        if not shipments:
            return _err(
                "shipment_not_found",
                f"shipment {delivery.shipment_id} has not been imported; import the Shipment wire before accepting "
                "units.",
                "delivery_id",
            )
        shipment = max(shipments, key=lambda row: row.version)
        if shipment.version != delivery.shipment_version:
            return _err(
                "superseded_shipment",
                f"delivery {delivery_id} version {delivery.version} covers shipment {delivery.shipment_id} version "
                f"{delivery.shipment_version}, but the current shipment version is {shipment.version}.",
                "delivery_id",
            )
        if shipment.status == "CANCELLED":
            return _err(
                "shipment_cancelled",
                f"shipment {shipment.shipment_id} version {shipment.version} is CANCELLED; its units cannot be "
                "accepted.",
                "unit_id",
            )
        try:
            delivered_dt = _parse_utc(delivery.delivered_at)
        except ValueError:
            return _err(
                "invalid_delivered_at",
                f"delivery {delivery_id} version {delivery.version} carries no valid delivered_at; re-import the "
                "DeliveryConfirmation wire.",
                "delivery_id",
            )
        try:
            packed_dt = _parse_utc(shipment.packed_at)
        except ValueError:
            return _err(
                "invalid_packed_at",
                f"shipment {shipment.shipment_id} version {shipment.version} carries no valid packed_at; re-import "
                "the Shipment wire.",
                "delivery_id",
            )
        now_dt = self._now()
        if delivered_dt > now_dt:
            return _err(
                "delivery_not_effective",
                f"delivery {delivery_id} version {delivery.version} records delivered_at {delivery.delivered_at}, "
                f"which is after the current instant {self.config.current_time}; custody cannot be recorded before "
                "the delivery takes effect.",
                "delivery_id",
            )
        if delivered_dt < packed_dt:
            return _err(
                "delivery_before_packing",
                f"delivery {delivery_id} version {delivery.version} records delivered_at {delivery.delivered_at}, "
                f"which precedes the packing instant {shipment.packed_at} of shipment {shipment.shipment_id} "
                f"version {shipment.version}.",
                "delivery_id",
            )
        component = next((row for row in shipment.components if row.unit_id == unit_id), None)
        if component is None:
            return _err(
                "unit_not_in_shipment",
                f"unit {unit_id} is not listed on shipment {shipment.shipment_id} version {shipment.version}.",
                "unit_id",
            )
        order_versions = self.config.component_orders.get(shipment.order_id) or []
        if not order_versions:
            return _err(
                "order_not_found",
                f"component order {shipment.order_id} referenced by shipment {shipment.shipment_id} is not in this "
                "hospital's records.",
                "unit_id",
            )
        order_row = next((row for row in order_versions if row.version == shipment.order_version), None)
        if order_row is None:
            return _err(
                "order_version_not_found",
                f"component order {shipment.order_id} version {shipment.order_version} was never sent by this "
                "hospital.",
                "unit_id",
            )
        if order_row.status not in ("SENT", "FULFILLED"):
            return _err(
                "order_not_authorized",
                f"component order {shipment.order_id} version {shipment.order_version} is {order_row.status}; only "
                "an exported SENT or FULFILLED version authorizes a shipment.",
                "unit_id",
            )
        current_order = max(order_versions, key=lambda row: row.version)
        if current_order.status == "CANCELLED":
            return _err(
                "order_cancelled",
                f"component order {shipment.order_id} current version {current_order.version} is CANCELLED.",
                "unit_id",
            )
        try:
            order_sent_dt = _parse_utc(order_row.sent_at) if order_row.sent_at is not None else None
        except ValueError:
            return _err(
                "invalid_sent_at",
                f"component order {shipment.order_id} version {shipment.order_version} carries no valid sent_at; "
                "re-export it before accepting units.",
                "unit_id",
            )
        if order_sent_dt is None:
            return _err(
                "order_not_sent",
                f"component order {shipment.order_id} version {shipment.order_version} has no sent_at; only an "
                "exported order version authorizes acceptance of its units.",
                "unit_id",
            )
        if packed_dt < order_sent_dt:
            return _err(
                "shipment_before_order",
                f"shipment {shipment.shipment_id} version {shipment.version} was packed at {shipment.packed_at}, "
                f"before component order {shipment.order_id} version {shipment.order_version} was sent at "
                f"{order_row.sent_at}; causality forbids acceptance.",
                "unit_id",
            )
        if delivered_dt < order_sent_dt:
            return _err(
                "delivery_before_order",
                f"delivery {delivery.delivery_id} version {delivery.version} occurred at {delivery.delivered_at}, "
                f"before component order {shipment.order_id} version {shipment.order_version} was sent at "
                f"{order_row.sent_at}; causality forbids acceptance.",
                "unit_id",
            )

        if shipment.status == "EXCEPTION":
            disposition, hold_reason = "QUARANTINED", "SHIPMENT_EXCEPTION"
        elif delivery.condition == "ACCEPTABLE":
            disposition, hold_reason = "IN_STOCK", None
        elif delivery.condition == "EXCURSION":
            disposition, hold_reason = "QUARANTINED", "EXCURSION"
        else:
            disposition, hold_reason = "QUARANTINED", "REJECTED"

        existing_unit = self.config.inventory.get(unit_id)
        if existing_unit is not None:
            if existing_unit.disposition == "TRANSFUSED":
                return _err(
                    "unit_already_transfused",
                    f"unit {unit_id} has already been transfused and cannot be accepted again.",
                    "unit_id",
                )
            if (
                existing_unit.disposition == "IN_STOCK"
                and existing_unit.delivery_id == delivery_id
                and existing_unit.delivery_version == delivery.version
            ):
                return _err(
                    "duplicate_acceptance",
                    f"unit {unit_id} is already accepted IN_STOCK from delivery {delivery_id} version "
                    f"{delivery.version}.",
                    "unit_id",
                )

        unit = BloodInventoryUnit(
            unit_id=unit_id,
            product_code=component.product_code,
            abo_rh=component.abo_rh,
            expiration_date=component.expiration_date,
            storage_temp_c=component.storage_temp_c,
            shipment_id=shipment.shipment_id,
            shipment_version=shipment.version,
            order_id=shipment.order_id,
            order_version=shipment.order_version,
            delivery_id=delivery.delivery_id,
            delivery_version=delivery.version,
            accepted_at=_fmt_utc(self._now()),
            disposition=disposition,
            hold_reason=hold_reason,
        )
        self.config.inventory[unit_id] = unit
        if disposition == "IN_STOCK" and order_row.status == "SENT":
            order_row.status = "FULFILLED"
        return self._inventory_wire(unit)

    @tool
    def list_inventory_units(
        self,
        unit_id: Optional[str] = None,
        order_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        disposition: Optional[Disposition] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read hospital blood inventory by unit, order, shipment, or disposition with expiry and source state.

        Args:
            unit_id: Optional unit identifier filter.
            order_id: Optional ComponentOrder business ID filter.
            shipment_id: Optional Shipment business ID filter.
            disposition: Optional disposition filter: IN_STOCK, QUARANTINED, or TRANSFUSED.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} with the stored unit fields plus hold_reason when quarantined, expired
            (current local date after expiration_date), source_current, and available_for_transfusion.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        for name, value in (("unit_id", unit_id), ("order_id", order_id), ("shipment_id", shipment_id)):
            if value is not None and not _is_text(value):
                return _err(f"invalid_{name}", f"{name} must be a non-empty string.", name)
        if disposition is not None and (not _is_text(disposition) or disposition not in DISPOSITIONS):
            return _err(
                "invalid_disposition",
                "disposition must be IN_STOCK, QUARANTINED, or TRANSFUSED.",
                "disposition",
            )
        rows = []
        for key in sorted(self.config.inventory):
            unit = self.config.inventory[key]
            if unit_id is not None and unit.unit_id != unit_id:
                continue
            if order_id is not None and unit.order_id != order_id:
                continue
            if shipment_id is not None and unit.shipment_id != shipment_id:
                continue
            if disposition is not None and unit.disposition != disposition:
                continue
            rows.append(unit)
        page = rows[offset : offset + limit]
        return {
            "items": [self._inventory_wire(unit) for unit in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # ---------------------------- transfusion ----------------------------
    @tool
    def record_transfusion(self, unit_id: str, patient_id: str, transfused_at: str) -> dict:
        """Record administration of one accepted, compatible, unexpired unit to a local patient.

        Args:
            unit_id: In-stock inventory unit to transfuse.
            patient_id: Local patient from list_patients.
            transfused_at: ISO 8601 UTC administration instant, not before the unit's accepted_at and not after
                the current instant.

        Returns:
            The TransfusionRecord with transfusion_id, unit, patient, transfused_at, recorded_at, and the order,
            shipment and shipment_version captured from the unit. The unit becomes TRANSFUSED and can never be
            restocked; held, expired, non-current, incompatible, or already transfused units are refused.
        """
        if not _is_text(unit_id):
            return _err("invalid_unit_id", "unit_id must be the blood center unit key.", "unit_id")
        if not _is_text(patient_id):
            return _err("invalid_patient_id", "patient_id must be a local patient identifier.", "patient_id")
        unit = self.config.inventory.get(unit_id)
        if unit is None:
            return _err(
                "unit_not_found",
                f"No inventory unit {unit_id!r}; accept it with record_unit_acceptance first.",
                "unit_id",
            )
        if unit.disposition == "TRANSFUSED":
            return _err("unit_already_transfused", f"unit {unit_id} has already been transfused.", "unit_id")
        if unit.disposition == "QUARANTINED":
            return _err(
                "unit_quarantined",
                f"unit {unit_id} is QUARANTINED with hold_reason {unit.hold_reason}; it is not transfusable until "
                "the blood center disposition and a fresh record_unit_acceptance.",
                "unit_id",
            )
        if unit.disposition != "IN_STOCK":
            return _err("unit_not_available", f"unit {unit_id} is {unit.disposition}, not IN_STOCK.", "unit_id")
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return _err(
                "patient_not_found",
                f"No local patient {patient_id!r}; list_patients shows the chart.",
                "patient_id",
            )
        try:
            transfused_dt = _parse_utc(transfused_at)
        except ValueError as exc:
            return _err("invalid_transfused_at", f"transfused_at {transfused_at!r}: {exc}", "transfused_at")
        try:
            accepted_dt = _parse_utc(unit.accepted_at)
        except ValueError:
            return _err(
                "invalid_accepted_at",
                f"unit {unit_id} has no valid acceptance instant; re-run record_unit_acceptance.",
                "unit_id",
            )
        if transfused_dt < accepted_dt:
            return _err(
                "invalid_transfused_at",
                f"transfused_at {transfused_at} precedes the unit's acceptance at {unit.accepted_at}.",
                "transfused_at",
            )
        if transfused_dt > self._now():
            return _err(
                "invalid_transfused_at",
                f"transfused_at {transfused_at} is after the current instant {self.config.current_time}.",
                "transfused_at",
            )
        local_day = _pacific_local(transfused_dt).date()
        if local_day > _parse_date(unit.expiration_date):
            return _err(
                "unit_expired",
                f"unit {unit_id} expired after {unit.expiration_date} and cannot be transfused on "
                f"{local_day.isoformat()}.",
                "unit_id",
            )
        if not self._source_current(unit):
            return _err(
                "unit_source_not_current",
                f"unit {unit_id} no longer matches a current ACCEPTABLE delivery for shipment {unit.shipment_id} "
                f"version {unit.shipment_version}; re-accept it with record_unit_acceptance.",
                "unit_id",
            )
        compatible = COMPATIBLE_DONORS.get(patient.abo_rh, ())
        if unit.abo_rh not in compatible:
            return _err(
                "incompatible_abo_rh",
                f"unit {unit_id} is {unit.abo_rh} and patient {patient_id} is {patient.abo_rh}; accepted donor "
                f"ABO/Rh values for this recipient are {', '.join(compatible)}.",
                "unit_id",
            )
        for record in self.config.transfusions.values():
            if record.unit_id == unit_id:
                return _err(
                    "unit_already_transfused",
                    f"unit {unit_id} is already recorded on transfusion {record.transfusion_id}.",
                    "unit_id",
                )
        transfusion_id = self._next_transfusion_id()
        record = TransfusionRecord(
            transfusion_id=transfusion_id,
            unit_id=unit_id,
            patient_id=patient_id,
            transfused_at=_fmt_utc(transfused_dt),
            recorded_at=_fmt_utc(self._now()),
            order_id=unit.order_id,
            shipment_id=unit.shipment_id,
            shipment_version=unit.shipment_version,
        )
        self.config.transfusions[transfusion_id] = record
        unit.disposition = "TRANSFUSED"
        unit.hold_reason = None
        return record.model_dump()

    @tool
    def list_transfusion_records(
        self,
        transfusion_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read transfusion records to verify the unit, patient, order and shipment/version a reaction derives from.

        Args:
            transfusion_id: Optional TransfusionRecord business ID filter.
            unit_id: Optional transfused unit filter.
            patient_id: Optional patient filter.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} with transfusion_id, unit_id, patient_id, transfused_at, recorded_at,
            order_id, shipment_id and shipment_version for each record, ordered by transfusion_id.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        for name, value in (("transfusion_id", transfusion_id), ("unit_id", unit_id), ("patient_id", patient_id)):
            if value is not None and not _is_text(value):
                return _err(f"invalid_{name}", f"{name} must be a non-empty string.", name)
        rows = []
        for key in sorted(self.config.transfusions):
            record = self.config.transfusions[key]
            if transfusion_id is not None and record.transfusion_id != transfusion_id:
                continue
            if unit_id is not None and record.unit_id != unit_id:
                continue
            if patient_id is not None and record.patient_id != patient_id:
                continue
            rows.append(record)
        page = rows[offset : offset + limit]
        return {
            "items": [record.model_dump() for record in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # ---------------------------- reaction reporting ----------------------------
    @tool
    def create_reaction_draft(
        self,
        transfusion_id: str,
        reaction_at: str,
        signs: List[SignCode],
        severity: ReactionSeverity,
    ) -> dict:
        """Draft a reaction report for an existing transfusion record; export later emits the wire.

        Args:
            transfusion_id: TransfusionRecord business ID from record_transfusion or list_transfusion_records.
            reaction_at: ISO 8601 UTC reaction onset, at or after transfused_at and not after the current instant.
            signs: Non-empty array of strings from FEVER, CHILLS, RIGORS, URTICARIA, PRURITUS, DYSPNEA, HYPOXIA,
                HYPOTENSION, TACHYCARDIA, NAUSEA, PAIN, HEMOGLOBINURIA, OLIGURIA.
            severity: MILD, MODERATE, or SEVERE.

        Returns:
            The version 1 DRAFT with reaction_id, unit, order, shipment, shipment_version, hospital,
            transfused_at derived from the transfusion, plus reaction_at, signs, severity and exported false.
            A second non-VOID report for the same unit is refused until the prior one is exported as VOID.
        """
        if not _is_text(transfusion_id):
            return _err("invalid_transfusion_id", "transfusion_id must be a TransfusionRecord business ID.", "transfusion_id")
        transfusion = self.config.transfusions.get(transfusion_id)
        if transfusion is None:
            return _err(
                "transfusion_not_found",
                f"No transfusion record {transfusion_id!r}; record the administration with record_transfusion first.",
                "transfusion_id",
            )
        try:
            reaction_dt = _parse_utc(reaction_at)
        except ValueError as exc:
            return _err("invalid_reaction_at", f"reaction_at {reaction_at!r}: {exc}", "reaction_at")
        try:
            transfused_dt = _parse_utc(transfusion.transfused_at)
        except ValueError:
            return _err(
                "invalid_transfused_at",
                f"transfusion {transfusion_id} carries no valid transfused_at.",
                "transfusion_id",
            )
        if reaction_dt < transfused_dt:
            return _err(
                "invalid_reaction_at",
                f"reaction_at {reaction_at} precedes the transfusion at {transfusion.transfused_at}.",
                "reaction_at",
            )
        if reaction_dt > self._now():
            return _err(
                "invalid_reaction_at",
                f"reaction_at {reaction_at} is after the current instant {self.config.current_time}.",
                "reaction_at",
            )
        cleaned_signs, signs_error = _validate_signs(signs)
        if signs_error is not None:
            return signs_error
        if not _is_text(severity) or severity not in SEVERITIES:
            return _err("invalid_severity", "severity must be MILD, MODERATE, or SEVERE.", "severity")

        for business_id in sorted(self.config.reactions):
            versions = self.config.reactions[business_id]
            current = max(versions, key=lambda row: row.version)
            if current.unit_id != transfusion.unit_id:
                continue
            if current.status == "VOID" and current.exported:
                continue
            if current.status == "VOID":
                return _err(
                    "reaction_void_pending",
                    f"reaction {business_id} version {current.version} stages a VOID that has not been exported; "
                    f"call export_transfusion_reaction({business_id!r}) before issuing a new reaction_id.",
                    "transfusion_id",
                )
            return _err(
                "duplicate_reaction",
                f"unit {transfusion.unit_id} already has reaction report {business_id} version {current.version} "
                f"({current.status}); correct it with update_reaction_draft or retire it with "
                "void_transfusion_reaction.",
                "transfusion_id",
            )

        reaction_id = self._next_reaction_id()
        record = TransfusionReaction(
            reaction_id=reaction_id,
            version=1,
            predecessor=None,
            unit_id=transfusion.unit_id,
            order_id=transfusion.order_id,
            shipment_id=transfusion.shipment_id,
            shipment_version=transfusion.shipment_version,
            hospital_id=HOSPITAL_ID,
            transfused_at=transfusion.transfused_at,
            reaction_at=_fmt_utc(reaction_dt),
            signs=cleaned_signs,
            severity=severity,
            status="DRAFT",
            exported=False,
        )
        self.config.reactions[reaction_id] = [record]
        return _reaction_wire(record)

    @tool
    def update_reaction_draft(
        self,
        reaction_id: str,
        signs: Optional[List[SignCode]] = None,
        severity: Optional[ReactionSeverity] = None,
        reaction_at: Optional[str] = None,
        discard: bool = False,
    ) -> dict:
        """Correct or discard an unsent reaction version, or stage a signs/severity correction of a sent report.

        Args:
            reaction_id: TransfusionReaction business ID.
            signs: New non-empty signs array from the local clinical-sign catalog; optional.
            severity: New severity MILD, MODERATE, or SEVERE; optional.
            reaction_at: New reaction onset for an unsent draft only; optional and refused on an exported report.
            discard: If true, discard the current unexported version instead of editing it; default false.

        Returns:
            The edited or newly staged version (predecessor names the prior version, status DRAFT, exported
            false). With discard true it returns {reaction_id, discarded: true, record}, where record is the
            remaining current version or null. VOID reports cannot be corrected.
        """
        if not _is_text(reaction_id):
            return _err("invalid_reaction_id", "reaction_id must be a TransfusionReaction business ID.", "reaction_id")
        versions = self.config.reactions.get(reaction_id)
        if not versions:
            return _err("reaction_not_found", f"No reaction report with reaction_id {reaction_id!r}.", "reaction_id")
        if not isinstance(discard, bool):
            return _err("invalid_discard", "discard must be true or false.", "discard")
        current = max(versions, key=lambda row: row.version)

        new_signs = list(current.signs)
        if signs is not None:
            cleaned_signs, signs_error = _validate_signs(signs)
            if signs_error is not None:
                return signs_error
            new_signs = cleaned_signs
        new_severity = current.severity
        if severity is not None:
            if not _is_text(severity) or severity not in SEVERITIES:
                return _err("invalid_severity", "severity must be MILD, MODERATE, or SEVERE.", "severity")
            new_severity = severity
        parsed_reaction_at: Optional[str] = None
        if reaction_at is not None:
            try:
                reaction_dt = _parse_utc(reaction_at)
            except ValueError as exc:
                return _err("invalid_reaction_at", f"reaction_at {reaction_at!r}: {exc}", "reaction_at")
            try:
                transfused_dt = _parse_utc(current.transfused_at)
            except ValueError:
                return _err(
                    "invalid_transfused_at",
                    f"reaction {reaction_id} carries no valid transfused_at.",
                    "reaction_id",
                )
            if reaction_dt < transfused_dt:
                return _err(
                    "invalid_reaction_at",
                    f"reaction_at {reaction_at} precedes the transfusion at {current.transfused_at}.",
                    "reaction_at",
                )
            if reaction_dt > self._now():
                return _err(
                    "invalid_reaction_at",
                    f"reaction_at {reaction_at} is after the current instant {self.config.current_time}.",
                    "reaction_at",
                )
            parsed_reaction_at = reaction_at

        if discard:
            if current.exported:
                return _err(
                    "nothing_to_discard",
                    f"reaction {reaction_id} version {current.version} is already exported and cannot be discarded; "
                    "stage a correction or a VOID version instead.",
                    "discard",
                )
            versions.remove(current)
            if not versions:
                del self.config.reactions[reaction_id]
                return {"reaction_id": reaction_id, "discarded": True, "record": None}
            remaining = max(versions, key=lambda row: row.version)
            return {"reaction_id": reaction_id, "discarded": True, "record": _reaction_wire(remaining)}

        if signs is None and severity is None and reaction_at is None:
            return _err(
                "no_changes",
                "Supply at least one of signs, severity, or reaction_at, or set discard=true.",
                None,
            )
        if current.status == "VOID":
            return _err(
                "reaction_void",
                f"reaction {reaction_id} version {current.version} is VOID and cannot be corrected; a wrong unit "
                "requires a new reaction_id after the VOID is exported.",
                "reaction_id",
            )
        if current.exported:
            if reaction_at is not None and not _same_instant(reaction_at, current.reaction_at):
                return _err(
                    "reaction_at_fixed",
                    f"reaction_at is fixed at {current.reaction_at} once version {current.version} is exported; "
                    "only signs and severity can be corrected.",
                    "reaction_at",
                )
            staged = TransfusionReaction(
                reaction_id=reaction_id,
                version=current.version + 1,
                predecessor=ReactionPredecessor(reaction_id=reaction_id, version=current.version),
                unit_id=current.unit_id,
                order_id=current.order_id,
                shipment_id=current.shipment_id,
                shipment_version=current.shipment_version,
                hospital_id=current.hospital_id,
                transfused_at=current.transfused_at,
                reaction_at=current.reaction_at,
                signs=new_signs,
                severity=new_severity,
                status="DRAFT",
                exported=False,
            )
            versions.append(staged)
            versions.sort(key=lambda row: row.version)
            return _reaction_wire(staged)

        if parsed_reaction_at is not None:
            current.reaction_at = _canonical_utc(parsed_reaction_at)
        current.signs = new_signs
        current.severity = new_severity
        return _reaction_wire(current)

    @tool
    def void_transfusion_reaction(self, reaction_id: str) -> dict:
        """Stage a VOID version of an exported reaction; export_transfusion_reaction must then send it.

        Args:
            reaction_id: Exported TransfusionReaction business ID to retire.

        Returns:
            The staged VOID: same reaction_id with version+1, predecessor naming the prior version, the unchanged
            unit, shipment, transfused_at, reaction_at, signs and severity, status VOID and exported false. A
            wrong unit then needs a new reaction_id after this VOID is exported.
        """
        if not _is_text(reaction_id):
            return _err("invalid_reaction_id", "reaction_id must be a TransfusionReaction business ID.", "reaction_id")
        versions = self.config.reactions.get(reaction_id)
        if not versions:
            return _err("reaction_not_found", f"No reaction report with reaction_id {reaction_id!r}.", "reaction_id")
        current = max(versions, key=lambda row: row.version)
        if current.status == "DRAFT" and not current.exported:
            return _err(
                "reaction_not_sent",
                f"reaction {reaction_id} version {current.version} is an unexported draft; discard it with "
                "update_reaction_draft(discard=true).",
                "reaction_id",
            )
        if current.status == "VOID" and not current.exported:
            return _err(
                "void_staged",
                f"reaction {reaction_id} version {current.version} already stages a VOID wire; call "
                "export_transfusion_reaction to send it.",
                "reaction_id",
            )
        if not current.exported or current.status not in ("REPORTED", "CORRECTED"):
            return _err(
                "reaction_not_voidable",
                f"reaction {reaction_id} version {current.version} is {current.status} "
                f"(exported={current.exported}); only an exported REPORTED or CORRECTED report can be voided.",
                "reaction_id",
            )
        staged = TransfusionReaction(
            reaction_id=reaction_id,
            version=current.version + 1,
            predecessor=ReactionPredecessor(reaction_id=reaction_id, version=current.version),
            unit_id=current.unit_id,
            order_id=current.order_id,
            shipment_id=current.shipment_id,
            shipment_version=current.shipment_version,
            hospital_id=current.hospital_id,
            transfused_at=current.transfused_at,
            reaction_at=current.reaction_at,
            signs=list(current.signs),
            severity=current.severity,
            status="VOID",
            exported=False,
        )
        versions.append(staged)
        versions.sort(key=lambda row: row.version)
        return _reaction_wire(staged)

    @tool
    def export_transfusion_reaction(self, reaction_id: str) -> dict:
        """Emit the current unsent reaction version to NorthCoastBloodBank as the exact flat wire.

        Args:
            reaction_id: TransfusionReaction business ID whose current unexported version should be sent.

        Returns:
            The wire with reaction_id, version, predecessor, unit_id, order_id, shipment_id, shipment_version,
            hospital_id, transfused_at, reaction_at, signs, severity and status (REPORTED for version 1,
            CORRECTED for a higher correction, VOID for a staged void). An already exported version is refused.
        """
        if not _is_text(reaction_id):
            return _err("invalid_reaction_id", "reaction_id must be a TransfusionReaction business ID.", "reaction_id")
        versions = self.config.reactions.get(reaction_id)
        if not versions:
            return _err("reaction_not_found", f"No reaction report with reaction_id {reaction_id!r}.", "reaction_id")
        current = max(versions, key=lambda row: row.version)
        if current.exported:
            return _err(
                "already_exported",
                f"reaction {reaction_id} version {current.version} has already been exported; stage a correction or "
                "a VOID version to send a new one.",
                "reaction_id",
            )
        if current.status == "DRAFT":
            new_status = "REPORTED" if current.version == 1 else "CORRECTED"
        elif current.status == "VOID":
            new_status = "VOID"
        else:
            return _err(
                "reaction_not_exportable",
                f"reaction {reaction_id} version {current.version} has status {current.status}; only a DRAFT or "
                "staged VOID version can be exported.",
                "reaction_id",
            )
        try:
            reaction_dt = _parse_utc(current.reaction_at)
        except ValueError as exc:
            return _err("invalid_reaction_at", f"reaction_at {current.reaction_at!r}: {exc}", "reaction_at")
        try:
            transfused_dt = _parse_utc(current.transfused_at)
        except ValueError as exc:
            return _err(
                "invalid_transfused_at", f"transfused_at {current.transfused_at!r}: {exc}", "transfused_at"
            )
        if reaction_dt < transfused_dt:
            return _err(
                "invalid_reaction_at",
                f"reaction_at {current.reaction_at} precedes the transfusion at {current.transfused_at}.",
                "reaction_at",
            )
        if reaction_dt > self._now():
            return _err(
                "invalid_reaction_at",
                f"reaction_at {current.reaction_at} is after the current instant {self.config.current_time}.",
                "reaction_at",
            )
        cleaned_signs, signs_error = _validate_signs(list(current.signs))
        if signs_error is not None:
            return signs_error
        if current.severity not in SEVERITIES:
            return _err("invalid_severity", "severity must be MILD, MODERATE, or SEVERE.", "severity")
        if self._matching_transfusion(current) is None:
            return _err(
                "transfusion_mismatch",
                f"reaction {reaction_id} no longer matches a recorded transfusion for unit {current.unit_id} with "
                f"shipment {current.shipment_id} version {current.shipment_version} at {current.transfused_at}.",
                "reaction_id",
            )
        current.signs = cleaned_signs
        current.reaction_at = _fmt_utc(reaction_dt)
        current.status = new_status
        current.exported = True
        return _reaction_wire(current)

    @tool
    def list_reactions(
        self,
        reaction_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        status: Optional[ReactionRecordStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read all reaction versions and drafts with every wire field, export flag and currentness.

        Args:
            reaction_id: Optional TransfusionReaction business ID filter.
            unit_id: Optional transfused unit filter.
            status: Optional status filter: DRAFT, REPORTED, CORRECTED, or VOID.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} where each item carries the thirteen reaction wire fields plus exported
            and is_current (highest version for that reaction_id), ordered by reaction_id then version.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        if reaction_id is not None and not _is_text(reaction_id):
            return _err("invalid_reaction_id", "reaction_id must be a TransfusionReaction business ID.", "reaction_id")
        if unit_id is not None and not _is_text(unit_id):
            return _err("invalid_unit_id", "unit_id must be the blood center unit key.", "unit_id")
        if status is not None and (not _is_text(status) or status not in REACTION_RECORD_STATUSES):
            return _err(
                "invalid_status",
                "status must be DRAFT, REPORTED, CORRECTED, or VOID.",
                "status",
            )
        rows = []
        for business_id in sorted(self.config.reactions):
            if reaction_id is not None and business_id != reaction_id:
                continue
            versions = sorted(self.config.reactions[business_id], key=lambda row: row.version)
            newest = max(versions, key=lambda row: row.version).version
            for record in versions:
                if unit_id is not None and record.unit_id != unit_id:
                    continue
                if status is not None and record.status != status:
                    continue
                rows.append((record, record.version == newest))
        page = rows[offset : offset + limit]
        items = []
        for record, is_current in page:
            item = _reaction_wire(record)
            item["exported"] = record.exported
            item["is_current"] = is_current
            items.append(item)
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    # ---------------------------- local chart ----------------------------
    @tool
    def list_patients(
        self,
        patient_id: Optional[str] = None,
        abo_rh: Optional[AboRh] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the local patient chart to discover patient_id and ABO/Rh for record_transfusion.

        Args:
            patient_id: Optional local patient identifier filter.
            abo_rh: Optional ABO/Rh filter: A+, A-, B+, B-, AB+, AB-, O+, O-.
            limit: Maximum rows to return, 1 to 100; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            {items, total, limit, offset} with patient_id and abo_rh for each chart row, ordered by patient_id.
            Patients are hospital records and are never transmitted on an order or reaction wire.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_offset", "offset must be a non-negative integer.", "offset")
        if patient_id is not None and not _is_text(patient_id):
            return _err("invalid_patient_id", "patient_id must be a local patient identifier.", "patient_id")
        if abo_rh is not None and (not _is_text(abo_rh) or abo_rh not in ABO_RH_CODES):
            return _err(
                "invalid_abo_rh",
                "abo_rh must be one of A+, A-, B+, B-, AB+, AB-, O+, O-.",
                "abo_rh",
            )
        rows = []
        for key in sorted(self.config.patients):
            patient = self.config.patients[key]
            if patient_id is not None and patient.patient_id != patient_id:
                continue
            if abo_rh is not None and patient.abo_rh != abo_rh:
                continue
            rows.append(patient.model_dump())
        page = rows[offset : offset + limit]
        return {"items": page, "total": len(rows), "limit": limit, "offset": offset}


DATABASE_SCHEMA = [
    OrderPredecessor,
    ShipmentPredecessor,
    DeliveryPredecessor,
    ReactionPredecessor,
    ShipmentComponent,
    ComponentOrder,
    ReceivedShipment,
    ReceivedDelivery,
    BloodInventoryUnit,
    Patient,
    TransfusionRecord,
    TransfusionReaction,
    MainModel,
]

TOOL_CLASS = SeabrookTransfusion
