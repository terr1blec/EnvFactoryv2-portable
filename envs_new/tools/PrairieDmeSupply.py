"""PrairieDmeSupply — Prairie DME Supply intake-and-dispatch console (BHDME-2026).

Single-operator console for the Black Hills DME Network supplier member PRA-DME-01:
imports hospital DME orders, exports prior-auth requests and manufacturer purchase
orders, records serialized stock, exports delivery confirmations and setup requests.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

NETWORK_ID = "BHDME-2026"
PRAIRIE_ID = "PRA-DME-01"
HOSPITAL_ID = "BH-HOSP-01"
PAYER_ID = "GPA-2026"
MANUFACTURER_ID = "SUM-DME-04"
AGENCY_ID = "FHR-07"

DENVER = ZoneInfo("America/Denver")
INITIAL_TIME = "2026-09-14T14:00:00Z"
_SEASON_START = date(2026, 9, 1)
_SEASON_END = date(2027, 3, 31)

ORDER_STATUSES = ("DRAFT", "SENT", "ACCEPTED", "WITHDRAWN", "COMPLETED")
REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_STATUSES = ("FINAL", "AMENDED", "WITHDRAWN")
DECISIONS = ("APPROVED", "PARTIAL", "DENIED")
PO_STATUSES = ("OPEN", "CANCELLED")
SHIPMENT_STATUSES = ("SHIPPED", "DELIVERED", "VOID")
STOCK_STATUSES = ("AVAILABLE", "RESERVED", "DELIVERED", "QUARANTINED", "VOID")
CONDITIONS = ("GOOD", "DAMAGED")
DELIVERY_STATUSES = ("DELIVERED", "EXCEPTION", "VOID")
SETUP_STATUSES = ("REQUESTED", "WITHDRAWN")
VISIT_WINDOWS = ("AM", "PM", "EVENING")
EQUIPMENT_CODES = ("E0470", "E1390", "E0601", "E0302")


# --------------------------------------------------------------------------- #
# primitive helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _parse_ts(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("calendar date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def _key(business_id: str, version: int) -> str:
    return f"{business_id}#v{version}"


def _need_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string", field)
    if not allow_empty and value == "":
        raise _Refusal("VALIDATION_ERROR", f"{field} must not be empty", field)
    return value


def _need_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be >= {minimum}", field)
    return value


def _need_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a boolean", field)
    return value


def _need_ts(value, field: str) -> datetime:
    _need_str(value, field)
    try:
        return _parse_ts(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC timestamp", field)


def _need_date(value, field: str) -> date:
    _need_str(value, field)
    try:
        return _parse_date(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 calendar date (YYYY-MM-DD)", field)


def _need_enum(value, field: str, allowed) -> str:
    _need_str(value, field)
    if value not in allowed:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be one of {', '.join(allowed)}", field)
    return value


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
class NetworkMember(BaseModel):
    member_id: str = Field(description="Network member identifier.")
    name: str = Field(description="Display name of the member.")
    roles: List[Literal["network", "hospital", "supplier", "payer", "manufacturer", "home_health"]] = Field(
        default_factory=list, description="Roles held by the member."
    )
    street: Optional[str] = Field(default=None, description="Street address; populated only for PRA-DME-01.")
    city: Optional[str] = Field(default=None, description="City; populated only for PRA-DME-01.")
    state: Optional[str] = Field(default=None, description="Two-letter state; populated only for PRA-DME-01.")
    postal_code: Optional[str] = Field(default=None, description="Postal code; populated only for PRA-DME-01.")
    requires_prior_auth: bool = Field(
        default=False, description="True only for GPA-2026: the plan requires prior authorization."
    )


class EquipmentItem(BaseModel):
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="HCPCS equipment code.")
    description: str = Field(description="Network description of the equipment code.")
    quantity_unit: Literal["each"] = Field(default="each", description="Unit of measure for quantity.")


class ReceivedDmeOrder(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    order_id: str = Field(description="Hospital DME order business ID.")
    order_version: int = Field(ge=1, description="Order version starting at 1; highest is current.")
    order_status: Literal["DRAFT", "SENT", "ACCEPTED", "WITHDRAWN", "COMPLETED"] = Field(
        description="Order status; DRAFT is never imported."
    )
    case_id: str = Field(description="Hospital discharge case identifier.")
    hospital_id: str = Field(description="Producing hospital, always BH-HOSP-01.")
    patient_reference: str = Field(description="Hospital patient reference used on downstream wires.")
    payer_id: str = Field(description="Payer for the order.")
    ordering_physician_npi: str = Field(description="Ten-digit ordering physician NPI.")
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="HCPCS equipment code.")
    equipment_description: str = Field(description="General equipment description from the hospital.")
    quantity: int = Field(ge=1, description="Ordered quantity in each.")
    delivery_street: str = Field(description="Patient delivery street address.")
    delivery_city: str = Field(description="Patient delivery city.")
    delivery_state: str = Field(description="Patient delivery state.")
    delivery_postal_code: str = Field(description="Patient delivery postal code.")
    requested_delivery_date: str = Field(description="Requested delivery date, ISO date in America/Denver.")
    discharge_date: str = Field(description="Hospital discharge date, ISO date in America/Denver.")
    order_notes: str = Field(default="", description="Free-text order notes; the only necessity evidence held.")
    ordered_at: str = Field(description="Order timestamp, ISO 8601 UTC.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior order version superseded; null only for version 1."
    )


class PriorAuthRequest(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    auth_request_id: str = Field(description="Prior-auth request business ID.")
    auth_request_version: int = Field(ge=1, description="Request version starting at 1; highest is current.")
    auth_request_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Exported request status.")
    order_id: str = Field(description="Order business ID this request cites.")
    order_version: int = Field(ge=1, description="Order version this request cites.")
    supplier_id: str = Field(description="Supplier, always PRA-DME-01.")
    payer_id: str = Field(description="Payer derived from the order.")
    patient_reference: str = Field(description="Patient reference derived from the order.")
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Equipment code from the order.")
    quantity: int = Field(ge=1, description="Ordered quantity in each.")
    requested_start_date: str = Field(description="Requested start date, ISO date in America/Denver.")
    requested_end_date: str = Field(description="Requested end date, ISO date in America/Denver.")
    medical_necessity_summary: str = Field(description="Summary supported by the order notes.")
    ordering_physician_npi: str = Field(description="Ordering physician NPI from the order.")
    submitted_at: str = Field(description="Initial submission timestamp, ISO 8601 UTC; preserved on later versions.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior request version superseded; null only for version 1."
    )


class ReceivedAuthDecision(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    auth_decision_id: str = Field(description="Auth decision business ID.")
    auth_decision_version: int = Field(ge=1, description="Decision version starting at 1; highest is current.")
    auth_decision_status: Literal["FINAL", "AMENDED", "WITHDRAWN"] = Field(description="Decision record status.")
    auth_request_id: str = Field(description="Cited prior-auth request ID.")
    auth_request_version: int = Field(ge=1, description="Cited prior-auth request version.")
    order_id: str = Field(description="Cited order ID; must match the request.")
    order_version: int = Field(ge=1, description="Cited order version; must match the request.")
    payer_id: str = Field(description="Payer, always GPA-2026.")
    patient_reference: str = Field(description="Patient reference; must match the request.")
    decision: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(description="Payer decision outcome.")
    approved_quantity: Optional[int] = Field(
        default=None, description="Approved quantity in each; null exactly for a DENIED decision."
    )
    approved_start_date: Optional[str] = Field(
        default=None, description="Approved start date; null exactly for a DENIED decision."
    )
    approved_end_date: Optional[str] = Field(
        default=None, description="Approved end date; null exactly for a DENIED decision."
    )
    decision_reason_code: str = Field(description="Payer reason code; open passthrough.")
    decision_at: str = Field(description="Decision timestamp, ISO 8601 UTC.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior decision version superseded; null only for version 1."
    )


class PurchaseOrder(BaseModel):
    order_id: str = Field(description="Local linkage to the order; not part of the PO wire.")
    order_version: int = Field(ge=1, description="Local linkage to the order version; not part of the PO wire.")
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    purchase_order_id: str = Field(description="Purchase-order business ID.")
    purchase_order_version: int = Field(ge=1, description="PO version starting at 1; highest is current.")
    purchase_order_status: Literal["OPEN", "CANCELLED"] = Field(description="PO status produced by Prairie.")
    supplier_id: str = Field(description="Supplier, always PRA-DME-01.")
    manufacturer_id: str = Field(description="Manufacturer, always SUM-DME-04.")
    auth_decision_id: str = Field(description="Approving decision business ID.")
    auth_decision_version: int = Field(ge=1, description="Approving decision version.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Equipment code from the order.")
    item_description: str = Field(description="Equipment description from the order.")
    quantity: int = Field(ge=1, description="Procurement quantity in each.")
    ship_to_name: str = Field(description="Prairie DME Supply ship-to name.")
    ship_to_street: str = Field(description="Prairie DME Supply ship-to street.")
    ship_to_city: str = Field(description="Prairie DME Supply ship-to city.")
    ship_to_state: str = Field(description="Prairie DME Supply ship-to state.")
    ship_to_postal_code: str = Field(description="Prairie DME Supply ship-to postal code.")
    needed_by_date: str = Field(description="Date the item is needed, ISO date in America/Denver.")
    created_at: str = Field(description="Initial PO creation timestamp, ISO 8601 UTC; preserved on later versions.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior PO version superseded; null only for version 1."
    )


class ReceivedShipmentConfirmation(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    shipment_id: str = Field(description="Shipment business ID.")
    shipment_version: int = Field(ge=1, description="Shipment version starting at 1; highest is current.")
    shipment_status: Literal["SHIPPED", "DELIVERED", "VOID"] = Field(description="Shipment status.")
    purchase_order_id: str = Field(description="Cited purchase-order ID.")
    purchase_order_version: int = Field(ge=1, description="Cited purchase-order version; must be current.")
    manufacturer_id: str = Field(description="Manufacturer, always SUM-DME-04.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Shipped equipment code.")
    quantity: int = Field(ge=1, description="Shipped quantity in each; equals serial_numbers length.")
    serial_numbers: List[str] = Field(default_factory=list, description="Manufacturer serials, one per unit.")
    carrier: str = Field(description="Carrier name; open passthrough.")
    tracking_number: str = Field(description="Carrier tracking number; open passthrough.")
    ship_date: str = Field(description="Ship date, ISO date in America/Denver.")
    estimated_delivery_date: str = Field(description="Estimated delivery date, ISO date in America/Denver.")
    shipped_at: str = Field(description="Shipment timestamp, ISO 8601 UTC.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior shipment version superseded; null only for version 1."
    )


class ReceiptEntry(BaseModel):
    receipt_revision: int = Field(ge=1, description="Local receipt revision this entry records.")
    shipment_id: str = Field(description="Shipment that listed the serial for this receipt.")
    shipment_version: int = Field(ge=1, description="Shipment version used for this receipt.")
    receipt_reference: str = Field(description="Dock receipt or packing-slip reference.")
    received_at: str = Field(description="Receipt timestamp, ISO 8601 UTC.")
    condition: Literal["GOOD", "DAMAGED"] = Field(description="Condition recorded at receipt.")
    voided_at: Optional[str] = Field(default=None, description="Timestamp the receipt was retired, if any.")


class StockUnit(BaseModel):
    serial_number: str = Field(description="Manufacturer-assigned serial recorded exactly as received.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Equipment code from the shipment.")
    source_shipment_id: str = Field(description="Shipment that listed this serial.")
    source_shipment_version: int = Field(ge=1, description="Shipment version used for the current receipt.")
    receipt_reference: str = Field(description="Dock receipt or packing-slip reference.")
    received_at: str = Field(description="Local receipt timestamp, ISO 8601 UTC.")
    condition: Literal["GOOD", "DAMAGED"] = Field(description="Condition recorded at receipt.")
    stock_status: Literal["AVAILABLE", "RESERVED", "DELIVERED", "QUARANTINED", "VOID"] = Field(
        description="Local stock state."
    )
    quarantine_reason: Optional[Literal["DAMAGED", "SHIPMENT_VOID"]] = Field(
        default=None, description="Quarantine reason when quarantined; null otherwise."
    )
    reserved_order_id: Optional[str] = Field(default=None, description="Order this unit is reserved for.")
    reserved_at: Optional[str] = Field(default=None, description="Reservation timestamp, ISO 8601 UTC.")
    delivery_id: Optional[str] = Field(default=None, description="Delivery that consumed the unit.")
    receipt_revision: int = Field(ge=1, description="Local receipt revision starting at 1.")
    receipt_history: List[ReceiptEntry] = Field(default_factory=list, description="Receipt and void evidence.")


class DeliveryConfirmation(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    delivery_id: str = Field(description="Delivery business ID; one record represents one serialized unit.")
    delivery_version: int = Field(ge=1, description="Delivery version starting at 1; highest is current.")
    delivery_status: Literal["DELIVERED", "EXCEPTION", "VOID"] = Field(description="Delivery outcome.")
    order_id: str = Field(description="Order this delivery fulfills.")
    order_version: int = Field(ge=1, description="Order version this delivery fulfills.")
    supplier_id: str = Field(description="Supplier, always PRA-DME-01.")
    patient_reference: str = Field(description="Patient reference derived from the order.")
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Equipment code from the order.")
    serial_number: str = Field(description="One delivered serial number.")
    delivered_at: str = Field(description="Delivery or attempt timestamp, ISO 8601 UTC.")
    delivery_address_verified: bool = Field(description="Whether the address was verified against the order.")
    caregiver_present: bool = Field(description="Whether a responsible adult or caregiver was present.")
    delivery_notes: str = Field(default="", description="Delivery notes retained for proof-of-delivery context.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior delivery version superseded; null only for version 1."
    )


class SetupRequest(BaseModel):
    network_id: str = Field(description="Network identifier, always BHDME-2026.")
    setup_request_id: str = Field(description="Setup-request business ID.")
    setup_request_version: int = Field(ge=1, description="Request version starting at 1; highest is current.")
    setup_request_status: Literal["REQUESTED", "WITHDRAWN"] = Field(description="Setup request status.")
    order_id: str = Field(description="Order business ID.")
    order_version: int = Field(ge=1, description="Order version.")
    delivery_id: str = Field(description="Delivery business ID cited by this request.")
    delivery_version: int = Field(ge=1, description="Delivery version cited by this request.")
    supplier_id: str = Field(description="Supplier, always PRA-DME-01.")
    agency_id: str = Field(description="Home-health agency, always FHR-07.")
    patient_reference: str = Field(description="Patient reference derived from the delivery.")
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(description="Equipment code.")
    serial_number: str = Field(description="Serial number of the delivered unit.")
    requested_visit_date: str = Field(description="Requested visit date, ISO date in America/Denver.")
    requested_visit_window: Literal["AM", "PM", "EVENING"] = Field(description="Requested visit window.")
    setup_instructions: str = Field(default="", description="Instructions for the home-health visit.")
    requested_at: str = Field(description="Initial request timestamp, ISO 8601 UTC; preserved on later versions.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior setup-request version superseded; null only for version 1."
    )


def _default_members() -> Dict[str, NetworkMember]:
    return {
        "BHDME-2026": NetworkMember(member_id="BHDME-2026", name="Black Hills DME Network", roles=["network"]),
        "BH-HOSP-01": NetworkMember(
            member_id="BH-HOSP-01",
            name="Black Hills Regional Hospital",
            roles=["hospital", "supplier", "payer"],
        ),
        "PRA-DME-01": NetworkMember(
            member_id="PRA-DME-01",
            name="Prairie DME Supply",
            roles=["supplier", "payer", "manufacturer", "home_health"],
            street="4820 Dakota Drive",
            city="Rapid City",
            state="SD",
            postal_code="57702",
        ),
        "GPA-2026": NetworkMember(
            member_id="GPA-2026",
            name="Great Plains Advantage",
            roles=["hospital", "supplier", "payer"],
            requires_prior_auth=True,
        ),
        "SUM-DME-04": NetworkMember(
            member_id="SUM-DME-04",
            name="Summit DME Manufacturing",
            roles=["supplier", "manufacturer"],
        ),
        "FHR-07": NetworkMember(
            member_id="FHR-07",
            name="Frontier Home Respiratory",
            roles=["supplier", "home_health"],
        ),
    }


def _default_equipment() -> Dict[str, EquipmentItem]:
    return {
        "E0470": EquipmentItem(equipment_code="E0470", description="Bi-level PAP device"),
        "E1390": EquipmentItem(equipment_code="E1390", description="Oxygen concentrator"),
        "E0601": EquipmentItem(equipment_code="E0601", description="CPAP device"),
        "E0302": EquipmentItem(equipment_code="E0302", description="Bariatric hospital bed"),
    }


_OPENING_ORDER = {
    "network_id": "BHDME-2026",
    "order_id": "DME-2026-0042",
    "order_version": 1,
    "order_status": "SENT",
    "case_id": "CASE-BH-2026-1187",
    "hospital_id": "BH-HOSP-01",
    "patient_reference": "PT-BH-7741",
    "payer_id": "GPA-2026",
    "ordering_physician_npi": "1234567890",
    "equipment_code": "E0470",
    "equipment_description": "Bi-level PAP device",
    "quantity": 1,
    "delivery_street": "918 Sitka Avenue",
    "delivery_city": "Rapid City",
    "delivery_state": "SD",
    "delivery_postal_code": "57701",
    "requested_delivery_date": "2026-09-18",
    "discharge_date": "2026-09-15",
    "order_notes": "Patient requires bi-level PAP; caregiver present for setup.",
    "ordered_at": "2026-09-14T13:40:00Z",
    "supersedes_version": None,
}


def _default_orders() -> Dict[str, ReceivedDmeOrder]:
    record = ReceivedDmeOrder(**_OPENING_ORDER)
    return {_key(record.order_id, record.order_version): record}


class PrairieDmeSupplyState(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Shared clock, ISO 8601 UTC.")
    network_members: Dict[str, NetworkMember] = Field(
        default_factory=_default_members, description="Network reference table keyed by member_id."
    )
    equipment_items: Dict[str, EquipmentItem] = Field(
        default_factory=_default_equipment, description="Closed equipment catalog keyed by equipment_code."
    )
    received_orders: Dict[str, ReceivedDmeOrder] = Field(
        default_factory=_default_orders,
        description="Received hospital order versions keyed by order_id#v<version>.",
    )
    auth_requests: Dict[str, PriorAuthRequest] = Field(
        default_factory=dict, description="Prairie prior-auth request versions keyed by auth_request_id#v<version>."
    )
    auth_decisions: Dict[str, ReceivedAuthDecision] = Field(
        default_factory=dict, description="Received decision versions keyed by auth_decision_id#v<version>."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="Purchase order versions keyed by purchase_order_id#v<version>."
    )
    shipments: Dict[str, ReceivedShipmentConfirmation] = Field(
        default_factory=dict, description="Received shipment versions keyed by shipment_id#v<version>."
    )
    stock_units: Dict[str, StockUnit] = Field(
        default_factory=dict, description="Local serialized stock units keyed by serial_number."
    )
    deliveries: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict, description="Delivery versions keyed by delivery_id#v<version>."
    )
    setup_requests: Dict[str, SetupRequest] = Field(
        default_factory=dict, description="Setup request versions keyed by setup_request_id#v<version>."
    )


AUTHORING_POLICY = {
    "seed": [
        "/network_members",
        "/equipment_items",
        "/received_orders",
        "/auth_requests",
        "/auth_decisions",
        "/purchase_orders",
        "/shipments",
        "/stock_units",
        "/deliveries",
        "/setup_requests",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {"/stock_units": {"key": "serial_number"}},
}


def _authored_version(rows: dict, id_field: str, version_field: str, business_id: str, version: int):
    for row in rows.values():
        if row.get(id_field) == business_id and row.get(version_field) == version:
            return row
    return None


def _check_version_chain(rows: dict, id_field: str, version_field: str, supersedes_field: str, label: str) -> None:
    grouped: Dict[str, list] = {}
    for row in rows.values():
        grouped.setdefault(row.get(id_field), []).append(row)
    for business_id, items in grouped.items():
        items.sort(key=lambda r: r[version_field])
        previous = 0
        for item in items:
            if item[version_field] != previous + 1:
                raise ValueError(
                    f"{label} {business_id}: versions must run 1..N without gaps; found {item[version_field]} after {previous}"
                )
            expected = None if previous == 0 else previous
            if item.get(supersedes_field) != expected:
                raise ValueError(
                    f"{label} {business_id} v{item[version_field]}: {supersedes_field} must be {expected}, got {item.get(supersedes_field)}"
                )
            previous = item[version_field]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for host Seed/Advance authoring. Pure; raises ValueError."""
    immutable = (
        "received_orders",
        "auth_requests",
        "auth_decisions",
        "purchase_orders",
        "shipments",
        "deliveries",
        "setup_requests",
    )
    for collection in immutable:
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(f"{collection}/{key} was removed; versioned network records must be kept")
            if current[key] != row:
                raise ValueError(
                    f"{collection}/{key} was rewritten; add a new version instead of editing committed history"
                )

    members = after.get("network_members") or {}
    equipment = after.get("equipment_items") or {}
    orders = after.get("received_orders") or {}
    requests = after.get("auth_requests") or {}
    decisions = after.get("auth_decisions") or {}
    pos = after.get("purchase_orders") or {}
    shipments = after.get("shipments") or {}
    stock = after.get("stock_units") or {}
    deliveries = after.get("deliveries") or {}
    setups = after.get("setup_requests") or {}

    _check_version_chain(orders, "order_id", "order_version", "supersedes_version", "order")
    _check_version_chain(requests, "auth_request_id", "auth_request_version", "supersedes_version", "auth request")
    _check_version_chain(decisions, "auth_decision_id", "auth_decision_version", "supersedes_version", "auth decision")
    _check_version_chain(pos, "purchase_order_id", "purchase_order_version", "supersedes_version", "purchase order")
    _check_version_chain(shipments, "shipment_id", "shipment_version", "supersedes_version", "shipment")
    _check_version_chain(deliveries, "delivery_id", "delivery_version", "supersedes_version", "delivery")
    _check_version_chain(setups, "setup_request_id", "setup_request_version", "supersedes_version", "setup request")

    for key, order in orders.items():
        if order.get("equipment_code") not in equipment:
            raise ValueError(f"received_orders/{key}: equipment_code {order.get('equipment_code')} is not in the catalog")
        for field, allowed in (("hospital_id", "BH-HOSP-01"), ("payer_id", "GPA-2026")):
            if order.get(field) != allowed:
                raise ValueError(f"received_orders/{key}: {field} must be {allowed}, got {order.get(field)}")
        if order.get("hospital_id") not in members:
            raise ValueError(f"received_orders/{key}: hospital_id {order.get('hospital_id')} is not a network member")

    for key, request in requests.items():
        if request.get("supplier_id") != PRAIRIE_ID:
            raise ValueError(f"auth_requests/{key}: supplier_id must be {PRAIRIE_ID}")
        if _authored_version(orders, "order_id", "order_version", request.get("order_id"), request.get("order_version")) is None:
            raise ValueError(
                f"auth_requests/{key}: cites order {request.get('order_id')} v{request.get('order_version')} which is not held"
            )

    for key, decision in decisions.items():
        request = _authored_version(
            requests, "auth_request_id", "auth_request_version", decision.get("auth_request_id"), decision.get("auth_request_version")
        )
        if request is None:
            raise ValueError(
                f"auth_decisions/{key}: cites auth request {decision.get('auth_request_id')} "
                f"v{decision.get('auth_request_version')} which is not held"
            )
        for field in ("order_id", "order_version", "patient_reference"):
            if decision.get(field) != request.get(field):
                raise ValueError(
                    f"auth_decisions/{key}: {field} must match auth request ({request.get(field)}), got {decision.get(field)}"
                )

    for key, po in pos.items():
        if _authored_version(decisions, "auth_decision_id", "auth_decision_version", po.get("auth_decision_id"), po.get("auth_decision_version")) is None:
            raise ValueError(
                f"purchase_orders/{key}: cites decision {po.get('auth_decision_id')} v{po.get('auth_decision_version')} which is not held"
            )
        if po.get("manufacturer_id") not in members:
            raise ValueError(f"purchase_orders/{key}: manufacturer_id {po.get('manufacturer_id')} is not a network member")

    for key, shipment in shipments.items():
        po = _authored_version(
            pos, "purchase_order_id", "purchase_order_version", shipment.get("purchase_order_id"), shipment.get("purchase_order_version")
        )
        if po is None:
            raise ValueError(
                f"shipments/{key}: cites purchase order {shipment.get('purchase_order_id')} "
                f"v{shipment.get('purchase_order_version')} which is not held"
            )
        if shipment.get("item_code") != po.get("item_code"):
            raise ValueError(f"shipments/{key}: item_code must equal the purchase order item {po.get('item_code')}")
        if len(shipment.get("serial_numbers") or []) != shipment.get("quantity"):
            raise ValueError(f"shipments/{key}: serial_numbers must hold one entry per unit")

    for key, unit in stock.items():
        shipment = _authored_version(
            shipments, "shipment_id", "shipment_version", unit.get("source_shipment_id"), unit.get("source_shipment_version")
        )
        if shipment is None:
            raise ValueError(
                f"stock_units/{key}: cites shipment {unit.get('source_shipment_id')} v{unit.get('source_shipment_version')} which is not held"
            )
        if unit.get("serial_number") not in (shipment.get("serial_numbers") or []):
            raise ValueError(f"stock_units/{key}: serial {unit.get('serial_number')} is not listed on the source shipment")
        if unit.get("item_code") != shipment.get("item_code"):
            raise ValueError(f"stock_units/{key}: item_code must equal the shipment item {shipment.get('item_code')}")
        if unit.get("reserved_order_id") and not any(
            row.get("order_id") == unit.get("reserved_order_id") for row in orders.values()
        ):
            raise ValueError(f"stock_units/{key}: reserved_order_id {unit.get('reserved_order_id')} is not a held order")

    for key, delivery in deliveries.items():
        if _authored_version(orders, "order_id", "order_version", delivery.get("order_id"), delivery.get("order_version")) is None:
            raise ValueError(
                f"deliveries/{key}: cites order {delivery.get('order_id')} v{delivery.get('order_version')} which is not held"
            )

    for key, setup in setups.items():
        if _authored_version(deliveries, "delivery_id", "delivery_version", setup.get("delivery_id"), setup.get("delivery_version")) is None:
            raise ValueError(
                f"setup_requests/{key}: cites delivery {setup.get('delivery_id')} v{setup.get('delivery_version')} which is not held"
            )
        if setup.get("agency_id") != AGENCY_ID:
            raise ValueError(f"setup_requests/{key}: agency_id must be {AGENCY_ID}")


