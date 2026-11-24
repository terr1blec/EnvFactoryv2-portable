"""Summit Auto Parts parts-counter environment for the RochesterCollision network.

Summit Auto Parts imports versioned part orders from NorthStarCollision, reserves and issues
its own Rochester stock, prepares shipment drafts, and exports immutable versioned shipment
confirmations with carrier, tracking and estimated-delivery data. Corrections after export use
a new version of the same shipment_id.
"""

import copy
import math
from datetime import date, datetime, time as clock_time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Refusals and argument / wire parsing helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Raised inside a write attempt to abort it without touching live state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_FIELD", f"{field} must be a string, got {type(value).__name__}.", field)
    return value


def _require_nonempty_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD", f"{field} must be an integer, got {type(value).__name__}.", field)
    return value


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_FIELD", f"{field} must be a number, got {type(value).__name__}.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_FIELD", f"{field} must be a finite number.", field)
    return number


def _parse_utc_instant(value: str) -> datetime:
    """Parse an ISO 8601 UTC timestamp (trailing Z or +00:00)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be an ISO 8601 UTC timestamp string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("is not an ISO 8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("must carry a UTC offset (for example a trailing Z)")
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("must be UTC, not a local offset")
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD calendar date string")
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError("must be a date-only YYYY-MM-DD value without a time or offset")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError("is not a valid calendar date")


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (nth - 1))


def _us_central_offset(instant: datetime) -> timedelta:
    """Fallback US Central offset when the tz database is unavailable."""
    start = datetime.combine(_nth_sunday(instant.year, 3, 2), clock_time(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(instant.year, 11, 1), clock_time(7, 0), tzinfo=timezone.utc)
    if start <= instant < end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _chicago_date(instant: datetime) -> date:
    """America/Chicago calendar date of a UTC instant."""
    try:
        from zoneinfo import ZoneInfo

        return instant.astimezone(ZoneInfo("America/Chicago")).date()
    except Exception:
        return (instant + _us_central_offset(instant)).date()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class OrderLineItem(BaseModel):
    """One ordered line of a received part-order version."""

    line_number: int = Field(..., ge=1, description="Line key inside this order version.")
    part_number: str = Field(..., description="Part number as ordered by the shop.")
    description: str = Field(..., description="Part description exactly as ordered.")
    quantity: int = Field(..., ge=1, description="Ordered quantity in whole units.")
    unit: Literal["each", "set"] = Field(..., description="Unit of measure: each or set.")
    unit_price: float = Field(..., ge=0, description="Agreed unit price in USD.")


class PartOrderVersion(BaseModel):
    """Immutable received copy of one NorthStarCollision part-order wire version."""

    version_key: str = Field(..., description="Local key order_id#order_version for this version.")
    order_id: str = Field(..., description="Stable part-order identifier across all versions.")
    order_version: int = Field(..., ge=1, description="Positive version counter; highest is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise order_version - 1."
    )
    claim_id: str = Field(..., description="Claim identifier carried as sent; fixed across versions.")
    estimate_id: str = Field(..., description="Referenced estimate identifier carried as sent.")
    estimate_version: int = Field(..., description="Referenced estimate version carried as sent.")
    shop_id: str = Field(..., description="Repair shop identifier carried as sent; shared value SHOP-001.")
    ship_to: str = Field(..., description="Delivery string exactly as sent; never normalized.")
    line_items: List[OrderLineItem] = Field(default_factory=list, description="Ordered lines; at least one.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal USD.")
    ordered_at: str = Field(..., description="ISO 8601 UTC order event time with Z; fixed across versions.")
    status: Literal["ORDERED", "CANCELLED"] = Field(..., description="ORDERED or CANCELLED as sent.")


class LineProjection(BaseModel):
    """Local fulfilment projection for one current order line."""

    line_number: int = Field(..., ge=1, description="Current order line key.")
    part_number: str = Field(..., description="Part number of the current order line.")
    unit: Literal["each", "set"] = Field(..., description="Unit of measure of the current order line.")
    ordered_quantity: int = Field(..., ge=0, description="Ordered quantity in the current version.")
    reserved_quantity: int = Field(..., ge=0, description="Unshipped units reserved for this line.")
    shipped_quantity: int = Field(..., ge=0, description="Units shipped by current shipment versions.")
    remaining_quantity: int = Field(..., ge=0, description="Ordered minus shipped.")
    shortage_quantity: int = Field(..., ge=0, description="Remaining units not covered by reservation or stock.")


class PartOrder(BaseModel):
    """Local aggregate for one order_id: current version, hold flag and line projections."""

    order_id: str = Field(..., description="Stable order identifier.")
    current_order_version: int = Field(..., ge=1, description="Highest stored order version.")
    current_status: Literal["ORDERED", "CANCELLED"] = Field(..., description="Status of the current version.")
    claim_id: str = Field(..., description="Claim identifier of the current version.")
    reinstatement_hold: bool = Field(
        default=False, description="True when an ORDERED version followed a CANCELLED one."
    )
    line_projections: List[LineProjection] = Field(
        default_factory=list, description="Current fulfilment projections per order line."
    )


class StockItem(BaseModel):
    """Summit-owned stock for one part number at the Rochester counter."""

    part_number: str = Field(..., description="Unique stock part identifier.")
    description: str = Field(..., description="Local stock description.")
    unit: Literal["each", "set"] = Field(..., description="Unit of measure: each or set.")
    bin: str = Field(..., description="Counter bin location.")
    on_hand: int = Field(..., ge=0, description="Physical units at the location.")
    reserved: int = Field(..., ge=0, description="Units allocated to open order lines.")
    available: int = Field(..., ge=0, description="Computed on_hand minus reserved.")


class StockMovement(BaseModel):
    """Internal audit record of one stock movement; never part of any wire."""

    movement_id: str = Field(..., description="Local movement identifier.")
    movement_type: Literal["RESERVE", "RELEASE", "ISSUE", "RETURN"] = Field(
        ..., description="RESERVE, RELEASE, ISSUE or RETURN."
    )
    part_number: str = Field(..., description="Stock part affected.")
    quantity: int = Field(..., ge=1, description="Positive movement quantity.")
    order_id: Optional[str] = Field(default=None, description="Related part order, when applicable.")
    order_line_number: Optional[int] = Field(default=None, description="Related order line, when applicable.")
    shipment_id: Optional[str] = Field(default=None, description="Related shipment, when applicable.")
    occurred_at: str = Field(..., description="ISO 8601 UTC time of the local movement.")
    reason: str = Field(..., description="Local audit reason such as reservation or shipment.")


class Shipment(BaseModel):
    """Local aggregate for one shipment_id."""

    shipment_id: str = Field(..., description="Stable shipment identifier across versions.")
    order_id: str = Field(..., description="Fulfilled part order identifier; fixed across versions.")
    claim_id: str = Field(..., description="Claim identifier copied from the order; fixed across versions.")
    fulfilled_order_version: int = Field(..., ge=1, description="Order version used at first export.")
    current_shipment_version: int = Field(..., ge=1, description="Highest exported shipment version.")
    status: Literal["SHIPPED"] = Field(default="SHIPPED", description="Shipment confirmations are SHIPPED.")


class ShipmentLineItem(BaseModel):
    """One shipped line of a shipment confirmation version."""

    line_number: int = Field(..., ge=1, description="Order line key fulfilled by this shipment line.")
    part_number: str = Field(..., description="Part number shipped; must match the order line.")
    quantity_shipped: int = Field(..., ge=1, description="Quantity in this shipment, not cumulative.")
    unit: Literal["each", "set"] = Field(..., description="Unit of measure; must match the order line.")


class ShipmentConfirmationVersion(BaseModel):
    """Immutable exported shipment confirmation wire version."""

    version_key: str = Field(..., description="Local key shipment_id#shipment_version.")
    shipment_id: str = Field(..., description="Stable shipment identifier across versions.")
    shipment_version: int = Field(..., ge=1, description="Positive version counter; highest is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise shipment_version - 1."
    )
    order_id: str = Field(..., description="Part order being fulfilled.")
    claim_id: str = Field(..., description="Claim identifier copied from the order.")
    carrier: str = Field(..., description="Non-empty carrier display string; not a closed enum.")
    tracking_number: str = Field(..., description="Non-empty carrier tracking number.")
    shipped_at: str = Field(..., description="ISO 8601 UTC shipment event time; fixed across versions.")
    estimated_delivery_date: str = Field(..., description="Date-only America/Chicago delivery estimate.")
    line_items: List[ShipmentLineItem] = Field(default_factory=list, description="Shipped lines; at least one.")
    status: Literal["SHIPPED"] = Field(default="SHIPPED", description="Shipment confirmations are SHIPPED.")


class ShipmentDraft(BaseModel):
    """Local unsent shipment or correction prepared before export."""

    draft_id: str = Field(..., description="Local draft identifier.")
    shipment_id: str = Field(..., description="Shipment identifier to be used on export.")
    order_id: str = Field(..., description="Order being fulfilled.")
    order_version: int = Field(..., ge=1, description="Local order version checked on export; not a wire field.")
    intended_shipment_version: int = Field(..., ge=1, description="Version to assign on export.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Null for a new shipment; current shipment version for a correction."
    )
    draft_state: Literal["OPEN", "EXPORTED", "DISCARDED"] = Field(default="OPEN", description="Draft lifecycle state.")
    carrier: Optional[str] = Field(default=None, description="Carrier display string, or null before preparation.")
    tracking_number: Optional[str] = Field(default=None, description="Tracking number, or null before preparation.")
    shipped_at: Optional[str] = Field(default=None, description="ISO 8601 UTC shipment time; locked for corrections.")
    estimated_delivery_date: Optional[str] = Field(default=None, description="Date-only delivery estimate.")
    line_items: List[ShipmentLineItem] = Field(default_factory=list, description="Intended shipment lines.")


class Carrier(BaseModel):
    """Lookup entry for a common carrier display name."""

    carrier: str = Field(..., description="Carrier display name such as UPS, FedEx or USPS.")


class CustomerShop(BaseModel):
    """Reference row for a customer shop and its default ship-to address."""

    shop_id: str = Field(..., description="Shop identifier; shared value SHOP-001.")
    name: str = Field(..., description="Shop name, for example NorthStarCollision.")
    default_ship_to: str = Field(..., description="Convenience address; never used to replace the order's ship_to.")


def _default_stock_items() -> Dict[str, StockItem]:
    rows = [
        ("FO-1042", "Front bumper cover", "each", "A-12", 6, 0),
        ("FO-1045", "Front bumper bracket", "each", "A-13", 4, 0),
        ("FD-2210", "Right headlamp assembly", "each", "B-04", 2, 0),
        ("CH-3301", "Left fender liner", "each", "B-05", 3, 0),
        ("SET-BRK-01", "Brake caliper set", "set", "C-02", 1, 0),
    ]
    return {
        part: StockItem(
            part_number=part,
            description=description,
            unit=unit,
            bin=bin_code,
            on_hand=on_hand,
            reserved=reserved,
            available=on_hand - reserved,
        )
        for part, description, unit, bin_code, on_hand, reserved in rows
    }


def _default_carriers() -> Dict[str, Carrier]:
    return {name: Carrier(carrier=name) for name in ("UPS", "FedEx", "USPS")}


def _default_customer_shops() -> Dict[str, CustomerShop]:
    return {
        "SHOP-001": CustomerShop(
            shop_id="SHOP-001",
            name="NorthStarCollision",
            default_ship_to="NorthStarCollision, 1200 7th St NW, Rochester, MN 55901",
        )
    }


class SummitAutoPartsState(BaseModel):
    """Complete Summit Auto Parts counter state."""

    current_time: str = Field(
        default="2026-04-15T13:00:00+00:00",
        description="Current instant as an ISO 8601 timestamp; owned by the runtime clock.",
    )
    part_order_versions: Dict[str, PartOrderVersion] = Field(
        default_factory=dict, description="Received part-order wire versions keyed by order_id#order_version."
    )
    part_orders: Dict[str, PartOrder] = Field(
        default_factory=dict, description="Local part-order aggregates keyed by order_id."
    )
    stock_items: Dict[str, StockItem] = Field(
        default_factory=_default_stock_items, description="Rochester stock rows keyed by part_number."
    )
    stock_movements: Dict[str, StockMovement] = Field(
        default_factory=dict, description="Local stock movement audit trail keyed by movement_id."
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict, description="Shipment aggregates keyed by shipment_id."
    )
    shipment_versions: Dict[str, ShipmentConfirmationVersion] = Field(
        default_factory=dict, description="Exported shipment wire versions keyed by shipment_id#shipment_version."
    )
    shipment_drafts: Dict[str, ShipmentDraft] = Field(
        default_factory=dict, description="Local shipment and correction drafts keyed by draft_id."
    )
    carriers: Dict[str, Carrier] = Field(
        default_factory=_default_carriers, description="Carrier lookup rows keyed by carrier name."
    )
    customer_shops: Dict[str, CustomerShop] = Field(
        default_factory=_default_customer_shops, description="Customer shop reference rows keyed by shop_id."
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued local shipment draft sequence number.")
    shipment_seq: int = Field(default=0, ge=0, description="Last issued shipment identifier sequence number.")
    movement_seq: int = Field(default=0, ge=0, description="Last issued stock movement sequence number.")


DATABASE_SCHEMA = [
    OrderLineItem,
    PartOrderVersion,
    LineProjection,
    PartOrder,
    StockItem,
    StockMovement,
    Shipment,
    ShipmentLineItem,
    ShipmentConfirmationVersion,
    ShipmentDraft,
    Carrier,
    CustomerShop,
    SummitAutoPartsState,
]


# ---------------------------------------------------------------------------
# Wire serializers and pure state helpers
# ---------------------------------------------------------------------------


def _order_wire(version: PartOrderVersion) -> dict:
    return {
        "order_id": version.order_id,
        "order_version": version.order_version,
        "predecessor_version": version.predecessor_version,
        "claim_id": version.claim_id,
        "estimate_id": version.estimate_id,
        "estimate_version": version.estimate_version,
        "shop_id": version.shop_id,
        "ship_to": version.ship_to,
        "line_items": [
            {
                "line_number": line.line_number,
                "part_number": line.part_number,
                "description": line.description,
                "quantity": line.quantity,
                "unit": line.unit,
                "unit_price": line.unit_price,
            }
            for line in version.line_items
        ],
        "currency": version.currency,
        "ordered_at": version.ordered_at,
        "status": version.status,
    }


def _shipment_line_dict(line: ShipmentLineItem) -> dict:
    return {
        "line_number": line.line_number,
        "part_number": line.part_number,
        "quantity_shipped": line.quantity_shipped,
        "unit": line.unit,
    }


def _shipment_wire(version: ShipmentConfirmationVersion) -> dict:
    return {
        "shipment_id": version.shipment_id,
        "shipment_version": version.shipment_version,
        "predecessor_version": version.predecessor_version,
        "order_id": version.order_id,
        "claim_id": version.claim_id,
        "carrier": version.carrier,
        "tracking_number": version.tracking_number,
        "shipped_at": version.shipped_at,
        "estimated_delivery_date": version.estimated_delivery_date,
        "line_items": [_shipment_line_dict(line) for line in version.line_items],
        "status": version.status,
    }


def _draft_dict(draft: ShipmentDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "shipment_id": draft.shipment_id,
        "order_id": draft.order_id,
        "order_version": draft.order_version,
        "intended_shipment_version": draft.intended_shipment_version,
        "predecessor_version": draft.predecessor_version,
        "draft_state": draft.draft_state,
        "carrier": draft.carrier,
        "tracking_number": draft.tracking_number,
        "shipped_at": draft.shipped_at,
        "estimated_delivery_date": draft.estimated_delivery_date,
        "line_items": [_shipment_line_dict(line) for line in draft.line_items],
    }


def _projection_dict(projection: LineProjection) -> dict:
    return {
        "line_number": projection.line_number,
        "part_number": projection.part_number,
        "unit": projection.unit,
        "ordered_quantity": projection.ordered_quantity,
        "reserved_quantity": projection.reserved_quantity,
        "shipped_quantity": projection.shipped_quantity,
        "remaining_quantity": projection.remaining_quantity,
        "shortage_quantity": projection.shortage_quantity,
    }


def _stock_dict(item: StockItem) -> dict:
    return {
        "part_number": item.part_number,
        "description": item.description,
        "unit": item.unit,
        "bin": item.bin,
        "on_hand": item.on_hand,
        "reserved": item.reserved,
        "available": item.on_hand - item.reserved,
    }


def _order_versions(state: SummitAutoPartsState, order_id: str) -> List[PartOrderVersion]:
    versions = [v for v in state.part_order_versions.values() if v.order_id == order_id]
    return sorted(versions, key=lambda v: v.order_version)


def _current_order_version(state: SummitAutoPartsState, order_id: str) -> Optional[PartOrderVersion]:
    versions = _order_versions(state, order_id)
    return versions[-1] if versions else None


def _current_shipment_version(state: SummitAutoPartsState, shipment_id: str) -> Optional[ShipmentConfirmationVersion]:
    versions = [v for v in state.shipment_versions.values() if v.shipment_id == shipment_id]
    if not versions:
        return None
    return max(versions, key=lambda v: v.shipment_version)


def _shipped_by_line_excluding(state: SummitAutoPartsState, order_id: str, exclude_shipment_id: Optional[str]) -> Dict[int, int]:
    totals: Dict[int, int] = {}
    for shipment_id, shipment in state.shipments.items():
        if shipment.order_id != order_id or shipment_id == exclude_shipment_id:
            continue
        current = _current_shipment_version(state, shipment_id)
        if current is None:
            continue
        for line in current.line_items:
            totals[line.line_number] = totals.get(line.line_number, 0) + line.quantity_shipped
    return totals


def _shipped_by_line(state: SummitAutoPartsState, order_id: str) -> Dict[int, int]:
    return _shipped_by_line_excluding(state, order_id, None)


def _project_lines(state: SummitAutoPartsState, order_id: str) -> List[LineProjection]:
    """Single helper for every reservation / shipped / remaining / shortage figure."""
    aggregate = state.part_orders.get(order_id)
    current = _current_order_version(state, order_id)
    if aggregate is None or current is None:
        return []
    shipped = _shipped_by_line(state, order_id)
    stored_reserved = {p.line_number: p.reserved_quantity for p in aggregate.line_projections}
    projections: List[LineProjection] = []
    for line in current.line_items:
        ordered = line.quantity
        shipped_qty = shipped.get(line.line_number, 0)
        remaining = max(0, ordered - shipped_qty)
        reserved = stored_reserved.get(line.line_number, 0)
        item = state.stock_items.get(line.part_number)
        available = (item.on_hand - item.reserved) if item is not None else 0
        shortage = max(0, remaining - reserved - available)
        projections.append(
            LineProjection(
                line_number=line.line_number,
                part_number=line.part_number,
                unit=line.unit,
                ordered_quantity=ordered,
                reserved_quantity=reserved,
                shipped_quantity=shipped_qty,
                remaining_quantity=remaining,
                shortage_quantity=shortage,
            )
        )
    return projections


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/stock_items",
        "/carriers",
        "/customer_shops",
        "/part_order_versions",
        "/part_orders",
        "/shipments",
        "/shipment_versions",
        "/shipment_drafts",
        "/stock_movements",
    ],
    "advance": [],
    "protected": [
        "/part_order_versions/*/order_id",
        "/part_order_versions/*/order_version",
        "/part_order_versions/*/claim_id",
        "/part_order_versions/*/ordered_at",
        "/shipment_versions/*/shipment_id",
        "/shipment_versions/*/shipment_version",
        "/shipment_versions/*/order_id",
        "/shipment_versions/*/claim_id",
        "/shipment_versions/*/shipped_at",
    ],
    "collections": {
        "/part_order_versions": {"key": "version_key"},
        "/part_orders": {"key": "order_id"},
        "/stock_items": {"key": "part_number"},
        "/stock_movements": {"key": "movement_id", "counter": "/movement_seq", "counter_prefix": "MOV-2026-"},
        "/shipments": {"key": "shipment_id", "counter": "/shipment_seq", "counter_prefix": "SHP-2026-"},
        "/shipment_versions": {"key": "version_key"},
        "/shipment_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DFT-2026-"},
        "/carriers": {"key": "carrier"},
        "/customer_shops": {"key": "shop_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check Summit-local record links and derived quantities that Seed could break."""
    versions = after.get("part_order_versions") or {}
    orders = after.get("part_orders") or {}
    shipments = after.get("shipments") or {}
    shipment_versions = after.get("shipment_versions") or {}
    drafts = after.get("shipment_drafts") or {}
    stock = after.get("stock_items") or {}

    for key, version in versions.items():
        order_id = version.get("order_id")
        number = version.get("order_version")
        if key != f"{order_id}#{number}":
            raise ValueError(
                f"part_order_versions['{key}'] must be keyed '{order_id}#{number}' "
                f"(order_id#order_version); store each wire version under that key."
            )
        predecessor = version.get("predecessor_version")
        if number == 1:
            if predecessor is not None:
                raise ValueError(
                    f"part_order_versions['{key}'].predecessor_version must be null for version 1, "
                    f"got {predecessor}."
                )
        elif predecessor != number - 1:
            raise ValueError(
                f"part_order_versions['{key}'].predecessor_version must be {number - 1} for version "
                f"{number}, got {predecessor}."
            )

    for order_id, aggregate in orders.items():
        if aggregate.get("order_id") != order_id:
            raise ValueError(f"part_orders['{order_id}'].order_id must be '{order_id}'.")
        number = aggregate.get("current_order_version")
        version_key = f"{order_id}#{number}"
        if version_key not in versions:
            raise ValueError(
                f"part_orders['{order_id}'].current_order_version {number} has no stored part order "
                f"version '{version_key}'; store the order version before the aggregate."
            )
        if versions[version_key].get("claim_id") != aggregate.get("claim_id"):
            raise ValueError(
                f"part_orders['{order_id}'].claim_id {aggregate.get('claim_id')!r} must equal claim_id "
                f"{versions[version_key].get('claim_id')!r} of current version '{version_key}'."
            )
        for projection in aggregate.get("line_projections") or []:
            ordered = projection.get("ordered_quantity", 0)
            reserved = projection.get("reserved_quantity", 0)
            shipped = projection.get("shipped_quantity", 0)
            remaining = projection.get("remaining_quantity", 0)
            if remaining != ordered - shipped:
                raise ValueError(
                    f"part_orders['{order_id}'] line {projection.get('line_number')}: remaining_quantity "
                    f"must equal ordered_quantity {ordered} minus shipped_quantity {shipped}, got {remaining}."
                )
            if reserved + shipped > ordered:
                raise ValueError(
                    f"part_orders['{order_id}'] line {projection.get('line_number')}: reserved_quantity "
                    f"{reserved} plus shipped_quantity {shipped} exceeds ordered_quantity {ordered}."
                )

    for shipment_id, aggregate in shipments.items():
        if aggregate.get("shipment_id") != shipment_id:
            raise ValueError(f"shipments['{shipment_id}'].shipment_id must be '{shipment_id}'.")
        number = aggregate.get("current_shipment_version")
        version_key = f"{shipment_id}#{number}"
        if version_key not in shipment_versions:
            raise ValueError(
                f"shipments['{shipment_id}'].current_shipment_version {number} has no stored shipment "
                f"version '{version_key}'."
            )
        stored = shipment_versions[version_key]
        if stored.get("order_id") != aggregate.get("order_id") or stored.get("claim_id") != aggregate.get("claim_id"):
            raise ValueError(
                f"shipments['{shipment_id}'] order_id/claim_id must match current version '{version_key}' "
                f"({stored.get('order_id')!r}/{stored.get('claim_id')!r})."
            )

    for key, version in shipment_versions.items():
        shipment_id = version.get("shipment_id")
        number = version.get("shipment_version")
        if key != f"{shipment_id}#{number}":
            raise ValueError(
                f"shipment_versions['{key}'] must be keyed '{shipment_id}#{number}' "
                f"(shipment_id#shipment_version)."
            )
        predecessor = version.get("predecessor_version")
        if number == 1:
            if predecessor is not None:
                raise ValueError(
                    f"shipment_versions['{key}'].predecessor_version must be null for version 1, "
                    f"got {predecessor}."
                )
        elif predecessor != number - 1:
            raise ValueError(
                f"shipment_versions['{key}'].predecessor_version must be {number - 1} for version "
                f"{number}, got {predecessor}."
            )
        order_id = version.get("order_id")
        matching = [v for v in versions.values() if v.get("order_id") == order_id]
        if not matching:
            raise ValueError(
                f"shipment_versions['{key}'].order_id '{order_id}' has no stored part order version; "
                f"import the part order before exporting a shipment for it."
            )
        if not any(v.get("claim_id") == version.get("claim_id") for v in matching):
            raise ValueError(
                f"shipment_versions['{key}'].claim_id {version.get('claim_id')!r} must match the claim_id "
                f"of part order '{order_id}'."
            )

    for draft_id, draft in drafts.items():
        if draft.get("draft_id") != draft_id:
            raise ValueError(f"shipment_drafts['{draft_id}'].draft_id must be '{draft_id}'.")
        if draft.get("predecessor_version") is not None and draft.get("shipment_id") not in shipments:
            raise ValueError(
                f"shipment_drafts['{draft_id}'] corrects shipment '{draft.get('shipment_id')}', which is "
                f"not stored; export the shipment before preparing a correction."
            )

    for part_number, item in stock.items():
        if item.get("part_number") != part_number:
            raise ValueError(f"stock_items['{part_number}'].part_number must be '{part_number}'.")
        on_hand = item.get("on_hand", 0)
        reserved = item.get("reserved", 0)
        if reserved > on_hand:
            raise ValueError(
                f"stock_items['{part_number}'].reserved {reserved} must not exceed on_hand {on_hand}."
            )
        if item.get("available", 0) != on_hand - reserved:
            raise ValueError(
                f"stock_items['{part_number}'].available must equal on_hand {on_hand} minus reserved "
                f"{reserved} = {on_hand - reserved}, got {item.get('available')}."
            )


