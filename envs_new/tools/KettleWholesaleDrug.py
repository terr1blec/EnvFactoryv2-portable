"""Kettle Wholesale Drug - distributor fulfillment console for account WHL-118.

The console imports Larkspur Community Pharmacy purchase orders, reserves lot-level
stock, assembles shipment drafts and exports versioned shipment confirmations with
carrier, tracking and lot/expiration evidence. It never records pharmacy receipt,
payment or patient delivery.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

PHARMACY_ID = "PHM-014"
DISTRIBUTOR_ACCOUNT_ID = "WHL-118"
LOCAL_TZ = ZoneInfo("America/Indiana/Indianapolis")
CENT = Decimal("0.01")
OPENING_TIME = "2026-08-03T13:00:00+00:00"

QuantityUnit = Literal["tablet", "capsule", "ml", "gram", "patch", "vial"]

AUTHORING_POLICY = {
    "seed": [
        "/pharmacy_accounts",
        "/drug_catalog",
        "/carriers",
        "/stock_lots",
    ],
    "advance": [],
    "protected": [
        "/purchase_orders",
        "/reservations",
        "/shipment_drafts",
        "/shipments",
        "/reservation_seq",
        "/draft_seq",
        "/shipment_seq",
    ],
    "collections": {
        "/stock_lots": {"key": "lot_number"},
        "/reservations": {"key": "reservation_id"},
        "/shipment_drafts": {"key": "draft_id"},
    },
}


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class PurchaseOrderLine(BaseModel):
    line_number: int = Field(
        description="Purchase-order line number as received; unique inside one order version.",
        ge=1,
    )
    drug_ndc: str = Field(
        description="11-digit NDC in 5-4-2 form, for example 00093-7180-56.",
        min_length=1,
    )
    drug_name: str = Field(
        description="Drug name exactly as received on the purchase-order wire.",
        min_length=1,
    )
    quantity_ordered: int = Field(
        description="Ordered unit count as received; a positive integer count.",
        ge=1,
    )
    quantity_unit: QuantityUnit = Field(
        description="Unit of measure: tablet, capsule, ml, gram, patch or vial.",
    )
    unit_cost: float = Field(
        description="Received unit cost in two-decimal USD; authoritative for this order.",
        ge=0,
    )


class PurchaseOrder(BaseModel):
    purchase_order_id: str = Field(
        description="Peer purchase-order identifier, preserved exactly as received."
    )
    order_version: int = Field(
        description="Version number starting at 1; the highest version is current.", ge=1
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Prior order_version replaced by this version; null only for version 1.",
    )
    pharmacy_id: str = Field(description="Ship-to pharmacy identifier; PHM-014 for this console.")
    distributor_account_id: str = Field(
        description="Distributor account identifier; WHL-118 for this console."
    )
    line_items: List[PurchaseOrderLine] = Field(
        description="Received order lines, one per ordered NDC."
    )
    order_total: float = Field(
        description="Received order total in two-decimal USD, preserved without rounding.", ge=0
    )
    requested_delivery_date: str = Field(
        description="Requested delivery calendar date (YYYY-MM-DD) in America/Indiana/Indianapolis."
    )
    submitted_at: str = Field(
        description="Producer submission timestamp in ISO 8601 UTC."
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        description="SUBMITTED or CANCELLED; CANCELLED retires the order permanently."
    )
    notes: Optional[str] = Field(
        default=None, description="Received note, or null when the producer sent none."
    )


class StockLot(BaseModel):
    lot_number: str = Field(description="Warehouse lot identity; pairs with expiration_date.")
    drug_ndc: str = Field(description="Exact NDC stocked in this lot.")
    expiration_date: str = Field(
        description="Lot expiration calendar date (YYYY-MM-DD) in America/Indiana/Indianapolis."
    )
    quantity_on_hand: int = Field(description="Physical count on hand.", ge=0)
    quantity_reserved: int = Field(
        description="Count currently held by HELD stock reservations.", ge=0
    )
    warehouse_location: str = Field(description="Local warehouse pick location.")


class StockReservation(BaseModel):
    reservation_id: str = Field(description="Generated local reservation identity.")
    purchase_order_id: str = Field(description="Exact purchase-order identity supported.")
    order_version: int = Field(description="Exact purchase-order version supported.", ge=1)
    line_number: int = Field(description="Exact purchase-order line number.", ge=1)
    lot_number: str = Field(description="Exact stock lot reserved.")
    quantity: int = Field(description="Reserved unit count.", ge=0)
    status: Literal["HELD", "RELEASED", "CONSUMED"] = Field(
        description="HELD, RELEASED or CONSUMED; only HELD reduces availability."
    )


class ShipmentDraftLine(BaseModel):
    line_number: int = Field(description="Purchase-order line number this row accounts for.", ge=1)
    drug_ndc: str = Field(description="NDC derived from the purchase-order line.")
    quantity_shipped: int = Field(description="Units leaving the distribution centre.", ge=0)
    quantity_backordered: int = Field(description="Units deferred from this shipment.", ge=0)
    quantity_unit: QuantityUnit = Field(description="Unit derived from the purchase-order line.")
    lot_number: Optional[str] = Field(
        default=None, description="Stock lot, or null when nothing ships on this row."
    )
    expiration_date: Optional[str] = Field(
        default=None, description="Lot expiration date, or null when nothing ships on this row."
    )


class ShipmentDraft(BaseModel):
    draft_id: str = Field(description="Generated local draft identity.")
    mode: Literal["NEW", "CORRECTION", "CANCELLATION"] = Field(
        description="NEW, CORRECTION or CANCELLATION; selects export validation."
    )
    state: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(
        description="DRAFT, EXPORTED or DISCARDED; only DRAFT is editable and exportable."
    )
    shipment_id: str = Field(
        description="Business shipment identity generated for NEW and preserved for later versions."
    )
    purchase_order_id: str = Field(description="Purchase-order identity cited by the export.")
    order_version: int = Field(description="Purchase-order version cited by the export.", ge=1)
    supersedes_shipment_version: Optional[int] = Field(
        default=None, description="Prior shipment version replaced; null for a NEW draft."
    )
    carrier: Optional[str] = Field(
        default=None, description="Freight carrier name; null only for a CANCELLATION draft."
    )
    tracking_number: Optional[str] = Field(
        default=None, description="Carrier tracking identifier; null only for a CANCELLATION draft."
    )
    shipped_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC carrier-handoff timestamp; null only for a CANCELLATION draft.",
    )
    expected_delivery_date: Optional[str] = Field(
        default=None,
        description="Calendar date (YYYY-MM-DD) in America/Indiana/Indianapolis; null only for a CANCELLATION draft.",
    )
    line_items: List[ShipmentDraftLine] = Field(
        default_factory=list, description="Draft shipment rows."
    )


class ShipmentLine(BaseModel):
    line_number: int = Field(description="Purchase-order line number this row accounts for.", ge=1)
    drug_ndc: str = Field(description="NDC carried on the shipment wire.")
    quantity_shipped: int = Field(description="Units shipped on this row.", ge=0)
    quantity_backordered: int = Field(description="Units deferred on this row.", ge=0)
    quantity_unit: QuantityUnit = Field(description="Unit of measure for the shipped quantity.")
    lot_number: Optional[str] = Field(
        default=None, description="Lot number; null only when quantity_shipped is zero."
    )
    expiration_date: Optional[str] = Field(
        default=None, description="Lot expiration date; null only when quantity_shipped is zero."
    )


class Shipment(BaseModel):
    purchase_order_id: str = Field(description="Exact purchase-order identity fulfilled.")
    order_version: int = Field(description="Exact purchase-order version fulfilled.", ge=1)
    shipment_id: str = Field(description="Business shipment identity, stable across versions.")
    shipment_version: int = Field(
        description="Version number starting at 1; the highest version is current.", ge=1
    )
    supersedes_shipment_version: Optional[int] = Field(
        default=None, description="Prior shipment version replaced; null only for version 1."
    )
    pharmacy_id: str = Field(description="Ship-to pharmacy identifier; PHM-014.")
    distributor_account_id: str = Field(description="Distributor account identifier; WHL-118.")
    carrier: Optional[str] = Field(
        default=None, description="Freight carrier name; null only when status is CANCELLED."
    )
    tracking_number: Optional[str] = Field(
        default=None, description="Carrier tracking identifier; null only when status is CANCELLED."
    )
    shipped_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC carrier custody transfer; null only when CANCELLED."
    )
    expected_delivery_date: Optional[str] = Field(
        default=None, description="Expected delivery calendar date; null only when CANCELLED."
    )
    status: Literal["SHIPPED", "BACKORDERED", "CANCELLED"] = Field(
        description="SHIPPED, BACKORDERED or CANCELLED, derived from line quantities."
    )
    line_items: List[ShipmentLine] = Field(description="Lot-level shipment rows.")
    total_quantity_shipped: int = Field(
        description="Sum of every line quantity_shipped.", ge=0
    )


class Carrier(BaseModel):
    carrier_name: str = Field(description="Freight carrier name copied onto the shipment wire.")
    service_level: str = Field(description="Local service label for carrier selection.")
    transit_days: int = Field(description="Local expected transit days.", ge=0)
    active: bool = Field(description="Only active carriers may be used on a draft or export.")


class DrugCatalogEntry(BaseModel):
    drug_ndc: str = Field(description="11-digit NDC in 5-4-2 form.")
    drug_name: str = Field(description="Catalog drug name.")
    strength: str = Field(description="Catalog strength label.")
    dosage_form: str = Field(description="Catalog dosage form label.")
    quantity_unit: QuantityUnit = Field(
        description="Catalog unit of measure; order lines must match without conversion."
    )
    unit_cost: float = Field(description="Catalog normal cost in two-decimal USD.", ge=0)
    active: bool = Field(description="Only active entries may be ordered, reserved or shipped.")


class PharmacyAccount(BaseModel):
    distributor_account_id: str = Field(description="Distributor account identifier; WHL-118.")
    pharmacy_id: str = Field(description="Pharmacy identifier served by the account; PHM-014.")
    account_name: str = Field(description="Local account label.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(
        description="ACTIVE is required for import, reservation and shipment export."
    )
    default_carrier: str = Field(
        description="Freight carrier used when create_shipment_draft omits carrier."
    )


def _default_pharmacy_accounts() -> Dict[str, PharmacyAccount]:
    return {
        DISTRIBUTOR_ACCOUNT_ID: PharmacyAccount(
            distributor_account_id=DISTRIBUTOR_ACCOUNT_ID,
            pharmacy_id=PHARMACY_ID,
            account_name="Kettle Wholesale Drug account",
            status="ACTIVE",
            default_carrier="Wabash Freight Lines",
        )
    }


def _default_drug_catalog() -> Dict[str, DrugCatalogEntry]:
    return {
        "00093-7180-56": DrugCatalogEntry(
            drug_ndc="00093-7180-56",
            drug_name="Metformin HCl 500 mg tablet",
            strength="500 mg",
            dosage_form="tablet",
            quantity_unit="tablet",
            unit_cost=0.08,
            active=True,
        )
    }


def _default_carriers() -> Dict[str, Carrier]:
    return {
        "Wabash Freight Lines": Carrier(
            carrier_name="Wabash Freight Lines",
            service_level="Standard",
            transit_days=2,
            active=True,
        ),
        "Prairie State Freight": Carrier(
            carrier_name="Prairie State Freight",
            service_level="Expedited",
            transit_days=1,
            active=True,
        ),
    }


def _default_stock_lots() -> Dict[str, StockLot]:
    return {
        "LOT-24F118": StockLot(
            lot_number="LOT-24F118",
            drug_ndc="00093-7180-56",
            expiration_date="2027-11-30",
            quantity_on_hand=1200,
            quantity_reserved=0,
            warehouse_location="A-01",
        ),
        "LOT-25A207": StockLot(
            lot_number="LOT-25A207",
            drug_ndc="00093-7180-56",
            expiration_date="2028-04-30",
            quantity_on_hand=800,
            quantity_reserved=0,
            warehouse_location="A-02",
        ),
        "LOT-23D045": StockLot(
            lot_number="LOT-23D045",
            drug_ndc="00093-7180-56",
            expiration_date="2026-05-31",
            quantity_on_hand=40,
            quantity_reserved=0,
            warehouse_location="B-07",
        ),
    }


class KettleWholesaleDrugState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="Console clock as an ISO 8601 UTC instant; the runtime owns advancement.",
    )
    pharmacy_accounts: Dict[str, PharmacyAccount] = Field(
        default_factory=_default_pharmacy_accounts,
        description="Static distributor accounts keyed by distributor_account_id.",
    )
    drug_catalog: Dict[str, DrugCatalogEntry] = Field(
        default_factory=_default_drug_catalog,
        description="Static drug catalog keyed by NDC.",
    )
    carriers: Dict[str, Carrier] = Field(
        default_factory=_default_carriers,
        description="Static freight carrier reference keyed by carrier_name.",
    )
    stock_lots: Dict[str, StockLot] = Field(
        default_factory=_default_stock_lots,
        description="Local lot inventory keyed by lot_number.",
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict,
        description="Imported purchase-order versions keyed by '<purchase_order_id>|<order_version>'.",
    )
    reservations: Dict[str, StockReservation] = Field(
        default_factory=dict,
        description="Local stock reservations keyed by reservation_id.",
    )
    shipment_drafts: Dict[str, ShipmentDraft] = Field(
        default_factory=dict,
        description="Local shipment drafts keyed by draft_id.",
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict,
        description="Exported shipment confirmations keyed by '<shipment_id>|<shipment_version>'.",
    )
    reservation_seq: int = Field(default=0, description="Last issued reservation sequence number.", ge=0)
    draft_seq: int = Field(default=0, description="Last issued draft sequence number.", ge=0)
    shipment_seq: int = Field(default=0, description="Last issued shipment sequence number.", ge=0)


DATABASE_SCHEMA = [
    PurchaseOrderLine,
    PurchaseOrder,
    StockLot,
    StockReservation,
    ShipmentDraftLine,
    ShipmentDraft,
    ShipmentLine,
    Shipment,
    Carrier,
    DrugCatalogEntry,
    PharmacyAccount,
    KettleWholesaleDrugState,
]


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _po_key(purchase_order_id: str, order_version: int) -> str:
    return f"{purchase_order_id}|{order_version}"


def _shipment_key(shipment_id: str, shipment_version: int) -> str:
    return f"{shipment_id}|{shipment_version}"


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _decimal_money(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    return amount


def _is_two_place(amount: Decimal) -> bool:
    try:
        return amount == amount.quantize(CENT)
    except InvalidOperation:
        return False


def _po_total_reconciles(po: PurchaseOrder) -> bool:
    total = Decimal("0")
    for line in po.line_items:
        cost = _decimal_money(line.unit_cost)
        if cost is None or not _is_two_place(cost):
            return False
        total += cost * line.quantity_ordered
    received = _decimal_money(po.order_total)
    if received is None or not _is_two_place(received):
        return False
    return received == total


def _po_wire(po: PurchaseOrder) -> dict:
    return {
        "purchase_order_id": po.purchase_order_id,
        "order_version": po.order_version,
        "supersedes_version": po.supersedes_version,
        "pharmacy_id": po.pharmacy_id,
        "distributor_account_id": po.distributor_account_id,
        "line_items": [
            {
                "line_number": line.line_number,
                "drug_ndc": line.drug_ndc,
                "drug_name": line.drug_name,
                "quantity_ordered": line.quantity_ordered,
                "quantity_unit": line.quantity_unit,
                "unit_cost": line.unit_cost,
            }
            for line in po.line_items
        ],
        "order_total": po.order_total,
        "requested_delivery_date": po.requested_delivery_date,
        "submitted_at": po.submitted_at,
        "status": po.status,
        "notes": po.notes,
    }


def _line_wire(line: "Union[ShipmentDraftLine, ShipmentLine]") -> dict:
    return {
        "line_number": line.line_number,
        "drug_ndc": line.drug_ndc,
        "quantity_shipped": line.quantity_shipped,
        "quantity_backordered": line.quantity_backordered,
        "quantity_unit": line.quantity_unit,
        "lot_number": line.lot_number,
        "expiration_date": line.expiration_date,
    }


def _draft_wire(draft: ShipmentDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "mode": draft.mode,
        "state": draft.state,
        "shipment_id": draft.shipment_id,
        "purchase_order_id": draft.purchase_order_id,
        "order_version": draft.order_version,
        "supersedes_shipment_version": draft.supersedes_shipment_version,
        "carrier": draft.carrier,
        "tracking_number": draft.tracking_number,
        "shipped_at": draft.shipped_at,
        "expected_delivery_date": draft.expected_delivery_date,
        "line_items": [_line_wire(line) for line in draft.line_items],
    }


def _shipment_wire(shipment: Shipment) -> dict:
    return {
        "purchase_order_id": shipment.purchase_order_id,
        "order_version": shipment.order_version,
        "shipment_id": shipment.shipment_id,
        "shipment_version": shipment.shipment_version,
        "supersedes_shipment_version": shipment.supersedes_shipment_version,
        "pharmacy_id": shipment.pharmacy_id,
        "distributor_account_id": shipment.distributor_account_id,
        "carrier": shipment.carrier,
        "tracking_number": shipment.tracking_number,
        "shipped_at": shipment.shipped_at,
        "expected_delivery_date": shipment.expected_delivery_date,
        "status": shipment.status,
        "line_items": [_line_wire(line) for line in shipment.line_items],
        "total_quantity_shipped": shipment.total_quantity_shipped,
    }


def _shipped_by_lot(
    lines: List[Union[ShipmentDraftLine, ShipmentLine]],
) -> Dict[str, int]:
    totals: Dict[str, int] = {}
    for line in lines:
        if line.quantity_shipped > 0 and line.lot_number:
            totals[line.lot_number] = totals.get(line.lot_number, 0) + line.quantity_shipped
    return totals


def _to_shipment_line(line: ShipmentDraftLine) -> ShipmentLine:
    return ShipmentLine(
        line_number=line.line_number,
        drug_ndc=line.drug_ndc,
        quantity_shipped=line.quantity_shipped,
        quantity_backordered=line.quantity_backordered,
        quantity_unit=line.quantity_unit,
        lot_number=line.lot_number,
        expiration_date=line.expiration_date,
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break Kettle stock, version or evidence invariants."""
    lots = after.get("stock_lots") or {}
    reservations = after.get("reservations") or {}
    purchase_orders = after.get("purchase_orders") or {}
    shipments = after.get("shipments") or {}
    drafts = after.get("shipment_drafts") or {}

    for key, old in (before.get("purchase_orders") or {}).items():
        if purchase_orders.get(key) != old:
            raise ValueError(
                f"purchase order version {key} field purchase_order_id is peer-owned evidence and cannot be changed or removed; "
                f"accept a new version through import_purchase_order instead"
            )
    for key, old in (before.get("shipments") or {}).items():
        if shipments.get(key) != old:
            raise ValueError(
                f"shipment {key} field shipment_id is an exported confirmation and cannot be changed or removed; "
                f"export a new shipment_version instead"
            )

    held_by_lot: Dict[str, int] = {}
    for reservation_id, reservation in reservations.items():
        lot_number = reservation.get("lot_number")
        if lot_number not in lots:
            raise ValueError(
                f"stock reservation {reservation_id} field lot_number is {lot_number!r}, which is not a stock lot; "
                f"accepted values are existing lot_number keys"
            )
        po_key = f"{reservation.get('purchase_order_id')}|{reservation.get('order_version')}"
        if po_key not in purchase_orders:
            raise ValueError(
                f"stock reservation {reservation_id} field order_version cites purchase order version {po_key}, which was not imported"
            )
        quantity = reservation.get("quantity")
        if not isinstance(quantity, int) or quantity < 0:
            raise ValueError(
                f"stock reservation {reservation_id} field quantity is {quantity!r}; accepted values are integers >= 0"
            )
        if reservation.get("status") == "HELD":
            held_by_lot[lot_number] = held_by_lot.get(lot_number, 0) + quantity

    for lot_number, lot in lots.items():
        on_hand = lot.get("quantity_on_hand")
        reserved = lot.get("quantity_reserved")
        if not isinstance(on_hand, int) or not isinstance(reserved, int) or on_hand < 0 or reserved < 0 or reserved > on_hand:
            raise ValueError(
                f"stock lot {lot_number} field quantity_reserved is {reserved!r} against quantity_on_hand {on_hand!r}; "
                f"accepted values are 0 <= quantity_reserved <= quantity_on_hand"
            )
        held = held_by_lot.get(lot_number, 0)
        if held != reserved:
            raise ValueError(
                f"stock lot {lot_number} field quantity_reserved is {reserved} but HELD reservations total {held}; "
                f"set quantity_reserved to {held} or seed the matching HELD reservations"
            )

    for key, shipment in shipments.items():
        shipment_id = shipment.get("shipment_id")
        version = shipment.get("shipment_version")
        predecessor = shipment.get("supersedes_shipment_version")
        if version == 1 and predecessor is not None:
            raise ValueError(
                f"shipment {key} field supersedes_shipment_version is {predecessor!r}; accepted value for version 1 is null"
            )
        if isinstance(version, int) and version > 1:
            if predecessor != version - 1 or f"{shipment_id}|{predecessor}" not in shipments:
                raise ValueError(
                    f"shipment {key} field supersedes_shipment_version is {predecessor!r}; accepted value is {version - 1} with that version present"
                )
        lines = shipment.get("line_items") or []
        total = sum(line.get("quantity_shipped") or 0 for line in lines)
        if total != shipment.get("total_quantity_shipped"):
            raise ValueError(
                f"shipment {key} field total_quantity_shipped is {shipment.get('total_quantity_shipped')!r}; "
                f"accepted value is the line sum {total}"
            )
        if shipment.get("status") == "CANCELLED":
            if total != 0:
                raise ValueError(
                    f"shipment {key} field status is CANCELLED with total_quantity_shipped {total}; accepted cancel evidence ships 0 units"
                )
            for field_name in ("carrier", "tracking_number", "shipped_at", "expected_delivery_date"):
                if shipment.get(field_name) is not None:
                    raise ValueError(
                        f"shipment {key} field {field_name} must be null when status is CANCELLED"
                    )
        else:
            for line in lines:
                if (line.get("quantity_shipped") or 0) > 0 and (
                    line.get("lot_number") is None or line.get("expiration_date") is None
                ):
                    raise ValueError(
                        f"shipment {key} line {line.get('line_number')} field lot_number requires a lot and expiration_date "
                        f"whenever quantity_shipped is positive"
                    )
        po_key = f"{shipment.get('purchase_order_id')}|{shipment.get('order_version')}"
        if po_key not in purchase_orders:
            raise ValueError(
                f"shipment {key} field order_version cites purchase order version {po_key}, which was not imported"
            )

    for draft_id, draft in drafts.items():
        po_key = f"{draft.get('purchase_order_id')}|{draft.get('order_version')}"
        if po_key not in purchase_orders:
            raise ValueError(
                f"shipment draft {draft_id} field order_version cites purchase order version {po_key}, which was not imported"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class KettleWholesaleDrug:
    """Fulfillment console for Kettle Wholesale Drug account WHL-118."""

    def __init__(self, config: dict):
        self.config = KettleWholesaleDrugState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        instant = _parse_instant(self.config.current_time)
        if instant is None:
            return datetime(2026, 8, 3, 13, 0, tzinfo=timezone.utc)
        return instant

    def _local_today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _po_current_version(self, purchase_order_id: str) -> Optional[int]:
        versions = [
            po.order_version
            for po in self.config.purchase_orders.values()
            if po.purchase_order_id == purchase_order_id
        ]
        return max(versions) if versions else None

    def _shipment_current_version(self, shipment_id: str) -> Optional[int]:
        versions = [
            shipment.shipment_version
            for shipment in self.config.shipments.values()
            if shipment.shipment_id == shipment_id
        ]
        return max(versions) if versions else None

    def _po_row(self, po: PurchaseOrder) -> dict:
        row = _po_wire(po)
        row["is_current"] = self._po_current_version(po.purchase_order_id) == po.order_version
        row["order_total_reconciles"] = _po_total_reconciles(po)
        return row

    def _shipment_row(self, shipment: Shipment) -> dict:
        row = _shipment_wire(shipment)
        row["is_current"] = (
            self._shipment_current_version(shipment.shipment_id) == shipment.shipment_version
        )
        return row

    def _candidate(self) -> KettleWholesaleDrugState:
        return self.config.model_copy(deep=True)

    def _commit(self, candidate: KettleWholesaleDrugState) -> Optional[dict]:
        try:
            rebuilt = KettleWholesaleDrugState(**candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            return _refusal(
                "invalid_state_transition",
                f"The resulting state failed validation: {first.get('msg', 'invalid value')}.",
            )
        self.config = rebuilt
        return None

    def _next_draft_id(self, candidate: KettleWholesaleDrugState) -> Tuple[str, int]:
        seq = candidate.draft_seq
        while True:
            seq += 1
            draft_id = f"DRF-{seq:06d}"
            if draft_id not in candidate.shipment_drafts:
                return draft_id, seq

    def _next_shipment_id(self, candidate: KettleWholesaleDrugState) -> Tuple[str, int]:
        seq = candidate.shipment_seq
        existing = {shipment.shipment_id for shipment in candidate.shipments.values()}
        existing.update(draft.shipment_id for draft in candidate.shipment_drafts.values())
        while True:
            seq += 1
            shipment_id = f"SHP-2026-{seq:05d}"
            if shipment_id not in existing:
                return shipment_id, seq

    def _check_lines(
        self,
        po: PurchaseOrder,
        lines: List[ShipmentDraftLine],
        instant: datetime,
        lots: Dict[str, StockLot],
    ) -> Optional[dict]:
        reference_date = instant.astimezone(LOCAL_TZ).date()
        po_lines = {line.line_number: line for line in po.line_items}
        shipped_by_line: Dict[int, int] = {}
        backordered_by_line: Dict[int, int] = {}
        for line in lines:
            po_line = po_lines.get(line.line_number)
            if po_line is None:
                return _refusal(
                    "unknown_po_line",
                    f"Line number {line.line_number} is not a line of purchase order {po.purchase_order_id} version {po.order_version}.",
                    "line_items",
                )
            if line.drug_ndc != po_line.drug_ndc:
                return _refusal(
                    "drug_ndc_mismatch",
                    f"Line {line.line_number} cites NDC {line.drug_ndc} but the purchase order line cites {po_line.drug_ndc}.",
                    "line_items",
                )
            if line.quantity_unit != po_line.quantity_unit:
                return _refusal(
                    "quantity_unit_mismatch",
                    f"Line {line.line_number} cites unit {line.quantity_unit} but the purchase order line cites {po_line.quantity_unit}; units are never converted.",
                    "line_items",
                )
            entry = self.config.drug_catalog.get(line.drug_ndc)
            if entry is None or not entry.active:
                return _refusal(
                    "unknown_drug_ndc",
                    f"Line {line.line_number} cites NDC {line.drug_ndc}, which is not an active catalog entry.",
                    "line_items",
                )
            if line.quantity_shipped > 0:
                if not line.lot_number or not line.expiration_date:
                    return _refusal(
                        "lot_required",
                        f"Line {line.line_number} ships {line.quantity_shipped} units without a lot number and expiration date.",
                        "line_items",
                    )
                lot = lots.get(line.lot_number)
                if lot is None:
                    return _refusal(
                        "unknown_lot",
                        f"Line {line.line_number} cites lot {line.lot_number}, which is not in local stock.",
                        "line_items",
                    )
                if lot.drug_ndc != line.drug_ndc:
                    return _refusal(
                        "lot_drug_mismatch",
                        f"Line {line.line_number} cites lot {line.lot_number} holding NDC {lot.drug_ndc}, not {line.drug_ndc}.",
                        "line_items",
                    )
                if line.expiration_date != lot.expiration_date:
                    return _refusal(
                        "lot_expiration_mismatch",
                        f"Line {line.line_number} cites expiration_date {line.expiration_date} but lot {line.lot_number} expires {lot.expiration_date}.",
                        "line_items",
                    )
                expiry = _parse_date(lot.expiration_date)
                if expiry is None or reference_date >= expiry:
                    return _refusal(
                        "lot_expired",
                        f"Lot {line.lot_number} expires {lot.expiration_date} and cannot be shipped on {reference_date.isoformat()}.",
                        "line_items",
                    )
            else:
                if line.lot_number is not None or line.expiration_date is not None:
                    return _refusal(
                        "lot_on_zero_shipped",
                        f"Line {line.line_number} ships zero units and must carry a null lot_number and expiration_date.",
                        "line_items",
                    )
            shipped_by_line[line.line_number] = (
                shipped_by_line.get(line.line_number, 0) + line.quantity_shipped
            )
            backordered_by_line[line.line_number] = (
                backordered_by_line.get(line.line_number, 0) + line.quantity_backordered
            )
        for line_number, po_line in po_lines.items():
            accounted = shipped_by_line.get(line_number, 0) + backordered_by_line.get(line_number, 0)
            if accounted != po_line.quantity_ordered:
                return _refusal(
                    "line_quantity_mismatch",
                    f"Purchase order line {line_number} ordered {po_line.quantity_ordered} units but the shipment accounts for {accounted} shipped plus backordered.",
                    "line_items",
                )
        return None

    def _common_draft_refusal(
        self, draft: ShipmentDraft, po: PurchaseOrder, lots: Dict[str, StockLot]
    ) -> Optional[dict]:
        carrier = self.config.carriers.get(draft.carrier or "")
        if carrier is None or not carrier.active:
            return _refusal(
                "carrier_not_available",
                f"Carrier {draft.carrier!r} is not an active freight carrier; choose one from list_reference_data.",
                "carrier",
            )
        if not draft.tracking_number or not draft.tracking_number.strip():
            return _refusal(
                "invalid_tracking_number",
                "tracking_number must be a non-empty string.",
                "tracking_number",
            )
        instant = _parse_instant(draft.shipped_at)
        if instant is None:
            return _refusal(
                "invalid_shipped_at",
                "shipped_at must be an ISO 8601 UTC timestamp such as 2026-08-04T09:15:00Z.",
                "shipped_at",
            )
        delivery_date = _parse_date(draft.expected_delivery_date)
        if delivery_date is None:
            return _refusal(
                "invalid_expected_delivery_date",
                "expected_delivery_date must be a calendar date in YYYY-MM-DD form.",
                "expected_delivery_date",
            )
        if delivery_date < instant.astimezone(LOCAL_TZ).date():
            return _refusal(
                "expected_delivery_before_shipment",
                f"expected_delivery_date {delivery_date.isoformat()} precedes the shipped_at local date {instant.astimezone(LOCAL_TZ).date().isoformat()}.",
                "expected_delivery_date",
            )
        return self._check_lines(po, draft.line_items, instant, lots)

    def _correction_capacity_refusal(
        self, lots: Dict[str, StockLot], prior: Shipment, lines: List[ShipmentDraftLine]
    ) -> Optional[dict]:
        prior_by_lot = _shipped_by_lot(prior.line_items)
        new_by_lot = _shipped_by_lot(lines)
        for lot_number in sorted(new_by_lot):
            delta = new_by_lot[lot_number] - prior_by_lot.get(lot_number, 0)
            if delta <= 0:
                continue
            lot = lots.get(lot_number)
            if lot is None:
                return _refusal(
                    "unknown_lot",
                    f"Lot {lot_number} is not in local stock.",
                    "line_items",
                )
            available = lot.quantity_on_hand - lot.quantity_reserved
            if delta > available:
                return _refusal(
                    "insufficient_stock",
                    f"Lot {lot_number} has {available} units available but the correction adds {delta}.",
                    "line_items",
                )
        if sum(new_by_lot.values()) <= 0:
            return _refusal(
                "zero_total_shipped",
                "A correction of a shipment that already recorded carrier custody must ship at least one unit; zero-shipped BACKORDERED shipments are withdrawn with create_shipment_cancellation_draft.",
                "line_items",
            )
        return None

    def _draft_lines_from_reservations(
        self, po: PurchaseOrder, reservations: List[StockReservation], lots: Dict[str, StockLot]
    ) -> List[ShipmentDraftLine]:
        po_lines = {line.line_number: line for line in po.line_items}
        grouped: Dict[Tuple[int, str], int] = {}
        for reservation in reservations:
            if reservation.quantity <= 0:
                continue
            key = (reservation.line_number, reservation.lot_number)
            grouped[key] = grouped.get(key, 0) + reservation.quantity
        lines: List[ShipmentDraftLine] = []
        for line_number in sorted(po_lines):
            po_line = po_lines[line_number]
            rows = sorted(
                (lot_number, quantity)
                for (row_line, lot_number), quantity in grouped.items()
                if row_line == line_number
            )
            shipped_total = 0
            for lot_number, quantity in rows:
                lot = lots.get(lot_number)
                if lot is None:
                    continue
                lines.append(
                    ShipmentDraftLine(
                        line_number=line_number,
                        drug_ndc=po_line.drug_ndc,
                        quantity_shipped=quantity,
                        quantity_backordered=0,
                        quantity_unit=po_line.quantity_unit,
                        lot_number=lot_number,
                        expiration_date=lot.expiration_date,
                    )
                )
                shipped_total += quantity
            remainder = po_line.quantity_ordered - shipped_total
            if remainder > 0:
                lines.append(
                    ShipmentDraftLine(
                        line_number=line_number,
                        drug_ndc=po_line.drug_ndc,
                        quantity_shipped=0,
                        quantity_backordered=remainder,
                        quantity_unit=po_line.quantity_unit,
                        lot_number=None,
                        expiration_date=None,
                    )
                )
        return lines

    # -- inbound handoff ----------------------------------------------------

    @tool
    def import_purchase_order(
        self,
        purchase_order_id: str,
        order_version: int,
        supersedes_version: Optional[int],
        pharmacy_id: str,
        distributor_account_id: str,
        line_items: List[dict],
        order_total: float,
        requested_delivery_date: str,
        submitted_at: str,
        status: Literal["SUBMITTED", "CANCELLED"],
        notes: Optional[str],
    ) -> dict:
        """Import one purchase-order wire version from Larkspur Community Pharmacy.

        Stores every received field verbatim for reservation and readback. Refuses without
        writing when submitted_at is later than the console clock, the pharmacy or account is
        outside this console, the account is inactive, a line NDC/unit is unknown, the version
        chain is broken, the current version is already CANCELLED, or an identical version was
        already imported. A CANCELLED version is accepted and retires the order.

        Args:
            purchase_order_id: Peer purchase-order identifier, preserved exactly as received.
            order_version: Version number starting at 1; a later version must name the current highest version.
            supersedes_version: Prior order_version replaced; null only when order_version is 1.
            pharmacy_id: Ship-to pharmacy identifier; must be PHM-014.
            distributor_account_id: Distributor account identifier; must be WHL-118.
            line_items: Array of lines, each with line_number (integer), drug_ndc (string), drug_name (string), quantity_ordered (positive integer), quantity_unit (tablet, capsule, ml, gram, patch or vial) and unit_cost (two-decimal USD number).
            order_total: Received two-decimal USD total, preserved even when it does not reconcile.
            requested_delivery_date: Requested delivery calendar date YYYY-MM-DD in America/Indiana/Indianapolis.
            submitted_at: ISO 8601 UTC timestamp that must not be later than the console current_time.
            status: SUBMITTED or CANCELLED; CANCELLED is terminal for the order.
            notes: Received note, or null.

        Returns:
            The stored purchase-order wire object with the same keys and values that were received; a refusal object with an error code otherwise.
        """
        if not isinstance(purchase_order_id, str) or not purchase_order_id.strip():
            return _refusal(
                "invalid_purchase_order_id",
                "purchase_order_id must be a non-empty string.",
                "purchase_order_id",
            )
        if isinstance(order_version, bool) or not isinstance(order_version, int) or order_version < 1:
            return _refusal(
                "invalid_order_version",
                "order_version must be an integer >= 1.",
                "order_version",
            )
        if supersedes_version is not None and (
            isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
        ):
            return _refusal(
                "invalid_supersedes_version",
                "supersedes_version must be an integer or null.",
                "supersedes_version",
            )
        if not isinstance(pharmacy_id, str) or not pharmacy_id.strip():
            return _refusal("invalid_pharmacy_id", "pharmacy_id must be a non-empty string.", "pharmacy_id")
        if not isinstance(distributor_account_id, str) or not distributor_account_id.strip():
            return _refusal(
                "invalid_distributor_account_id",
                "distributor_account_id must be a non-empty string.",
                "distributor_account_id",
            )
        if status not in ("SUBMITTED", "CANCELLED"):
            return _refusal("invalid_status", "status must be SUBMITTED or CANCELLED.", "status")
        if notes is not None and not isinstance(notes, str):
            return _refusal("invalid_notes", "notes must be a string or null.", "notes")
        if pharmacy_id != PHARMACY_ID:
            return _refusal(
                "pharmacy_not_served",
                f"This console fulfils pharmacy {PHARMACY_ID} only; received pharmacy_id {pharmacy_id}.",
                "pharmacy_id",
            )
        if distributor_account_id != DISTRIBUTOR_ACCOUNT_ID:
            return _refusal(
                "account_not_served",
                f"This console is distributor account {DISTRIBUTOR_ACCOUNT_ID} only; received {distributor_account_id}.",
                "distributor_account_id",
            )
        account = self.config.pharmacy_accounts.get(distributor_account_id)
        if account is None or account.status != "ACTIVE":
            return _refusal(
                "account_inactive",
                f"Distributor account {distributor_account_id} is not active; purchase orders cannot be imported.",
                "distributor_account_id",
            )
        submitted_instant = _parse_instant(submitted_at)
        if submitted_instant is None:
            return _refusal(
                "invalid_submitted_at",
                "submitted_at must be an ISO 8601 UTC timestamp such as 2026-08-03T15:20:00Z.",
                "submitted_at",
            )
        if submitted_instant > self._now():
            return _refusal(
                "future_evidence",
                f"submitted_at {submitted_at} is later than the console current_time {self.config.current_time}; import it after the clock reaches that instant.",
                "submitted_at",
            )
        delivery_date = _parse_date(requested_delivery_date)
        if delivery_date is None:
            return _refusal(
                "invalid_requested_delivery_date",
                "requested_delivery_date must be a calendar date in YYYY-MM-DD form.",
                "requested_delivery_date",
            )
        received_total = _decimal_money(order_total)
        if received_total is None or not _is_two_place(received_total):
            return _refusal(
                "invalid_order_total",
                "order_total must be a numeric USD amount with at most two decimal places.",
                "order_total",
            )
        if received_total < 0:
            return _refusal(
                "invalid_order_total",
                f"order_total must not be negative; received {received_total}.",
                "order_total",
            )
        if not isinstance(line_items, list) or not line_items:
            return _refusal(
                "invalid_line_items",
                "line_items must be a non-empty array of purchase-order lines.",
                "line_items",
            )
        parsed_lines: List[PurchaseOrderLine] = []
        seen_line_numbers: List[int] = []
        for index, item in enumerate(line_items):
            if not isinstance(item, dict):
                return _refusal(
                    "invalid_line_item",
                    f"line_items[{index}] must be an object with line_number, drug_ndc, drug_name, quantity_ordered, quantity_unit and unit_cost.",
                    "line_items",
                )
            line_number = item.get("line_number")
            if isinstance(line_number, bool) or not isinstance(line_number, int) or line_number < 1:
                return _refusal(
                    "invalid_line_number",
                    f"line_items[{index}].line_number must be an integer >= 1.",
                    "line_items",
                )
            if line_number in seen_line_numbers:
                return _refusal(
                    "duplicate_line_number",
                    f"line_items[{index}].line_number {line_number} appears twice in this order version.",
                    "line_items",
                )
            seen_line_numbers.append(line_number)
            drug_ndc = item.get("drug_ndc")
            if not isinstance(drug_ndc, str) or not drug_ndc.strip():
                return _refusal(
                    "invalid_drug_ndc",
                    f"line_items[{index}].drug_ndc must be a non-empty string.",
                    "line_items",
                )
            drug_name = item.get("drug_name")
            if not isinstance(drug_name, str) or not drug_name.strip():
                return _refusal(
                    "invalid_drug_name",
                    f"line_items[{index}].drug_name must be a non-empty string.",
                    "line_items",
                )
            quantity_ordered = item.get("quantity_ordered")
            if (
                isinstance(quantity_ordered, bool)
                or not isinstance(quantity_ordered, int)
                or quantity_ordered < 1
            ):
                return _refusal(
                    "invalid_quantity_ordered",
                    f"line_items[{index}].quantity_ordered must be a positive integer count.",
                    "line_items",
                )
            quantity_unit = item.get("quantity_unit")
            if quantity_unit not in ("tablet", "capsule", "ml", "gram", "patch", "vial"):
                return _refusal(
                    "invalid_quantity_unit",
                    f"line_items[{index}].quantity_unit must be one of tablet, capsule, ml, gram, patch or vial.",
                    "line_items",
                )
            unit_cost = _decimal_money(item.get("unit_cost"))
            if unit_cost is None or unit_cost < 0 or not _is_two_place(unit_cost):
                return _refusal(
                    "invalid_unit_cost",
                    f"line_items[{index}].unit_cost must be a numeric USD amount with at most two decimal places and not negative.",
                    "line_items",
                )
            entry = self.config.drug_catalog.get(drug_ndc)
            if entry is None or not entry.active:
                return _refusal(
                    "unknown_drug_ndc",
                    f"line_items[{index}].drug_ndc {drug_ndc} is not an active Kettle catalog entry.",
                    "line_items",
                )
            if entry.quantity_unit != quantity_unit:
                return _refusal(
                    "quantity_unit_mismatch",
                    f"line_items[{index}].quantity_unit {quantity_unit} does not match NDC {drug_ndc} catalog unit {entry.quantity_unit}; units are never converted.",
                    "line_items",
                )
            parsed_lines.append(
                PurchaseOrderLine(
                    line_number=line_number,
                    drug_ndc=drug_ndc,
                    drug_name=drug_name,
                    quantity_ordered=quantity_ordered,
                    quantity_unit=quantity_unit,
                    unit_cost=float(unit_cost),
                )
            )
        key = _po_key(purchase_order_id, order_version)
        candidate_wire = {
            "purchase_order_id": purchase_order_id,
            "order_version": order_version,
            "supersedes_version": supersedes_version,
            "pharmacy_id": pharmacy_id,
            "distributor_account_id": distributor_account_id,
            "line_items": [
                {
                    "line_number": line.line_number,
                    "drug_ndc": line.drug_ndc,
                    "drug_name": line.drug_name,
                    "quantity_ordered": line.quantity_ordered,
                    "quantity_unit": line.quantity_unit,
                    "unit_cost": line.unit_cost,
                }
                for line in parsed_lines
            ],
            "order_total": float(received_total),
            "requested_delivery_date": requested_delivery_date,
            "submitted_at": submitted_at,
            "status": status,
            "notes": notes,
        }
        existing = self.config.purchase_orders.get(key)
        if existing is not None:
            if _po_wire(existing) == candidate_wire:
                return _refusal(
                    "duplicate_purchase_order_version",
                    f"Purchase order {purchase_order_id} version {order_version} was already imported with identical content.",
                    "order_version",
                )
            return _refusal(
                "conflicting_purchase_order_version",
                f"Purchase order {purchase_order_id} version {order_version} was already imported with different content; the pharmacy must send a new order_version instead.",
                "order_version",
            )
        current_version = self._po_current_version(purchase_order_id)
        if order_version == 1:
            if supersedes_version is not None:
                return _refusal(
                    "invalid_supersession",
                    f"order_version 1 must carry supersedes_version null, not {supersedes_version}.",
                    "supersedes_version",
                )
        else:
            if current_version is None:
                return _refusal(
                    "unknown_predecessor_version",
                    f"order_version {order_version} supersedes version {supersedes_version} but no earlier version of {purchase_order_id} was imported; start at version 1.",
                    "supersedes_version",
                )
            current_po = self.config.purchase_orders.get(_po_key(purchase_order_id, current_version))
            if current_po is not None and current_po.status == "CANCELLED":
                return _refusal(
                    "purchase_order_retired",
                    f"Purchase order {purchase_order_id} version {current_version} is CANCELLED, which is terminal; no later version is accepted.",
                    "order_version",
                )
            if order_version <= current_version or supersedes_version != current_version:
                return _refusal(
                    "invalid_supersession",
                    f"order_version {order_version} must be greater than the current version {current_version} and supersede exactly {current_version}; received supersedes_version {supersedes_version}.",
                    "supersedes_version",
                )
        try:
            po = PurchaseOrder(
                purchase_order_id=purchase_order_id,
                order_version=order_version,
                supersedes_version=supersedes_version,
                pharmacy_id=pharmacy_id,
                distributor_account_id=distributor_account_id,
                line_items=parsed_lines,
                order_total=float(received_total),
                requested_delivery_date=requested_delivery_date,
                submitted_at=submitted_at,
                status=status,
                notes=notes,
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            return _refusal(
                "invalid_purchase_order",
                f"The received purchase-order wire is not acceptable: {first.get('msg', 'invalid value')}.",
                "order_version",
            )
        candidate = self._candidate()
        candidate.purchase_orders[key] = po
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _po_wire(po)

    # -- reads --------------------------------------------------------------

    @tool
    def list_purchase_orders(
        self, purchase_order_id: Optional[str] = None, order_version: Optional[int] = None
    ) -> dict:
        """Read imported purchase-order versions, including superseded and CANCELLED ones.

        Each row retains every received wire field and adds is_current (true only for the
        highest order_version of that id) and order_total_reconciles. Reads never change state.

        Args:
            purchase_order_id: Optional exact purchase-order identifier from an import result or this list.
            order_version: Optional exact version; requires purchase_order_id and returns exactly that version.

        Returns:
            purchase_orders: array ordered by purchase_order_id then order_version, each row carrying the received wire values plus is_current and order_total_reconciles; a refusal with error code when the id or version is unknown.
        """
        if purchase_order_id is not None and (
            not isinstance(purchase_order_id, str) or not purchase_order_id.strip()
        ):
            return _refusal(
                "invalid_purchase_order_id",
                "purchase_order_id must be a non-empty string when supplied.",
                "purchase_order_id",
            )
        if order_version is not None:
            if isinstance(order_version, bool) or not isinstance(order_version, int):
                return _refusal(
                    "invalid_order_version",
                    "order_version must be an integer when supplied.",
                    "order_version",
                )
            if purchase_order_id is None:
                return _refusal(
                    "missing_purchase_order_id",
                    "order_version requires purchase_order_id.",
                    "purchase_order_id",
                )
        rows: List[PurchaseOrder] = sorted(
            self.config.purchase_orders.values(),
            key=lambda po: (po.purchase_order_id, po.order_version),
        )
        if purchase_order_id is not None:
            rows = [po for po in rows if po.purchase_order_id == purchase_order_id]
            if not rows:
                return _refusal(
                    "purchase_order_not_found",
                    f"No purchase order {purchase_order_id} has been imported.",
                    "purchase_order_id",
                )
            if order_version is not None:
                rows = [po for po in rows if po.order_version == order_version]
                if not rows:
                    return _refusal(
                        "purchase_order_version_not_found",
                        f"Purchase order {purchase_order_id} version {order_version} has not been imported.",
                        "order_version",
                    )
        return {"purchase_orders": [self._po_row(po) for po in rows]}

    @tool
    def list_stock_lots(self, drug_ndc: Optional[str] = None) -> dict:
        """Inspect local lot inventory with derived availability and allocatability.

        Expired lots stay visible for audit but are never allocatable. Reads never change state.

        Args:
            drug_ndc: Optional exact NDC filter such as 00093-7180-56; an unknown NDC yields an empty array.

        Returns:
            stock_lots: array ordered by expiration_date then lot_number with lot_number, drug_ndc, expiration_date, quantity_on_hand, quantity_reserved, derived quantity_available, warehouse_location and allocatable.
        """
        if drug_ndc is not None and (not isinstance(drug_ndc, str) or not drug_ndc.strip()):
            return _refusal(
                "invalid_drug_ndc",
                "drug_ndc must be a non-empty string when supplied.",
                "drug_ndc",
            )
        today = self._local_today()
        rows = sorted(
            self.config.stock_lots.values(),
            key=lambda lot: (lot.expiration_date, lot.lot_number),
        )
        if drug_ndc is not None:
            rows = [lot for lot in rows if lot.drug_ndc == drug_ndc]
        result = []
        for lot in rows:
            available = lot.quantity_on_hand - lot.quantity_reserved
            expiry = _parse_date(lot.expiration_date)
            result.append(
                {
                    "lot_number": lot.lot_number,
                    "drug_ndc": lot.drug_ndc,
                    "expiration_date": lot.expiration_date,
                    "quantity_on_hand": lot.quantity_on_hand,
                    "quantity_reserved": lot.quantity_reserved,
                    "quantity_available": available,
                    "warehouse_location": lot.warehouse_location,
                    "allocatable": available > 0 and expiry is not None and today < expiry,
                }
            )
        return {"stock_lots": result}

    @tool
    def list_shipment_drafts(
        self,
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """Read local shipment drafts in every state, supplying draft_id for later actions.

        Reads never change state.

        Args:
            draft_id: Optional exact draft identifier from a create result or this list.
            shipment_id: Optional shipment identifier to list every draft version of one shipment.
            state: Optional state filter: DRAFT, EXPORTED or DISCARDED.

        Returns:
            shipment_drafts: array ordered by draft_id with draft_id, mode, state, shipment_id, purchase order reference, supersedes_shipment_version, carrier, tracking, dates and line_items; a refusal when the id is unknown.
        """
        if draft_id is not None and (not isinstance(draft_id, str) or not draft_id.strip()):
            return _refusal("invalid_draft_id", "draft_id must be a non-empty string.", "draft_id")
        if shipment_id is not None and (not isinstance(shipment_id, str) or not shipment_id.strip()):
            return _refusal(
                "invalid_shipment_id", "shipment_id must be a non-empty string.", "shipment_id"
            )
        if state is not None and state not in ("DRAFT", "EXPORTED", "DISCARDED"):
            return _refusal(
                "invalid_state", "state must be DRAFT, EXPORTED or DISCARDED.", "state"
            )
        rows = sorted(self.config.shipment_drafts.values(), key=lambda draft: draft.draft_id)
        if draft_id is not None:
            rows = [draft for draft in rows if draft.draft_id == draft_id]
            if not rows:
                return _refusal(
                    "draft_not_found", f"No shipment draft {draft_id} exists.", "draft_id"
                )
        if shipment_id is not None:
            rows = [draft for draft in rows if draft.shipment_id == shipment_id]
            if not rows:
                return _refusal(
                    "draft_not_found",
                    f"No shipment draft exists for shipment {shipment_id}.",
                    "shipment_id",
                )
        if state is not None:
            rows = [draft for draft in rows if draft.state == state]
        return {"shipment_drafts": [_draft_wire(draft) for draft in rows]}

    @tool
    def list_shipments(
        self, shipment_id: Optional[str] = None, shipment_version: Optional[int] = None
    ) -> dict:
        """Read exported shipment confirmations in every version.

        Every row retains the full wire object and adds is_current, true only for the highest
        shipment_version of that shipment_id. Reads never change state.

        Args:
            shipment_id: Optional shipment identifier from an export result or this list.
            shipment_version: Optional exact version; requires shipment_id.

        Returns:
            shipments: array ordered by shipment_id then shipment_version with the wire fields plus is_current; a refusal when the id or version is unknown.
        """
        if shipment_id is not None and (not isinstance(shipment_id, str) or not shipment_id.strip()):
            return _refusal(
                "invalid_shipment_id", "shipment_id must be a non-empty string.", "shipment_id"
            )
        if shipment_version is not None:
            if isinstance(shipment_version, bool) or not isinstance(shipment_version, int):
                return _refusal(
                    "invalid_shipment_version",
                    "shipment_version must be an integer when supplied.",
                    "shipment_version",
                )
            if shipment_id is None:
                return _refusal(
                    "missing_shipment_id",
                    "shipment_version requires shipment_id.",
                    "shipment_id",
                )
        rows = sorted(
            self.config.shipments.values(),
            key=lambda shipment: (shipment.shipment_id, shipment.shipment_version),
        )
        if shipment_id is not None:
            rows = [shipment for shipment in rows if shipment.shipment_id == shipment_id]
            if not rows:
                return _refusal(
                    "shipment_not_found",
                    f"No shipment {shipment_id} has been exported.",
                    "shipment_id",
                )
            if shipment_version is not None:
                rows = [
                    shipment
                    for shipment in rows
                    if shipment.shipment_version == shipment_version
                ]
                if not rows:
                    return _refusal(
                        "shipment_version_not_found",
                        f"Shipment {shipment_id} version {shipment_version} has not been exported.",
                        "shipment_version",
                    )
        return {"shipments": [self._shipment_row(shipment) for shipment in rows]}

    @tool
    def list_reference_data(self) -> dict:
        """Read the static account, drug catalog and freight carrier reference rows.

        Future wire examples are not reference rows. Reads never change state.

        Returns:
            accounts (distributor_account_id, pharmacy_id, account_name, status, default_carrier), drug_catalog (drug_ndc, drug_name, strength, dosage_form, quantity_unit, unit_cost, active) and carriers (carrier_name, service_level, transit_days, active).
        """
        return {
            "accounts": [
                {
                    "distributor_account_id": account.distributor_account_id,
                    "pharmacy_id": account.pharmacy_id,
                    "account_name": account.account_name,
                    "status": account.status,
                    "default_carrier": account.default_carrier,
                }
                for _, account in sorted(self.config.pharmacy_accounts.items())
            ],
            "drug_catalog": [
                {
                    "drug_ndc": entry.drug_ndc,
                    "drug_name": entry.drug_name,
                    "strength": entry.strength,
                    "dosage_form": entry.dosage_form,
                    "quantity_unit": entry.quantity_unit,
                    "unit_cost": entry.unit_cost,
                    "active": entry.active,
                }
                for _, entry in sorted(self.config.drug_catalog.items())
            ],
            "carriers": [
                {
                    "carrier_name": carrier.carrier_name,
                    "service_level": carrier.service_level,
                    "transit_days": carrier.transit_days,
                    "active": carrier.active,
                }
                for _, carrier in sorted(self.config.carriers.items())
            ],
        }

    # -- reservation --------------------------------------------------------

    @tool
    def reserve_stock(self, purchase_order_id: str, order_version: int) -> dict:
        """Allocate available unexpired lots to one exact current SUBMITTED purchase-order version.

        Allocates earliest expiration_date then lot_number first and creates HELD reservations;
        a partial allocation is a successful outcome and the remainder is returned as shortage.

        Args:
            purchase_order_id: Exact purchase-order identifier from list_purchase_orders or import_purchase_order.
            order_version: Exact current order_version to reserve; superseded or cancelled versions are refused.

        Returns:
            purchase_order_id, order_version, reservations (reservation_id, line_number, lot_number, quantity, status), shortages (line_number, drug_ndc, quantity_short) and fully_reserved; reservation_id feeds draft creation and later release.
        """
        if not isinstance(purchase_order_id, str) or not purchase_order_id.strip():
            return _refusal(
                "invalid_purchase_order_id",
                "purchase_order_id must be a non-empty string.",
                "purchase_order_id",
            )
        if isinstance(order_version, bool) or not isinstance(order_version, int):
            return _refusal(
                "invalid_order_version", "order_version must be an integer.", "order_version"
            )
        po = self.config.purchase_orders.get(_po_key(purchase_order_id, order_version))
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {purchase_order_id} version {order_version} has not been imported.",
                "order_version",
            )
        current_version = self._po_current_version(purchase_order_id)
        if current_version != order_version:
            return _refusal(
                "purchase_order_version_not_current",
                f"Purchase order {purchase_order_id} version {order_version} is superseded; current version is {current_version}.",
                "order_version",
            )
        if po.status != "SUBMITTED":
            return _refusal(
                "purchase_order_cancelled",
                f"Purchase order {purchase_order_id} version {order_version} is CANCELLED and cannot be reserved.",
                "order_version",
            )
        account = self.config.pharmacy_accounts.get(po.distributor_account_id)
        if account is None or account.status != "ACTIVE":
            return _refusal(
                "account_inactive",
                f"Distributor account {po.distributor_account_id} is not active; stock cannot be reserved.",
                "distributor_account_id",
            )
        if not _po_total_reconciles(po):
            return _refusal(
                "order_total_mismatch",
                f"Purchase order {purchase_order_id} version {order_version} order_total does not equal the sum of its line extensions; the pharmacy must send a corrected version before stock is reserved.",
                "order_total",
            )
        for line in po.line_items:
            entry = self.config.drug_catalog.get(line.drug_ndc)
            if entry is None or not entry.active:
                return _refusal(
                    "unknown_drug_ndc",
                    f"Line {line.line_number} cites NDC {line.drug_ndc}, which is not an active catalog entry.",
                    "line_items",
                )
            if entry.quantity_unit != line.quantity_unit:
                return _refusal(
                    "quantity_unit_mismatch",
                    f"Line {line.line_number} cites unit {line.quantity_unit} but NDC {line.drug_ndc} is stocked in {entry.quantity_unit}; units are never converted.",
                    "line_items",
                )
        for shipment in self.config.shipments.values():
            if (
                shipment.purchase_order_id == po.purchase_order_id
                and shipment.order_version == po.order_version
                and shipment.status != "CANCELLED"
                and self._shipment_current_version(shipment.shipment_id)
                == shipment.shipment_version
            ):
                return _refusal(
                    "shipment_already_exported",
                    f"Purchase order {purchase_order_id} version {order_version} already has current exported shipment {shipment.shipment_id} version {shipment.shipment_version}.",
                    "order_version",
                )
        for draft in self.config.shipment_drafts.values():
            if (
                draft.purchase_order_id == po.purchase_order_id
                and draft.order_version == po.order_version
                and draft.state == "DRAFT"
            ):
                return _refusal(
                    "draft_already_open",
                    f"Purchase order {purchase_order_id} version {order_version} already has open draft {draft.draft_id}.",
                    "order_version",
                )
        for reservation in self.config.reservations.values():
            if (
                reservation.purchase_order_id == po.purchase_order_id
                and reservation.order_version == po.order_version
                and reservation.status == "HELD"
            ):
                return _refusal(
                    "reservations_already_held",
                    f"Purchase order {purchase_order_id} version {order_version} already holds reservation {reservation.reservation_id}; release it before reserving again.",
                    "order_version",
                )
        candidate = self._candidate()
        today = self._local_today()
        allocations: List[dict] = []
        shortages: List[dict] = []
        seq = candidate.reservation_seq
        for po_line in sorted(po.line_items, key=lambda line: line.line_number):
            remaining = po_line.quantity_ordered
            lots = [
                lot
                for lot in candidate.stock_lots.values()
                if lot.drug_ndc == po_line.drug_ndc
                and (lot.quantity_on_hand - lot.quantity_reserved) > 0
                and _parse_date(lot.expiration_date) is not None
                and today < _parse_date(lot.expiration_date)
            ]
            lots.sort(key=lambda lot: (lot.expiration_date, lot.lot_number))
            for lot in lots:
                if remaining <= 0:
                    break
                available = lot.quantity_on_hand - lot.quantity_reserved
                take = min(remaining, available)
                if take <= 0:
                    continue
                seq += 1
                reservation_id = f"RSV-{seq:06d}"
                while reservation_id in candidate.reservations:
                    seq += 1
                    reservation_id = f"RSV-{seq:06d}"
                lot.quantity_reserved += take
                candidate.reservations[reservation_id] = StockReservation(
                    reservation_id=reservation_id,
                    purchase_order_id=po.purchase_order_id,
                    order_version=po.order_version,
                    line_number=po_line.line_number,
                    lot_number=lot.lot_number,
                    quantity=take,
                    status="HELD",
                )
                remaining -= take
                allocations.append(
                    {
                        "reservation_id": reservation_id,
                        "line_number": po_line.line_number,
                        "lot_number": lot.lot_number,
                        "quantity": take,
                        "status": "HELD",
                    }
                )
            if remaining > 0:
                shortages.append(
                    {
                        "line_number": po_line.line_number,
                        "drug_ndc": po_line.drug_ndc,
                        "quantity_short": remaining,
                    }
                )
        candidate.reservation_seq = seq
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return {
            "purchase_order_id": po.purchase_order_id,
            "order_version": po.order_version,
            "reservations": allocations,
            "shortages": shortages,
            "fully_reserved": not shortages,
        }

    @tool
    def release_reservations(
        self, purchase_order_id: str, order_version: int, line_number: Optional[int] = None
    ) -> dict:
        """Release HELD stock reservations for one purchase-order version or line.

        CONSUMED quantities are never restored; they require a shipment correction instead.

        Args:
            purchase_order_id: Exact purchase-order identifier whose reservations are released.
            order_version: Exact purchase-order version whose HELD reservations are released.
            line_number: Optional purchase-order line number to restrict the release.

        Returns:
            released rows (reservation_id, line_number, lot_number, quantity), total_quantity_released and consumed_kept_quantity; a zero-release result is a success and a refusal when the PO version is unknown.
        """
        if not isinstance(purchase_order_id, str) or not purchase_order_id.strip():
            return _refusal(
                "invalid_purchase_order_id",
                "purchase_order_id must be a non-empty string.",
                "purchase_order_id",
            )
        if isinstance(order_version, bool) or not isinstance(order_version, int):
            return _refusal(
                "invalid_order_version", "order_version must be an integer.", "order_version"
            )
        if line_number is not None and (
            isinstance(line_number, bool) or not isinstance(line_number, int)
        ):
            return _refusal(
                "invalid_line_number", "line_number must be an integer.", "line_number"
            )
        po = self.config.purchase_orders.get(_po_key(purchase_order_id, order_version))
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {purchase_order_id} version {order_version} has not been imported.",
                "order_version",
            )
        candidate = self._candidate()
        released: List[dict] = []
        total_released = 0
        consumed_kept = 0
        for reservation_id in sorted(candidate.reservations):
            reservation = candidate.reservations[reservation_id]
            if (
                reservation.purchase_order_id != purchase_order_id
                or reservation.order_version != order_version
            ):
                continue
            if line_number is not None and reservation.line_number != line_number:
                continue
            if reservation.status == "CONSUMED":
                consumed_kept += reservation.quantity
                continue
            if reservation.status != "HELD":
                continue
            lot = candidate.stock_lots.get(reservation.lot_number)
            if lot is not None:
                lot.quantity_reserved = max(0, lot.quantity_reserved - reservation.quantity)
            reservation.status = "RELEASED"
            released.append(
                {
                    "reservation_id": reservation.reservation_id,
                    "line_number": reservation.line_number,
                    "lot_number": reservation.lot_number,
                    "quantity": reservation.quantity,
                }
            )
            total_released += reservation.quantity
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return {
            "purchase_order_id": purchase_order_id,
            "order_version": order_version,
            "released": released,
            "total_quantity_released": total_released,
            "consumed_kept_quantity": consumed_kept,
        }

    # -- drafts -------------------------------------------------------------

    @tool
    def create_shipment_draft(
        self,
        purchase_order_id: str,
        order_version: int,
        tracking_number: str,
        shipped_at: str,
        expected_delivery_date: str,
        carrier: Optional[str] = None,
    ) -> dict:
        """Build an unsent first shipment draft for a current reserved purchase-order version.

        Held reservations become shipped rows carrying their lot and expiration; any unreserved
        remainder becomes one zero-shipped backorder row per line. No stock moves until export.

        Args:
            purchase_order_id: Current purchase-order identifier from list_purchase_orders.
            order_version: Exact current order_version to fulfil.
            tracking_number: Non-empty carrier tracking identifier.
            shipped_at: ISO 8601 UTC carrier-handoff timestamp, not before the PO submitted_at and not after the console current_time.
            expected_delivery_date: Calendar date YYYY-MM-DD in America/Indiana/Indianapolis, not before the shipped_at local date.
            carrier: Active freight carrier name from list_reference_data; defaults to the account default_carrier.

        Returns:
            The full draft with draft_id, mode NEW, state DRAFT, shipment_id, purchase-order reference, carrier, tracking, dates and line_items; draft_id feeds update_shipment_draft and export_shipment_confirmation.
        """
        if not isinstance(purchase_order_id, str) or not purchase_order_id.strip():
            return _refusal(
                "invalid_purchase_order_id",
                "purchase_order_id must be a non-empty string.",
                "purchase_order_id",
            )
        if isinstance(order_version, bool) or not isinstance(order_version, int):
            return _refusal(
                "invalid_order_version", "order_version must be an integer.", "order_version"
            )
        if not isinstance(tracking_number, str) or not tracking_number.strip():
            return _refusal(
                "invalid_tracking_number",
                "tracking_number must be a non-empty string.",
                "tracking_number",
            )
        if carrier is not None and (not isinstance(carrier, str) or not carrier.strip()):
            return _refusal(
                "invalid_carrier", "carrier must be a non-empty string when supplied.", "carrier"
            )
        shipped_instant = _parse_instant(shipped_at)
        if shipped_instant is None:
            return _refusal(
                "invalid_shipped_at",
                "shipped_at must be an ISO 8601 UTC timestamp such as 2026-08-04T09:15:00Z.",
                "shipped_at",
            )
        delivery_date = _parse_date(expected_delivery_date)
        if delivery_date is None:
            return _refusal(
                "invalid_expected_delivery_date",
                "expected_delivery_date must be a calendar date in YYYY-MM-DD form.",
                "expected_delivery_date",
            )
        po = self.config.purchase_orders.get(_po_key(purchase_order_id, order_version))
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {purchase_order_id} version {order_version} has not been imported.",
                "order_version",
            )
        current_version = self._po_current_version(purchase_order_id)
        if current_version != order_version:
            return _refusal(
                "purchase_order_version_not_current",
                f"Purchase order {purchase_order_id} version {order_version} is superseded; current version is {current_version}.",
                "order_version",
            )
        if po.status != "SUBMITTED":
            return _refusal(
                "purchase_order_cancelled",
                f"Purchase order {purchase_order_id} version {order_version} is CANCELLED and cannot be shipped.",
                "order_version",
            )
        account = self.config.pharmacy_accounts.get(po.distributor_account_id)
        if account is None or account.status != "ACTIVE":
            return _refusal(
                "account_inactive",
                f"Distributor account {po.distributor_account_id} is not active; a draft cannot be created.",
                "distributor_account_id",
            )
        if not _po_total_reconciles(po):
            return _refusal(
                "order_total_mismatch",
                f"Purchase order {purchase_order_id} version {order_version} order_total does not equal the sum of its line extensions; the pharmacy must send a corrected version.",
                "order_total",
            )
        selected_carrier = account.default_carrier if carrier is None else carrier
        carrier_row = self.config.carriers.get(selected_carrier)
        if carrier_row is None or not carrier_row.active:
            return _refusal(
                "carrier_not_available",
                f"Carrier {selected_carrier!r} is not an active freight carrier; choose one from list_reference_data.",
                "carrier",
            )
        if shipped_instant > self._now():
            return _refusal(
                "shipped_at_in_future",
                f"shipped_at must not be later than the console current_time {self.config.current_time}.",
                "shipped_at",
            )
        submitted_instant = _parse_instant(po.submitted_at)
        if submitted_instant is None or shipped_instant < submitted_instant:
            return _refusal(
                "shipped_at_precedes_order",
                f"shipped_at must not precede the purchase order submitted_at {po.submitted_at}.",
                "shipped_at",
            )
        if delivery_date < shipped_instant.astimezone(LOCAL_TZ).date():
            return _refusal(
                "expected_delivery_before_shipment",
                f"expected_delivery_date {delivery_date.isoformat()} precedes the shipped_at local date {shipped_instant.astimezone(LOCAL_TZ).date().isoformat()}.",
                "expected_delivery_date",
            )
        for shipment in self.config.shipments.values():
            if (
                shipment.purchase_order_id == po.purchase_order_id
                and shipment.order_version == po.order_version
                and shipment.status != "CANCELLED"
                and self._shipment_current_version(shipment.shipment_id)
                == shipment.shipment_version
            ):
                return _refusal(
                    "shipment_already_exported",
                    f"Purchase order {purchase_order_id} version {order_version} already has current exported shipment {shipment.shipment_id} version {shipment.shipment_version}.",
                    "order_version",
                )
        for draft in self.config.shipment_drafts.values():
            if (
                draft.purchase_order_id == po.purchase_order_id
                and draft.order_version == po.order_version
                and draft.state == "DRAFT"
            ):
                return _refusal(
                    "draft_already_open",
                    f"Purchase order {purchase_order_id} version {order_version} already has open draft {draft.draft_id}.",
                    "order_version",
                )
        held = [
            reservation
            for reservation in self.config.reservations.values()
            if reservation.purchase_order_id == po.purchase_order_id
            and reservation.order_version == po.order_version
            and reservation.status == "HELD"
        ]
        lines = self._draft_lines_from_reservations(po, held, self.config.stock_lots)
        refusal = self._check_lines(po, lines, shipped_instant, self.config.stock_lots)
        if refusal:
            return refusal
        candidate = self._candidate()
        draft_id, draft_seq = self._next_draft_id(candidate)
        shipment_id, shipment_seq = self._next_shipment_id(candidate)
        candidate.draft_seq = draft_seq
        candidate.shipment_seq = shipment_seq
        draft = ShipmentDraft(
            draft_id=draft_id,
            mode="NEW",
            state="DRAFT",
            shipment_id=shipment_id,
            purchase_order_id=po.purchase_order_id,
            order_version=po.order_version,
            supersedes_shipment_version=None,
            carrier=selected_carrier,
            tracking_number=tracking_number,
            shipped_at=shipped_at,
            expected_delivery_date=expected_delivery_date,
            line_items=lines,
        )
        candidate.shipment_drafts[draft_id] = draft
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _draft_wire(draft)

    @tool
    def create_shipment_correction_draft(self, shipment_id: str, shipment_version: int) -> dict:
        """Start an unsent correction draft from a current exported shipment.

        Preserves shipment_id and the original shipped_at so the correction repairs evidence
        rather than recording a second carrier handoff. No stock moves until export.

        Args:
            shipment_id: Shipment identifier from list_shipments or an export result.
            shipment_version: Exact current shipment version to correct; superseded, CANCELLED or zero-shipped versions are refused.

        Returns:
            The correction draft with draft_id, mode CORRECTION, state DRAFT, the preserved shipment_id, shipped_at and line_items, and supersedes_shipment_version naming the prior version.
        """
        if not isinstance(shipment_id, str) or not shipment_id.strip():
            return _refusal(
                "invalid_shipment_id", "shipment_id must be a non-empty string.", "shipment_id"
            )
        if isinstance(shipment_version, bool) or not isinstance(shipment_version, int):
            return _refusal(
                "invalid_shipment_version", "shipment_version must be an integer.", "shipment_version"
            )
        shipment = self.config.shipments.get(_shipment_key(shipment_id, shipment_version))
        if shipment is None:
            return _refusal(
                "shipment_version_not_found",
                f"Shipment {shipment_id} version {shipment_version} has not been exported.",
                "shipment_version",
            )
        current_version = self._shipment_current_version(shipment_id)
        if current_version != shipment_version:
            return _refusal(
                "shipment_version_not_current",
                f"Shipment {shipment_id} version {shipment_version} is superseded; current version is {current_version}.",
                "shipment_version",
            )
        if shipment.status == "CANCELLED":
            return _refusal(
                "shipment_cancelled",
                f"Shipment {shipment_id} version {shipment_version} is CANCELLED, which is terminal.",
                "shipment_version",
            )
        if shipment.total_quantity_shipped <= 0:
            return _refusal(
                "zero_shipped_shipment",
                f"Shipment {shipment_id} version {shipment_version} recorded no shipped units; use create_shipment_cancellation_draft instead.",
                "shipment_version",
            )
        po = self.config.purchase_orders.get(
            _po_key(shipment.purchase_order_id, shipment.order_version)
        )
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {shipment.purchase_order_id} version {shipment.order_version} is no longer available.",
                "shipment_id",
            )
        for draft in self.config.shipment_drafts.values():
            if draft.shipment_id == shipment_id and draft.state == "DRAFT":
                return _refusal(
                    "draft_already_open",
                    f"Shipment {shipment_id} already has open draft {draft.draft_id}; export or discard it first.",
                    "shipment_id",
                )
        candidate = self._candidate()
        draft_id, draft_seq = self._next_draft_id(candidate)
        candidate.draft_seq = draft_seq
        draft = ShipmentDraft(
            draft_id=draft_id,
            mode="CORRECTION",
            state="DRAFT",
            shipment_id=shipment.shipment_id,
            purchase_order_id=shipment.purchase_order_id,
            order_version=shipment.order_version,
            supersedes_shipment_version=shipment.shipment_version,
            carrier=shipment.carrier,
            tracking_number=shipment.tracking_number,
            shipped_at=shipment.shipped_at,
            expected_delivery_date=shipment.expected_delivery_date,
            line_items=[
                ShipmentDraftLine(
                    line_number=line.line_number,
                    drug_ndc=line.drug_ndc,
                    quantity_shipped=line.quantity_shipped,
                    quantity_backordered=line.quantity_backordered,
                    quantity_unit=line.quantity_unit,
                    lot_number=line.lot_number,
                    expiration_date=line.expiration_date,
                )
                for line in shipment.line_items
            ],
        )
        candidate.shipment_drafts[draft_id] = draft
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _draft_wire(draft)

    @tool
    def create_shipment_cancellation_draft(self, shipment_id: str) -> dict:
        """Start an unsent CANCELLED withdrawal version for a current zero-shipped BACKORDERED shipment.

        The withdrawn shipment never entered carrier custody, so the version carries null carrier,
        tracking and dates and changes no stock.

        Args:
            shipment_id: Shipment identifier whose current version is a zero-shipped BACKORDERED confirmation.

        Returns:
            The cancellation draft with draft_id, mode CANCELLATION, state DRAFT, null carrier, tracking, shipped_at and expected_delivery_date, and all-zero line quantities with null lots.
        """
        if not isinstance(shipment_id, str) or not shipment_id.strip():
            return _refusal(
                "invalid_shipment_id", "shipment_id must be a non-empty string.", "shipment_id"
            )
        current_version = self._shipment_current_version(shipment_id)
        if current_version is None:
            return _refusal(
                "shipment_not_found",
                f"No shipment {shipment_id} has been exported.",
                "shipment_id",
            )
        shipment = self.config.shipments.get(_shipment_key(shipment_id, current_version))
        if shipment is None:
            return _refusal(
                "shipment_not_found",
                f"No shipment {shipment_id} version {current_version} exists.",
                "shipment_id",
            )
        if shipment.status == "CANCELLED":
            return _refusal(
                "shipment_cancelled",
                f"Shipment {shipment_id} version {current_version} is already CANCELLED, which is terminal.",
                "shipment_id",
            )
        if shipment.status != "BACKORDERED" or shipment.total_quantity_shipped != 0:
            return _refusal(
                "shipment_in_custody",
                f"Shipment {shipment_id} version {current_version} has status {shipment.status} with {shipment.total_quantity_shipped} units shipped; carrier custody cannot be withdrawn.",
                "shipment_id",
            )
        po = self.config.purchase_orders.get(
            _po_key(shipment.purchase_order_id, shipment.order_version)
        )
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {shipment.purchase_order_id} version {shipment.order_version} is no longer available.",
                "shipment_id",
            )
        for draft in self.config.shipment_drafts.values():
            if draft.shipment_id == shipment_id and draft.state == "DRAFT":
                return _refusal(
                    "draft_already_open",
                    f"Shipment {shipment_id} already has open draft {draft.draft_id}; export or discard it first.",
                    "shipment_id",
                )
        po_lines = {line.line_number: line for line in po.line_items}
        line_numbers = sorted({line.line_number for line in shipment.line_items})
        lines: List[ShipmentDraftLine] = []
        for line_number in line_numbers:
            po_line = po_lines.get(line_number)
            if po_line is None:
                return _refusal(
                    "unknown_po_line",
                    f"Shipment {shipment_id} cites purchase order line {line_number}, which is not on version {po.order_version}.",
                    "shipment_id",
                )
            lines.append(
                ShipmentDraftLine(
                    line_number=line_number,
                    drug_ndc=po_line.drug_ndc,
                    quantity_shipped=0,
                    quantity_backordered=0,
                    quantity_unit=po_line.quantity_unit,
                    lot_number=None,
                    expiration_date=None,
                )
            )
        candidate = self._candidate()
        draft_id, draft_seq = self._next_draft_id(candidate)
        candidate.draft_seq = draft_seq
        draft = ShipmentDraft(
            draft_id=draft_id,
            mode="CANCELLATION",
            state="DRAFT",
            shipment_id=shipment.shipment_id,
            purchase_order_id=shipment.purchase_order_id,
            order_version=shipment.order_version,
            supersedes_shipment_version=shipment.shipment_version,
            carrier=None,
            tracking_number=None,
            shipped_at=None,
            expected_delivery_date=None,
            line_items=lines,
        )
        candidate.shipment_drafts[draft_id] = draft
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _draft_wire(draft)

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        shipped_at: Optional[str] = None,
        expected_delivery_date: Optional[str] = None,
        line_items: Optional[List[dict]] = None,
    ) -> dict:
        """Adjust an unsent draft before export.

        CANCELLATION drafts are not editable and CORRECTION drafts cannot change shipped_at.
        For a NEW draft the supplied line_items atomically replace this purchase-order version's
        HELD reservations; for a CORRECTION draft only positive stock deltas must be available.

        Args:
            draft_id: Draft identifier from a create tool or list_shipment_drafts.
            carrier: Optional active freight carrier name.
            tracking_number: Optional replacement carrier tracking identifier.
            shipped_at: Optional replacement ISO 8601 UTC handoff time for a NEW draft only.
            expected_delivery_date: Optional replacement calendar date YYYY-MM-DD in America/Indiana/Indianapolis.
            line_items: Optional replacement line array; each item has line_number (integer), quantity_shipped (non-negative integer), quantity_backordered (non-negative integer) and lot_number (string, or null when quantity_shipped is zero). drug_ndc, quantity_unit and expiration_date are derived.

        Returns:
            The full updated draft, unchanged on any failure, with draft_id, mode, state, shipment reference and line_items for the next export call.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _refusal("invalid_draft_id", "draft_id must be a non-empty string.", "draft_id")
        if (
            carrier is None
            and tracking_number is None
            and shipped_at is None
            and expected_delivery_date is None
            and line_items is None
        ):
            return _refusal(
                "no_updates",
                "Supply at least one of carrier, tracking_number, shipped_at, expected_delivery_date or line_items.",
                "draft_id",
            )
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            return _refusal("draft_not_found", f"No shipment draft {draft_id} exists.", "draft_id")
        if draft.state != "DRAFT":
            return _refusal(
                "draft_not_editable",
                f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be edited.",
                "draft_id",
            )
        if draft.mode == "CANCELLATION":
            return _refusal(
                "draft_not_editable",
                f"Cancellation draft {draft_id} carries no editable evidence; discard it and create a new one.",
                "draft_id",
            )
        po = self.config.purchase_orders.get(_po_key(draft.purchase_order_id, draft.order_version))
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {draft.purchase_order_id} version {draft.order_version} is no longer available.",
                "draft_id",
            )
        candidate = self._candidate()
        revised = candidate.shipment_drafts[draft_id]
        if carrier is not None:
            if not isinstance(carrier, str) or not carrier.strip():
                return _refusal(
                    "invalid_carrier", "carrier must be a non-empty string.", "carrier"
                )
            carrier_row = self.config.carriers.get(carrier)
            if carrier_row is None or not carrier_row.active:
                return _refusal(
                    "carrier_not_available",
                    f"Carrier {carrier!r} is not an active freight carrier; choose one from list_reference_data.",
                    "carrier",
                )
            revised.carrier = carrier
        if tracking_number is not None:
            if not isinstance(tracking_number, str) or not tracking_number.strip():
                return _refusal(
                    "invalid_tracking_number",
                    "tracking_number must be a non-empty string.",
                    "tracking_number",
                )
            revised.tracking_number = tracking_number
        if shipped_at is not None:
            instant = _parse_instant(shipped_at)
            if instant is None:
                return _refusal(
                    "invalid_shipped_at",
                    "shipped_at must be an ISO 8601 UTC timestamp such as 2026-08-04T09:15:00Z.",
                    "shipped_at",
                )
            if revised.mode == "CORRECTION":
                if instant != _parse_instant(revised.shipped_at):
                    return _refusal(
                        "shipped_at_immutable",
                        f"A correction preserves the original shipped_at {revised.shipped_at} carrier handoff timestamp; it cannot be changed.",
                        "shipped_at",
                    )
            else:
                if instant > self._now():
                    return _refusal(
                        "shipped_at_in_future",
                        f"shipped_at must not be later than the console current_time {self.config.current_time}.",
                        "shipped_at",
                    )
                submitted_instant = _parse_instant(po.submitted_at)
                if submitted_instant is None or instant < submitted_instant:
                    return _refusal(
                        "shipped_at_precedes_order",
                        f"shipped_at must not precede the purchase order submitted_at {po.submitted_at}.",
                        "shipped_at",
                    )
                revised.shipped_at = shipped_at
        if expected_delivery_date is not None:
            if _parse_date(expected_delivery_date) is None:
                return _refusal(
                    "invalid_expected_delivery_date",
                    "expected_delivery_date must be a calendar date in YYYY-MM-DD form.",
                    "expected_delivery_date",
                )
            revised.expected_delivery_date = expected_delivery_date
        if line_items is not None:
            if not isinstance(line_items, list) or not line_items:
                return _refusal(
                    "invalid_line_items",
                    "line_items must be a non-empty array of line objects.",
                    "line_items",
                )
            po_lines = {line.line_number: line for line in po.line_items}
            rows: List[Tuple[int, int, int, Optional[str]]] = []
            seen_lot: List[Tuple[int, str]] = []
            seen_backorder: List[int] = []
            for index, item in enumerate(line_items):
                if not isinstance(item, dict):
                    return _refusal(
                        "invalid_line_item",
                        f"line_items[{index}] must be an object with line_number, quantity_shipped, quantity_backordered and lot_number.",
                        "line_items",
                    )
                row_line = item.get("line_number")
                if isinstance(row_line, bool) or not isinstance(row_line, int):
                    return _refusal(
                        "invalid_line_number",
                        f"line_items[{index}].line_number must be an integer.",
                        "line_items",
                    )
                if row_line not in po_lines:
                    return _refusal(
                        "unknown_po_line",
                        f"line_items[{index}].line_number {row_line} is not a line of purchase order {po.purchase_order_id} version {po.order_version}.",
                        "line_items",
                    )
                quantity_shipped = item.get("quantity_shipped")
                if (
                    isinstance(quantity_shipped, bool)
                    or not isinstance(quantity_shipped, int)
                    or quantity_shipped < 0
                ):
                    return _refusal(
                        "invalid_quantity_shipped",
                        f"line_items[{index}].quantity_shipped must be a non-negative integer.",
                        "line_items",
                    )
                quantity_backordered = item.get("quantity_backordered")
                if (
                    isinstance(quantity_backordered, bool)
                    or not isinstance(quantity_backordered, int)
                    or quantity_backordered < 0
                ):
                    return _refusal(
                        "invalid_quantity_backordered",
                        f"line_items[{index}].quantity_backordered must be a non-negative integer.",
                        "line_items",
                    )
                lot_number = item.get("lot_number")
                if lot_number is not None and (
                    not isinstance(lot_number, str) or not lot_number.strip()
                ):
                    return _refusal(
                        "invalid_lot_number",
                        f"line_items[{index}].lot_number must be a non-empty string or null.",
                        "line_items",
                    )
                if quantity_shipped == 0 and quantity_backordered == 0:
                    return _refusal(
                        "empty_line_row",
                        f"line_items[{index}] ships and backorders zero units; drop the row.",
                        "line_items",
                    )
                if quantity_shipped > 0:
                    if not lot_number:
                        return _refusal(
                            "lot_required",
                            f"line_items[{index}] ships {quantity_shipped} units without lot_number.",
                            "line_items",
                        )
                    if (row_line, lot_number) in seen_lot:
                        return _refusal(
                            "duplicate_lot_row",
                            f"Line {row_line} lists lot {lot_number} twice; combine the quantities into one row.",
                            "line_items",
                        )
                    seen_lot.append((row_line, lot_number))
                else:
                    if lot_number is not None:
                        return _refusal(
                            "lot_on_zero_shipped",
                            f"line_items[{index}] ships zero units and must carry a null lot_number.",
                            "line_items",
                        )
                    if row_line in seen_backorder:
                        return _refusal(
                            "duplicate_backorder_row",
                            f"Line {row_line} has more than one zero-shipped row; at most one backorder row per purchase-order line is allowed.",
                            "line_items",
                        )
                    seen_backorder.append(row_line)
                rows.append((row_line, quantity_shipped, quantity_backordered, lot_number))
            rebuilt_lines: List[ShipmentDraftLine] = []
            for line_number in sorted(po_lines):
                po_line = po_lines[line_number]
                lot_rows = sorted(
                    (row for row in rows if row[0] == line_number and row[1] > 0),
                    key=lambda row: row[3] or "",
                )
                shipped_total = 0
                for row_line, quantity_shipped, _row_back, lot_number in lot_rows:
                    lot = self.config.stock_lots.get(lot_number or "")
                    if lot is None:
                        return _refusal(
                            "unknown_lot",
                            f"Line {row_line} cites lot {lot_number}, which is not in local stock.",
                            "line_items",
                        )
                    if lot.drug_ndc != po_line.drug_ndc:
                        return _refusal(
                            "lot_drug_mismatch",
                            f"Line {row_line} cites lot {lot_number} holding NDC {lot.drug_ndc}, not {po_line.drug_ndc}.",
                            "line_items",
                        )
                    rebuilt_lines.append(
                        ShipmentDraftLine(
                            line_number=row_line,
                            drug_ndc=po_line.drug_ndc,
                            quantity_shipped=quantity_shipped,
                            quantity_backordered=0,
                            quantity_unit=po_line.quantity_unit,
                            lot_number=lot.lot_number,
                            expiration_date=lot.expiration_date,
                        )
                    )
                    shipped_total += quantity_shipped
                backordered_total = sum(row[2] for row in rows if row[0] == line_number)
                if shipped_total + backordered_total != po_line.quantity_ordered:
                    return _refusal(
                        "line_quantity_mismatch",
                        f"Purchase order line {line_number} ordered {po_line.quantity_ordered} units but the update accounts for {shipped_total} shipped plus {backordered_total} backordered.",
                        "line_items",
                    )
                if backordered_total > 0:
                    rebuilt_lines.append(
                        ShipmentDraftLine(
                            line_number=line_number,
                            drug_ndc=po_line.drug_ndc,
                            quantity_shipped=0,
                            quantity_backordered=backordered_total,
                            quantity_unit=po_line.quantity_unit,
                            lot_number=None,
                            expiration_date=None,
                        )
                    )
            revised.line_items = rebuilt_lines
        refusal = self._common_draft_refusal(revised, po, candidate.stock_lots)
        if refusal:
            return refusal
        if revised.mode == "NEW" and line_items is not None:
            held = [
                reservation
                for reservation in candidate.reservations.values()
                if reservation.purchase_order_id == po.purchase_order_id
                and reservation.order_version == po.order_version
                and reservation.status == "HELD"
            ]
            for reservation in held:
                lot = candidate.stock_lots.get(reservation.lot_number)
                if lot is not None:
                    lot.quantity_reserved = max(0, lot.quantity_reserved - reservation.quantity)
                reservation.status = "RELEASED"
            seq = candidate.reservation_seq
            for line in sorted(
                revised.line_items, key=lambda row: (row.line_number, row.lot_number or "")
            ):
                if line.quantity_shipped <= 0:
                    continue
                lot = candidate.stock_lots.get(line.lot_number or "")
                if lot is None:
                    return _refusal(
                        "unknown_lot",
                        f"Line {line.line_number} cites lot {line.lot_number}, which is not in local stock.",
                        "line_items",
                    )
                available = lot.quantity_on_hand - lot.quantity_reserved
                if line.quantity_shipped > available:
                    return _refusal(
                        "insufficient_stock",
                        f"Lot {lot.lot_number} has {available} units available but line {line.line_number} ships {line.quantity_shipped}; another order may already hold the stock.",
                        "line_items",
                    )
                lot.quantity_reserved += line.quantity_shipped
                seq += 1
                reservation_id = f"RSV-{seq:06d}"
                while reservation_id in candidate.reservations:
                    seq += 1
                    reservation_id = f"RSV-{seq:06d}"
                candidate.reservations[reservation_id] = StockReservation(
                    reservation_id=reservation_id,
                    purchase_order_id=po.purchase_order_id,
                    order_version=po.order_version,
                    line_number=line.line_number,
                    lot_number=lot.lot_number,
                    quantity=line.quantity_shipped,
                    status="HELD",
                )
            candidate.reservation_seq = seq
        elif revised.mode == "CORRECTION" and line_items is not None:
            prior = candidate.shipments.get(
                _shipment_key(revised.shipment_id, revised.supersedes_shipment_version or 0)
            )
            if prior is None:
                return _refusal(
                    "shipment_version_not_found",
                    f"Shipment {revised.shipment_id} version {revised.supersedes_shipment_version} has not been exported.",
                    "draft_id",
                )
            refusal = self._correction_capacity_refusal(
                candidate.stock_lots, prior, revised.line_items
            )
            if refusal:
                return refusal
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _draft_wire(revised)

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Abandon an unsent draft without emitting any wire object.

        A NEW draft releases its HELD reservations; correction and cancellation drafts leave
        stock unchanged. Exported evidence is never touched.

        Args:
            draft_id: Draft identifier from a create tool or list_shipment_drafts.

        Returns:
            draft_id, state DISCARDED and total_quantity_released for the reservations that returned to availability.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _refusal("invalid_draft_id", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            return _refusal("draft_not_found", f"No shipment draft {draft_id} exists.", "draft_id")
        if draft.state != "DRAFT":
            return _refusal(
                "draft_not_discardable",
                f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be discarded.",
                "draft_id",
            )
        candidate = self._candidate()
        revised = candidate.shipment_drafts[draft_id]
        total_released = 0
        if revised.mode == "NEW":
            for reservation in candidate.reservations.values():
                if (
                    reservation.purchase_order_id == revised.purchase_order_id
                    and reservation.order_version == revised.order_version
                    and reservation.status == "HELD"
                ):
                    lot = candidate.stock_lots.get(reservation.lot_number)
                    if lot is not None:
                        lot.quantity_reserved = max(
                            0, lot.quantity_reserved - reservation.quantity
                        )
                    reservation.status = "RELEASED"
                    total_released += reservation.quantity
        revised.state = "DISCARDED"
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return {
            "draft_id": draft_id,
            "state": "DISCARDED",
            "total_quantity_released": total_released,
        }

    # -- outbound handoff ---------------------------------------------------

    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Export a draft as the immutable shipment confirmation wire for the pharmacy.

        Validates the draft by mode, assigns the next shipment_version, consumes shipped
        reservations and decrements on-hand stock. NEW emits version 1; CORRECTION preserves
        shipment_id and the original shipped_at and adjusts stock by the delta; CANCELLATION
        withdraws a zero-shipped BACKORDERED confirmation and changes no stock.

        Args:
            draft_id: DRAFT draft identifier from a create tool or list_shipment_drafts.

        Returns:
            The shipment confirmation wire (purchase_order_id, order_version, shipment_id, shipment_version, supersedes_shipment_version, pharmacy_id, distributor_account_id, carrier, tracking_number, shipped_at, expected_delivery_date, status, line_items, total_quantity_shipped); refusals write nothing.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _refusal("invalid_draft_id", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            return _refusal("draft_not_found", f"No shipment draft {draft_id} exists.", "draft_id")
        if draft.state != "DRAFT":
            return _refusal(
                "draft_not_exportable",
                f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be exported.",
                "draft_id",
            )
        po = self.config.purchase_orders.get(_po_key(draft.purchase_order_id, draft.order_version))
        if po is None:
            return _refusal(
                "purchase_order_version_not_found",
                f"Purchase order {draft.purchase_order_id} version {draft.order_version} is no longer available.",
                "draft_id",
            )
        candidate = self._candidate()
        revised = candidate.shipment_drafts[draft_id]
        if revised.mode == "NEW":
            current_version = self._po_current_version(po.purchase_order_id)
            if current_version != po.order_version:
                return _refusal(
                    "purchase_order_version_not_current",
                    f"Purchase order {po.purchase_order_id} version {po.order_version} is superseded by version {current_version}.",
                    "draft_id",
                )
            if po.status != "SUBMITTED":
                return _refusal(
                    "purchase_order_cancelled",
                    f"Purchase order {po.purchase_order_id} version {po.order_version} is CANCELLED.",
                    "draft_id",
                )
            account = candidate.pharmacy_accounts.get(po.distributor_account_id)
            if account is None or account.status != "ACTIVE":
                return _refusal(
                    "account_inactive",
                    f"Distributor account {po.distributor_account_id} is not active.",
                    "draft_id",
                )
            if not _po_total_reconciles(po):
                return _refusal(
                    "order_total_mismatch",
                    f"Purchase order {po.purchase_order_id} version {po.order_version} order_total does not equal the sum of its line extensions.",
                    "order_total",
                )
            refusal = self._common_draft_refusal(revised, po, candidate.stock_lots)
            if refusal:
                return refusal
            instant = _parse_instant(revised.shipped_at)
            submitted_instant = _parse_instant(po.submitted_at)
            if (
                instant is None
                or submitted_instant is None
                or instant < submitted_instant
                or instant > self._now()
            ):
                return _refusal(
                    "shipped_at_out_of_range",
                    f"shipped_at must fall between the purchase order submitted_at {po.submitted_at} and the console current_time {self.config.current_time}.",
                    "shipped_at",
                )
            if _shipment_key(revised.shipment_id, 1) in candidate.shipments:
                return _refusal(
                    "duplicate_shipment_version",
                    f"Shipment {revised.shipment_id} version 1 already exists.",
                    "draft_id",
                )
            required: Dict[Tuple[int, str], int] = {}
            for line in revised.line_items:
                if line.quantity_shipped > 0 and line.lot_number:
                    key = (line.line_number, line.lot_number)
                    required[key] = required.get(key, 0) + line.quantity_shipped
            held = [
                reservation
                for reservation in candidate.reservations.values()
                if reservation.purchase_order_id == po.purchase_order_id
                and reservation.order_version == po.order_version
                and reservation.status == "HELD"
            ]
            held_by_key: Dict[Tuple[int, str], int] = {}
            for reservation in held:
                key = (reservation.line_number, reservation.lot_number)
                held_by_key[key] = held_by_key.get(key, 0) + reservation.quantity
            for key, needed in sorted(required.items()):
                if held_by_key.get(key, 0) < needed:
                    return _refusal(
                        "reservation_missing",
                        f"Line {key[0]} lot {key[1]} needs {needed} reserved units but only {held_by_key.get(key, 0)} are HELD; update or discard the draft.",
                        "draft_id",
                    )
            held_by_lot_before: Dict[str, int] = {}
            for reservation in held:
                held_by_lot_before[reservation.lot_number] = (
                    held_by_lot_before.get(reservation.lot_number, 0) + reservation.quantity
                )
            for key in sorted(required):
                remaining = required[key]
                for reservation in sorted(held, key=lambda row: row.reservation_id):
                    if remaining <= 0:
                        break
                    if reservation.status != "HELD":
                        continue
                    if (reservation.line_number, reservation.lot_number) != key:
                        continue
                    take = min(remaining, reservation.quantity)
                    reservation.quantity = take
                    reservation.status = "CONSUMED"
                    remaining -= take
            for reservation in held:
                if reservation.status == "HELD":
                    reservation.status = "RELEASED"
            for lot_number in sorted(held_by_lot_before):
                lot = candidate.stock_lots.get(lot_number)
                if lot is not None:
                    lot.quantity_reserved = max(
                        0, lot.quantity_reserved - held_by_lot_before[lot_number]
                    )
            shipped_by_lot = _shipped_by_lot(revised.line_items)
            for lot_number in sorted(shipped_by_lot):
                lot = candidate.stock_lots.get(lot_number)
                if lot is None:
                    return _refusal(
                        "unknown_lot",
                        f"Lot {lot_number} is not in local stock.",
                        "line_items",
                    )
                lot.quantity_on_hand = max(0, lot.quantity_on_hand - shipped_by_lot[lot_number])
            shipment_version = 1
            supersedes_version: Optional[int] = None
        elif revised.mode == "CORRECTION":
            prior = candidate.shipments.get(
                _shipment_key(revised.shipment_id, revised.supersedes_shipment_version or 0)
            )
            if prior is None:
                return _refusal(
                    "shipment_version_not_found",
                    f"Shipment {revised.shipment_id} version {revised.supersedes_shipment_version} has not been exported.",
                    "draft_id",
                )
            if self._shipment_current_version(revised.shipment_id) != prior.shipment_version:
                return _refusal(
                    "stale_supersession",
                    f"Shipment {revised.shipment_id} version {prior.shipment_version} is no longer current; recreate the correction draft from the current version.",
                    "draft_id",
                )
            if prior.status == "CANCELLED":
                return _refusal(
                    "shipment_cancelled",
                    f"Shipment {revised.shipment_id} version {prior.shipment_version} is CANCELLED, which is terminal.",
                    "draft_id",
                )
            if prior.total_quantity_shipped <= 0:
                return _refusal(
                    "zero_shipped_shipment",
                    f"Shipment {revised.shipment_id} version {prior.shipment_version} shipped no units; use a cancellation draft instead.",
                    "draft_id",
                )
            if revised.shipped_at != prior.shipped_at:
                return _refusal(
                    "shipped_at_immutable",
                    f"A correction must preserve the original shipped_at {prior.shipped_at}.",
                    "shipped_at",
                )
            if revised.purchase_order_id != prior.purchase_order_id or revised.order_version != prior.order_version:
                return _refusal(
                    "purchase_order_reference_changed",
                    f"A correction must cite purchase order {prior.purchase_order_id} version {prior.order_version}.",
                    "draft_id",
                )
            refusal = self._common_draft_refusal(revised, po, candidate.stock_lots)
            if refusal:
                return refusal
            refusal = self._correction_capacity_refusal(
                candidate.stock_lots, prior, revised.line_items
            )
            if refusal:
                return refusal
            shipment_version = prior.shipment_version + 1
            supersedes_version = prior.shipment_version
            if _shipment_key(revised.shipment_id, shipment_version) in candidate.shipments:
                return _refusal(
                    "duplicate_shipment_version",
                    f"Shipment {revised.shipment_id} version {shipment_version} already exists.",
                    "draft_id",
                )
            prior_by_lot = _shipped_by_lot(prior.line_items)
            new_by_lot = _shipped_by_lot(revised.line_items)
            merged_lots = dict(prior_by_lot)
            merged_lots.update(new_by_lot)
            for lot_number in sorted(merged_lots):
                delta = new_by_lot.get(lot_number, 0) - prior_by_lot.get(lot_number, 0)
                if delta == 0:
                    continue
                lot = candidate.stock_lots.get(lot_number)
                if lot is None:
                    return _refusal(
                        "unknown_lot",
                        f"Lot {lot_number} is not in local stock.",
                        "line_items",
                    )
                lot.quantity_on_hand = max(0, lot.quantity_on_hand - delta)
        else:
            prior = candidate.shipments.get(
                _shipment_key(revised.shipment_id, revised.supersedes_shipment_version or 0)
            )
            if prior is None:
                return _refusal(
                    "shipment_version_not_found",
                    f"Shipment {revised.shipment_id} version {revised.supersedes_shipment_version} has not been exported.",
                    "draft_id",
                )
            if self._shipment_current_version(revised.shipment_id) != prior.shipment_version:
                return _refusal(
                    "stale_supersession",
                    f"Shipment {revised.shipment_id} version {prior.shipment_version} is no longer current; recreate the cancellation draft from the current version.",
                    "draft_id",
                )
            if prior.status != "BACKORDERED" or prior.total_quantity_shipped != 0:
                return _refusal(
                    "shipment_in_custody",
                    f"Shipment {revised.shipment_id} version {prior.shipment_version} has status {prior.status} with {prior.total_quantity_shipped} units shipped; carrier custody cannot be withdrawn.",
                    "draft_id",
                )
            if any(
                line.quantity_shipped > 0 or line.quantity_backordered > 0
                for line in revised.line_items
            ):
                return _refusal(
                    "cancellation_carries_stock",
                    "A cancellation version must carry zero shipped and zero backordered units on every line.",
                    "line_items",
                )
            if revised.purchase_order_id != prior.purchase_order_id or revised.order_version != prior.order_version:
                return _refusal(
                    "purchase_order_reference_changed",
                    f"A cancellation must cite purchase order {prior.purchase_order_id} version {prior.order_version}.",
                    "draft_id",
                )
            shipment_version = prior.shipment_version + 1
            supersedes_version = prior.shipment_version
            if _shipment_key(revised.shipment_id, shipment_version) in candidate.shipments:
                return _refusal(
                    "duplicate_shipment_version",
                    f"Shipment {revised.shipment_id} version {shipment_version} already exists.",
                    "draft_id",
                )
        line_items = [_to_shipment_line(line) for line in revised.line_items]
        total_shipped = sum(line.quantity_shipped for line in line_items)
        if revised.mode == "CANCELLATION":
            status = "CANCELLED"
        elif any(line.quantity_backordered > 0 for line in line_items):
            status = "BACKORDERED"
        else:
            status = "SHIPPED"
        shipment = Shipment(
            purchase_order_id=revised.purchase_order_id,
            order_version=revised.order_version,
            shipment_id=revised.shipment_id,
            shipment_version=shipment_version,
            supersedes_shipment_version=supersedes_version,
            pharmacy_id=po.pharmacy_id,
            distributor_account_id=po.distributor_account_id,
            carrier=None if status == "CANCELLED" else revised.carrier,
            tracking_number=None if status == "CANCELLED" else revised.tracking_number,
            shipped_at=None if status == "CANCELLED" else revised.shipped_at,
            expected_delivery_date=None if status == "CANCELLED" else revised.expected_delivery_date,
            status=status,
            line_items=line_items,
            total_quantity_shipped=total_shipped,
        )
        candidate.shipments[_shipment_key(shipment.shipment_id, shipment_version)] = shipment
        revised.state = "EXPORTED"
        refusal = self._commit(candidate)
        if refusal:
            return refusal
        return _shipment_wire(shipment)


TOOL_CLASS = KettleWholesaleDrug