# --------------------------------------------------------------------------- #
# wire serializers
# --------------------------------------------------------------------------- #
def _order_wire(record: ReceivedDmeOrder) -> dict:
    return {
        "network_id": record.network_id,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "order_status": record.order_status,
        "case_id": record.case_id,
        "hospital_id": record.hospital_id,
        "patient_reference": record.patient_reference,
        "payer_id": record.payer_id,
        "ordering_physician_npi": record.ordering_physician_npi,
        "equipment_code": record.equipment_code,
        "equipment_description": record.equipment_description,
        "quantity": record.quantity,
        "delivery_street": record.delivery_street,
        "delivery_city": record.delivery_city,
        "delivery_state": record.delivery_state,
        "delivery_postal_code": record.delivery_postal_code,
        "requested_delivery_date": record.requested_delivery_date,
        "discharge_date": record.discharge_date,
        "order_notes": record.order_notes,
        "ordered_at": record.ordered_at,
        "supersedes_version": record.supersedes_version,
    }


def _request_wire(record: PriorAuthRequest) -> dict:
    return {
        "network_id": record.network_id,
        "auth_request_id": record.auth_request_id,
        "auth_request_version": record.auth_request_version,
        "auth_request_status": record.auth_request_status,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "supplier_id": record.supplier_id,
        "payer_id": record.payer_id,
        "patient_reference": record.patient_reference,
        "equipment_code": record.equipment_code,
        "quantity": record.quantity,
        "requested_start_date": record.requested_start_date,
        "requested_end_date": record.requested_end_date,
        "medical_necessity_summary": record.medical_necessity_summary,
        "ordering_physician_npi": record.ordering_physician_npi,
        "submitted_at": record.submitted_at,
        "supersedes_version": record.supersedes_version,
    }