def advance(state: dict, new_time: str) -> dict:
    """Advance the runtime clock; Summit has no time-driven local transitions."""
    updated = copy.deepcopy(state)
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class SummitAutoParts:
    """Summit Auto Parts parts-counter desk."""

    def __init__(self, config: dict) -> None:
        self.config = SummitAutoPartsState(**config)

    # -- internal helpers ---------------------------------------------------

    def _record_movement(
        self,
        state: SummitAutoPartsState,
        movement_type: str,
        part_number: str,
        quantity: int,
        order_id: Optional[str],
        line_number: Optional[int],
        shipment_id: Optional[str],
        reason: str,
    ) -> None:
        seq = state.movement_seq
        while True:
            seq += 1
            movement_id = f"MOV-2026-{seq:04d}"
            if movement_id not in state.stock_movements:
                break
        state.movement_seq = seq
        state.stock_movements[movement_id] = StockMovement(
            movement_id=movement_id,
            movement_type=movement_type,
            part_number=part_number,
            quantity=quantity,
            order_id=order_id,
            order_line_number=line_number,
            shipment_id=shipment_id,
            occurred_at=state.current_time,
            reason=reason,
        )

    def _allocate_draft_id(self, state: SummitAutoPartsState) -> str:
        seq = state.draft_seq
        while True:
            seq += 1
            candidate = f"DFT-2026-{seq:04d}"
            if candidate not in state.shipment_drafts:
                state.draft_seq = seq
                return candidate

    def _allocate_shipment_id(self, state: SummitAutoPartsState) -> str:
        taken = set(state.shipments)
        taken.update(version.shipment_id for version in state.shipment_versions.values())
        taken.update(draft.shipment_id for draft in state.shipment_drafts.values())
        seq = state.shipment_seq
        while True:
            seq += 1
            candidate = f"SHP-2026-{seq:04d}"
            if candidate not in taken:
                state.shipment_seq = seq
                return candidate

    def _bump_projection_reserved(self, aggregate: PartOrder, line_number: int, delta: int) -> None:
        for projection in aggregate.line_projections:
            if projection.line_number == line_number:
                projection.reserved_quantity = max(0, projection.reserved_quantity + delta)
                return

    def _refresh_order(self, state: SummitAutoPartsState, order_id: str) -> None:
        aggregate = state.part_orders.get(order_id)
        if aggregate is None:
            return
        aggregate.line_projections = _project_lines(state, order_id)

    def _promote_order_version(
        self,
        state: SummitAutoPartsState,
        order_id: str,
        version: int,
        status: str,
        claim_id: str,
        prior: Optional[PartOrderVersion],
    ) -> None:
        aggregate = state.part_orders.get(order_id)
        if aggregate is not None:
            for projection in aggregate.line_projections:
                if projection.reserved_quantity <= 0:
                    continue
                item = state.stock_items.get(projection.part_number)
                if item is not None:
                    item.reserved = max(0, item.reserved - projection.reserved_quantity)
                    item.available = item.on_hand - item.reserved
                self._record_movement(
                    state,
                    "RELEASE",
                    projection.part_number,
                    projection.reserved_quantity,
                    order_id,
                    projection.line_number,
                    None,
                    "order_version_superseded",
                )
        hold = bool(aggregate.reinstatement_hold) if aggregate is not None else False
        if status == "ORDERED" and prior is not None and prior.status == "CANCELLED":
            hold = True
        current = _current_order_version(state, order_id)
        if aggregate is None:
            aggregate = PartOrder(
                order_id=order_id,
                current_order_version=version,
                current_status=status,
                claim_id=claim_id,
                reinstatement_hold=hold,
                line_projections=[],
            )
            state.part_orders[order_id] = aggregate
        else:
            aggregate.current_order_version = version
            aggregate.current_status = status
            aggregate.claim_id = claim_id
            aggregate.reinstatement_hold = hold
        aggregate.line_projections = [
            LineProjection(
                line_number=line.line_number,
                part_number=line.part_number,
                unit=line.unit,
                ordered_quantity=line.quantity,
                reserved_quantity=0,
                shipped_quantity=0,
                remaining_quantity=line.quantity,
                shortage_quantity=0,
            )
            for line in (current.line_items if current is not None else [])
        ]
        self._refresh_order(state, order_id)

    def _parse_shipment_lines(self, value) -> List[ShipmentLineItem]:
        if not isinstance(value, list) or not value:
            raise _Refusal(
                "INVALID_SHIPMENT_LINE",
                "line_items must be a non-empty array of shipment line objects.",
                "line_items",
            )
        parsed: List[ShipmentLineItem] = []
        seen: List[int] = []
        for index, raw in enumerate(value):
            if not isinstance(raw, dict):
                raise _Refusal(
                    "INVALID_SHIPMENT_LINE",
                    f"line_items[{index}] must be an object with line_number, part_number, quantity_shipped and unit.",
                    "line_items",
                )
            expected = {"line_number", "part_number", "quantity_shipped", "unit"}
            if set(raw.keys()) != expected:
                raise _Refusal(
                    "INVALID_SHIPMENT_LINE",
                    f"line_items[{index}] must contain exactly line_number, part_number, quantity_shipped "
                    f"and unit; got {sorted(raw.keys())}.",
                    "line_items",
                )
            line_number = _require_int(raw["line_number"], "line_number")
            part_number = _require_nonempty_str(raw["part_number"], "part_number")
            quantity = _require_int(raw["quantity_shipped"], "quantity_shipped")
            unit = _require_str(raw["unit"], "unit")
            if line_number < 1:
                raise _Refusal("INVALID_SHIPMENT_LINE", f"line_items[{index}].line_number must be >= 1.", "line_items")
            if quantity < 1:
                raise _Refusal(
                    "INVALID_SHIPMENT_LINE",
                    f"line_items[{index}].quantity_shipped must be >= 1, got {quantity}.",
                    "line_items",
                )
            if unit not in ("each", "set"):
                raise _Refusal(
                    "INVALID_SHIPMENT_LINE",
                    f"line_items[{index}].unit must be 'each' or 'set', got {unit!r}.",
                    "line_items",
                )
            if line_number in seen:
                raise _Refusal(
                    "INVALID_SHIPMENT_LINE",
                    f"line_items contains line_number {line_number} more than once.",
                    "line_items",
                )
            seen.append(line_number)
            parsed.append(
                ShipmentLineItem(
                    line_number=line_number,
                    part_number=part_number,
                    quantity_shipped=quantity,
                    unit=unit,
                )
            )
        return parsed

    # -- shared handoff: import a part order --------------------------------

    @tool
    def import_part_order(
        self,
        order_id: str,
        order_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        shop_id: str,
        ship_to: str,
        line_items: list,
        currency: Literal["USD"],
        ordered_at: str,
        status: Literal["ORDERED", "CANCELLED"],
    ) -> dict:
        """Import one versioned part order from NorthStarCollision.

        Stores the wire values verbatim as an immutable version of order_id; the highest
        order_version becomes current and releases any unshipped reservation. Duplicate and
        conflicting versions are refused without writing, and an ORDERED version that follows a
        CANCELLED one is kept under reinstatement_hold.

        Args:
            order_id: Stable part-order identifier; fixed across versions.
            order_version: Positive version counter for this order_id.
            predecessor_version: Null only for version 1, otherwise order_version - 1.
            claim_id: Claim identifier carried as sent; fixed across versions.
            estimate_id: Referenced estimate identifier carried as sent.
            estimate_version: Referenced estimate version carried as sent.
            shop_id: Repair shop identifier; shared value SHOP-001.
            ship_to: Delivery address string, stored exactly as sent.
            line_items: Array of objects with line_number, part_number, description, quantity, unit (each or set) and unit_price in USD.
            currency: Literal USD.
            ordered_at: ISO 8601 UTC order timestamp ending in Z; must not be after the current time.
            status: ORDERED or CANCELLED.

        Returns:
            The stored part-order wire record with every wire field, or an error object with a code
            such as DUPLICATE_PART_ORDER_VERSION, CONFLICTING_PART_ORDER_VERSION or
            PREDECESSOR_VERSION_MISMATCH when nothing was written.
        """
        try:
            state = self.config.model_copy(deep=True)
            oid = _require_nonempty_str(order_id, "order_id")
            version = _require_int(order_version, "order_version")
            if version < 1:
                raise _Refusal("INVALID_ORDER_VERSION", f"order_version must be >= 1, got {version}.", "order_version")
            predecessor = predecessor_version
            if predecessor is not None:
                predecessor = _require_int(predecessor, "predecessor_version")
            if version == 1 and predecessor is not None:
                raise _Refusal(
                    "PREDECESSOR_VERSION_MISMATCH",
                    f"order {oid} version 1 must have predecessor_version null, got {predecessor}.",
                    "predecessor_version",
                )
            if version > 1 and predecessor != version - 1:
                raise _Refusal(
                    "PREDECESSOR_VERSION_MISMATCH",
                    f"order {oid} version {version} must have predecessor_version {version - 1}, got {predecessor}.",
                    "predecessor_version",
                )
            cid = _require_nonempty_str(claim_id, "claim_id")
            eid = _require_nonempty_str(estimate_id, "estimate_id")
            ever = _require_int(estimate_version, "estimate_version")
            sid = _require_nonempty_str(shop_id, "shop_id")
            destination = _require_nonempty_str(ship_to, "ship_to")
            cur = _require_str(currency, "currency")
            if cur != "USD":
                raise _Refusal("INVALID_CURRENCY", f"currency must be 'USD', got {cur!r}.", "currency")
            status_value = _require_str(status, "status")
            if status_value not in ("ORDERED", "CANCELLED"):
                raise _Refusal(
                    "INVALID_ORDER_STATUS",
                    f"status must be ORDERED or CANCELLED, got {status_value!r}.",
                    "status",
                )
            ordered_text = _require_nonempty_str(ordered_at, "ordered_at")
            try:
                ordered_dt = _parse_utc_instant(ordered_text)
            except ValueError as exc:
                raise _Refusal("INVALID_ORDERED_AT", f"ordered_at {ordered_text!r} {exc}.", "ordered_at")
            now = _parse_utc_instant(state.current_time)
            if ordered_dt > now:
                raise _Refusal(
                    "ORDERED_AT_IN_FUTURE",
                    f"ordered_at {ordered_text} is after the current time {state.current_time}.",
                    "ordered_at",
                )
            if not isinstance(line_items, list) or not line_items:
                raise _Refusal(
                    "INVALID_LINE_ITEMS",
                    "line_items must be a non-empty array of order line objects.",
                    "line_items",
                )
            parsed_lines: List[OrderLineItem] = []
            line_numbers: List[int] = []
            for index, raw in enumerate(line_items):
                if not isinstance(raw, dict):
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items[{index}] must be an object with line_number, part_number, description, "
                        f"quantity, unit and unit_price.",
                        "line_items",
                    )
                expected = {"line_number", "part_number", "description", "quantity", "unit", "unit_price"}
                if set(raw.keys()) != expected:
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items[{index}] must contain exactly line_number, part_number, description, "
                        f"quantity, unit and unit_price; got {sorted(raw.keys())}.",
                        "line_items",
                    )
                line_number = _require_int(raw["line_number"], "line_number")
                part_number = _require_nonempty_str(raw["part_number"], "part_number")
                description = _require_str(raw["description"], "description")
                quantity = _require_int(raw["quantity"], "quantity")
                unit = _require_str(raw["unit"], "unit")
                unit_price = _require_number(raw["unit_price"], "unit_price")
                if line_number < 1:
                    raise _Refusal("INVALID_LINE_ITEMS", f"line_items[{index}].line_number must be >= 1.", "line_items")
                if quantity < 1:
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items[{index}].quantity must be >= 1, got {quantity}.",
                        "line_items",
                    )
                if unit not in ("each", "set"):
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items[{index}].unit must be 'each' or 'set', got {unit!r}.",
                        "line_items",
                    )
                if unit_price < 0:
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items[{index}].unit_price must be >= 0, got {unit_price}.",
                        "line_items",
                    )
                if line_number in line_numbers:
                    raise _Refusal(
                        "INVALID_LINE_ITEMS",
                        f"line_items contains line_number {line_number} more than once.",
                        "line_items",
                    )
                line_numbers.append(line_number)
                parsed_lines.append(
                    OrderLineItem(
                        line_number=line_number,
                        part_number=part_number,
                        description=description,
                        quantity=quantity,
                        unit=unit,
                        unit_price=unit_price,
                    )
                )
            incoming = {
                "order_id": oid,
                "order_version": version,
                "predecessor_version": predecessor,
                "claim_id": cid,
                "estimate_id": eid,
                "estimate_version": ever,
                "shop_id": sid,
                "ship_to": destination,
                "line_items": [
                    {
                        "line_number": line.line_number,
                        "part_number": line.part_number,
                        "description": line.description,
                        "quantity": line.quantity,
                        "unit": line.unit,
                        "unit_price": line.unit_price,
                    }
                    for line in parsed_lines
                ],
                "currency": cur,
                "ordered_at": ordered_text,
                "status": status_value,
            }
            key = f"{oid}#{version}"
            if key in state.part_order_versions:
                stored = state.part_order_versions[key]
                if _order_wire(stored) == incoming:
                    raise _Refusal(
                        "DUPLICATE_PART_ORDER_VERSION",
                        f"Part order {oid} version {version} already exists.",
                        "order_version",
                    )
                raise _Refusal(
                    "CONFLICTING_PART_ORDER_VERSION",
                    f"Part order {oid} version {version} already exists with different values; stored versions "
                    f"are immutable, so a change needs a later version.",
                    "order_version",
                )
            existing = _order_versions(state, oid)
            fixed_fields = {
                "claim_id": cid,
                "estimate_id": eid,
                "shop_id": sid,
                "ship_to": destination,
                "currency": cur,
                "ordered_at": ordered_text,
            }
            for prior_version in existing:
                prior_values = {
                    "claim_id": prior_version.claim_id,
                    "estimate_id": prior_version.estimate_id,
                    "shop_id": prior_version.shop_id,
                    "ship_to": prior_version.ship_to,
                    "currency": prior_version.currency,
                    "ordered_at": prior_version.ordered_at,
                }
                for field_name, value in fixed_fields.items():
                    if prior_values[field_name] != value:
                        raise _Refusal(
                            "SUBJECT_FIELD_CHANGED",
                            f"order {oid} version {prior_version.order_version} carries {field_name} "
                            f"{prior_values[field_name]!r}; version {version} sends {value!r}. Subject, location "
                            f"and event-time fields are fixed across versions, so a change needs a new producer "
                            f"order_id.",
                            field_name,
                        )
            prior_current = existing[-1] if existing else None
            if prior_current is not None and version > prior_current.order_version:
                shipped = _shipped_by_line(state, oid)
                new_by_line = {line.line_number: line for line in parsed_lines}
                prior_by_line = {line.line_number: line for line in prior_current.line_items}
                for line_number, shipped_qty in sorted(shipped.items()):
                    if shipped_qty <= 0:
                        continue
                    new_line = new_by_line.get(line_number)
                    if new_line is None:
                        raise _Refusal(
                            "ORDER_VERSION_INCONSISTENT_WITH_SHIPMENTS",
                            f"order {oid} version {version} removes line {line_number}, but {shipped_qty} unit(s) "
                            f"are already shipped on it; keep the line at quantity >= {shipped_qty} or reconcile "
                            f"the shipment first.",
                            "line_items",
                        )
                    old_line = prior_by_line.get(line_number)
                    if old_line is not None and (
                        new_line.part_number != old_line.part_number or new_line.unit != old_line.unit
                    ):
                        raise _Refusal(
                            "ORDER_VERSION_INCONSISTENT_WITH_SHIPMENTS",
                            f"order {oid} line {line_number} is already shipped as {old_line.part_number} / "
                            f"{old_line.unit}; version {version} sends {new_line.part_number} / {new_line.unit}.",
                            "line_items",
                        )
                    if new_line.quantity < shipped_qty:
                        raise _Refusal(
                            "ORDER_VERSION_INCONSISTENT_WITH_SHIPMENTS",
                            f"order {oid} line {line_number} has {shipped_qty} unit(s) shipped, but version "
                            f"{version} orders only {new_line.quantity}.",
                            "line_items",
                        )
            state.part_order_versions[key] = PartOrderVersion(
                version_key=key,
                order_id=oid,
                order_version=version,
                predecessor_version=predecessor,
                claim_id=cid,
                estimate_id=eid,
                estimate_version=ever,
                shop_id=sid,
                ship_to=destination,
                line_items=parsed_lines,
                currency=cur,
                ordered_at=ordered_text,
                status=status_value,
            )
            if prior_current is None or version > prior_current.order_version:
                self._promote_order_version(state, oid, version, status_value, cid, prior_current)
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return _order_wire(self.config.part_order_versions[key])
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("IMPORT_FAILED", f"Part order was not imported: {exc}").payload()

    # -- local stock reservation -------------------------------------------

    @tool
    def reserve_order_stock(self, order_id: str, lines: list) -> dict:
        """Reserve available Summit stock for the current lines of an ORDERED part order.

        The request is all-or-nothing: every line must belong to the current order version, the
        reservation must stay within the unshipped ordered quantity, and the requested units must
        be available on the counter shelf. Reserving raises stock reserved and lowers available
        without changing on_hand.

        Args:
            order_id: Current part order to reserve against.
            lines: Array of objects with line_number (integer) and quantity (integer >= 1) for current order lines.

        Returns:
            An object with order_id, order_version, the full line_projections list (reserved,
            shipped, remaining and shortage per line) and the affected stock rows; on shortage or an
            invalid line it returns an error object and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            oid = _require_nonempty_str(order_id, "order_id")
            aggregate = state.part_orders.get(oid)
            if aggregate is None:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Part order {oid!r} is not known to Summit Auto Parts; import it first.",
                    "order_id",
                )
            if aggregate.current_status != "ORDERED":
                raise _Refusal(
                    "ORDER_NOT_SHIPPABLE",
                    f"Part order {oid} version {aggregate.current_order_version} is "
                    f"{aggregate.current_status}; reservations and shipments need an ORDERED current version.",
                    "order_id",
                )
            if aggregate.reinstatement_hold:
                raise _Refusal(
                    "ORDER_IN_REINSTATEMENT_HOLD",
                    f"Part order {oid} was reinstated with an ORDERED version after cancellation and is held; "
                    f"only a new producer order_id can be fulfilled.",
                    "order_id",
                )
            if not isinstance(lines, list) or not lines:
                raise _Refusal(
                    "INVALID_ORDER_LINE",
                    "lines must be a non-empty array of objects with line_number and quantity.",
                    "lines",
                )
            projections = {p.line_number: p for p in _project_lines(state, oid)}
            requested: Dict[int, int] = {}
            for index, raw in enumerate(lines):
                if not isinstance(raw, dict) or set(raw.keys()) != {"line_number", "quantity"}:
                    raise _Refusal(
                        "INVALID_ORDER_LINE",
                        f"lines[{index}] must contain exactly line_number and quantity.",
                        "lines",
                    )
                line_number = _require_int(raw["line_number"], "line_number")
                quantity = _require_int(raw["quantity"], "quantity")
                if quantity < 1:
                    raise _Refusal(
                        "INVALID_ORDER_LINE",
                        f"lines[{index}].quantity must be >= 1, got {quantity}.",
                        "lines",
                    )
                requested[line_number] = requested.get(line_number, 0) + quantity
            part_totals: Dict[str, int] = {}
            for line_number in sorted(requested):
                quantity = requested[line_number]
                projection = projections.get(line_number)
                if projection is None:
                    raise _Refusal(
                        "INVALID_ORDER_LINE",
                        f"Part order {oid} version {aggregate.current_order_version} has no line {line_number}; "
                        f"current lines are {sorted(projections)}.",
                        "lines",
                    )
                room = projection.remaining_quantity - projection.reserved_quantity
                if quantity > room:
                    raise _Refusal(
                        "INVALID_ORDER_LINE",
                        f"Line {line_number} of order {oid} can reserve at most {room} more unit(s); "
                        f"{projection.reserved_quantity} of {projection.remaining_quantity} unshipped unit(s) "
                        f"are already reserved.",
                        "lines",
                    )
                part_totals[projection.part_number] = part_totals.get(projection.part_number, 0) + quantity
            for part_number in sorted(part_totals):
                quantity = part_totals[part_number]
                item = state.stock_items.get(part_number)
                available = (item.on_hand - item.reserved) if item is not None else 0
                if item is None or available < quantity:
                    raise _Refusal(
                        "INSUFFICIENT_STOCK",
                        f"Part {part_number} has {available} unit(s) available; {quantity} requested.",
                        "lines",
                    )
            for line_number in sorted(requested):
                quantity = requested[line_number]
                projection = projections[line_number]
                item = state.stock_items[projection.part_number]
                item.reserved += quantity
                item.available = item.on_hand - item.reserved
                self._record_movement(
                    state, "RESERVE", projection.part_number, quantity, oid, line_number, None, "reservation"
                )
                self._bump_projection_reserved(aggregate, line_number, quantity)
            self._refresh_order(state, oid)
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            current = self.config.part_orders[oid]
            parts = sorted({projections[line_number].part_number for line_number in requested})
            return {
                "order_id": oid,
                "order_version": current.current_order_version,
                "line_projections": [_projection_dict(p) for p in current.line_projections],
                "stock": [_stock_dict(self.config.stock_items[part]) for part in parts],
            }
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("RESERVATION_FAILED", f"Stock was not reserved: {exc}").payload()

    @tool
    def release_order_reservation(self, order_id: str, line_number: int, quantity: int) -> dict:
        """Release unshipped reserved stock for one current order line.

        Lowers stock reserved and the line's reserved quantity without changing on_hand, and
        records a RELEASE movement. Releasing more than the line currently holds is refused.

        Args:
            order_id: Part order whose reservation is being reduced.
            line_number: Current order line number.
            quantity: Positive integer quantity to release from reserved stock.

        Returns:
            An object with order_id, order_version, the full line_projections list and the affected
            stock row; an over-release or unknown line returns an error object and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            oid = _require_nonempty_str(order_id, "order_id")
            aggregate = state.part_orders.get(oid)
            if aggregate is None:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Part order {oid!r} is not known to Summit Auto Parts.",
                    "order_id",
                )
            line = _require_int(line_number, "line_number")
            qty = _require_int(quantity, "quantity")
            if qty < 1:
                raise _Refusal("INVALID_RELEASE", f"quantity must be >= 1, got {qty}.", "quantity")
            projections = {p.line_number: p for p in _project_lines(state, oid)}
            projection = projections.get(line)
            if projection is None:
                raise _Refusal(
                    "INVALID_RELEASE",
                    f"Part order {oid} version {aggregate.current_order_version} has no line {line}; current "
                    f"lines are {sorted(projections)}.",
                    "line_number",
                )
            if qty > projection.reserved_quantity:
                raise _Refusal(
                    "INVALID_RELEASE",
                    f"Line {line} of order {oid} has {projection.reserved_quantity} unit(s) reserved; cannot "
                    f"release {qty}.",
                    "quantity",
                )
            item = state.stock_items.get(projection.part_number)
            if item is None:
                raise _Refusal(
                    "UNKNOWN_PART",
                    f"Part {projection.part_number} has no stock row to release against.",
                    "part_number",
                )
            item.reserved = max(0, item.reserved - qty)
            item.available = item.on_hand - item.reserved
            self._record_movement(
                state, "RELEASE", projection.part_number, qty, oid, line, None, "reservation_released"
            )
            self._bump_projection_reserved(aggregate, line, -qty)
            self._refresh_order(state, oid)
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            current = self.config.part_orders[oid]
            return {
                "order_id": oid,
                "order_version": current.current_order_version,
                "line_projections": [_projection_dict(p) for p in current.line_projections],
                "stock": [_stock_dict(self.config.stock_items[projection.part_number])],
            }
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("RELEASE_FAILED", f"Reservation was not released: {exc}").payload()

    # -- shipment drafts ----------------------------------------------------

    @tool
    def create_shipment_draft(self, order_id: str) -> dict:
        """Start a new unsent shipment draft for the current version of an ORDERED part order.

        Allocates a new shipment_id and an OPEN draft stamped with the current order version;
        carrier, tracking, ship time, delivery estimate and lines are left empty for later editing.
        No stock or reservation effect.

        Args:
            order_id: Current ORDERED part order to prepare a shipment for.

        Returns:
            The draft object with draft_id, shipment_id, order_version, intended_shipment_version 1,
            predecessor_version null and empty carrier, tracking, dates and line_items; a cancelled,
            held or fully shipped order returns an error object and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            oid = _require_nonempty_str(order_id, "order_id")
            aggregate = state.part_orders.get(oid)
            if aggregate is None:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Part order {oid!r} is not known to Summit Auto Parts; import it first.",
                    "order_id",
                )
            if aggregate.current_status != "ORDERED":
                raise _Refusal(
                    "ORDER_NOT_SHIPPABLE",
                    f"Part order {oid} version {aggregate.current_order_version} is "
                    f"{aggregate.current_status} and cannot be shipped.",
                    "order_id",
                )
            if aggregate.reinstatement_hold:
                raise _Refusal(
                    "ORDER_IN_REINSTATEMENT_HOLD",
                    f"Part order {oid} was reinstated after cancellation and is held; only a new producer "
                    f"order_id can be fulfilled.",
                    "order_id",
                )
            projections = _project_lines(state, oid)
            if not any(p.remaining_quantity > 0 for p in projections):
                raise _Refusal(
                    "ORDER_FULLY_SHIPPED",
                    f"Part order {oid} version {aggregate.current_order_version} has no remaining quantity "
                    f"to ship.",
                    "order_id",
                )
            shipment_id = self._allocate_shipment_id(state)
            draft_id = self._allocate_draft_id(state)
            draft = ShipmentDraft(
                draft_id=draft_id,
                shipment_id=shipment_id,
                order_id=oid,
                order_version=aggregate.current_order_version,
                intended_shipment_version=1,
                predecessor_version=None,
                draft_state="OPEN",
                carrier=None,
                tracking_number=None,
                shipped_at=None,
                estimated_delivery_date=None,
                line_items=[],
            )
            state.shipment_drafts[draft_id] = draft
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return _draft_dict(self.config.shipment_drafts[draft_id])
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("DRAFT_FAILED", f"Shipment draft was not created: {exc}").payload()

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        line_items: Optional[list] = None,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        shipped_at: Optional[str] = None,
        estimated_delivery_date: Optional[str] = None,
    ) -> dict:
        """Edit an OPEN shipment or correction draft before it is exported.

        line_items replaces the full intended line set; for a new draft each line must map to a line
        of the draft's order version with the same part_number and unit, and for a correction draft
        the line identity set is locked so only quantities may change. shipped_at is locked for
        correction drafts and the delivery estimate may not precede the ship date.

        Args:
            draft_id: Open draft to edit.
            line_items: Full replacement array of objects with line_number, part_number, quantity_shipped and unit.
            carrier: Non-empty carrier display string; omit to leave unchanged.
            tracking_number: Non-empty tracking number; omit to leave unchanged.
            shipped_at: ISO 8601 UTC shipment timestamp ending in Z; omit to leave unchanged.
            estimated_delivery_date: Date-only YYYY-MM-DD America/Chicago delivery estimate; omit to leave unchanged.

        Returns:
            The updated draft object with draft_state OPEN and all current draft values; a closed
            draft, a locked identity or time change, or an incoherent date returns an error object
            and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            did = _require_nonempty_str(draft_id, "draft_id")
            draft = state.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT_DRAFT",
                    f"Shipment draft {did!r} is not known.",
                    "draft_id",
                )
            if draft.draft_state != "OPEN":
                raise _Refusal(
                    "DRAFT_NOT_OPEN",
                    f"Shipment draft {did} is {draft.draft_state}; only OPEN drafts can be edited.",
                    "draft_id",
                )
            if (
                line_items is None
                and carrier is None
                and tracking_number is None
                and shipped_at is None
                and estimated_delivery_date is None
            ):
                raise _Refusal(
                    "NO_DRAFT_CHANGES",
                    "Supply at least one of line_items, carrier, tracking_number, shipped_at or "
                    "estimated_delivery_date.",
                    "draft_id",
                )
            if line_items is not None:
                parsed = self._parse_shipment_lines(line_items)
                if draft.predecessor_version is None:
                    order_version = state.part_order_versions.get(f"{draft.order_id}#{draft.order_version}")
                    if order_version is None:
                        raise _Refusal(
                            "STALE_DRAFT",
                            f"Shipment draft {did} was prepared against order version {draft.order_version}, "
                            f"which is not stored; discard the draft.",
                            "draft_id",
                        )
                    order_lines = {line.line_number: line for line in order_version.line_items}
                    for line in parsed:
                        order_line = order_lines.get(line.line_number)
                        if order_line is None or (
                            order_line.part_number != line.part_number or order_line.unit != line.unit
                        ):
                            raise _Refusal(
                                "INVALID_SHIPMENT_LINE",
                                f"Shipment line {line.line_number} ({line.part_number}, {line.unit}) does not "
                                f"match a line of {draft.order_id} version {draft.order_version}.",
                                "line_items",
                            )
                else:
                    current = _current_shipment_version(state, draft.shipment_id)
                    if current is None:
                        raise _Refusal(
                            "UNKNOWN_SHIPMENT",
                            f"Shipment {draft.shipment_id!r} is not known.",
                            "draft_id",
                        )
                    if current.shipment_version != draft.predecessor_version:
                        raise _Refusal(
                            "STALE_DRAFT",
                            f"Correction draft {did} is for version {draft.predecessor_version}, but "
                            f"{draft.shipment_id} is now at version {current.shipment_version}.",
                            "draft_id",
                        )
                    if len(parsed) != len(current.line_items):
                        raise _Refusal(
                            "LOCKED_FIELD_CHANGE",
                            f"Correction of {draft.shipment_id} must keep its {len(current.line_items)} "
                            f"shipment line(s); only quantities may change.",
                            "line_items",
                        )
                    prior_lines = {line.line_number: line for line in current.line_items}
                    for line in parsed:
                        prior_line = prior_lines.get(line.line_number)
                        if prior_line is None or (
                            prior_line.part_number != line.part_number or prior_line.unit != line.unit
                        ):
                            raise _Refusal(
                                "LOCKED_FIELD_CHANGE",
                                f"Shipment line {line.line_number} of {draft.shipment_id} is locked to part "
                                f"and unit; only quantity_shipped may change after export.",
                                "line_items",
                            )
                draft.line_items = parsed
            if carrier is not None:
                draft.carrier = _require_nonempty_str(carrier, "carrier")
            if tracking_number is not None:
                draft.tracking_number = _require_nonempty_str(tracking_number, "tracking_number")
            if shipped_at is not None:
                text = _require_nonempty_str(shipped_at, "shipped_at")
                try:
                    _parse_utc_instant(text)
                except ValueError as exc:
                    raise _Refusal("INVALID_SHIPPED_AT", f"shipped_at {text!r} {exc}.", "shipped_at")
                if draft.predecessor_version is not None:
                    current = _current_shipment_version(state, draft.shipment_id)
                    locked_value = current.shipped_at if current is not None else None
                    if text != locked_value:
                        raise _Refusal(
                            "LOCKED_FIELD_CHANGE",
                            f"shipped_at is fixed at {locked_value} for shipment {draft.shipment_id} and "
                            f"cannot be corrected.",
                            "shipped_at",
                        )
                draft.shipped_at = text
            if estimated_delivery_date is not None:
                text = _require_nonempty_str(estimated_delivery_date, "estimated_delivery_date")
                try:
                    _parse_calendar_date(text)
                except ValueError as exc:
                    raise _Refusal("INVALID_DELIVERY_DATE", f"estimated_delivery_date {text!r} {exc}.", "estimated_delivery_date")
                draft.estimated_delivery_date = text
            if draft.shipped_at and draft.estimated_delivery_date:
                ship_date = _chicago_date(_parse_utc_instant(draft.shipped_at))
                eta = _parse_calendar_date(draft.estimated_delivery_date)
                if eta < ship_date:
                    raise _Refusal(
                        "INVALID_DELIVERY_DATE",
                        f"estimated_delivery_date {eta.isoformat()} is before the America/Chicago ship date "
                        f"{ship_date.isoformat()}.",
                        "estimated_delivery_date",
                    )
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return _draft_dict(self.config.shipment_drafts[did])
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("DRAFT_UPDATE_FAILED", f"Shipment draft was not updated: {exc}").payload()

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Abandon an OPEN shipment draft without exporting it or changing stock.

        Sets the draft state to DISCARDED; the draft and its intended lines stay readable through
        list_shipment_drafts, but reservations and stock are untouched.

        Args:
            draft_id: Open draft to discard.

        Returns:
            An object with draft_id and draft_state DISCARDED; an unknown or already closed draft
            returns an error object and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            did = _require_nonempty_str(draft_id, "draft_id")
            draft = state.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT_DRAFT",
                    f"Shipment draft {did!r} is not known.",
                    "draft_id",
                )
            if draft.draft_state != "OPEN":
                raise _Refusal(
                    "DRAFT_NOT_OPEN",
                    f"Shipment draft {did} is {draft.draft_state} and cannot be discarded.",
                    "draft_id",
                )
            draft.draft_state = "DISCARDED"
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return {"draft_id": did, "draft_state": self.config.shipment_drafts[did].draft_state}
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("DRAFT_DISCARD_FAILED", f"Shipment draft was not discarded: {exc}").payload()

    @tool
    def create_shipment_correction_draft(self, shipment_id: str) -> dict:
        """Start the next shipment version to correct an already exported shipment.

        Copies the current shipment version's carrier, tracking number, ship time, delivery
        estimate and lines into a new OPEN draft whose intended version is the current version plus
        one and whose predecessor is the current version. shipment_id, order_id, claim_id and
        shipped_at stay locked. No stock effect until export.

        Args:
            shipment_id: Exported shipment to correct.

        Returns:
            The correction draft object with draft_id, intended_shipment_version, predecessor_version
            and the copied values; an unknown shipment or an already open next-version draft returns
            an error object and writes nothing.
        """
        try:
            state = self.config.model_copy(deep=True)
            sid = _require_nonempty_str(shipment_id, "shipment_id")
            shipment = state.shipments.get(sid)
            current = _current_shipment_version(state, sid)
            if shipment is None or current is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"Shipment {sid!r} is not known to Summit Auto Parts; only exported shipments can be "
                    f"corrected.",
                    "shipment_id",
                )
            next_version = current.shipment_version + 1
            for draft in state.shipment_drafts.values():
                if (
                    draft.shipment_id == sid
                    and draft.draft_state == "OPEN"
                    and draft.intended_shipment_version == next_version
                ):
                    raise _Refusal(
                        "DRAFT_ALREADY_OPEN",
                        f"An open draft {draft.draft_id} already prepares {sid} version {next_version}; edit "
                        f"or discard it first.",
                        "shipment_id",
                    )
            aggregate = state.part_orders.get(shipment.order_id)
            order_version = (
                aggregate.current_order_version if aggregate is not None else shipment.fulfilled_order_version
            )
            draft_id = self._allocate_draft_id(state)
            draft = ShipmentDraft(
                draft_id=draft_id,
                shipment_id=sid,
                order_id=current.order_id,
                order_version=order_version,
                intended_shipment_version=next_version,
                predecessor_version=current.shipment_version,
                draft_state="OPEN",
                carrier=current.carrier,
                tracking_number=current.tracking_number,
                shipped_at=current.shipped_at,
                estimated_delivery_date=current.estimated_delivery_date,
                line_items=[
                    ShipmentLineItem(
                        line_number=line.line_number,
                        part_number=line.part_number,
                        quantity_shipped=line.quantity_shipped,
                        unit=line.unit,
                    )
                    for line in current.line_items
                ],
            )
            state.shipment_drafts[draft_id] = draft
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return _draft_dict(self.config.shipment_drafts[draft_id])
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("DRAFT_FAILED", f"Correction draft was not created: {exc}").payload()

    # -- shared handoff: export a shipment confirmation ---------------------

    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Export the shared shipment confirmation wire from an OPEN draft and issue stock.

        A new shipment needs the draft's order version to be current and ORDERED, each line to match
        a current order line with enough remaining and reserved stock, and a carrier, tracking
        number, ship time not after the current time, and a delivery date not before the ship date.
        A correction keeps shipment identity and shipped_at and applies only its quantity difference.

        Args:
            draft_id: Open shipment or correction draft to export.

        Returns:
            The exact flat shipment wire (shipment_id, shipment_version, predecessor_version, order_id,
            claim_id, carrier, tracking_number, shipped_at, estimated_delivery_date, line_items, status
            SHIPPED), or an error object when nothing was written.
        """
        try:
            state = self.config.model_copy(deep=True)
            did = _require_nonempty_str(draft_id, "draft_id")
            draft = state.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT_DRAFT",
                    f"Shipment draft {did!r} is not known.",
                    "draft_id",
                )
            if draft.draft_state != "OPEN":
                raise _Refusal(
                    "DRAFT_NOT_OPEN",
                    f"Shipment draft {did} is {draft.draft_state}; only OPEN drafts can be exported.",
                    "draft_id",
                )
            if not draft.line_items:
                raise _Refusal(
                    "NO_SHIPMENT_LINES",
                    f"Shipment draft {did} has no shipment lines; add at least one line before export.",
                    "line_items",
                )
            if not draft.carrier or not draft.carrier.strip():
                raise _Refusal(
                    "BLANK_CARRIER",
                    f"Shipment draft {did} needs a non-empty carrier before export.",
                    "carrier",
                )
            if not draft.tracking_number or not draft.tracking_number.strip():
                raise _Refusal(
                    "BLANK_TRACKING_NUMBER",
                    f"Shipment draft {did} needs a non-empty tracking number before export.",
                    "tracking_number",
                )
            if not draft.shipped_at:
                raise _Refusal(
                    "MISSING_SHIPPED_AT",
                    f"Shipment draft {did} needs a shipped_at timestamp before export.",
                    "shipped_at",
                )
            if not draft.estimated_delivery_date:
                raise _Refusal(
                    "MISSING_ESTIMATED_DELIVERY_DATE",
                    f"Shipment draft {did} needs an estimated_delivery_date before export.",
                    "estimated_delivery_date",
                )
            try:
                shipped_dt = _parse_utc_instant(draft.shipped_at)
            except ValueError as exc:
                raise _Refusal("INVALID_SHIPPED_AT", f"shipped_at {draft.shipped_at!r} {exc}.", "shipped_at")
            try:
                eta = _parse_calendar_date(draft.estimated_delivery_date)
            except ValueError as exc:
                raise _Refusal(
                    "INVALID_DELIVERY_DATE",
                    f"estimated_delivery_date {draft.estimated_delivery_date!r} {exc}.",
                    "estimated_delivery_date",
                )
            ship_date = _chicago_date(shipped_dt)
            if eta < ship_date:
                raise _Refusal(
                    "INVALID_DELIVERY_DATE",
                    f"estimated_delivery_date {eta.isoformat()} is before the America/Chicago ship date "
                    f"{ship_date.isoformat()}.",
                    "estimated_delivery_date",
                )
            now = _parse_utc_instant(state.current_time)
            if shipped_dt > now:
                raise _Refusal(
                    "SHIPPED_AT_IN_FUTURE",
                    f"shipped_at {draft.shipped_at} is after the current time {state.current_time}; a shipment "
                    f"cannot be exported before it leaves the counter.",
                    "shipped_at",
                )

            if draft.predecessor_version is None:
                if draft.intended_shipment_version != 1:
                    raise _Refusal(
                        "INVALID_DRAFT",
                        f"A new shipment draft must have intended_shipment_version 1, got "
                        f"{draft.intended_shipment_version}.",
                        "draft_id",
                    )
                aggregate = state.part_orders.get(draft.order_id)
                if aggregate is None:
                    raise _Refusal(
                        "UNKNOWN_ORDER",
                        f"Part order {draft.order_id!r} is not known to Summit Auto Parts.",
                        "draft_id",
                    )
                if aggregate.current_status != "ORDERED":
                    raise _Refusal(
                        "ORDER_NOT_SHIPPABLE",
                        f"Part order {draft.order_id} version {aggregate.current_order_version} is "
                        f"{aggregate.current_status} and cannot be shipped.",
                        "draft_id",
                    )
                if aggregate.reinstatement_hold:
                    raise _Refusal(
                        "ORDER_IN_REINSTATEMENT_HOLD",
                        f"Part order {draft.order_id} was reinstated after cancellation and is held; only a new "
                        f"producer order_id can be fulfilled.",
                        "draft_id",
                    )
                if draft.order_version != aggregate.current_order_version:
                    raise _Refusal(
                        "STALE_DRAFT",
                        f"Shipment draft {did} was prepared against order version {draft.order_version}, but "
                        f"{draft.order_id} is now at version {aggregate.current_order_version}; discard or "
                        f"refresh the draft.",
                        "draft_id",
                    )
                order_version = _current_order_version(state, draft.order_id)
                if order_version is not None:
                    try:
                        ordered_dt = _parse_utc_instant(order_version.ordered_at)
                    except ValueError:
                        ordered_dt = None
                    if ordered_dt is not None and shipped_dt < ordered_dt:
                        raise _Refusal(
                            "SHIPPED_BEFORE_ORDER",
                            f"shipped_at {draft.shipped_at} is before the order's ordered_at "
                            f"{order_version.ordered_at}.",
                            "shipped_at",
                        )
                projections = {p.line_number: p for p in _project_lines(state, draft.order_id)}
                part_totals: Dict[str, int] = {}
                for line in draft.line_items:
                    projection = projections.get(line.line_number)
                    if projection is None or (
                        projection.part_number != line.part_number or projection.unit != line.unit
                    ):
                        raise _Refusal(
                            "INVALID_SHIPMENT_LINE",
                            f"Shipment line {line.line_number} ({line.part_number}, {line.unit}) does not match "
                            f"a line of {draft.order_id} version {aggregate.current_order_version}.",
                            "line_items",
                        )
                    if line.quantity_shipped > projection.remaining_quantity:
                        raise _Refusal(
                            "QUANTITY_EXCEEDS_REMAINING",
                            f"Line {line.line_number} has {projection.remaining_quantity} unit(s) remaining; "
                            f"{line.quantity_shipped} requested.",
                            "line_items",
                        )
                    if line.quantity_shipped > projection.reserved_quantity:
                        raise _Refusal(
                            "INSUFFICIENT_RESERVED_STOCK",
                            f"Line {line.line_number} has {projection.reserved_quantity} unit(s) reserved; "
                            f"{line.quantity_shipped} requested. Reserve stock for this order version first.",
                            "line_items",
                        )
                    part_totals[line.part_number] = part_totals.get(line.part_number, 0) + line.quantity_shipped
                for part_number in sorted(part_totals):
                    quantity = part_totals[part_number]
                    item = state.stock_items.get(part_number)
                    on_hand = item.on_hand if item is not None else 0
                    reserved = item.reserved if item is not None else 0
                    if item is None or on_hand < quantity or reserved < quantity:
                        raise _Refusal(
                            "INSUFFICIENT_RESERVED_STOCK",
                            f"Part {part_number} has {on_hand} unit(s) on hand and {reserved} reserved; "
                            f"{quantity} must be issued.",
                            "line_items",
                        )
                for part_number in sorted(part_totals):
                    quantity = part_totals[part_number]
                    item = state.stock_items[part_number]
                    item.on_hand -= quantity
                    item.reserved -= quantity
                    item.available = item.on_hand - item.reserved
                for line in draft.line_items:
                    self._record_movement(
                        state,
                        "ISSUE",
                        line.part_number,
                        line.quantity_shipped,
                        draft.order_id,
                        line.line_number,
                        draft.shipment_id,
                        "shipment",
                    )
                    self._bump_projection_reserved(aggregate, line.line_number, -line.quantity_shipped)
                state.shipments[draft.shipment_id] = Shipment(
                    shipment_id=draft.shipment_id,
                    order_id=draft.order_id,
                    claim_id=aggregate.claim_id,
                    fulfilled_order_version=draft.order_version,
                    current_shipment_version=1,
                    status="SHIPPED",
                )
                new_version = 1
                wire_order_id = draft.order_id
                wire_claim_id = aggregate.claim_id
            else:
                shipment = state.shipments.get(draft.shipment_id)
                current = _current_shipment_version(state, draft.shipment_id)
                if shipment is None or current is None:
                    raise _Refusal(
                        "UNKNOWN_SHIPMENT",
                        f"Shipment {draft.shipment_id!r} is not known to Summit Auto Parts.",
                        "draft_id",
                    )
                if draft.predecessor_version != current.shipment_version:
                    raise _Refusal(
                        "STALE_DRAFT",
                        f"Correction draft {did} is for version {draft.predecessor_version}, but "
                        f"{draft.shipment_id} is now at version {current.shipment_version}.",
                        "draft_id",
                    )
                if draft.intended_shipment_version != current.shipment_version + 1:
                    raise _Refusal(
                        "STALE_DRAFT",
                        f"Correction draft {did} targets version {draft.intended_shipment_version}, but "
                        f"{draft.shipment_id} is now at version {current.shipment_version}.",
                        "draft_id",
                    )
                if draft.shipped_at != current.shipped_at:
                    raise _Refusal(
                        "LOCKED_FIELD_CHANGE",
                        f"shipped_at is fixed at {current.shipped_at} for shipment {draft.shipment_id} and "
                        f"cannot be corrected.",
                        "shipped_at",
                    )
                if draft.order_id != shipment.order_id:
                    raise _Refusal(
                        "LOCKED_FIELD_CHANGE",
                        f"Correction draft {did} must keep order_id {shipment.order_id}.",
                        "draft_id",
                    )
                if len(draft.line_items) != len(current.line_items):
                    raise _Refusal(
                        "LOCKED_FIELD_CHANGE",
                        f"Correction of {draft.shipment_id} must keep its {len(current.line_items)} shipment "
                        f"line(s); a changed part or added line needs a new shipment.",
                        "line_items",
                    )
                prior_lines = {line.line_number: line for line in current.line_items}
                for line in draft.line_items:
                    prior_line = prior_lines.get(line.line_number)
                    if prior_line is None or (
                        prior_line.part_number != line.part_number or prior_line.unit != line.unit
                    ):
                        raise _Refusal(
                            "LOCKED_FIELD_CHANGE",
                            f"Shipment line {line.line_number} of {draft.shipment_id} is locked to part and unit; "
                            f"only quantity_shipped may change after export.",
                            "line_items",
                        )
                aggregate = state.part_orders.get(shipment.order_id)
                projections = (
                    {p.line_number: p for p in _project_lines(state, shipment.order_id)}
                    if aggregate is not None
                    else {}
                )
                other_totals = _shipped_by_line_excluding(state, shipment.order_id, draft.shipment_id)
                for line in draft.line_items:
                    prior_quantity = prior_lines[line.line_number].quantity_shipped
                    if line.quantity_shipped > prior_quantity:
                        increase = line.quantity_shipped - prior_quantity
                        if aggregate is None or aggregate.current_status != "ORDERED":
                            raise _Refusal(
                                "ORDER_NOT_SHIPPABLE",
                                f"Increasing a shipped quantity needs an ORDERED current order; "
                                f"{shipment.order_id} is not orderable.",
                                "line_items",
                            )
                        if aggregate.reinstatement_hold:
                            raise _Refusal(
                                "ORDER_IN_REINSTATEMENT_HOLD",
                                f"Part order {shipment.order_id} is held after reinstatement; its shipped "
                                f"quantities cannot increase.",
                                "line_items",
                            )
                        if draft.order_version != aggregate.current_order_version:
                            raise _Refusal(
                                "STALE_DRAFT",
                                f"Correction draft {did} was prepared against order version "
                                f"{draft.order_version}, but {shipment.order_id} is now at version "
                                f"{aggregate.current_order_version}.",
                                "draft_id",
                            )
                        projection = projections.get(line.line_number)
                        if projection is None or (
                            projection.part_number != line.part_number or projection.unit != line.unit
                        ):
                            raise _Refusal(
                                "INVALID_SHIPMENT_LINE",
                                f"Line {line.line_number} is no longer an open line of {shipment.order_id} "
                                f"version {aggregate.current_order_version}.",
                                "line_items",
                            )
                        if other_totals.get(line.line_number, 0) + line.quantity_shipped > projection.ordered_quantity:
                            raise _Refusal(
                                "QUANTITY_EXCEEDS_REMAINING",
                                f"Line {line.line_number} orders {projection.ordered_quantity} unit(s) and "
                                f"{other_totals.get(line.line_number, 0)} are shipped by other shipments; "
                                f"{line.quantity_shipped} cannot be shipped.",
                                "line_items",
                            )
                        if increase > projection.reserved_quantity:
                            raise _Refusal(
                                "INSUFFICIENT_RESERVED_STOCK",
                                f"Line {line.line_number} has {projection.reserved_quantity} unit(s) reserved; "
                                f"the increase of {increase} needs that many more reserved units.",
                                "line_items",
                            )
                        item = state.stock_items.get(line.part_number)
                        on_hand = item.on_hand if item is not None else 0
                        reserved = item.reserved if item is not None else 0
                        if item is None or on_hand < increase or reserved < increase:
                            raise _Refusal(
                                "INSUFFICIENT_RESERVED_STOCK",
                                f"Part {line.part_number} has {on_hand} unit(s) on hand and {reserved} "
                                f"reserved; {increase} must be issued.",
                                "line_items",
                            )
                        item.on_hand -= increase
                        item.reserved -= increase
                        item.available = item.on_hand - item.reserved
                        self._record_movement(
                            state,
                            "ISSUE",
                            line.part_number,
                            increase,
                            shipment.order_id,
                            line.line_number,
                            draft.shipment_id,
                            "shipment_correction_increase",
                        )
                        self._bump_projection_reserved(aggregate, line.line_number, -increase)
                    elif line.quantity_shipped < prior_quantity:
                        decrease = prior_quantity - line.quantity_shipped
                        item = state.stock_items.get(line.part_number)
                        if item is None:
                            raise _Refusal(
                                "UNKNOWN_PART",
                                f"Part {line.part_number} has no stock row to return {decrease} unit(s) to.",
                                "line_items",
                            )
                        to_reserved = 0
                        if aggregate is not None and aggregate.current_status == "ORDERED" and not aggregate.reinstatement_hold:
                            projection = projections.get(line.line_number)
                            if projection is not None and (
                                projection.part_number == line.part_number and projection.unit == line.unit
                            ):
                                remaining_after = projection.ordered_quantity - (
                                    other_totals.get(line.line_number, 0) + line.quantity_shipped
                                )
                                if projection.reserved_quantity + decrease <= remaining_after:
                                    to_reserved = decrease
                        item.on_hand += decrease
                        item.reserved += to_reserved
                        item.available = item.on_hand - item.reserved
                        self._record_movement(
                            state,
                            "RETURN",
                            line.part_number,
                            decrease,
                            shipment.order_id,
                            line.line_number,
                            draft.shipment_id,
                            "shipment_correction_decrease",
                        )
                        if to_reserved:
                            self._bump_projection_reserved(aggregate, line.line_number, to_reserved)
                shipment.current_shipment_version = draft.intended_shipment_version
                new_version = draft.intended_shipment_version
                wire_order_id = shipment.order_id
                wire_claim_id = shipment.claim_id

            version_key = f"{draft.shipment_id}#{new_version}"
            if version_key in state.shipment_versions:
                raise _Refusal(
                    "SHIPMENT_VERSION_CONFLICT",
                    f"Shipment {draft.shipment_id} version {new_version} already exists.",
                    "draft_id",
                )
            state.shipment_versions[version_key] = ShipmentConfirmationVersion(
                version_key=version_key,
                shipment_id=draft.shipment_id,
                shipment_version=new_version,
                predecessor_version=draft.predecessor_version,
                order_id=wire_order_id,
                claim_id=wire_claim_id,
                carrier=draft.carrier,
                tracking_number=draft.tracking_number,
                shipped_at=draft.shipped_at,
                estimated_delivery_date=draft.estimated_delivery_date,
                line_items=[
                    ShipmentLineItem(
                        line_number=line.line_number,
                        part_number=line.part_number,
                        quantity_shipped=line.quantity_shipped,
                        unit=line.unit,
                    )
                    for line in draft.line_items
                ],
                status="SHIPPED",
            )
            draft.draft_state = "EXPORTED"
            if wire_order_id in state.part_orders:
                self._refresh_order(state, wire_order_id)
            validated = SummitAutoPartsState(**state.model_dump())
            self.config = validated
            return _shipment_wire(self.config.shipment_versions[version_key])
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive, state is untouched
            return _Refusal("EXPORT_FAILED", f"Shipment confirmation was not exported: {exc}").payload()

    # -- readback -----------------------------------------------------------

    @tool
    def get_part_order(self, order_id: str, order_version: Optional[int] = None) -> dict:
        """Read one stored part-order wire version, including superseded history.

        Args:
            order_id: Part order identifier to read.
            order_version: Specific stored version; omit for the current highest version.

        Returns:
            The exact stored part-order wire record with every wire field, or an error object when the
            order or version is not stored. Nothing is written.
        """
        try:
            oid = _require_nonempty_str(order_id, "order_id")
            versions = _order_versions(self.config, oid)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Part order {oid!r} is not known to Summit Auto Parts.",
                    "order_id",
                )
            if order_version is None:
                return _order_wire(versions[-1])
            number = _require_int(order_version, "order_version")
            for version in versions:
                if version.order_version == number:
                    return _order_wire(version)
            raise _Refusal(
                "UNKNOWN_ORDER_VERSION",
                f"Part order {oid} has no stored version {number}; stored versions are "
                f"{[v.order_version for v in versions]}.",
                "order_version",
            )
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_part_orders(self, order_id: Optional[str] = None) -> dict:
        """List current part-order aggregates with live fulfilment projections.

        Args:
            order_id: Optional order identifier filter; omit to list every current aggregate.

        Returns:
            An object with an orders array; each row carries order_id, current_order_version,
            current_status, claim_id, reinstatement_hold and line_projections with ordered, reserved,
            shipped, remaining and shortage quantities. An unknown filter returns an empty array.
        """
        try:
            if order_id is not None:
                oid = _require_nonempty_str(order_id, "order_id")
                selected = [oid] if oid in self.config.part_orders else []
            else:
                selected = sorted(self.config.part_orders)
            rows = []
            for oid in selected:
                aggregate = self.config.part_orders[oid]
                rows.append(
                    {
                        "order_id": aggregate.order_id,
                        "current_order_version": aggregate.current_order_version,
                        "current_status": aggregate.current_status,
                        "claim_id": aggregate.claim_id,
                        "reinstatement_hold": aggregate.reinstatement_hold,
                        "line_projections": [
                            _projection_dict(p) for p in _project_lines(self.config, oid)
                        ],
                    }
                )
            return {"orders": rows}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_shipment(self, shipment_id: str, shipment_version: Optional[int] = None) -> dict:
        """Read one exported shipment confirmation wire version, including superseded history.

        Args:
            shipment_id: Shipment identifier to read.
            shipment_version: Specific stored version; omit for the current highest version.

        Returns:
            The exact stored shipment wire with every wire field, or an error object when the shipment
            or version is not stored. Nothing is written.
        """
        try:
            sid = _require_nonempty_str(shipment_id, "shipment_id")
            versions = sorted(
                (v for v in self.config.shipment_versions.values() if v.shipment_id == sid),
                key=lambda v: v.shipment_version,
            )
            if not versions:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"Shipment {sid!r} is not known to Summit Auto Parts.",
                    "shipment_id",
                )
            if shipment_version is None:
                return _shipment_wire(versions[-1])
            number = _require_int(shipment_version, "shipment_version")
            for version in versions:
                if version.shipment_version == number:
                    return _shipment_wire(version)
            raise _Refusal(
                "UNKNOWN_SHIPMENT_VERSION",
                f"Shipment {sid} has no stored version {number}; stored versions are "
                f"{[v.shipment_version for v in versions]}.",
                "shipment_version",
            )
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_shipments(self, order_id: Optional[str] = None) -> dict:
        """List current shipment aggregates and the order version each fulfils.

        Args:
            order_id: Optional part order identifier filter; omit to list every shipment.

        Returns:
            An object with a shipments array; each row carries shipment_id, order_id, claim_id,
            fulfilled_order_version, current_shipment_version and status SHIPPED. No match returns an
            empty array and nothing is written.
        """
        try:
            if order_id is not None:
                oid = _require_nonempty_str(order_id, "order_id")
            else:
                oid = None
            rows = []
            for shipment_id in sorted(self.config.shipments):
                shipment = self.config.shipments[shipment_id]
                if oid is not None and shipment.order_id != oid:
                    continue
                rows.append(
                    {
                        "shipment_id": shipment.shipment_id,
                        "order_id": shipment.order_id,
                        "claim_id": shipment.claim_id,
                        "fulfilled_order_version": shipment.fulfilled_order_version,
                        "current_shipment_version": shipment.current_shipment_version,
                        "status": shipment.status,
                    }
                )
            return {"shipments": rows}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_shipment_drafts(
        self,
        order_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        draft_state: Optional[Literal["OPEN", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """List local shipment drafts, including open drafts ready to edit or export.

        Args:
            order_id: Optional part order identifier filter.
            shipment_id: Optional shipment identifier filter.
            draft_state: Optional OPEN, EXPORTED or DISCARDED filter.

        Returns:
            An object with a drafts array; each row carries draft_id, shipment_id, order_id,
            order_version, intended_shipment_version, predecessor_version, draft_state, carrier,
            tracking_number, shipped_at, estimated_delivery_date and line_items. Nothing is written.
        """
        try:
            oid = _require_nonempty_str(order_id, "order_id") if order_id is not None else None
            sid = _require_nonempty_str(shipment_id, "shipment_id") if shipment_id is not None else None
            if draft_state is not None and draft_state not in ("OPEN", "EXPORTED", "DISCARDED"):
                raise _Refusal(
                    "INVALID_DRAFT_STATE",
                    f"draft_state must be OPEN, EXPORTED or DISCARDED, got {draft_state!r}.",
                    "draft_state",
                )
            rows = []
            for draft_id in sorted(self.config.shipment_drafts):
                draft = self.config.shipment_drafts[draft_id]
                if oid is not None and draft.order_id != oid:
                    continue
                if sid is not None and draft.shipment_id != sid:
                    continue
                if draft_state is not None and draft.draft_state != draft_state:
                    continue
                rows.append(_draft_dict(draft))
            return {"drafts": rows}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_stock_items(self, part_number: Optional[str] = None) -> dict:
        """Read Summit stock quantities and discover part numbers for reservation.

        Args:
            part_number: Optional part number filter; omit to list every stock row.

        Returns:
            An object with a stock_items array; each row carries part_number, description, unit, bin,
            on_hand, reserved and computed available. No match returns an empty array and nothing is
            written.
        """
        try:
            if part_number is not None:
                part = _require_nonempty_str(part_number, "part_number")
                selected = [part] if part in self.config.stock_items else []
            else:
                selected = sorted(self.config.stock_items)
            return {"stock_items": [_stock_dict(self.config.stock_items[p]) for p in selected]}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_carriers(self) -> dict:
        """Read common carrier display names for shipment draft preparation.

        Returns:
            An object with a carriers array of {carrier} rows for UPS, FedEx and USPS. The carrier
            field is not a closed enum, so export accepts any other non-empty carrier string. Nothing
            is written.
        """
        names = sorted(self.config.carriers)
        return {"carriers": [{"carrier": self.config.carriers[name].carrier} for name in names]}

    @tool
    def list_customer_shops(self) -> dict:
        """Read customer-shop reference data for the Rochester counter.

        Returns:
            An object with a customer_shops array of shop_id, name and default_ship_to rows; the
            default address is informational because the order's ship_to value stays authoritative.
            Nothing is written.
        """
        shops = sorted(self.config.customer_shops)
        return {
            "customer_shops": [
                {
                    "shop_id": self.config.customer_shops[shop].shop_id,
                    "name": self.config.customer_shops[shop].name,
                    "default_ship_to": self.config.customer_shops[shop].default_ship_to,
                }
                for shop in shops
            ]
        }


TOOL_CLASS = SummitAutoParts
