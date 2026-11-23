"""CoastlineColdChain: cold-chain courier dispatch for the NorthCoastBlood network."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHIPMENT_STATUSES = ("PACKED", "IN_TRANSIT", "DELIVERED", "CANCELLED", "EXCEPTION")
DELIVERY_STATUSES = ("DELIVERED", "VOID")
DELIVERY_CONDITIONS = ("ACCEPTABLE", "EXCURSION", "REJECTED")
EXCEPTION_KINDS = (
    "DELAY",
    "SEAL_BREACH",
    "TEMPERATURE_EXCURSION",
    "REFUSAL",
    "MISSING_UNITS",
    "WRONG_DESTINATION",
)
REJECT_EXCEPTION_KINDS = ("SEAL_BREACH", "REFUSAL", "MISSING_UNITS", "WRONG_DESTINATION")
DRAFT_KINDS = ("NEW", "CORRECTION", "VOID")
PRODUCT_CODES = ("RBC", "FFP", "PLT")
ABO_RH_CODES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")

ProductCode = Literal["RBC", "FFP", "PLT"]
AboRh = Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
ShipmentStatus = Literal["PACKED", "IN_TRANSIT", "DELIVERED", "CANCELLED", "EXCEPTION"]
DeliveryCondition = Literal["ACCEPTABLE", "EXCURSION", "REJECTED"]
DeliveryStatus = Literal["DELIVERED", "VOID"]
ExceptionKind = Literal[
    "DELAY",
    "SEAL_BREACH",
    "TEMPERATURE_EXCURSION",
    "REFUSAL",
    "MISSING_UNITS",
    "WRONG_DESTINATION",
]
DraftKind = Literal["NEW", "CORRECTION", "VOID"]
ExceptionStatus = Literal["OPEN", "VOID"]
BandBasis = Literal["TRANSPORT", "STORAGE"]
HospitalCode = Literal["SMC-SEABROOK"]
CourierCode = Literal["CCC-DISPATCH"]


class _Refusal(Exception):
    """A refused request; converted into the documented error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def body(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC instant such as 2026-07-21T17:05:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} {value!r} is not an ISO 8601 instant such as 2026-07-21T17:05:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} {value!r} must carry a UTC offset, for example 2026-07-21T17:05:00Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_STRING", f"{field} must be a non-empty string.", field)
    return value.strip()


def _opt_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _text(value, field)


def _integer(value, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_INTEGER", f"{field} must be an integer, got {value!r}.", field)
    if value < minimum:
        raise _Refusal("INVALID_INTEGER", f"{field} must be at least {minimum}, got {value}.", field)
    return value


def _number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_NUMBER",
            f"{field} must be a number of degrees Celsius, got {value!r}.",
            field,
        )
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_NUMBER", f"{field} must be finite, got {value!r}.", field)
    return number


def _boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_BOOLEAN", f"{field} must be true or false, got {value!r}.", field)
    return value


def _calendar_date(value, field: str) -> str:
    text = value.strip() if isinstance(value, str) else None
    if text is None or not DATE_PATTERN.match(text):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be an America/Los_Angeles calendar date formatted YYYY-MM-DD, got {value!r}.",
            field,
        )
    try:
        date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} {value!r} is not a real calendar date.", field)
    return text


def _choice(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_VALUE",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _outside_band(band: "TemperatureBand", reading: float) -> bool:
    if band.lower_bound_c is not None and reading < band.lower_bound_c:
        return True
    if band.upper_bound_c is not None and reading > band.upper_bound_c:
        return True
    return False


class ShipmentComponent(BaseModel):
    """One component unit carried inside an imported Shipment wire."""

    unit_id: str = Field(..., description="Component unit identifier exactly as stated on the shipment wire.")
    product_code: ProductCode = Field(..., description="Component product code: RBC, FFP or PLT.")
    abo_rh: AboRh = Field(..., description="ABO/Rh code of the component, one of the eight shared codes.")
    expiration_date: str = Field(
        ...,
        description="Expiration date as an America/Los_Angeles calendar date formatted YYYY-MM-DD.",
    )
    storage_temp_c: float = Field(
        ...,
        description="Storage temperature in degrees Celsius exactly as stated by the blood center.",
    )


class ShipmentPredecessor(BaseModel):
    """Pointer to the immediately prior version of the same shipment."""

    shipment_id: str = Field(..., description="Business identifier of the prior shipment version.")
    version: int = Field(..., ge=1, description="Version number of the prior shipment revision.")


class DeliveryPredecessor(BaseModel):
    """Pointer to the immediately prior version of the same delivery confirmation."""

    delivery_id: str = Field(..., description="Business identifier of the prior delivery version.")
    version: int = Field(..., ge=1, description="Version number of the prior delivery revision.")


class ReceivedShipmentRevision(BaseModel):
    """Immutable courier copy of one Shipment wire version from NorthCoastBloodBank."""

    shipment_id: str = Field(..., description="Business identifier of the shipment wire.")
    version: int = Field(..., ge=1, description="Shipment revision integer starting at 1.")
    predecessor: Optional[ShipmentPredecessor] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately prior version of the same shipment.",
    )
    order_id: str = Field(..., description="Hospital component order identifier fulfilled by this shipment.")
    order_version: int = Field(..., ge=1, description="Version of the hospital component order fulfilled.")
    hospital_id: HospitalCode = Field(..., description="Receiving hospital facility code; SMC-SEABROOK in this scope.")
    courier_id: CourierCode = Field(..., description="Courier facility code; CCC-DISPATCH for this operator.")
    packed_at: str = Field(..., description="ISO 8601 UTC instant when the blood center packed the shipment.")
    total_units: int = Field(..., ge=1, description="Integer unit count; equals the number of components.")
    components: List[ShipmentComponent] = Field(
        default_factory=list,
        description="Component units listed on the shipment wire.",
    )
    status: ShipmentStatus = Field(
        ...,
        description="Producer status: PACKED, IN_TRANSIT, DELIVERED, CANCELLED or EXCEPTION.",
    )
    received_at: str = Field(
        ...,
        description="Local ISO 8601 UTC instant when the courier stored this revision; not part of the wire.",
    )


class CustodyRecord(BaseModel):
    """Courier custody record proving physical pickup of exactly the units in one shipment version."""

    pickup_id: str = Field(..., description="Local custody record identifier issued by record_pickup.")
    shipment_id: str = Field(..., description="Shipment identifier whose units were picked up.")
    shipment_version: int = Field(..., ge=1, description="Shipment revision that was current when custody began.")
    picked_up_at: str = Field(..., description="ISO 8601 UTC instant of physical pickup.")
    units_taken: int = Field(
        ..., ge=1, description="Integer count of units physically taken; equals the shipment total_units."
    )
    container_seal_intact: bool = Field(
        ..., description="Whether the validated container seal was intact at handover."
    )
    baseline_temp_c: float = Field(
        ..., description="Handover temperature in degrees Celsius; the first effective reading."
    )


class TransportTemperatureLog(BaseModel):
    """Append-only transport temperature reading attached to one custody record."""

    log_id: str = Field(..., description="Local identifier of the temperature reading.")
    pickup_id: str = Field(..., description="Custody record this reading belongs to.")
    shipment_id: str = Field(..., description="Shipment identifier copied from the custody record for lookup.")
    shipment_version: int = Field(
        ..., ge=1, description="Shipment revision copied from the custody record for lookup."
    )
    recorded_at: str = Field(..., description="ISO 8601 UTC instant the reading was taken.")
    temperature_c: float = Field(
        ..., description="Transport temperature in degrees Celsius at the supplied precision."
    )
    supersedes_log_id: Optional[str] = Field(
        default=None,
        description="Identifier of the same pickup's effective log this reading replaces; omitted for a normal append.",
    )
    superseded_by_log_id: Optional[str] = Field(
        default=None,
        description="Identifier of the later log that replaced this reading; omitted while this reading is effective.",
    )


class DeliveryConfirmationDraft(BaseModel):
    """Unsent courier working revision that previews the full DeliveryConfirmation wire."""

    draft_id: str = Field(..., description="Local working identifier; not part of the wire.")
    draft_kind: DraftKind = Field(..., description="NEW, CORRECTION or VOID.")
    delivery_id: str = Field(..., description="Courier-issued delivery business identifier previewed in the wire.")
    version: int = Field(..., ge=1, description="Wire version that would be exported.")
    predecessor: Optional[DeliveryPredecessor] = Field(
        default=None,
        description="Null for version 1; otherwise the immediately prior exported version of the same delivery.",
    )
    shipment_id: str = Field(
        ..., description="Shipment identifier copied from the shipment revision being confirmed."
    )
    shipment_version: int = Field(..., ge=1, description="Shipment revision being confirmed.")
    hospital_id: HospitalCode = Field(..., description="Receiving hospital facility code copied from the shipment.")
    courier_id: CourierCode = Field(..., description="Courier facility code copied from the shipment.")
    delivered_at: str = Field(..., description="ISO 8601 UTC instant of delivery.")
    temperature_min_c: float = Field(
        ..., description="Derived exact minimum of baseline and effective readings up to delivered_at."
    )
    temperature_max_c: float = Field(
        ..., description="Derived exact maximum of baseline and effective readings up to delivered_at."
    )
    condition: DeliveryCondition = Field(..., description="Derived ACCEPTABLE, EXCURSION or REJECTED condition.")
    status: DeliveryStatus = Field(
        ..., description="Wire status: DELIVERED for NEW and CORRECTION drafts, VOID for void drafts."
    )
    created_at: str = Field(
        ..., description="Local ISO 8601 UTC instant the draft was created; not part of the wire."
    )


class DeliveryConfirmationRevision(BaseModel):
    """Immutable exported DeliveryConfirmation wire revision sent to SeabrookTransfusion."""

    delivery_id: str = Field(..., description="Delivery business identifier kept across correction and void versions.")
    version: int = Field(..., ge=1, description="Exported wire version starting at 1.")
    predecessor: Optional[DeliveryPredecessor] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately prior exported version of the same delivery.",
    )
    shipment_id: str = Field(..., description="Shipment identifier; fixed under this delivery_id.")
    shipment_version: int = Field(..., ge=1, description="Shipment revision confirmed; fixed under this delivery_id.")
    hospital_id: HospitalCode = Field(..., description="Receiving hospital facility code; fixed under this delivery_id.")
    courier_id: CourierCode = Field(..., description="Courier facility code; fixed under this delivery_id.")
    delivered_at: str = Field(..., description="ISO 8601 UTC delivery instant; fixed under this delivery_id.")
    temperature_min_c: float = Field(..., description="Exported minimum transport temperature in degrees Celsius.")
    temperature_max_c: float = Field(..., description="Exported maximum transport temperature in degrees Celsius.")
    condition: DeliveryCondition = Field(..., description="Exported ACCEPTABLE, EXCURSION or REJECTED condition.")
    status: DeliveryStatus = Field(..., description="Exported DELIVERED or VOID status.")
    exported_at: str = Field(
        ..., description="Local ISO 8601 UTC instant the revision was exported; not part of the wire."
    )


class DeliveryExceptionRecord(BaseModel):
    """Courier-local record of a delivery problem; reject kinds drive the REJECTED condition."""

    exception_id: str = Field(..., description="Local exception identifier.")
    shipment_id: str = Field(..., description="Shipment identifier the exception concerns.")
    shipment_version: int = Field(
        ..., ge=1, description="Shipment revision against which the exception was recorded."
    )
    exception_kind: ExceptionKind = Field(
        ...,
        description=(
            "DELAY, SEAL_BREACH, TEMPERATURE_EXCURSION, REFUSAL, MISSING_UNITS or WRONG_DESTINATION."
        ),
    )
    observed_at: str = Field(..., description="ISO 8601 UTC instant the problem was observed.")
    affected_units: List[str] = Field(
        default_factory=list, description="Non-empty list of unit_id strings from the shipment revision."
    )
    narrative: str = Field(..., description="Required operator explanation retained for local audit and readback.")
    status: ExceptionStatus = Field(
        ..., description="OPEN while the exception applies, VOID once it has been withdrawn."
    )
    voided_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC instant when the exception was voided; omitted while OPEN.",
    )