def _decision_wire(record: ReceivedAuthDecision) -> dict:
    return {
        "network_id": record.network_id,
        "auth_decision_id": record.auth_decision_id,
        "auth_decision_version": record.auth_decision_version,
        "auth_decision_status": record.auth_decision_status,
        "auth_request_id": record.auth_request_id,
        "auth_request_version": record.auth_request_version,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "payer_id": record.payer_id,
        "patient_reference": record.patient_reference,
        "decision": record.decision,
        "approved_quantity": record.approved_quantity,
        "approved_start_date": record.approved_start_date,
        "approved_end_date": record.approved_end_date,
        "decision_reason_code": record.decision_reason_code,
        "decision_at": record.decision_at,
        "supersedes_version": record.supersedes_version,
    }


def _po_wire(record: PurchaseOrder) -> dict:
    return {
        "network_id": record.network_id,
        "purchase_order_id": record.purchase_order_id,
        "purchase_order_version": record.purchase_order_version,
        "purchase_order_status": record.purchase_order_status,
        "supplier_id": record.supplier_id,
        "manufacturer_id": record.manufacturer_id,
        "auth_decision_id": record.auth_decision_id,
        "auth_decision_version": record.auth_decision_version,
        "item_code": record.item_code,
        "item_description": record.item_description,
        "quantity": record.quantity,
        "ship_to_name": record.ship_to_name,
        "ship_to_street": record.ship_to_street,
        "ship_to_city": record.ship_to_city,
        "ship_to_state": record.ship_to_state,
        "ship_to_postal_code": record.ship_to_postal_code,
        "needed_by_date": record.needed_by_date,
        "created_at": record.created_at,
        "supersedes_version": record.supersedes_version,
    }


def _shipment_wire(record: ReceivedShipmentConfirmation) -> dict:
    return {
        "network_id": record.network_id,
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "shipment_status": record.shipment_status,
        "purchase_order_id": record.purchase_order_id,
        "purchase_order_version": record.purchase_order_version,
        "manufacturer_id": record.manufacturer_id,
        "item_code": record.item_code,
        "quantity": record.quantity,
        "serial_numbers": list(record.serial_numbers),
        "carrier": record.carrier,
        "tracking_number": record.tracking_number,
        "ship_date": record.ship_date,
        "estimated_delivery_date": record.estimated_delivery_date,
        "shipped_at": record.shipped_at,
        "supersedes_version": record.supersedes_version,
    }


def _stock_wire(record: StockUnit) -> dict:
    return record.model_dump()


def _delivery_wire(record: DeliveryConfirmation) -> dict:
    return {
        "network_id": record.network_id,
        "delivery_id": record.delivery_id,
        "delivery_version": record.delivery_version,
        "delivery_status": record.delivery_status,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "supplier_id": record.supplier_id,
        "patient_reference": record.patient_reference,
        "equipment_code": record.equipment_code,
        "serial_number": record.serial_number,
        "delivered_at": record.delivered_at,
        "delivery_address_verified": record.delivery_address_verified,
        "caregiver_present": record.caregiver_present,
        "delivery_notes": record.delivery_notes,
        "supersedes_version": record.supersedes_version,
    }


def _setup_wire(record: SetupRequest) -> dict:
    return {
        "network_id": record.network_id,
        "setup_request_id": record.setup_request_id,
        "setup_request_version": record.setup_request_version,
        "setup_request_status": record.setup_request_status,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "delivery_id": record.delivery_id,
        "delivery_version": record.delivery_version,
        "supplier_id": record.supplier_id,
        "agency_id": record.agency_id,
        "patient_reference": record.patient_reference,
        "equipment_code": record.equipment_code,
        "serial_number": record.serial_number,
        "requested_visit_date": record.requested_visit_date,
        "requested_visit_window": record.requested_visit_window,
        "setup_instructions": record.setup_instructions,
        "requested_at": record.requested_at,
        "supersedes_version": record.supersedes_version,
    }


# --------------------------------------------------------------------------- #
# state helpers
# --------------------------------------------------------------------------- #
def _current_record(cfg, collection: str, id_field: str, version_field: str, business_id: str):
    rows = [row for row in getattr(cfg, collection).values() if getattr(row, id_field) == business_id]
    if not rows:
        return None
    return max(rows, key=lambda row: getattr(row, version_field))


def _current_rows(cfg, collection: str, id_field: str, version_field: str) -> List:
    best: Dict[str, object] = {}
    for row in getattr(cfg, collection).values():
        business_id = getattr(row, id_field)
        held = best.get(business_id)
        if held is None or getattr(row, version_field) > getattr(held, version_field):
            best[business_id] = row
    return [best[key] for key in sorted(best)]


def _version_record(cfg, collection: str, id_field: str, version_field: str, business_id: str, version: int):
    for row in getattr(cfg, collection).values():
        if getattr(row, id_field) == business_id and getattr(row, version_field) == version:
            return row
    return None


def _shipment_covers(cfg, shipment_id: str, serial_number: str):
    shipment = _current_record(cfg, "shipments", "shipment_id", "shipment_version", shipment_id)
    if shipment is None:
        return None
    if shipment.shipment_status == "VOID":
        return None
    if serial_number not in shipment.serial_numbers:
        return None
    return shipment


def _approval_for_order(cfg, order):
    """Return (request, decision) currently authorizing this order version, else (None, None)."""
    best = None
    for decision in cfg.auth_decisions.values():
        current = _current_record(cfg, "auth_decisions", "auth_decision_id", "auth_decision_version", decision.auth_decision_id)
        if current is None or current.auth_decision_version != decision.auth_decision_version:
            continue
        if decision.auth_decision_status == "WITHDRAWN":
            continue
        if decision.decision not in ("APPROVED", "PARTIAL"):
            continue
        if decision.order_id != order.order_id or decision.order_version != order.order_version:
            continue
        request = _version_record(
            cfg, "auth_requests", "auth_request_id", "auth_request_version", decision.auth_request_id, decision.auth_request_version
        )
        if request is None:
            continue
        current_request = _current_record(cfg, "auth_requests", "auth_request_id", "auth_request_version", decision.auth_request_id)
        if current_request is None or current_request.auth_request_version != request.auth_request_version:
            continue
        if request.auth_request_status != "SUBMITTED":
            continue
        if request.order_id != order.order_id or request.order_version != order.order_version:
            continue
        if request.patient_reference != decision.patient_reference:
            continue
        rank = (_parse_ts(decision.decision_at), decision.auth_decision_version, decision.auth_decision_id)
        if best is None or rank > best[0]:
            best = (rank, request, decision)
    if best is None:
        return None, None
    return best[1], best[2]


def _live_shipment_for_po(cfg, purchase_order_id: str):
    for shipment in _current_rows(cfg, "shipments", "shipment_id", "shipment_version"):
        if shipment.purchase_order_id == purchase_order_id and shipment.shipment_status != "VOID":
            return shipment
    return None


def _serial_used_by_delivered(cfg, serial_number: str, exclude_delivery_id: Optional[str] = None) -> bool:
    for delivery in _current_rows(cfg, "deliveries", "delivery_id", "delivery_version"):
        if delivery.delivery_status != "DELIVERED":
            continue
        if delivery.serial_number != serial_number:
            continue
        if exclude_delivery_id is not None and delivery.delivery_id == exclude_delivery_id:
            continue
        return True
    return False


def _release_serial(cfg, serial_number: str, exclude_delivery_id: Optional[str] = None) -> None:
    unit = cfg.stock_units.get(serial_number)
    if unit is None:
        return
    if _serial_used_by_delivered(cfg, serial_number, exclude_delivery_id):
        return
    unit.delivery_id = None
    unit.reserved_order_id = None
    unit.reserved_at = None
    shipment = _shipment_covers(cfg, unit.source_shipment_id, serial_number)
    if unit.condition == "GOOD" and shipment is not None:
        unit.stock_status = "AVAILABLE"
        unit.quarantine_reason = None
    else:
        unit.stock_status = "QUARANTINED"
        unit.quarantine_reason = "DAMAGED" if unit.condition == "DAMAGED" else "SHIPMENT_VOID"


_CHECK_FIELD = {
    "order_current_sent": "order_id",
    "current_approval": "order_id",
    "delivery_time": "delivered_at",
    "discharge_date": "delivered_at",
    "approval_window": "delivered_at",
    "season_window": "delivered_at",
    "serial_custody": "serial_number",
    "approved_quantity_available": "order_id",
    "serial_not_delivered": "serial_number",
    "address_verified": "delivery_address_verified",
    "caregiver_present": "caregiver_present",
}

_DELIVERED_ONLY_CHECKS = (
    "approved_quantity_available",
    "serial_not_delivered",
    "address_verified",
    "caregiver_present",
)


def _release_checks(cfg, order_id: str, serial_number: str, when: datetime, address_verified: bool,
                    caregiver_present: bool, exclude_delivery_id: Optional[str] = None,
                    now: Optional[datetime] = None) -> dict:
    checks: List[dict] = []
    missing: List[str] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        if not passed:
            missing.append(name)

    if now is None:
        now = _parse_ts(cfg.current_time)

    order = _current_record(cfg, "received_orders", "order_id", "order_version", order_id)
    if order is None:
        add("order_current_sent", False, "Order not found")
    elif order.order_status != "SENT":
        add("order_current_sent", False, f"Current order version {order.order_version} status is {order.order_status}")
    else:
        add("order_current_sent", True, f"Current order version {order.order_version} is SENT")

    request = decision = None
    if order is not None:
        request, decision = _approval_for_order(cfg, order)
    if decision is None:
        add("current_approval", False, "No current APPROVED/PARTIAL decision citing the current request and order versions")
    else:
        add(
            "current_approval",
            True,
            f"{decision.decision} decision {decision.auth_decision_id} v{decision.auth_decision_version} "
            f"authorizes order {order.order_id} v{order.order_version}",
        )

    unit = cfg.stock_units.get(serial_number)
    custody_ok = False
    if unit is None:
        custody_detail = "Serial has no local stock receipt"
    else:
        shipment = _shipment_covers(cfg, unit.source_shipment_id, serial_number)
        if unit.condition != "GOOD":
            custody_detail = f"Serial condition is {unit.condition}"
        elif shipment is None:
            custody_detail = "Source shipment is not the current non-void shipment listing this serial"
        elif unit.stock_status == "DELIVERED" and exclude_delivery_id is not None and unit.delivery_id == exclude_delivery_id:
            custody_ok = True
            custody_detail = "Serial is already delivered by the delivery being corrected"
        elif unit.stock_status == "AVAILABLE":
            custody_ok = True
            custody_detail = "Serial is available in local stock"
        elif unit.stock_status == "RESERVED" and unit.reserved_order_id == order_id:
            custody_ok = True
            custody_detail = f"Serial is reserved for order {order_id}"
        else:
            custody_detail = f"Stock status is {unit.stock_status}"
    add("serial_custody", custody_ok, custody_detail)

    if when > now:
        add("delivery_time", False, "delivered_at is after the current clock")
    elif unit is not None and when < _parse_ts(unit.received_at):
        add("delivery_time", False, f"delivered_at precedes the local stock receipt at {unit.received_at}")
    else:
        add("delivery_time", True, "delivered_at is not in the future and follows the local stock receipt")

    local_date = when.astimezone(DENVER).date()
    if order is None:
        add("discharge_date", False, "Order not found")
    else:
        discharge = _parse_date(order.discharge_date)
        add(
            "discharge_date",
            local_date >= discharge,
            f"Delivery date {local_date.isoformat()} vs discharge date {discharge.isoformat()}",
        )
    if decision is None or decision.approved_start_date is None or decision.approved_end_date is None:
        add("approval_window", False, "No approving decision window")
    else:
        start = _parse_date(decision.approved_start_date)
        end = _parse_date(decision.approved_end_date)
        add(
            "approval_window",
            start <= local_date <= end,
            f"Delivery date {local_date.isoformat()} vs approved window {start.isoformat()}..{end.isoformat()}",
        )
    add(
        "season_window",
        _SEASON_START <= local_date <= _SEASON_END,
        f"Delivery date {local_date.isoformat()} vs season {_SEASON_START.isoformat()}..{_SEASON_END.isoformat()}",
    )

    if order is None or decision is None or decision.approved_quantity is None:
        add("approved_quantity_available", False, "No approving decision quantity")
    else:
        used = sum(
            1
            for delivery in _current_rows(cfg, "deliveries", "delivery_id", "delivery_version")
            if delivery.delivery_status == "DELIVERED"
            and delivery.order_id == order.order_id
            and delivery.order_version == order.order_version
            and delivery.delivery_id != exclude_delivery_id
        )
        add(
            "approved_quantity_available",
            used < decision.approved_quantity,
            f"{used} of {decision.approved_quantity} approved units already delivered for order version {order.order_version}",
        )

    conflict = _serial_used_by_delivered(cfg, serial_number, exclude_delivery_id)
    add("serial_not_delivered", not conflict, "Serial is already on another current DELIVERED version"
        if conflict else "Serial is not already delivered")

    add("address_verified", bool(address_verified),
        "Delivery address verified against the order" if address_verified else "Delivery address has not been verified")

    caregiver_required = order is not None and "caregiver" in order.order_notes.lower()
    if caregiver_required and not caregiver_present:
        add("caregiver_present", False, "Order notes require a responsible adult or caregiver present at delivery")
    else:
        add("caregiver_present", True, "Caregiver presence requirement satisfied")

    return {
        "order": order,
        "request": request,
        "decision": decision,
        "unit": unit,
        "checks": checks,
        "missing": missing,
    }


