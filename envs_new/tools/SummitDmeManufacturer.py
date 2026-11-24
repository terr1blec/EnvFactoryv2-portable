"""Summit DME Manufacturing (SUM-DME-04) order-fulfillment console.

Manufacturer-side member of the BHDME-2026 Black Hills DME Network. The console
imports versioned Prairie DME Supply purchase orders, records local acceptance,
registers serialized equipment stock, and exports versioned shipment confirmations
(including correction and void versions) to Prairie DME Supply.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tzdata availability
    from zoneinfo import ZoneInfo

    _MOUNTAIN_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _MOUNTAIN_TZ = None


# --------------------------------------------------------------------------- #
# Fixed constants
# --------------------------------------------------------------------------- #

NETWORK_ID = "BHDME-2026"
MANUFACTURER_ID = "SUM-DME-04"
SUPPLIER_ID = "PRA-DME-01"
DEFAULT_TIME_ZONE = "America/Denver"
INITIAL_TIME = "2026-09-14T14:00:00+00:00"

PO_STATUSES = ("OPEN", "CONFIRMED", "SHIPPED", "CANCELLED")
ACCEPTANCE_STATUSES = ("ACCEPTED", "BACKORDERED", "REJECTED")
INVENTORY_STATUSES = ("AVAILABLE", "RESERVED", "SHIPPED")
SHIPMENT_STATUSES = ("SHIPPED", "VOID")
DRAFT_PURPOSES = ("FIRST", "CORRECTION", "VOID")

ITEM_CODES = ("E0470", "E1390", "E0601", "E0302")

_PO_WIRE_FIELDS = (
    "network_id",
    "purchase_order_id",
    "purchase_order_version",
    "purchase_order_status",
    "supplier_id",
    "manufacturer_id",
    "auth_decision_id",
    "auth_decision_version",
    "item_code",
    "item_description",
    "quantity",
    "ship_to_name",
    "ship_to_street",
    "ship_to_city",
    "ship_to_state",
    "ship_to_postal_code",
    "needed_by_date",
    "created_at",
    "supersedes_version",
)

_SHIP_WIRE_FIELDS = (
    "network_id",
    "shipment_id",
    "shipment_version",
    "shipment_status",
    "purchase_order_id",
    "purchase_order_version",
    "manufacturer_id",
    "item_code",
    "quantity",
    "serial_numbers",
    "carrier",
    "tracking_number",
    "ship_date",
    "estimated_delivery_date",
    "shipped_at",
    "supersedes_version",
)


# --------------------------------------------------------------------------- #
# Errors and input helpers
# --------------------------------------------------------------------------- #


class _ToolError(Exception):
    """Refusal raised inside a tool body; carries the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _unexpected(exc: Exception) -> _ToolError:
    return _ToolError(
        "INTERNAL_ERROR",
        "The request could not be processed and no state was changed ({}).".format(
            type(exc).__name__
        ),
        None,
    )


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_ARGUMENT",
            "{} must be a string; received {}.".format(field, type(value).__name__),
            field,
        )
    return value


def _require_non_empty_str(value, field: str) -> str:
    _require_str(value, field)
    if value.strip() == "":
        raise _ToolError(
            "INVALID_ARGUMENT", "{} must be a non-empty string.".format(field), field
        )
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(
            "INVALID_ARGUMENT",
            "{} must be an integer; received {}.".format(field, type(value).__name__),
            field,
        )
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError(
            "INVALID_ARGUMENT",
            "{} must be a boolean; received {}.".format(field, type(value).__name__),
            field,
        )
    return value


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + (n - 1) * 7)


def _mountain_offset_hours(dt_utc: datetime) -> int:
    """Fallback US Mountain offset (MDT -6, MST -7) computed from US DST rules."""
    year = dt_utc.year
    dst_start = datetime.combine(
        _nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=9)
    dst_end = datetime.combine(
        _nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=8)
    return -6 if dst_start <= dt_utc < dst_end else -7


def _parse_ts(value, field: str) -> datetime:
    _require_str(value, field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            "{} must be an ISO 8601 UTC timestamp such as 2026-09-16T20:30:00Z; "
            "received {!r}.".format(field, value),
            field,
        )
    if parsed.tzinfo is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            "{} must carry a UTC offset such as the trailing Z; received {!r}.".format(
                field, value
            ),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    _require_str(value, field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _ToolError(
            "INVALID_DATE",
            "{} must be an ISO 8601 calendar date such as 2026-09-18; received "
            "{!r}.".format(field, value),
            field,
        )


def _local_date(dt_utc: datetime, tz_name: str) -> date:
    if _MOUNTAIN_TZ is not None and tz_name == DEFAULT_TIME_ZONE:
        return dt_utc.astimezone(_MOUNTAIN_TZ).date()
    try:
        from zoneinfo import ZoneInfo

        return dt_utc.astimezone(ZoneInfo(tz_name)).date()
    except Exception:
        if tz_name == DEFAULT_TIME_ZONE:
            return (dt_utc + timedelta(hours=_mountain_offset_hours(dt_utc))).date()
    raise _ToolError(
        "UNSUPPORTED_TIME_ZONE",
        "time_zone {!r} is not supported by this console.".format(tz_name),
        "time_zone",
    )


def _po_key(purchase_order_id: str, version: int) -> str:
    return "{}#v{}".format(purchase_order_id, version)


def _ship_key(shipment_id: str, version: int) -> str:
    return "{}#v{}".format(shipment_id, version)


def _unit_key(item_code: str, serial_number: str) -> str:
    return "{}|{}".format(item_code, serial_number)


# --------------------------------------------------------------------------- #
# Reference data defaults
# --------------------------------------------------------------------------- #


def _default_members() -> Dict[str, "NetworkMember"]:
    rows = [
        ("BHDME-2026", "Black Hills DME Network", "shared network identifier"),
        ("BH-HOSP-01", "Black Hills Regional Hospital", "hospital"),
        ("PRA-DME-01", "Prairie DME Supply", "purchase order producer and shipment confirmation recipient"),
        ("GPA-2026", "Great Plains Advantage", "payer"),
        ("SUM-DME-04", "Summit DME Manufacturing", "manufacturer"),
        ("FHR-07", "Frontier Home Respiratory", "home health agency"),
    ]
    return {
        member_id: NetworkMember(member_id=member_id, name=name, role=role)
        for member_id, name, role in rows
    }


def _default_catalog() -> Dict[str, "EquipmentItem"]:
    rows = [
        ("E0470", "Bi-level PAP device"),
        ("E1390", "Oxygen concentrator"),
        ("E0601", "CPAP device"),
        ("E0302", "Bariatric hospital bed"),
    ]
    return {code: EquipmentItem(code=code, description=desc) for code, desc in rows}


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class NetworkMember(BaseModel):
    member_id: str = Field(description="Network member identifier such as PRA-DME-01.")
    name: str = Field(description="Display name of the network member.")
    role: str = Field(description="Role the member plays in the BHDME-2026 network.")


class EquipmentItem(BaseModel):
    code: str = Field(description="Closed season catalog equipment code.")
    description: str = Field(description="Catalog description of the equipment code.")


class SerializedUnit(BaseModel):
    unit_key: str = Field(description="Local storage key composed of item code and serial number.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(
        description="Catalog code of the unit."
    )
    serial_number: str = Field(description="Opaque non-empty serial number, unique per item code.")
    inventory_status: Literal["AVAILABLE", "RESERVED", "SHIPPED"] = Field(
        default="AVAILABLE", description="Local stock status of the unit."
    )
    draft_id: Optional[str] = Field(
        default=None, description="Shipment draft holding the reservation; null when not RESERVED."
    )
    purchase_order_id: Optional[str] = Field(
        default=None, description="Purchase order the reservation was made for; null when not RESERVED."
    )
    purchase_order_version: Optional[int] = Field(
        default=None, description="Purchase order version the reservation was made for; null when not RESERVED."
    )
    shipment_id: Optional[str] = Field(
        default=None, description="Shipment that committed the unit; null unless SHIPPED."
    )
    shipment_version: Optional[int] = Field(
        default=None, description="Current shipment version that commits the unit; null unless SHIPPED."
    )
    registered_at: str = Field(description="ISO 8601 UTC timestamp of local stock registration.")
    updated_at: str = Field(description="ISO 8601 UTC timestamp of the last status or link change.")


class ReceivedPurchaseOrder(BaseModel):
    network_id: str = Field(description="Shared network identifier; always BHDME-2026.")
    purchase_order_id: str = Field(description="Business ID of the purchase order; all versions share it.")
    purchase_order_version: int = Field(ge=1, description="Integer version starting at 1.")
    purchase_order_status: Literal["OPEN", "CONFIRMED", "SHIPPED", "CANCELLED"] = Field(
        description="Producer-owned purchase order status, preserved verbatim."
    )
    supplier_id: str = Field(description="Producer identifier; always PRA-DME-01.")
    manufacturer_id: str = Field(description="Recipient identifier; always SUM-DME-04.")
    auth_decision_id: str = Field(description="Cited payer decision ID, preserved verbatim.")
    auth_decision_version: int = Field(ge=1, description="Version of the cited payer decision.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(
        description="Catalog equipment code the order is for."
    )
    item_description: str = Field(description="Producer-supplied description preserved exactly.")
    quantity: int = Field(ge=1, description="Positive integer number of units, one serial each.")
    ship_to_name: str = Field(description="Destination name supplied by the producer.")
    ship_to_street: str = Field(description="Destination street supplied by the producer.")
    ship_to_city: str = Field(description="Destination city supplied by the producer.")
    ship_to_state: str = Field(description="Destination state supplied by the producer.")
    ship_to_postal_code: str = Field(description="Destination postal code supplied by the producer.")
    needed_by_date: str = Field(description="ISO calendar date the units are needed by; planning only.")
    created_at: str = Field(description="ISO 8601 UTC timestamp the producer created the order.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise exactly version - 1."
    )
    received_at: str = Field(description="Local ISO 8601 UTC timestamp of import; outside the wire.")
    is_current: bool = Field(default=True, description="True only for the highest version held.")


class PurchaseOrderAcceptance(BaseModel):
    purchase_order_id: str = Field(description="Purchase order the acceptance applies to.")
    purchase_order_version: int = Field(ge=1, description="The exact version accepted.")
    acceptance_status: Literal["ACCEPTED", "BACKORDERED", "REJECTED"] = Field(
        description="Local acceptance outcome; only ACCEPTED enables first-shipment drafting."
    )
    accepted_at: str = Field(description="ISO 8601 UTC timestamp of the latest acceptance recording.")


class ShipmentDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier such as DRF-0001.")
    purpose: Literal["FIRST", "CORRECTION", "VOID"] = Field(description="Purpose of the draft.")
    purchase_order_id: str = Field(description="Purchase order the draft ships against.")
    purchase_order_version: int = Field(ge=1, description="Purchase order version the draft ships against.")
    base_shipment_id: Optional[str] = Field(
        default=None, description="Shipment being corrected or voided; null for FIRST drafts."
    )
    base_shipment_version: Optional[int] = Field(
        default=None, description="Version being corrected or voided; null for FIRST drafts."
    )
    shipment_id: str = Field(description="Planned shipment business ID.")
    shipment_version: int = Field(ge=1, description="Planned version of the shipment.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for FIRST drafts, otherwise the base shipment version."
    )
    shipment_status: Literal["SHIPPED", "VOID"] = Field(
        description="Status the exported version will carry."
    )
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(
        description="Item code fixed from the purchase order."
    )
    quantity: int = Field(ge=1, description="Quantity fixed from the purchase order.")
    serial_numbers: List[str] = Field(
        default_factory=list, description="Candidate serial strings; must total quantity at export."
    )
    carrier: Optional[str] = Field(default=None, description="Carrier label; null until set.")
    tracking_number: Optional[str] = Field(default=None, description="Tracking string; null until set.")
    ship_date: Optional[str] = Field(default=None, description="ISO calendar date the units ship.")
    estimated_delivery_date: Optional[str] = Field(
        default=None, description="ISO calendar date estimated for delivery; not before ship_date."
    )
    shipped_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC custody-transfer timestamp."
    )
    created_at: str = Field(description="ISO 8601 UTC draft creation time.")
    updated_at: str = Field(description="ISO 8601 UTC time of the last draft edit.")