class Facility(BaseModel):
    """Shared facility reference row."""

    facility_id: str = Field(..., description="Facility code used on the wires.")
    name: str = Field(..., description="Human readable facility name.")
    role: Literal["PRODUCER", "RECIPIENT"] = Field(
        ..., description="Role of the facility in the shipment handoff."
    )


class Courier(BaseModel):
    """Shared courier reference row."""

    courier_id: str = Field(..., description="Courier code used on the shipment wire.")
    name: str = Field(..., description="Human readable courier name.")


class TemperatureBand(BaseModel):
    """Transport or storage temperature band for one product code, in degrees Celsius."""

    product_code: ProductCode = Field(..., description="Product code the band belongs to.")
    lower_bound_c: Optional[float] = Field(
        default=None, description="Inclusive lower acceptable temperature; omitted when unbounded."
    )
    upper_bound_c: Optional[float] = Field(
        default=None, description="Inclusive upper acceptable temperature; omitted when unbounded."
    )
    basis: BandBasis = Field(
        ..., description="TRANSPORT bands drive condition derivation; STORAGE bands are informational only."
    )


def _shipment_wire(revision: ReceivedShipmentRevision) -> dict:
    return {
        "shipment_id": revision.shipment_id,
        "version": revision.version,
        "predecessor": None
        if revision.predecessor is None
        else {"shipment_id": revision.predecessor.shipment_id, "version": revision.predecessor.version},
        "order_id": revision.order_id,
        "order_version": revision.order_version,
        "hospital_id": revision.hospital_id,
        "courier_id": revision.courier_id,
        "packed_at": revision.packed_at,
        "total_units": revision.total_units,
        "components": [
            {
                "unit_id": component.unit_id,
                "product_code": component.product_code,
                "abo_rh": component.abo_rh,
                "expiration_date": component.expiration_date,
                "storage_temp_c": component.storage_temp_c,
            }
            for component in revision.components
        ],
        "status": revision.status,
    }


