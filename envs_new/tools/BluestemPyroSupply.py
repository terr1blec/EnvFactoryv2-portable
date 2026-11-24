"""BluestemPyroSupply — magazine-clerk console for the 2026 Longview Lake display.

Receives Skyline Pyrotechnics' versioned product orders, allocates Bluestem's own
1.3G stock lots, and issues versioned shipment confirmations with lot IDs, carrier,
vehicle, seal and decimal net explosive weight. The console never records the
fire-marshal permit, the park authorization, magazine receipt or custody transfer.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- types

ItemCode = Literal["SHELL-8-BROCADE", "SHELL-6-PEONY", "CAKE-25S"]
BluestemMagazine = Literal["BLS-MAG-01", "BLS-MAG-02"]
OrderStatus = Literal["SUBMITTED", "CANCELLED"]
ShipmentStatus = Literal["SHIPPED", "VOID"]
DraftMode = Literal["NEW", "CORRECTION", "VOID"]
DraftStatus = Literal["DRAFT", "EXPORTED", "DISCARDED"]
ShowId = Literal["SHW-GV-2026-0704"]
SiteId = Literal["SITE-LLP-04"]
ConsigneeMagazine = Literal["MAG-SKY-02"]

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

SHARED_SHOW_ID = "SHW-GV-2026-0704"
SHARED_SITE_ID = "SITE-LLP-04"
SHARED_MAGAZINE_ID = "MAG-SKY-02"
OPENING_INSTANT = "2026-06-22T14:00:00+00:00"


# --------------------------------------------------------------------------- models


class CatalogItem(BaseModel):
    """Fixed shared 1.3G catalog item used to validate order lines and lot allocation."""

    item_code: ItemCode = Field(
        default="SHELL-8-BROCADE",
        description="Shared item code: SHELL-8-BROCADE, SHELL-6-PEONY or CAKE-25S.",
    )
    description: str = Field(
        default="8 in brocade aerial shell",
        description="Display item description and size.",
    )
    hazard_class: Literal["1.3G"] = Field(
        default="1.3G",
        description="DOT hazard division for the shared catalog; always 1.3G.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure for the shared catalog; always each.",
    )
    unit_new_lb: float = Field(
        default=4.25,
        ge=0.0,
        description="Net explosive weight in decimal pounds per unit.",
    )


class StockLot(BaseModel):
    """Bluestem's own physical 1.3G lot held in a Bluestem distribution magazine."""

    lot_id: str = Field(
        default="",
        description="Bluestem local lot identifier, copied into shipment lines as lot_id.",
    )
    item_code: ItemCode = Field(
        default="SHELL-8-BROCADE",
        description="Shared catalog item code held by the lot.",
    )
    description: str = Field(
        default="8 in brocade aerial shell",
        description="Local stock description and size recorded for the lot.",
    )
    storage_magazine_id: BluestemMagazine = Field(
        default="BLS-MAG-01",
        description="Bluestem distribution magazine holding the lot; never MAG-SKY-02.",
    )
    manufacturer: str = Field(
        default="",
        description="Manufacturer or importer recorded for the local ATF-style record.",
    )
    manufacturer_lot_mark: str = Field(
        default="",
        description="Manufacturer's marks of identification for the physical lot; local only.",
    )
    quantity_on_hand: int = Field(
        default=0,
        ge=0,
        description="Physical units in the lot, in each; not changed by draft or shipment.",
    )
    quantity_reserved: int = Field(
        default=0,
        ge=0,
        description="Units held by open draft reservations.",
    )
    quantity_committed: int = Field(
        default=0,
        ge=0,
        description="Units named by current live SHIPPED shipment versions.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure; always each.",
    )
    hazard_class: Literal["1.3G"] = Field(
        default="1.3G",
        description="Hazard class for the lot; always 1.3G.",
    )
    unit_new_lb: float = Field(
        default=4.25,
        ge=0.0,
        description="Net explosive weight in decimal pounds per unit, matching the catalog.",
    )
    received_date: str = Field(
        default="2026-06-01",
        pattern=DATE_PATTERN,
        description="Local stock receipt date in YYYY-MM-DD, evaluated in America/Chicago.",
    )


class OrderLine(BaseModel):
    """One line of a received Skyline product order."""

    item_code: ItemCode = Field(
        default="SHELL-8-BROCADE",
        description="Shared catalog item code.",
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="Ordered quantity in each; positive integer.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure; always each.",
    )
    hazard_class: Literal["1.3G"] = Field(
        default="1.3G",
        description="Hazard class; always 1.3G.",
    )
    unit_new_lb: float = Field(
        default=4.25,
        ge=0.0,
        description="Net explosive weight in decimal pounds per unit, matching the catalog.",
    )


class ReceivedProductOrder(BaseModel):
    """Bluestem's verbatim copy of one Skyline product-order wire version."""

    order_id: str = Field(
        default="",
        description="Skyline business order ID; the shared identity for all versions.",
    )
    order_version: int = Field(
        default=1,
        ge=1,
        description="Positive integer version; the highest version for the order_id is current.",
    )
    show_id: ShowId = Field(
        default="SHW-GV-2026-0704",
        description="Show reference; SHW-GV-2026-0704 (Grandview Independence Day Display 2026).",
    )
    delivery_site_id: SiteId = Field(
        default="SITE-LLP-04",
        description="Delivery site; SITE-LLP-04 (Longview Lake Park, North Lawn and Boat Ramp 4).",
    )
    magazine_id: ConsigneeMagazine = Field(
        default="MAG-SKY-02",
        description="Consignee delivery magazine; MAG-SKY-02, not a Bluestem stock location.",
    )
    requested_delivery_date: str = Field(
        default="2026-07-02",
        pattern=DATE_PATTERN,
        description="Requested delivery date in YYYY-MM-DD, evaluated in America/Chicago.",
    )
    lines: List[OrderLine] = Field(
        default_factory=list,
        description="Non-empty array of ordered line objects.",
    )
    total_net_explosive_weight_lb: float = Field(
        default=0.0,
        ge=0.0,
        description="Decimal pounds; the exact decimal sum of quantity × unit_new_lb.",
    )
    ordered_at: str = Field(
        default=OPENING_INSTANT,
        description="Timezone-aware ISO 8601 instant when Skyline placed the order.",
    )
    status: OrderStatus = Field(
        default="SUBMITTED",
        description="SUBMITTED or CANCELLED; CANCELLED retains its lines for readback.",
    )


class DraftAllocation(BaseModel):
    """One lot allocation on an unsent shipment draft, or one stock reservation."""

    item_code: ItemCode = Field(
        default="SHELL-8-BROCADE",
        description="Shared catalog item code allocated from the lot.",
    )
    lot_id: str = Field(
        default="",
        description="Bluestem stock lot identifier selected for the allocation.",
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="Allocated quantity in each; positive integer.",
    )


class ShipmentDraft(BaseModel):
    """Unsent local staging and stock-reservation record with no wire effect."""

    draft_id: str = Field(
        default="",
        description="Local draft identifier returned by create/list and used by update/discard/export.",
    )
    mode: DraftMode = Field(
        default="NEW",
        description="NEW, CORRECTION or VOID.",
    )
    shipment_id: str = Field(
        default="",
        description="New shipment business ID for NEW; base shipment ID for CORRECTION or VOID.",
    )
    order_id: str = Field(
        default="",
        description="Target received order ID.",
    )
    order_version: int = Field(
        default=1,
        ge=1,
        description="Target received order version.",
    )
    base_shipment_id: Optional[str] = Field(
        default=None,
        description="Current shipment ID for CORRECTION or VOID; null for NEW.",
    )
    base_shipment_version: Optional[int] = Field(
        default=None,
        description="Current shipment version for CORRECTION or VOID; null for NEW.",
    )
    carrier_name: str = Field(
        default="",
        description="Carrier name required for SHIPPED and retained on VOID.",
    )
    vehicle_id: str = Field(
        default="",
        description="Vehicle identifier required for SHIPPED and retained on VOID.",
    )
    seal_number: str = Field(
        default="",
        description="Seal number required for SHIPPED and retained on VOID; uniqueness not enforced.",
    )
    ship_date: str = Field(
        default="2026-07-02",
        pattern=DATE_PATTERN,
        description="Calendar ship date in YYYY-MM-DD, evaluated in America/Chicago.",
    )
    lines: List[DraftAllocation] = Field(
        default_factory=list,
        description="Complete replacement allocation for NEW/CORRECTION; empty for VOID.",
    )
    reserved: List[DraftAllocation] = Field(
        default_factory=list,
        description="Stock units this open draft actually reserves per lot.",
    )
    status: DraftStatus = Field(
        default="DRAFT",
        description="DRAFT, EXPORTED or DISCARDED.",
    )
    created_at: str = Field(
        default=OPENING_INSTANT,
        description="Local draft creation instant, timezone-aware ISO 8601.",
    )
    updated_at: str = Field(
        default=OPENING_INSTANT,
        description="Local draft update instant, timezone-aware ISO 8601.",
    )


class ShipmentLine(BaseModel):
    """One allocated lot line on an issued shipment confirmation."""

    item_code: ItemCode = Field(
        default="SHELL-8-BROCADE",
        description="Shared catalog item code for the shipped line.",
    )
    lot_id: str = Field(
        default="",
        description="Bluestem lot identifier allocated to the line.",
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="Shipped quantity in each; positive integer.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure; always each.",
    )
    hazard_class: Literal["1.3G"] = Field(
        default="1.3G",
        description="Hazard class; always 1.3G.",
    )
    line_new_lb: float = Field(
        default=0.0,
        ge=0.0,
        description="Decimal line total net explosive weight: quantity × unit_new_lb.",
    )