class Shipment(BaseModel):
    network_id: str = Field(description="Shared network identifier; always BHDME-2026.")
    shipment_id: str = Field(description="Business ID shared by all versions of the shipment.")
    shipment_version: int = Field(ge=1, description="1 for the first export, incremented per version.")
    shipment_status: Literal["SHIPPED", "VOID"] = Field(
        description="SHIPPED or VOID only; DELIVERED is never produced by this console."
    )
    purchase_order_id: str = Field(description="Cited purchase order business ID.")
    purchase_order_version: int = Field(ge=1, description="Cited purchase order version.")
    manufacturer_id: str = Field(description="Always SUM-DME-04.")
    item_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(
        description="Item shipped, fixed from the purchase order."
    )
    quantity: int = Field(ge=1, description="Positive integer units, always the serial count.")
    serial_numbers: List[str] = Field(description="Unique serial strings, one entry per unit.")
    carrier: str = Field(description="Non-empty carrier label.")
    tracking_number: str = Field(description="Non-empty tracking string.")
    ship_date: str = Field(description="ISO calendar date on which shipped_at falls.")
    estimated_delivery_date: str = Field(description="ISO calendar date not before ship_date.")
    shipped_at: str = Field(description="ISO 8601 UTC custody-transfer timestamp.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the prior version."
    )
    exported_at: str = Field(description="Local ISO 8601 UTC export timestamp; outside the wire.")
    is_current: bool = Field(default=True, description="True only for the highest version.")