def _delivery_wire(
    record: Union[DeliveryConfirmationDraft, DeliveryConfirmationRevision],
) -> dict:
    return {
        "delivery_id": record.delivery_id,
        "version": record.version,
        "predecessor": None
        if record.predecessor is None
        else {"delivery_id": record.predecessor.delivery_id, "version": record.predecessor.version},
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


def _exception_payload(record: DeliveryExceptionRecord) -> dict:
    payload = {
        "exception_id": record.exception_id,
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "exception_kind": record.exception_kind,
        "observed_at": record.observed_at,
        "affected_units": list(record.affected_units),
        "narrative": record.narrative,
        "status": record.status,
    }
    if record.voided_at is not None:
        payload["voided_at"] = record.voided_at
    return payload


class CoastlineColdChainModel(BaseModel):
    """Complete state of the Coastline Medical Courier dispatch environment."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current ISO 8601 UTC instant of the simulated world; the runtime advances it and tools read it.",
    )
    shipments: Dict[str, ReceivedShipmentRevision] = Field(
        default_factory=dict,
        description="Received Shipment wire revisions keyed by '<shipment_id>@<version>'.",
    )
    custody_records: Dict[str, CustodyRecord] = Field(
        default_factory=dict,
        description="Courier custody records keyed by pickup_id.",
    )
    temperature_logs: Dict[str, TransportTemperatureLog] = Field(
        default_factory=dict,
        description="Append-only transport temperature readings keyed by log_id.",
    )
    delivery_confirmation_drafts: Dict[str, DeliveryConfirmationDraft] = Field(
        default_factory=dict,
        description="Unsent delivery confirmation drafts keyed by draft_id.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmationRevision] = Field(
        default_factory=dict,
        description="Exported DeliveryConfirmation revisions keyed by '<delivery_id>@<version>'.",
    )
    delivery_exceptions: Dict[str, DeliveryExceptionRecord] = Field(
        default_factory=dict,
        description="Courier-local delivery exception records keyed by exception_id.",
    )
    counters: Dict[str, int] = Field(
        default_factory=lambda: {"pickup": 0, "log": 0, "draft": 0, "delivery": 0, "exception": 0},
        description="Local identifier counters; a missing key counts as zero.",
    )
    released_delivery_ids: List[str] = Field(
        default_factory=list,
        description="Delivery identifiers released by discarding a never-exported NEW draft, available for reuse.",
    )
    facilities: Dict[str, Facility] = Field(
        default_factory=lambda: {
            "NCB-EUREKA": Facility(
                facility_id="NCB-EUREKA",
                name="North Coast Blood Center, Eureka",
                role="PRODUCER",
            ),
            "SMC-SEABROOK": Facility(
                facility_id="SMC-SEABROOK",
                name="Seabrook Medical Center transfusion service",
                role="RECIPIENT",
            ),
        },
        description="Shared facility reference rows keyed by facility_id.",
    )
    couriers: Dict[str, Courier] = Field(
        default_factory=lambda: {
            "CCC-DISPATCH": Courier(courier_id="CCC-DISPATCH", name="Coastline Medical Courier"),
        },
        description="Shared courier reference rows keyed by courier_id.",
    )
    product_codes: List[str] = Field(
        default_factory=lambda: ["RBC", "FFP", "PLT"],
        description="Allowed component product codes.",
    )
    abo_rh_codes: List[str] = Field(
        default_factory=lambda: ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"],
        description="Allowed ABO/Rh codes.",
    )
    transport_bands: Dict[str, TemperatureBand] = Field(
        default_factory=lambda: {
            "RBC": TemperatureBand(product_code="RBC", lower_bound_c=1.0, upper_bound_c=10.0, basis="TRANSPORT"),
            "FFP": TemperatureBand(product_code="FFP", lower_bound_c=None, upper_bound_c=-18.0, basis="TRANSPORT"),
            "PLT": TemperatureBand(product_code="PLT", lower_bound_c=20.0, upper_bound_c=24.0, basis="TRANSPORT"),
        },
        description="Transport temperature bands per product code; the only source of EXCURSION limits.",
    )
    storage_bands: Dict[str, TemperatureBand] = Field(
        default_factory=lambda: {
            "RBC": TemperatureBand(product_code="RBC", lower_bound_c=1.0, upper_bound_c=6.0, basis="STORAGE"),
        },
        description="Storage temperature bands per product code; informational only and never used for condition.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/shipments",
        "/custody_records",
        "/temperature_logs",
        "/delivery_confirmation_drafts",
        "/delivery_confirmations",
        "/delivery_exceptions",
        "/counters",
        "/released_delivery_ids",
    ],
    "advance": [],
    "protected": [
        "/shipments/*/shipment_id",
        "/shipments/*/version",
        "/shipments/*/predecessor",
        "/shipments/*/received_at",
        "/delivery_confirmations/*/delivery_id",
        "/delivery_confirmations/*/version",
        "/delivery_confirmations/*/predecessor",
        "/delivery_confirmations/*/exported_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check courier domain invariants for authored state without mutating either input."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")

    shipments = after.get("shipments") or {}
    if not isinstance(shipments, dict):
        raise ValueError("State key '/shipments' must map '<shipment_id>@<version>' keys to shipment revisions.")

    grouped: Dict[str, List[dict]] = {}
    for key, revision in shipments.items():
        expected_key = f"{revision.get('shipment_id')}@{revision.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"Shipment revision stored under key {key!r} but its shipment_id/version give {expected_key!r}."
            )
        grouped.setdefault(revision.get("shipment_id"), []).append(revision)

    for shipment_id, revisions in grouped.items():
        revisions = sorted(revisions, key=lambda item: item.get("version") or 0)
        versions = [item.get("version") for item in revisions]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"Shipment {shipment_id}: received versions must form a contiguous chain 1..N, got {versions}."
            )
        first = revisions[0]
        for revision in revisions:
            components = revision.get("components") or []
            if revision.get("total_units") != len(components):
                raise ValueError(
                    f"Shipment {shipment_id} v{revision.get('version')}: total_units {revision.get('total_units')} "
                    f"must equal the number of components {len(components)}."
                )
            for fixed_field in ("order_id", "order_version", "hospital_id", "courier_id"):
                if revision.get(fixed_field) != first.get(fixed_field):
                    raise ValueError(
                        f"Shipment {shipment_id} v{revision.get('version')}: {fixed_field} "
                        f"{revision.get(fixed_field)!r} must stay fixed at {first.get(fixed_field)!r}."
                    )
            expected_predecessor = (
                None
                if revision.get("version") == 1
                else {"shipment_id": shipment_id, "version": (revision.get("version") or 0) - 1}
            )
            if revision.get("predecessor") != expected_predecessor:
                raise ValueError(
                    f"Shipment {shipment_id} v{revision.get('version')}: predecessor must be "
                    f"{expected_predecessor!r}, got {revision.get('predecessor')!r}."
                )

    custody = after.get("custody_records") or {}
    for pickup_id, record in custody.items():
        source_key = f"{record.get('shipment_id')}@{record.get('shipment_version')}"
        revision = shipments.get(source_key)
        if revision is None:
            raise ValueError(
                f"Custody record {pickup_id}: shipment {record.get('shipment_id')} version "
                f"{record.get('shipment_version')} has not been received (expected revision {source_key!r})."
            )
        if record.get("units_taken") != revision.get("total_units"):
            raise ValueError(
                f"Custody record {pickup_id}: units_taken {record.get('units_taken')} must equal the shipment "
                f"total_units {revision.get('total_units')} of {source_key}."
            )

    logs = after.get("temperature_logs") or {}
    for log_id, log in logs.items():
        record = custody.get(log.get("pickup_id"))
        if record is None:
            raise ValueError(
                f"Temperature log {log_id}: pickup_id {log.get('pickup_id')!r} does not name a custody record."
            )
        if (
            log.get("shipment_id") != record.get("shipment_id")
            or log.get("shipment_version") != record.get("shipment_version")
        ):
            raise ValueError(
                f"Temperature log {log_id}: shipment_id/shipment_version must match custody record "
                f"{record.get('pickup_id')!r} ({record.get('shipment_id')} v{record.get('shipment_version')})."
            )

    confirmations = after.get("delivery_confirmations") or {}
    delivery_groups: Dict[str, List[dict]] = {}
    for key, revision in confirmations.items():
        expected_key = f"{revision.get('delivery_id')}@{revision.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"Delivery confirmation stored under key {key!r} but its delivery_id/version give {expected_key!r}."
            )
        source_key = f"{revision.get('shipment_id')}@{revision.get('shipment_version')}"
        if source_key not in shipments:
            raise ValueError(
                f"Delivery confirmation {expected_key}: shipment {revision.get('shipment_id')} version "
                f"{revision.get('shipment_version')} has not been received (expected revision {source_key!r})."
            )
        delivery_groups.setdefault(revision.get("delivery_id"), []).append(revision)

    for delivery_id, revisions in delivery_groups.items():
        revisions = sorted(revisions, key=lambda item: item.get("version") or 0)
        versions = [item.get("version") for item in revisions]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"Delivery {delivery_id}: exported versions must form a contiguous chain 1..N, got {versions}."
            )
        first = revisions[0]
        for revision in revisions:
            for fixed_field in ("shipment_id", "shipment_version", "hospital_id", "courier_id", "delivered_at"):
                if revision.get(fixed_field) != first.get(fixed_field):
                    raise ValueError(
                        f"Delivery {delivery_id} v{revision.get('version')}: {fixed_field} "
                        f"{revision.get(fixed_field)!r} must stay fixed at {first.get(fixed_field)!r}."
                    )
            expected_predecessor = (
                None
                if revision.get("version") == 1
                else {"delivery_id": delivery_id, "version": (revision.get("version") or 0) - 1}
            )
            if revision.get("predecessor") != expected_predecessor:
                raise ValueError(
                    f"Delivery {delivery_id} v{revision.get('version')}: predecessor must be "
                    f"{expected_predecessor!r}, got {revision.get('predecessor')!r}."
                )
            if revision.get("status") == "VOID" and revision.get("version") != versions[-1]:
                raise ValueError(
                    f"Delivery {delivery_id}: VOID version {revision.get('version')} is terminal but version "
                    f"{versions[-1]} exists after it."
                )

    if mode == "advance":
        for key, revision in (before.get("shipments") or {}).items():
            if shipments.get(key) != revision:
                raise ValueError(
                    f"Shipment revision {key!r} is committed history and cannot be changed or removed."
                )
        for key, revision in (before.get("delivery_confirmations") or {}).items():
            if confirmations.get(key) != revision:
                raise ValueError(
                    f"Delivery confirmation {key!r} is committed history and cannot be changed or removed."
                )


class CoastlineColdChain:
    """Courier dispatch environment for Coastline Medical Courier (CCC-DISPATCH)."""

    def __init__(self, config: dict) -> None:
        self.config = CoastlineColdChainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _stage(self) -> CoastlineColdChainModel:
        return self.config.model_copy(deep=True)

    def _commit(self, staged: CoastlineColdChainModel) -> None:
        try:
            committed = CoastlineColdChainModel(**staged.model_dump())
        except ValidationError as exc:
            detail = exc.errors()[0].get("msg") if exc.errors() else str(exc)
            raise _Refusal(
                "STATE_VALIDATION_FAILED",
                f"The requested change would leave the courier records invalid: {detail}.",
            )
        self.config = committed

    @staticmethod
    def _revisions_for(
        staged: CoastlineColdChainModel, shipment_id: str
    ) -> List[ReceivedShipmentRevision]:
        revisions = [item for item in staged.shipments.values() if item.shipment_id == shipment_id]
        return sorted(revisions, key=lambda item: item.version)

    @classmethod
    def _current_revision(
        cls, staged: CoastlineColdChainModel, shipment_id: str
    ) -> Optional[ReceivedShipmentRevision]:
        revisions = cls._revisions_for(staged, shipment_id)
        return revisions[-1] if revisions else None

    @staticmethod
    def _find_revision(
        staged: CoastlineColdChainModel, shipment_id: str, version: int
    ) -> Optional[ReceivedShipmentRevision]:
        return staged.shipments.get(f"{shipment_id}@{version}")

    @classmethod
    def _current_confirmation(
        cls, staged: CoastlineColdChainModel, delivery_id: str
    ) -> Optional[DeliveryConfirmationRevision]:
        revisions = [
            item for item in staged.delivery_confirmations.values() if item.delivery_id == delivery_id
        ]
        if not revisions:
            return None
        return sorted(revisions, key=lambda item: item.version)[-1]

    @staticmethod
    def _custody_for_version(
        staged: CoastlineColdChainModel, shipment_id: str, version: int
    ) -> Optional[CustodyRecord]:
        matches = [
            item
            for item in staged.custody_records.values()
            if item.shipment_id == shipment_id and item.shipment_version == version
        ]
        if not matches:
            return None
        return sorted(matches, key=lambda item: (item.picked_up_at, item.pickup_id))[-1]

    @classmethod
    def _same_unit_custody(
        cls, staged: CoastlineColdChainModel, revision: ReceivedShipmentRevision
    ) -> Optional[CustodyRecord]:
        target = {component.unit_id for component in revision.components}
        matches: List[CustodyRecord] = []
        for record in staged.custody_records.values():
            if record.shipment_id != revision.shipment_id:
                continue
            source = cls._find_revision(staged, record.shipment_id, record.shipment_version)
            if source is None:
                continue
            if {component.unit_id for component in source.components} == target:
                matches.append(record)
        if not matches:
            return None
        return sorted(matches, key=lambda item: (item.picked_up_at, item.pickup_id))[-1]

    @classmethod
    def _usable_custody(
        cls, staged: CoastlineColdChainModel, revision: ReceivedShipmentRevision
    ) -> Optional[CustodyRecord]:
        exact = cls._custody_for_version(staged, revision.shipment_id, revision.version)
        if exact is not None:
            return exact
        return cls._same_unit_custody(staged, revision)

    @staticmethod
    def _effective_logs(
        staged: CoastlineColdChainModel, pickup_id: str
    ) -> List[TransportTemperatureLog]:
        return [
            item
            for item in staged.temperature_logs.values()
            if item.pickup_id == pickup_id and item.superseded_by_log_id is None
        ]

    @classmethod
    def _readings_upto(
        cls, staged: CoastlineColdChainModel, custody: CustodyRecord, cutoff: datetime
    ) -> List[float]:
        readings = [float(custody.baseline_temp_c)]
        for log in cls._effective_logs(staged, custody.pickup_id):
            if _instant(log.recorded_at, "recorded_at") <= cutoff:
                readings.append(float(log.temperature_c))
        return readings

    @classmethod
    def _readings_for_shipment(
        cls, staged: CoastlineColdChainModel, shipment_id: str, cutoff: datetime
    ) -> List[float]:
        readings: List[float] = []
        for custody in sorted(staged.custody_records.values(), key=lambda item: item.pickup_id):
            if custody.shipment_id != shipment_id:
                continue
            readings.append(float(custody.baseline_temp_c))
            for log in cls._effective_logs(staged, custody.pickup_id):
                if _instant(log.recorded_at, "recorded_at") <= cutoff:
                    readings.append(float(log.temperature_c))
        return readings

    @classmethod
    def _derive_evidence(
        cls,
        staged: CoastlineColdChainModel,
        revision: ReceivedShipmentRevision,
        custody: CustodyRecord,
        delivered_at: datetime,
        shipment_version: int,
    ):
        readings = cls._readings_upto(staged, custody, delivered_at)
        temperature_min = float(min(readings))
        temperature_max = float(max(readings))
        if not custody.container_seal_intact:
            return temperature_min, temperature_max, "REJECTED"
        for exception in sorted(staged.delivery_exceptions.values(), key=lambda item: item.exception_id):
            if exception.shipment_id != revision.shipment_id:
                continue
            if exception.shipment_version != shipment_version:
                continue
            if exception.status != "OPEN":
                continue
            if exception.exception_kind in REJECT_EXCEPTION_KINDS:
                return temperature_min, temperature_max, "REJECTED"
        for product in sorted({component.product_code for component in revision.components}):
            band = staged.transport_bands.get(product)
            if band is None:
                continue
            if any(_outside_band(band, reading) for reading in readings):
                return temperature_min, temperature_max, "EXCURSION"
        return temperature_min, temperature_max, "ACCEPTABLE"

    @classmethod
    def _local_state(cls, staged: CoastlineColdChainModel, shipment_id: str) -> Optional[str]:
        current = cls._current_revision(staged, shipment_id)
        if current is None:
            return None
        if current.status == "CANCELLED":
            return "CANCELLED"
        for exception in sorted(staged.delivery_exceptions.values(), key=lambda item: item.exception_id):
            if (
                exception.shipment_id == shipment_id
                and exception.shipment_version == current.version
                and exception.status == "OPEN"
            ):
                return "EXCEPTION"
        for custody in sorted(staged.custody_records.values(), key=lambda item: item.pickup_id):
            if custody.shipment_id == shipment_id and not custody.container_seal_intact:
                return "EXCEPTION"
        for delivery_id in sorted({item.delivery_id for item in staged.delivery_confirmations.values()}):
            confirmation = cls._current_confirmation(staged, delivery_id)
            if confirmation is None:
                continue
            if (
                confirmation.status == "DELIVERED"
                and confirmation.shipment_id == shipment_id
                and confirmation.shipment_version == current.version
            ):
                return "DELIVERED"
        if any(record.shipment_id == shipment_id for record in staged.custody_records.values()):
            return "IN_TRANSIT"
        return "PACKED"

    @classmethod
    def _evidence_current(
        cls, staged: CoastlineColdChainModel, revision: DeliveryConfirmationRevision
    ) -> bool:
        if revision.status == "VOID":
            return True
        current = cls._current_revision(staged, revision.shipment_id)
        if current is None or current.version != revision.shipment_version:
            return False
        source = cls._find_revision(staged, revision.shipment_id, revision.shipment_version)
        if source is None:
            return False
        custody = cls._usable_custody(staged, source)
        if custody is None:
            return False
        delivered_at = _instant(revision.delivered_at, "delivered_at")
        temperature_min, temperature_max, condition = cls._derive_evidence(
            staged, source, custody, delivered_at, revision.shipment_version
        )
        return (
            temperature_min == revision.temperature_min_c
            and temperature_max == revision.temperature_max_c
            and condition == revision.condition
        )

    @staticmethod
    def _next_id(staged: CoastlineColdChainModel, counter: str, prefix: str, taken) -> str:
        number = int(staged.counters.get(counter, 0))
        while True:
            number += 1
            candidate = f"{prefix}-2026-{number:04d}"
            if candidate not in taken:
                staged.counters[counter] = number
                return candidate

    @classmethod
    def _alloc_delivery_id(cls, staged: CoastlineColdChainModel) -> str:
        used = {item.delivery_id for item in staged.delivery_confirmation_drafts.values()}
        used |= {item.delivery_id for item in staged.delivery_confirmations.values()}
        for candidate in sorted(staged.released_delivery_ids):
            if candidate not in used:
                staged.released_delivery_ids = [
                    value for value in staged.released_delivery_ids if value != candidate
                ]
                return candidate
        return cls._next_id(staged, "delivery", "DL", used)

    @staticmethod
    def _paging(limit, offset):
        return _integer(limit, "limit", minimum=1), _integer(offset, "offset", minimum=0)

    @staticmethod
    def _page(items: List[dict], limit: int, offset: int) -> dict:
        return {
            "items": items[offset : offset + limit],
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------- write tools

    @tool
    def import_component_shipment(
        self,
        shipment_id: str,
        version: int,
        predecessor: Optional[dict],
        order_id: str,
        order_version: int,
        hospital_id: str,
        courier_id: str,
        packed_at: str,
        total_units: int,
        components: List[dict],
        status: str,
    ) -> dict:
        """Import one complete versioned component Shipment wire from NorthCoastBloodBank.

        The wire is stored verbatim as an immutable courier copy and the highest received version
        per shipment_id becomes current, so pickups and confirmations must name it. Version 1
        requires predecessor null; a later version must name the current received version as
        predecessor and keep order_id, order_version, hospital_id and courier_id fixed. An exact
        duplicate, a stale or gapped predecessor and an inconsistent unit list are refused
        without any write.

        Args:
            shipment_id: Shipment business identifier, for example SH-2026-0311.
            version: Shipment revision integer starting at 1.
            predecessor: None on version 1; otherwise {"shipment_id": shipment_id,
                "version": version - 1} naming the immediately prior version.
            order_id: Hospital component order identifier this shipment fulfills.
            order_version: Version of that hospital component order.
            hospital_id: Receiving facility code; must be SMC-SEABROOK.
            courier_id: Courier facility code; must be CCC-DISPATCH.
            packed_at: ISO 8601 UTC instant the blood center packed the shipment; not later than
                current time.
            total_units: Integer unit count; must equal the number of components.
            components: Non-empty list of {"unit_id", "product_code", "abo_rh",
                "expiration_date", "storage_temp_c"} objects. product_code is RBC, FFP or PLT;
                abo_rh is one of the eight shared codes; expiration_date is an
                America/Los_Angeles YYYY-MM-DD date; storage_temp_c is degrees Celsius.
            status: Producer status PACKED, IN_TRANSIT, DELIVERED, CANCELLED or EXCEPTION.

        Returns:
            The stored wire with shipment_id, version, predecessor, order_id, order_version,
            hospital_id, courier_id, packed_at, total_units, components and status, or a refusal
            envelope carrying error code and message with no state change.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            sid = _text(shipment_id, "shipment_id")
            ver = _integer(version, "version", minimum=1)
            oid = _text(order_id, "order_id")
            order_ver = _integer(order_version, "order_version", minimum=1)
            if hospital_id != "SMC-SEABROOK":
                raise _Refusal(
                    "INVALID_HOSPITAL",
                    f"hospital_id must be SMC-SEABROOK, the only receiving hospital in this scope; "
                    f"got {hospital_id!r}.",
                    "hospital_id",
                )
            if courier_id != "CCC-DISPATCH":
                raise _Refusal(
                    "INVALID_COURIER",
                    f"courier_id must be CCC-DISPATCH, this courier's own facility code; got {courier_id!r}.",
                    "courier_id",
                )
            packed = _instant(packed_at, "packed_at")
            if packed > now:
                raise _Refusal(
                    "PACKED_AT_IN_FUTURE",
                    f"packed_at {packed_at} is later than current time {self.config.current_time}.",
                    "packed_at",
                )
            count = _integer(total_units, "total_units", minimum=1)
            if not isinstance(components, list) or not components:
                raise _Refusal(
                    "INVALID_COMPONENTS",
                    "components must be a non-empty list of component objects.",
                    "components",
                )
            if count != len(components):
                raise _Refusal(
                    "UNIT_COUNT_MISMATCH",
                    f"total_units {count} must equal the number of components {len(components)}.",
                    "total_units",
                )
            allowed_keys = {"unit_id", "product_code", "abo_rh", "expiration_date", "storage_temp_c"}
            parsed_components: List[ShipmentComponent] = []
            seen_units: List[str] = []
            for index, item in enumerate(components):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "INVALID_COMPONENTS",
                        f"components[{index}] must carry exactly unit_id, product_code, abo_rh, "
                        f"expiration_date and storage_temp_c.",
                        f"components[{index}]",
                    )
                missing = sorted(allowed_keys - set(item))
                extra = sorted(set(item) - allowed_keys)
                if missing or extra:
                    raise _Refusal(
                        "INVALID_COMPONENTS",
                        f"components[{index}] must carry exactly unit_id, product_code, abo_rh, "
                        f"expiration_date and storage_temp_c; missing {missing} and unexpected {extra}.",
                        f"components[{index}]",
                    )
                unit_id = _text(item["unit_id"], f"components[{index}].unit_id")
                if unit_id in seen_units:
                    raise _Refusal(
                        "DUPLICATE_UNIT",
                        f"components[{index}].unit_id {unit_id!r} appears more than once in this shipment.",
                        "components",
                    )
                seen_units.append(unit_id)
                product = _choice(
                    item["product_code"], f"components[{index}].product_code", PRODUCT_CODES
                )
                if product not in staged.product_codes:
                    raise _Refusal(
                        "UNKNOWN_PRODUCT",
                        f"components[{index}].product_code {product!r} is not a shared product code; "
                        f"known codes are {sorted(staged.product_codes)}.",
                        "components",
                    )
                abo_rh = _choice(item["abo_rh"], f"components[{index}].abo_rh", tuple(staged.abo_rh_codes))
                expiration = _calendar_date(
                    item["expiration_date"], f"components[{index}].expiration_date"
                )
                storage_temp = _number(item["storage_temp_c"], f"components[{index}].storage_temp_c")
                parsed_components.append(
                    ShipmentComponent(
                        unit_id=unit_id,
                        product_code=product,
                        abo_rh=abo_rh,
                        expiration_date=expiration,
                        storage_temp_c=storage_temp,
                    )
                )
            wire_status = _choice(status, "status", SHIPMENT_STATUSES)
            key = f"{sid}@{ver}"
            if key in staged.shipments:
                raise _Refusal(
                    "DUPLICATE_SHIPMENT_VERSION",
                    f"Shipment {sid} version {ver} has already been received; only a new version may be imported.",
                    "version",
                )
            existing = self._revisions_for(staged, sid)
            if ver == 1:
                if predecessor is not None:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        f"Shipment {sid} version 1 must carry predecessor null, got {predecessor!r}.",
                        "predecessor",
                    )
            else:
                if not isinstance(predecessor, dict):
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        f"Shipment {sid} version {ver} requires predecessor "
                        f'{{"shipment_id": "{sid}", "version": {ver - 1}}}.',
                        "predecessor",
                    )
                if set(predecessor) != {"shipment_id", "version"}:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        f"predecessor must carry exactly shipment_id and version, got {sorted(predecessor)}.",
                        "predecessor",
                    )
                pred_sid = _text(predecessor["shipment_id"], "predecessor.shipment_id")
                pred_ver = _integer(predecessor["version"], "predecessor.version", minimum=1)
                if pred_sid != sid or pred_ver != ver - 1:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        f"predecessor must name {sid} version {ver - 1}, got {pred_sid} version {pred_ver}.",
                        "predecessor",
                    )
                if not existing:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        f"Shipment {sid} version {ver} names a predecessor that has not been received; "
                        f"version 1 must arrive first.",
                        "predecessor",
                    )
                current = existing[-1]
                if current.version != ver - 1:
                    raise _Refusal(
                        "STALE_PREDECESSOR",
                        f"Shipment {sid} version {ver} must follow the current received version "
                        f"{current.version}, not version {ver - 1}; import the missing version first.",
                        "version",
                    )
                if current.order_id != oid:
                    raise _Refusal(
                        "FIXED_FIELD_CHANGED",
                        f"Shipment {sid}: order_id must stay fixed at {current.order_id!r}, got {oid!r}; "
                        f"a wrong order needs a new shipment_id.",
                        "order_id",
                    )
                if current.order_version != order_ver:
                    raise _Refusal(
                        "FIXED_FIELD_CHANGED",
                        f"Shipment {sid}: order_version must stay fixed at {current.order_version}, "
                        f"got {order_ver}.",
                        "order_version",
                    )
            revision = ReceivedShipmentRevision(
                shipment_id=sid,
                version=ver,
                predecessor=None if ver == 1 else ShipmentPredecessor(shipment_id=sid, version=ver - 1),
                order_id=oid,
                order_version=order_ver,
                hospital_id="SMC-SEABROOK",
                courier_id="CCC-DISPATCH",
                packed_at=packed_at,
                total_units=count,
                components=parsed_components,
                status=wire_status,
                received_at=self.config.current_time,
            )
            staged.shipments[key] = revision
            self._commit(staged)
            return _shipment_wire(revision)
        except _Refusal as exc:
            return exc.body()

    @tool
    def record_pickup(
        self,
        shipment_id: str,
        shipment_version: int,
        picked_up_at: str,
        units_taken: int,
        container_seal_intact: bool,
        baseline_temp_c: float,
    ) -> dict:
        """Record physical pickup and the handover baseline temperature for one shipment version.

        The named shipment version must be the current received revision with producer status
        PACKED, and no custody may exist for it: a version is picked up once, an identical unit
        set arriving as a later version reuses the existing custody, and a changed unit set needs
        its own pickup. The pickup instant must fall between packed_at and current time, and
        units_taken must equal the shipment total_units. A false seal is recorded and later drives
        a REJECTED delivery condition; it does not block pickup.

        Args:
            shipment_id: Shipment identifier from an imported received shipment.
            shipment_version: Current received shipment version being picked up.
            picked_up_at: ISO 8601 UTC pickup instant; at or after packed_at and not later than
                current time.
            units_taken: Integer units physically taken; must equal the shipment total_units.
            container_seal_intact: Whether the validated container seal was intact at handover.
            baseline_temp_c: Handover temperature in degrees Celsius.

        Returns:
            The custody record with pickup_id, shipment_id, shipment_version, picked_up_at,
            units_taken, container_seal_intact and baseline_temp_c, or a refusal envelope with no
            state change. Use pickup_id to log transport temperatures.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            sid = _text(shipment_id, "shipment_id")
            sver = _integer(shipment_version, "shipment_version", minimum=1)
            picked = _instant(picked_up_at, "picked_up_at")
            units = _integer(units_taken, "units_taken", minimum=1)
            seal = _boolean(container_seal_intact, "container_seal_intact")
            baseline = _number(baseline_temp_c, "baseline_temp_c")
            revision = self._find_revision(staged, sid, sver)
            if revision is None:
                raise _Refusal(
                    "SHIPMENT_NOT_FOUND",
                    f"No received shipment {sid} version {sver}; import the shipment wire first.",
                    "shipment_version",
                )
            current = self._current_revision(staged, sid)
            if current is None or current.version != sver:
                raise _Refusal(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {sid} version {sver} is not current; the current received version is "
                    f"{current.version if current else 'none'}.",
                    "shipment_version",
                )
            if revision.status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_CANCELLED",
                    f"Shipment {sid} version {sver} is CANCELLED; record a delivery exception instead of "
                    f"picking up.",
                    "shipment_version",
                )
            if revision.status != "PACKED":
                raise _Refusal(
                    "SHIPMENT_NOT_PACKED",
                    f"Shipment {sid} version {sver} has producer status {revision.status}; pickup requires "
                    f"PACKED.",
                    "shipment_id",
                )
            if self._custody_for_version(staged, sid, sver) is not None:
                raise _Refusal(
                    "CUSTODY_ALREADY_RECORDED",
                    f"Custody for shipment {sid} version {sver} has already been recorded; a shipment "
                    f"version is picked up only once.",
                    "shipment_version",
                )
            reuse = self._same_unit_custody(staged, revision)
            if reuse is not None:
                raise _Refusal(
                    "CUSTODY_ALREADY_COVERS_UNITS",
                    f"Custody record {reuse.pickup_id} already covers the identical unit set of shipment "
                    f"{sid}, so version {sver} reuses it instead of a new pickup.",
                    "shipment_version",
                )
            packed = _instant(revision.packed_at, "packed_at")
            if picked < packed:
                raise _Refusal(
                    "PICKUP_BEFORE_PACK",
                    f"picked_up_at {picked_up_at} is earlier than packed_at {revision.packed_at}.",
                    "picked_up_at",
                )
            if picked > now:
                raise _Refusal(
                    "PICKUP_IN_FUTURE",
                    f"picked_up_at {picked_up_at} is later than current time {self.config.current_time}.",
                    "picked_up_at",
                )
            if units != revision.total_units:
                raise _Refusal(
                    "UNIT_COUNT_MISMATCH",
                    f"units_taken {units} must equal the shipment total_units {revision.total_units}; "
                    f"custody covers exactly the listed units.",
                    "units_taken",
                )
            pickup_id = self._next_id(staged, "pickup", "PK", set(staged.custody_records))
            record = CustodyRecord(
                pickup_id=pickup_id,
                shipment_id=sid,
                shipment_version=sver,
                picked_up_at=picked_up_at,
                units_taken=units,
                container_seal_intact=seal,
                baseline_temp_c=baseline,
            )
            staged.custody_records[pickup_id] = record
            self._commit(staged)
            return {
                "pickup_id": record.pickup_id,
                "shipment_id": record.shipment_id,
                "shipment_version": record.shipment_version,
                "picked_up_at": record.picked_up_at,
                "units_taken": record.units_taken,
                "container_seal_intact": record.container_seal_intact,
                "baseline_temp_c": record.baseline_temp_c,
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def record_transport_temperature(
        self,
        pickup_id: str,
        recorded_at: str,
        temperature_c: float,
        supersedes_log_id: Optional[str] = None,
    ) -> dict:
        """Append a transport temperature reading to an existing custody record.

        Readings are append-only: a wrong reading is replaced by supplying supersedes_log_id,
        which links the old log to the new one and leaves only non-superseded logs effective. The
        reading instant must be strictly after the pickup instant and not later than current time.
        Effective readings plus the handover baseline produce the minimum, maximum and condition
        of a delivery confirmation.

        Args:
            pickup_id: Custody record identifier returned by record_pickup.
            recorded_at: ISO 8601 UTC reading instant; strictly after picked_up_at and not later
                than current time.
            temperature_c: Transport temperature in degrees Celsius.
            supersedes_log_id: Optional effective log of the same custody record that this
                corrected reading replaces; omit for a normal append.

        Returns:
            The appended log with log_id, pickup_id, shipment_id, shipment_version, recorded_at,
            temperature_c, optional supersedes_log_id and effective true, or a refusal envelope
            with no state change.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            pid = _text(pickup_id, "pickup_id")
            recorded = _instant(recorded_at, "recorded_at")
            temperature = _number(temperature_c, "temperature_c")
            custody = staged.custody_records.get(pid)
            if custody is None:
                raise _Refusal(
                    "CUSTODY_NOT_FOUND",
                    f"No custody record {pid}; record_pickup returns the pickup_id to log temperatures against.",
                    "pickup_id",
                )
            picked = _instant(custody.picked_up_at, "picked_up_at")
            if recorded <= picked:
                raise _Refusal(
                    "READING_BEFORE_PICKUP",
                    f"recorded_at {recorded_at} must be later than picked_up_at {custody.picked_up_at}.",
                    "recorded_at",
                )
            if recorded > now:
                raise _Refusal(
                    "READING_IN_FUTURE",
                    f"recorded_at {recorded_at} is later than current time {self.config.current_time}.",
                    "recorded_at",
                )
            target: Optional[TransportTemperatureLog] = None
            if supersedes_log_id is not None:
                target_id = _text(supersedes_log_id, "supersedes_log_id")
                target = staged.temperature_logs.get(target_id)
                if target is None or target.pickup_id != pid:
                    raise _Refusal(
                        "SUPERSESSION_TARGET_INVALID",
                        f"supersedes_log_id {target_id!r} is not a temperature log of custody record {pid}.",
                        "supersedes_log_id",
                    )
                if target.superseded_by_log_id is not None:
                    raise _Refusal(
                        "SUPERSESSION_TARGET_INVALID",
                        f"Temperature log {target_id} was already superseded by "
                        f"{target.superseded_by_log_id}; supersede the currently effective reading instead.",
                        "supersedes_log_id",
                    )
            log_id = self._next_id(staged, "log", "TL", set(staged.temperature_logs))
            log = TransportTemperatureLog(
                log_id=log_id,
                pickup_id=pid,
                shipment_id=custody.shipment_id,
                shipment_version=custody.shipment_version,
                recorded_at=recorded_at,
                temperature_c=temperature,
                supersedes_log_id=target.log_id if target is not None else None,
                superseded_by_log_id=None,
            )
            if target is not None:
                target.superseded_by_log_id = log_id
            staged.temperature_logs[log_id] = log
            self._commit(staged)
            payload = {
                "log_id": log.log_id,
                "pickup_id": log.pickup_id,
                "shipment_id": log.shipment_id,
                "shipment_version": log.shipment_version,
                "recorded_at": log.recorded_at,
                "temperature_c": log.temperature_c,
                "effective": True,
            }
            if log.supersedes_log_id is not None:
                payload["supersedes_log_id"] = log.supersedes_log_id
            return payload
        except _Refusal as exc:
            return exc.body()

    @tool
    def record_delivery_exception(
        self,
        shipment_id: str,
        shipment_version: int,
        exception_kind: str,
        observed_at: str,
        affected_units: List[str],
        narrative: str,
    ) -> dict:
        """Record a courier-local delivery problem against the current shipment version.

        The exception is local audit data: it never edits the imported shipment wire or an
        exported confirmation. SEAL_BREACH, REFUSAL, MISSING_UNITS and WRONG_DESTINATION make a
        draft or correction condition REJECTED; DELAY is informational. A TEMPERATURE_EXCURSION
        needs at least one effective reading at or before the observation that lies outside the
        transport band of an affected product.

        Args:
            shipment_id: Shipment identifier from a received shipment.
            shipment_version: Current received shipment version the exception concerns.
            exception_kind: DELAY, SEAL_BREACH, TEMPERATURE_EXCURSION, REFUSAL, MISSING_UNITS or
                WRONG_DESTINATION.
            observed_at: ISO 8601 UTC instant the problem was observed; at or after the latest
                pickup for the shipment and not later than current time.
            affected_units: Non-empty list of unit_id strings from the current shipment version.
            narrative: Required operator explanation of the delivery problem.

        Returns:
            The OPEN exception with exception_id, shipment_id, shipment_version, exception_kind,
            observed_at, affected_units, narrative and status, or a refusal envelope with no
            state change.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            sid = _text(shipment_id, "shipment_id")
            sver = _integer(shipment_version, "shipment_version", minimum=1)
            kind = _choice(exception_kind, "exception_kind", EXCEPTION_KINDS)
            observed = _instant(observed_at, "observed_at")
            explanation = _text(narrative, "narrative")
            revision = self._find_revision(staged, sid, sver)
            if revision is None:
                raise _Refusal(
                    "SHIPMENT_NOT_FOUND",
                    f"No received shipment {sid} version {sver}; import the shipment wire first.",
                    "shipment_version",
                )
            current = self._current_revision(staged, sid)
            if current is None or current.version != sver:
                raise _Refusal(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {sid} version {sver} is not current; the current received version is "
                    f"{current.version if current else 'none'}.",
                    "shipment_version",
                )
            custody_list = [
                item for item in staged.custody_records.values() if item.shipment_id == sid
            ]
            if not custody_list:
                raise _Refusal(
                    "CUSTODY_NOT_FOUND",
                    f"Shipment {sid} has no custody record; record_pickup before recording a delivery "
                    f"exception.",
                    "shipment_id",
                )
            latest_pickup = max(_instant(item.picked_up_at, "picked_up_at") for item in custody_list)
            if observed < latest_pickup:
                raise _Refusal(
                    "EXCEPTION_BEFORE_PICKUP",
                    f"observed_at {observed_at} is earlier than the latest pickup for shipment {sid}.",
                    "observed_at",
                )
            if observed > now:
                raise _Refusal(
                    "EXCEPTION_IN_FUTURE",
                    f"observed_at {observed_at} is later than current time {self.config.current_time}.",
                    "observed_at",
                )
            unit_products = {
                component.unit_id: component.product_code for component in revision.components
            }
            if not isinstance(affected_units, list) or not affected_units:
                raise _Refusal(
                    "INVALID_UNITS",
                    "affected_units must be a non-empty list of unit_id strings from the current shipment "
                    "version.",
                    "affected_units",
                )
            units: List[str] = []
            for index, unit in enumerate(affected_units):
                unit_id = _text(unit, f"affected_units[{index}]")
                if unit_id not in unit_products:
                    raise _Refusal(
                        "UNKNOWN_UNIT",
                        f"affected_units[{index}] {unit_id!r} is not a unit of shipment {sid} version "
                        f"{sver}; listed units are {sorted(unit_products)}.",
                        "affected_units",
                    )
                if unit_id not in units:
                    units.append(unit_id)
            if kind == "TEMPERATURE_EXCURSION":
                readings = self._readings_for_shipment(staged, sid, observed)
                products = sorted({unit_products[unit] for unit in units})
                out_of_band = False
                for product in products:
                    band = staged.transport_bands.get(product)
                    if band is None:
                        continue
                    if any(_outside_band(band, reading) for reading in readings):
                        out_of_band = True
                        break
                if not out_of_band:
                    raise _Refusal(
                        "TEMPERATURE_EVIDENCE_MISSING",
                        f"TEMPERATURE_EXCURSION requires an effective reading at or before {observed_at} "
                        f"outside the transport band of an affected product ({', '.join(products)}).",
                        "exception_kind",
                    )
            exception_id = self._next_id(staged, "exception", "EX", set(staged.delivery_exceptions))
            record = DeliveryExceptionRecord(
                exception_id=exception_id,
                shipment_id=sid,
                shipment_version=sver,
                exception_kind=kind,
                observed_at=observed_at,
                affected_units=units,
                narrative=explanation,
                status="OPEN",
                voided_at=None,
            )
            staged.delivery_exceptions[exception_id] = record
            self._commit(staged)
            return _exception_payload(record)
        except _Refusal as exc:
            return exc.body()

    @tool
    def void_delivery_exception(self, exception_id: str) -> dict:
        """Void a mistaken local delivery exception so it stops affecting condition derivation.

        Only the exception record changes: exported delivery confirmations stay untouched, and a
        later correction draft recomputes its condition from the remaining OPEN exceptions.

        Args:
            exception_id: Exception identifier returned by record_delivery_exception or
                list_delivery_exceptions.

        Returns:
            The updated record with status VOID and voided_at set to current time, including
            exception_id, shipment_id, shipment_version, exception_kind, observed_at,
            affected_units and narrative, or a refusal envelope with no state change.
        """
        try:
            staged = self._stage()
            eid = _text(exception_id, "exception_id")
            record = staged.delivery_exceptions.get(eid)
            if record is None:
                raise _Refusal(
                    "EXCEPTION_NOT_FOUND",
                    f"No delivery exception {eid}; list_delivery_exceptions returns existing exception_ids.",
                    "exception_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "EXCEPTION_ALREADY_VOID",
                    f"Delivery exception {eid} is already VOID and cannot be voided again.",
                    "exception_id",
                )
            record.status = "VOID"
            record.voided_at = self.config.current_time
            self._commit(staged)
            return _exception_payload(record)
        except _Refusal as exc:
            return exc.body()

    @tool
    def create_delivery_confirmation_draft(
        self, shipment_id: str, shipment_version: int, delivered_at: str
    ) -> dict:
        """Create an unsent first-version DeliveryConfirmation draft for a picked-up shipment.

        The named shipment version must be the current received revision, not CANCELLED, with a
        usable custody record; the exact-version custody is preferred and an earlier custody is
        reused only when it covers the identical unit set. A new delivery_id is issued and version
        1 with predecessor null is previewed. Temperatures and condition are derived from the
        handover baseline, effective readings up to delivered_at, the seal observation and open
        reject exceptions.

        Args:
            shipment_id: Shipment identifier from a received shipment.
            shipment_version: Current received shipment version being delivered.
            delivered_at: ISO 8601 UTC delivery instant; at or after the selected pickup and not
                later than current time.

        Returns:
            draft_id, draft_kind NEW and the preview object with delivery_id, version,
            predecessor, shipment_id, shipment_version, hospital_id, courier_id, delivered_at,
            temperature_min_c, temperature_max_c, condition and status, or a refusal envelope.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            sid = _text(shipment_id, "shipment_id")
            sver = _integer(shipment_version, "shipment_version", minimum=1)
            delivered = _instant(delivered_at, "delivered_at")
            revision = self._find_revision(staged, sid, sver)
            if revision is None:
                raise _Refusal(
                    "SHIPMENT_NOT_FOUND",
                    f"No received shipment {sid} version {sver}; import the shipment wire first.",
                    "shipment_version",
                )
            current = self._current_revision(staged, sid)
            if current is None or current.version != sver:
                raise _Refusal(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {sid} version {sver} is not current; the current received version is "
                    f"{current.version if current else 'none'}. A confirmation always names the current "
                    f"version.",
                    "shipment_version",
                )
            if revision.status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_CANCELLED",
                    f"Shipment {sid} version {sver} is CANCELLED; no delivery confirmation can be created. "
                    f"Record a delivery exception instead.",
                    "shipment_version",
                )
            custody = self._usable_custody(staged, revision)
            if custody is None:
                raise _Refusal(
                    "CUSTODY_NOT_FOUND",
                    f"Shipment {sid} version {sver} has no usable custody record; record_pickup first.",
                    "shipment_version",
                )
            picked = _instant(custody.picked_up_at, "picked_up_at")
            if delivered < picked:
                raise _Refusal(
                    "DELIVERY_BEFORE_PICKUP",
                    f"delivered_at {delivered_at} is earlier than picked_up_at {custody.picked_up_at}.",
                    "delivered_at",
                )
            if delivered > now:
                raise _Refusal(
                    "DELIVERY_IN_FUTURE",
                    f"delivered_at {delivered_at} is later than current time {self.config.current_time}.",
                    "delivered_at",
                )
            temperature_min, temperature_max, condition = self._derive_evidence(
                staged, revision, custody, delivered, sver
            )
            delivery_id = self._alloc_delivery_id(staged)
            draft_id = self._next_id(staged, "draft", "DF", set(staged.delivery_confirmation_drafts))
            draft = DeliveryConfirmationDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                delivery_id=delivery_id,
                version=1,
                predecessor=None,
                shipment_id=sid,
                shipment_version=sver,
                hospital_id=revision.hospital_id,
                courier_id=revision.courier_id,
                delivered_at=delivered_at,
                temperature_min_c=temperature_min,
                temperature_max_c=temperature_max,
                condition=condition,
                status="DELIVERED",
                created_at=self.config.current_time,
            )
            staged.delivery_confirmation_drafts[draft_id] = draft
            self._commit(staged)
            return {
                "draft_id": draft.draft_id,
                "draft_kind": draft.draft_kind,
                "preview": _delivery_wire(draft),
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def prepare_delivery_confirmation_correction(self, delivery_id: str) -> dict:
        """Create or refresh the unsent next-version correction draft of an exported delivery.

        The delivery's current exported revision must be DELIVERED; a VOID current revision or an
        unsent VOID draft blocks a correction. Version becomes current plus 1 with predecessor
        naming the current revision, and shipment_id, shipment_version, hospital_id, courier_id
        and delivered_at are copied unchanged. A wrong fixed field needs a VOID and a new
        delivery_id, so this draft cannot change them.

        Args:
            delivery_id: Exported delivery identifier from export_delivery_confirmation or
                list_delivery_confirmations.

        Returns:
            draft_id, draft_kind CORRECTION and the preview object with delivery_id, version,
            predecessor, shipment_id, shipment_version, hospital_id, courier_id, delivered_at,
            temperature_min_c, temperature_max_c, condition and status, or a refusal envelope.
        """
        try:
            staged = self._stage()
            did = _text(delivery_id, "delivery_id")
            current = self._current_confirmation(staged, did)
            if current is None:
                raise _Refusal(
                    "DELIVERY_NOT_FOUND",
                    f"No exported delivery confirmation {did}; export_delivery_confirmation issues the "
                    f"delivery_id.",
                    "delivery_id",
                )
            if current.status == "VOID":
                raise _Refusal(
                    "DELIVERY_ALREADY_VOID",
                    f"Delivery {did} version {current.version} is VOID; a voided delivery is terminal and a "
                    f"new physical delivery needs a new delivery_id.",
                    "delivery_id",
                )
            drafts = sorted(staged.delivery_confirmation_drafts.values(), key=lambda item: item.draft_id)
            void_draft = next(
                (item for item in drafts if item.delivery_id == did and item.draft_kind == "VOID"), None
            )
            if void_draft is not None:
                raise _Refusal(
                    "VOID_DRAFT_EXISTS",
                    f"Delivery {did} already has unsent VOID draft {void_draft.draft_id}; export or discard "
                    f"it before preparing a correction.",
                    "delivery_id",
                )
            draft = next(
                (item for item in drafts if item.delivery_id == did and item.draft_kind == "CORRECTION"),
                None,
            )
            revision = self._find_revision(staged, current.shipment_id, current.shipment_version)
            if revision is None:
                raise _Refusal(
                    "SHIPMENT_NOT_FOUND",
                    f"Delivery {did} names shipment {current.shipment_id} version "
                    f"{current.shipment_version}, which is not in the received shipment history.",
                    "delivery_id",
                )
            custody = self._usable_custody(staged, revision)
            if custody is None:
                raise _Refusal(
                    "CUSTODY_NOT_FOUND",
                    f"Shipment {current.shipment_id} version {current.shipment_version} has no custody "
                    f"record to derive delivery evidence from.",
                    "delivery_id",
                )
            delivered = _instant(current.delivered_at, "delivered_at")
            temperature_min, temperature_max, condition = self._derive_evidence(
                staged, revision, custody, delivered, current.shipment_version
            )
            if draft is None:
                draft_id = self._next_id(
                    staged, "draft", "DF", set(staged.delivery_confirmation_drafts)
                )
                draft = DeliveryConfirmationDraft(
                    draft_id=draft_id,
                    draft_kind="CORRECTION",
                    delivery_id=did,
                    version=current.version + 1,
                    predecessor=DeliveryPredecessor(delivery_id=did, version=current.version),
                    shipment_id=current.shipment_id,
                    shipment_version=current.shipment_version,
                    hospital_id=current.hospital_id,
                    courier_id=current.courier_id,
                    delivered_at=current.delivered_at,
                    temperature_min_c=temperature_min,
                    temperature_max_c=temperature_max,
                    condition=condition,
                    status="DELIVERED",
                    created_at=self.config.current_time,
                )
                staged.delivery_confirmation_drafts[draft_id] = draft
            else:
                draft.temperature_min_c = temperature_min
                draft.temperature_max_c = temperature_max
                draft.condition = condition
            self._commit(staged)
            return {
                "draft_id": draft.draft_id,
                "draft_kind": draft.draft_kind,
                "preview": _delivery_wire(draft),
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def prepare_delivery_confirmation_void(self, delivery_id: str) -> dict:
        """Create an unsent next-version VOID draft that withdraws an exported confirmation.

        The delivery's current exported revision must be DELIVERED. The VOID draft copies every
        wire field of that revision, takes version current plus 1 with predecessor naming the
        current revision, and sets status VOID. A VOID draft is export-only: it cannot be updated,
        but it may be exported or discarded. A wrong shipment, hospital, shipment version or
        delivered_at is fixed by exporting this VOID and issuing a new delivery_id.

        Args:
            delivery_id: Exported delivery identifier from export_delivery_confirmation or
                list_delivery_confirmations.

        Returns:
            draft_id, draft_kind VOID and the preview object with delivery_id, version,
            predecessor, shipment_id, shipment_version, hospital_id, courier_id, delivered_at,
            temperature_min_c, temperature_max_c, condition and status VOID, or a refusal envelope.
        """
        try:
            staged = self._stage()
            did = _text(delivery_id, "delivery_id")
            current = self._current_confirmation(staged, did)
            if current is None:
                raise _Refusal(
                    "DELIVERY_NOT_FOUND",
                    f"No exported delivery confirmation {did}; export_delivery_confirmation issues the "
                    f"delivery_id.",
                    "delivery_id",
                )
            if current.status == "VOID":
                raise _Refusal(
                    "DELIVERY_ALREADY_VOID",
                    f"Delivery {did} version {current.version} is already VOID; a voided delivery is terminal.",
                    "delivery_id",
                )
            drafts = sorted(staged.delivery_confirmation_drafts.values(), key=lambda item: item.draft_id)
            correction_draft = next(
                (item for item in drafts if item.delivery_id == did and item.draft_kind == "CORRECTION"),
                None,
            )
            if correction_draft is not None:
                raise _Refusal(
                    "CORRECTION_DRAFT_EXISTS",
                    f"Delivery {did} has unsent CORRECTION draft {correction_draft.draft_id}; export or "
                    f"discard it before preparing a VOID.",
                    "delivery_id",
                )
            void_draft = next(
                (item for item in drafts if item.delivery_id == did and item.draft_kind == "VOID"), None
            )
            if void_draft is not None:
                return {
                    "draft_id": void_draft.draft_id,
                    "draft_kind": void_draft.draft_kind,
                    "preview": _delivery_wire(void_draft),
                }
            draft_id = self._next_id(staged, "draft", "DF", set(staged.delivery_confirmation_drafts))
            draft = DeliveryConfirmationDraft(
                draft_id=draft_id,
                draft_kind="VOID",
                delivery_id=did,
                version=current.version + 1,
                predecessor=DeliveryPredecessor(delivery_id=did, version=current.version),
                shipment_id=current.shipment_id,
                shipment_version=current.shipment_version,
                hospital_id=current.hospital_id,
                courier_id=current.courier_id,
                delivered_at=current.delivered_at,
                temperature_min_c=current.temperature_min_c,
                temperature_max_c=current.temperature_max_c,
                condition=current.condition,
                status="VOID",
                created_at=self.config.current_time,
            )
            staged.delivery_confirmation_drafts[draft_id] = draft
            self._commit(staged)
            return {
                "draft_id": draft.draft_id,
                "draft_kind": draft.draft_kind,
                "preview": _delivery_wire(draft),
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def update_delivery_confirmation_draft(
        self, draft_id: str, delivered_at: Optional[str] = None
    ) -> dict:
        """Correct an unsent NEW draft's delivery time or refresh derived draft evidence.

        For a NEW draft the delivery instant may be changed, must stay at or after the selected
        pickup and not later than current time, and the named shipment version must still be
        current. For a CORRECTION draft the delivery instant is fixed; a differing value is
        refused because a wrong delivered_at needs a VOID and a new delivery_id. Temperature
        extremes and condition are always recomputed from the current baseline, effective readings
        up to delivered_at, seal observation and open reject exceptions. VOID drafts are
        immutable.

        Args:
            draft_id: Unsent draft identifier from create_delivery_confirmation_draft,
                prepare_delivery_confirmation_correction or list_delivery_confirmation_drafts.
            delivered_at: Optional new ISO 8601 UTC delivery instant for a NEW draft only; omit to
                refresh derived values without changing the time.

        Returns:
            draft_id, draft_kind and the refreshed preview object with all twelve wire keys, or a
            refusal envelope that leaves the draft unchanged.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            dfid = _text(draft_id, "draft_id")
            draft = staged.delivery_confirmation_drafts.get(dfid)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent draft {dfid}; list_delivery_confirmation_drafts returns existing draft_ids.",
                    "draft_id",
                )
            if draft.draft_kind == "VOID":
                raise _Refusal(
                    "VOID_DRAFT_IMMUTABLE",
                    f"Draft {dfid} is a VOID draft; it can only be exported or discarded.",
                    "draft_id",
                )
            if draft.draft_kind == "NEW":
                current = self._current_revision(staged, draft.shipment_id)
                if current is None or current.version != draft.shipment_version:
                    raise _Refusal(
                        "SHIPMENT_VERSION_NOT_CURRENT",
                        f"Draft {dfid} names shipment {draft.shipment_id} version "
                        f"{draft.shipment_version}, but the current received version is "
                        f"{current.version if current else 'none'}.",
                        "draft_id",
                    )
                revision = staged.shipments[f"{draft.shipment_id}@{draft.shipment_version}"]
                if revision.status == "CANCELLED":
                    raise _Refusal(
                        "SHIPMENT_CANCELLED",
                        f"Shipment {draft.shipment_id} version {draft.shipment_version} is CANCELLED; the "
                        f"draft cannot be exported. Record a delivery exception instead.",
                        "draft_id",
                    )
                custody = self._usable_custody(staged, revision)
                if custody is None:
                    raise _Refusal(
                        "CUSTODY_NOT_FOUND",
                        f"Shipment {draft.shipment_id} version {draft.shipment_version} has no usable "
                        f"custody record.",
                        "draft_id",
                    )
                if delivered_at is None:
                    delivered = _instant(draft.delivered_at, "delivered_at")
                else:
                    delivered = _instant(delivered_at, "delivered_at")
                    picked = _instant(custody.picked_up_at, "picked_up_at")
                    if delivered < picked:
                        raise _Refusal(
                            "DELIVERY_BEFORE_PICKUP",
                            f"delivered_at {delivered_at} is earlier than picked_up_at "
                            f"{custody.picked_up_at}.",
                            "delivered_at",
                        )
                    if delivered > now:
                        raise _Refusal(
                            "DELIVERY_IN_FUTURE",
                            f"delivered_at {delivered_at} is later than current time "
                            f"{self.config.current_time}.",
                            "delivered_at",
                        )
                    draft.delivered_at = delivered_at
                temperature_min, temperature_max, condition = self._derive_evidence(
                    staged, revision, custody, delivered, draft.shipment_version
                )
                draft.temperature_min_c = temperature_min
                draft.temperature_max_c = temperature_max
                draft.condition = condition
            else:
                if delivered_at is not None:
                    if _instant(delivered_at, "delivered_at") != _instant(
                        draft.delivered_at, "delivered_at"
                    ):
                        raise _Refusal(
                            "DELIVERED_AT_FIXED",
                            f"delivered_at {delivered_at} differs from the exported delivery time "
                            f"{draft.delivered_at}; a wrong delivered_at needs a VOID and a new delivery_id.",
                            "delivered_at",
                        )
                current = self._current_confirmation(staged, draft.delivery_id)
                if (
                    current is None
                    or draft.predecessor is None
                    or current.status != "DELIVERED"
                    or current.version != draft.version - 1
                    or current.version != draft.predecessor.version
                ):
                    raise _Refusal(
                        "DRAFT_STALE",
                        f"Correction draft {dfid} no longer follows the current exported revision of "
                        f"delivery {draft.delivery_id}; export or discard it and prepare a fresh correction.",
                        "draft_id",
                    )
                revision = self._find_revision(staged, draft.shipment_id, draft.shipment_version)
                if revision is None:
                    raise _Refusal(
                        "SHIPMENT_NOT_FOUND",
                        f"Draft {dfid} names shipment {draft.shipment_id} version "
                        f"{draft.shipment_version}, which is not in the received shipment history.",
                        "draft_id",
                    )
                custody = self._usable_custody(staged, revision)
                if custody is None:
                    raise _Refusal(
                        "CUSTODY_NOT_FOUND",
                        f"Shipment {draft.shipment_id} version {draft.shipment_version} has no usable "
                        f"custody record.",
                        "draft_id",
                    )
                delivered = _instant(draft.delivered_at, "delivered_at")
                temperature_min, temperature_max, condition = self._derive_evidence(
                    staged, revision, custody, delivered, draft.shipment_version
                )
                draft.temperature_min_c = temperature_min
                draft.temperature_max_c = temperature_max
                draft.condition = condition
            self._commit(staged)
            return {
                "draft_id": draft.draft_id,
                "draft_kind": draft.draft_kind,
                "preview": _delivery_wire(draft),
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def discard_delivery_confirmation_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft, releasing a never-exported delivery_id for reuse.

        Any unsent NEW, CORRECTION or VOID draft may be discarded. A NEW draft whose delivery_id
        was never exported returns that identifier to the reuse pool; CORRECTION and VOID drafts
        keep theirs because exported history exists.

        Args:
            draft_id: Unsent draft identifier from any draft creation tool or
                list_delivery_confirmation_drafts.

        Returns:
            draft_id, delivery_id, discarded true and delivery_id_released telling whether the
            identifier is available for a later first-version draft, or a refusal envelope.
        """
        try:
            staged = self._stage()
            dfid = _text(draft_id, "draft_id")
            draft = staged.delivery_confirmation_drafts.get(dfid)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent draft {dfid}; list_delivery_confirmation_drafts returns existing draft_ids.",
                    "draft_id",
                )
            del staged.delivery_confirmation_drafts[dfid]
            released = False
            exported = any(
                item.delivery_id == draft.delivery_id for item in staged.delivery_confirmations.values()
            )
            if draft.draft_kind == "NEW" and not exported:
                if draft.delivery_id not in staged.released_delivery_ids:
                    staged.released_delivery_ids.append(draft.delivery_id)
                released = True
            self._commit(staged)
            return {
                "draft_id": dfid,
                "delivery_id": draft.delivery_id,
                "discarded": True,
                "delivery_id_released": released,
            }
        except _Refusal as exc:
            return exc.body()

    @tool
    def export_delivery_confirmation(self, draft_id: str) -> dict:
        """Export the complete current DeliveryConfirmation wire for a draft to SeabrookTransfusion.

        A NEW draft is revalidated against the current received shipment version, the usable
        custody record and current time, and exports version 1 with predecessor null. A CORRECTION
        draft must follow the delivery's current exported DELIVERED revision and exports the next
        version with recomputed evidence. A VOID draft exports the copied wire with status VOID and
        ends the delivery. The draft is removed and the exported revision becomes immutable
        history; nothing is exported when any precondition fails.

        Args:
            draft_id: Unsent draft identifier from create_delivery_confirmation_draft,
                prepare_delivery_confirmation_correction or prepare_delivery_confirmation_void.

        Returns:
            The exported twelve-key wire object with delivery_id, version, predecessor,
            shipment_id, shipment_version, hospital_id, courier_id, delivered_at,
            temperature_min_c, temperature_max_c, condition and status, or a refusal envelope with
            no state change.
        """
        try:
            now = _instant(self.config.current_time, "current_time")
            staged = self._stage()
            dfid = _text(draft_id, "draft_id")
            draft = staged.delivery_confirmation_drafts.get(dfid)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent draft {dfid}; list_delivery_confirmation_drafts returns existing draft_ids.",
                    "draft_id",
                )
            key = f"{draft.delivery_id}@{draft.version}"
            if key in staged.delivery_confirmations:
                raise _Refusal(
                    "VERSION_ALREADY_EXPORTED",
                    f"Delivery {draft.delivery_id} version {draft.version} has already been exported; "
                    f"prepare a new correction or void draft.",
                    "draft_id",
                )
            if draft.draft_kind == "NEW":
                revision = self._find_revision(staged, draft.shipment_id, draft.shipment_version)
                if revision is None:
                    raise _Refusal(
                        "SHIPMENT_NOT_FOUND",
                        f"Draft {dfid} names shipment {draft.shipment_id} version "
                        f"{draft.shipment_version}, which is not in the received shipment history.",
                        "draft_id",
                    )
                current = self._current_revision(staged, draft.shipment_id)
                if current is None or current.version != draft.shipment_version:
                    raise _Refusal(
                        "SHIPMENT_VERSION_NOT_CURRENT",
                        f"Draft {dfid} names shipment {draft.shipment_id} version "
                        f"{draft.shipment_version}, but the current received version is "
                        f"{current.version if current else 'none'}.",
                        "draft_id",
                    )
                if revision.status == "CANCELLED":
                    raise _Refusal(
                        "SHIPMENT_CANCELLED",
                        f"Shipment {draft.shipment_id} version {draft.shipment_version} is CANCELLED; record "
                        f"a delivery exception instead of exporting a delivery confirmation.",
                        "draft_id",
                    )
                custody = self._usable_custody(staged, revision)
                if custody is None:
                    raise _Refusal(
                        "CUSTODY_NOT_FOUND",
                        f"Shipment {draft.shipment_id} version {draft.shipment_version} has no usable "
                        f"custody record.",
                        "draft_id",
                    )
                delivered = _instant(draft.delivered_at, "delivered_at")
                if delivered < _instant(custody.picked_up_at, "picked_up_at"):
                    raise _Refusal(
                        "DELIVERY_BEFORE_PICKUP",
                        f"delivered_at {draft.delivered_at} is earlier than picked_up_at "
                        f"{custody.picked_up_at}.",
                        "draft_id",
                    )
                if delivered > now:
                    raise _Refusal(
                        "DELIVERY_IN_FUTURE",
                        f"delivered_at {draft.delivered_at} is later than current time "
                        f"{self.config.current_time}.",
                        "draft_id",
                    )
                temperature_min, temperature_max, condition = self._derive_evidence(
                    staged, revision, custody, delivered, draft.shipment_version
                )
            else:
                current = self._current_confirmation(staged, draft.delivery_id)
                if current is None:
                    raise _Refusal(
                        "DELIVERY_NOT_FOUND",
                        f"Draft {dfid} names delivery {draft.delivery_id}, which has no exported revision.",
                        "draft_id",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "DELIVERY_ALREADY_VOID",
                        f"Delivery {draft.delivery_id} version {current.version} is VOID; a voided delivery "
                        f"is terminal and never becomes current again.",
                        "draft_id",
                    )
                if (
                    draft.predecessor is None
                    or current.version != draft.version - 1
                    or current.version != draft.predecessor.version
                ):
                    raise _Refusal(
                        "DRAFT_STALE",
                        f"Draft {dfid} must follow the current exported revision {current.version} of "
                        f"delivery {draft.delivery_id} as version {current.version + 1}; prepare a fresh "
                        f"draft.",
                        "draft_id",
                    )
                for fixed_field in (
                    "shipment_id",
                    "shipment_version",
                    "hospital_id",
                    "courier_id",
                    "delivered_at",
                ):
                    if getattr(draft, fixed_field) != getattr(current, fixed_field):
                        raise _Refusal(
                            "DRAFT_STALE",
                            f"Draft {dfid} {fixed_field} {getattr(draft, fixed_field)!r} differs from "
                            f"exported revision {current.version} {getattr(current, fixed_field)!r}; a wrong "
                            f"fixed field needs a VOID and a new delivery_id.",
                            "draft_id",
                        )
                if draft.draft_kind == "CORRECTION":
                    revision = self._find_revision(staged, draft.shipment_id, draft.shipment_version)
                    if revision is None:
                        raise _Refusal(
                            "SHIPMENT_NOT_FOUND",
                            f"Draft {dfid} names shipment {draft.shipment_id} version "
                            f"{draft.shipment_version}, which is not in the received shipment history.",
                            "draft_id",
                        )
                    custody = self._usable_custody(staged, revision)
                    if custody is None:
                        raise _Refusal(
                            "CUSTODY_NOT_FOUND",
                            f"Shipment {draft.shipment_id} version {draft.shipment_version} has no usable "
                            f"custody record.",
                            "draft_id",
                        )
                    delivered = _instant(draft.delivered_at, "delivered_at")
                    temperature_min, temperature_max, condition = self._derive_evidence(
                        staged, revision, custody, delivered, draft.shipment_version
                    )
                else:
                    temperature_min = draft.temperature_min_c
                    temperature_max = draft.temperature_max_c
                    condition = draft.condition
            confirmation = DeliveryConfirmationRevision(
                delivery_id=draft.delivery_id,
                version=draft.version,
                predecessor=None
                if draft.predecessor is None
                else DeliveryPredecessor(
                    delivery_id=draft.predecessor.delivery_id, version=draft.predecessor.version
                ),
                shipment_id=draft.shipment_id,
                shipment_version=draft.shipment_version,
                hospital_id=draft.hospital_id,
                courier_id=draft.courier_id,
                delivered_at=draft.delivered_at,
                temperature_min_c=temperature_min,
                temperature_max_c=temperature_max,
                condition=condition,
                status="VOID" if draft.draft_kind == "VOID" else "DELIVERED",
                exported_at=self.config.current_time,
            )
            staged.delivery_confirmations[key] = confirmation
            del staged.delivery_confirmation_drafts[dfid]
            self._commit(staged)
            return _delivery_wire(confirmation)
        except _Refusal as exc:
            return exc.body()

    # -------------------------------------------------------------- read tools

    @tool
    def list_received_shipments(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported Shipment revisions with every wire value and derived custody state.

        Newest received revision first. Each item repeats the wire exactly as received plus
        received_at, is_current for the highest version of that shipment_id and local_state
        derived from current records: CANCELLED, EXCEPTION, DELIVERED, IN_TRANSIT or PACKED.
        Read-only.

        Args:
            shipment_id: Optional shipment identifier filter.
            order_id: Optional hospital component order identifier filter.
            status: Optional producer status filter: PACKED, IN_TRANSIT, DELIVERED, CANCELLED or
                EXCEPTION.
            current_only: If true, only the highest received version per shipment_id; if false,
                every received revision. Defaults to true.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries shipment_id,
            version, predecessor, order_id, order_version, hospital_id, courier_id, packed_at,
            total_units, components, status, received_at, is_current and local_state.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            only_current = _boolean(current_only, "current_only")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            oid_filter = _opt_text(order_id, "order_id")
            status_filter = None if status is None else _choice(status, "status", SHIPMENT_STATUSES)
            rows = []
            for revision in staged.shipments.values():
                if sid_filter is not None and revision.shipment_id != sid_filter:
                    continue
                if oid_filter is not None and revision.order_id != oid_filter:
                    continue
                if status_filter is not None and revision.status != status_filter:
                    continue
                rows.append(revision)
            rows.sort(
                key=lambda item: (
                    _instant(item.received_at, "received_at"),
                    item.shipment_id,
                    item.version,
                ),
                reverse=True,
            )
            if only_current:
                current_versions: Dict[str, int] = {}
                for revision in rows:
                    if revision.shipment_id not in current_versions:
                        current = self._current_revision(staged, revision.shipment_id)
                        current_versions[revision.shipment_id] = current.version if current else 0
                rows = [
                    item for item in rows if item.version == current_versions.get(item.shipment_id)
                ]
            items = []
            for revision in rows:
                payload = _shipment_wire(revision)
                current = self._current_revision(staged, revision.shipment_id)
                payload["received_at"] = revision.received_at
                payload["is_current"] = current is not None and current.version == revision.version
                payload["local_state"] = self._local_state(staged, revision.shipment_id)
                items.append(payload)
            return self._page(items, lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def list_custody_records(
        self,
        pickup_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List courier custody records, newest pickup first.

        Each item retains the picked-up shipment revision, the unit count actually taken, the
        handover seal observation, the baseline temperature and the pickup instant. Read-only.

        Args:
            pickup_id: Optional custody record identifier filter.
            shipment_id: Optional shipment identifier filter.
            shipment_version: Optional shipment version filter.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries pickup_id,
            shipment_id, shipment_version, picked_up_at, units_taken, container_seal_intact and
            baseline_temp_c.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            pid_filter = _opt_text(pickup_id, "pickup_id")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            sver_filter = (
                None
                if shipment_version is None
                else _integer(shipment_version, "shipment_version", minimum=1)
            )
            rows = []
            for record in staged.custody_records.values():
                if pid_filter is not None and record.pickup_id != pid_filter:
                    continue
                if sid_filter is not None and record.shipment_id != sid_filter:
                    continue
                if sver_filter is not None and record.shipment_version != sver_filter:
                    continue
                rows.append(record)
            rows.sort(
                key=lambda item: (_instant(item.picked_up_at, "picked_up_at"), item.pickup_id),
                reverse=True,
            )
            items = [
                {
                    "pickup_id": record.pickup_id,
                    "shipment_id": record.shipment_id,
                    "shipment_version": record.shipment_version,
                    "picked_up_at": record.picked_up_at,
                    "units_taken": record.units_taken,
                    "container_seal_intact": record.container_seal_intact,
                    "baseline_temp_c": record.baseline_temp_c,
                }
                for record in rows
            ]
            return self._page(items, lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def list_temperature_logs(
        self,
        pickup_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        include_superseded: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List transport temperature readings, newest recording first.

        Superseded readings are retained with their replacement links so the effective series
        behind a delivery confirmation stays auditable; effective is true only when a reading has
        not been superseded. Read-only.

        Args:
            pickup_id: Optional custody record identifier filter.
            shipment_id: Optional shipment identifier filter.
            shipment_version: Optional shipment version filter.
            include_superseded: If true, include superseded readings; if false, only effective
                readings. Defaults to true.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries log_id, pickup_id,
            shipment_id, shipment_version, recorded_at, temperature_c, optional
            supersedes_log_id, optional superseded_by_log_id and effective.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            with_superseded = _boolean(include_superseded, "include_superseded")
            pid_filter = _opt_text(pickup_id, "pickup_id")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            sver_filter = (
                None
                if shipment_version is None
                else _integer(shipment_version, "shipment_version", minimum=1)
            )
            rows = []
            for log in staged.temperature_logs.values():
                if pid_filter is not None and log.pickup_id != pid_filter:
                    continue
                if sid_filter is not None and log.shipment_id != sid_filter:
                    continue
                if sver_filter is not None and log.shipment_version != sver_filter:
                    continue
                if not with_superseded and log.superseded_by_log_id is not None:
                    continue
                rows.append(log)
            rows.sort(
                key=lambda item: (_instant(item.recorded_at, "recorded_at"), item.log_id),
                reverse=True,
            )
            items = []
            for log in rows:
                payload = {
                    "log_id": log.log_id,
                    "pickup_id": log.pickup_id,
                    "shipment_id": log.shipment_id,
                    "shipment_version": log.shipment_version,
                    "recorded_at": log.recorded_at,
                    "temperature_c": log.temperature_c,
                    "effective": log.superseded_by_log_id is None,
                }
                if log.supersedes_log_id is not None:
                    payload["supersedes_log_id"] = log.supersedes_log_id
                if log.superseded_by_log_id is not None:
                    payload["superseded_by_log_id"] = log.superseded_by_log_id
                items.append(payload)
            return self._page(items, lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def list_delivery_confirmation_drafts(
        self,
        draft_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        draft_kind: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent NEW, CORRECTION and VOID drafts with their exact full wire preview.

        Newest created first, so draft identity, version, predecessor and derived temperatures and
        condition can be verified before export. Read-only.

        Args:
            draft_id: Optional draft identifier filter.
            delivery_id: Optional delivery identifier filter.
            shipment_id: Optional shipment identifier filter.
            draft_kind: Optional draft kind filter: NEW, CORRECTION or VOID.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries draft_id,
            draft_kind, created_at and preview holding the twelve wire keys exactly as they would
            be exported.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            dfid_filter = _opt_text(draft_id, "draft_id")
            did_filter = _opt_text(delivery_id, "delivery_id")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            kind_filter = (
                None if draft_kind is None else _choice(draft_kind, "draft_kind", DRAFT_KINDS)
            )
            rows = []
            for draft in staged.delivery_confirmation_drafts.values():
                if dfid_filter is not None and draft.draft_id != dfid_filter:
                    continue
                if did_filter is not None and draft.delivery_id != did_filter:
                    continue
                if sid_filter is not None and draft.shipment_id != sid_filter:
                    continue
                if kind_filter is not None and draft.draft_kind != kind_filter:
                    continue
                rows.append(draft)
            rows.sort(
                key=lambda item: (_instant(item.created_at, "created_at"), item.draft_id),
                reverse=True,
            )
            items = [
                {
                    "draft_id": draft.draft_id,
                    "draft_kind": draft.draft_kind,
                    "created_at": draft.created_at,
                    "preview": _delivery_wire(draft),
                }
                for draft in rows
            ]
            return self._page(items, lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        status: Optional[str] = None,
        condition: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported DeliveryConfirmation revisions with currentness and evidence staleness.

        Newest export first. Each item repeats the exported wire plus exported_at, is_current for
        the highest version of that delivery_id and evidence_current: true for VOID revisions and
        for DELIVERED revisions whose shipment version is still current and whose temperatures and
        condition still match current effective evidence; false once later readings, exceptions or
        a later shipment version make it stale. Read-only.

        Args:
            delivery_id: Optional delivery identifier filter.
            shipment_id: Optional shipment identifier filter.
            shipment_version: Optional shipment version filter.
            status: Optional status filter: DELIVERED or VOID.
            condition: Optional condition filter: ACCEPTABLE, EXCURSION or REJECTED.
            current_only: If true, only the highest exported version per delivery_id; if false,
                all exported revisions. Defaults to true.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries delivery_id,
            version, predecessor, shipment_id, shipment_version, hospital_id, courier_id,
            delivered_at, temperature_min_c, temperature_max_c, condition, status, exported_at,
            is_current and evidence_current.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            only_current = _boolean(current_only, "current_only")
            did_filter = _opt_text(delivery_id, "delivery_id")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            sver_filter = (
                None
                if shipment_version is None
                else _integer(shipment_version, "shipment_version", minimum=1)
            )
            status_filter = None if status is None else _choice(status, "status", DELIVERY_STATUSES)
            condition_filter = (
                None if condition is None else _choice(condition, "condition", DELIVERY_CONDITIONS)
            )
            rows = []
            for revision in staged.delivery_confirmations.values():
                if did_filter is not None and revision.delivery_id != did_filter:
                    continue
                if sid_filter is not None and revision.shipment_id != sid_filter:
                    continue
                if sver_filter is not None and revision.shipment_version != sver_filter:
                    continue
                if status_filter is not None and revision.status != status_filter:
                    continue
                if condition_filter is not None and revision.condition != condition_filter:
                    continue
                rows.append(revision)
            rows.sort(
                key=lambda item: (
                    _instant(item.exported_at, "exported_at"),
                    item.delivery_id,
                    item.version,
                ),
                reverse=True,
            )
            if only_current:
                current_versions: Dict[str, int] = {}
                for revision in rows:
                    if revision.delivery_id not in current_versions:
                        current = self._current_confirmation(staged, revision.delivery_id)
                        current_versions[revision.delivery_id] = current.version if current else 0
                rows = [
                    item for item in rows if item.version == current_versions.get(item.delivery_id)
                ]
            items = []
            for revision in rows:
                payload = _delivery_wire(revision)
                current = self._current_confirmation(staged, revision.delivery_id)
                payload["exported_at"] = revision.exported_at
                payload["is_current"] = current is not None and current.version == revision.version
                payload["evidence_current"] = self._evidence_current(staged, revision)
                items.append(payload)
            return self._page(items, lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def list_delivery_exceptions(
        self,
        exception_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        exception_kind: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List courier-local delivery exception records, newest observation first.

        OPEN exceptions of kinds SEAL_BREACH, REFUSAL, MISSING_UNITS and WRONG_DESTINATION drive a
        REJECTED delivery condition, so this readback shows why a draft or correction carries its
        condition. Read-only.

        Args:
            exception_id: Optional exception identifier filter.
            shipment_id: Optional shipment identifier filter.
            shipment_version: Optional shipment version filter.
            exception_kind: Optional kind filter: DELAY, SEAL_BREACH, TEMPERATURE_EXCURSION,
                REFUSAL, MISSING_UNITS or WRONG_DESTINATION.
            status: Optional status filter: OPEN or VOID.
            limit: Maximum items to return; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            An envelope with items, total, limit and offset. Each item carries exception_id,
            shipment_id, shipment_version, exception_kind, observed_at, affected_units, narrative,
            status and voided_at once voided.
        """
        try:
            staged = self.config
            lim, off = self._paging(limit, offset)
            eid_filter = _opt_text(exception_id, "exception_id")
            sid_filter = _opt_text(shipment_id, "shipment_id")
            sver_filter = (
                None
                if shipment_version is None
                else _integer(shipment_version, "shipment_version", minimum=1)
            )
            kind_filter = (
                None
                if exception_kind is None
                else _choice(exception_kind, "exception_kind", EXCEPTION_KINDS)
            )
            status_filter = None if status is None else _choice(status, "status", ("OPEN", "VOID"))
            rows = []
            for record in staged.delivery_exceptions.values():
                if eid_filter is not None and record.exception_id != eid_filter:
                    continue
                if sid_filter is not None and record.shipment_id != sid_filter:
                    continue
                if sver_filter is not None and record.shipment_version != sver_filter:
                    continue
                if kind_filter is not None and record.exception_kind != kind_filter:
                    continue
                if status_filter is not None and record.status != status_filter:
                    continue
                rows.append(record)
            rows.sort(
                key=lambda item: (_instant(item.observed_at, "observed_at"), item.exception_id),
                reverse=True,
            )
            return self._page([_exception_payload(record) for record in rows], lim, off)
        except _Refusal as exc:
            return exc.body()

    @tool
    def get_reference_data(self) -> dict:
        """Read the shared reference rows used for import validation and condition derivation.

        Transport bands are the only source of EXCURSION limits; storage bands are labelled
        separately and never drive a delivery condition. Read-only.

        Returns:
            facilities, couriers, product_codes, abo_rh_codes, transport_bands and storage_bands.
            Each band carries product_code, optional lower_bound_c and upper_bound_c in degrees
            Celsius and a basis of TRANSPORT or STORAGE.
        """
        staged = self.config

        def band_rows(bands: Dict[str, TemperatureBand]) -> List[dict]:
            rows = []
            for product_code in sorted(bands):
                band = bands[product_code]
                row: Dict[str, Union[str, float]] = {"product_code": band.product_code}
                if band.lower_bound_c is not None:
                    row["lower_bound_c"] = band.lower_bound_c
                if band.upper_bound_c is not None:
                    row["upper_bound_c"] = band.upper_bound_c
                row["basis"] = band.basis
                rows.append(row)
            return rows

        return {
            "facilities": [
                {
                    "facility_id": staged.facilities[key].facility_id,
                    "name": staged.facilities[key].name,
                    "role": staged.facilities[key].role,
                }
                for key in sorted(staged.facilities)
            ],
            "couriers": [
                {"courier_id": staged.couriers[key].courier_id, "name": staged.couriers[key].name}
                for key in sorted(staged.couriers)
            ],
            "product_codes": list(staged.product_codes),
            "abo_rh_codes": list(staged.abo_rh_codes),
            "transport_bands": band_rows(staged.transport_bands),
            "storage_bands": band_rows(staged.storage_bands),
        }


DATABASE_SCHEMA = [
    ShipmentComponent,
    ShipmentPredecessor,
    DeliveryPredecessor,
    ReceivedShipmentRevision,
    CustodyRecord,
    TransportTemperatureLog,
    DeliveryConfirmationDraft,
    DeliveryConfirmationRevision,
    DeliveryExceptionRecord,
    Facility,
    Courier,
    TemperatureBand,
    CoastlineColdChainModel,
]

TOOL_CLASS = CoastlineColdChain