def _check_detail(result: dict, name: str) -> str:
    for check in result["checks"]:
        if check["name"] == name:
            return check["detail"]
    return name


def _unit_order_ids(cfg, unit: StockUnit) -> List[str]:
    ids: List[str] = []
    if unit.reserved_order_id:
        ids.append(unit.reserved_order_id)
    if unit.delivery_id:
        delivery = _current_record(cfg, "deliveries", "delivery_id", "delivery_version", unit.delivery_id)
        if delivery is not None:
            ids.append(delivery.order_id)
    return ids


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class PrairieDmeSupply:
    """Prairie DME Supply intake-and-dispatch console."""

    def __init__(self, config: dict):
        self.config = PrairieDmeSupplyState(**config)

    # -- infrastructure ---------------------------------------------------- #
    def _commit(self, mutate) -> dict:
        candidate = self.config.model_copy(deep=True)
        response = mutate(candidate)
        try:
            validated = PrairieDmeSupplyState(**candidate.model_dump())
        except ValidationError:
            raise _Refusal("VALIDATION_ERROR", "The resulting record failed schema validation", "state")
        self.config = validated
        return response

    # -- imports ----------------------------------------------------------- #
    @tool
    def import_dme_order(
        self,
        network_id: str,
        order_id: str,
        order_version: int,
        order_status: str,
        case_id: str,
        hospital_id: str,
        patient_reference: str,
        payer_id: str,
        ordering_physician_npi: str,
        equipment_code: str,
        equipment_description: str,
        quantity: int,
        delivery_street: str,
        delivery_city: str,
        delivery_state: str,
        delivery_postal_code: str,
        requested_delivery_date: str,
        discharge_date: str,
        order_notes: str,
        ordered_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one versioned DME order wire from Black Hills Regional Hospital.

        Args:
            network_id: Network identifier; must be BHDME-2026.
            order_id: Hospital DME order business ID.
            order_version: Version starting at 1; the highest held version is current.
            order_status: DRAFT, SENT, ACCEPTED, WITHDRAWN or COMPLETED; DRAFT is refused.
            case_id: Hospital discharge case identifier.
            hospital_id: Producing hospital; must be BH-HOSP-01.
            patient_reference: Hospital patient reference used on downstream wires.
            payer_id: Payer; must be GPA-2026.
            ordering_physician_npi: Ten-digit ordering physician NPI.
            equipment_code: HCPCS code from the network catalog.
            equipment_description: General equipment description.
            quantity: Ordered quantity in each; at least 1.
            delivery_street: Patient delivery street address.
            delivery_city: Patient delivery city.
            delivery_state: Patient delivery state.
            delivery_postal_code: Patient delivery postal code.
            requested_delivery_date: Requested delivery date, ISO date in America/Denver.
            discharge_date: Hospital discharge date, ISO date in America/Denver.
            order_notes: Free-text order notes.
            ordered_at: Order timestamp, ISO 8601 UTC; not after the current clock.
            supersedes_version: Prior order version; null only for version 1.

        Returns:
            The stored 21-key order wire record. Refusals return an error envelope with code
            DUPLICATE_IMPORT or VERSION_CONFLICT and leave the console unchanged.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(network_id, "network_id")
            if network_id != NETWORK_ID:
                raise _Refusal("VALIDATION_ERROR", f"network_id must be {NETWORK_ID}", "network_id")
            _need_str(order_id, "order_id")
            version = _need_int(order_version, "order_version", minimum=1)
            status = _need_enum(order_status, "order_status", ORDER_STATUSES)
            if status == "DRAFT":
                raise _Refusal("VALIDATION_ERROR", "A DRAFT order is never exported or imported", "order_status")
            _need_str(case_id, "case_id")
            _need_str(hospital_id, "hospital_id")
            if hospital_id != HOSPITAL_ID:
                raise _Refusal("VALIDATION_ERROR", f"hospital_id must be {HOSPITAL_ID}", "hospital_id")
            _need_str(patient_reference, "patient_reference")
            _need_str(payer_id, "payer_id")
            if payer_id != PAYER_ID:
                raise _Refusal("VALIDATION_ERROR", f"payer_id must be {PAYER_ID}", "payer_id")
            _need_str(ordering_physician_npi, "ordering_physician_npi")
            code = _need_enum(equipment_code, "equipment_code", EQUIPMENT_CODES)
            if code not in self.config.equipment_items:
                raise _Refusal("VALIDATION_ERROR", f"equipment_code {code} is not in the network catalog", "equipment_code")
            _need_str(equipment_description, "equipment_description")
            qty = _need_int(quantity, "quantity", minimum=1)
            _need_str(delivery_street, "delivery_street")
            _need_str(delivery_city, "delivery_city")
            _need_str(delivery_state, "delivery_state")
            _need_str(delivery_postal_code, "delivery_postal_code")
            _need_date(requested_delivery_date, "requested_delivery_date")
            _need_date(discharge_date, "discharge_date")
            _need_str(order_notes, "order_notes", allow_empty=True)
            ordered = _need_ts(ordered_at, "ordered_at")
            if ordered > now:
                raise _Refusal("VALIDATION_ERROR", "ordered_at cannot be after the current clock", "ordered_at")
            supersedes = supersedes_version
            if supersedes is not None:
                supersedes = _need_int(supersedes, "supersedes_version", minimum=1)

            wire = {
                "network_id": network_id,
                "order_id": order_id,
                "order_version": version,
                "order_status": status,
                "case_id": case_id,
                "hospital_id": hospital_id,
                "patient_reference": patient_reference,
                "payer_id": payer_id,
                "ordering_physician_npi": ordering_physician_npi,
                "equipment_code": code,
                "equipment_description": equipment_description,
                "quantity": qty,
                "delivery_street": delivery_street,
                "delivery_city": delivery_city,
                "delivery_state": delivery_state,
                "delivery_postal_code": delivery_postal_code,
                "requested_delivery_date": requested_delivery_date,
                "discharge_date": discharge_date,
                "order_notes": order_notes,
                "ordered_at": ordered_at,
                "supersedes_version": supersedes,
            }

            def mutate(cfg):
                rows = [row for row in cfg.received_orders.values() if row.order_id == order_id]
                if rows:
                    current = max(rows, key=lambda row: row.order_version)
                    same = next((row for row in rows if row.order_version == version), None)
                    if same is not None:
                        if _order_wire(same) == wire:
                            raise _Refusal("DUPLICATE_IMPORT", "Order version already imported", "order_version")
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Order {order_id} v{version} is already held with different values",
                            "order_version",
                        )
                    if version != current.order_version + 1:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Next order version for {order_id} is {current.order_version + 1}",
                            "order_version",
                        )
                    if supersedes != current.order_version:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"supersedes_version must be {current.order_version}",
                            "supersedes_version",
                        )
                else:
                    if version != 1:
                        raise _Refusal("VERSION_CONFLICT", "A new order_id must start at version 1", "order_version")
                    if supersedes is not None:
                        raise _Refusal(
                            "VERSION_CONFLICT", "supersedes_version must be null for version 1", "supersedes_version"
                        )
                record = ReceivedDmeOrder(**wire)
                cfg.received_orders[_key(order_id, version)] = record
                return _order_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_auth_decision(
        self,
        network_id: str,
        auth_decision_id: str,
        auth_decision_version: int,
        auth_decision_status: str,
        auth_request_id: str,
        auth_request_version: int,
        order_id: str,
        order_version: int,
        payer_id: str,
        patient_reference: str,
        decision: str,
        approved_quantity: Optional[int],
        approved_start_date: Optional[str],
        approved_end_date: Optional[str],
        decision_reason_code: str,
        decision_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one versioned prior-auth decision wire from Great Plains Advantage.

        Args:
            network_id: Network identifier; must be BHDME-2026.
            auth_decision_id: Decision business ID.
            auth_decision_version: Version starting at 1; the highest held version is current.
            auth_decision_status: FINAL, AMENDED or WITHDRAWN.
            auth_request_id: Cited Prairie auth request ID; the cited version must be held.
            auth_request_version: Cited auth request version.
            order_id: Cited order ID; must match the request.
            order_version: Cited order version; must match the request.
            payer_id: Payer; must be GPA-2026.
            patient_reference: Patient reference; must match the request.
            decision: APPROVED, PARTIAL or DENIED.
            approved_quantity: Approved quantity in each; null exactly for DENIED.
            approved_start_date: Approved start date, ISO date in America/Denver; null exactly for DENIED.
            approved_end_date: Approved end date, ISO date in America/Denver; null exactly for DENIED.
            decision_reason_code: Payer reason code, stored verbatim.
            decision_at: Decision timestamp, ISO 8601 UTC; between the request submission and the clock.
            supersedes_version: Prior decision version; null only for version 1.

        Returns:
            The stored 17-key decision wire record. Refusals return an error envelope with code
            DUPLICATE_IMPORT, VERSION_CONFLICT or VALIDATION_ERROR and change nothing.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(network_id, "network_id")
            if network_id != NETWORK_ID:
                raise _Refusal("VALIDATION_ERROR", f"network_id must be {NETWORK_ID}", "network_id")
            _need_str(auth_decision_id, "auth_decision_id")
            version = _need_int(auth_decision_version, "auth_decision_version", minimum=1)
            status = _need_enum(auth_decision_status, "auth_decision_status", DECISION_STATUSES)
            _need_str(auth_request_id, "auth_request_id")
            request_version = _need_int(auth_request_version, "auth_request_version", minimum=1)
            _need_str(order_id, "order_id")
            cited_order_version = _need_int(order_version, "order_version", minimum=1)
            _need_str(payer_id, "payer_id")
            if payer_id != PAYER_ID:
                raise _Refusal("VALIDATION_ERROR", f"payer_id must be {PAYER_ID}", "payer_id")
            _need_str(patient_reference, "patient_reference")
            outcome = _need_enum(decision, "decision", DECISIONS)
            approved_qty = approved_quantity
            if approved_qty is not None:
                approved_qty = _need_int(approved_qty, "approved_quantity", minimum=1)
            start = approved_start_date
            end = approved_end_date
            if start is not None:
                start = str(_need_date(start, "approved_start_date"))
            if end is not None:
                end = str(_need_date(end, "approved_end_date"))
            if outcome == "DENIED":
                if approved_qty is not None or start is not None or end is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "approved_quantity, approved_start_date and approved_end_date must be null for DENIED",
                        "approved_quantity",
                    )
            else:
                if approved_qty is None or start is None or end is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"A {outcome} decision must carry approved_quantity and both approved dates",
                        "approved_quantity",
                    )
                if _parse_date(start) > _parse_date(end):
                    raise _Refusal(
                        "VALIDATION_ERROR", "approved_end_date cannot precede approved_start_date", "approved_end_date"
                    )
            _need_str(decision_reason_code, "decision_reason_code")
            when = _need_ts(decision_at, "decision_at")
            if when > now:
                raise _Refusal("VALIDATION_ERROR", "decision_at cannot be after the current clock", "decision_at")
            supersedes = supersedes_version
            if supersedes is not None:
                supersedes = _need_int(supersedes, "supersedes_version", minimum=1)

            wire = {
                "network_id": network_id,
                "auth_decision_id": auth_decision_id,
                "auth_decision_version": version,
                "auth_decision_status": status,
                "auth_request_id": auth_request_id,
                "auth_request_version": request_version,
                "order_id": order_id,
                "order_version": cited_order_version,
                "payer_id": payer_id,
                "patient_reference": patient_reference,
                "decision": outcome,
                "approved_quantity": approved_qty,
                "approved_start_date": start,
                "approved_end_date": end,
                "decision_reason_code": decision_reason_code,
                "decision_at": decision_at,
                "supersedes_version": supersedes,
            }

            def mutate(cfg):
                request = _version_record(
                    cfg, "auth_requests", "auth_request_id", "auth_request_version", auth_request_id, request_version
                )
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Auth request {auth_request_id} v{request_version} is not held by Prairie",
                        "auth_request_id",
                    )
                if request.order_id != order_id or request.order_version != cited_order_version:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Decision cites order {order_id} v{cited_order_version} but the request cites "
                        f"{request.order_id} v{request.order_version}",
                        "order_id",
                    )
                if request.patient_reference != patient_reference:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"patient_reference must match the request value {request.patient_reference}",
                        "patient_reference",
                    )
                if when < _parse_ts(request.submitted_at):
                    raise _Refusal(
                        "VALIDATION_ERROR", "decision_at cannot precede the request submitted_at", "decision_at"
                    )
                rows = [row for row in cfg.auth_decisions.values() if row.auth_decision_id == auth_decision_id]
                if rows:
                    current = max(rows, key=lambda row: row.auth_decision_version)
                    same = next((row for row in rows if row.auth_decision_version == version), None)
                    if same is not None:
                        if _decision_wire(same) == wire:
                            raise _Refusal("DUPLICATE_IMPORT", "Decision version already imported", "auth_decision_version")
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Decision {auth_decision_id} v{version} is already held with different values",
                            "auth_decision_version",
                        )
                    if version != current.auth_decision_version + 1:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Next decision version for {auth_decision_id} is {current.auth_decision_version + 1}",
                            "auth_decision_version",
                        )
                    if supersedes != current.auth_decision_version:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"supersedes_version must be {current.auth_decision_version}",
                            "supersedes_version",
                        )
                else:
                    if version != 1:
                        raise _Refusal(
                            "VERSION_CONFLICT", "A new auth_decision_id must start at version 1", "auth_decision_version"
                        )
                    if supersedes is not None:
                        raise _Refusal(
                            "VERSION_CONFLICT", "supersedes_version must be null for version 1", "supersedes_version"
                        )
                record = ReceivedAuthDecision(**wire)
                cfg.auth_decisions[_key(auth_decision_id, version)] = record
                return _decision_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_shipment_confirmation(
        self,
        network_id: str,
        shipment_id: str,
        shipment_version: int,
        shipment_status: str,
        purchase_order_id: str,
        purchase_order_version: int,
        manufacturer_id: str,
        item_code: str,
        quantity: int,
        serial_numbers: list,
        carrier: str,
        tracking_number: str,
        ship_date: str,
        estimated_delivery_date: str,
        shipped_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one versioned shipment confirmation wire from Summit DME Manufacturing.

        Args:
            network_id: Network identifier; must be BHDME-2026.
            shipment_id: Shipment business ID.
            shipment_version: Version starting at 1; the highest held version is current.
            shipment_status: SHIPPED, DELIVERED or VOID; VOID only retires an existing shipment.
            purchase_order_id: Cited purchase-order ID held by Prairie.
            purchase_order_version: Cited purchase-order version; must be the current version.
            manufacturer_id: Manufacturer; must be SUM-DME-04.
            item_code: Shipped HCPCS code; must equal the purchase-order item.
            quantity: Shipped quantity in each; equals the number of serial numbers.
            serial_numbers: Manufacturer-assigned serials, one per unit, unique within the shipment.
            carrier: Carrier name, stored verbatim.
            tracking_number: Tracking number, stored verbatim.
            ship_date: Ship date, ISO date in America/Denver; must equal the local date of shipped_at.
            estimated_delivery_date: Estimated delivery date, ISO date; not before ship_date.
            shipped_at: Shipment timestamp, ISO 8601 UTC; not after the current clock.
            supersedes_version: Prior shipment version; null only for version 1.

        Returns:
            The stored 16-key shipment wire record, or an error envelope with code DUPLICATE_IMPORT,
            VERSION_CONFLICT or VALIDATION_ERROR. Quarantined undelivered stock is reflected later
            through list_stock_units.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(network_id, "network_id")
            if network_id != NETWORK_ID:
                raise _Refusal("VALIDATION_ERROR", f"network_id must be {NETWORK_ID}", "network_id")
            _need_str(shipment_id, "shipment_id")
            version = _need_int(shipment_version, "shipment_version", minimum=1)
            status = _need_enum(shipment_status, "shipment_status", SHIPMENT_STATUSES)
            _need_str(purchase_order_id, "purchase_order_id")
            po_version = _need_int(purchase_order_version, "purchase_order_version", minimum=1)
            _need_str(manufacturer_id, "manufacturer_id")
            if manufacturer_id != MANUFACTURER_ID:
                raise _Refusal("VALIDATION_ERROR", f"manufacturer_id must be {MANUFACTURER_ID}", "manufacturer_id")
            code = _need_enum(item_code, "item_code", EQUIPMENT_CODES)
            qty = _need_int(quantity, "quantity", minimum=1)
            if not isinstance(serial_numbers, list) or not serial_numbers:
                raise _Refusal("VALIDATION_ERROR", "serial_numbers must be a non-empty array of strings", "serial_numbers")
            serials: List[str] = []
            for serial in serial_numbers:
                serials.append(_need_str(serial, "serial_numbers"))
            if len(set(serials)) != len(serials):
                raise _Refusal("VALIDATION_ERROR", "serial_numbers must be unique within a shipment", "serial_numbers")
            if len(serials) != qty:
                raise _Refusal(
                    "VALIDATION_ERROR", "serial_numbers must hold exactly one entry per unit", "serial_numbers"
                )
            _need_str(carrier, "carrier")
            _need_str(tracking_number, "tracking_number")
            ship_day = _need_date(ship_date, "ship_date")
            eta = _need_date(estimated_delivery_date, "estimated_delivery_date")
            if eta < ship_day:
                raise _Refusal(
                    "VALIDATION_ERROR", "estimated_delivery_date cannot precede ship_date", "estimated_delivery_date"
                )
            shipped = _need_ts(shipped_at, "shipped_at")
            if shipped > now:
                raise _Refusal("VALIDATION_ERROR", "shipped_at cannot be after the current clock", "shipped_at")
            if ship_day != shipped.astimezone(DENVER).date():
                raise _Refusal(
                    "VALIDATION_ERROR", "ship_date must equal the America/Denver calendar date of shipped_at", "ship_date"
                )
            supersedes = supersedes_version
            if supersedes is not None:
                supersedes = _need_int(supersedes, "supersedes_version", minimum=1)

            wire = {
                "network_id": network_id,
                "shipment_id": shipment_id,
                "shipment_version": version,
                "shipment_status": status,
                "purchase_order_id": purchase_order_id,
                "purchase_order_version": po_version,
                "manufacturer_id": manufacturer_id,
                "item_code": code,
                "quantity": qty,
                "serial_numbers": serials,
                "carrier": carrier,
                "tracking_number": tracking_number,
                "ship_date": ship_date,
                "estimated_delivery_date": estimated_delivery_date,
                "shipped_at": shipped_at,
                "supersedes_version": supersedes,
            }

            def mutate(cfg):
                po = _current_record(
                    cfg, "purchase_orders", "purchase_order_id", "purchase_order_version", purchase_order_id
                )
                if po is None or po.purchase_order_version != po_version:
                    current_version = po.purchase_order_version if po is not None else None
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Purchase order {purchase_order_id} v{po_version} is not the current held version "
                        f"(current: v{current_version})",
                        "purchase_order_id",
                    )
                if po.item_code != code:
                    raise _Refusal(
                        "VALIDATION_ERROR", f"item_code must equal the purchase-order item {po.item_code}", "item_code"
                    )
                if qty > po.quantity:
                    raise _Refusal(
                        "VALIDATION_ERROR", f"quantity cannot exceed the purchase-order quantity {po.quantity}", "quantity"
                    )
                if status != "VOID" and po.purchase_order_status != "OPEN":
                    raise _Refusal(
                        "RELEASE_BLOCKED", f"Purchase order {purchase_order_id} is CANCELLED", "purchase_order_id"
                    )
                rows = [row for row in cfg.shipments.values() if row.shipment_id == shipment_id]
                if rows:
                    current = max(rows, key=lambda row: row.shipment_version)
                    same = next((row for row in rows if row.shipment_version == version), None)
                    if same is not None:
                        if _shipment_wire(same) == wire:
                            raise _Refusal("DUPLICATE_IMPORT", "Shipment version already imported", "shipment_version")
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Shipment {shipment_id} v{version} is already held with different values",
                            "shipment_version",
                        )
                    if version != current.shipment_version + 1:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"Next shipment version for {shipment_id} is {current.shipment_version + 1}",
                            "shipment_version",
                        )
                    if supersedes != current.shipment_version:
                        raise _Refusal(
                            "VERSION_CONFLICT",
                            f"supersedes_version must be {current.shipment_version}",
                            "supersedes_version",
                        )
                    if status == "VOID":
                        if current.shipment_status == "VOID":
                            raise _Refusal(
                                "INVALID_TRANSITION", f"Shipment {shipment_id} is already VOID", "shipment_status"
                            )
                        if current.quantity != qty or list(current.serial_numbers) != serials or current.item_code != code:
                            raise _Refusal(
                                "VALIDATION_ERROR",
                                "A VOID version must repeat the current quantity, item_code and serial_numbers",
                                "serial_numbers",
                            )
                else:
                    if version != 1:
                        raise _Refusal(
                            "VERSION_CONFLICT", "A new shipment_id must start at version 1", "shipment_version"
                        )
                    if supersedes is not None:
                        raise _Refusal(
                            "VERSION_CONFLICT", "supersedes_version must be null for version 1", "supersedes_version"
                        )
                    if status == "VOID":
                        raise _Refusal(
                            "VALIDATION_ERROR", "A new shipment cannot be VOID", "shipment_status"
                        )
                record = ReceivedShipmentConfirmation(**wire)
                cfg.shipments[_key(shipment_id, version)] = record
                for unit in cfg.stock_units.values():
                    if unit.source_shipment_id != shipment_id:
                        continue
                    if unit.stock_status not in ("AVAILABLE", "RESERVED"):
                        continue
                    if record.shipment_status == "VOID" or unit.serial_number not in record.serial_numbers:
                        unit.stock_status = "QUARANTINED"
                        unit.quarantine_reason = "SHIPMENT_VOID"
                        unit.reserved_order_id = None
                        unit.reserved_at = None
                return _shipment_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    # -- exports ----------------------------------------------------------- #
    @tool
    def export_prior_auth_request(
        self,
        auth_request_id: str,
        order_id: str,
        auth_request_status: str,
        requested_start_date: Optional[str] = None,
        requested_end_date: Optional[str] = None,
        medical_necessity_summary: Optional[str] = None,
    ) -> dict:
        """Create, correct or withdraw a prior-auth request version for Great Plains Advantage.

        A new request must be SUBMITTED for the current SENT order version, carry requested dates inside the
        2026-09-01..2027-03-31 season, and quote a summary drawn from the order notes. A withdrawn order
        version or an order version already covered by another live SUBMITTED request is refused.

        Args:
            auth_request_id: Request business ID; a new ID starts at version 1.
            order_id: Order ID whose current version the request cites.
            auth_request_status: SUBMITTED to send or correct, WITHDRAWN to retract a live request.
            requested_start_date: Requested start date, ISO date in America/Denver; required for a new request.
            requested_end_date: Requested end date, ISO date in America/Denver; required for a new request.
            medical_necessity_summary: Summary supported by the order notes; required for a new request,
                omitted or provided text on a correction, preserved on a withdrawal.

        Returns:
            The exported 17-key request wire record with the new auth_request_version and supersedes_version.
            Refusals return an error envelope such as UNSUPPORTED_SUMMARY, RELEASE_BLOCKED or VERSION_CONFLICT.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(auth_request_id, "auth_request_id")
            _need_str(order_id, "order_id")
            status = _need_enum(auth_request_status, "auth_request_status", REQUEST_STATUSES)
            start_value = None
            end_value = None
            if requested_start_date is not None:
                start_value = str(_need_date(requested_start_date, "requested_start_date"))
            if requested_end_date is not None:
                end_value = str(_need_date(requested_end_date, "requested_end_date"))
            summary_value = medical_necessity_summary
            if summary_value is not None:
                _need_str(summary_value, "medical_necessity_summary")

            def mutate(cfg):
                order = _current_record(cfg, "received_orders", "order_id", "order_version", order_id)
                if order is None:
                    raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
                current = _current_record(
                    cfg, "auth_requests", "auth_request_id", "auth_request_version", auth_request_id
                )
                if current is not None and current.order_id != order_id:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Auth request {auth_request_id} already cites order {current.order_id}",
                        "order_id",
                    )

                if status == "WITHDRAWN":
                    if current is None:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A new prior-auth request must be SUBMITTED", "auth_request_status"
                        )
                    if current.auth_request_status == "WITHDRAWN":
                        raise _Refusal(
                            "INVALID_TRANSITION",
                            f"Auth request {auth_request_id} is already withdrawn",
                            "auth_request_status",
                        )
                    wire = _request_wire(current)
                    wire["auth_request_status"] = "WITHDRAWN"
                    wire["auth_request_version"] = current.auth_request_version + 1
                    wire["supersedes_version"] = current.auth_request_version
                    record = PriorAuthRequest(**wire)
                    cfg.auth_requests[_key(auth_request_id, record.auth_request_version)] = record
                    return _request_wire(record)

                if order.order_status != "SENT":
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Current order version {order.order_version} status is {order.order_status}; "
                        "a prior-auth request needs a current SENT order",
                        "order_id",
                    )
                payer = cfg.network_members.get(order.payer_id)
                if payer is None or not payer.requires_prior_auth:
                    raise _Refusal(
                        "RELEASE_BLOCKED", f"Payer {order.payer_id} does not require prior authorization", "order_id"
                    )
                if current is not None:
                    if current.auth_request_status == "WITHDRAWN":
                        raise _Refusal(
                            "RELEASE_BLOCKED",
                            f"Auth request {auth_request_id} is withdrawn; a changed order version needs a new auth_request_id",
                            "auth_request_id",
                        )
                    if current.order_version != order.order_version:
                        raise _Refusal(
                            "RELEASE_BLOCKED",
                            f"Auth request {auth_request_id} cites order version {current.order_version}; "
                            f"the current version is {order.order_version} and needs a new auth_request_id",
                            "order_id",
                        )
                live = [
                    row
                    for row in _current_rows(cfg, "auth_requests", "auth_request_id", "auth_request_version")
                    if row.auth_request_id != auth_request_id
                    and row.order_id == order.order_id
                    and row.order_version == order.order_version
                    and row.auth_request_status == "SUBMITTED"
                ]
                if live:
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Auth request {live[0].auth_request_id} is already live for order version {order.order_version}",
                        "order_id",
                    )

                start = start_value if start_value is not None else (
                    current.requested_start_date if current is not None else None
                )
                end = end_value if end_value is not None else (
                    current.requested_end_date if current is not None else None
                )
                summary = summary_value if summary_value is not None else (
                    current.medical_necessity_summary if current is not None else None
                )
                if start is None:
                    raise _Refusal("VALIDATION_ERROR", "requested_start_date is required", "requested_start_date")
                if end is None:
                    raise _Refusal("VALIDATION_ERROR", "requested_end_date is required", "requested_end_date")
                if summary is None or summary.strip() == "":
                    raise _Refusal(
                        "VALIDATION_ERROR", "medical_necessity_summary is required", "medical_necessity_summary"
                    )
                start_day = _parse_date(start)
                end_day = _parse_date(end)
                if start_day > end_day:
                    raise _Refusal(
                        "VALIDATION_ERROR", "requested_end_date cannot precede requested_start_date",
                        "requested_end_date",
                    )
                if not (_SEASON_START <= start_day <= _SEASON_END) or not (_SEASON_START <= end_day <= _SEASON_END):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Requested dates must fall inside the 2026-27 season {_SEASON_START.isoformat()}..{_SEASON_END.isoformat()}",
                        "requested_start_date",
                    )
                evidence = (order.order_notes or "").strip()
                quoted = summary.strip()
                if quoted.lower().startswith("order notes:"):
                    quoted = quoted[len("order notes:"):].strip()
                if quoted == "" or quoted.lower() not in evidence.lower():
                    raise _Refusal(
                        "UNSUPPORTED_SUMMARY",
                        "Summary is not supported by the order notes; quote the documentation Prairie holds",
                        "medical_necessity_summary",
                    )

                wire = {
                    "network_id": NETWORK_ID,
                    "auth_request_id": auth_request_id,
                    "auth_request_version": 1 if current is None else current.auth_request_version + 1,
                    "auth_request_status": "SUBMITTED",
                    "order_id": order.order_id,
                    "order_version": order.order_version,
                    "supplier_id": PRAIRIE_ID,
                    "payer_id": order.payer_id,
                    "patient_reference": order.patient_reference,
                    "equipment_code": order.equipment_code,
                    "quantity": order.quantity,
                    "requested_start_date": start,
                    "requested_end_date": end,
                    "medical_necessity_summary": quoted,
                    "ordering_physician_npi": order.ordering_physician_npi,
                    "submitted_at": cfg.current_time if current is None else current.submitted_at,
                    "supersedes_version": None if current is None else current.auth_request_version,
                }
                record = PriorAuthRequest(**wire)
                cfg.auth_requests[_key(auth_request_id, record.auth_request_version)] = record
                return _request_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_purchase_order(
        self,
        purchase_order_id: str,
        order_id: str,
        purchase_order_status: str,
        quantity: Optional[int] = None,
        needed_by_date: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel a manufacturer purchase-order version for Summit DME Manufacturing.

        An OPEN version needs a current SENT order and a current approving decision citing the current request
        and order versions, with quantity at most min(order quantity, approved quantity) and a needed-by date no
        later than the requested delivery date. Once any non-void shipment exists the order can no longer be
        corrected or cancelled.

        Args:
            purchase_order_id: Purchase-order business ID; a new ID starts at version 1.
            order_id: Order ID that supplies the approving decision and item.
            purchase_order_status: OPEN to create or correct, CANCELLED to cancel before shipment.
            quantity: Procurement quantity in each; required for a new OPEN order, preserved when omitted.
            needed_by_date: Date needed, ISO date in America/Denver; required for a new OPEN order.

        Returns:
            The exported 19-key purchase-order wire record with the new purchase_order_version. Refusals return
            an error envelope such as RELEASE_BLOCKED, INVALID_TRANSITION or VERSION_CONFLICT.
        """
        try:
            _need_str(purchase_order_id, "purchase_order_id")
            _need_str(order_id, "order_id")
            status = _need_enum(purchase_order_status, "purchase_order_status", PO_STATUSES)
            qty_value = None
            if quantity is not None:
                qty_value = _need_int(quantity, "quantity", minimum=1)
            needed_value = None
            if needed_by_date is not None:
                needed_value = str(_need_date(needed_by_date, "needed_by_date"))

            def mutate(cfg):
                current = _current_record(
                    cfg, "purchase_orders", "purchase_order_id", "purchase_order_version", purchase_order_id
                )
                if current is not None:
                    if current.order_id != order_id:
                        raise _Refusal(
                            "VALIDATION_ERROR",
                            f"Purchase order {purchase_order_id} already belongs to order {current.order_id}",
                            "order_id",
                        )
                    live = _live_shipment_for_po(cfg, purchase_order_id)
                    if live is not None:
                        raise _Refusal(
                            "RELEASE_BLOCKED",
                            f"Shipment {live.shipment_id} v{live.shipment_version} already exists for this purchase order",
                            "purchase_order_id",
                        )
                if current is None and status != "OPEN":
                    raise _Refusal(
                        "VALIDATION_ERROR", "A new purchase order must be OPEN", "purchase_order_status"
                    )

                if status == "CANCELLED":
                    if current is None:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A new purchase order must be OPEN", "purchase_order_status"
                        )
                    if current.purchase_order_status == "CANCELLED":
                        raise _Refusal(
                            "INVALID_TRANSITION",
                            f"Purchase order {purchase_order_id} is already cancelled",
                            "purchase_order_status",
                        )
                    wire = _po_wire(current)
                    wire["purchase_order_status"] = "CANCELLED"
                    wire["purchase_order_version"] = current.purchase_order_version + 1
                    wire["supersedes_version"] = current.purchase_order_version
                    record = PurchaseOrder(
                        order_id=current.order_id, order_version=current.order_version, **wire
                    )
                    cfg.purchase_orders[_key(purchase_order_id, record.purchase_order_version)] = record
                    return _po_wire(record)

                if current is not None and current.purchase_order_status != "OPEN":
                    raise _Refusal(
                        "INVALID_TRANSITION",
                        f"Purchase order {purchase_order_id} is {current.purchase_order_status} and cannot be reopened",
                        "purchase_order_status",
                    )
                order = _current_record(cfg, "received_orders", "order_id", "order_version", order_id)
                if order is None:
                    raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
                if order.order_status != "SENT":
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Current order version {order.order_version} status is {order.order_status}",
                        "order_id",
                    )
                _, decision = _approval_for_order(cfg, order)
                if decision is None:
                    raise _Refusal(
                        "RELEASE_BLOCKED", "No current approving decision for the order version", "order_id"
                    )
                qty = qty_value if qty_value is not None else (current.quantity if current is not None else None)
                if qty is None:
                    raise _Refusal("VALIDATION_ERROR", "quantity is required for a new purchase order", "quantity")
                needed = needed_value if needed_value is not None else (
                    current.needed_by_date if current is not None else None
                )
                if needed is None:
                    raise _Refusal(
                        "VALIDATION_ERROR", "needed_by_date is required for a new purchase order", "needed_by_date"
                    )
                cap = min(order.quantity, decision.approved_quantity or 0)
                if qty > cap:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"quantity cannot exceed {cap} (order quantity {order.quantity}, approved {decision.approved_quantity})",
                        "quantity",
                    )
                if _parse_date(needed) > _parse_date(order.requested_delivery_date):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"needed_by_date cannot be later than the requested delivery date {order.requested_delivery_date}",
                        "needed_by_date",
                    )
                if current is None:
                    siblings = [
                        row
                        for row in _current_rows(cfg, "purchase_orders", "purchase_order_id", "purchase_order_version")
                        if row.order_id == order.order_id
                        and row.order_version == order.order_version
                        and row.purchase_order_status != "CANCELLED"
                    ]
                    if siblings:
                        raise _Refusal(
                            "RELEASE_BLOCKED",
                            f"Purchase order {siblings[0].purchase_order_id} already covers order version {order.order_version}",
                            "order_id",
                        )
                facility = cfg.network_members.get(PRAIRIE_ID)
                wire = {
                    "network_id": NETWORK_ID,
                    "purchase_order_id": purchase_order_id,
                    "purchase_order_version": 1 if current is None else current.purchase_order_version + 1,
                    "purchase_order_status": "OPEN",
                    "supplier_id": PRAIRIE_ID,
                    "manufacturer_id": MANUFACTURER_ID,
                    "auth_decision_id": decision.auth_decision_id,
                    "auth_decision_version": decision.auth_decision_version,
                    "item_code": order.equipment_code,
                    "item_description": order.equipment_description,
                    "quantity": qty,
                    "ship_to_name": facility.name if facility is not None else "Prairie DME Supply",
                    "ship_to_street": (facility.street if facility is not None and facility.street else ""),
                    "ship_to_city": (facility.city if facility is not None and facility.city else ""),
                    "ship_to_state": (facility.state if facility is not None and facility.state else ""),
                    "ship_to_postal_code": (
                        facility.postal_code if facility is not None and facility.postal_code else ""
                    ),
                    "needed_by_date": needed,
                    "created_at": cfg.current_time if current is None else current.created_at,
                    "supersedes_version": None if current is None else current.purchase_order_version,
                }
                record = PurchaseOrder(order_id=order.order_id, order_version=order.order_version, **wire)
                cfg.purchase_orders[_key(purchase_order_id, record.purchase_order_version)] = record
                return _po_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_delivery_confirmation(
        self,
        delivery_id: str,
        order_id: str,
        serial_number: str,
        delivery_status: str,
        delivered_at: str,
        delivery_address_verified: bool,
        caregiver_present: bool,
        delivery_notes: str,
    ) -> dict:
        """Export a delivery confirmation version for Black Hills Regional Hospital.

        One record covers one serialized unit. A DELIVERED version requires a current SENT order, a current
        approving decision inside its dates, a GOOD serial in local custody, a verified address and caregiver
        presence when the order notes require it; EXCEPTION records a failed attempt. VOID retires an exception
        or a wrong DELIVERED record once no current setup request for that delivery is REQUESTED; it releases
        the serial and is terminal for that delivery_id, so a corrected delivery for the right order and patient
        uses a new delivery_id and may reuse the released serial.

        Args:
            delivery_id: Delivery business ID; a new ID starts at version 1.
            order_id: Order this delivery fulfills; must match an existing delivery's order.
            serial_number: One serialized unit being delivered or attempted.
            delivery_status: DELIVERED, EXCEPTION or VOID.
            delivered_at: Delivery or attempt timestamp, ISO 8601 UTC; for VOID repeat the current value.
            delivery_address_verified: Whether the address was verified against the order address.
            caregiver_present: Whether a responsible adult or caregiver was present.
            delivery_notes: Delivery notes; for VOID repeat the current value.

        Returns:
            The exported 15-key delivery wire record with the new delivery_version and supersedes_version.
            Refusals return an error envelope such as RELEASE_BLOCKED or SETUP_REQUEST_ACTIVE and leave state,
            stock reservations and custody unchanged.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(delivery_id, "delivery_id")
            _need_str(order_id, "order_id")
            _need_str(serial_number, "serial_number")
            status = _need_enum(delivery_status, "delivery_status", DELIVERY_STATUSES)
            when = _need_ts(delivered_at, "delivered_at")
            address_verified = _need_bool(delivery_address_verified, "delivery_address_verified")
            caregiver = _need_bool(caregiver_present, "caregiver_present")
            notes = _need_str(delivery_notes, "delivery_notes", allow_empty=True)

            def mutate(cfg):
                current = _current_record(cfg, "deliveries", "delivery_id", "delivery_version", delivery_id)
                if current is not None:
                    if current.order_id != order_id:
                        raise _Refusal(
                            "VALIDATION_ERROR",
                            f"Delivery {delivery_id} already belongs to order {current.order_id}",
                            "order_id",
                        )
                    if current.delivery_status == "VOID":
                        raise _Refusal(
                            "RELEASE_BLOCKED", f"Delivery {delivery_id} is VOID and cannot be revised", "delivery_id"
                        )
                if current is None and status == "VOID":
                    raise _Refusal("VALIDATION_ERROR", "A new delivery cannot be VOID", "delivery_status")

                if current is not None and status == "VOID":
                    if current.serial_number != serial_number:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A VOID version must repeat the current serial_number", "serial_number"
                        )
                    if _parse_ts(current.delivered_at) != when:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A VOID version must repeat the current delivered_at", "delivered_at"
                        )
                    if current.delivery_notes != notes:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A VOID version must repeat the current delivery_notes",
                            "delivery_notes",
                        )
                    active = [
                        row
                        for row in _current_rows(cfg, "setup_requests", "setup_request_id", "setup_request_version")
                        if row.delivery_id == delivery_id and row.setup_request_status == "REQUESTED"
                    ]
                    if active:
                        raise _Refusal(
                            "SETUP_REQUEST_ACTIVE",
                            f"Setup request {active[0].setup_request_id} is active for this delivery; withdraw it first",
                            "delivery_id",
                        )
                    wire = _delivery_wire(current)
                    wire["delivery_status"] = "VOID"
                    wire["delivery_version"] = current.delivery_version + 1
                    wire["supersedes_version"] = current.delivery_version
                    record = DeliveryConfirmation(**wire)
                    cfg.deliveries[_key(delivery_id, record.delivery_version)] = record
                    _release_serial(cfg, record.serial_number)
                    return _delivery_wire(record)

                result = _release_checks(
                    cfg,
                    order_id,
                    serial_number,
                    when,
                    address_verified,
                    caregiver,
                    exclude_delivery_id=delivery_id if current is not None else None,
                    now=now,
                )
                order = result["order"]
                if order is None:
                    raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
                missing = [
                    name
                    for name in result["missing"]
                    if status == "DELIVERED" or name not in _DELIVERED_ONLY_CHECKS
                ]
                if missing:
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Delivery release blocked by {missing[0]}: {_check_detail(result, missing[0])}",
                        _CHECK_FIELD.get(missing[0], "delivery_id"),
                    )

                wire = {
                    "network_id": NETWORK_ID,
                    "delivery_id": delivery_id,
                    "delivery_version": 1 if current is None else current.delivery_version + 1,
                    "delivery_status": status,
                    "order_id": order.order_id,
                    "order_version": order.order_version,
                    "supplier_id": PRAIRIE_ID,
                    "patient_reference": order.patient_reference,
                    "equipment_code": order.equipment_code,
                    "serial_number": serial_number,
                    "delivered_at": delivered_at,
                    "delivery_address_verified": address_verified,
                    "caregiver_present": caregiver,
                    "delivery_notes": notes,
                    "supersedes_version": None if current is None else current.delivery_version,
                }
                record = DeliveryConfirmation(**wire)
                cfg.deliveries[_key(delivery_id, record.delivery_version)] = record
                if current is not None and current.serial_number != serial_number:
                    _release_serial(cfg, current.serial_number)
                unit = cfg.stock_units.get(serial_number)
                if unit is not None:
                    unit.quarantine_reason = None
                    unit.reserved_order_id = order.order_id
                    if unit.reserved_at is None:
                        unit.reserved_at = cfg.current_time
                    if status == "DELIVERED":
                        unit.stock_status = "DELIVERED"
                        unit.delivery_id = delivery_id
                    else:
                        unit.stock_status = "RESERVED"
                        unit.delivery_id = None
                return _delivery_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_setup_request(
        self,
        setup_request_id: str,
        delivery_id: str,
        setup_request_status: str,
        requested_visit_date: Optional[str] = None,
        requested_visit_window: Optional[str] = None,
        setup_instructions: Optional[str] = None,
    ) -> dict:
        """Create, correct or withdraw a home-setup request version for Frontier Home Respiratory.

        A REQUESTED version needs the current delivery version to be DELIVERED, the visit date on or after the
        delivery date and inside the 2026-27 season, and no other active request for that delivery. Prairie
        emits only REQUESTED or WITHDRAWN; the agency's own scheduling and report are not recorded here.

        Args:
            setup_request_id: Setup-request business ID; a new ID starts at version 1.
            delivery_id: Delivery whose current DELIVERED version the request cites.
            setup_request_status: REQUESTED to send or correct, WITHDRAWN to retract an active request.
            requested_visit_date: Requested visit date, ISO date in America/Denver; required for a new request.
            requested_visit_window: AM, PM or EVENING; required for a new request.
            setup_instructions: Visit instructions; required for a new request, preserved when omitted.

        Returns:
            The exported 18-key setup-request wire record with the new setup_request_version and the cited
            delivery_version. Refusals return an error envelope such as RELEASE_BLOCKED.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(setup_request_id, "setup_request_id")
            _need_str(delivery_id, "delivery_id")
            status = _need_enum(setup_request_status, "setup_request_status", SETUP_STATUSES)
            visit_value = None
            if requested_visit_date is not None:
                visit_value = str(_need_date(requested_visit_date, "requested_visit_date"))
            window_value = None
            if requested_visit_window is not None:
                window_value = _need_enum(requested_visit_window, "requested_visit_window", VISIT_WINDOWS)
            instruction_value = setup_instructions
            if instruction_value is not None:
                _need_str(instruction_value, "setup_instructions")

            def mutate(cfg):
                current = _current_record(
                    cfg, "setup_requests", "setup_request_id", "setup_request_version", setup_request_id
                )
                delivery = _current_record(cfg, "deliveries", "delivery_id", "delivery_version", delivery_id)
                if delivery is None:
                    raise _Refusal("NOT_FOUND", f"Delivery {delivery_id} not found", "delivery_id")
                if current is not None and current.delivery_id != delivery_id:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Setup request {setup_request_id} already cites delivery {current.delivery_id}",
                        "delivery_id",
                    )

                if status == "WITHDRAWN":
                    if current is None:
                        raise _Refusal(
                            "VALIDATION_ERROR", "A new setup request must be REQUESTED", "setup_request_status"
                        )
                    if current.setup_request_status == "WITHDRAWN":
                        raise _Refusal(
                            "INVALID_TRANSITION",
                            f"Setup request {setup_request_id} is already withdrawn",
                            "setup_request_status",
                        )
                    wire = _setup_wire(current)
                    wire["setup_request_status"] = "WITHDRAWN"
                    wire["setup_request_version"] = current.setup_request_version + 1
                    wire["supersedes_version"] = current.setup_request_version
                    record = SetupRequest(**wire)
                    cfg.setup_requests[_key(setup_request_id, record.setup_request_version)] = record
                    return _setup_wire(record)

                if delivery.delivery_status != "DELIVERED":
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Delivery {delivery_id} current version is {delivery.delivery_status}, not DELIVERED",
                        "delivery_id",
                    )
                if current is not None and current.setup_request_status == "WITHDRAWN":
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Setup request {setup_request_id} is withdrawn; create a new setup_request_id",
                        "setup_request_id",
                    )
                live = [
                    row
                    for row in _current_rows(cfg, "setup_requests", "setup_request_id", "setup_request_version")
                    if row.delivery_id == delivery_id
                    and row.setup_request_status == "REQUESTED"
                    and row.setup_request_id != setup_request_id
                ]
                if live:
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Setup request {live[0].setup_request_id} is already active for delivery {delivery_id}",
                        "delivery_id",
                    )

                visit = visit_value if visit_value is not None else (
                    current.requested_visit_date if current is not None else None
                )
                window = window_value if window_value is not None else (
                    current.requested_visit_window if current is not None else None
                )
                instructions = instruction_value if instruction_value is not None else (
                    current.setup_instructions if current is not None else None
                )
                if visit is None:
                    raise _Refusal("VALIDATION_ERROR", "requested_visit_date is required", "requested_visit_date")
                if window is None:
                    raise _Refusal("VALIDATION_ERROR", "requested_visit_window is required", "requested_visit_window")
                if instructions is None or instructions.strip() == "":
                    raise _Refusal("VALIDATION_ERROR", "setup_instructions is required", "setup_instructions")
                visit_day = _parse_date(visit)
                delivered_day = _parse_ts(delivery.delivered_at).astimezone(DENVER).date()
                if visit_day < delivered_day:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"requested_visit_date cannot precede the delivery date {delivered_day.isoformat()}",
                        "requested_visit_date",
                    )
                if not (_SEASON_START <= visit_day <= _SEASON_END):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"requested_visit_date must fall inside the 2026-27 season "
                        f"{_SEASON_START.isoformat()}..{_SEASON_END.isoformat()}",
                        "requested_visit_date",
                    )
                requested_at = cfg.current_time if current is None else current.requested_at
                if _parse_ts(requested_at) < _parse_ts(delivery.delivered_at):
                    raise _Refusal(
                        "RELEASE_BLOCKED", "requested_at cannot precede the delivery timestamp", "delivery_id"
                    )
                wire = {
                    "network_id": NETWORK_ID,
                    "setup_request_id": setup_request_id,
                    "setup_request_version": 1 if current is None else current.setup_request_version + 1,
                    "setup_request_status": "REQUESTED",
                    "order_id": delivery.order_id,
                    "order_version": delivery.order_version,
                    "delivery_id": delivery.delivery_id,
                    "delivery_version": delivery.delivery_version,
                    "supplier_id": PRAIRIE_ID,
                    "agency_id": AGENCY_ID,
                    "patient_reference": delivery.patient_reference,
                    "equipment_code": delivery.equipment_code,
                    "serial_number": delivery.serial_number,
                    "requested_visit_date": visit,
                    "requested_visit_window": window,
                    "setup_instructions": instructions,
                    "requested_at": requested_at,
                    "supersedes_version": None if current is None else current.setup_request_version,
                }
                record = SetupRequest(**wire)
                cfg.setup_requests[_key(setup_request_id, record.setup_request_version)] = record
                return _setup_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    # -- local stock ------------------------------------------------------- #
    @tool
    def receive_stock_unit(
        self,
        shipment_id: str,
        shipment_version: int,
        serial_number: str,
        receipt_reference: str,
        condition: str,
    ) -> dict:
        """Record local receipt of a manufacturer serial against the current shipment confirmation.

        Args:
            shipment_id: Shipment business ID held by Prairie.
            shipment_version: Shipment version; must be the current version and not VOID.
            serial_number: Serial listed on that shipment.
            receipt_reference: Dock receipt or packing-slip reference.
            condition: GOOD makes the unit available; DAMAGED quarantines it.

        Returns:
            The stock unit record including source shipment, receipt evidence, stock_status, reservation and
            delivery links and the full receipt_history. Refusals return DUPLICATE_SERIAL or NOT_FOUND.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(shipment_id, "shipment_id")
            version = _need_int(shipment_version, "shipment_version", minimum=1)
            _need_str(serial_number, "serial_number")
            _need_str(receipt_reference, "receipt_reference")
            condition_value = _need_enum(condition, "condition", CONDITIONS)

            def mutate(cfg):
                shipment = _current_record(cfg, "shipments", "shipment_id", "shipment_version", shipment_id)
                if shipment is None:
                    raise _Refusal("NOT_FOUND", f"Shipment {shipment_id} not found", "shipment_id")
                if shipment.shipment_version != version:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Shipment {shipment_id} current version is {shipment.shipment_version}, not {version}",
                        "shipment_version",
                    )
                if shipment.shipment_status == "VOID":
                    raise _Refusal(
                        "RELEASE_BLOCKED", f"Shipment {shipment_id} v{version} is VOID", "shipment_version"
                    )
                if serial_number not in shipment.serial_numbers:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Serial {serial_number} is not listed on shipment {shipment_id} v{version}",
                        "serial_number",
                    )
                unit = cfg.stock_units.get(serial_number)
                if unit is not None and unit.stock_status != "VOID":
                    raise _Refusal(
                        "DUPLICATE_SERIAL",
                        f"Serial {serial_number} already has an active receipt with status {unit.stock_status}",
                        "serial_number",
                    )
                revision = 1 if unit is None else unit.receipt_revision + 1
                entry = ReceiptEntry(
                    receipt_revision=revision,
                    shipment_id=shipment_id,
                    shipment_version=version,
                    receipt_reference=receipt_reference,
                    received_at=cfg.current_time,
                    condition=condition_value,
                    voided_at=None,
                )
                if unit is None:
                    record = StockUnit(
                        serial_number=serial_number,
                        item_code=shipment.item_code,
                        source_shipment_id=shipment_id,
                        source_shipment_version=version,
                        receipt_reference=receipt_reference,
                        received_at=cfg.current_time,
                        condition=condition_value,
                        stock_status="AVAILABLE" if condition_value == "GOOD" else "QUARANTINED",
                        quarantine_reason=None if condition_value == "GOOD" else "DAMAGED",
                        reserved_order_id=None,
                        reserved_at=None,
                        delivery_id=None,
                        receipt_revision=revision,
                        receipt_history=[entry],
                    )
                else:
                    history = list(unit.receipt_history)
                    history.append(entry)
                    record = StockUnit(
                        serial_number=serial_number,
                        item_code=shipment.item_code,
                        source_shipment_id=shipment_id,
                        source_shipment_version=version,
                        receipt_reference=receipt_reference,
                        received_at=cfg.current_time,
                        condition=condition_value,
                        stock_status="AVAILABLE" if condition_value == "GOOD" else "QUARANTINED",
                        quarantine_reason=None if condition_value == "GOOD" else "DAMAGED",
                        reserved_order_id=None,
                        reserved_at=None,
                        delivery_id=None,
                        receipt_revision=revision,
                        receipt_history=history,
                    )
                cfg.stock_units[serial_number] = record
                return _stock_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_stock_receipt(self, serial_number: str) -> dict:
        """Retire an incorrect local stock receipt so the serial can be received again later.

        Args:
            serial_number: Serial whose current local receipt is being retired.

        Returns:
            The stock unit record with stock_status VOID, cleared reservation, quarantine_reason null and the
            retired receipt entry stamped voided_at. Refusals return DELIVERED_STOCK or NOT_FOUND.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(serial_number, "serial_number")

            def mutate(cfg):
                unit = cfg.stock_units.get(serial_number)
                if unit is None:
                    raise _Refusal("NOT_FOUND", f"Stock unit {serial_number} not found", "serial_number")
                if unit.stock_status == "DELIVERED":
                    raise _Refusal(
                        "DELIVERED_STOCK",
                        f"Stock unit {serial_number} is delivered and cannot be voided",
                        "serial_number",
                    )
                if unit.stock_status == "VOID":
                    raise _Refusal(
                        "INVALID_TRANSITION", f"Stock unit {serial_number} receipt is already void", "serial_number"
                    )
                history = []
                for entry in unit.receipt_history:
                    item = entry.model_copy(deep=True)
                    if item.receipt_revision == unit.receipt_revision and item.voided_at is None:
                        item.voided_at = cfg.current_time
                    history.append(item)
                record = StockUnit(
                    serial_number=unit.serial_number,
                    item_code=unit.item_code,
                    source_shipment_id=unit.source_shipment_id,
                    source_shipment_version=unit.source_shipment_version,
                    receipt_reference=unit.receipt_reference,
                    received_at=unit.received_at,
                    condition=unit.condition,
                    stock_status="VOID",
                    quarantine_reason=None,
                    reserved_order_id=None,
                    reserved_at=None,
                    delivery_id=None,
                    receipt_revision=unit.receipt_revision,
                    receipt_history=history,
                )
                cfg.stock_units[serial_number] = record
                return _stock_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def reserve_stock_unit(self, serial_number: str, order_id: str) -> dict:
        """Reserve one available GOOD serial for a current SENT order.

        Args:
            serial_number: Serial to reserve.
            order_id: Order the serial is reserved for; its current version must be SENT.

        Returns:
            The stock unit record with stock_status RESERVED, reserved_order_id and reserved_at set.
            Refusals return ALREADY_RESERVED, NOT_AVAILABLE or NOT_FOUND without changing state.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(serial_number, "serial_number")
            _need_str(order_id, "order_id")

            def mutate(cfg):
                unit = cfg.stock_units.get(serial_number)
                if unit is None:
                    raise _Refusal("NOT_FOUND", f"Stock unit {serial_number} not found", "serial_number")
                if unit.stock_status == "RESERVED":
                    raise _Refusal("ALREADY_RESERVED", "Serial is already reserved", "serial_number")
                if unit.stock_status != "AVAILABLE":
                    raise _Refusal(
                        "NOT_AVAILABLE",
                        f"Serial {serial_number} status is {unit.stock_status} and cannot be reserved",
                        "serial_number",
                    )
                if unit.condition != "GOOD":
                    raise _Refusal(
                        "NOT_AVAILABLE", f"Serial {serial_number} condition is {unit.condition}", "serial_number"
                    )
                if _shipment_covers(cfg, unit.source_shipment_id, serial_number) is None:
                    raise _Refusal(
                        "NOT_AVAILABLE",
                        "Source shipment is not the current non-void shipment listing this serial",
                        "serial_number",
                    )
                order = _current_record(cfg, "received_orders", "order_id", "order_version", order_id)
                if order is None:
                    raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
                if order.order_status != "SENT":
                    raise _Refusal(
                        "RELEASE_BLOCKED",
                        f"Current order version {order.order_version} status is {order.order_status}",
                        "order_id",
                    )
                record = StockUnit(
                    serial_number=unit.serial_number,
                    item_code=unit.item_code,
                    source_shipment_id=unit.source_shipment_id,
                    source_shipment_version=unit.source_shipment_version,
                    receipt_reference=unit.receipt_reference,
                    received_at=unit.received_at,
                    condition=unit.condition,
                    stock_status="RESERVED",
                    quarantine_reason=None,
                    reserved_order_id=order_id,
                    reserved_at=cfg.current_time,
                    delivery_id=None,
                    receipt_revision=unit.receipt_revision,
                    receipt_history=[entry.model_copy(deep=True) for entry in unit.receipt_history],
                )
                cfg.stock_units[serial_number] = record
                return _stock_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def release_stock_unit(self, serial_number: str) -> dict:
        """Release a reserved serial back to inventory, or quarantine it when it is no longer deliverable.

        Args:
            serial_number: Reserved serial to release.

        Returns:
            The stock unit record; stock_status becomes AVAILABLE when the source shipment is still current and
            non-void and the condition is GOOD, otherwise QUARANTINED with a reason. Refusals return NOT_RESERVED.
        """
        try:
            _need_str(serial_number, "serial_number")

            def mutate(cfg):
                unit = cfg.stock_units.get(serial_number)
                if unit is None:
                    raise _Refusal("NOT_FOUND", f"Stock unit {serial_number} not found", "serial_number")
                if unit.stock_status != "RESERVED":
                    raise _Refusal(
                        "NOT_RESERVED",
                        f"Stock unit {serial_number} status is {unit.stock_status}, not RESERVED",
                        "serial_number",
                    )
                shipment = _shipment_covers(cfg, unit.source_shipment_id, serial_number)
                if unit.condition != "GOOD":
                    status, reason = "QUARANTINED", "DAMAGED"
                elif shipment is None:
                    status, reason = "QUARANTINED", "SHIPMENT_VOID"
                else:
                    status, reason = "AVAILABLE", None
                record = StockUnit(
                    serial_number=unit.serial_number,
                    item_code=unit.item_code,
                    source_shipment_id=unit.source_shipment_id,
                    source_shipment_version=unit.source_shipment_version,
                    receipt_reference=unit.receipt_reference,
                    received_at=unit.received_at,
                    condition=unit.condition,
                    stock_status=status,
                    quarantine_reason=reason,
                    reserved_order_id=None,
                    reserved_at=None,
                    delivery_id=None,
                    receipt_revision=unit.receipt_revision,
                    receipt_history=[entry.model_copy(deep=True) for entry in unit.receipt_history],
                )
                cfg.stock_units[serial_number] = record
                return _stock_wire(record)

            return self._commit(mutate)
        except _Refusal as exc:
            return exc.envelope()

    # -- reads ------------------------------------------------------------- #
    @tool
    def preview_delivery_release(
        self,
        order_id: str,
        serial_number: str,
        delivered_at: str,
        delivery_address_verified: bool,
        caregiver_present: bool,
    ) -> dict:
        """Evaluate, without writing anything, whether a proposed delivery would pass every release gate.

        Args:
            order_id: Order to evaluate.
            serial_number: Serial proposed for delivery.
            delivered_at: Proposed delivery timestamp, ISO 8601 UTC.
            delivery_address_verified: Whether the operator has verified the delivery address.
            caregiver_present: Whether a responsible adult or caregiver will be present.

        Returns:
            {"ready": bool, "checks": [{"name", "passed", "detail"}], "missing": [names]} listing every
            prerequisite by name. Refuses with NOT_FOUND when the order or stock unit is unknown.
        """
        try:
            now = _parse_ts(self.config.current_time)
            _need_str(order_id, "order_id")
            _need_str(serial_number, "serial_number")
            when = _need_ts(delivered_at, "delivered_at")
            address_verified = _need_bool(delivery_address_verified, "delivery_address_verified")
            caregiver = _need_bool(caregiver_present, "caregiver_present")
            result = _release_checks(
                self.config, order_id, serial_number, when, address_verified, caregiver, now=now
            )
            if result["order"] is None:
                raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
            if result["unit"] is None:
                raise _Refusal("NOT_FOUND", f"Stock unit {serial_number} not found", "serial_number")
            return {"ready": not result["missing"], "checks": result["checks"], "missing": result["missing"]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_orders(
        self,
        order_status: Optional[str] = None,
        patient_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List current received DME order versions, newest first.

        Args:
            order_status: Optional current status filter: SENT, ACCEPTED, WITHDRAWN or COMPLETED.
            patient_reference: Optional exact patient reference filter.
            limit: Page size, default 20, clamped to 1..100.
            offset: Page offset, default 0.

        Returns:
            {"orders": [21-key order wires], "total", "limit", "offset"}; total counts every matching current
            order. Use get_order_case for every version and downstream record of one order.
        """
        try:
            if order_status is not None:
                _need_enum(order_status, "order_status", ORDER_STATUSES)
            if patient_reference is not None:
                _need_str(patient_reference, "patient_reference")
            size = _need_int(limit, "limit", minimum=1)
            if size > 100:
                size = 100
            start = _need_int(offset, "offset", minimum=0)
            rows = _current_rows(self.config, "received_orders", "order_id", "order_version")
            if order_status is not None:
                rows = [row for row in rows if row.order_status == order_status]
            if patient_reference is not None:
                rows = [row for row in rows if row.patient_reference == patient_reference]
            rows.sort(key=lambda row: (row.order_id, row.order_version))
            rows.sort(key=lambda row: _parse_ts(row.ordered_at), reverse=True)
            page = rows[start:start + size]
            return {
                "orders": [_order_wire(row) for row in page],
                "total": len(rows),
                "limit": size,
                "offset": start,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_order_case(self, order_id: str) -> dict:
        """Read the complete local case for one order, every version of every record retained.

        Args:
            order_id: Order whose complete local case is returned.

        Returns:
            {"orders", "auth_requests", "auth_decisions", "purchase_orders", "shipments", "stock_units",
            "deliveries", "setup_requests"} with every held version in wire form and stock units with their
            local receipt, reservation and delivery fields. Refuses unknown order_id with NOT_FOUND.
        """
        try:
            _need_str(order_id, "order_id")
            cfg = self.config
            if not any(row.order_id == order_id for row in cfg.received_orders.values()):
                raise _Refusal("NOT_FOUND", f"Order {order_id} not found", "order_id")
            orders = sorted(
                (row for row in cfg.received_orders.values() if row.order_id == order_id),
                key=lambda row: row.order_version,
            )
            requests = sorted(
                (row for row in cfg.auth_requests.values() if row.order_id == order_id),
                key=lambda row: (row.auth_request_id, row.auth_request_version),
            )
            decisions = sorted(
                (row for row in cfg.auth_decisions.values() if row.order_id == order_id),
                key=lambda row: (row.auth_decision_id, row.auth_decision_version),
            )
            purchase_orders = sorted(
                (row for row in cfg.purchase_orders.values() if row.order_id == order_id),
                key=lambda row: (row.purchase_order_id, row.purchase_order_version),
            )
            po_ids = {row.purchase_order_id for row in cfg.purchase_orders.values() if row.order_id == order_id}
            shipments = sorted(
                (row for row in cfg.shipments.values() if row.purchase_order_id in po_ids),
                key=lambda row: (row.shipment_id, row.shipment_version),
            )
            shipment_ids = {row.shipment_id for row in shipments}
            deliveries = sorted(
                (row for row in cfg.deliveries.values() if row.order_id == order_id),
                key=lambda row: (row.delivery_id, row.delivery_version),
            )
            setup_requests = sorted(
                (row for row in cfg.setup_requests.values() if row.order_id == order_id),
                key=lambda row: (row.setup_request_id, row.setup_request_version),
            )
            units = [
                _stock_wire(row)
                for row in sorted(cfg.stock_units.values(), key=lambda row: row.serial_number)
                if order_id in _unit_order_ids(cfg, row) or row.source_shipment_id in shipment_ids
            ]
            return {
                "orders": [_order_wire(row) for row in orders],
                "auth_requests": [_request_wire(row) for row in requests],
                "auth_decisions": [_decision_wire(row) for row in decisions],
                "purchase_orders": [_po_wire(row) for row in purchase_orders],
                "shipments": [_shipment_wire(row) for row in shipments],
                "stock_units": units,
                "deliveries": [_delivery_wire(row) for row in deliveries],
                "setup_requests": [_setup_wire(row) for row in setup_requests],
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_stock_units(
        self,
        serial_number: Optional[str] = None,
        item_code: Optional[str] = None,
        stock_status: Optional[str] = None,
        order_id: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List serialized local inventory with receipt evidence, reservation and delivery links.

        Args:
            serial_number: Optional exact serial filter.
            item_code: Optional HCPCS equipment-code filter.
            stock_status: Optional status filter: AVAILABLE, RESERVED, DELIVERED, QUARANTINED or VOID.
            order_id: Optional order filter for units reserved for or delivered under that order.
            limit: Page size, default 20, clamped to 1..100.
            offset: Page offset, default 0.

        Returns:
            {"stock_units": [full local stock records including receipt_history], "total", "limit", "offset"}
            sorted by serial number. Refusals return an error envelope with code VALIDATION_ERROR.
        """
        try:
            if serial_number is not None:
                _need_str(serial_number, "serial_number")
            if item_code is not None:
                _need_enum(item_code, "item_code", EQUIPMENT_CODES)
            if stock_status is not None:
                _need_enum(stock_status, "stock_status", STOCK_STATUSES)
            if order_id is not None:
                _need_str(order_id, "order_id")
            size = _need_int(limit, "limit", minimum=1)
            if size > 100:
                size = 100
            start = _need_int(offset, "offset", minimum=0)
            rows = sorted(self.config.stock_units.values(), key=lambda row: row.serial_number)
            if serial_number is not None:
                rows = [row for row in rows if row.serial_number == serial_number]
            if item_code is not None:
                rows = [row for row in rows if row.item_code == item_code]
            if stock_status is not None:
                rows = [row for row in rows if row.stock_status == stock_status]
            if order_id is not None:
                rows = [row for row in rows if order_id in _unit_order_ids(self.config, row)]
            page = rows[start:start + size]
            return {
                "stock_units": [_stock_wire(row) for row in page],
                "total": len(rows),
                "limit": size,
                "offset": start,
            }
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    NetworkMember,
    EquipmentItem,
    ReceivedDmeOrder,
    PriorAuthRequest,
    ReceivedAuthDecision,
    PurchaseOrder,
    ReceivedShipmentConfirmation,
    ReceiptEntry,
    StockUnit,
    DeliveryConfirmation,
    SetupRequest,
    PrairieDmeSupplyState,
]

TOOL_CLASS = PrairieDmeSupply


def advance(state: dict, new_time: str) -> dict:
    """Advance the shared clock; Prairie DME Supply applies no time-driven effects."""
    try:
        incoming = _parse_ts(new_time)
        existing = _parse_ts(state["current_time"])
    except (KeyError, ValueError, TypeError):
        return state
    if incoming < existing:
        return state
    updated = dict(state)
    updated["current_time"] = new_time
    return updated
