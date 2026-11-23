"""MeridianMarineParts: parts counter for Meridian Marine Parts at Sable Point Harbor.

The parts distributor imports Tidewater Boatyard's versioned part orders, reserves catalog
stock, and exports versioned shipment confirmations (including partial shipments, backorders,
corrections and terminal voids) back to the yard.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database is normally present
    from zoneinfo import ZoneInfo

    HARBOR_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    HARBOR_TZ = timezone.utc

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PART_ORDER_LINE_KEYS = ("line_no", "part_number", "description", "quantity", "unit")
SHIPMENT_LINE_KEYS = ("line_no", "part_number", "quantity_shipped", "quantity_backordered", "unit")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and value != ""


# --------------------------------------------------------------------------- models


class PartOrderLine(BaseModel):
    """One line of a received part-order wire."""

    line_no: int = Field(default=0, ge=0, description="Line number, unique within the part order.")
    part_number: str = Field(default="", description="Opaque catalog part identifier.")
    description: str = Field(default="", description="Part description as sent by Tidewater.")
    quantity: int = Field(default=1, ge=1, description="Ordered quantity, integer count of unit ea.")
    unit: Literal["ea"] = Field(default="ea", description="Closed wire unit; always ea.")


class ShipmentLine(BaseModel):
    """One line of a shipment confirmation wire."""

    line_no: int = Field(default=0, ge=0, description="Order line number this shipment line fulfils.")
    part_number: str = Field(default="", description="Opaque catalog part identifier.")
    quantity_shipped: int = Field(default=0, ge=0, description="Units dispatched on this shipment, integer >= 0.")
    quantity_backordered: int = Field(default=0, ge=0, description="Units of the order line still backordered, integer >= 0.")
    unit: Literal["ea"] = Field(default="ea", description="Closed wire unit; always ea.")


class VesselReference(BaseModel):
    """Read-only row of the shared Sable Point Harbor vessel register."""

    vessel_id: str = Field(default="", description="Shared register vessel ID such as VSL-0107.")
    vessel_name: str = Field(default="", description="Vessel name.")
    vessel_type: str = Field(default="", description="Vessel type, for example sloop or powerboat.")
    vessel_length_ft: float = Field(default=0.0, ge=0.0, description="Vessel length in decimal feet.")
    owner_id: str = Field(default="", description="Shared owner ID such as OWN-0231.")
    home_slip_code: str = Field(default="", description="Shared home slip code such as B-14.")


class PartCatalogItem(BaseModel):
    """Meridian-owned catalog row and stock position for one part number."""

    part_number: str = Field(default="", description="Unique opaque catalog part identifier.")
    description: str = Field(default="", description="Catalog description.")
    unit: Literal["ea"] = Field(default="ea", description="Closed unit; always ea.")
    on_hand_qty: int = Field(default=0, ge=0, description="Physical stock count, integer >= 0.")
    reserved_qty: int = Field(default=0, ge=0, description="Units held by ACTIVE allocations, integer >= 0.")
    available_qty: int = Field(default=0, ge=0, description="Derived on_hand_qty minus reserved_qty.")
    bin_location: str = Field(default="", description="Local bin code.")


class PartOrderVersion(BaseModel):
    """Meridian's custodial copy of one Tidewater part-order revision."""

    record_key: str = Field(default="", description="Local composite key: part_order_id + '#r' + revision.")
    part_order_id: str = Field(default="", description="Tidewater business ID, fixed across revisions.")
    revision: int = Field(default=1, ge=1, description="Integer revision starting at 1 for this part_order_id.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision; null only for revision 1.")
    work_order_id: str = Field(default="", description="Opaque Tidewater work-order reference, fixed across revisions.")
    vessel_id: str = Field(default="", description="Shared register vessel reference, fixed across revisions.")
    lines: List[PartOrderLine] = Field(default_factory=list, description="Non-empty ordered list of order lines.")
    requested_ship_date: str = Field(default="", description="Requested ship date, calendar date YYYY-MM-DD in America/New_York.")
    ordered_at: str = Field(default="", description="Tidewater order timestamp, ISO 8601 UTC ending Z.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC timestamp when Meridian stored the revision.")
    is_current: bool = Field(default=False, description="True only for the highest revision held for this part_order_id.")
    fulfillment_state: str = Field(default="OPEN", description="Derived fulfillment: OPEN, PARTIAL or FULFILLED.")


class ShipmentConfirmationVersion(BaseModel):
    """One exported shipment confirmation revision authored by Meridian."""

    record_key: str = Field(default="", description="Local composite key: shipment_id + '#r' + revision.")
    shipment_id: str = Field(default="", description="Meridian-assigned business ID in SHP-YYYY-#### form, fixed across revisions.")
    revision: int = Field(default=1, ge=1, description="Integer revision starting at 1 for this shipment_id.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision; null only for revision 1.")
    part_order_id: str = Field(default="", description="Part-order business ID this shipment fulfils, fixed across revisions.")
    part_order_revision: int = Field(default=1, ge=1, description="Exact part-order revision fulfilled, fixed across revisions.")
    carrier: str = Field(default="", description="Free-string carrier name such as UPS, FedEx or USPS.")
    tracking_number: str = Field(default="", description="Carrier tracking string.")
    status: Literal["SHIPPED", "PARTIAL", "VOIDED"] = Field(default="SHIPPED", description="Closed wire enum: SHIPPED, PARTIAL or VOIDED.")
    shipped_at: str = Field(default="", description="Dispatch timestamp, ISO 8601 UTC ending Z.")
    lines: List[ShipmentLine] = Field(default_factory=list, description="Non-empty list of shipment lines.")
    exported_at: str = Field(default="", description="Local ISO 8601 UTC timestamp when Meridian exported the revision.")
    is_current: bool = Field(default=False, description="True only for the highest revision held for this shipment_id.")
    superseded_by_revision: Optional[int] = Field(default=None, description="Later revision that replaced this one; null when current.")


class ShipmentDraft(BaseModel):
    """Local unsent and editable shipment revision; never visible to Tidewater."""

    draft_id: str = Field(default="", description="Local draft identifier.")
    shipment_id: Optional[str] = Field(default=None, description="Existing shipment_id for a correction, void or reissue; null for a new shipment.")
    base_revision: Optional[int] = Field(default=None, description="Current shipment revision this draft is based on; null for a new shipment.")
    part_order_id: str = Field(default="", description="Part-order business ID to fulfil.")
    part_order_revision: int = Field(default=1, ge=1, description="Part-order revision to fulfil.")
    carrier: str = Field(default="", description="Free-string carrier name.")
    tracking_number: str = Field(default="", description="Carrier tracking string.")
    status: Literal["SHIPPED", "PARTIAL", "VOIDED"] = Field(default="SHIPPED", description="Draft wire status: SHIPPED, PARTIAL or VOIDED.")
    shipped_at: str = Field(default="", description="Dispatch timestamp, ISO 8601 UTC ending Z.")
    lines: List[ShipmentLine] = Field(default_factory=list, description="Non-empty list of draft shipment lines.")
    state: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(default="DRAFT", description="Local lifecycle: DRAFT, EXPORTED or DISCARDED.")
    created_at: str = Field(default="", description="Local ISO 8601 UTC timestamp when the draft was created.")
    updated_at: str = Field(default="", description="Local ISO 8601 UTC timestamp of the last draft edit.")


class StockAllocation(BaseModel):
    """Local reservation of catalog stock against one part-order revision and line."""

    allocation_id: str = Field(default="", description="Local allocation identifier.")
    part_order_id: str = Field(default="", description="Order business ID reserved against.")
    part_order_revision: int = Field(default=1, ge=1, description="Exact order revision reserved against.")
    line_no: int = Field(default=0, ge=0, description="Order line number.")
    part_number: str = Field(default="", description="Catalog part reserved.")
    quantity_allocated: int = Field(default=0, ge=0, description="Units reserved, integer >= 0.")
    quantity_backordered: int = Field(default=0, ge=0, description="Units of the line not reserved, integer >= 0.")
    status: Literal["ACTIVE", "RELEASED", "STALE"] = Field(default="ACTIVE", description="ACTIVE, RELEASED or STALE.")
    allocated_at: str = Field(default="", description="Local ISO 8601 UTC timestamp of the reservation.")
    updated_at: str = Field(default="", description="Local ISO 8601 UTC timestamp of the last change.")


class StockMovement(BaseModel):
    """Append-only local audit row for a stock quantity change."""

    movement_id: str = Field(default="", description="Local movement identifier.")
    part_number: str = Field(default="", description="Affected catalog part.")
    quantity_delta: int = Field(default=0, description="Signed change applied to on_hand_qty.")
    reason: Literal["RECEIPT", "SHIPMENT", "SHIPMENT_VOID", "ADJUSTMENT"] = Field(default="RECEIPT", description="RECEIPT, SHIPMENT, SHIPMENT_VOID or ADJUSTMENT.")
    reference_type: Literal["PART_ORDER", "SHIPMENT", "RECEIPT", "ADJUSTMENT"] = Field(default="RECEIPT", description="PART_ORDER, SHIPMENT, RECEIPT or ADJUSTMENT.")
    reference_id: str = Field(default="", description="Related local or business identifier.")
    occurred_at: str = Field(default="", description="Local ISO 8601 UTC timestamp of the movement.")
    note: Optional[str] = Field(default=None, description="Optional free-text note.")


def _default_vessels() -> Dict[str, VesselReference]:
    return {
        "VSL-0107": VesselReference(
            vessel_id="VSL-0107",
            vessel_name="Aster",
            vessel_type="sloop",
            vessel_length_ft=32.5,
            owner_id="OWN-0231",
            home_slip_code="B-14",
        ),
        "VSL-0114": VesselReference(
            vessel_id="VSL-0114",
            vessel_name="Gull",
            vessel_type="powerboat",
            vessel_length_ft=27.0,
            owner_id="OWN-0288",
            home_slip_code="C-06",
        ),
    }