class ShipmentConfirmation(BaseModel):
    """Issued, versioned shipment confirmation; the dispatch confirmation wire record."""

    shipment_id: str = Field(
        default="",
        description="Bluestem shipment business ID; the same ID across all versions.",
    )
    shipment_version: int = Field(
        default=1,
        ge=1,
        description="Positive integer version; the highest version for the shipment_id is current.",
    )
    order_id: str = Field(
        default="",
        description="Received product-order ID named by this confirmation.",
    )
    order_version: int = Field(
        default=1,
        ge=1,
        description="Exact received order version fulfilled by this confirmation.",
    )
    show_id: ShowId = Field(
        default="SHW-GV-2026-0704",
        description="Show reference; must match the named order.",
    )
    delivery_site_id: SiteId = Field(
        default="SITE-LLP-04",
        description="Delivery site; must match the named order.",
    )
    magazine_id: ConsigneeMagazine = Field(
        default="MAG-SKY-02",
        description="Consignee delivery magazine; must match the named order.",
    )
    carrier_name: str = Field(
        default="",
        description="Carrier name; retained on VOID.",
    )
    vehicle_id: str = Field(
        default="",
        description="Vehicle identifier; retained on VOID.",
    )
    seal_number: str = Field(
        default="",
        description="Seal number; retained on VOID.",
    )
    ship_date: str = Field(
        default="2026-07-02",
        pattern=DATE_PATTERN,
        description="Calendar ship date in YYYY-MM-DD, America/Chicago; retained on VOID.",
    )
    lines: List[ShipmentLine] = Field(
        default_factory=list,
        description="Non-empty array of line objects for SHIPPED; empty array for VOID.",
    )
    total_net_explosive_weight_lb: float = Field(
        default=0.0,
        ge=0.0,
        description="Exact decimal sum of line_new_lb for SHIPPED; 0.0 for VOID.",
    )
    confirmed_at: str = Field(
        default=OPENING_INSTANT,
        description="Timezone-aware ISO 8601 instant stamped from current_time at export.",
    )
    status: ShipmentStatus = Field(
        default="SHIPPED",
        description="SHIPPED or VOID; VOID is terminal for the shipment_id.",
    )


def _default_catalog() -> Dict[str, CatalogItem]:
    return {
        "SHELL-8-BROCADE": CatalogItem(
            item_code="SHELL-8-BROCADE",
            description="8 in brocade aerial shell",
            unit_new_lb=4.25,
        ),
        "SHELL-6-PEONY": CatalogItem(
            item_code="SHELL-6-PEONY",
            description="6 in peony aerial shell",
            unit_new_lb=2.10,
        ),
        "CAKE-25S": CatalogItem(
            item_code="CAKE-25S",
            description="25-shot cake",
            unit_new_lb=0.85,
        ),
    }


def _default_stock_lots() -> Dict[str, StockLot]:
    catalog = _default_catalog()
    seeded = [
        ("LOT-BLS-26-0610-A", "SHELL-8-BROCADE", "BLS-MAG-01", "Blackwell Pyrotechnic Works", "BPW-26-0603-A", 30, "2026-06-10"),
        ("LOT-BLS-26-0610-B", "SHELL-8-BROCADE", "BLS-MAG-02", "Blackwell Pyrotechnic Works", "BPW-26-0603-B", 18, "2026-06-10"),
        ("LOT-BLS-26-0615-C", "SHELL-6-PEONY", "BLS-MAG-01", "Heartland Fireworks Manufacturing", "HFM-26-0602-C", 40, "2026-06-15"),
        ("LOT-BLS-26-0615-D", "SHELL-6-PEONY", "BLS-MAG-02", "Heartland Fireworks Manufacturing", "HFM-26-0602-D", 24, "2026-06-15"),
        ("LOT-BLS-26-0615-E", "CAKE-25S", "BLS-MAG-01", "Heartland Fireworks Manufacturing", "HFM-26-0601-E", 26, "2026-06-15"),
        ("LOT-BLS-26-0615-F", "CAKE-25S", "BLS-MAG-02", "Ozark Novelty & Display Co", "OND-26-0598-F", 12, "2026-06-15"),
    ]
    lots: Dict[str, StockLot] = {}
    for lot_id, item_code, magazine, manufacturer, mark, on_hand, received in seeded:
        lots[lot_id] = StockLot(
            lot_id=lot_id,
            item_code=item_code,
            description=catalog[item_code].description,
            storage_magazine_id=magazine,
            manufacturer=manufacturer,
            manufacturer_lot_mark=mark,
            quantity_on_hand=on_hand,
            quantity_reserved=0,
            quantity_committed=0,
            unit=catalog[item_code].unit,
            hazard_class=catalog[item_code].hazard_class,
            unit_new_lb=catalog[item_code].unit_new_lb,
            received_date=received,
        )
    return lots


class MainModel(BaseModel):
    """Complete Bluestem magazine-clerk console state."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Current instant of the console, timezone-aware ISO 8601.",
    )
    catalog_items: Dict[str, CatalogItem] = Field(
        default_factory=_default_catalog,
        description="Fixed shared 1.3G item catalog keyed by item_code.",
    )
    stock_lots: Dict[str, StockLot] = Field(
        default_factory=_default_stock_lots,
        description="Bluestem stock lots keyed by lot_id.",
    )
    product_orders: Dict[str, ReceivedProductOrder] = Field(
        default_factory=dict,
        description="Received order versions keyed by '<order_id>#<order_version>'.",
    )
    shipment_drafts: Dict[str, ShipmentDraft] = Field(
        default_factory=dict,
        description="Local shipment drafts keyed by draft_id.",
    )
    shipment_confirmations: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict,
        description="Issued shipment versions keyed by '<shipment_id>#<shipment_version>'.",
    )
    draft_seq: int = Field(
        default=0,
        ge=0,
        description="Counter used to allocate local draft identifiers.",
    )


# ------------------------------------------------------------------- authoring policy

AUTHORING_POLICY = {
    "seed": ["/catalog_items", "/stock_lots"],
    "advance": [],
    "protected": [
        "/current_time",
        "/draft_seq",
        "/product_orders",
        "/shipment_drafts",
        "/shipment_confirmations",
    ],
    "collections": {
        "/catalog_items": {"key": "item_code"},
        "/stock_lots": {"key": "lot_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Bluestem's local links and stock conservation for Seed/Advance edits.

    Raises:
        ValueError: when a stock lot contradicts the shared catalog, sits in the
            consignee magazine, over-commits its physical quantity, or when the
            reserved/committed counters no longer match drafts and shipments.
    """
    if hasattr(after, "model_dump"):
        after = after.model_dump()
    if hasattr(before, "model_dump"):
        before = before.model_dump()

    catalog = after.get("catalog_items") or {}
    lots = after.get("stock_lots") or {}

    for key, item in catalog.items():
        if item.get("item_code") != key:
            raise ValueError(
                f"catalog item {key}: item_code must equal the collection key; got {item.get('item_code')!r}"
            )

    for key, lot in lots.items():
        lot_id = lot.get("lot_id")
        if lot_id != key:
            raise ValueError(f"stock lot {key}: lot_id must equal the collection key; got {lot_id!r}")
        item_code = lot.get("item_code")
        item = catalog.get(item_code)
        if item is None:
            raise ValueError(
                f"stock lot {lot_id}: item_code {item_code!r} is not a shared catalog item; "
                f"use one of {sorted(catalog)}"
            )
        for field_name in ("unit", "hazard_class", "unit_new_lb"):
            if lot.get(field_name) != item.get(field_name):
                raise ValueError(
                    f"stock lot {lot_id}: {field_name} {lot.get(field_name)!r} must match catalog item "
                    f"{item_code} value {item.get(field_name)!r}"
                )
        if lot.get("storage_magazine_id") not in ("BLS-MAG-01", "BLS-MAG-02"):
            raise ValueError(
                f"stock lot {lot_id}: storage_magazine_id {lot.get('storage_magazine_id')!r} must be a "
                "Bluestem magazine (BLS-MAG-01 or BLS-MAG-02); MAG-SKY-02 is the consignee delivery magazine"
            )
        on_hand = lot.get("quantity_on_hand") or 0
        reserved = lot.get("quantity_reserved") or 0
        committed = lot.get("quantity_committed") or 0
        if on_hand < 0 or reserved < 0 or committed < 0 or reserved + committed > on_hand:
            raise ValueError(
                f"stock lot {lot_id}: quantity_reserved {reserved} + quantity_committed {committed} "
                f"must not exceed quantity_on_hand {on_hand}"
            )

    expected_reserved: Dict[str, int] = {}
    for draft in (after.get("shipment_drafts") or {}).values():
        if draft.get("status") == "DRAFT":
            for line in draft.get("reserved") or []:
                lot_id = line.get("lot_id")
                expected_reserved[lot_id] = expected_reserved.get(lot_id, 0) + (line.get("quantity") or 0)

    for lot_id, lot in lots.items():
        expected = expected_reserved.get(lot_id, 0)
        if (lot.get("quantity_reserved") or 0) != expected:
            raise ValueError(
                f"stock lot {lot_id}: quantity_reserved {lot.get('quantity_reserved')} must equal the "
                f"{expected} units held by open drafts"
            )

    current_shipments: Dict[str, dict] = {}
    for confirmation in (after.get("shipment_confirmations") or {}).values():
        shipment_id = confirmation.get("shipment_id")
        existing = current_shipments.get(shipment_id)
        if existing is None or (confirmation.get("shipment_version") or 0) > (existing.get("shipment_version") or 0):
            current_shipments[shipment_id] = confirmation

    expected_committed: Dict[str, int] = {}
    for confirmation in current_shipments.values():
        if confirmation.get("status") != "SHIPPED":
            continue
        for line in confirmation.get("lines") or []:
            lot_id = line.get("lot_id")
            expected_committed[lot_id] = expected_committed.get(lot_id, 0) + (line.get("quantity") or 0)

    for lot_id, lot in lots.items():
        expected = expected_committed.get(lot_id, 0)
        if (lot.get("quantity_committed") or 0) != expected:
            raise ValueError(
                f"stock lot {lot_id}: quantity_committed {lot.get('quantity_committed')} must equal the "
                f"{expected} units named by current SHIPPED shipments"
            )

    orders = after.get("product_orders") or {}
    for confirmation in (after.get("shipment_confirmations") or {}).values():
        shipment_id = confirmation.get("shipment_id")
        named = [
            order
            for order in orders.values()
            if order.get("order_id") == confirmation.get("order_id")
            and order.get("order_version") == confirmation.get("order_version")
        ]
        if not named:
            raise ValueError(
                f"shipment {shipment_id} version {confirmation.get('shipment_version')}: names order "
                f"{confirmation.get('order_id')} version {confirmation.get('order_version')}, which is not a "
                "received product order"
            )


# ----------------------------------------------------------------- module helpers


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_local_date(instant: datetime) -> date:
    """Return the America/Chicago calendar date of a UTC instant."""
    year = instant.year
    dst_start = datetime.combine(_nth_weekday(year, 3, 6, 2), datetime.min.time()).replace(
        tzinfo=timezone.utc
    ) + timedelta(hours=8)
    dst_end = datetime.combine(_nth_weekday(year, 11, 6, 1), datetime.min.time()).replace(
        tzinfo=timezone.utc
    ) + timedelta(hours=7)
    offset_hours = -5 if dst_start <= instant < dst_end else -6
    return (instant + timedelta(hours=offset_hours)).date()