class SummitDmeState(BaseModel):
    network_id: str = Field(default=NETWORK_ID, description="Shared network identifier.")
    manufacturer_id: str = Field(default=MANUFACTURER_ID, description="Fixed manufacturer identity.")
    time_zone: str = Field(default=DEFAULT_TIME_ZONE, description="IANA time zone for calendar dates.")
    current_time: str = Field(
        default=INITIAL_TIME, description="Current instant as an ISO 8601 UTC timestamp; runtime-owned."
    )
    network_members: Dict[str, NetworkMember] = Field(
        default_factory=_default_members, description="Fixed BHDME-2026 member reference rows."
    )
    equipment_catalog: Dict[str, EquipmentItem] = Field(
        default_factory=_default_catalog, description="Fixed equipment catalog reference rows."
    )
    carrier_labels: List[str] = Field(
        default_factory=lambda: ["UPS", "FedEx", "USPS"],
        description="Local carrier label suggestions for shipment drafts.",
    )
    purchase_orders: Dict[str, ReceivedPurchaseOrder] = Field(
        default_factory=dict, description="Received purchase order versions keyed by id and version."
    )
    purchase_order_acceptances: Dict[str, PurchaseOrderAcceptance] = Field(
        default_factory=dict, description="Local acceptances keyed by purchase order id and version."
    )
    serialized_units: Dict[str, SerializedUnit] = Field(
        default_factory=dict, description="Local serialized inventory keyed by item code and serial."
    )
    shipment_drafts: Dict[str, ShipmentDraft] = Field(
        default_factory=dict, description="Unsent shipment drafts keyed by draft id."
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict, description="Exported shipment versions keyed by shipment id and version."
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft sequence number.")
    shipment_seq: int = Field(default=0, ge=0, description="Last issued shipment sequence number.")


# --------------------------------------------------------------------------- #
# Authoring policy and invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/serialized_units"],
    "advance": [],
    "protected": [
        "/network_id",
        "/manufacturer_id",
        "/time_zone",
        "/current_time",
        "/network_members",
        "/equipment_catalog",
        "/carrier_labels",
        "/purchase_orders",
        "/purchase_order_acceptances",
        "/shipments",
        "/draft_seq",
        "/shipment_seq",
    ],
    "collections": {
        "/serialized_units": {"key": "unit_key"},
        "/shipment_drafts": {"key": "draft_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state without mutating either input."""
    catalog = sorted((after.get("equipment_catalog") or {}).keys())
    catalog_set = set(catalog)

    purchase_orders = after.get("purchase_orders") or {}
    for key, row in purchase_orders.items():
        po_id = row.get("purchase_order_id")
        version = row.get("purchase_order_version")
        supersedes = row.get("supersedes_version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(
                "Purchase order {} has purchase_order_version {!r}; expected an integer >= 1.".format(
                    po_id, version
                )
            )
        if version == 1 and supersedes is not None:
            raise ValueError(
                "Purchase order {} version 1 must have supersedes_version null; got {!r}.".format(
                    po_id, supersedes
                )
            )
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                "Purchase order {} version {} must have supersedes_version {}; got {!r}.".format(
                    po_id, version, version - 1, supersedes
                )
            )
        if row.get("item_code") not in catalog_set:
            raise ValueError(
                "Purchase order {} version {} has item_code {!r}; expected one of {}.".format(
                    po_id, version, row.get("item_code"), catalog
                )
            )
        quantity = row.get("quantity")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError(
                "Purchase order {} version {} has quantity {!r}; expected an integer >= 1.".format(
                    po_id, version, quantity
                )
            )

    versions_by_po: Dict[str, List[int]] = {}
    for row in purchase_orders.values():
        versions_by_po.setdefault(row.get("purchase_order_id"), []).append(
            row.get("purchase_order_version")
        )
    for po_id, versions in versions_by_po.items():
        highest = max(versions)
        flagged = sorted(
            row.get("purchase_order_version")
            for row in purchase_orders.values()
            if row.get("purchase_order_id") == po_id and row.get("is_current")
        )
        if flagged != [highest]:
            raise ValueError(
                "Purchase order {} must flag exactly version {} as is_current; got {}.".format(
                    po_id, highest, flagged
                )
            )

    shipments = after.get("shipments") or {}
    for key, row in shipments.items():
        ship_id = row.get("shipment_id")
        version = row.get("shipment_version")
        supersedes = row.get("supersedes_version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(
                "Shipment {} has shipment_version {!r}; expected an integer >= 1.".format(
                    ship_id, version
                )
            )
        if version == 1 and supersedes is not None:
            raise ValueError(
                "Shipment {} version 1 must have supersedes_version null; got {!r}.".format(
                    ship_id, supersedes
                )
            )
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                "Shipment {} version {} must have supersedes_version {}; got {!r}.".format(
                    ship_id, version, version - 1, supersedes
                )
            )
        if row.get("shipment_status") not in SHIPMENT_STATUSES:
            raise ValueError(
                "Shipment {} version {} has shipment_status {!r}; expected one of {}.".format(
                    ship_id, version, row.get("shipment_status"), list(SHIPMENT_STATUSES)
                )
            )
        if row.get("item_code") not in catalog_set:
            raise ValueError(
                "Shipment {} version {} has item_code {!r}; expected one of {}.".format(
                    ship_id, version, row.get("item_code"), catalog
                )
            )
        serials = row.get("serial_numbers") or []
        if len(serials) != row.get("quantity"):
            raise ValueError(
                "Shipment {} version {} lists {} serial numbers but quantity {}; they must match.".format(
                    ship_id, version, len(serials), row.get("quantity")
                )
            )
        if len(set(serials)) != len(serials):
            raise ValueError(
                "Shipment {} version {} repeats a serial number; serial_numbers must be unique.".format(
                    ship_id, version
                )
            )
        if any(not isinstance(serial, str) or serial.strip() == "" for serial in serials):
            raise ValueError(
                "Shipment {} version {} has an empty or non-string serial number; every serial "
                "must be a non-empty string.".format(ship_id, version)
            )

    versions_by_shipment: Dict[str, List[int]] = {}
    for row in shipments.values():
        versions_by_shipment.setdefault(row.get("shipment_id"), []).append(
            row.get("shipment_version")
        )
    for ship_id, versions in versions_by_shipment.items():
        highest = max(versions)
        flagged = sorted(
            row.get("shipment_version")
            for row in shipments.values()
            if row.get("shipment_id") == ship_id and row.get("is_current")
        )
        if flagged != [highest]:
            raise ValueError(
                "Shipment {} must flag exactly version {} as is_current; got {}.".format(
                    ship_id, highest, flagged
                )
            )
        voided = [
            row.get("shipment_version")
            for row in shipments.values()
            if row.get("shipment_id") == ship_id and row.get("shipment_status") == "VOID"
        ]
        if voided and max(voided) != highest:
            raise ValueError(
                "Shipment {} version {} is VOID and is terminal; no version later than {} is "
                "accepted.".format(ship_id, max(voided), max(voided))
            )

    drafts = after.get("shipment_drafts") or {}
    for key, row in drafts.items():
        purpose = row.get("purpose")
        if purpose not in DRAFT_PURPOSES:
            raise ValueError(
                "Draft {} has purpose {!r}; expected one of {}.".format(
                    key, purpose, list(DRAFT_PURPOSES)
                )
            )
        if row.get("purchase_order_id") not in {
            po_row.get("purchase_order_id") for po_row in purchase_orders.values()
        }:
            raise ValueError(
                "Draft {} cites purchase order {!r}, which Summit has not received.".format(
                    key, row.get("purchase_order_id")
                )
            )
        if row.get("serial_numbers"):
            for serial in row.get("serial_numbers"):
                if not isinstance(serial, str) or serial.strip() == "":
                    raise ValueError(
                        "Draft {} has an empty or non-string serial number; every serial must be a "
                        "non-empty string.".format(key)
                    )
            if len(set(row.get("serial_numbers"))) != len(row.get("serial_numbers")):
                raise ValueError(
                    "Draft {} repeats a serial number; serial_numbers must be unique.".format(key)
                )

    seen_units: Dict[Tuple[str, str], str] = {}
    for key, row in (after.get("serialized_units") or {}).items():
        pair = (row.get("item_code"), row.get("serial_number"))
        if pair in seen_units:
            raise ValueError(
                "Serialized unit item_code {!r} serial_number {!r} appears twice; (item_code, "
                "serial_number) must be unique.".format(pair[0], pair[1])
            )
        seen_units[pair] = key
        status = row.get("inventory_status")
        if status not in INVENTORY_STATUSES:
            raise ValueError(
                "Serialized unit {} has inventory_status {!r}; expected one of {}.".format(
                    key, status, list(INVENTORY_STATUSES)
                )
            )
        if status == "RESERVED" and not row.get("draft_id"):
            raise ValueError(
                "Serialized unit {} is RESERVED but has no draft_id; a reservation must name the "
                "draft holding it.".format(key)
            )
        if status == "AVAILABLE" and (row.get("draft_id") or row.get("shipment_id")):
            raise ValueError(
                "Serialized unit {} is AVAILABLE but still carries a draft or shipment link; clear "
                "draft_id and shipment_id before marking it AVAILABLE.".format(key)
            )
        if status == "SHIPPED" and not (row.get("shipment_id") and row.get("shipment_version")):
            raise ValueError(
                "Serialized unit {} is SHIPPED but has no shipment_id and shipment_version.".format(key)
            )

    before_pos = before.get("purchase_orders") or {}
    for key, old in before_pos.items():
        new = purchase_orders.get(key)
        if new is None:
            raise ValueError(
                "Received purchase order {} version {} must be retained.".format(
                    old.get("purchase_order_id"), old.get("purchase_order_version")
                )
            )
        for field in _PO_WIRE_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    "Received purchase order {} version {} field {} cannot change from {!r} to "
                    "{!r}.".format(
                        old.get("purchase_order_id"),
                        old.get("purchase_order_version"),
                        field,
                        old.get(field),
                        new.get(field),
                    )
                )

    before_ships = before.get("shipments") or {}
    for key, old in before_ships.items():
        new = shipments.get(key)
        if new is None:
            raise ValueError(
                "Exported shipment {} version {} must be retained.".format(
                    old.get("shipment_id"), old.get("shipment_version")
                )
            )
        for field in _SHIP_WIRE_FIELDS + ("exported_at",):
            if old.get(field) != new.get(field):
                raise ValueError(
                    "Exported shipment {} version {} field {} cannot change from {!r} to {!r}.".format(
                        old.get("shipment_id"),
                        old.get("shipment_version"),
                        field,
                        old.get(field),
                        new.get(field),
                    )
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class SummitDmeManufacturer:
    """Order-fulfillment console for Summit DME Manufacturing (SUM-DME-04)."""

    def __init__(self, config: dict):
        self.config = SummitDmeState(**config)

    # ------------------------------------------------------------- internals
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now_dt(), self.config.time_zone)

    def _commit(self, payload: dict) -> None:
        self.config = SummitDmeState(**payload)

    def _po_rows(self, purchase_order_id: str) -> List[ReceivedPurchaseOrder]:
        return [
            po
            for po in self.config.purchase_orders.values()
            if po.purchase_order_id == purchase_order_id
        ]

    def _is_current_po(self, po: ReceivedPurchaseOrder) -> bool:
        rows = self._po_rows(po.purchase_order_id)
        if not rows or not po.is_current:
            return False
        return max(row.purchase_order_version for row in rows) == po.purchase_order_version

    def _current_shipments(self) -> Dict[str, Shipment]:
        best: Dict[str, Shipment] = {}
        for shipment in self.config.shipments.values():
            current = best.get(shipment.shipment_id)
            if current is None or shipment.shipment_version > current.shipment_version:
                best[shipment.shipment_id] = shipment
        return best

    def _acceptance(self, purchase_order_id: str, version: int) -> Optional[PurchaseOrderAcceptance]:
        return self.config.purchase_order_acceptances.get(_po_key(purchase_order_id, version))

    def _allocate_draft_id(self) -> Tuple[str, int]:
        seq = int(self.config.draft_seq)
        while True:
            seq += 1
            candidate = "DRF-{:04d}".format(seq)
            if candidate not in self.config.shipment_drafts:
                return candidate, seq

    def _allocate_shipment_id(self) -> Tuple[str, int]:
        seq = int(self.config.shipment_seq)
        taken = {row.shipment_id for row in self.config.shipments.values()}
        taken |= {draft.shipment_id for draft in self.config.shipment_drafts.values()}
        while True:
            seq += 1
            candidate = "SHP-2026-{:04d}".format(seq)
            if candidate not in taken:
                return candidate, seq

    # ------------------------------------------------------------ serializers
    def _po_public(self, po: ReceivedPurchaseOrder) -> dict:
        acceptance = self._acceptance(po.purchase_order_id, po.purchase_order_version)
        public = {
            "network_id": po.network_id,
            "purchase_order_id": po.purchase_order_id,
            "purchase_order_version": po.purchase_order_version,
            "purchase_order_status": po.purchase_order_status,
            "supplier_id": po.supplier_id,
            "manufacturer_id": po.manufacturer_id,
            "auth_decision_id": po.auth_decision_id,
            "auth_decision_version": po.auth_decision_version,
            "item_code": po.item_code,
            "item_description": po.item_description,
            "quantity": po.quantity,
            "ship_to_name": po.ship_to_name,
            "ship_to_street": po.ship_to_street,
            "ship_to_city": po.ship_to_city,
            "ship_to_state": po.ship_to_state,
            "ship_to_postal_code": po.ship_to_postal_code,
            "needed_by_date": po.needed_by_date,
            "created_at": po.created_at,
            "supersedes_version": po.supersedes_version,
            "received_at": po.received_at,
            "is_current": po.is_current,
            "needed_by_date_passed": date.fromisoformat(po.needed_by_date) < self._today(),
            "acceptance": None
            if acceptance is None
            else {
                "acceptance_status": acceptance.acceptance_status,
                "accepted_at": acceptance.accepted_at,
            },
        }
        return public

    @staticmethod
    def _shipment_public(shipment: Shipment) -> dict:
        return {
            "network_id": shipment.network_id,
            "shipment_id": shipment.shipment_id,
            "shipment_version": shipment.shipment_version,
            "shipment_status": shipment.shipment_status,
            "purchase_order_id": shipment.purchase_order_id,
            "purchase_order_version": shipment.purchase_order_version,
            "manufacturer_id": shipment.manufacturer_id,
            "item_code": shipment.item_code,
            "quantity": shipment.quantity,
            "serial_numbers": list(shipment.serial_numbers),
            "carrier": shipment.carrier,
            "tracking_number": shipment.tracking_number,
            "ship_date": shipment.ship_date,
            "estimated_delivery_date": shipment.estimated_delivery_date,
            "shipped_at": shipment.shipped_at,
            "supersedes_version": shipment.supersedes_version,
            "exported_at": shipment.exported_at,
            "is_current": shipment.is_current,
        }

    @staticmethod
    def _shipment_wire(shipment: Shipment) -> dict:
        return {
            "network_id": shipment.network_id,
            "shipment_id": shipment.shipment_id,
            "shipment_version": shipment.shipment_version,
            "shipment_status": shipment.shipment_status,
            "purchase_order_id": shipment.purchase_order_id,
            "purchase_order_version": shipment.purchase_order_version,
            "manufacturer_id": shipment.manufacturer_id,
            "item_code": shipment.item_code,
            "quantity": shipment.quantity,
            "serial_numbers": list(shipment.serial_numbers),
            "carrier": shipment.carrier,
            "tracking_number": shipment.tracking_number,
            "ship_date": shipment.ship_date,
            "estimated_delivery_date": shipment.estimated_delivery_date,
            "shipped_at": shipment.shipped_at,
            "supersedes_version": shipment.supersedes_version,
        }

    @staticmethod
    def _draft_public(draft: ShipmentDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "purpose": draft.purpose,
            "purchase_order_id": draft.purchase_order_id,
            "purchase_order_version": draft.purchase_order_version,
            "base_shipment_id": draft.base_shipment_id,
            "base_shipment_version": draft.base_shipment_version,
            "shipment_id": draft.shipment_id,
            "shipment_version": draft.shipment_version,
            "supersedes_version": draft.supersedes_version,
            "shipment_status": draft.shipment_status,
            "item_code": draft.item_code,
            "quantity": draft.quantity,
            "serial_numbers": list(draft.serial_numbers),
            "carrier": draft.carrier,
            "tracking_number": draft.tracking_number,
            "ship_date": draft.ship_date,
            "estimated_delivery_date": draft.estimated_delivery_date,
            "shipped_at": draft.shipped_at,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    @staticmethod
    def _unit_public(unit: SerializedUnit) -> dict:
        return {
            "item_code": unit.item_code,
            "serial_number": unit.serial_number,
            "inventory_status": unit.inventory_status,
            "purchase_order_id": unit.purchase_order_id,
            "purchase_order_version": unit.purchase_order_version,
            "draft_id": unit.draft_id,
            "shipment_id": unit.shipment_id,
            "shipment_version": unit.shipment_version,
            "registered_at": unit.registered_at,
            "updated_at": unit.updated_at,
        }

    # ---------------------------------------------------------------- import
    @tool
    def import_purchase_order(
        self,
        network_id: str,
        purchase_order_id: str,
        purchase_order_version: int,
        purchase_order_status: str,
        supplier_id: str,
        manufacturer_id: str,
        auth_decision_id: str,
        auth_decision_version: int,
        item_code: str,
        item_description: str,
        quantity: int,
        ship_to_name: str,
        ship_to_street: str,
        ship_to_city: str,
        ship_to_state: str,
        ship_to_postal_code: str,
        needed_by_date: str,
        created_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive one Prairie DME Supply purchase_order wire version into Summit's records.

        Every wire value is stored verbatim and the highest received version becomes current;
        an exact duplicate or a redefinition of an already received version is refused without
        any write, as is a wire naming another network, supplier or manufacturer or carrying a
        non-catalog item_code, non-positive quantity, malformed date or inconsistent
        supersedes_version.

        Args:
            network_id: Shared network identifier; must be BHDME-2026.
            purchase_order_id: Business ID shared by all versions of the order.
            purchase_order_version: Integer version starting at 1.
            purchase_order_status: Producer-owned status: OPEN, CONFIRMED, SHIPPED or CANCELLED.
            supplier_id: Producer identifier; must be PRA-DME-01.
            manufacturer_id: Recipient identifier; must be SUM-DME-04.
            auth_decision_id: Cited payer decision ID, preserved verbatim and not evaluated.
            auth_decision_version: Version of the cited payer decision, preserved verbatim.
            item_code: Catalog equipment code: E0470, E1390, E0601 or E0302.
            item_description: Producer-supplied description, preserved exactly as received.
            quantity: Positive integer units; each unit is one serial number.
            ship_to_name: Destination name supplied by the producer.
            ship_to_street: Destination street supplied by the producer.
            ship_to_city: Destination city supplied by the producer.
            ship_to_state: Destination state supplied by the producer.
            ship_to_postal_code: Destination postal code supplied by the producer.
            needed_by_date: ISO calendar date the units are needed by; planning only.
            created_at: ISO 8601 UTC timestamp the producer created the order.
            supersedes_version: Null for version 1, otherwise exactly purchase_order_version - 1.

        Returns:
            The stored purchase order record with all wire values, received_at, is_current,
            needed_by_date_passed and the acceptance summary (null when none is recorded).
        """
        try:
            return self._import_purchase_order(
                network_id,
                purchase_order_id,
                purchase_order_version,
                purchase_order_status,
                supplier_id,
                manufacturer_id,
                auth_decision_id,
                auth_decision_version,
                item_code,
                item_description,
                quantity,
                ship_to_name,
                ship_to_street,
                ship_to_city,
                ship_to_state,
                ship_to_postal_code,
                needed_by_date,
                created_at,
                supersedes_version,
            )
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    def _import_purchase_order(self, network_id, purchase_order_id, purchase_order_version,
                               purchase_order_status, supplier_id, manufacturer_id,
                               auth_decision_id, auth_decision_version, item_code,
                               item_description, quantity, ship_to_name, ship_to_street,
                               ship_to_city, ship_to_state, ship_to_postal_code,
                               needed_by_date, created_at, supersedes_version) -> dict:
        _require_str(network_id, "network_id")
        _require_str(purchase_order_id, "purchase_order_id")
        _require_int(purchase_order_version, "purchase_order_version")
        _require_str(purchase_order_status, "purchase_order_status")
        _require_str(supplier_id, "supplier_id")
        _require_str(manufacturer_id, "manufacturer_id")
        _require_str(auth_decision_id, "auth_decision_id")
        _require_int(auth_decision_version, "auth_decision_version")
        _require_str(item_code, "item_code")
        _require_str(item_description, "item_description")
        _require_int(quantity, "quantity")
        _require_str(ship_to_name, "ship_to_name")
        _require_str(ship_to_street, "ship_to_street")
        _require_str(ship_to_city, "ship_to_city")
        _require_str(ship_to_state, "ship_to_state")
        _require_str(ship_to_postal_code, "ship_to_postal_code")
        _require_str(needed_by_date, "needed_by_date")
        _require_str(created_at, "created_at")

        if network_id != self.config.network_id:
            raise _ToolError(
                "INVALID_NETWORK_ID",
                "network_id must be {}; received {!r}.".format(self.config.network_id, network_id),
                "network_id",
            )
        if manufacturer_id != self.config.manufacturer_id:
            raise _ToolError(
                "INVALID_MANUFACTURER_ID",
                "manufacturer_id must be {}; received {!r}.".format(
                    self.config.manufacturer_id, manufacturer_id
                ),
                "manufacturer_id",
            )
        if supplier_id != SUPPLIER_ID:
            raise _ToolError(
                "INVALID_SUPPLIER_ID",
                "supplier_id must be {}; received {!r}.".format(SUPPLIER_ID, supplier_id),
                "supplier_id",
            )
        if purchase_order_status not in PO_STATUSES:
            raise _ToolError(
                "INVALID_PURCHASE_ORDER_STATUS",
                "purchase_order_status must be one of {}; received {!r}.".format(
                    ", ".join(PO_STATUSES), purchase_order_status
                ),
                "purchase_order_status",
            )
        if item_code not in self.config.equipment_catalog:
            raise _ToolError(
                "UNKNOWN_ITEM_CODE",
                "item_code must be one of {}; received {!r}.".format(
                    ", ".join(sorted(self.config.equipment_catalog)), item_code
                ),
                "item_code",
            )
        if purchase_order_version < 1:
            raise _ToolError(
                "INVALID_PURCHASE_ORDER_VERSION",
                "purchase_order_version must be an integer >= 1; received {}.".format(
                    purchase_order_version
                ),
                "purchase_order_version",
            )
        if auth_decision_version < 1:
            raise _ToolError(
                "INVALID_AUTH_DECISION_VERSION",
                "auth_decision_version must be an integer >= 1; received {}.".format(
                    auth_decision_version
                ),
                "auth_decision_version",
            )
        if quantity < 1:
            raise _ToolError(
                "INVALID_QUANTITY",
                "quantity must be a positive integer number of units; received {}.".format(quantity),
                "quantity",
            )
        if purchase_order_version == 1:
            if supersedes_version is not None:
                raise _ToolError(
                    "INVALID_SUPERSEDES_VERSION",
                    "supersedes_version must be null for purchase_order_version 1; received "
                    "{!r}.".format(supersedes_version),
                    "supersedes_version",
                )
        else:
            _require_int(supersedes_version, "supersedes_version")
            if supersedes_version != purchase_order_version - 1:
                raise _ToolError(
                    "INVALID_SUPERSEDES_VERSION",
                    "supersedes_version must equal {} for purchase_order_version {}; received "
                    "{}.".format(purchase_order_version - 1, purchase_order_version, supersedes_version),
                    "supersedes_version",
                )
        _parse_date(needed_by_date, "needed_by_date")
        _parse_ts(created_at, "created_at")

        wire = {
            "network_id": network_id,
            "purchase_order_id": purchase_order_id,
            "purchase_order_version": purchase_order_version,
            "purchase_order_status": purchase_order_status,
            "supplier_id": supplier_id,
            "manufacturer_id": manufacturer_id,
            "auth_decision_id": auth_decision_id,
            "auth_decision_version": auth_decision_version,
            "item_code": item_code,
            "item_description": item_description,
            "quantity": quantity,
            "ship_to_name": ship_to_name,
            "ship_to_street": ship_to_street,
            "ship_to_city": ship_to_city,
            "ship_to_state": ship_to_state,
            "ship_to_postal_code": ship_to_postal_code,
            "needed_by_date": needed_by_date,
            "created_at": created_at,
            "supersedes_version": supersedes_version,
        }

        key = _po_key(purchase_order_id, purchase_order_version)
        existing = self.config.purchase_orders.get(key)
        if existing is not None:
            existing_wire = {field: getattr(existing, field) for field in _PO_WIRE_FIELDS}
            if existing_wire == wire:
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    "Purchase order {} version {} has already been imported with identical "
                    "values.".format(purchase_order_id, purchase_order_version),
                    "purchase_order_version",
                )
            raise _ToolError(
                "VERSION_COLLISION",
                "Purchase order {} version {} has already been imported with different values; a "
                "received version cannot be redefined.".format(purchase_order_id, purchase_order_version),
                "purchase_order_version",
            )

        payload = self.config.model_dump()
        rows = payload["purchase_orders"]
        is_current = all(
            row["purchase_order_version"] < purchase_order_version
            for row in rows.values()
            if row["purchase_order_id"] == purchase_order_id
        )
        if is_current:
            for row in rows.values():
                if row["purchase_order_id"] == purchase_order_id:
                    row["is_current"] = False
        record = dict(wire)
        record["received_at"] = self._now()
        record["is_current"] = is_current
        rows[key] = record
        self._commit(payload)
        return self._po_public(self.config.purchase_orders[key])

    # ----------------------------------------------------------------- reads
    @tool
    def get_purchase_order(
        self, purchase_order_id: str, purchase_order_version: Optional[int] = None
    ) -> dict:
        """Read one received purchase order version with every retained wire value.

        Omit purchase_order_version to read the current highest version held for the order.
        The record also reports received_at, is_current, whether needed_by_date has passed in
        America/Denver and the local acceptance summary for that exact version.

        Args:
            purchase_order_id: Business ID of the received purchase order.
            purchase_order_version: Specific version to read; defaults to the current version.

        Returns:
            The purchase order record with wire values plus received_at, is_current,
            needed_by_date_passed and acceptance (null when none recorded for that version).
        """
        try:
            _require_str(purchase_order_id, "purchase_order_id")
            rows = self._po_rows(purchase_order_id)
            if not rows:
                raise _ToolError(
                    "PURCHASE_ORDER_NOT_FOUND",
                    "No purchase order {} has been received.".format(purchase_order_id),
                    "purchase_order_id",
                )
            if purchase_order_version is None:
                po = max(rows, key=lambda row: row.purchase_order_version)
            else:
                _require_int(purchase_order_version, "purchase_order_version")
                matched = [row for row in rows if row.purchase_order_version == purchase_order_version]
                if not matched:
                    raise _ToolError(
                        "PURCHASE_ORDER_NOT_FOUND",
                        "No purchase order {} version {} has been received.".format(
                            purchase_order_id, purchase_order_version
                        ),
                        "purchase_order_version",
                    )
                po = matched[0]
            return self._po_public(po)
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def list_purchase_orders(
        self,
        supplier_id: Optional[str] = None,
        item_code: Optional[Literal["E0470", "E1390", "E0601", "E0302"]] = None,
        purchase_order_status: Optional[
            Literal["OPEN", "CONFIRMED", "SHIPPED", "CANCELLED"]
        ] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received purchase order versions for discovery of what Summit may accept or ship.

        Filters are combinable; rows are returned newest first with the same shape as
        get_purchase_order. Read only: a version Summit never imported is never synthesized.

        Args:
            supplier_id: Restrict to this producer identifier, e.g. PRA-DME-01.
            item_code: Restrict to one catalog equipment code.
            purchase_order_status: Restrict to one of OPEN, CONFIRMED, SHIPPED, CANCELLED.
            current_only: When true (default) only current versions are listed.
            limit: Maximum rows returned; default 50, minimum 1.
            offset: Rows to skip; default 0.

        Returns:
            Object with purchase_orders (records as returned by get_purchase_order), total,
            limit and offset for paging.
        """
        try:
            if supplier_id is not None:
                _require_str(supplier_id, "supplier_id")
            if item_code is not None:
                _require_str(item_code, "item_code")
                if item_code not in self.config.equipment_catalog:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "item_code must be one of {}.".format(
                            ", ".join(sorted(self.config.equipment_catalog))
                        ),
                        "item_code",
                    )
            if purchase_order_status is not None:
                _require_str(purchase_order_status, "purchase_order_status")
                if purchase_order_status not in PO_STATUSES:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "purchase_order_status must be one of {}.".format(", ".join(PO_STATUSES)),
                        "purchase_order_status",
                    )
            current_only = _require_bool(current_only, "current_only")
            limit = _require_int(limit, "limit")
            offset = _require_int(offset, "offset")
            if limit < 1:
                raise _ToolError("INVALID_FILTER", "limit must be an integer >= 1.", "limit")
            if offset < 0:
                raise _ToolError("INVALID_FILTER", "offset must be an integer >= 0.", "offset")

            rows = list(self.config.purchase_orders.values())
            if supplier_id is not None:
                rows = [row for row in rows if row.supplier_id == supplier_id]
            if item_code is not None:
                rows = [row for row in rows if row.item_code == item_code]
            if purchase_order_status is not None:
                rows = [row for row in rows if row.purchase_order_status == purchase_order_status]
            if current_only:
                rows = [row for row in rows if row.is_current]
            rows.sort(
                key=lambda row: (row.received_at, row.purchase_order_id, row.purchase_order_version),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "purchase_orders": [self._po_public(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    # ------------------------------------------------------------ acceptance
    @tool
    def record_purchase_order_acceptance(
        self, purchase_order_id: str, purchase_order_version: int, acceptance_status: str
    ) -> dict:
        """Record or replace Summit's local acceptance for one exact current purchase order version.

        The cited version must be the current highest version held and its producer-owned status
        must be OPEN or CONFIRMED. ACCEPTED is the gate that permits drafting a first shipment;
        BACKORDERED and REJECTED block drafting. No wire is emitted and no serial is reserved.

        Args:
            purchase_order_id: Business ID of the received purchase order.
            purchase_order_version: The exact version being accepted; must be current.
            acceptance_status: One of ACCEPTED, BACKORDERED or REJECTED.

        Returns:
            The acceptance record with purchase_order_id, purchase_order_version,
            acceptance_status and accepted_at.
        """
        try:
            _require_str(purchase_order_id, "purchase_order_id")
            _require_int(purchase_order_version, "purchase_order_version")
            _require_str(acceptance_status, "acceptance_status")
            if acceptance_status not in ACCEPTANCE_STATUSES:
                raise _ToolError(
                    "INVALID_ACCEPTANCE_STATUS",
                    "acceptance_status must be one of {}; received {!r}.".format(
                        ", ".join(ACCEPTANCE_STATUSES), acceptance_status
                    ),
                    "acceptance_status",
                )
            key = _po_key(purchase_order_id, purchase_order_version)
            po = self.config.purchase_orders.get(key)
            if po is None:
                raise _ToolError(
                    "PURCHASE_ORDER_NOT_FOUND",
                    "No purchase order {} version {} has been received.".format(
                        purchase_order_id, purchase_order_version
                    ),
                    "purchase_order_version",
                )
            if not self._is_current_po(po):
                raise _ToolError(
                    "STALE_PURCHASE_ORDER_VERSION",
                    "Purchase order {} version {} is not the current received version; accept the "
                    "current version instead.".format(purchase_order_id, purchase_order_version),
                    "purchase_order_version",
                )
            if po.purchase_order_status not in ("OPEN", "CONFIRMED"):
                raise _ToolError(
                    "PURCHASE_ORDER_STATUS_BLOCKS_ACCEPTANCE",
                    "Purchase order {} version {} has status {} and cannot be accepted.".format(
                        purchase_order_id, purchase_order_version, po.purchase_order_status
                    ),
                    "purchase_order_status",
                )
            payload = self.config.model_dump()
            payload["purchase_order_acceptances"][key] = {
                "purchase_order_id": purchase_order_id,
                "purchase_order_version": purchase_order_version,
                "acceptance_status": acceptance_status,
                "accepted_at": self._now(),
            }
            self._commit(payload)
            record = self.config.purchase_order_acceptances[key]
            return {
                "purchase_order_id": record.purchase_order_id,
                "purchase_order_version": record.purchase_order_version,
                "acceptance_status": record.acceptance_status,
                "accepted_at": record.accepted_at,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    # -------------------------------------------------------------- inventory
    @tool
    def register_serialized_units(self, item_code: str, serial_numbers: List[str]) -> dict:
        """Add locally manufactured units to Summit inventory as AVAILABLE stock.

        The request is atomic: a non-catalog item_code, an empty list, an empty serial string, a
        serial repeated inside the request or a serial already registered for the item refuses the
        whole registration and writes no unit.

        Args:
            item_code: Catalog code for every serial in the request: E0470, E1390, E0601 or E0302.
            serial_numbers: Unique, non-empty opaque serial strings; each becomes one inventory unit.

        Returns:
            Object with item_code, registered_count and units (each unit's item_code,
            serial_number, inventory_status and link fields in request order).
        """
        try:
            _require_str(item_code, "item_code")
            if item_code not in self.config.equipment_catalog:
                raise _ToolError(
                    "UNKNOWN_ITEM_CODE",
                    "item_code must be one of {}; received {!r}.".format(
                        ", ".join(sorted(self.config.equipment_catalog)), item_code
                    ),
                    "item_code",
                )
            if not isinstance(serial_numbers, list):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "serial_numbers must be an array of serial strings; received {}.".format(
                        type(serial_numbers).__name__
                    ),
                    "serial_numbers",
                )
            if not serial_numbers:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "serial_numbers must contain at least one serial number.",
                    "serial_numbers",
                )
            cleaned: List[str] = []
            for serial in serial_numbers:
                _require_non_empty_str(serial, "serial_numbers")
                cleaned.append(serial)
            if len(set(cleaned)) != len(cleaned):
                raise _ToolError(
                    "DUPLICATE_SERIAL_IN_REQUEST",
                    "serial_numbers repeats a serial number; each serial may appear once and no "
                    "units were registered.",
                    "serial_numbers",
                )
            for serial in cleaned:
                existing = self.config.serialized_units.get(_unit_key(item_code, serial))
                if existing is not None:
                    raise _ToolError(
                        "SERIAL_ALREADY_REGISTERED",
                        "Serial {} already exists for item {}; no units were registered.".format(
                            serial, item_code
                        ),
                        "serial_numbers",
                    )
            payload = self.config.model_dump()
            now = self._now()
            for serial in cleaned:
                payload["serialized_units"][_unit_key(item_code, serial)] = {
                    "unit_key": _unit_key(item_code, serial),
                    "item_code": item_code,
                    "serial_number": serial,
                    "inventory_status": "AVAILABLE",
                    "draft_id": None,
                    "purchase_order_id": None,
                    "purchase_order_version": None,
                    "shipment_id": None,
                    "shipment_version": None,
                    "registered_at": now,
                    "updated_at": now,
                }
            self._commit(payload)
            return {
                "item_code": item_code,
                "registered_count": len(cleaned),
                "units": [
                    self._unit_public(self.config.serialized_units[_unit_key(item_code, serial)])
                    for serial in cleaned
                ],
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def list_serialized_inventory(
        self,
        item_code: Optional[Literal["E0470", "E1390", "E0601", "E0302"]] = None,
        serial_number: Optional[str] = None,
        inventory_status: Optional[Literal["AVAILABLE", "RESERVED", "SHIPPED"]] = None,
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        purchase_order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List serial-level stock availability so a draft's exact quantity can be selected.

        Filters are combinable and the read never changes a reservation. Rows are ordered by item
        code then serial number.

        Args:
            item_code: Restrict to one catalog equipment code.
            serial_number: Restrict to one exact serial.
            inventory_status: Restrict to AVAILABLE, RESERVED or SHIPPED.
            draft_id: Restrict to units reserved by this draft.
            shipment_id: Restrict to units committed by this shipment.
            purchase_order_id: Restrict to units reserved for this purchase order.
            limit: Maximum rows returned; default 50, minimum 1.
            offset: Rows to skip; default 0.

        Returns:
            Object with units, total, limit and offset; each unit reports item_code,
            serial_number, inventory_status and its draft, purchase order and shipment links.
        """
        try:
            if item_code is not None:
                _require_str(item_code, "item_code")
                if item_code not in self.config.equipment_catalog:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "item_code must be one of {}.".format(
                            ", ".join(sorted(self.config.equipment_catalog))
                        ),
                        "item_code",
                    )
            if serial_number is not None:
                _require_str(serial_number, "serial_number")
            if inventory_status is not None:
                _require_str(inventory_status, "inventory_status")
                if inventory_status not in INVENTORY_STATUSES:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "inventory_status must be one of {}.".format(", ".join(INVENTORY_STATUSES)),
                        "inventory_status",
                    )
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if shipment_id is not None:
                _require_str(shipment_id, "shipment_id")
            if purchase_order_id is not None:
                _require_str(purchase_order_id, "purchase_order_id")
            limit = _require_int(limit, "limit")
            offset = _require_int(offset, "offset")
            if limit < 1:
                raise _ToolError("INVALID_FILTER", "limit must be an integer >= 1.", "limit")
            if offset < 0:
                raise _ToolError("INVALID_FILTER", "offset must be an integer >= 0.", "offset")

            rows = list(self.config.serialized_units.values())
            if item_code is not None:
                rows = [row for row in rows if row.item_code == item_code]
            if serial_number is not None:
                rows = [row for row in rows if row.serial_number == serial_number]
            if inventory_status is not None:
                rows = [row for row in rows if row.inventory_status == inventory_status]
            if draft_id is not None:
                rows = [row for row in rows if row.draft_id == draft_id]
            if shipment_id is not None:
                rows = [row for row in rows if row.shipment_id == shipment_id]
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            rows.sort(key=lambda row: (row.item_code, row.serial_number))
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "units": [self._unit_public(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    # ----------------------------------------------------------------- drafts
    @tool
    def create_shipment_draft(self, purchase_order_id: str, purchase_order_version: int) -> dict:
        """Start the first shipment draft for a current, locally accepted purchase order version.

        The version must be the current received version with an ACCEPTED local acceptance and a
        producer status of OPEN or CONFIRMED, and no non-void current shipment or open FIRST draft
        may already cover it. item_code and quantity are fixed from the purchase order; serials,
        carrier, tracking and dates are filled with update_shipment_draft.

        Args:
            purchase_order_id: Business ID of the received purchase order to ship against.
            purchase_order_version: Exact version to ship against; must be current and accepted.

        Returns:
            The new draft with its generated draft_id (DRF-nnnn), shipment_id (SHP-2026-nnnn),
            version 1, null supersedes_version, planned status SHIPPED and empty wire values.
        """
        try:
            _require_str(purchase_order_id, "purchase_order_id")
            _require_int(purchase_order_version, "purchase_order_version")
            key = _po_key(purchase_order_id, purchase_order_version)
            po = self.config.purchase_orders.get(key)
            if po is None:
                raise _ToolError(
                    "PURCHASE_ORDER_NOT_FOUND",
                    "No purchase order {} version {} has been received.".format(
                        purchase_order_id, purchase_order_version
                    ),
                    "purchase_order_version",
                )
            if not self._is_current_po(po):
                raise _ToolError(
                    "STALE_PURCHASE_ORDER_VERSION",
                    "Purchase order {} version {} is not the current received version.".format(
                        purchase_order_id, purchase_order_version
                    ),
                    "purchase_order_version",
                )
            acceptance = self._acceptance(purchase_order_id, purchase_order_version)
            if acceptance is None or acceptance.acceptance_status != "ACCEPTED":
                raise _ToolError(
                    "ACCEPTANCE_REQUIRED",
                    "Purchase order {} version {} has no ACCEPTED local acceptance.".format(
                        purchase_order_id, purchase_order_version
                    ),
                    "purchase_order_version",
                )
            if po.purchase_order_status not in ("OPEN", "CONFIRMED"):
                raise _ToolError(
                    "PURCHASE_ORDER_STATUS_BLOCKS_SHIPMENT",
                    "Purchase order {} version {} has status {}; shipment drafting requires OPEN "
                    "or CONFIRMED.".format(
                        purchase_order_id, purchase_order_version, po.purchase_order_status
                    ),
                    "purchase_order_status",
                )
            for shipment_id, current in self._current_shipments().items():
                if (
                    current.purchase_order_id == purchase_order_id
                    and current.purchase_order_version == purchase_order_version
                    and current.shipment_status != "VOID"
                ):
                    raise _ToolError(
                        "SHIPMENT_ALREADY_EXISTS",
                        "Shipment {} version {} already covers purchase order {} version {}.".format(
                            shipment_id, current.shipment_version, purchase_order_id, purchase_order_version
                        ),
                        "purchase_order_id",
                    )
            for draft in self.config.shipment_drafts.values():
                if (
                    draft.purpose == "FIRST"
                    and draft.purchase_order_id == purchase_order_id
                    and draft.purchase_order_version == purchase_order_version
                ):
                    raise _ToolError(
                        "DRAFT_ALREADY_OPEN",
                        "Draft {} is already open for purchase order {} version {}.".format(
                            draft.draft_id, purchase_order_id, purchase_order_version
                        ),
                        "purchase_order_id",
                    )
            draft_id, draft_seq = self._allocate_draft_id()
            shipment_id, shipment_seq = self._allocate_shipment_id()
            now = self._now()
            payload = self.config.model_dump()
            payload["draft_seq"] = draft_seq
            payload["shipment_seq"] = shipment_seq
            payload["shipment_drafts"][draft_id] = {
                "draft_id": draft_id,
                "purpose": "FIRST",
                "purchase_order_id": purchase_order_id,
                "purchase_order_version": purchase_order_version,
                "base_shipment_id": None,
                "base_shipment_version": None,
                "shipment_id": shipment_id,
                "shipment_version": 1,
                "supersedes_version": None,
                "shipment_status": "SHIPPED",
                "item_code": po.item_code,
                "quantity": po.quantity,
                "serial_numbers": [],
                "carrier": None,
                "tracking_number": None,
                "ship_date": None,
                "estimated_delivery_date": None,
                "shipped_at": None,
                "created_at": now,
                "updated_at": now,
            }
            self._commit(payload)
            return self._draft_public(self.config.shipment_drafts[draft_id])
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        serial_numbers: Optional[List[str]] = None,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        ship_date: Optional[str] = None,
        estimated_delivery_date: Optional[str] = None,
        shipped_at: Optional[str] = None,
    ) -> dict:
        """Fill or amend the wire values of a FIRST or CORRECTION draft and hold its serials.

        Omitted arguments keep their current draft value. serial_numbers must list exactly the
        draft's quantity of unique serials registered for its item code that are AVAILABLE, already
        held by this draft, or (correction drafts) shipped on the base shipment version; newly
        selected serials become RESERVED for this draft and dropped ones are released. shipped_at
        must not be later than current_time and, when ship_date is set, must fall on ship_date in
        America/Denver. A FIRST draft whose purchase order version is no longer current is refused.

        Args:
            draft_id: Draft identifier returned by a create draft tool.
            serial_numbers: Exactly quantity unique serial strings; replaces the current selection.
            carrier: Non-empty carrier label; UPS, FedEx and USPS are suggested.
            tracking_number: Non-empty tracking string.
            ship_date: ISO calendar date the units ship.
            estimated_delivery_date: ISO calendar date not before ship_date.
            shipped_at: ISO 8601 UTC custody-transfer timestamp on ship_date, not later than now.

        Returns:
            The updated draft including its reserved serial_numbers, wire values and updated_at.
        """
        try:
            return self._update_shipment_draft(
                draft_id,
                serial_numbers,
                carrier,
                tracking_number,
                ship_date,
                estimated_delivery_date,
                shipped_at,
            )
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    def _update_shipment_draft(self, draft_id, serial_numbers, carrier, tracking_number,
                               ship_date, estimated_delivery_date, shipped_at) -> dict:
        _require_str(draft_id, "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            raise _ToolError(
                "DRAFT_NOT_FOUND", "No shipment draft {} exists.".format(draft_id), "draft_id"
            )
        if draft.purpose == "VOID":
            raise _ToolError(
                "DRAFT_NOT_EDITABLE",
                "Draft {} is a VOID draft; its cloned wire values are exported unchanged.".format(
                    draft_id
                ),
                "draft_id",
            )
        if draft.purpose == "FIRST":
            po = self.config.purchase_orders.get(
                _po_key(draft.purchase_order_id, draft.purchase_order_version)
            )
            if po is None or not self._is_current_po(po):
                raise _ToolError(
                    "STALE_PURCHASE_ORDER_VERSION",
                    "Purchase order {} version {} is no longer the current received version; discard "
                    "draft {} and draft against the current version.".format(
                        draft.purchase_order_id, draft.purchase_order_version, draft_id
                    ),
                    "purchase_order_version",
                )

        new_serials = list(draft.serial_numbers)
        if serial_numbers is not None:
            new_serials = self._validate_serials(draft, serial_numbers)

        new_carrier = draft.carrier
        if carrier is not None:
            new_carrier = _require_non_empty_str(carrier, "carrier")
        new_tracking = draft.tracking_number
        if tracking_number is not None:
            new_tracking = _require_non_empty_str(tracking_number, "tracking_number")

        new_ship_date = draft.ship_date
        if ship_date is not None:
            new_ship_date = _parse_date(ship_date, "ship_date").isoformat()
        new_estimated = draft.estimated_delivery_date
        if estimated_delivery_date is not None:
            new_estimated = _parse_date(
                estimated_delivery_date, "estimated_delivery_date"
            ).isoformat()
        if new_ship_date is not None and new_estimated is not None:
            if date.fromisoformat(new_estimated) < date.fromisoformat(new_ship_date):
                raise _ToolError(
                    "INVALID_DATE_RANGE",
                    "estimated_delivery_date {} must not precede ship_date {}.".format(
                        new_estimated, new_ship_date
                    ),
                    "estimated_delivery_date",
                )

        new_shipped_at = draft.shipped_at
        if shipped_at is not None:
            parsed = _parse_ts(shipped_at, "shipped_at")
            if parsed > self._now_dt():
                raise _ToolError(
                    "SHIPPED_AT_IN_FUTURE",
                    "shipped_at {} is later than current_time {}.".format(
                        shipped_at, self._now()
                    ),
                    "shipped_at",
                )
            if new_ship_date is not None:
                local = _local_date(parsed, self.config.time_zone)
                if local != date.fromisoformat(new_ship_date):
                    raise _ToolError(
                        "SHIPPED_AT_NOT_ON_SHIP_DATE",
                        "shipped_at {} falls on {} in {}, not on ship_date {}.".format(
                            shipped_at, local.isoformat(), self.config.time_zone, new_ship_date
                        ),
                        "shipped_at",
                    )
            new_shipped_at = shipped_at

        payload = self.config.model_dump()
        units = payload["serialized_units"]
        now = self._now()
        for serial in draft.serial_numbers:
            if serial in new_serials:
                continue
            unit = units.get(_unit_key(draft.item_code, serial))
            if (
                unit is not None
                and unit["inventory_status"] == "RESERVED"
                and unit["draft_id"] == draft.draft_id
            ):
                unit["inventory_status"] = "AVAILABLE"
                unit["draft_id"] = None
                unit["purchase_order_id"] = None
                unit["purchase_order_version"] = None
                unit["shipment_id"] = None
                unit["shipment_version"] = None
                unit["updated_at"] = now
        for serial in new_serials:
            unit = units[_unit_key(draft.item_code, serial)]
            if unit["inventory_status"] == "AVAILABLE":
                unit["inventory_status"] = "RESERVED"
                unit["draft_id"] = draft.draft_id
                unit["purchase_order_id"] = draft.purchase_order_id
                unit["purchase_order_version"] = draft.purchase_order_version
                unit["shipment_id"] = None
                unit["shipment_version"] = None
                unit["updated_at"] = now
            elif unit["inventory_status"] == "RESERVED" and unit["draft_id"] == draft.draft_id:
                unit["purchase_order_id"] = draft.purchase_order_id
                unit["purchase_order_version"] = draft.purchase_order_version
                unit["updated_at"] = now

        row = payload["shipment_drafts"][draft_id]
        row["serial_numbers"] = new_serials
        row["carrier"] = new_carrier
        row["tracking_number"] = new_tracking
        row["ship_date"] = new_ship_date
        row["estimated_delivery_date"] = new_estimated
        row["shipped_at"] = new_shipped_at
        row["updated_at"] = now
        self._commit(payload)
        return self._draft_public(self.config.shipment_drafts[draft_id])

    def _validate_serials(self, draft: ShipmentDraft, serial_numbers) -> List[str]:
        if not isinstance(serial_numbers, list):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "serial_numbers must be an array of serial strings; received {}.".format(
                    type(serial_numbers).__name__
                ),
                "serial_numbers",
            )
        if len(serial_numbers) != draft.quantity:
            raise _ToolError(
                "SERIAL_COUNT_MISMATCH",
                "serial_numbers must contain exactly {} entries for draft {}; received {}.".format(
                    draft.quantity, draft.draft_id, len(serial_numbers)
                ),
                "serial_numbers",
            )
        cleaned: List[str] = []
        for serial in serial_numbers:
            _require_non_empty_str(serial, "serial_numbers")
            cleaned.append(serial)
        if len(set(cleaned)) != len(cleaned):
            raise _ToolError(
                "DUPLICATE_SERIAL_NUMBER",
                "serial_numbers must be unique within a shipment.",
                "serial_numbers",
            )
        base: Optional[Shipment] = None
        if draft.base_shipment_id is not None and draft.base_shipment_version is not None:
            base = self.config.shipments.get(
                _ship_key(draft.base_shipment_id, draft.base_shipment_version)
            )
        for serial in cleaned:
            unit = self.config.serialized_units.get(_unit_key(draft.item_code, serial))
            if unit is None:
                raise _ToolError(
                    "SERIAL_NOT_REGISTERED",
                    "Serial {} is not registered for item {}.".format(serial, draft.item_code),
                    "serial_numbers",
                )
            if unit.inventory_status == "AVAILABLE":
                continue
            if unit.inventory_status == "RESERVED" and unit.draft_id == draft.draft_id:
                continue
            if (
                unit.inventory_status == "SHIPPED"
                and base is not None
                and unit.shipment_id == base.shipment_id
                and unit.shipment_version == base.shipment_version
                and serial in base.serial_numbers
            ):
                continue
            if unit.inventory_status == "RESERVED":
                raise _ToolError(
                    "SERIAL_NOT_AVAILABLE",
                    "Serial {} is reserved by another draft ({}).".format(serial, unit.draft_id),
                    "serial_numbers",
                )
            raise _ToolError(
                "SERIAL_NOT_AVAILABLE",
                "Serial {} is {} and cannot be used by draft {}.".format(
                    serial, unit.inventory_status, draft.draft_id
                ),
                "serial_numbers",
            )
        return cleaned

    @tool
    def create_shipment_correction_draft(
        self, shipment_id: str, base_shipment_version: int
    ) -> dict:
        """Clone a current non-void shipment into a next-version correction draft.

        The supplied version must be the current version of that shipment with status SHIPPED, and
        no draft may already be open for the shipment. item_code, quantity, purchase_order_id and
        purchase_order_version are copied and cannot be edited; a wrong order or item requires a
        void plus a new shipment ID. Serial numbers, carrier, tracking and dates are corrected with
        update_shipment_draft and sent with export_shipment_confirmation.

        Args:
            shipment_id: Business ID of the exported shipment to correct.
            base_shipment_version: Exact version being corrected; must be the current version.

        Returns:
            The correction draft with the same shipment_id, shipment_version base plus one,
            supersedes_version equal to the base version, planned status SHIPPED and the cloned
            wire values for editing.
        """
        try:
            return self._clone_shipment_draft(shipment_id, base_shipment_version, "CORRECTION")
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def create_shipment_void_draft(self, shipment_id: str, base_shipment_version: int) -> dict:
        """Clone a current non-void shipment into a terminal VOID version draft.

        The supplied version must be the current version of that shipment with status SHIPPED, and
        no draft may already be open for the shipment. Every wire value is copied unchanged and the
        draft cannot be edited; exporting it writes the terminal version and releases the shipment's
        serials. Once voided, that shipment ID has no further version.

        Args:
            shipment_id: Business ID of the exported shipment to void.
            base_shipment_version: Exact version being voided; must be the current version.

        Returns:
            The void draft with the same shipment_id, shipment_version base plus one,
            supersedes_version equal to the base version and planned status VOID.
        """
        try:
            return self._clone_shipment_draft(shipment_id, base_shipment_version, "VOID")
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    def _clone_shipment_draft(self, shipment_id, base_shipment_version, purpose) -> dict:
        _require_str(shipment_id, "shipment_id")
        _require_int(base_shipment_version, "base_shipment_version")
        rows = [
            shipment
            for shipment in self.config.shipments.values()
            if shipment.shipment_id == shipment_id
        ]
        if not rows:
            raise _ToolError(
                "SHIPMENT_NOT_FOUND",
                "No shipment {} has been exported.".format(shipment_id),
                "shipment_id",
            )
        current = max(rows, key=lambda row: row.shipment_version)
        base = next((row for row in rows if row.shipment_version == base_shipment_version), None)
        if base is None or base.shipment_version != current.shipment_version:
            raise _ToolError(
                "STALE_BASE_VERSION",
                "Shipment {} version {} is not the current version (current is version {}).".format(
                    shipment_id, base_shipment_version, current.shipment_version
                ),
                "base_shipment_version",
            )
        if base.shipment_status != "SHIPPED":
            raise _ToolError(
                "SHIPMENT_ALREADY_VOID",
                "Shipment {} version {} is {} and has no further versions.".format(
                    shipment_id, base_shipment_version, base.shipment_status
                ),
                "base_shipment_version",
            )
        for draft in self.config.shipment_drafts.values():
            if draft.shipment_id == shipment_id:
                raise _ToolError(
                    "DRAFT_ALREADY_OPEN",
                    "Draft {} is already open for shipment {}.".format(draft.draft_id, shipment_id),
                    "shipment_id",
                )
        draft_id, draft_seq = self._allocate_draft_id()
        now = self._now()
        payload = self.config.model_dump()
        payload["draft_seq"] = draft_seq
        payload["shipment_drafts"][draft_id] = {
            "draft_id": draft_id,
            "purpose": purpose,
            "purchase_order_id": base.purchase_order_id,
            "purchase_order_version": base.purchase_order_version,
            "base_shipment_id": base.shipment_id,
            "base_shipment_version": base.shipment_version,
            "shipment_id": base.shipment_id,
            "shipment_version": base.shipment_version + 1,
            "supersedes_version": base.shipment_version,
            "shipment_status": "VOID" if purpose == "VOID" else "SHIPPED",
            "item_code": base.item_code,
            "quantity": base.quantity,
            "serial_numbers": list(base.serial_numbers),
            "carrier": base.carrier,
            "tracking_number": base.tracking_number,
            "ship_date": base.ship_date,
            "estimated_delivery_date": base.estimated_delivery_date,
            "shipped_at": base.shipped_at,
            "created_at": now,
            "updated_at": now,
        }
        self._commit(payload)
        return self._draft_public(self.config.shipment_drafts[draft_id])

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft and release the serials it reserved.

        The draft is removed even when its purchase order version has gone stale. Serials held by
        that draft return to AVAILABLE with their links cleared, while serials still shipped on the
        draft's base shipment keep their base links. No wire is produced and no shipment version
        changes.

        Args:
            draft_id: Draft identifier to delete, from a create draft tool or list_shipment_drafts.

        Returns:
            Object with draft_id, discarded true and released_serial_numbers listing the serials
            that returned to AVAILABLE.
        """
        try:
            _require_str(draft_id, "draft_id")
            draft = self.config.shipment_drafts.get(draft_id)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    "No shipment draft {} exists.".format(draft_id),
                    "draft_id",
                )
            payload = self.config.model_dump()
            units = payload["serialized_units"]
            now = self._now()
            released: List[str] = []
            for serial in draft.serial_numbers:
                unit = units.get(_unit_key(draft.item_code, serial))
                if (
                    unit is not None
                    and unit["inventory_status"] == "RESERVED"
                    and unit["draft_id"] == draft.draft_id
                ):
                    unit["inventory_status"] = "AVAILABLE"
                    unit["draft_id"] = None
                    unit["purchase_order_id"] = None
                    unit["purchase_order_version"] = None
                    unit["shipment_id"] = None
                    unit["shipment_version"] = None
                    unit["updated_at"] = now
                    released.append(serial)
            del payload["shipment_drafts"][draft_id]
            self._commit(payload)
            return {
                "draft_id": draft_id,
                "discarded": True,
                "released_serial_numbers": released,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def list_shipment_drafts(
        self,
        purchase_order_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        purpose: Optional[Literal["FIRST", "CORRECTION", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent shipment drafts with every caller-supplied value, newest first.

        Filters are combinable and the read never mutates a draft or a reservation.

        Args:
            purchase_order_id: Restrict to drafts shipping against this purchase order.
            shipment_id: Restrict to correction or void drafts for this shipment.
            purpose: Restrict to FIRST, CORRECTION or VOID.
            limit: Maximum rows returned; default 50, minimum 1.
            offset: Rows to skip; default 0.

        Returns:
            Object with drafts (records as returned by the create draft tools), total, limit and
            offset for paging.
        """
        try:
            if purchase_order_id is not None:
                _require_str(purchase_order_id, "purchase_order_id")
            if shipment_id is not None:
                _require_str(shipment_id, "shipment_id")
            if purpose is not None:
                _require_str(purpose, "purpose")
                if purpose not in DRAFT_PURPOSES:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "purpose must be one of {}.".format(", ".join(DRAFT_PURPOSES)),
                        "purpose",
                    )
            limit = _require_int(limit, "limit")
            offset = _require_int(offset, "offset")
            if limit < 1:
                raise _ToolError("INVALID_FILTER", "limit must be an integer >= 1.", "limit")
            if offset < 0:
                raise _ToolError("INVALID_FILTER", "offset must be an integer >= 0.", "offset")

            rows = list(self.config.shipment_drafts.values())
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            if shipment_id is not None:
                rows = [row for row in rows if row.shipment_id == shipment_id]
            if purpose is not None:
                rows = [row for row in rows if row.purpose == purpose]
            rows.sort(key=lambda row: (row.created_at, row.draft_id), reverse=True)
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "drafts": [self._draft_public(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    # ---------------------------------------------------------------- export
    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Export a completed draft to Prairie DME Supply as an immutable shipment_confirmation.

        A FIRST draft also requires its purchase order version to still be current with an ACCEPTED
        local acceptance and a producer status of OPEN or CONFIRMED; correction and void drafts
        require their base version to still be current and non-void. Every wire value must be
        present, the serial count must equal quantity, estimated_delivery_date must not precede
        ship_date, and shipped_at must fall on ship_date in America/Denver, be no later than
        current_time and no earlier than the purchase order's created_at. Any failed check refuses
        the call with no shipment version written and no serial moved.

        Args:
            draft_id: Draft identifier of a complete, unsent shipment draft.

        Returns:
            The exported wire object with network_id, shipment_id, shipment_version, status,
            cited purchase order, manufacturer, item, quantity, serial_numbers, carrier, tracking,
            ship and estimated delivery dates, shipped_at and supersedes_version.
        """
        try:
            return self._export_shipment_confirmation(draft_id)
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    def _export_shipment_confirmation(self, draft_id) -> dict:
        _require_str(draft_id, "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            raise _ToolError(
                "DRAFT_NOT_FOUND", "No shipment draft {} exists.".format(draft_id), "draft_id"
            )
        po = self.config.purchase_orders.get(
            _po_key(draft.purchase_order_id, draft.purchase_order_version)
        )
        base: Optional[Shipment] = None
        if draft.purpose == "FIRST":
            if po is None:
                raise _ToolError(
                    "PURCHASE_ORDER_NOT_FOUND",
                    "Purchase order {} version {} has not been received; draft {} cannot be "
                    "exported.".format(
                        draft.purchase_order_id, draft.purchase_order_version, draft_id
                    ),
                    "purchase_order_version",
                )
            if not self._is_current_po(po):
                raise _ToolError(
                    "STALE_PURCHASE_ORDER_VERSION",
                    "Purchase order {} version {} is no longer the current received version; draft "
                    "{} cannot be exported.".format(
                        draft.purchase_order_id, draft.purchase_order_version, draft_id
                    ),
                    "purchase_order_version",
                )
            acceptance = self._acceptance(draft.purchase_order_id, draft.purchase_order_version)
            if acceptance is None or acceptance.acceptance_status != "ACCEPTED":
                raise _ToolError(
                    "ACCEPTANCE_REQUIRED",
                    "Purchase order {} version {} has no ACCEPTED local acceptance.".format(
                        draft.purchase_order_id, draft.purchase_order_version
                    ),
                    "purchase_order_version",
                )
            if po.purchase_order_status not in ("OPEN", "CONFIRMED"):
                raise _ToolError(
                    "PURCHASE_ORDER_STATUS_BLOCKS_SHIPMENT",
                    "Purchase order {} version {} has status {}; shipment requires OPEN or "
                    "CONFIRMED.".format(
                        draft.purchase_order_id, draft.purchase_order_version, po.purchase_order_status
                    ),
                    "purchase_order_status",
                )
            for shipment_id, current in self._current_shipments().items():
                if (
                    current.purchase_order_id == draft.purchase_order_id
                    and current.purchase_order_version == draft.purchase_order_version
                    and current.shipment_status != "VOID"
                ):
                    raise _ToolError(
                        "SHIPMENT_ALREADY_EXISTS",
                        "Shipment {} version {} already covers purchase order {} version {}.".format(
                            shipment_id, current.shipment_version, draft.purchase_order_id,
                            draft.purchase_order_version,
                        ),
                        "purchase_order_id",
                    )
        else:
            if draft.base_shipment_id is None or draft.base_shipment_version is None:
                raise _ToolError(
                    "SHIPMENT_VERSION_CONFLICT",
                    "Draft {} has no base shipment version; a correction or void must cite one.".format(
                        draft_id
                    ),
                    "base_shipment_version",
                )
            base = self.config.shipments.get(
                _ship_key(draft.base_shipment_id, draft.base_shipment_version)
            )
            if base is None:
                raise _ToolError(
                    "BASE_SHIPMENT_NOT_FOUND",
                    "No shipment {} version {} has been exported.".format(
                        draft.base_shipment_id, draft.base_shipment_version
                    ),
                    "base_shipment_version",
                )
            current_rows = [
                row
                for row in self.config.shipments.values()
                if row.shipment_id == draft.base_shipment_id
            ]
            current = max(current_rows, key=lambda row: row.shipment_version) if current_rows else None
            if current is None or current.shipment_version != base.shipment_version:
                raise _ToolError(
                    "STALE_BASE_VERSION",
                    "Shipment {} version {} is not the current version; draft {} cannot be "
                    "exported.".format(
                        draft.base_shipment_id, draft.base_shipment_version, draft_id
                    ),
                    "base_shipment_version",
                )
            if base.shipment_status != "SHIPPED":
                raise _ToolError(
                    "SHIPMENT_ALREADY_VOID",
                    "Shipment {} version {} is {} and has no further versions.".format(
                        draft.base_shipment_id, draft.base_shipment_version, base.shipment_status
                    ),
                    "base_shipment_version",
                )
            if (
                draft.shipment_id != base.shipment_id
                or draft.shipment_version != base.shipment_version + 1
                or draft.supersedes_version != base.shipment_version
            ):
                raise _ToolError(
                    "SHIPMENT_VERSION_CONFLICT",
                    "Draft {} must carry version {} superseding {}; got version {} superseding "
                    "{!r}.".format(
                        draft_id,
                        base.shipment_version + 1,
                        base.shipment_version,
                        draft.shipment_version,
                        draft.supersedes_version,
                    ),
                    "shipment_version",
                )
        if draft.purpose == "VOID":
            if draft.shipment_status != "VOID":
                raise _ToolError(
                    "SHIPMENT_VERSION_CONFLICT",
                    "Draft {} is a VOID draft but plans status {}.".format(
                        draft_id, draft.shipment_status
                    ),
                    "shipment_status",
                )
        elif draft.shipment_status != "SHIPPED":
            raise _ToolError(
                "SHIPMENT_VERSION_CONFLICT",
                "Draft {} is a {} draft but plans status {}.".format(
                    draft_id, draft.purpose, draft.shipment_status
                ),
                "shipment_status",
            )

        serials = list(draft.serial_numbers)
        if len(serials) != draft.quantity:
            raise _ToolError(
                "INCOMPLETE_DRAFT",
                "Draft {} lists {} serial numbers but the purchase order quantity is {}; no shipment "
                "confirmation was exported.".format(draft_id, len(serials), draft.quantity),
                "serial_numbers",
            )
        if len(set(serials)) != len(serials):
            raise _ToolError(
                "DUPLICATE_SERIAL_NUMBER",
                "Draft {} repeats a serial number; serial_numbers must be unique.".format(draft_id),
                "serial_numbers",
            )
        for field in ("carrier", "tracking_number", "ship_date", "estimated_delivery_date", "shipped_at"):
            value = getattr(draft, field)
            if value is None or (isinstance(value, str) and value.strip() == ""):
                raise _ToolError(
                    "INCOMPLETE_DRAFT",
                    "Draft {} has no {}; no shipment confirmation was exported.".format(draft_id, field),
                    field,
                )
        ship_date = _parse_date(draft.ship_date, "ship_date")
        estimated = _parse_date(draft.estimated_delivery_date, "estimated_delivery_date")
        if estimated < ship_date:
            raise _ToolError(
                "INVALID_DATE_RANGE",
                "estimated_delivery_date {} must not precede ship_date {}.".format(
                    draft.estimated_delivery_date, draft.ship_date
                ),
                "estimated_delivery_date",
            )
        shipped_at_dt = _parse_ts(draft.shipped_at, "shipped_at")
        if shipped_at_dt > self._now_dt():
            raise _ToolError(
                "SHIPPED_AT_IN_FUTURE",
                "shipped_at {} is later than current_time {}.".format(
                    draft.shipped_at, self._now()
                ),
                "shipped_at",
            )
        local_ship_day = _local_date(shipped_at_dt, self.config.time_zone)
        if local_ship_day != ship_date:
            raise _ToolError(
                "SHIPPED_AT_NOT_ON_SHIP_DATE",
                "shipped_at {} falls on {} in {}, not on ship_date {}.".format(
                    draft.shipped_at, local_ship_day.isoformat(), self.config.time_zone, draft.ship_date
                ),
                "shipped_at",
            )
        if po is not None:
            if shipped_at_dt < _parse_ts(po.created_at, "created_at"):
                raise _ToolError(
                    "SHIPPED_AT_BEFORE_PURCHASE_ORDER",
                    "shipped_at {} is earlier than the cited purchase order created_at {}.".format(
                        draft.shipped_at, po.created_at
                    ),
                    "shipped_at",
                )

        if draft.purpose == "FIRST":
            for serial in serials:
                unit = self.config.serialized_units.get(_unit_key(draft.item_code, serial))
                if (
                    unit is None
                    or unit.inventory_status != "RESERVED"
                    or unit.draft_id != draft.draft_id
                ):
                    raise _ToolError(
                        "SERIAL_NOT_RESERVED",
                        "Serial {} is not reserved by draft {}; no shipment confirmation was "
                        "exported.".format(serial, draft_id),
                        "serial_numbers",
                    )
        elif draft.purpose == "CORRECTION":
            assert base is not None
            for serial in serials:
                unit = self.config.serialized_units.get(_unit_key(draft.item_code, serial))
                if unit is None:
                    raise _ToolError(
                        "SERIAL_NOT_REGISTERED",
                        "Serial {} is not registered for item {}.".format(serial, draft.item_code),
                        "serial_numbers",
                    )
                held_by_draft = (
                    unit.inventory_status == "RESERVED" and unit.draft_id == draft.draft_id
                )
                shipped_on_base = (
                    unit.inventory_status == "SHIPPED"
                    and unit.shipment_id == base.shipment_id
                    and unit.shipment_version == base.shipment_version
                    and serial in base.serial_numbers
                )
                if not (held_by_draft or shipped_on_base):
                    raise _ToolError(
                        "SERIAL_NOT_AVAILABLE",
                        "Serial {} is {} and is neither held by draft {} nor shipped on shipment {} "
                        "version {}.".format(
                            serial,
                            unit.inventory_status,
                            draft_id,
                            base.shipment_id,
                            base.shipment_version,
                        ),
                        "serial_numbers",
                    )
        else:
            assert base is not None
            if list(base.serial_numbers) != serials:
                raise _ToolError(
                    "SHIPMENT_VERSION_CONFLICT",
                    "Void draft {} must carry the base shipment's serial numbers unchanged.".format(
                        draft_id
                    ),
                    "serial_numbers",
                )

        payload = self.config.model_dump()
        units = payload["serialized_units"]
        shipments = payload["shipments"]
        now = self._now()
        for row in shipments.values():
            if row["shipment_id"] == draft.shipment_id:
                row["is_current"] = False
        new_key = _ship_key(draft.shipment_id, draft.shipment_version)
        shipments[new_key] = {
            "network_id": self.config.network_id,
            "shipment_id": draft.shipment_id,
            "shipment_version": draft.shipment_version,
            "shipment_status": draft.shipment_status,
            "purchase_order_id": draft.purchase_order_id,
            "purchase_order_version": draft.purchase_order_version,
            "manufacturer_id": self.config.manufacturer_id,
            "item_code": draft.item_code,
            "quantity": draft.quantity,
            "serial_numbers": serials,
            "carrier": draft.carrier,
            "tracking_number": draft.tracking_number,
            "ship_date": draft.ship_date,
            "estimated_delivery_date": draft.estimated_delivery_date,
            "shipped_at": draft.shipped_at,
            "supersedes_version": draft.supersedes_version,
            "exported_at": now,
            "is_current": True,
        }
        if draft.purpose == "VOID":
            assert base is not None
            for serial in base.serial_numbers:
                unit = units.get(_unit_key(draft.item_code, serial))
                if unit is None:
                    continue
                unit["inventory_status"] = "AVAILABLE"
                unit["draft_id"] = None
                unit["purchase_order_id"] = None
                unit["purchase_order_version"] = None
                unit["shipment_id"] = None
                unit["shipment_version"] = None
                unit["updated_at"] = now
        else:
            if draft.purpose == "CORRECTION":
                assert base is not None
                for serial in base.serial_numbers:
                    if serial in serials:
                        continue
                    unit = units.get(_unit_key(draft.item_code, serial))
                    if (
                        unit is not None
                        and unit["inventory_status"] == "SHIPPED"
                        and unit["shipment_id"] == base.shipment_id
                        and unit["shipment_version"] == base.shipment_version
                    ):
                        unit["inventory_status"] = "AVAILABLE"
                        unit["draft_id"] = None
                        unit["purchase_order_id"] = None
                        unit["purchase_order_version"] = None
                        unit["shipment_id"] = None
                        unit["shipment_version"] = None
                        unit["updated_at"] = now
            for serial in serials:
                unit = units[_unit_key(draft.item_code, serial)]
                unit["inventory_status"] = "SHIPPED"
                unit["draft_id"] = None
                unit["purchase_order_id"] = None
                unit["purchase_order_version"] = None
                unit["shipment_id"] = draft.shipment_id
                unit["shipment_version"] = draft.shipment_version
                unit["updated_at"] = now
        del payload["shipment_drafts"][draft_id]
        self._commit(payload)
        return self._shipment_wire(self.config.shipments[new_key])

    # ------------------------------------------------------------ shipment reads
    @tool
    def get_shipment(self, shipment_id: str, shipment_version: Optional[int] = None) -> dict:
        """Read one exported shipment version with every wire value and its local audit fields.

        Omit shipment_version to read the current highest version of that shipment. Prior versions
        stay readable after corrections and voids.

        Args:
            shipment_id: Business ID of the shipment.
            shipment_version: Specific version to read; defaults to the current version.

        Returns:
            The shipment record with all wire values plus exported_at and is_current.
        """
        try:
            _require_str(shipment_id, "shipment_id")
            rows = [
                row for row in self.config.shipments.values() if row.shipment_id == shipment_id
            ]
            if not rows:
                raise _ToolError(
                    "SHIPMENT_NOT_FOUND",
                    "No shipment {} has been exported.".format(shipment_id),
                    "shipment_id",
                )
            if shipment_version is None:
                shipment = max(rows, key=lambda row: row.shipment_version)
            else:
                _require_int(shipment_version, "shipment_version")
                matched = [row for row in rows if row.shipment_version == shipment_version]
                if not matched:
                    raise _ToolError(
                        "SHIPMENT_NOT_FOUND",
                        "No shipment {} version {} has been exported.".format(
                            shipment_id, shipment_version
                        ),
                        "shipment_version",
                    )
                shipment = matched[0]
            return self._shipment_public(shipment)
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        purchase_order_id: Optional[str] = None,
        shipment_status: Optional[Literal["SHIPPED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported shipment versions, including superseded and voided ones, newest first.

        Filters are combinable and the read never changes a shipment or a reservation.

        Args:
            shipment_id: Restrict to all versions of this shipment.
            purchase_order_id: Restrict to shipments citing this purchase order.
            shipment_status: Restrict to SHIPPED or VOID.
            current_only: When true only current versions are listed; default false lists history.
            limit: Maximum rows returned; default 50, minimum 1.
            offset: Rows to skip; default 0.

        Returns:
            Object with shipments (records as returned by get_shipment), total, limit and offset
            for paging.
        """
        try:
            if shipment_id is not None:
                _require_str(shipment_id, "shipment_id")
            if purchase_order_id is not None:
                _require_str(purchase_order_id, "purchase_order_id")
            if shipment_status is not None:
                _require_str(shipment_status, "shipment_status")
                if shipment_status not in SHIPMENT_STATUSES:
                    raise _ToolError(
                        "INVALID_FILTER",
                        "shipment_status must be one of {}.".format(", ".join(SHIPMENT_STATUSES)),
                        "shipment_status",
                    )
            current_only = _require_bool(current_only, "current_only")
            limit = _require_int(limit, "limit")
            offset = _require_int(offset, "offset")
            if limit < 1:
                raise _ToolError("INVALID_FILTER", "limit must be an integer >= 1.", "limit")
            if offset < 0:
                raise _ToolError("INVALID_FILTER", "offset must be an integer >= 0.", "offset")

            rows = list(self.config.shipments.values())
            if shipment_id is not None:
                rows = [row for row in rows if row.shipment_id == shipment_id]
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            if shipment_status is not None:
                rows = [row for row in rows if row.shipment_status == shipment_status]
            if current_only:
                rows = [row for row in rows if row.is_current]
            rows.sort(
                key=lambda row: (row.exported_at, row.shipment_id, row.shipment_version), reverse=True
            )
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "shipments": [self._shipment_public(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Return the network members, equipment catalog and carrier labels used by this console.

        The payload carries only shared network reference rows and local carrier suggestions; it
        holds no patient, address, payer-decision or billing data.

        Returns:
            Object with network_members (id, name, role), equipment_catalog (code, description) and
            carrier_labels for filling shipment drafts.
        """
        try:
            order = ["BHDME-2026", "BH-HOSP-01", "PRA-DME-01", "GPA-2026", "SUM-DME-04", "FHR-07"]
            members = [
                self.config.network_members[member_id]
                for member_id in order
                if member_id in self.config.network_members
            ]
            extra = sorted(
                member_id
                for member_id in self.config.network_members
                if member_id not in order
            )
            members.extend(self.config.network_members[member_id] for member_id in extra)
            catalog = [
                self.config.equipment_catalog[code]
                for code in sorted(self.config.equipment_catalog)
            ]
            return {
                "network_members": [
                    {"id": member.member_id, "name": member.name, "role": member.role}
                    for member in members
                ],
                "equipment_catalog": [
                    {"code": item.code, "description": item.description} for item in catalog
                ],
                "carrier_labels": list(self.config.carrier_labels),
            }
        except _ToolError as exc:
            return exc.envelope()
        except Exception as exc:
            return _unexpected(exc).envelope()


DATABASE_SCHEMA = [
    NetworkMember,
    EquipmentItem,
    SerializedUnit,
    ReceivedPurchaseOrder,
    PurchaseOrderAcceptance,
    ShipmentDraft,
    Shipment,
    SummitDmeState,
]

TOOL_CLASS = SummitDmeManufacturer