def _default_catalog() -> Dict[str, PartCatalogItem]:
    rows = [
        ("PSS-SEAL-200", "PSS shaft seal, 2 in", 3, "A-03"),
        ("IMP-855-001", "Raw-water impeller kit", 1, "B-07"),
        ("ZNC-ANODE-01", "Zinc anode, 1 in", 12, "C-01"),
        ("OIL-FLT-302", "Oil filter, Yanmar 3YM", 6, "B-04"),
    ]
    return {
        part_number: PartCatalogItem(
            part_number=part_number,
            description=description,
            unit="ea",
            on_hand_qty=on_hand,
            reserved_qty=0,
            available_qty=on_hand,
            bin_location=bin_location,
        )
        for part_number, description, on_hand, bin_location in rows
    }


class MainModel(BaseModel):
    """Complete Meridian Marine Parts state."""

    current_time: str = Field(default="2026-04-06T12:00:00+00:00", description="Current instant, ISO 8601; advanced by the runtime only.")
    vessels: Dict[str, VesselReference] = Field(default_factory=_default_vessels, description="Read-only shared vessel register rows.")
    catalog: Dict[str, PartCatalogItem] = Field(default_factory=_default_catalog, description="Meridian-owned catalog and stock positions keyed by part_number.")
    part_orders: Dict[str, PartOrderVersion] = Field(default_factory=dict, description="Received part-order revisions keyed by record_key.")
    shipments: Dict[str, ShipmentConfirmationVersion] = Field(default_factory=dict, description="Exported shipment revisions keyed by record_key.")
    shipment_drafts: Dict[str, ShipmentDraft] = Field(default_factory=dict, description="Local shipment drafts keyed by draft_id.")
    stock_allocations: Dict[str, StockAllocation] = Field(default_factory=dict, description="Local stock reservations keyed by allocation_id.")
    stock_movements: Dict[str, StockMovement] = Field(default_factory=dict, description="Append-only stock audit rows keyed by movement_id.")
    shipment_seq: int = Field(default=0, ge=0, description="Last issued shipment ID sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft ID sequence number.")
    allocation_seq: int = Field(default=0, ge=0, description="Last issued allocation ID sequence number.")
    movement_seq: int = Field(default=0, ge=0, description="Last issued stock movement ID sequence number.")