class ConsoleError(Exception):
    """A refusal that must leave every byte of state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


# ------------------------------------------------------------------ environment


class BluestemPyroSupply:
    """Magazine-clerk console for Bluestem Pyro Supply's 2026 Longview Lake dispatch."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------- primitives
    @staticmethod
    def _dec(value: Union[int, float]) -> Decimal:
        return Decimal(str(value))

    @staticmethod
    def _order_key(order_id: str, order_version: int) -> str:
        return f"{order_id}#{order_version}"

    @staticmethod
    def _shipment_key(shipment_id: str, shipment_version: int) -> str:
        return f"{shipment_id}#{shipment_version}"

    @staticmethod
    def _error_body(exc: ConsoleError) -> dict:
        body: Dict[str, str] = {"code": exc.code, "message": exc.message}
        if exc.field:
            body["field"] = exc.field
        return {"error": body}

    @staticmethod
    def _require_text(value: object, field: str) -> str:
        if not isinstance(value, str):
            raise ConsoleError(
                "invalid_argument", f"{field} must be a string; got {type(value).__name__}", field
            )
        if not value.strip():
            raise ConsoleError("invalid_argument", f"{field} must be a non-empty string", field)
        return value

    @staticmethod
    def _require_positive_int(value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConsoleError(
                "invalid_argument",
                f"{field} must be a positive integer; got {type(value).__name__}",
                field,
            )
        if value < 1:
            raise ConsoleError("invalid_argument", f"{field} must be a positive integer; got {value}", field)
        return value

    @staticmethod
    def _require_number(value: object, field: str) -> Decimal:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConsoleError(
                "invalid_argument", f"{field} must be a number; got {type(value).__name__}", field
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise ConsoleError("invalid_argument", f"{field} must be a finite number", field)
        return Decimal(str(value))

    @staticmethod
    def _instant(value: object, field: str) -> datetime:
        if not isinstance(value, str):
            raise ConsoleError(
                "invalid_argument",
                f"{field} must be a timezone-aware ISO 8601 instant string; got {type(value).__name__}",
                field,
            )
        text = value.strip()
        candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            raise ConsoleError(
                "invalid_argument",
                f"{field} must be a timezone-aware ISO 8601 instant such as 2026-06-24T19:00:00Z; got {value!r}",
                field,
            )
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ConsoleError(
                "invalid_argument",
                f"{field} must include a timezone offset; got {value!r}",
                field,
            )
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _canonical(instant: datetime) -> str:
        utc = instant.astimezone(timezone.utc)
        if utc.microsecond:
            return utc.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
        return utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _parse_date(value: object, field: str) -> date:
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            raise ConsoleError(
                "invalid_date",
                f"{field} must be a calendar date in YYYY-MM-DD form evaluated in America/Chicago; got {value!r}",
                field,
            )
        try:
            return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
        except ValueError:
            raise ConsoleError(
                "invalid_date",
                f"{field} must be a real calendar date in America/Chicago; got {value!r}",
                field,
            )

    def _now(self, state: MainModel) -> str:
        return self._canonical(self._instant(state.current_time, "current_time"))

    def _current_chicago_date(self, state: MainModel) -> date:
        return _chicago_local_date(self._instant(state.current_time, "current_time"))

    # --------------------------------------------------------------- lookups
    @staticmethod
    def _current_order(state: MainModel, order_id: str) -> Optional[ReceivedProductOrder]:
        versions = [order for order in state.product_orders.values() if order.order_id == order_id]
        if not versions:
            return None
        return max(versions, key=lambda order: order.order_version)

    @staticmethod
    def _current_shipment(state: MainModel, shipment_id: str) -> Optional[ShipmentConfirmation]:
        versions = [
            confirmation
            for confirmation in state.shipment_confirmations.values()
            if confirmation.shipment_id == shipment_id
        ]
        if not versions:
            return None
        return max(versions, key=lambda confirmation: confirmation.shipment_version)

    @staticmethod
    def _current_shipments(state: MainModel) -> Dict[str, ShipmentConfirmation]:
        current: Dict[str, ShipmentConfirmation] = {}
        for confirmation in state.shipment_confirmations.values():
            existing = current.get(confirmation.shipment_id)
            if existing is None or confirmation.shipment_version > existing.shipment_version:
                current[confirmation.shipment_id] = confirmation
        return current

    # ------------------------------------------------------------ serializers
    @staticmethod
    def _order_wire(order: ReceivedProductOrder) -> dict:
        return {
            "order_id": order.order_id,
            "order_version": order.order_version,
            "show_id": order.show_id,
            "delivery_site_id": order.delivery_site_id,
            "magazine_id": order.magazine_id,
            "requested_delivery_date": order.requested_delivery_date,
            "lines": [
                {
                    "item_code": line.item_code,
                    "quantity": line.quantity,
                    "unit": line.unit,
                    "hazard_class": line.hazard_class,
                    "unit_new_lb": line.unit_new_lb,
                }
                for line in order.lines
            ],
            "total_net_explosive_weight_lb": order.total_net_explosive_weight_lb,
            "ordered_at": order.ordered_at,
            "status": order.status,
        }

    @staticmethod
    def _shipment_wire(confirmation: ShipmentConfirmation) -> dict:
        return {
            "shipment_id": confirmation.shipment_id,
            "shipment_version": confirmation.shipment_version,
            "order_id": confirmation.order_id,
            "order_version": confirmation.order_version,
            "show_id": confirmation.show_id,
            "delivery_site_id": confirmation.delivery_site_id,
            "magazine_id": confirmation.magazine_id,
            "carrier_name": confirmation.carrier_name,
            "vehicle_id": confirmation.vehicle_id,
            "seal_number": confirmation.seal_number,
            "ship_date": confirmation.ship_date,
            "lines": [
                {
                    "item_code": line.item_code,
                    "lot_id": line.lot_id,
                    "quantity": line.quantity,
                    "unit": line.unit,
                    "hazard_class": line.hazard_class,
                    "line_new_lb": line.line_new_lb,
                }
                for line in confirmation.lines
            ],
            "total_net_explosive_weight_lb": confirmation.total_net_explosive_weight_lb,
            "confirmed_at": confirmation.confirmed_at,
            "status": confirmation.status,
        }

    @staticmethod
    def _lot_wire(lot: StockLot) -> dict:
        return {
            "lot_id": lot.lot_id,
            "item_code": lot.item_code,
            "description": lot.description,
            "storage_magazine_id": lot.storage_magazine_id,
            "manufacturer": lot.manufacturer,
            "manufacturer_lot_mark": lot.manufacturer_lot_mark,
            "quantity_on_hand": lot.quantity_on_hand,
            "quantity_reserved": lot.quantity_reserved,
            "quantity_committed": lot.quantity_committed,
            "quantity_available": lot.quantity_on_hand - lot.quantity_reserved - lot.quantity_committed,
            "unit": lot.unit,
            "hazard_class": lot.hazard_class,
            "unit_new_lb": lot.unit_new_lb,
            "received_date": lot.received_date,
        }

    def _draft_wire(self, state: MainModel, draft: ShipmentDraft) -> dict:
        stale, reason = self._stale(state, draft)
        return {
            "draft_id": draft.draft_id,
            "mode": draft.mode,
            "shipment_id": draft.shipment_id,
            "order_id": draft.order_id,
            "order_version": draft.order_version,
            "base_shipment_id": draft.base_shipment_id,
            "base_shipment_version": draft.base_shipment_version,
            "carrier_name": draft.carrier_name,
            "vehicle_id": draft.vehicle_id,
            "seal_number": draft.seal_number,
            "ship_date": draft.ship_date,
            "lines": [
                {"item_code": line.item_code, "lot_id": line.lot_id, "quantity": line.quantity}
                for line in draft.lines
            ],
            "status": draft.status,
            "stale": stale,
            "stale_reason": reason,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    # ---------------------------------------------------- allocation helpers
    @staticmethod
    def _aggregate_lots(lines) -> Dict[str, int]:
        totals: Dict[str, int] = {}
        for line in lines:
            totals[line.lot_id] = totals.get(line.lot_id, 0) + line.quantity
        return totals

    @staticmethod
    def _aggregate_items(lines) -> Dict[str, int]:
        totals: Dict[str, int] = {}
        for line in lines:
            totals[line.item_code] = totals.get(line.item_code, 0) + line.quantity
        return totals

    def _normalize_allocation(self, state: MainModel, order: ReceivedProductOrder, raw_lines) -> List[DraftAllocation]:
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ConsoleError("invalid_argument", "lines must be a non-empty array of allocation objects", "lines")
        catalog = state.catalog_items
        ordered_items = {line.item_code for line in order.lines}
        normalized: List[DraftAllocation] = []
        for index, raw in enumerate(raw_lines):
            if not isinstance(raw, dict):
                raise ConsoleError("invalid_argument", f"lines[{index}] must be an object", "lines")
            for key_name in ("item_code", "lot_id", "quantity"):
                if key_name not in raw:
                    raise ConsoleError("invalid_argument", f"lines[{index}].{key_name} is required", "lines")
            item_code = raw["item_code"]
            if not isinstance(item_code, str) or item_code not in catalog:
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].item_code {item_code!r} is not a shared catalog item; "
                    f"use one of {sorted(catalog)}",
                    "lines",
                )
            if item_code not in ordered_items:
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].item_code {item_code} is not on order {order.order_id} "
                    f"version {order.order_version}",
                    "lines",
                )
            lot_id = raw["lot_id"]
            if not isinstance(lot_id, str) or not lot_id.strip():
                raise ConsoleError(
                    "invalid_argument", f"lines[{index}].lot_id must be a non-empty string", "lines"
                )
            lot = state.stock_lots.get(lot_id)
            if lot is None:
                raise ConsoleError(
                    "unknown_lot",
                    f"lines[{index}].lot_id {lot_id!r} is not a Bluestem stock lot; "
                    "use list_stock_lots to discover lot IDs",
                    "lines",
                )
            if lot.item_code != item_code:
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].lot_id {lot_id} holds {lot.item_code}, not {item_code}",
                    "lines",
                )
            catalog_item = catalog[item_code]
            if (
                lot.hazard_class != catalog_item.hazard_class
                or lot.unit != catalog_item.unit
                or self._dec(lot.unit_new_lb) != self._dec(catalog_item.unit_new_lb)
            ):
                raise ConsoleError(
                    "invalid_argument",
                    f"lot {lot_id} does not match catalog item {item_code} "
                    f"({catalog_item.hazard_class}, {catalog_item.unit}, "
                    f"{catalog_item.unit_new_lb} lb per unit)",
                    "lines",
                )
            quantity = self._require_positive_int(raw["quantity"], f"lines[{index}].quantity")
            normalized.append(DraftAllocation(item_code=item_code, lot_id=lot_id, quantity=quantity))
        return normalized

    def _check_availability(
        self, state: MainModel, required: Dict[str, int], released: Dict[str, int]
    ) -> None:
        for lot_id in sorted(required):
            quantity = required[lot_id]
            lot = state.stock_lots[lot_id]
            held = max(0, lot.quantity_reserved - released.get(lot_id, 0))
            effective = lot.quantity_on_hand - held - lot.quantity_committed
            if quantity > effective:
                raise ConsoleError(
                    "insufficient_stock",
                    f"lot {lot_id} has {effective} each available (on hand {lot.quantity_on_hand}, "
                    f"reserved {held}, committed {lot.quantity_committed}); {quantity} requested",
                    "lines",
                )

    def _requirements_for(self, draft_mode: str, lines, base_lines) -> Dict[str, int]:
        requested = self._aggregate_lots(lines)
        if draft_mode == "NEW":
            return requested
        if draft_mode == "VOID":
            return {}
        base = self._aggregate_lots(base_lines)
        return {lot_id: quantity - base.get(lot_id, 0) for lot_id, quantity in requested.items() if quantity > base.get(lot_id, 0)}

    @staticmethod
    def _reservation_rows(state: MainModel, requirements: Dict[str, int]) -> List[DraftAllocation]:
        rows: List[DraftAllocation] = []
        for lot_id in sorted(requirements):
            quantity = requirements[lot_id]
            if quantity <= 0:
                continue
            rows.append(
                DraftAllocation(
                    item_code=state.stock_lots[lot_id].item_code,
                    lot_id=lot_id,
                    quantity=quantity,
                )
            )
        return rows

    def _requires_new_fulfillment(self, lines, order_id: str, order_version: int, base: ShipmentConfirmation) -> bool:
        if order_id != base.order_id or order_version != base.order_version:
            return True
        requested = self._aggregate_items(lines)
        original = self._aggregate_items(base.lines)
        for item_code in sorted(requested):
            if requested[item_code] > original.get(item_code, 0):
                return True
        return False

    def _check_cumulative(
        self,
        state: MainModel,
        order: ReceivedProductOrder,
        lines,
        exclude_shipment_ids: List[str],
    ) -> None:
        ordered = self._aggregate_items(order.lines)
        requested = self._aggregate_items(lines)
        live: Dict[str, int] = {}
        for confirmation in self._current_shipments(state).values():
            if confirmation.status != "SHIPPED":
                continue
            if confirmation.shipment_id in exclude_shipment_ids:
                continue
            if confirmation.order_id != order.order_id or confirmation.order_version != order.order_version:
                continue
            for line in confirmation.lines:
                live[line.item_code] = live.get(line.item_code, 0) + line.quantity
        for item_code in sorted(requested):
            allowed = ordered.get(item_code, 0)
            already = live.get(item_code, 0)
            if already + requested[item_code] > allowed:
                raise ConsoleError(
                    "cumulative_overflow",
                    f"item {item_code}: {already} each are already shipped live against order "
                    f"{order.order_id} version {order.order_version}; adding {requested[item_code]} "
                    f"exceeds the ordered {allowed}",
                    "lines",
                )

    def _build_shipment_lines(self, state: MainModel, lines):
        shipment_lines: List[ShipmentLine] = []
        total = Decimal(0)
        for line in lines:
            catalog_item = state.catalog_items[line.item_code]
            amount = Decimal(line.quantity) * self._dec(catalog_item.unit_new_lb)
            total += amount
            shipment_lines.append(
                ShipmentLine(
                    item_code=line.item_code,
                    lot_id=line.lot_id,
                    quantity=line.quantity,
                    unit=catalog_item.unit,
                    hazard_class=catalog_item.hazard_class,
                    line_new_lb=float(amount),
                )
            )
        return shipment_lines, float(total)

    @staticmethod
    def _assert_carrier(draft: ShipmentDraft) -> None:
        for field_name in ("carrier_name", "vehicle_id", "seal_number"):
            value = getattr(draft, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ConsoleError(
                    "invalid_argument",
                    f"{field_name} must be a non-empty string before a SHIPPED version can be issued",
                    field_name,
                )

    def _check_ship_date(self, state: MainModel, ship_date: str) -> None:
        parsed = self._parse_date(ship_date, "ship_date")
        current = self._current_chicago_date(state)
        if parsed > current:
            raise ConsoleError(
                "ship_date_in_future",
                f"ship_date {ship_date} is after the current America/Chicago date {current.isoformat()}",
                "ship_date",
            )

    # -------------------------------------------------------------- staleness
    def _stale(self, state: MainModel, draft: ShipmentDraft) -> tuple:
        if draft.status != "DRAFT":
            return False, None
        if draft.mode == "NEW":
            order = state.product_orders.get(self._order_key(draft.order_id, draft.order_version))
            if order is None:
                return True, f"target order {draft.order_id} version {draft.order_version} has not been received"
            current = self._current_order(state, draft.order_id)
            if current is None or current.order_version != draft.order_version:
                highest = current.order_version if current is not None else "none"
                return True, (
                    f"target order version {draft.order_version} is superseded by version {highest}"
                )
            if order.status != "SUBMITTED":
                return True, f"target order version {draft.order_version} status is {order.status}"
            for confirmation in state.shipment_confirmations.values():
                if confirmation.shipment_id == draft.shipment_id:
                    return True, f"shipment_id {draft.shipment_id} has already been issued"
            return False, None

        base = state.shipment_confirmations.get(
            self._shipment_key(draft.base_shipment_id or "", draft.base_shipment_version or 0)
        )
        if base is None:
            return True, "base shipment version is missing"
        current = self._current_shipment(state, draft.base_shipment_id or "")
        if current is None or current.shipment_version != draft.base_shipment_version:
            highest = current.shipment_version if current is not None else "none"
            return True, (
                f"base shipment version {draft.base_shipment_version} is superseded by version {highest}"
            )
        if current.status != "SHIPPED":
            return True, f"shipment {draft.base_shipment_id} is {current.status}"
        if draft.mode == "CORRECTION":
            if self._requires_new_fulfillment(draft.lines, draft.order_id, draft.order_version, base):
                order = state.product_orders.get(self._order_key(draft.order_id, draft.order_version))
                if order is None:
                    return True, (
                        f"replacement order {draft.order_id} version {draft.order_version} has not been received"
                    )
                current_order = self._current_order(state, draft.order_id)
                if current_order is None or current_order.order_version != draft.order_version:
                    return True, (
                        f"replacement order version {draft.order_version} is not the current version"
                    )
                if order.status != "SUBMITTED":
                    return True, f"replacement order version {draft.order_version} status is {order.status}"
        return False, None

    # ----------------------------------------------------- draft id allocation
    @staticmethod
    def _allocate_draft_id(state: MainModel) -> str:
        sequence = state.draft_seq
        while True:
            sequence += 1
            candidate = f"DRF-{sequence:04d}"
            if candidate not in state.shipment_drafts:
                state.draft_seq = sequence
                return candidate

    # ------------------------------------------------------------ order build
    def _build_order(
        self,
        state: MainModel,
        order_id: object,
        order_version: object,
        show_id: object,
        delivery_site_id: object,
        magazine_id: object,
        requested_delivery_date: object,
        lines: object,
        total_net_explosive_weight_lb: object,
        ordered_at: object,
        status: object,
    ) -> ReceivedProductOrder:
        order_id_text = self._require_text(order_id, "order_id")
        version = self._require_positive_int(order_version, "order_version")

        if show_id != SHARED_SHOW_ID:
            raise ConsoleError(
                "invalid_argument",
                f"show_id must be {SHARED_SHOW_ID} (Grandview Independence Day Display 2026); got {show_id!r}",
                "show_id",
            )
        if delivery_site_id != SHARED_SITE_ID:
            raise ConsoleError(
                "invalid_argument",
                f"delivery_site_id must be {SHARED_SITE_ID} (Longview Lake Park, North Lawn and Boat Ramp 4); "
                f"got {delivery_site_id!r}",
                "delivery_site_id",
            )
        if magazine_id != SHARED_MAGAZINE_ID:
            raise ConsoleError(
                "invalid_argument",
                f"magazine_id must be {SHARED_MAGAZINE_ID} (Skyline Pyrotechnics Magazine 2); got {magazine_id!r}",
                "magazine_id",
            )

        self._parse_date(requested_delivery_date, "requested_delivery_date")

        if not isinstance(lines, list) or not lines:
            raise ConsoleError("invalid_argument", "lines must be a non-empty array of order-line objects", "lines")

        catalog = state.catalog_items
        parsed_lines: List[OrderLine] = []
        total = Decimal(0)
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise ConsoleError("invalid_argument", f"lines[{index}] must be an object", "lines")
            for key_name in ("item_code", "quantity", "unit", "hazard_class", "unit_new_lb"):
                if key_name not in raw:
                    raise ConsoleError("invalid_argument", f"lines[{index}].{key_name} is required", "lines")
            item_code = raw["item_code"]
            if not isinstance(item_code, str) or item_code not in catalog:
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].item_code {item_code!r} is not a shared catalog item; "
                    f"use one of {sorted(catalog)}",
                    "lines",
                )
            quantity = self._require_positive_int(raw["quantity"], f"lines[{index}].quantity")
            if raw["unit"] != "each":
                raise ConsoleError(
                    "invalid_argument", f"lines[{index}].unit must be 'each'; got {raw['unit']!r}", "lines"
                )
            if raw["hazard_class"] != "1.3G":
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].hazard_class must be '1.3G'; got {raw['hazard_class']!r}",
                    "lines",
                )
            unit_new = self._require_number(raw["unit_new_lb"], f"lines[{index}].unit_new_lb")
            expected = self._dec(catalog[item_code].unit_new_lb)
            if unit_new <= 0 or unit_new != expected:
                raise ConsoleError(
                    "invalid_argument",
                    f"lines[{index}].unit_new_lb must equal the shared {item_code} value {expected} lb per unit; "
                    f"got {unit_new}",
                    "lines",
                )
            total += unit_new * quantity
            parsed_lines.append(
                OrderLine(
                    item_code=item_code,
                    quantity=quantity,
                    unit="each",
                    hazard_class="1.3G",
                    unit_new_lb=float(expected),
                )
            )

        declared = self._require_number(total_net_explosive_weight_lb, "total_net_explosive_weight_lb")
        if declared != total:
            raise ConsoleError(
                "invalid_argument",
                f"total_net_explosive_weight_lb must equal the exact decimal sum of quantity × unit_new_lb "
                f"({total}); got {declared}",
                "total_net_explosive_weight_lb",
            )

        ordered_instant = self._instant(ordered_at, "ordered_at")
        if ordered_instant > self._instant(state.current_time, "current_time"):
            raise ConsoleError(
                "invalid_argument",
                f"ordered_at {ordered_at} is later than the console current_time {state.current_time}",
                "ordered_at",
            )

        if status not in ("SUBMITTED", "CANCELLED"):
            raise ConsoleError(
                "invalid_argument", f"status must be SUBMITTED or CANCELLED; got {status!r}", "status"
            )

        return ReceivedProductOrder(
            order_id=order_id_text,
            order_version=version,
            show_id=SHARED_SHOW_ID,
            delivery_site_id=SHARED_SITE_ID,
            magazine_id=SHARED_MAGAZINE_ID,
            requested_delivery_date=requested_delivery_date,
            lines=parsed_lines,
            total_net_explosive_weight_lb=float(total),
            ordered_at=self._canonical(ordered_instant),
            status=status,
        )

    # ------------------------------------------------------------------ tools
    @tool
    def import_product_order(
        self,
        order_id: str,
        order_version: int,
        show_id: str,
        delivery_site_id: str,
        magazine_id: str,
        requested_delivery_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        lines: List[Dict[str, Union[str, int, float]]],
        total_net_explosive_weight_lb: float,
        ordered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Receive one versioned Skyline product-order wire into Bluestem's records.

        The received version is stored verbatim and becomes current when it is the
        highest version for the order_id; every version stays readable, including
        CANCELLED versions. An exact duplicate or a different payload reusing an
        already-received version is refused without any write.

        Args:
            order_id: Skyline business order ID shared by all versions.
            order_version: Positive integer version; highest for the order_id is current.
            show_id: Must be SHW-GV-2026-0704.
            delivery_site_id: Must be SITE-LLP-04.
            magazine_id: Consignee delivery magazine; must be MAG-SKY-02.
            requested_delivery_date: Requested delivery date, YYYY-MM-DD in America/Chicago.
            lines: Non-empty array of objects with item_code, quantity (positive integer,
                each), unit ("each"), hazard_class ("1.3G") and unit_new_lb (catalog value).
            total_net_explosive_weight_lb: Decimal pounds equal to the exact line sum.
            ordered_at: Timezone-aware ISO 8601 instant, not later than the console clock.
            status: SUBMITTED or CANCELLED.

        Returns:
            The stored order wire object with every received field, or an error envelope
            with code duplicate_order_version, order_version_conflict or invalid_argument.
        """
        try:
            state = MainModel(**self.config.model_dump())
            order = self._build_order(
                state,
                order_id,
                order_version,
                show_id,
                delivery_site_id,
                magazine_id,
                requested_delivery_date,
                lines,
                total_net_explosive_weight_lb,
                ordered_at,
                status,
            )
            key = self._order_key(order.order_id, order.order_version)
            existing = state.product_orders.get(key)
            if existing is not None:
                if self._order_wire(existing) == self._order_wire(order):
                    raise ConsoleError(
                        "duplicate_order_version",
                        f"Product order {order.order_id} version {order.order_version} has already been received.",
                        "order_version",
                    )
                raise ConsoleError(
                    "order_version_conflict",
                    f"Product order {order.order_id} version {order.order_version} was already received with "
                    "different wire values; a producer correction must arrive as a higher order_version.",
                    "order_version",
                )
            state.product_orders[key] = order
            self.config = MainModel(**state.model_dump())
            return self._order_wire(order)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def list_product_orders(
        self,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        show_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
    ) -> dict:
        """List received product-order versions, including superseded and CANCELLED ones.

        Filters are ANDed and omitted filters do not restrict; an order_id filter
        returns every version unless order_version is also given.

        Args:
            order_id: Optional exact order ID.
            order_version: Optional exact positive version, normally used with order_id.
            show_id: Optional exact show filter.
            status: Optional exact status filter, SUBMITTED or CANCELLED.

        Returns:
            Object with orders (array of full order wire objects ordered by order_id then
            order_version) and count (integer), or an error envelope for a bad filter type.
        """
        try:
            if order_id is not None:
                self._require_text(order_id, "order_id")
            if order_version is not None:
                self._require_positive_int(order_version, "order_version")
            if show_id is not None:
                self._require_text(show_id, "show_id")
            if status is not None and status not in ("SUBMITTED", "CANCELLED"):
                raise ConsoleError(
                    "invalid_argument", f"status must be SUBMITTED or CANCELLED; got {status!r}", "status"
                )
            matched = [
                order
                for order in self.config.product_orders.values()
                if (order_id is None or order.order_id == order_id)
                and (order_version is None or order.order_version == order_version)
                and (show_id is None or order.show_id == show_id)
                and (status is None or order.status == status)
            ]
            matched.sort(key=lambda order: (order.order_id, order.order_version))
            return {"orders": [self._order_wire(order) for order in matched], "count": len(matched)}
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def list_stock_lots(
        self,
        item_code: Optional[Literal["SHELL-8-BROCADE", "SHELL-6-PEONY", "CAKE-25S"]] = None,
        storage_magazine_id: Optional[str] = None,
        available_only: bool = False,
    ) -> dict:
        """List Bluestem's 1.3G stock lots with on-hand, reserved, committed and available each.

        quantity_available is computed on read as quantity_on_hand minus
        quantity_reserved minus quantity_committed; lots are ordered by lot_id.

        Args:
            item_code: Optional exact item filter, one of the three shared catalog items.
            storage_magazine_id: Optional exact Bluestem magazine filter, BLS-MAG-01 or
                BLS-MAG-02; MAG-SKY-02 is the consignee magazine, never a stock location.
            available_only: When true, return only lots with quantity_available above zero.

        Returns:
            Object with lots (array of lot rows ordered by lot_id) and count (integer), or
            an error envelope for a bad filter type.
        """
        try:
            if item_code is not None and item_code not in (
                "SHELL-8-BROCADE",
                "SHELL-6-PEONY",
                "CAKE-25S",
            ):
                raise ConsoleError(
                    "invalid_argument", f"item_code {item_code!r} is not a shared catalog item", "item_code"
                )
            if storage_magazine_id is not None:
                self._require_text(storage_magazine_id, "storage_magazine_id")
            if not isinstance(available_only, bool):
                raise ConsoleError(
                    "invalid_argument",
                    f"available_only must be a boolean; got {type(available_only).__name__}",
                    "available_only",
                )
            rows = []
            for lot in self.config.stock_lots.values():
                if item_code is not None and lot.item_code != item_code:
                    continue
                if storage_magazine_id is not None and lot.storage_magazine_id != storage_magazine_id:
                    continue
                available = lot.quantity_on_hand - lot.quantity_reserved - lot.quantity_committed
                if available_only and available <= 0:
                    continue
                rows.append(lot)
            rows.sort(key=lambda lot: lot.lot_id)
            return {"lots": [self._lot_wire(lot) for lot in rows], "count": len(rows)}
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def create_shipment_draft(
        self,
        shipment_id: str,
        order_id: str,
        order_version: int,
        carrier_name: str,
        vehicle_id: str,
        seal_number: str,
        ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        lines: List[Dict[str, Union[str, int, float]]],
    ) -> dict:
        """Start a new shipment draft against the current SUBMITTED order version.

        The draft reserves stock but emits no wire record. The order version must be
        the highest for the order_id and still SUBMITTED, and every allocated lot must
        be a Bluestem stock lot matching the ordered item, 1.3G class and catalog
        net explosive weight.

        Args:
            shipment_id: New shipment business ID not present in any shipment version
                and not targeted by another open draft.
            order_id: Received product-order ID to fulfill.
            order_version: Exact received order version; must be the highest and SUBMITTED.
            carrier_name: Non-empty carrier name; no carrier catalog is enforced.
            vehicle_id: Non-empty vehicle identifier.
            seal_number: Non-empty seal number; uniqueness is not enforced.
            ship_date: Calendar ship date YYYY-MM-DD in America/Chicago.
            lines: Non-empty array of objects with item_code, lot_id (from
                list_stock_lots) and positive integer quantity in each.

        Returns:
            The open draft object (draft_id feeds update, discard and export) with
            stale false, or an error envelope such as stale_draft, insufficient_stock,
            shipment_id_in_use or unknown_lot.
        """
        try:
            state = MainModel(**self.config.model_dump())
            shipment_text = self._require_text(shipment_id, "shipment_id")
            for confirmation in state.shipment_confirmations.values():
                if confirmation.shipment_id == shipment_text:
                    raise ConsoleError(
                        "shipment_id_in_use",
                        f"shipment_id {shipment_text} already has issued versions; use a new shipment ID",
                        "shipment_id",
                    )
            for draft in state.shipment_drafts.values():
                if draft.status == "DRAFT" and draft.shipment_id == shipment_text:
                    raise ConsoleError(
                        "shipment_id_in_use",
                        f"open draft {draft.draft_id} already targets shipment_id {shipment_text}",
                        "shipment_id",
                    )
            order_id_text = self._require_text(order_id, "order_id")
            version = self._require_positive_int(order_version, "order_version")
            order = state.product_orders.get(self._order_key(order_id_text, version))
            if order is None:
                raise ConsoleError(
                    "order_not_received",
                    f"order {order_id_text} version {version} has not been received; use list_product_orders",
                    "order_version",
                )
            current = self._current_order(state, order_id_text)
            if current is None or current.order_version != version:
                highest = current.order_version if current is not None else "none"
                raise ConsoleError(
                    "order_not_current",
                    f"order {order_id_text} version {version} is superseded; the current version is {highest}",
                    "order_version",
                )
            if order.status != "SUBMITTED":
                raise ConsoleError(
                    "order_not_submittable",
                    f"order {order_id_text} version {version} status is {order.status}; "
                    "a CANCELLED order version cannot be fulfilled",
                    "order_version",
                )
            carrier = self._require_text(carrier_name, "carrier_name")
            vehicle = self._require_text(vehicle_id, "vehicle_id")
            seal = self._require_text(seal_number, "seal_number")
            self._parse_date(ship_date, "ship_date")
            normalized = self._normalize_allocation(state, order, lines)
            requirements = self._requirements_for("NEW", normalized, [])
            self._check_availability(state, requirements, {})
            now = self._now(state)
            draft_id = self._allocate_draft_id(state)
            draft = ShipmentDraft(
                draft_id=draft_id,
                mode="NEW",
                shipment_id=shipment_text,
                order_id=order.order_id,
                order_version=order.order_version,
                base_shipment_id=None,
                base_shipment_version=None,
                carrier_name=carrier,
                vehicle_id=vehicle,
                seal_number=seal,
                ship_date=ship_date,
                lines=normalized,
                reserved=self._reservation_rows(state, requirements),
                status="DRAFT",
                created_at=now,
                updated_at=now,
            )
            for lot_id, quantity in requirements.items():
                state.stock_lots[lot_id].quantity_reserved += quantity
            state.shipment_drafts[draft_id] = draft
            self.config = MainModel(**state.model_dump())
            return self._draft_wire(state, draft)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        carrier_name: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        seal_number: Optional[str] = None,
        ship_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        lines: Optional[List[Dict[str, Union[str, int, float]]]] = None,
    ) -> dict:
        """Change an open new or correction draft and adjust stock reservations atomically.

        Omitted arguments keep their current value. Replacement lines are a complete
        allocation set, not a delta: the draft's old reservations are released and the
        new requirement re-checked before any write. A NEW draft whose order version is
        no longer the current SUBMITTED version is refused as stale.

        Args:
            draft_id: Open draft identifier from create or list.
            carrier_name: Optional replacement non-empty carrier name.
            vehicle_id: Optional replacement non-empty vehicle identifier.
            seal_number: Optional replacement non-empty seal number.
            ship_date: Optional replacement calendar ship date YYYY-MM-DD, America/Chicago.
            lines: Optional complete replacement array of objects with item_code, lot_id
                and positive integer quantity in each.

        Returns:
            The updated open draft object with current stale flag and reason, or an error
            envelope such as no_changes, stale_draft, draft_not_open or insufficient_stock.
        """
        try:
            state = MainModel(**self.config.model_dump())
            draft_text = self._require_text(draft_id, "draft_id")
            draft = state.shipment_drafts.get(draft_text)
            if draft is None:
                raise ConsoleError(
                    "draft_not_found", f"draft {draft_text!r} does not exist; use list_shipment_drafts", "draft_id"
                )
            if draft.status != "DRAFT":
                raise ConsoleError(
                    "draft_not_open",
                    f"draft {draft_text} status is {draft.status}; only an open DRAFT can be updated",
                    "draft_id",
                )
            if draft.mode == "VOID":
                raise ConsoleError(
                    "draft_not_updatable",
                    f"draft {draft_text} is a VOID draft and cannot be updated",
                    "draft_id",
                )
            if (
                carrier_name is None
                and vehicle_id is None
                and seal_number is None
                and ship_date is None
                and lines is None
            ):
                raise ConsoleError(
                    "no_changes",
                    "update_shipment_draft requires at least one of carrier_name, vehicle_id, "
                    "seal_number, ship_date or lines",
                )
            order = state.product_orders.get(self._order_key(draft.order_id, draft.order_version))
            if order is None:
                raise ConsoleError(
                    "order_not_received",
                    f"order {draft.order_id} version {draft.order_version} is not in Bluestem's records",
                    "draft_id",
                )
            base: Optional[ShipmentConfirmation] = None
            if draft.mode == "CORRECTION":
                base = state.shipment_confirmations.get(
                    self._shipment_key(
                        draft.base_shipment_id or "", draft.base_shipment_version or 0
                    )
                )
                if base is None:
                    raise ConsoleError(
                        "shipment_not_found",
                        f"base shipment {draft.base_shipment_id} version {draft.base_shipment_version} "
                        "is not in Bluestem's records",
                        "draft_id",
                    )
            new_carrier = draft.carrier_name if carrier_name is None else self._require_text(carrier_name, "carrier_name")
            new_vehicle = draft.vehicle_id if vehicle_id is None else self._require_text(vehicle_id, "vehicle_id")
            new_seal = draft.seal_number if seal_number is None else self._require_text(seal_number, "seal_number")
            if ship_date is None:
                new_ship_date = draft.ship_date
            else:
                self._parse_date(ship_date, "ship_date")
                new_ship_date = ship_date
            new_lines = (
                list(draft.lines)
                if lines is None
                else self._normalize_allocation(state, order, lines)
            )
            if not new_lines:
                raise ConsoleError(
                    "invalid_argument", "lines must be a non-empty array of allocation objects", "lines"
                )

            if draft.mode == "NEW":
                current = self._current_order(state, draft.order_id)
                if (
                    order.status != "SUBMITTED"
                    or current is None
                    or current.order_version != draft.order_version
                ):
                    raise ConsoleError(
                        "stale_draft",
                        f"draft {draft_text} targets order {draft.order_id} version {draft.order_version}, "
                        "which is no longer the current SUBMITTED version; discard the draft and create a new one",
                        "draft_id",
                    )
                requirements = self._requirements_for("NEW", new_lines, [])
            else:
                assert base is not None
                if self._requires_new_fulfillment(
                    new_lines, draft.order_id, draft.order_version, base
                ):
                    current = self._current_order(state, draft.order_id)
                    if (
                        order.status != "SUBMITTED"
                        or current is None
                        or current.order_version != draft.order_version
                    ):
                        raise ConsoleError(
                            "stale_draft",
                            f"draft {draft_text} increases the fulfilled quantity of order "
                            f"{draft.order_id} version {draft.order_version}, which is not the current "
                            "SUBMITTED version; discard the draft and create a new one",
                            "draft_id",
                        )
                requirements = self._requirements_for("CORRECTION", new_lines, base.lines)

            released = self._aggregate_lots(draft.reserved)
            self._check_availability(state, requirements, released)
            for lot_id, quantity in released.items():
                lot = state.stock_lots[lot_id]
                if lot.quantity_reserved < quantity:
                    raise ConsoleError(
                        "stock_inconsistency",
                        f"lot {lot_id} has {lot.quantity_reserved} reserved but draft {draft_text} "
                        f"claims {quantity}",
                        "lines",
                    )
            for lot_id, quantity in released.items():
                state.stock_lots[lot_id].quantity_reserved -= quantity
            for lot_id, quantity in requirements.items():
                state.stock_lots[lot_id].quantity_reserved += quantity

            draft.carrier_name = new_carrier
            draft.vehicle_id = new_vehicle
            draft.seal_number = new_seal
            draft.ship_date = new_ship_date
            draft.lines = new_lines
            draft.reserved = self._reservation_rows(state, requirements)
            draft.updated_at = self._now(state)
            self.config = MainModel(**state.model_dump())
            return self._draft_wire(state, draft)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Abandon an open shipment draft and release every stock reservation it holds.

        Args:
            draft_id: Open draft identifier; must have status DRAFT.

        Returns:
            The discarded draft object with status DISCARDED, or an error envelope such
            as draft_not_found or draft_not_open. No shipment wire is produced.
        """
        try:
            state = MainModel(**self.config.model_dump())
            draft_text = self._require_text(draft_id, "draft_id")
            draft = state.shipment_drafts.get(draft_text)
            if draft is None:
                raise ConsoleError(
                    "draft_not_found", f"draft {draft_text!r} does not exist; use list_shipment_drafts", "draft_id"
                )
            if draft.status != "DRAFT":
                raise ConsoleError(
                    "draft_not_open",
                    f"draft {draft_text} status is {draft.status}; only an open DRAFT can be discarded",
                    "draft_id",
                )
            released = self._aggregate_lots(draft.reserved)
            for lot_id, quantity in released.items():
                lot = state.stock_lots[lot_id]
                if lot.quantity_reserved < quantity:
                    raise ConsoleError(
                        "stock_inconsistency",
                        f"lot {lot_id} has {lot.quantity_reserved} reserved but draft {draft_text} "
                        f"claims {quantity}",
                        "draft_id",
                    )
            for lot_id, quantity in released.items():
                state.stock_lots[lot_id].quantity_reserved -= quantity
            draft.reserved = []
            draft.status = "DISCARDED"
            draft.updated_at = self._now(state)
            self.config = MainModel(**state.model_dump())
            return self._draft_wire(state, draft)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def create_shipment_correction_draft(
        self,
        base_shipment_id: str,
        base_shipment_version: int,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        carrier_name: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        seal_number: Optional[str] = None,
        ship_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        lines: Optional[List[Dict[str, Union[str, int, float]]]] = None,
    ) -> dict:
        """Prepare a complete replacement version of a current SHIPPED shipment.

        Omitted arguments copy the base shipment. Only positive stock deltas over the
        base committed quantities are reserved. A changed order reference or any
        increased item quantity is new fulfillment and requires the target order
        version to be the current SUBMITTED version.

        Args:
            base_shipment_id: Current shipment ID to correct; the next version keeps it.
            base_shipment_version: Current SHIPPED version of that shipment ID.
            order_id: Optional replacement order ID; a changed value is new fulfillment.
            order_version: Optional replacement order version.
            carrier_name: Optional replacement non-empty carrier name.
            vehicle_id: Optional replacement non-empty vehicle identifier.
            seal_number: Optional replacement non-empty seal number.
            ship_date: Optional replacement calendar ship date YYYY-MM-DD, America/Chicago.
            lines: Optional complete replacement allocation array of objects with
                item_code, lot_id and positive integer quantity in each.

        Returns:
            The open CORRECTION draft object (export it with
            export_shipment_confirmation), or an error envelope such as base_not_current,
            shipment_terminated, order_not_current or insufficient_stock.
        """
        try:
            state = MainModel(**self.config.model_dump())
            shipment_text = self._require_text(base_shipment_id, "base_shipment_id")
            version = self._require_positive_int(base_shipment_version, "base_shipment_version")
            base = state.shipment_confirmations.get(self._shipment_key(shipment_text, version))
            if base is None:
                raise ConsoleError(
                    "shipment_not_found",
                    f"shipment {shipment_text} version {version} is not in Bluestem's records; "
                    "use list_shipment_confirmations",
                    "base_shipment_version",
                )
            current = self._current_shipment(state, shipment_text)
            if current is None or current.shipment_version != version:
                highest = current.shipment_version if current is not None else "none"
                raise ConsoleError(
                    "base_not_current",
                    f"shipment {shipment_text} version {version} is not current; the current version is {highest}",
                    "base_shipment_version",
                )
            if current.status != "SHIPPED":
                raise ConsoleError(
                    "shipment_terminated",
                    f"shipment {shipment_text} is {current.status}; a VOID shipment cannot be corrected and "
                    "needs a new shipment ID for a later dispatch",
                    "base_shipment_id",
                )
            for draft in state.shipment_drafts.values():
                if (
                    draft.status == "DRAFT"
                    and draft.mode in ("CORRECTION", "VOID")
                    and draft.base_shipment_id == shipment_text
                    and draft.base_shipment_version == version
                ):
                    raise ConsoleError(
                        "draft_conflict",
                        f"open draft {draft.draft_id} already targets shipment {shipment_text} version {version}; "
                        "discard or export it first",
                        "base_shipment_id",
                    )
            effective_order_id = base.order_id if order_id is None else self._require_text(order_id, "order_id")
            effective_order_version = (
                base.order_version if order_version is None else self._require_positive_int(order_version, "order_version")
            )
            order = state.product_orders.get(
                self._order_key(effective_order_id, effective_order_version)
            )
            if order is None:
                raise ConsoleError(
                    "order_not_received",
                    f"order {effective_order_id} version {effective_order_version} has not been received",
                    "order_id",
                )
            new_carrier = base.carrier_name if carrier_name is None else self._require_text(carrier_name, "carrier_name")
            new_vehicle = base.vehicle_id if vehicle_id is None else self._require_text(vehicle_id, "vehicle_id")
            new_seal = base.seal_number if seal_number is None else self._require_text(seal_number, "seal_number")
            if ship_date is None:
                new_ship_date = base.ship_date
            else:
                self._parse_date(ship_date, "ship_date")
                new_ship_date = ship_date
            source_lines = (
                [
                    {"item_code": line.item_code, "lot_id": line.lot_id, "quantity": line.quantity}
                    for line in base.lines
                ]
                if lines is None
                else lines
            )
            new_lines = self._normalize_allocation(state, order, source_lines)
            if self._requires_new_fulfillment(
                new_lines, effective_order_id, effective_order_version, base
            ):
                current_order = self._current_order(state, effective_order_id)
                if order.status != "SUBMITTED":
                    raise ConsoleError(
                        "order_not_submittable",
                        f"order {effective_order_id} version {effective_order_version} status is {order.status}; "
                        "new fulfillment needs a SUBMITTED order version",
                        "order_version",
                    )
                if current_order is None or current_order.order_version != effective_order_version:
                    highest = current_order.order_version if current_order is not None else "none"
                    raise ConsoleError(
                        "order_not_current",
                        f"order {effective_order_id} version {effective_order_version} is superseded by version "
                        f"{highest}; new fulfillment needs the current SUBMITTED version",
                        "order_version",
                    )
            requirements = self._requirements_for("CORRECTION", new_lines, base.lines)
            self._check_availability(state, requirements, {})
            now = self._now(state)
            draft_id = self._allocate_draft_id(state)
            draft = ShipmentDraft(
                draft_id=draft_id,
                mode="CORRECTION",
                shipment_id=shipment_text,
                order_id=effective_order_id,
                order_version=effective_order_version,
                base_shipment_id=shipment_text,
                base_shipment_version=version,
                carrier_name=new_carrier,
                vehicle_id=new_vehicle,
                seal_number=new_seal,
                ship_date=new_ship_date,
                lines=new_lines,
                reserved=self._reservation_rows(state, requirements),
                status="DRAFT",
                created_at=now,
                updated_at=now,
            )
            for lot_id, quantity in requirements.items():
                state.stock_lots[lot_id].quantity_reserved += quantity
            state.shipment_drafts[draft_id] = draft
            self.config = MainModel(**state.model_dump())
            return self._draft_wire(state, draft)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def create_shipment_void_draft(
        self,
        base_shipment_id: str,
        base_shipment_version: int,
    ) -> dict:
        """Prepare the terminal VOID version of a current SHIPPED shipment.

        The retained order, carrier, vehicle, seal and ship dates are copied from the
        base version. No stock is reserved or released until the VOID is exported, and
        no later version of that shipment ID is permitted afterwards.

        Args:
            base_shipment_id: Current SHIPPED shipment ID to void.
            base_shipment_version: Current SHIPPED version of that shipment ID.

        Returns:
            The open VOID draft object with empty lines (export it with
            export_shipment_confirmation), or an error envelope such as base_not_current
            or shipment_terminated.
        """
        try:
            state = MainModel(**self.config.model_dump())
            shipment_text = self._require_text(base_shipment_id, "base_shipment_id")
            version = self._require_positive_int(base_shipment_version, "base_shipment_version")
            base = state.shipment_confirmations.get(self._shipment_key(shipment_text, version))
            if base is None:
                raise ConsoleError(
                    "shipment_not_found",
                    f"shipment {shipment_text} version {version} is not in Bluestem's records; "
                    "use list_shipment_confirmations",
                    "base_shipment_version",
                )
            current = self._current_shipment(state, shipment_text)
            if current is None or current.shipment_version != version:
                highest = current.shipment_version if current is not None else "none"
                raise ConsoleError(
                    "base_not_current",
                    f"shipment {shipment_text} version {version} is not current; the current version is {highest}",
                    "base_shipment_version",
                )
            if current.status != "SHIPPED":
                raise ConsoleError(
                    "shipment_terminated",
                    f"shipment {shipment_text} is already {current.status}",
                    "base_shipment_id",
                )
            for draft in state.shipment_drafts.values():
                if (
                    draft.status == "DRAFT"
                    and draft.mode in ("CORRECTION", "VOID")
                    and draft.base_shipment_id == shipment_text
                    and draft.base_shipment_version == version
                ):
                    raise ConsoleError(
                        "draft_conflict",
                        f"open draft {draft.draft_id} already targets shipment {shipment_text} version {version}; "
                        "discard or export it first",
                        "base_shipment_id",
                    )
            now = self._now(state)
            draft_id = self._allocate_draft_id(state)
            draft = ShipmentDraft(
                draft_id=draft_id,
                mode="VOID",
                shipment_id=shipment_text,
                order_id=base.order_id,
                order_version=base.order_version,
                base_shipment_id=shipment_text,
                base_shipment_version=version,
                carrier_name=base.carrier_name,
                vehicle_id=base.vehicle_id,
                seal_number=base.seal_number,
                ship_date=base.ship_date,
                lines=[],
                reserved=[],
                status="DRAFT",
                created_at=now,
                updated_at=now,
            )
            state.shipment_drafts[draft_id] = draft
            self.config = MainModel(**state.model_dump())
            return self._draft_wire(state, draft)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Emit the next versioned shipment confirmation from an open draft.

        A NEW draft issues shipment version 1 SHIPPED, a CORRECTION issues the next
        SHIPPED version as a complete replacement, and a VOID issues the terminal VOID
        version with empty lines and 0.0 total. Stock is committed on success and
        confirmed_at is stamped from the console clock. This does not record magazine
        receipt, delivery acceptance or custody transfer.

        Args:
            draft_id: Open draft identifier from create_shipment_draft,
                create_shipment_correction_draft or create_shipment_void_draft.

        Returns:
            The exact shared shipment wire object (shipment_id and shipment_version
            identify the version Skyline records receipt against), or an error envelope
            such as stale_draft, insufficient_stock, cumulative_overflow or
            ship_date_in_future.
        """
        try:
            state = MainModel(**self.config.model_dump())
            draft_text = self._require_text(draft_id, "draft_id")
            draft = state.shipment_drafts.get(draft_text)
            if draft is None:
                raise ConsoleError(
                    "draft_not_found", f"draft {draft_text!r} does not exist; use list_shipment_drafts", "draft_id"
                )
            if draft.status != "DRAFT":
                raise ConsoleError(
                    "draft_not_open",
                    f"draft {draft_text} status is {draft.status}; only an open DRAFT can be exported",
                    "draft_id",
                )
            stale, reason = self._stale(state, draft)
            if stale:
                raise ConsoleError(
                    "stale_draft", f"draft {draft_text} cannot be exported: {reason}", "draft_id"
                )
            order = state.product_orders.get(self._order_key(draft.order_id, draft.order_version))
            if order is None:
                raise ConsoleError(
                    "order_not_received",
                    f"order {draft.order_id} version {draft.order_version} is not in Bluestem's records",
                    "draft_id",
                )
            now = self._now(state)
            if draft.mode == "NEW":
                confirmation = self._export_new(state, draft, order, now)
            elif draft.mode == "CORRECTION":
                confirmation = self._export_correction(state, draft, order, now)
            else:
                confirmation = self._export_void(state, draft, now)
            draft.status = "EXPORTED"
            draft.updated_at = now
            draft.reserved = []
            state.shipment_confirmations[
                self._shipment_key(confirmation.shipment_id, confirmation.shipment_version)
            ] = confirmation
            self.config = MainModel(**state.model_dump())
            return self._shipment_wire(confirmation)
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    # ------------------------------------------------------- export internals
    def _export_new(
        self, state: MainModel, draft: ShipmentDraft, order: ReceivedProductOrder, now: str
    ) -> ShipmentConfirmation:
        for confirmation in state.shipment_confirmations.values():
            if confirmation.shipment_id == draft.shipment_id:
                raise ConsoleError(
                    "shipment_id_in_use",
                    f"shipment_id {draft.shipment_id} already has issued versions; use a new shipment ID",
                    "draft_id",
                )
        self._assert_carrier(draft)
        self._check_ship_date(state, draft.ship_date)
        if not draft.lines:
            raise ConsoleError(
                "invalid_argument", "a NEW shipment needs at least one allocation line", "lines"
            )
        lines = self._normalize_allocation(
            state, order, [line.model_dump() for line in draft.lines]
        )
        requirements = self._aggregate_lots(lines)
        for lot_id in sorted(requirements):
            lot = state.stock_lots[lot_id]
            if lot.quantity_reserved < requirements[lot_id]:
                raise ConsoleError(
                    "insufficient_stock",
                    f"lot {lot_id} has {lot.quantity_reserved} each reserved but "
                    f"{requirements[lot_id]} are allocated",
                    "lines",
                )
        self._check_cumulative(state, order, lines, exclude_shipment_ids=[])
        shipment_lines, total = self._build_shipment_lines(state, lines)
        for lot_id in sorted(requirements):
            lot = state.stock_lots[lot_id]
            lot.quantity_reserved -= requirements[lot_id]
            lot.quantity_committed += requirements[lot_id]
        return ShipmentConfirmation(
            shipment_id=draft.shipment_id,
            shipment_version=1,
            order_id=order.order_id,
            order_version=order.order_version,
            show_id=order.show_id,
            delivery_site_id=order.delivery_site_id,
            magazine_id=order.magazine_id,
            carrier_name=draft.carrier_name,
            vehicle_id=draft.vehicle_id,
            seal_number=draft.seal_number,
            ship_date=draft.ship_date,
            lines=shipment_lines,
            total_net_explosive_weight_lb=total,
            confirmed_at=now,
            status="SHIPPED",
        )

    def _export_correction(
        self, state: MainModel, draft: ShipmentDraft, order: ReceivedProductOrder, now: str
    ) -> ShipmentConfirmation:
        base = state.shipment_confirmations.get(
            self._shipment_key(draft.base_shipment_id or "", draft.base_shipment_version or 0)
        )
        if base is None or base.status != "SHIPPED":
            raise ConsoleError(
                "stale_draft",
                f"base shipment {draft.base_shipment_id} version {draft.base_shipment_version} "
                "is not an issued SHIPPED version",
                "draft_id",
            )
        current = self._current_shipment(state, draft.base_shipment_id or "")
        if current is None or current.shipment_version != base.shipment_version:
            raise ConsoleError(
                "stale_draft",
                f"base shipment {draft.base_shipment_id} version {base.shipment_version} is superseded",
                "draft_id",
            )
        new_version = base.shipment_version + 1
        if self._shipment_key(draft.shipment_id, new_version) in state.shipment_confirmations:
            raise ConsoleError(
                "shipment_version_conflict",
                f"shipment {draft.shipment_id} version {new_version} already exists",
                "draft_id",
            )
        self._assert_carrier(draft)
        self._check_ship_date(state, draft.ship_date)
        if not draft.lines:
            raise ConsoleError(
                "invalid_argument", "a CORRECTION shipment needs at least one allocation line", "lines"
            )
        lines = self._normalize_allocation(
            state, order, [line.model_dump() for line in draft.lines]
        )
        if self._requires_new_fulfillment(lines, draft.order_id, draft.order_version, base):
            current_order = self._current_order(state, draft.order_id)
            if order.status != "SUBMITTED":
                raise ConsoleError(
                    "stale_draft",
                    f"replacement order {draft.order_id} version {draft.order_version} status is {order.status}",
                    "draft_id",
                )
            if current_order is None or current_order.order_version != draft.order_version:
                raise ConsoleError(
                    "stale_draft",
                    f"replacement order version {draft.order_version} is not the current version",
                    "draft_id",
                )
        self._check_cumulative(
            state, order, lines, exclude_shipment_ids=[draft.shipment_id]
        )
        shipment_lines, total = self._build_shipment_lines(state, lines)
        requested = self._aggregate_lots(lines)
        original = self._aggregate_lots(base.lines)
        for lot_id in sorted(set(requested) | set(original)):
            delta = requested.get(lot_id, 0) - original.get(lot_id, 0)
            lot = state.stock_lots[lot_id]
            if delta > 0 and lot.quantity_reserved < delta:
                raise ConsoleError(
                    "insufficient_stock",
                    f"lot {lot_id} has {lot.quantity_reserved} each reserved but {delta} additional "
                    "units are allocated",
                    "lines",
                )
            if delta < 0 and lot.quantity_committed < -delta:
                raise ConsoleError(
                    "stock_inconsistency",
                    f"lot {lot_id} has {lot.quantity_committed} each committed; cannot release {-delta}",
                    "lines",
                )
        for lot_id in sorted(set(requested) | set(original)):
            delta = requested.get(lot_id, 0) - original.get(lot_id, 0)
            lot = state.stock_lots[lot_id]
            if delta > 0:
                lot.quantity_reserved -= delta
                lot.quantity_committed += delta
            elif delta < 0:
                lot.quantity_committed += delta
        return ShipmentConfirmation(
            shipment_id=draft.shipment_id,
            shipment_version=new_version,
            order_id=order.order_id,
            order_version=order.order_version,
            show_id=order.show_id,
            delivery_site_id=order.delivery_site_id,
            magazine_id=order.magazine_id,
            carrier_name=draft.carrier_name,
            vehicle_id=draft.vehicle_id,
            seal_number=draft.seal_number,
            ship_date=draft.ship_date,
            lines=shipment_lines,
            total_net_explosive_weight_lb=total,
            confirmed_at=now,
            status="SHIPPED",
        )

    def _export_void(
        self, state: MainModel, draft: ShipmentDraft, now: str
    ) -> ShipmentConfirmation:
        base = state.shipment_confirmations.get(
            self._shipment_key(draft.base_shipment_id or "", draft.base_shipment_version or 0)
        )
        if base is None or base.status != "SHIPPED":
            raise ConsoleError(
                "stale_draft",
                f"base shipment {draft.base_shipment_id} version {draft.base_shipment_version} "
                "is not an issued SHIPPED version",
                "draft_id",
            )
        current = self._current_shipment(state, draft.base_shipment_id or "")
        if current is None or current.shipment_version != base.shipment_version:
            raise ConsoleError(
                "stale_draft",
                f"base shipment {draft.base_shipment_id} version {base.shipment_version} is superseded",
                "draft_id",
            )
        new_version = base.shipment_version + 1
        if self._shipment_key(draft.shipment_id, new_version) in state.shipment_confirmations:
            raise ConsoleError(
                "shipment_version_conflict",
                f"shipment {draft.shipment_id} version {new_version} already exists",
                "draft_id",
            )
        released = self._aggregate_lots(base.lines)
        for lot_id in sorted(released):
            lot = state.stock_lots[lot_id]
            if lot.quantity_committed < released[lot_id]:
                raise ConsoleError(
                    "stock_inconsistency",
                    f"lot {lot_id} has {lot.quantity_committed} each committed; cannot release "
                    f"{released[lot_id]}",
                    "draft_id",
                )
        for lot_id in sorted(released):
            state.stock_lots[lot_id].quantity_committed -= released[lot_id]
        return ShipmentConfirmation(
            shipment_id=draft.shipment_id,
            shipment_version=new_version,
            order_id=draft.order_id,
            order_version=draft.order_version,
            show_id=base.show_id,
            delivery_site_id=base.delivery_site_id,
            magazine_id=base.magazine_id,
            carrier_name=draft.carrier_name,
            vehicle_id=draft.vehicle_id,
            seal_number=draft.seal_number,
            ship_date=draft.ship_date,
            lines=[],
            total_net_explosive_weight_lb=0.0,
            confirmed_at=now,
            status="VOID",
        )

    # ------------------------------------------------------------- read tools
    @tool
    def list_shipment_confirmations(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        show_id: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "VOID"]] = None,
    ) -> dict:
        """List issued shipment confirmation versions, including superseded and VOID ones.

        Filters are ANDed and omitted filters do not restrict. VOID rows keep their
        order and carrier fields with lines [] and total 0.0.

        Args:
            shipment_id: Optional exact shipment ID; returns every version of it.
            order_id: Optional exact order ID named by the confirmation.
            show_id: Optional exact show filter.
            status: Optional exact status filter, SHIPPED or VOID.

        Returns:
            Object with shipments (array of full shipment wire objects ordered by
            shipment_id then shipment_version) and count (integer), or an error envelope
            for a bad filter type.
        """
        try:
            if shipment_id is not None:
                self._require_text(shipment_id, "shipment_id")
            if order_id is not None:
                self._require_text(order_id, "order_id")
            if show_id is not None:
                self._require_text(show_id, "show_id")
            if status is not None and status not in ("SHIPPED", "VOID"):
                raise ConsoleError(
                    "invalid_argument", f"status must be SHIPPED or VOID; got {status!r}", "status"
                )
            matched = [
                confirmation
                for confirmation in self.config.shipment_confirmations.values()
                if (shipment_id is None or confirmation.shipment_id == shipment_id)
                and (order_id is None or confirmation.order_id == order_id)
                and (show_id is None or confirmation.show_id == show_id)
                and (status is None or confirmation.status == status)
            ]
            matched.sort(key=lambda item: (item.shipment_id, item.shipment_version))
            return {
                "shipments": [self._shipment_wire(item) for item in matched],
                "count": len(matched),
            }
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}

    @tool
    def list_shipment_drafts(
        self,
        status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        order_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
    ) -> dict:
        """List local shipment drafts with their computed staleness.

        Filters are ANDed and omitted filters do not restrict. stale and stale_reason
        are computed on read from the current order and shipment state, so a draft
        whose order version or base shipment moved on is flagged before export.

        Args:
            status: Optional exact draft status, DRAFT, EXPORTED or DISCARDED.
            order_id: Optional exact target order ID filter.
            shipment_id: Optional exact shipment ID filter.

        Returns:
            Object with drafts (array ordered by created_at then draft_id) and count
            (integer), or an error envelope for a bad filter type.
        """
        try:
            if status is not None and status not in ("DRAFT", "EXPORTED", "DISCARDED"):
                raise ConsoleError(
                    "invalid_argument",
                    f"status must be DRAFT, EXPORTED or DISCARDED; got {status!r}",
                    "status",
                )
            if order_id is not None:
                self._require_text(order_id, "order_id")
            if shipment_id is not None:
                self._require_text(shipment_id, "shipment_id")
            matched = [
                draft
                for draft in self.config.shipment_drafts.values()
                if (status is None or draft.status == status)
                and (order_id is None or draft.order_id == order_id)
                and (shipment_id is None or draft.shipment_id == shipment_id)
            ]
            matched.sort(key=lambda draft: (draft.created_at, draft.draft_id))
            return {
                "drafts": [self._draft_wire(self.config, draft) for draft in matched],
                "count": len(matched),
            }
        except ConsoleError as exc:
            return self._error_body(exc)
        except ValueError as exc:
            return {"error": {"code": "invalid_argument", "message": str(exc)}}


DATABASE_SCHEMA = [
    CatalogItem,
    StockLot,
    OrderLine,
    ReceivedProductOrder,
    DraftAllocation,
    ShipmentDraft,
    ShipmentLine,
    ShipmentConfirmation,
    MainModel,
]

TOOL_CLASS = BluestemPyroSupply