DATABASE_SCHEMA = [
    PartOrderLine,
    ShipmentLine,
    VesselReference,
    PartCatalogItem,
    PartOrderVersion,
    ShipmentConfirmationVersion,
    ShipmentDraft,
    StockAllocation,
    StockMovement,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/vessels",
        "/catalog",
        "/part_orders",
        "/shipments",
        "/shipment_drafts",
        "/stock_allocations",
        "/stock_movements",
    ],
    "advance": ["/part_orders"],
    "protected": [
        "/vessels/*/vessel_id",
        "/catalog/*/part_number",
        "/part_orders/*/part_order_id",
        "/part_orders/*/record_key",
        "/shipments/*/shipment_id",
        "/shipments/*/record_key",
        "/shipment_drafts/*/draft_id",
        "/stock_allocations/*/allocation_id",
        "/stock_movements/*/movement_id",
    ],
    "collections": {
        "/vessels": {"key": "vessel_id"},
        "/catalog": {"key": "part_number"},
        "/part_orders": {"key": "record_key"},
        "/shipments": {"key": "record_key"},
        "/shipment_drafts": {"key": "draft_id"},
        "/stock_allocations": {"key": "allocation_id"},
        "/stock_movements": {"key": "movement_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check Meridian domain invariants for an authored state transition."""
    catalog = after.get("catalog") or {}

    for part_number, item in catalog.items():
        on_hand = int(item.get("on_hand_qty", 0))
        reserved = int(item.get("reserved_qty", 0))
        available = int(item.get("available_qty", 0))
        if on_hand < 0 or reserved < 0:
            raise ValueError(
                f"catalog[{part_number}]: on_hand_qty {on_hand} and reserved_qty {reserved} must both be >= 0"
            )
        if available != on_hand - reserved:
            raise ValueError(
                f"catalog[{part_number}]: available_qty {available} must equal on_hand_qty {on_hand} "
                f"minus reserved_qty {reserved}"
            )

    reserved_totals: Dict[str, int] = {}
    for allocation_id, allocation in (after.get("stock_allocations") or {}).items():
        if allocation.get("status") != "ACTIVE":
            continue
        part_number = allocation.get("part_number")
        reserved_totals[part_number] = reserved_totals.get(part_number, 0) + int(
            allocation.get("quantity_allocated", 0)
        )
    for part_number, total in reserved_totals.items():
        item = catalog.get(part_number)
        if item is None and total == 0:
            continue
        if item is None:
            raise ValueError(
                f"stock_allocations: part_number {part_number} is not in the catalog; "
                f"add a catalog row or release the allocation"
            )
        if int(item.get("reserved_qty", 0)) != total:
            raise ValueError(
                f"catalog[{part_number}]: reserved_qty {item.get('reserved_qty')} must equal the {total} "
                f"units held by ACTIVE allocations"
            )

    vessels = after.get("vessels") or {}
    for key, order in (after.get("part_orders") or {}).items():
        vessel_id = order.get("vessel_id")
        if vessel_id not in vessels:
            raise ValueError(
                f"part_orders[{key}]: vessel_id {vessel_id} is not in the shared vessel register "
                f"({', '.join(sorted(vessels.keys()))})"
            )

    for collection, id_field, reference_fields in (
        ("part_orders", "part_order_id", ("vessel_id", "work_order_id")),
        ("shipments", "shipment_id", ("part_order_id", "part_order_revision")),
    ):
        groups: Dict[str, List[dict]] = {}
        for key, row in (after.get(collection) or {}).items():
            groups.setdefault(str(row.get(id_field)), []).append(row)
        for business_id, rows in groups.items():
            top = max(int(row.get("revision", 0)) for row in rows)
            references = set()
            for row in rows:
                revision = int(row.get("revision", 0))
                previous = row.get("previous_revision")
                if revision < 1:
                    raise ValueError(f"{collection}[{business_id}]: revision {revision} must be >= 1")
                if revision == 1 and previous is not None:
                    raise ValueError(
                        f"{collection}[{business_id}]: revision 1 must have previous_revision null, got {previous}"
                    )
                if revision > 1 and previous != revision - 1:
                    raise ValueError(
                        f"{collection}[{business_id}]: revision {revision} must have previous_revision "
                        f"{revision - 1}, got {previous}"
                    )
                if bool(row.get("is_current")) != (revision == top):
                    raise ValueError(
                        f"{collection}[{business_id}]: is_current must be true only for revision {top}"
                    )
                references.add(tuple(row.get(field) for field in reference_fields))
            if len(references) > 1:
                raise ValueError(
                    f"{collection}[{business_id}]: {', '.join(reference_fields)} must stay fixed across revisions"
                )


# ----------------------------------------------------------------------- environment


class MeridianMarineParts:
    """Parts-counter workspace for Meridian Marine Parts at Sable Point Harbor, Maine."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------- utilities
    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now_dt(self) -> datetime:
        try:
            parsed = datetime.fromisoformat(str(self.config.current_time).replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime(2026, 4, 6, 12, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return self._now_dt().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_ts(self, value, field_name: str):
        if not isinstance(value, str) or not _TS_RE.match(value):
            return None, self._error(
                "INVALID_TIMESTAMP",
                f"{field_name} must be an ISO 8601 UTC timestamp ending in Z, for example 2026-04-09T18:45:00Z.",
                field_name,
            )
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None, self._error(
                "INVALID_TIMESTAMP",
                f"{field_name} value {value} is not a valid timestamp.",
                field_name,
            )
        return parsed, None

    def _parse_date(self, value, field_name: str):
        if not isinstance(value, str) or not _DATE_RE.match(value):
            return None, self._error(
                "INVALID_DATE",
                f"{field_name} must be a calendar date formatted YYYY-MM-DD.",
                field_name,
            )
        try:
            return date.fromisoformat(value), None
        except ValueError:
            return None, self._error(
                "INVALID_DATE",
                f"{field_name} value {value} is not a valid calendar date.",
                field_name,
            )

    def _shipment_tops(self) -> Dict[str, int]:
        tops: Dict[str, int] = {}
        for record in self.config.shipments.values():
            current = tops.get(record.shipment_id)
            if current is None or record.revision > current:
                tops[record.shipment_id] = record.revision
        return tops

    def _shipped_by_line(
        self,
        part_order_id: str,
        part_order_revision: int,
        exclude_shipment_id: Optional[str] = None,
    ) -> Dict[int, int]:
        tops = self._shipment_tops()
        totals: Dict[int, int] = {}
        for record in self.config.shipments.values():
            if record.part_order_id != part_order_id or record.part_order_revision != part_order_revision:
                continue
            if tops.get(record.shipment_id) != record.revision:
                continue
            if record.status == "VOIDED":
                continue
            if exclude_shipment_id is not None and record.shipment_id == exclude_shipment_id:
                continue
            for line in record.lines:
                totals[line.line_no] = totals.get(line.line_no, 0) + line.quantity_shipped
        return totals

    def _fulfillment_state(self, record: PartOrderVersion) -> str:
        shipped = self._shipped_by_line(record.part_order_id, record.revision)
        total_shipped = 0
        all_full = True
        for line in record.lines:
            got = shipped.get(line.line_no, 0)
            total_shipped += got
            if got < line.quantity:
                all_full = False
        if total_shipped == 0:
            return "OPEN"
        if all_full:
            return "FULFILLED"
        return "PARTIAL"

    def _refresh_part_orders(self, part_order_id: Optional[str] = None) -> None:
        groups: Dict[str, List[PartOrderVersion]] = {}
        for record in self.config.part_orders.values():
            if part_order_id is not None and record.part_order_id != part_order_id:
                continue
            groups.setdefault(record.part_order_id, []).append(record)
        for records in groups.values():
            top = max(record.revision for record in records)
            for record in records:
                record.is_current = record.revision == top
                record.fulfillment_state = self._fulfillment_state(record)

    def _refresh_shipments(self, shipment_id: Optional[str] = None) -> None:
        tops = self._shipment_tops()
        for record in self.config.shipments.values():
            if shipment_id is not None and record.shipment_id != shipment_id:
                continue
            record.is_current = record.revision == tops.get(record.shipment_id)
            if record.is_current:
                record.superseded_by_revision = None

    def _allocate_shipment_id(self):
        """Return (shipment_id, sequence) without mutating state; the caller commits the sequence."""
        taken = {record.shipment_id for record in self.config.shipments.values()}
        year = self._now_dt().astimezone(HARBOR_TZ).year
        sequence = self.config.shipment_seq
        while True:
            sequence += 1
            candidate = f"SHP-{year}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _next_draft_id(self) -> str:
        year = self._now_dt().astimezone(HARBOR_TZ).year
        while True:
            self.config.draft_seq += 1
            candidate = f"DRF-{year}-{self.config.draft_seq:04d}"
            if candidate not in self.config.shipment_drafts:
                return candidate

    def _next_allocation_id(self) -> str:
        while True:
            self.config.allocation_seq += 1
            candidate = f"ALC-{self.config.allocation_seq:06d}"
            if candidate not in self.config.stock_allocations:
                return candidate

    def _record_movement(
        self,
        part_number: str,
        quantity_delta: int,
        reason: str,
        reference_type: str,
        reference_id: str,
        occurred_at: str,
    ) -> None:
        while True:
            self.config.movement_seq += 1
            candidate = f"MOV-{self.config.movement_seq:06d}"
            if candidate not in self.config.stock_movements:
                break
        self.config.stock_movements[candidate] = StockMovement(
            movement_id=candidate,
            part_number=part_number,
            quantity_delta=quantity_delta,
            reason=reason,
            reference_type=reference_type,
            reference_id=reference_id,
            occurred_at=occurred_at,
        )

    def _stock_view(self, item: PartCatalogItem) -> dict:
        return {
            "part_number": item.part_number,
            "description": item.description,
            "unit": item.unit,
            "on_hand_qty": item.on_hand_qty,
            "reserved_qty": item.reserved_qty,
            "available_qty": item.on_hand_qty - item.reserved_qty,
            "bin_location": item.bin_location,
        }

    def _part_order_wire(self, record: PartOrderVersion) -> dict:
        return {
            "part_order_id": record.part_order_id,
            "revision": record.revision,
            "previous_revision": record.previous_revision,
            "work_order_id": record.work_order_id,
            "vessel_id": record.vessel_id,
            "lines": [
                {
                    "line_no": line.line_no,
                    "part_number": line.part_number,
                    "description": line.description,
                    "quantity": line.quantity,
                    "unit": line.unit,
                }
                for line in record.lines
            ],
            "requested_ship_date": record.requested_ship_date,
            "ordered_at": record.ordered_at,
        }

    def _part_order_view(self, record: PartOrderVersion) -> dict:
        top = max(
            other.revision
            for other in self.config.part_orders.values()
            if other.part_order_id == record.part_order_id
        )
        view = self._part_order_wire(record)
        view["received_at"] = record.received_at
        view["is_current"] = record.revision == top
        view["fulfillment_state"] = self._fulfillment_state(record)
        return view

    def _shipment_wire(self, record) -> dict:
        return {
            "shipment_id": record.shipment_id,
            "revision": record.revision,
            "previous_revision": record.previous_revision,
            "part_order_id": record.part_order_id,
            "part_order_revision": record.part_order_revision,
            "carrier": record.carrier,
            "tracking_number": record.tracking_number,
            "status": record.status,
            "shipped_at": record.shipped_at,
            "lines": [
                {
                    "line_no": line.line_no,
                    "part_number": line.part_number,
                    "quantity_shipped": line.quantity_shipped,
                    "quantity_backordered": line.quantity_backordered,
                    "unit": line.unit,
                }
                for line in record.lines
            ],
        }

    def _shipment_view(self, record) -> dict:
        tops = self._shipment_tops()
        later = [
            other.revision
            for other in self.config.shipments.values()
            if other.shipment_id == record.shipment_id and other.revision > record.revision
        ]
        view = self._shipment_wire(record)
        view["exported_at"] = record.exported_at
        view["is_current"] = record.revision == tops.get(record.shipment_id)
        view["superseded_by_revision"] = min(later) if later else None
        return view

    def _draft_view(self, draft: ShipmentDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "shipment_id": draft.shipment_id,
            "base_revision": draft.base_revision,
            "part_order_id": draft.part_order_id,
            "part_order_revision": draft.part_order_revision,
            "carrier": draft.carrier,
            "tracking_number": draft.tracking_number,
            "status": draft.status,
            "shipped_at": draft.shipped_at,
            "lines": [
                {
                    "line_no": line.line_no,
                    "part_number": line.part_number,
                    "quantity_shipped": line.quantity_shipped,
                    "quantity_backordered": line.quantity_backordered,
                    "unit": line.unit,
                }
                for line in draft.lines
            ],
            "state": draft.state,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _validate_shipment_lines(
        self,
        order: PartOrderVersion,
        status: str,
        payload_lines,
        exclude_shipment_id: Optional[str],
    ):
        if not isinstance(payload_lines, list) or len(payload_lines) == 0:
            return None, self._error(
                "INVALID_LINES", "lines must be a non-empty array of shipment line objects.", "lines"
            )
        order_lines = {line.line_no: line for line in order.lines}
        already_shipped = self._shipped_by_line(
            order.part_order_id, order.revision, exclude_shipment_id
        )
        parsed: List[ShipmentLine] = []
        seen = set()
        for raw in payload_lines:
            if not isinstance(raw, dict):
                return None, self._error("INVALID_LINES", "Each line must be an object.", "lines")
            unknown = [key for key in raw.keys() if key not in SHIPMENT_LINE_KEYS]
            if unknown:
                return None, self._error(
                    "INVALID_LINES",
                    f"Unknown line field(s) {', '.join(sorted(unknown))}; a shipment line carries "
                    f"line_no, part_number, quantity_shipped, quantity_backordered and unit.",
                    "lines",
                )
            for key in SHIPMENT_LINE_KEYS:
                if key not in raw:
                    return None, self._error("INVALID_LINES", f"Line field {key} is required.", "lines")
            line_no = raw["line_no"]
            if not _is_int(line_no) or line_no < 0:
                return None, self._error("INVALID_LINES", "line_no must be an integer >= 0.", "lines")
            part_number = raw["part_number"]
            if not _is_text(part_number):
                return None, self._error("INVALID_LINES", "part_number must be a non-empty string.", "lines")
            shipped = raw["quantity_shipped"]
            backordered = raw["quantity_backordered"]
            if not _is_int(shipped) or shipped < 0:
                return None, self._error(
                    "INVALID_LINES", "quantity_shipped must be an integer >= 0.", "lines"
                )
            if not _is_int(backordered) or backordered < 0:
                return None, self._error(
                    "INVALID_LINES", "quantity_backordered must be an integer >= 0.", "lines"
                )
            if raw["unit"] != "ea":
                return None, self._error("INVALID_UNIT", "unit must be ea.", "lines")
            if line_no in seen:
                return None, self._error(
                    "DUPLICATE_LINE", f"line_no {line_no} appears more than once.", "lines"
                )
            seen.add(line_no)
            order_line = order_lines.get(line_no)
            if order_line is None or order_line.part_number != part_number:
                return None, self._error(
                    "LINE_NOT_IN_ORDER",
                    f"Line {line_no} ({part_number}) is not a line of part order "
                    f"{order.part_order_id} revision {order.revision}.",
                    "lines",
                )
            remaining = max(0, order_line.quantity - already_shipped.get(line_no, 0))
            if shipped + backordered != remaining:
                return None, self._error(
                    "ORDER_BALANCE_MISMATCH",
                    f"Line {line_no} ({part_number}) ships {shipped} and backorders {backordered}, which must "
                    f"total the remaining unshipped quantity {remaining}.",
                    "lines",
                )
            parsed.append(
                ShipmentLine(
                    line_no=line_no,
                    part_number=part_number,
                    quantity_shipped=shipped,
                    quantity_backordered=backordered,
                    unit="ea",
                )
            )
        missing = [line.line_no for line in order.lines if line.line_no not in seen]
        if missing:
            return None, self._error(
                "INCOMPLETE_LINES",
                f"Every line of part order {order.part_order_id} revision {order.revision} must appear "
                f"exactly once; missing line_no {', '.join(str(value) for value in sorted(missing))}. "
                f"Send 0 for quantity_shipped and quantity_backordered on a line that is not part of "
                f"this dispatch.",
                "lines",
            )
        if not any(line.quantity_shipped > 0 for line in parsed):
            return None, self._error(
                "NOTHING_SHIPPED", "At least one line must have quantity_shipped greater than 0.", "lines"
            )
        has_backorder = any(line.quantity_backordered > 0 for line in parsed)
        if status == "PARTIAL" and not has_backorder:
            return None, self._error(
                "STATUS_MISMATCH",
                "status PARTIAL requires at least one line with a positive quantity_backordered; "
                "use SHIPPED when every backorder is zero.",
                "status",
            )
        if status == "SHIPPED" and has_backorder:
            return None, self._error(
                "STATUS_MISMATCH",
                "status SHIPPED requires every quantity_backordered to be 0; "
                "use PARTIAL when a balance is backordered.",
                "status",
            )
        return parsed, None

    # ---------------------------------------------------------- part orders
    @tool
    def import_part_order(
        self,
        part_order_id: str,
        revision: int,
        previous_revision: Optional[int],
        work_order_id: str,
        vessel_id: str,
        lines: List[dict],
        requested_ship_date: str,
        ordered_at: str,
    ) -> dict:
        """Import Tidewater Boatyard's versioned part-order wire into Meridian.

        Stores every wire value unchanged as a custodial copy. The highest revision held becomes
        current regardless of arrival order; a higher revision marks ACTIVE allocations for older
        revisions STALE and releases their reservations. Exact duplicates, same-revision conflicts,
        broken predecessors, unknown vessels, future order timestamps and revisions that change
        vessel_id or work_order_id are refused with no write.

        Args:
            part_order_id: Tidewater business ID in the form PO-YYYY-####, fixed across revisions.
            revision: Integer revision starting at 1 for this part_order_id.
            previous_revision: Immediate predecessor revision of the same part_order_id, or null when revision is 1.
            work_order_id: Opaque Tidewater work-order reference, fixed across revisions.
            vessel_id: Shared register vessel ID such as VSL-0107; it must already exist in the register.
            lines: Non-empty array of objects with line_no (int), part_number (str), description (str), quantity (int > 0) and unit ("ea").
            requested_ship_date: Requested ship date as a calendar date in America/New_York, YYYY-MM-DD.
            ordered_at: Tidewater order timestamp, ISO 8601 UTC ending in Z, not later than the current time.

        Returns:
            dict: The stored wire fields plus received_at and is_current, or an error envelope carrying code, message and field when the import is refused.
        """
        if not _is_text(part_order_id):
            return self._error(
                "INVALID_PART_ORDER_ID", "part_order_id must be a non-empty string.", "part_order_id"
            )
        if not _is_int(revision) or revision < 1:
            return self._error("INVALID_REVISION", "revision must be an integer >= 1.", "revision")
        if revision == 1:
            if previous_revision is not None:
                return self._error(
                    "INVALID_PREVIOUS_REVISION",
                    "previous_revision must be null for revision 1.",
                    "previous_revision",
                )
        else:
            if not _is_int(previous_revision) or previous_revision != revision - 1:
                return self._error(
                    "INVALID_PREVIOUS_REVISION",
                    f"previous_revision must be {revision - 1} for revision {revision}.",
                    "previous_revision",
                )
        if not _is_text(work_order_id):
            return self._error(
                "INVALID_WORK_ORDER_ID", "work_order_id must be a non-empty string.", "work_order_id"
            )
        if not _is_text(vessel_id):
            return self._error("INVALID_VESSEL_ID", "vessel_id must be a non-empty string.", "vessel_id")
        if vessel_id not in self.config.vessels:
            return self._error(
                "UNKNOWN_VESSEL",
                f"vessel_id {vessel_id} is not in the shared vessel register "
                f"({', '.join(sorted(self.config.vessels.keys()))}).",
                "vessel_id",
            )
        ship_date, date_error = self._parse_date(requested_ship_date, "requested_ship_date")
        if date_error:
            return date_error
        ordered_dt, ts_error = self._parse_ts(ordered_at, "ordered_at")
        if ts_error:
            return ts_error
        if ordered_dt > self._now_dt():
            return self._error(
                "FUTURE_ORDERED_AT",
                f"ordered_at {ordered_at} is later than the current time {self._now_iso()}; "
                f"a future order cannot be received yet.",
                "ordered_at",
            )

        if not isinstance(lines, list) or len(lines) == 0:
            return self._error(
                "INVALID_LINES", "lines must be a non-empty array of line objects.", "lines"
            )
        parsed_lines: List[PartOrderLine] = []
        seen_line_numbers = set()
        for raw in lines:
            if not isinstance(raw, dict):
                return self._error("INVALID_LINES", "Each line must be an object.", "lines")
            unknown = [key for key in raw.keys() if key not in PART_ORDER_LINE_KEYS]
            if unknown:
                return self._error(
                    "INVALID_LINES",
                    f"Unknown line field(s) {', '.join(sorted(unknown))}; a part-order line carries "
                    f"line_no, part_number, description, quantity and unit.",
                    "lines",
                )
            for key in PART_ORDER_LINE_KEYS:
                if key not in raw:
                    return self._error("INVALID_LINES", f"Line field {key} is required.", "lines")
            line_no = raw["line_no"]
            if not _is_int(line_no) or line_no < 0:
                return self._error("INVALID_LINES", "line_no must be an integer >= 0.", "lines")
            if line_no in seen_line_numbers:
                return self._error(
                    "DUPLICATE_LINE", f"line_no {line_no} appears more than once.", "lines"
                )
            seen_line_numbers.add(line_no)
            part_number = raw["part_number"]
            if not _is_text(part_number):
                return self._error("INVALID_LINES", "part_number must be a non-empty string.", "lines")
            description = raw["description"]
            if not isinstance(description, str):
                return self._error("INVALID_LINES", "description must be a string.", "lines")
            quantity = raw["quantity"]
            if not _is_int(quantity) or quantity < 1:
                return self._error(
                    "INVALID_LINES", "quantity must be an integer greater than 0.", "lines"
                )
            if raw["unit"] != "ea":
                return self._error("INVALID_UNIT", "unit must be ea.", "lines")
            parsed_lines.append(
                PartOrderLine(
                    line_no=line_no,
                    part_number=part_number,
                    description=description,
                    quantity=quantity,
                    unit="ea",
                )
            )

        existing = [r for r in self.config.part_orders.values() if r.part_order_id == part_order_id]
        for record in existing:
            if record.vessel_id != vessel_id:
                return self._error(
                    "IMMUTABLE_REFERENCE",
                    f"Part order {part_order_id} revision {record.revision} already fixes vessel_id "
                    f"{record.vessel_id}; revisions cannot change the vessel.",
                    "vessel_id",
                )
            if record.work_order_id != work_order_id:
                return self._error(
                    "IMMUTABLE_REFERENCE",
                    f"Part order {part_order_id} revision {record.revision} already fixes work_order_id "
                    f"{record.work_order_id}; revisions cannot change the work order.",
                    "work_order_id",
                )

        incoming_lines = [
            {
                "line_no": line.line_no,
                "part_number": line.part_number,
                "description": line.description,
                "quantity": line.quantity,
                "unit": line.unit,
            }
            for line in parsed_lines
        ]
        for record in existing:
            if record.revision != revision:
                continue
            stored_lines = [
                {
                    "line_no": line.line_no,
                    "part_number": line.part_number,
                    "description": line.description,
                    "quantity": line.quantity,
                    "unit": line.unit,
                }
                for line in record.lines
            ]
            identical = (
                record.previous_revision == previous_revision
                and record.requested_ship_date == requested_ship_date
                and record.ordered_at == ordered_at
                and stored_lines == incoming_lines
            )
            if identical:
                return self._error(
                    "DUPLICATE_IMPORT",
                    f"Part order {part_order_id} revision {revision} already exists with identical content.",
                    "revision",
                )
            return self._error(
                "REVISION_CONFLICT",
                f"Part order {part_order_id} revision {revision} already exists with different content.",
                "revision",
            )

        now = self._now_iso()
        record = PartOrderVersion(
            record_key=f"{part_order_id}#r{revision}",
            part_order_id=part_order_id,
            revision=revision,
            previous_revision=previous_revision,
            work_order_id=work_order_id,
            vessel_id=vessel_id,
            lines=parsed_lines,
            requested_ship_date=requested_ship_date,
            ordered_at=ordered_at,
            received_at=now,
            is_current=False,
            fulfillment_state="OPEN",
        )
        self.config.part_orders[record.record_key] = record
        self._refresh_part_orders(part_order_id)

        current_revision = max(
            r.revision for r in self.config.part_orders.values() if r.part_order_id == part_order_id
        )
        for allocation in self.config.stock_allocations.values():
            if allocation.part_order_id != part_order_id or allocation.status != "ACTIVE":
                continue
            if allocation.part_order_revision == current_revision:
                continue
            allocation.status = "STALE"
            allocation.updated_at = now
            item = self.config.catalog.get(allocation.part_number)
            if item is not None:
                item.reserved_qty = max(0, item.reserved_qty - allocation.quantity_allocated)
                item.available_qty = item.on_hand_qty - item.reserved_qty

        return self._part_order_view(record)

    @tool
    def list_part_orders(
        self,
        part_order_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List stored part-order revisions with exact wire values, currentness and fulfillment.

        Read-only. Filters are combined with AND. A later-arriving lower revision stays readable as
        history while only the highest revision held for each part_order_id is current.

        Args:
            part_order_id: Filter by exact part-order business ID such as PO-2026-0187.
            vessel_id: Filter by shared vessel ID such as VSL-0107.
            work_order_id: Filter by opaque Tidewater work-order ID.
            current_only: When true, return only the highest revision held for each part_order_id. Defaults to false.

        Returns:
            dict: {"part_orders": [...]} with every wire field plus received_at, is_current and derived fulfillment_state (OPEN, PARTIAL or FULFILLED); an empty list when nothing matches.
        """
        if part_order_id is not None and not isinstance(part_order_id, str):
            return self._error("INVALID_FILTER", "part_order_id filter must be a string.", "part_order_id")
        if vessel_id is not None and not isinstance(vessel_id, str):
            return self._error("INVALID_FILTER", "vessel_id filter must be a string.", "vessel_id")
        if work_order_id is not None and not isinstance(work_order_id, str):
            return self._error("INVALID_FILTER", "work_order_id filter must be a string.", "work_order_id")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return self._error("INVALID_FILTER", "current_only must be a boolean.", "current_only")

        records = sorted(
            self.config.part_orders.values(), key=lambda r: (r.part_order_id, r.revision)
        )
        output = []
        for record in records:
            if part_order_id is not None and record.part_order_id != part_order_id:
                continue
            if vessel_id is not None and record.vessel_id != vessel_id:
                continue
            if work_order_id is not None and record.work_order_id != work_order_id:
                continue
            if current_only and record.revision != max(
                other.revision
                for other in self.config.part_orders.values()
                if other.part_order_id == record.part_order_id
            ):
                continue
            output.append(self._part_order_view(record))
        return {"part_orders": output}

    @tool
    def allocate_part_order(self, part_order_id: str) -> dict:
        """Reserve available catalog stock against the current revision of an imported part order.

        Re-running reconciles instead of double-reserving: ACTIVE allocations for this order are
        released first, allocations for older order revisions are marked STALE, and fresh
        reservations are then taken line by line in ascending line_no. Only available stock is
        reserved; the remainder of each line becomes a backorder. Unknown catalog parts reserve 0.

        Args:
            part_order_id: Part-order business ID whose current revision should be allocated, such as PO-2026-0187.

        Returns:
            dict: {"part_order_id", "part_order_revision", "allocations": [...]} giving line_no, part_number, quantity_allocated, quantity_backordered and unit for every order line.
        """
        if not _is_text(part_order_id):
            return self._error(
                "INVALID_PART_ORDER_ID", "part_order_id must be a non-empty string.", "part_order_id"
            )
        records = [r for r in self.config.part_orders.values() if r.part_order_id == part_order_id]
        if not records:
            return self._error(
                "UNKNOWN_PART_ORDER",
                f"Part order {part_order_id} has not been imported.",
                "part_order_id",
            )
        current = max(records, key=lambda r: r.revision)
        now = self._now_iso()

        on_hand = {pn: item.on_hand_qty for pn, item in self.config.catalog.items()}
        reserved = {pn: item.reserved_qty for pn, item in self.config.catalog.items()}

        to_release = [
            allocation
            for allocation in self.config.stock_allocations.values()
            if allocation.part_order_id == part_order_id and allocation.status == "ACTIVE"
        ]
        for allocation in to_release:
            reserved[allocation.part_number] = max(
                0, reserved.get(allocation.part_number, 0) - allocation.quantity_allocated
            )

        shipped = self._shipped_by_line(part_order_id, current.revision)
        plan = []
        for order_line in sorted(current.lines, key=lambda line: line.line_no):
            remaining = max(0, order_line.quantity - shipped.get(order_line.line_no, 0))
            if order_line.part_number not in on_hand:
                allocated = 0
            else:
                available = on_hand[order_line.part_number] - reserved.get(order_line.part_number, 0)
                allocated = min(remaining, max(0, available))
                reserved[order_line.part_number] = (
                    reserved.get(order_line.part_number, 0) + allocated
                )
            plan.append(
                {
                    "line_no": order_line.line_no,
                    "part_number": order_line.part_number,
                    "quantity_allocated": allocated,
                    "quantity_backordered": remaining - allocated,
                    "unit": order_line.unit,
                }
            )

        for part_number, quantity in reserved.items():
            if quantity < 0:
                return self._error(
                    "STOCK_INCONSISTENT",
                    f"Part {part_number} would hold {quantity} reserved units; release or adjust stock first.",
                    "part_number",
                )
            if quantity > on_hand.get(part_number, 0):
                return self._error(
                    "STOCK_INCONSISTENT",
                    f"Part {part_number} would hold {quantity} reserved units against "
                    f"{on_hand.get(part_number, 0)} on hand; adjust stock first.",
                    "part_number",
                )

        for allocation in to_release:
            allocation.status = "RELEASED" if allocation.part_order_revision == current.revision else "STALE"
            allocation.updated_at = now

        for entry in plan:
            if entry["part_number"] not in self.config.catalog:
                # A non-stock / unknown catalog part reserves nothing, so it holds no allocation row.
                continue
            allocation_id = self._next_allocation_id()
            self.config.stock_allocations[allocation_id] = StockAllocation(
                allocation_id=allocation_id,
                part_order_id=part_order_id,
                part_order_revision=current.revision,
                line_no=entry["line_no"],
                part_number=entry["part_number"],
                quantity_allocated=entry["quantity_allocated"],
                quantity_backordered=entry["quantity_backordered"],
                status="ACTIVE",
                allocated_at=now,
                updated_at=now,
            )

        for part_number, quantity in reserved.items():
            item = self.config.catalog.get(part_number)
            if item is not None:
                item.reserved_qty = quantity
                item.available_qty = item.on_hand_qty - item.reserved_qty

        return {
            "part_order_id": part_order_id,
            "part_order_revision": current.revision,
            "allocations": plan,
        }

    @tool
    def release_stock_allocation(self, part_order_id: str) -> dict:
        """Release every ACTIVE stock reservation held for a part order, any revision.

        Writes. Reserved quantities drop and the stock becomes available again; on_hand_qty and the
        stock movement audit are untouched. An order with no active reservation returns an empty
        released list and is not an error.

        Args:
            part_order_id: Part-order business ID whose active allocations should be released.

        Returns:
            dict: {"part_order_id", "released": [...]} listing line_no, part_number and quantity_released for each reservation that was freed.
        """
        if not _is_text(part_order_id):
            return self._error(
                "INVALID_PART_ORDER_ID", "part_order_id must be a non-empty string.", "part_order_id"
            )
        if not any(r.part_order_id == part_order_id for r in self.config.part_orders.values()):
            return self._error(
                "UNKNOWN_PART_ORDER",
                f"Part order {part_order_id} has not been imported.",
                "part_order_id",
            )
        now = self._now_iso()
        released = []
        for allocation in sorted(
            self.config.stock_allocations.values(),
            key=lambda a: (a.part_order_revision, a.line_no, a.allocation_id),
        ):
            if allocation.part_order_id != part_order_id or allocation.status != "ACTIVE":
                continue
            allocation.status = "RELEASED"
            allocation.updated_at = now
            item = self.config.catalog.get(allocation.part_number)
            if item is not None:
                item.reserved_qty = max(0, item.reserved_qty - allocation.quantity_allocated)
                item.available_qty = item.on_hand_qty - item.reserved_qty
            released.append(
                {
                    "line_no": allocation.line_no,
                    "part_number": allocation.part_number,
                    "quantity_released": allocation.quantity_allocated,
                }
            )
        return {"part_order_id": part_order_id, "released": released}

    # --------------------------------------------------------------- stock
    @tool
    def list_stock(self, part_number: Optional[str] = None) -> dict:
        """Read catalog stock positions before allocating, receiving or adjusting parts.

        Read-only. available_qty is computed as on_hand_qty minus reserved_qty.

        Args:
            part_number: Optional exact catalog part filter such as IMP-855-001.

        Returns:
            dict: {"stock": [...]} with part_number, description, unit, on_hand_qty, reserved_qty, available_qty and bin_location; an empty list when no row matches.
        """
        if part_number is not None and not isinstance(part_number, str):
            return self._error("INVALID_FILTER", "part_number filter must be a string.", "part_number")
        rows = sorted(self.config.catalog.values(), key=lambda item: item.part_number)
        output = []
        for item in rows:
            if part_number is not None and item.part_number != part_number:
                continue
            output.append(self._stock_view(item))
        return {"stock": output}

    @tool
    def record_stock_receipt(
        self,
        part_number: str,
        quantity: int,
        description: Optional[str] = None,
        bin_location: Optional[str] = None,
    ) -> dict:
        """Receive inbound stock for an existing catalog part or create a new catalog part.

        Writes. Increases on_hand_qty and makes the units available for later allocation, recording a
        RECEIPT stock movement. For an existing part, description and bin_location are optional but
        must equal the stored values when supplied. For a new part number both are required.

        Args:
            part_number: Catalog part identifier; the catalog row is created when it is not present.
            quantity: Units received, an integer greater than 0.
            description: Catalog description; required for a new part, otherwise optional.
            bin_location: Local bin code; required for a new part, otherwise optional.

        Returns:
            dict: The updated stock position with part_number, description, unit, on_hand_qty, reserved_qty, available_qty and bin_location.
        """
        if not _is_text(part_number):
            return self._error("INVALID_PART_NUMBER", "part_number must be a non-empty string.", "part_number")
        if not _is_int(quantity) or quantity < 1:
            return self._error("INVALID_QUANTITY", "quantity must be an integer greater than 0.", "quantity")
        if description is not None and not isinstance(description, str):
            return self._error("INVALID_DESCRIPTION", "description must be a string.", "description")
        if bin_location is not None and not isinstance(bin_location, str):
            return self._error("INVALID_BIN", "bin_location must be a string.", "bin_location")

        now = self._now_iso()
        item = self.config.catalog.get(part_number)
        if item is None:
            if not _is_text(description):
                return self._error(
                    "MISSING_DESCRIPTION",
                    f"description is required when creating catalog part {part_number}.",
                    "description",
                )
            if not _is_text(bin_location):
                return self._error(
                    "MISSING_BIN",
                    f"bin_location is required when creating catalog part {part_number}.",
                    "bin_location",
                )
            item = PartCatalogItem(
                part_number=part_number,
                description=description,
                unit="ea",
                on_hand_qty=quantity,
                reserved_qty=0,
                available_qty=quantity,
                bin_location=bin_location,
            )
            self.config.catalog[part_number] = item
        else:
            if description is not None and description != item.description:
                return self._error(
                    "DESCRIPTION_MISMATCH",
                    f"Catalog part {part_number} already has description '{item.description}'; "
                    f"omit description or supply the stored value.",
                    "description",
                )
            if bin_location is not None and bin_location != item.bin_location:
                return self._error(
                    "BIN_MISMATCH",
                    f"Catalog part {part_number} already has bin_location '{item.bin_location}'; "
                    f"omit bin_location or supply the stored value.",
                    "bin_location",
                )
            item.on_hand_qty += quantity
            item.available_qty = item.on_hand_qty - item.reserved_qty

        self._record_movement(part_number, quantity, "RECEIPT", "RECEIPT", part_number, now)
        return self._stock_view(item)

    @tool
    def adjust_stock(self, part_number: str, quantity_delta: int) -> dict:
        """Correct a stock receipt or count error with a signed adjustment.

        Writes. Applies quantity_delta to on_hand_qty and records an ADJUSTMENT stock movement. The
        resulting on_hand_qty must stay at or above 0 and at or above the quantity reserved for
        other orders.

        Args:
            part_number: Existing catalog part to adjust, such as IMP-855-001.
            quantity_delta: Non-zero signed integer change to on_hand_qty; use -1 to remove one unit.

        Returns:
            dict: The updated stock position with part_number, description, unit, on_hand_qty, reserved_qty, available_qty and bin_location.
        """
        if not _is_text(part_number):
            return self._error("INVALID_PART_NUMBER", "part_number must be a non-empty string.", "part_number")
        if not _is_int(quantity_delta) or quantity_delta == 0:
            return self._error(
                "INVALID_DELTA", "quantity_delta must be a non-zero integer.", "quantity_delta"
            )
        item = self.config.catalog.get(part_number)
        if item is None:
            return self._error(
                "UNKNOWN_PART_NUMBER",
                f"Catalog part {part_number} does not exist; use record_stock_receipt to create it.",
                "part_number",
            )
        new_on_hand = item.on_hand_qty + quantity_delta
        if new_on_hand < 0:
            return self._error(
                "INSUFFICIENT_STOCK",
                f"Adjusting {part_number} by {quantity_delta} would leave on_hand_qty {new_on_hand}; "
                f"on_hand_qty cannot be negative.",
                "quantity_delta",
            )
        if new_on_hand < item.reserved_qty:
            return self._error(
                "INSUFFICIENT_STOCK",
                f"Adjusting {part_number} by {quantity_delta} would leave on_hand_qty {new_on_hand} "
                f"against {item.reserved_qty} reserved; release allocations first.",
                "quantity_delta",
            )
        item.on_hand_qty = new_on_hand
        item.available_qty = item.on_hand_qty - item.reserved_qty
        self._record_movement(
            part_number, quantity_delta, "ADJUSTMENT", "ADJUSTMENT", part_number, self._now_iso()
        )
        return self._stock_view(item)

    # ------------------------------------------------------------- drafts
    @tool
    def save_shipment_draft(
        self,
        part_order_id: str,
        part_order_revision: int,
        carrier: str,
        tracking_number: str,
        status: Literal["SHIPPED", "PARTIAL"],
        shipped_at: str,
        lines: List[dict],
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        base_revision: Optional[int] = None,
    ) -> dict:
        """Create or edit an unsent SHIPPED or PARTIAL shipment draft.

        Writes a local draft only: no wire record, no revision number and no stock effect. A new
        shipment must fulfil the current part-order revision and every shipped unit must already be
        reserved by allocate_part_order. A correction or reissue must name the existing shipment and
        its current revision; a non-voided correction keeps the original shipped_at. Each line must
        match an order line by line_no and part_number and its quantity_shipped plus
        quantity_backordered must equal the remaining unshipped quantity of that order line.

        Args:
            part_order_id: Part-order business ID to fulfil, such as PO-2026-0187.
            part_order_revision: Part-order revision to fulfil; the current revision for a new shipment.
            carrier: Non-empty carrier name such as UPS, FedEx or USPS.
            tracking_number: Non-empty carrier tracking string.
            status: SHIPPED when every backorder is zero, PARTIAL when a balance is backordered.
            shipped_at: Dispatch timestamp, ISO 8601 UTC ending in Z, on or after ordered_at and not later than the current time for a new shipment or reissue.
            lines: Non-empty array covering every line of the order revision exactly once, with line_no, part_number, quantity_shipped (int >= 0), quantity_backordered (int >= 0) and unit ("ea"); use 0 and 0 for a line that is not part of this dispatch.
            draft_id: Existing DRAFT to edit; omit to create a new draft.
            shipment_id: Existing shipment ID for a correction or reissue; omit or null for a new shipment.
            base_revision: Current revision of that shipment; omit or null for a new shipment.

        Returns:
            dict: The stored draft with draft_id, shipment_id, base_revision, order reference, carrier, tracking, status, shipped_at, lines, state and timestamps.
        """
        if not _is_text(part_order_id):
            return self._error(
                "INVALID_PART_ORDER_ID", "part_order_id must be a non-empty string.", "part_order_id"
            )
        if not _is_int(part_order_revision) or part_order_revision < 1:
            return self._error(
                "INVALID_REVISION", "part_order_revision must be an integer >= 1.", "part_order_revision"
            )
        if not _is_text(carrier):
            return self._error("INVALID_CARRIER", "carrier must be a non-empty string.", "carrier")
        if not _is_text(tracking_number):
            return self._error(
                "INVALID_TRACKING", "tracking_number must be a non-empty string.", "tracking_number"
            )
        if status not in ("SHIPPED", "PARTIAL"):
            return self._error(
                "INVALID_STATUS",
                "status must be SHIPPED or PARTIAL; use prepare_shipment_void for a VOIDED revision.",
                "status",
            )
        shipped_dt, ts_error = self._parse_ts(shipped_at, "shipped_at")
        if ts_error:
            return ts_error
        if shipped_dt > self._now_dt():
            return self._error(
                "FUTURE_SHIPPED_AT",
                f"shipped_at {shipped_at} is later than the current time {self._now_iso()}.",
                "shipped_at",
            )

        order_records = [
            r for r in self.config.part_orders.values() if r.part_order_id == part_order_id
        ]
        if not order_records:
            return self._error(
                "UNKNOWN_PART_ORDER",
                f"Part order {part_order_id} has not been imported.",
                "part_order_id",
            )
        order = next((r for r in order_records if r.revision == part_order_revision), None)
        if order is None:
            return self._error(
                "UNKNOWN_PART_ORDER_REVISION",
                f"Part order {part_order_id} has no stored revision {part_order_revision}.",
                "part_order_revision",
            )
        ordered_dt, ordered_error = self._parse_ts(order.ordered_at, "ordered_at")
        if ordered_error:
            return ordered_error

        draft = None
        if draft_id is not None:
            if not _is_text(draft_id):
                return self._error("INVALID_DRAFT_ID", "draft_id must be a non-empty string.", "draft_id")
            draft = self.config.shipment_drafts.get(draft_id)
            if draft is None:
                return self._error(
                    "UNKNOWN_DRAFT", f"Shipment draft {draft_id} does not exist.", "draft_id"
                )
            if draft.state != "DRAFT":
                return self._error(
                    "DRAFT_NOT_EDITABLE",
                    f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be edited.",
                    "draft_id",
                )

        current_part_order_revision = max(r.revision for r in order_records)
        if shipment_id is None:
            if base_revision is not None:
                return self._error(
                    "INVALID_BASE_REVISION",
                    "base_revision must be null for a new shipment.",
                    "base_revision",
                )
            if part_order_revision != current_part_order_revision:
                return self._error(
                    "STALE_ORDER_REVISION",
                    f"A new shipment must fulfil the current part order revision "
                    f"{current_part_order_revision} of {part_order_id}.",
                    "part_order_revision",
                )
            if shipped_dt < ordered_dt:
                return self._error(
                    "SHIPPED_BEFORE_ORDER",
                    f"shipped_at {shipped_at} is earlier than ordered_at {order.ordered_at}.",
                    "shipped_at",
                )
        else:
            if not _is_text(shipment_id):
                return self._error(
                    "INVALID_SHIPMENT_ID", "shipment_id must be a non-empty string or null.", "shipment_id"
                )
            shipment_records = [
                r for r in self.config.shipments.values() if r.shipment_id == shipment_id
            ]
            if not shipment_records:
                return self._error(
                    "UNKNOWN_SHIPMENT", f"Shipment {shipment_id} does not exist.", "shipment_id"
                )
            current_shipment = max(shipment_records, key=lambda r: r.revision)
            if not _is_int(base_revision) or base_revision != current_shipment.revision:
                return self._error(
                    "STALE_BASE_REVISION",
                    f"base_revision must equal the current revision "
                    f"{current_shipment.revision} of shipment {shipment_id}.",
                    "base_revision",
                )
            if (
                part_order_id != current_shipment.part_order_id
                or part_order_revision != current_shipment.part_order_revision
            ):
                return self._error(
                    "IMMUTABLE_REFERENCE",
                    f"Shipment {shipment_id} fulfils part order {current_shipment.part_order_id} "
                    f"revision {current_shipment.part_order_revision}; that reference stays fixed, so a "
                    f"different part order needs a new shipment_id.",
                    "part_order_id",
                )
            if current_shipment.status == "VOIDED":
                if shipped_dt < ordered_dt:
                    return self._error(
                        "SHIPPED_BEFORE_ORDER",
                        f"shipped_at {shipped_at} is earlier than ordered_at {order.ordered_at}.",
                        "shipped_at",
                    )
            else:
                current_shipped_dt, current_shipped_error = self._parse_ts(
                    current_shipment.shipped_at, "shipped_at"
                )
                if current_shipped_error:
                    return current_shipped_error
                if shipped_dt != current_shipped_dt:
                    return self._error(
                        "CORRECTION_SHIPPED_AT",
                        f"A non-voided correction keeps the original shipped_at "
                        f"{current_shipment.shipped_at}; export a VOIDED revision first to correct the "
                        f"dispatch time.",
                        "shipped_at",
                    )

        parsed_lines, lines_error = self._validate_shipment_lines(
            order, status, lines, exclude_shipment_id=shipment_id
        )
        if lines_error:
            return lines_error

        if shipment_id is None:
            for line in parsed_lines:
                if line.quantity_shipped <= 0:
                    continue
                covered = sum(
                    allocation.quantity_allocated
                    for allocation in self.config.stock_allocations.values()
                    if allocation.status == "ACTIVE"
                    and allocation.part_order_id == part_order_id
                    and allocation.part_order_revision == part_order_revision
                    and allocation.line_no == line.line_no
                    and allocation.part_number == line.part_number
                )
                if covered < line.quantity_shipped:
                    return self._error(
                        "UNALLOCATED_STOCK",
                        f"Line {line.line_no} ({line.part_number}) ships {line.quantity_shipped} unit(s) "
                        f"but only {covered} are reserved for part order {part_order_id} revision "
                        f"{part_order_revision}; run allocate_part_order first.",
                        "lines",
                    )

        now = self._now_iso()
        if draft is None:
            draft = ShipmentDraft(
                draft_id=self._next_draft_id(),
                created_at=now,
                updated_at=now,
            )
            self.config.shipment_drafts[draft.draft_id] = draft

        draft.shipment_id = shipment_id
        draft.base_revision = base_revision
        draft.part_order_id = part_order_id
        draft.part_order_revision = part_order_revision
        draft.carrier = carrier
        draft.tracking_number = tracking_number
        draft.status = status
        draft.shipped_at = shipped_at
        draft.lines = parsed_lines
        draft.state = "DRAFT"
        draft.updated_at = now
        return self._draft_view(draft)

    @tool
    def prepare_shipment_void(self, shipment_id: str, base_revision: int) -> dict:
        """Prepare an unsent terminal VOIDED revision draft for an exported shipment.

        Writes a local draft only; exported revisions and stock are unchanged until the draft is
        exported. The draft carries the current revision's carrier, tracking, shipped_at and lines for
        audit. A shipment whose current revision is already VOIDED, or which already has an open void
        draft for that revision, is refused.

        Args:
            shipment_id: Exported shipment business ID to void, such as SHP-2026-0331.
            base_revision: Current revision of that shipment being voided; stale values are refused.

        Returns:
            dict: The stored draft with its draft_id, shipment_id, base_revision, copied content, status VOIDED, state and timestamps, ready for export_shipment_confirmation.
        """
        if not _is_text(shipment_id):
            return self._error(
                "INVALID_SHIPMENT_ID", "shipment_id must be a non-empty string.", "shipment_id"
            )
        if not _is_int(base_revision) or base_revision < 1:
            return self._error(
                "INVALID_BASE_REVISION", "base_revision must be an integer >= 1.", "base_revision"
            )
        records = [r for r in self.config.shipments.values() if r.shipment_id == shipment_id]
        if not records:
            return self._error("UNKNOWN_SHIPMENT", f"Shipment {shipment_id} does not exist.", "shipment_id")
        current = max(records, key=lambda r: r.revision)
        if base_revision != current.revision:
            return self._error(
                "STALE_BASE_REVISION",
                f"base_revision must equal the current revision {current.revision} of shipment {shipment_id}.",
                "base_revision",
            )
        if current.status == "VOIDED":
            return self._error(
                "ALREADY_VOIDED",
                f"Shipment {shipment_id} revision {current.revision} is already VOIDED; a reissue is saved "
                f"as a SHIPPED or PARTIAL draft instead.",
                "base_revision",
            )
        for draft in self.config.shipment_drafts.values():
            if (
                draft.state == "DRAFT"
                and draft.shipment_id == shipment_id
                and draft.base_revision == current.revision
            ):
                return self._error(
                    "DRAFT_EXISTS",
                    f"Shipment draft {draft.draft_id} already covers revision {current.revision} of "
                    f"shipment {shipment_id}; export or discard it first.",
                    "shipment_id",
                )
        now = self._now_iso()
        draft = ShipmentDraft(
            draft_id=self._next_draft_id(),
            shipment_id=shipment_id,
            base_revision=current.revision,
            part_order_id=current.part_order_id,
            part_order_revision=current.part_order_revision,
            carrier=current.carrier,
            tracking_number=current.tracking_number,
            status="VOIDED",
            shipped_at=current.shipped_at,
            lines=[ShipmentLine(**line.model_dump()) for line in current.lines],
            state="DRAFT",
            created_at=now,
            updated_at=now,
        )
        self.config.shipment_drafts[draft.draft_id] = draft
        return self._draft_view(draft)

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Discard an unsent shipment draft without creating a wire revision.

        Writes. The draft becomes DISCARDED; exported shipments, allocations and stock are unchanged.
        Drafts hold no reservation of their own, so use release_stock_allocation when an order
        reservation will not be shipped. An already EXPORTED or DISCARDED draft is refused.

        Args:
            draft_id: Draft to discard; it must currently be in DRAFT state.

        Returns:
            dict: {"draft_id", "state"} confirming the draft is DISCARDED.
        """
        if not _is_text(draft_id):
            return self._error("INVALID_DRAFT_ID", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            return self._error("UNKNOWN_DRAFT", f"Shipment draft {draft_id} does not exist.", "draft_id")
        if draft.state != "DRAFT":
            return self._error(
                "DRAFT_NOT_DISCARDABLE",
                f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be discarded.",
                "draft_id",
            )
        draft.state = "DISCARDED"
        draft.updated_at = self._now_iso()
        return {"draft_id": draft.draft_id, "state": draft.state}

    @tool
    def list_shipment_drafts(
        self,
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """List local shipment drafts, including exported and discarded history.

        Read-only. Filters are combined with AND. Drafts never reach Tidewater until
        export_shipment_confirmation turns one into a wire revision.

        Args:
            draft_id: Filter by exact draft ID such as DRF-2026-0001.
            shipment_id: Filter by shipment business ID.
            part_order_id: Filter by part-order business ID.
            state: Filter by draft state: DRAFT, EXPORTED or DISCARDED.

        Returns:
            dict: {"drafts": [...]} with every draft field including state and timestamps; an empty list when nothing matches.
        """
        for name, value in (
            ("draft_id", draft_id),
            ("shipment_id", shipment_id),
            ("part_order_id", part_order_id),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("INVALID_FILTER", f"{name} filter must be a string.", name)
        if state is not None and state not in ("DRAFT", "EXPORTED", "DISCARDED"):
            return self._error(
                "INVALID_FILTER",
                "state must be DRAFT, EXPORTED or DISCARDED.",
                "state",
            )
        output = []
        for draft in sorted(
            self.config.shipment_drafts.values(), key=lambda d: (d.created_at, d.draft_id)
        ):
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if shipment_id is not None and draft.shipment_id != shipment_id:
                continue
            if part_order_id is not None and draft.part_order_id != part_order_id:
                continue
            if state is not None and draft.state != state:
                continue
            output.append(self._draft_view(draft))
        return {"drafts": output}

    # ---------------------------------------------------------- shipments
    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Export a shipment draft to Tidewater as the next immutable shipment revision.

        The fixed producing edge. A new shipment gets a fresh SHP-YYYY-#### id at revision 1 and
        commits its stock effect: reserved units are released and on_hand_qty drops by
        quantity_shipped. A non-voided correction writes the next revision and adjusts stock by the
        difference from the prior current revision while keeping the original shipped_at. A VOIDED
        draft writes a terminal revision, returns the shipped units to stock, and may be followed by
        a reissue under the same shipment_id. Refusals write no wire, no stock and no draft change.

        Args:
            draft_id: DRAFT to export, such as DRF-2026-0001; it is consumed and marked EXPORTED.

        Returns:
            dict: The exact shipment wire object with shipment_id, revision, previous_revision, part_order_id, part_order_revision, carrier, tracking_number, status, shipped_at and lines.
        """
        if not _is_text(draft_id):
            return self._error("INVALID_DRAFT_ID", "draft_id must be a non-empty string.", "draft_id")
        draft = self.config.shipment_drafts.get(draft_id)
        if draft is None:
            return self._error("UNKNOWN_DRAFT", f"Shipment draft {draft_id} does not exist.", "draft_id")
        if draft.state != "DRAFT":
            return self._error(
                "DRAFT_NOT_EXPORTABLE",
                f"Shipment draft {draft_id} is {draft.state}; only a DRAFT can be exported.",
                "draft_id",
            )

        now_dt = self._now_dt()
        now = self._now_iso()

        order_records = [
            r for r in self.config.part_orders.values() if r.part_order_id == draft.part_order_id
        ]
        if not order_records:
            return self._error(
                "UNKNOWN_PART_ORDER",
                f"Part order {draft.part_order_id} has not been imported.",
                "part_order_id",
            )
        order = next((r for r in order_records if r.revision == draft.part_order_revision), None)
        if order is None:
            return self._error(
                "UNKNOWN_PART_ORDER_REVISION",
                f"Part order {draft.part_order_id} has no stored revision {draft.part_order_revision}.",
                "part_order_revision",
            )

        catalog_deltas: Dict[str, int] = {}
        movements = []
        releases = []
        shipment_sequence = None
        part_order_id = draft.part_order_id
        part_order_revision = draft.part_order_revision
        carrier = draft.carrier
        tracking_number = draft.tracking_number
        wire_status = draft.status
        shipped_at = draft.shipped_at
        lines = [ShipmentLine(**line.model_dump()) for line in draft.lines]

        if draft.shipment_id is None:
            current_order_revision = max(r.revision for r in order_records)
            if part_order_revision != current_order_revision:
                return self._error(
                    "STALE_ORDER_REVISION",
                    f"A new shipment must fulfil the current part order revision "
                    f"{current_order_revision} of {part_order_id}, not revision {part_order_revision}.",
                    "part_order_revision",
                )
            if wire_status not in ("SHIPPED", "PARTIAL"):
                return self._error(
                    "INVALID_STATUS", "A new shipment must be SHIPPED or PARTIAL.", "status"
                )
            validated, lines_error = self._validate_shipment_lines(
                order, wire_status, [line.model_dump() for line in lines], None
            )
            if lines_error:
                return lines_error
            lines = validated
            for line in lines:
                if line.quantity_shipped <= 0:
                    continue
                covered = sum(
                    allocation.quantity_allocated
                    for allocation in self.config.stock_allocations.values()
                    if allocation.status == "ACTIVE"
                    and allocation.part_order_id == part_order_id
                    and allocation.part_order_revision == part_order_revision
                    and allocation.line_no == line.line_no
                    and allocation.part_number == line.part_number
                )
                if covered < line.quantity_shipped:
                    return self._error(
                        "UNALLOCATED_STOCK",
                        f"Line {line.line_no} ({line.part_number}) ships {line.quantity_shipped} unit(s) "
                        f"but only {covered} are reserved for part order {part_order_id} revision "
                        f"{part_order_revision}; run allocate_part_order first.",
                        "lines",
                    )
            ordered_dt, ordered_error = self._parse_ts(order.ordered_at, "ordered_at")
            if ordered_error:
                return ordered_error
            shipped_dt, ts_error = self._parse_ts(shipped_at, "shipped_at")
            if ts_error:
                return ts_error
            if shipped_dt < ordered_dt:
                return self._error(
                    "SHIPPED_BEFORE_ORDER",
                    f"shipped_at {shipped_at} is earlier than ordered_at {order.ordered_at}.",
                    "shipped_at",
                )
            if shipped_dt > now_dt:
                return self._error(
                    "FUTURE_SHIPPED_AT",
                    f"shipped_at {shipped_at} is later than the current time {now}.", "shipped_at"
                )
            for line in lines:
                if line.quantity_shipped > 0:
                    catalog_deltas[line.part_number] = (
                        catalog_deltas.get(line.part_number, 0) - line.quantity_shipped
                    )
                    movements.append((line.part_number, -line.quantity_shipped, "SHIPMENT"))
            used_lines = {line.line_no for line in lines}
            releases = [
                allocation
                for allocation in self.config.stock_allocations.values()
                if allocation.status == "ACTIVE"
                and allocation.part_order_id == part_order_id
                and allocation.part_order_revision == part_order_revision
                and allocation.line_no in used_lines
            ]
            shipment_id, shipment_sequence = self._allocate_shipment_id()
            new_revision = 1
            previous_revision = None
        else:
            shipment_records = [
                r for r in self.config.shipments.values() if r.shipment_id == draft.shipment_id
            ]
            if not shipment_records:
                return self._error(
                    "UNKNOWN_SHIPMENT",
                    f"Shipment {draft.shipment_id} does not exist.",
                    "shipment_id",
                )
            current = max(shipment_records, key=lambda r: r.revision)
            if draft.base_revision != current.revision:
                return self._error(
                    "STALE_BASE_REVISION",
                    f"Draft {draft_id} was prepared against revision {draft.base_revision} but shipment "
                    f"{current.shipment_id} is at revision {current.revision}.",
                    "base_revision",
                )
            if (
                part_order_id != current.part_order_id
                or part_order_revision != current.part_order_revision
            ):
                return self._error(
                    "IMMUTABLE_REFERENCE",
                    f"Shipment {current.shipment_id} fulfils part order {current.part_order_id} revision "
                    f"{current.part_order_revision}; that reference stays fixed across revisions.",
                    "part_order_id",
                )
            shipment_id = current.shipment_id
            new_revision = current.revision + 1
            previous_revision = current.revision

            if wire_status == "VOIDED":
                if current.status == "VOIDED":
                    return self._error(
                        "ALREADY_VOIDED",
                        f"Shipment {shipment_id} revision {current.revision} is already VOIDED.",
                        "status",
                    )
                carrier = current.carrier
                tracking_number = current.tracking_number
                shipped_at = current.shipped_at
                lines = [ShipmentLine(**line.model_dump()) for line in current.lines]
                for line in lines:
                    if line.quantity_shipped > 0:
                        catalog_deltas[line.part_number] = (
                            catalog_deltas.get(line.part_number, 0) + line.quantity_shipped
                        )
                        movements.append(
                            (line.part_number, line.quantity_shipped, "SHIPMENT_VOID")
                        )
            else:
                if wire_status not in ("SHIPPED", "PARTIAL"):
                    return self._error(
                        "INVALID_STATUS", "status must be SHIPPED, PARTIAL or VOIDED.", "status"
                    )
                validated, lines_error = self._validate_shipment_lines(
                    order,
                    wire_status,
                    [line.model_dump() for line in lines],
                    exclude_shipment_id=shipment_id,
                )
                if lines_error:
                    return lines_error
                lines = validated
                shipped_dt, ts_error = self._parse_ts(shipped_at, "shipped_at")
                if ts_error:
                    return ts_error
                ordered_dt, ordered_error = self._parse_ts(order.ordered_at, "ordered_at")
                if ordered_error:
                    return ordered_error
                if current.status == "VOIDED":
                    if shipped_dt < ordered_dt:
                        return self._error(
                            "SHIPPED_BEFORE_ORDER",
                            f"shipped_at {shipped_at} is earlier than ordered_at {order.ordered_at}.",
                            "shipped_at",
                        )
                    if shipped_dt > now_dt:
                        return self._error(
                            "FUTURE_SHIPPED_AT",
                            f"shipped_at {shipped_at} is later than the current time {now}.",
                            "shipped_at",
                        )
                    for line in lines:
                        if line.quantity_shipped > 0:
                            catalog_deltas[line.part_number] = (
                                catalog_deltas.get(line.part_number, 0) - line.quantity_shipped
                            )
                            movements.append((line.part_number, -line.quantity_shipped, "SHIPMENT"))
                else:
                    current_shipped_dt, current_shipped_error = self._parse_ts(
                        current.shipped_at, "shipped_at"
                    )
                    if current_shipped_error:
                        return current_shipped_error
                    if shipped_dt != current_shipped_dt:
                        return self._error(
                            "CORRECTION_SHIPPED_AT",
                            f"A non-voided correction keeps the original shipped_at "
                            f"{current.shipped_at}; export a VOIDED revision first to correct the dispatch "
                            f"time.",
                            "shipped_at",
                        )
                    previous_by_line = {line.line_no: line.quantity_shipped for line in current.lines}
                    new_by_line = {line.line_no: line.quantity_shipped for line in lines}
                    part_by_line = {line.line_no: line.part_number for line in lines}
                    for line in current.lines:
                        part_by_line.setdefault(line.line_no, line.part_number)
                    for line_no in sorted(set(previous_by_line) | set(new_by_line)):
                        delta = new_by_line.get(line_no, 0) - previous_by_line.get(line_no, 0)
                        if delta == 0:
                            continue
                        part_number = part_by_line[line_no]
                        # The prior current revision already removed its own shipped quantities from
                        # on_hand_qty, so the net effect is minus the newly shipped quantities.
                        catalog_deltas[part_number] = catalog_deltas.get(part_number, 0) - delta
                        movements.append((part_number, -delta, "SHIPMENT"))

        final_on_hand = {pn: item.on_hand_qty for pn, item in self.config.catalog.items()}
        final_reserved = {pn: item.reserved_qty for pn, item in self.config.catalog.items()}
        for allocation in releases:
            final_reserved[allocation.part_number] = final_reserved.get(
                allocation.part_number, 0
            ) - allocation.quantity_allocated
        for part_number, delta in sorted(catalog_deltas.items()):
            if part_number not in final_on_hand:
                return self._error(
                    "UNKNOWN_PART_NUMBER",
                    f"Part {part_number} is not in the catalog; receive it before shipping it.",
                    "lines",
                )
            final_on_hand[part_number] += delta
        for part_number, quantity in final_on_hand.items():
            if quantity < 0:
                return self._error(
                    "INSUFFICIENT_STOCK",
                    f"Part {part_number} would drop to {quantity} on hand; receive or adjust stock first.",
                    "lines",
                )
            if quantity < final_reserved.get(part_number, 0):
                return self._error(
                    "INSUFFICIENT_STOCK",
                    f"Part {part_number} would leave {quantity} on hand against "
                    f"{final_reserved.get(part_number, 0)} reserved for other orders.",
                    "lines",
                )

        if shipment_sequence is not None:
            self.config.shipment_seq = shipment_sequence
        record = ShipmentConfirmationVersion(
            record_key=f"{shipment_id}#r{new_revision}",
            shipment_id=shipment_id,
            revision=new_revision,
            previous_revision=previous_revision,
            part_order_id=part_order_id,
            part_order_revision=part_order_revision,
            carrier=carrier,
            tracking_number=tracking_number,
            status=wire_status,
            shipped_at=shipped_at,
            lines=lines,
            exported_at=now,
            is_current=True,
            superseded_by_revision=None,
        )
        prior_current = None
        if previous_revision is not None:
            for existing in self.config.shipments.values():
                if existing.shipment_id == shipment_id and existing.revision == previous_revision:
                    prior_current = existing
                    break
        if prior_current is not None:
            prior_current.is_current = False
            prior_current.superseded_by_revision = new_revision
        self.config.shipments[record.record_key] = record

        for part_number, quantity in final_on_hand.items():
            item = self.config.catalog.get(part_number)
            if item is not None:
                item.on_hand_qty = quantity
                item.reserved_qty = final_reserved.get(part_number, 0)
                item.available_qty = item.on_hand_qty - item.reserved_qty

        for allocation in releases:
            allocation.status = "RELEASED"
            allocation.updated_at = now

        for part_number, delta, reason in movements:
            self._record_movement(
                part_number, delta, reason, "SHIPMENT", shipment_id, now
            )

        draft.state = "EXPORTED"
        draft.shipment_id = shipment_id
        draft.base_revision = previous_revision
        draft.part_order_id = part_order_id
        draft.part_order_revision = part_order_revision
        draft.carrier = carrier
        draft.tracking_number = tracking_number
        draft.status = wire_status
        draft.shipped_at = shipped_at
        draft.lines = [ShipmentLine(**line.model_dump()) for line in lines]
        draft.updated_at = now

        self._refresh_shipments(shipment_id)
        self._refresh_part_orders(part_order_id)
        return self._shipment_wire(record)

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "PARTIAL", "VOIDED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported shipment revisions with exact wire values and supersession history.

        Read-only. Filters are combined with AND. Voided, corrected and superseded revisions stay
        readable; only the highest revision held for each shipment_id is current, and only current
        non-voided revisions count toward order fulfillment.

        Args:
            shipment_id: Filter by exact shipment business ID such as SHP-2026-0331.
            part_order_id: Filter by part-order business ID.
            status: Filter by shipment status: SHIPPED, PARTIAL or VOIDED.
            current_only: When true, return only the highest revision held for each shipment_id. Defaults to false.

        Returns:
            dict: {"shipments": [...]} with every wire field plus exported_at, is_current and superseded_by_revision; an empty list when nothing matches.
        """
        if shipment_id is not None and not isinstance(shipment_id, str):
            return self._error("INVALID_FILTER", "shipment_id filter must be a string.", "shipment_id")
        if part_order_id is not None and not isinstance(part_order_id, str):
            return self._error("INVALID_FILTER", "part_order_id filter must be a string.", "part_order_id")
        if status is not None and status not in ("SHIPPED", "PARTIAL", "VOIDED"):
            return self._error(
                "INVALID_FILTER", "status must be SHIPPED, PARTIAL or VOIDED.", "status"
            )
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return self._error("INVALID_FILTER", "current_only must be a boolean.", "current_only")

        tops = self._shipment_tops()
        records = sorted(
            self.config.shipments.values(), key=lambda r: (r.shipment_id, r.revision)
        )
        output = []
        for record in records:
            if shipment_id is not None and record.shipment_id != shipment_id:
                continue
            if part_order_id is not None and record.part_order_id != part_order_id:
                continue
            if status is not None and record.status != status:
                continue
            if current_only and record.revision != tops.get(record.shipment_id):
                continue
            output.append(self._shipment_view(record))
        return {"shipments": output}


TOOL_CLASS = MeridianMarineParts
