"""ValveWorksSupply: backflow-parts counter state module for the BWD-CC-2026 cycle."""

import re
from datetime import date, datetime, timezone
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field
from zoneinfo import ZoneInfo

from src.utils.decorator import tool

_LOCAL_TZ = ZoneInfo("America/New_York")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_PART_ORDER_WIRE_KEYS = (
    "part_order_id",
    "part_order_version",
    "repair_work_order_id",
    "repair_work_order_version",
    "part_number",
    "description",
    "quantity",
    "unit",
    "requested_ship_date",
    "status",
)

_SHIPMENT_WIRE_KEYS = (
    "shipment_id",
    "shipment_version",
    "part_order_id",
    "part_order_version",
    "part_number",
    "quantity_shipped",
    "unit",
    "carrier",
    "tracking_number",
    "ship_date",
    "estimated_delivery_date",
    "status",
)


# ---------------------------------------------------------------- helpers


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _parse_date(value) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _reservation_key(part_order_id: str, part_order_version: int) -> str:
    return f"{part_order_id}#{part_order_version}"


def _shipment_key(shipment_id: str, shipment_version: int) -> str:
    return f"{shipment_id}#{shipment_version}"


def _order_key(part_order_id: str, part_order_version: int) -> str:
    return f"{part_order_id}#{part_order_version}"


def _shipment_wire(shipment: "ShipmentConfirmationVersion") -> dict:
    dumped = shipment.model_dump()
    return {key: dumped[key] for key in _SHIPMENT_WIRE_KEYS}


# ---------------------------------------------------------------- schema


class PartCatalogItem(BaseModel):
    part_number: str = Field(default="", description="Unique stocked-part identifier; the shared row is RV-2-RPZ.")
    description: str = Field(default="", description="Display description of the stocked part.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; parts are counted in whole each.")


class StockPosition(BaseModel):
    part_number: str = Field(default="", description="Catalog part this balance belongs to.")
    quantity_on_hand: int = Field(default=0, ge=0, description="Physical stock in integer each; reduced only on shipment export.")
    quantity_reserved: int = Field(default=0, ge=0, description="Sum of ACTIVE reservation quantities in integer each.")


class StockReservation(BaseModel):
    part_order_id: str = Field(default="", description="Source part-order business ID this reservation belongs to.")
    part_order_version: int = Field(default=1, ge=1, description="Source part-order integer version; with the ID this is the reservation identity.")
    part_number: str = Field(default="", description="Stocked part reserved; must match the cited part order.")
    quantity: int = Field(default=1, ge=1, description="Reserved integer each.")
    status: Literal["ACTIVE", "RELEASED", "CONSUMED"] = Field(
        default="ACTIVE", description="ACTIVE while allocated, RELEASED after release, CONSUMED after shipment export."
    )


class ReceivedPartOrderVersion(BaseModel):
    part_order_id: str = Field(default="", description="SummitPlumbing part-order business ID from the wire.")
    part_order_version: int = Field(default=1, ge=1, description="Integer wire version starting at 1; higher versions are corrections.")
    repair_work_order_id: str = Field(default="", description="Source repair-work-order ID exactly as received; not validated.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Source repair-work-order integer version exactly as received.")
    part_number: str = Field(default="", description="Part identifier from the wire; must exist in the local catalog.")
    description: str = Field(default="", description="Description exactly as received; stored verbatim.")
    quantity: int = Field(default=1, ge=1, description="Ordered quantity in integer each.")
    unit: Literal["each"] = Field(default="each", description="Wire unit of measure; always each.")
    requested_ship_date: str = Field(default="", description="Requested ship date YYYY-MM-DD in America/New_York; not a hard deadline.")
    status: Literal["ORDERED", "VOID"] = Field(default="ORDERED", description="Wire status: ORDERED for a live order, VOID for a retirement version.")
    version_state: Literal["CURRENT", "SUPERSEDED", "VOID"] = Field(
        default="CURRENT", description="Local currentness of this stored version."
    )
    dispatch_status: Literal["OPEN", "SHIPPED", "CLOSED"] = Field(
        default="OPEN", description="Local fulfillment lock: OPEN can reserve or ship, SHIPPED already dispatched, CLOSED cannot authorize another shipment."
    )
    received_at: str = Field(default="", description="Local receipt timestamp in ISO 8601 UTC.")
    supersedes_part_order_version: Optional[int] = Field(
        default=None, description="Prior current version replaced by this version, or null for the first version."
    )


class ShipmentConfirmationVersion(BaseModel):
    shipment_id: str = Field(default="", description="Shipment-confirmation business ID supplied by the clerk.")
    shipment_version: int = Field(default=1, ge=1, description="Integer wire version starting at 1 and increasing by one per correction or void.")
    part_order_id: str = Field(default="", description="Part-order business ID cited by this shipment.")
    part_order_version: int = Field(default=1, ge=1, description="Cited part-order integer version.")
    part_number: str = Field(default="", description="Part number derived from the cited part order.")
    quantity_shipped: int = Field(default=1, ge=1, description="Integer each derived from the cited part order's full ordered quantity.")
    unit: Literal["each"] = Field(default="each", description="Wire unit of measure; always each.")
    carrier: str = Field(default="", description="Non-empty carrier display string supplied by the clerk.")
    tracking_number: str = Field(default="", description="Non-empty tracking string supplied by the clerk.")
    ship_date: str = Field(default="", description="Actual dispatch date YYYY-MM-DD in America/New_York; never in the future.")
    estimated_delivery_date: str = Field(default="", description="Carrier estimate YYYY-MM-DD; on or after ship_date.")
    status: Literal["SHIPPED", "SUPERSEDED", "VOID"] = Field(
        default="SHIPPED", description="Wire status: SHIPPED for a current dispatch, SUPERSEDED for a replaced version, VOID for a retirement."
    )
    replaces_shipment_version: Optional[int] = Field(
        default=None, description="Prior current shipment version replaced by this correction or void, or null for version 1."
    )
    exported_at: str = Field(default="", description="Local export timestamp in ISO 8601 UTC.")
    stock_restored: bool = Field(
        default=False, description="True only when a VOID with goods_not_dispatched true returned stock to inventory."
    )


def _default_catalog() -> Dict[str, PartCatalogItem]:
    row = PartCatalogItem(part_number="RV-2-RPZ", description="2-inch RPZ relief valve cartridge", unit="each")
    return {row.part_number: row}


def _default_stock() -> Dict[str, StockPosition]:
    row = StockPosition(part_number="RV-2-RPZ", quantity_on_hand=5, quantity_reserved=0)
    return {row.part_number: row}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00", description="Current instant in ISO 8601 UTC; read for every timestamp the tools stamp."
    )
    part_catalog: Dict[str, PartCatalogItem] = Field(
        default_factory=_default_catalog, description="Local stocked-part reference rows keyed by part_number."
    )
    stock_positions: Dict[str, StockPosition] = Field(
        default_factory=_default_stock, description="Integer inventory balances keyed by part_number."
    )
    stock_reservations: Dict[str, StockReservation] = Field(
        default_factory=dict, description="One reservation per part-order version, keyed as part_order_id#part_order_version."
    )
    received_part_orders: Dict[str, ReceivedPartOrderVersion] = Field(
        default_factory=dict, description="Immutable received part-order versions keyed as part_order_id#part_order_version."
    )
    shipments: Dict[str, ShipmentConfirmationVersion] = Field(
        default_factory=dict, description="Exported shipment-confirmation versions keyed as shipment_id#shipment_version."
    )


DATABASE_SCHEMA = [
    PartCatalogItem,
    StockPosition,
    StockReservation,
    ReceivedPartOrderVersion,
    ShipmentConfirmationVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/part_catalog", "/stock_positions"],
    "advance": [],
    "protected": ["/current_time", "/stock_reservations", "/received_part_orders", "/shipments"],
    "collections": {
        "/part_catalog": {"key": "part_number"},
        "/stock_positions": {"key": "part_number"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check catalog/stock/reservation links for Seed and Advance writes."""
    catalog = after.get("part_catalog") or {}
    orders = after.get("received_part_orders") or {}
    positions = after.get("stock_positions") or {}
    reservations = after.get("stock_reservations") or {}

    if mode == "seed":
        for key, item in catalog.items():
            if item.get("part_number") != key:
                raise ValueError(
                    f"part_catalog row {key} stores part_number {item.get('part_number')!r}; "
                    f"store the row under its own part_number {item.get('part_number')!r}"
                )

    for key, pos in positions.items():
        part_number = pos.get("part_number")
        if part_number != key or part_number not in catalog:
            raise ValueError(
                f"stock_positions row {key} references part_number {part_number!r}; "
                f"it must be a catalog part stored under its own part_number"
            )
        if int(pos.get("quantity_on_hand", 0)) < 0 or int(pos.get("quantity_reserved", 0)) < 0:
            raise ValueError(
                f"stock_positions row {key} stores quantity_on_hand {pos.get('quantity_on_hand')} and "
                f"quantity_reserved {pos.get('quantity_reserved')}; both must be 0 or more"
            )

    for part_number in catalog:
        if part_number not in positions:
            raise ValueError(
                f"part_catalog row {part_number} has no stock_positions row; "
                f"add one with quantity_on_hand and quantity_reserved"
            )

    active: Dict[str, int] = {}
    for key, res in reservations.items():
        part_number = res.get("part_number")
        if part_number not in catalog:
            raise ValueError(f"stock_reservations row {key} references unknown part_number {part_number!r}")
        ref = _reservation_key(res.get("part_order_id", ""), res.get("part_order_version", 0))
        if ref not in orders:
            raise ValueError(
                f"stock_reservations row {key} references part order {ref} that is not stored in received_part_orders"
            )
        if res.get("status") == "ACTIVE":
            active[part_number] = active.get(part_number, 0) + int(res.get("quantity", 0))

    for key, pos in positions.items():
        total = active.get(pos.get("part_number"), 0)
        if int(pos.get("quantity_reserved", 0)) != total:
            raise ValueError(
                f"stock_positions row {key} stores quantity_reserved {pos.get('quantity_reserved')}; "
                f"the ACTIVE reservation total for that part is {total}"
            )


# ---------------------------------------------------------------- tools


class ValveWorksSupply:
    """Backflow parts counter: imports part orders, reserves stock, exports shipment confirmations."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------ internal

    def _local_today(self) -> date:
        raw = self.config.current_time
        if not isinstance(raw, str) or raw.strip() == "":
            raw = "2026-09-14T13:00:00+00:00"
        try:
            moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            moment = datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(_LOCAL_TZ).date()

    def _order_versions(self, part_order_id: str):
        return [
            row for row in self.config.received_part_orders.values() if row.part_order_id == part_order_id
        ]

    def _order_version(self, part_order_id: str, part_order_version: int) -> Optional[ReceivedPartOrderVersion]:
        return self.config.received_part_orders.get(_order_key(part_order_id, part_order_version))

    def _current_order(self, part_order_id: str) -> Optional[ReceivedPartOrderVersion]:
        rows = self._order_versions(part_order_id)
        if not rows:
            return None
        newest = max(rows, key=lambda row: row.part_order_version)
        return newest if newest.version_state == "CURRENT" else None

    def _shipment_versions(self, shipment_id: str):
        return [row for row in self.config.shipments.values() if row.shipment_id == shipment_id]

    def _current_shipment(self, shipment_id: str) -> Optional[ShipmentConfirmationVersion]:
        rows = self._shipment_versions(shipment_id)
        if not rows:
            return None
        newest = max(rows, key=lambda row: row.shipment_version)
        return newest if newest.status == "SHIPPED" else None

    def _reserved_totals(self) -> Dict[str, int]:
        totals: Dict[str, int] = {}
        for res in self.config.stock_reservations.values():
            if res.status == "ACTIVE":
                totals[res.part_number] = totals.get(res.part_number, 0) + res.quantity
        return totals

    def _sync_reserved(self) -> None:
        totals = self._reserved_totals()
        for part_number, position in list(self.config.stock_positions.items()):
            self.config.stock_positions[part_number] = StockPosition(
                **{**position.model_dump(), "quantity_reserved": totals.get(part_number, 0)}
            )

    def _stock_view(self, part_number: str) -> dict:
        position = self.config.stock_positions.get(part_number)
        on_hand = position.quantity_on_hand if position is not None else 0
        reserved = position.quantity_reserved if position is not None else 0
        return {
            "part_number": part_number,
            "quantity_on_hand": on_hand,
            "quantity_reserved": reserved,
            "quantity_available": on_hand - reserved,
        }

    # ------------------------------------------------------------ handoff receiver

    @tool
    def import_part_order(
        self,
        part_order_id: str,
        part_order_version: int,
        repair_work_order_id: str,
        repair_work_order_version: int,
        part_number: str,
        description: str,
        quantity: int,
        unit: str,
        requested_ship_date: str,
        status: str,
    ) -> dict:
        """Receive one SummitPlumbing part-order wire version and keep every wire value.

        The part-order handoff payload is flat, so each top-level payload key is a parameter.
        A higher non-VOID version supersedes the prior current version, releases its active
        reservation and inherits its dispatch lock; a VOID version retires the part-order ID.

        Args:
            part_order_id: SummitPlumbing part-order business ID from the wire; public lookup key.
            part_order_version: Integer wire version starting at 1; higher versions are corrections.
            repair_work_order_id: Source repair-work-order ID exactly as received; not validated elsewhere.
            repair_work_order_version: Source repair-work-order integer version exactly as received.
            part_number: Part identifier that must exist in the local catalog; RV-2-RPZ is the shared row.
            description: Description exactly as received; stored verbatim.
            quantity: Positive integer each.
            unit: Must be the literal each.
            requested_ship_date: Requested ship date YYYY-MM-DD in America/New_York.
            status: ORDERED for a live order or VOID for a retirement version.

        Returns:
            The stored version with version_state, dispatch_status, received_at and
            supersedes_part_order_version, or an error object with a code such as
            DUPLICATE_IMPORT, VERSION_CONFLICT, NON_CURRENT_PART_ORDER or TERMINAL_PART_ORDER.
        """
        if not _is_text(part_order_id):
            return _error("INVALID_ARGUMENT", "part_order_id must be a non-empty string", "part_order_id")
        if not _is_int(part_order_version) or part_order_version < 1:
            return _error("INVALID_ARGUMENT", "part_order_version must be an integer of 1 or more", "part_order_version")
        if not _is_text(repair_work_order_id):
            return _error("INVALID_ARGUMENT", "repair_work_order_id must be a non-empty string", "repair_work_order_id")
        if not _is_int(repair_work_order_version) or repair_work_order_version < 1:
            return _error(
                "INVALID_ARGUMENT",
                "repair_work_order_version must be an integer of 1 or more",
                "repair_work_order_version",
            )
        if not _is_text(part_number):
            return _error("INVALID_ARGUMENT", "part_number must be a non-empty string", "part_number")
        if part_number not in self.config.part_catalog:
            return _error(
                "UNKNOWN_PART_NUMBER",
                f"part_number {part_number} is not in the local parts catalog; known parts are "
                + ", ".join(sorted(self.config.part_catalog)),
                "part_number",
            )
        if not isinstance(description, str):
            return _error("INVALID_ARGUMENT", "description must be a string", "description")
        if not _is_int(quantity) or quantity < 1:
            return _error("INVALID_ARGUMENT", "quantity must be a positive integer each", "quantity")
        if unit != "each":
            return _error("INVALID_ARGUMENT", "unit must be each; no fractional each is accepted", "unit")
        try:
            _parse_date(requested_ship_date)
        except ValueError:
            return _error("INVALID_DATE", "requested_ship_date must be a calendar date in YYYY-MM-DD form", "requested_ship_date")
        if status not in ("ORDERED", "VOID"):
            return _error("INVALID_ARGUMENT", "status must be ORDERED or VOID", "status")

        wire = {
            "part_order_id": part_order_id,
            "part_order_version": part_order_version,
            "repair_work_order_id": repair_work_order_id,
            "repair_work_order_version": repair_work_order_version,
            "part_number": part_number,
            "description": description,
            "quantity": quantity,
            "unit": unit,
            "requested_ship_date": requested_ship_date,
            "status": status,
        }
        key = _order_key(part_order_id, part_order_version)
        existing = self.config.received_part_orders.get(key)
        if existing is not None:
            stored = existing.model_dump()
            if all(stored[name] == wire[name] for name in _PART_ORDER_WIRE_KEYS):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"part_order_id {part_order_id} version {part_order_version} already exists with identical values",
                    "part_order_version",
                )
            return _error(
                "VERSION_CONFLICT",
                f"part_order_id {part_order_id} version {part_order_version} already exists with different values; "
                "send a higher version instead of rewriting it",
                "part_order_version",
            )

        rows = self._order_versions(part_order_id)
        if any(row.status == "VOID" for row in rows):
            return _error(
                "TERMINAL_PART_ORDER",
                f"part_order_id {part_order_id} is retired by a VOID version and cannot accept another version",
                "part_order_id",
            )
        highest = max((row.part_order_version for row in rows), default=0)
        if part_order_version < highest:
            return _error(
                "NON_CURRENT_PART_ORDER",
                f"part_order_version {part_order_version} is lower than the stored version {highest}; "
                "send the next higher version as a correction",
                "part_order_version",
            )

        prior = self._current_order(part_order_id)
        supersedes = prior.part_order_version if prior is not None else None
        inherited_dispatch = prior.dispatch_status if prior is not None else "OPEN"
        new_row = ReceivedPartOrderVersion(
            **wire,
            version_state="VOID" if status == "VOID" else "CURRENT",
            dispatch_status="CLOSED" if status == "VOID" else inherited_dispatch,
            received_at=self.config.current_time,
            supersedes_part_order_version=supersedes,
        )

        prior_updated = None
        reservation_updated = None
        if prior is not None:
            prior_updated = ReceivedPartOrderVersion(
                **{**prior.model_dump(), "version_state": "SUPERSEDED"}
            )
            reserved = self.config.stock_reservations.get(
                _reservation_key(part_order_id, prior.part_order_version)
            )
            if reserved is not None and reserved.status == "ACTIVE":
                reservation_updated = StockReservation(**{**reserved.model_dump(), "status": "RELEASED"})

        # install
        if prior_updated is not None:
            self.config.received_part_orders[_order_key(part_order_id, prior_updated.part_order_version)] = prior_updated
        if reservation_updated is not None:
            self.config.stock_reservations[
                _reservation_key(part_order_id, reservation_updated.part_order_version)
            ] = reservation_updated
        self.config.received_part_orders[key] = new_row
        self._sync_reserved()

        return new_row.model_dump()

    # ------------------------------------------------------------ read tools

    @tool
    def list_part_orders(
        self,
        part_order_id: Optional[str] = None,
        part_order_version: Optional[int] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List received part-order versions, newest first, with their local lifecycle fields.

        Args:
            part_order_id: Optional part-order business ID to filter; omit to list every received order.
            part_order_version: Optional integer version to filter; requires part_order_id.
            current_only: When true return only the CURRENT version of each matching part order; defaults to false.

        Returns:
            part_orders (each stored wire field plus version_state, dispatch_status, received_at and
            supersedes_part_order_version) and count. An empty result returns an empty list with count 0.
        """
        if part_order_id is not None and not _is_text(part_order_id):
            return _error("INVALID_FILTER", "part_order_id must be a non-empty string when supplied", "part_order_id")
        if part_order_version is not None and (not _is_int(part_order_version) or part_order_version < 1):
            return _error("INVALID_FILTER", "part_order_version must be an integer of 1 or more", "part_order_version")
        if part_order_version is not None and part_order_id is None:
            return _error("INVALID_FILTER", "part_order_version requires part_order_id", "part_order_version")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("INVALID_FILTER", "current_only must be a boolean", "current_only")

        rows = list(self.config.received_part_orders.values())
        if part_order_id is not None:
            rows = [row for row in rows if row.part_order_id == part_order_id]
        if part_order_version is not None:
            rows = [row for row in rows if row.part_order_version == part_order_version]
        if current_only:
            rows = [row for row in rows if row.version_state == "CURRENT"]
        rows.sort(key=lambda row: (row.part_order_id, -row.part_order_version))
        return {"part_orders": [row.model_dump() for row in rows], "count": len(rows)}

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        status: Optional[str] = None,
        ship_date: Optional[str] = None,
    ) -> dict:
        """List exported shipment-confirmation versions, newest first, with currentness.

        Args:
            shipment_id: Optional shipment business ID to filter; omit to list every shipment version.
            part_order_id: Optional part-order business ID to find shipments citing that order.
            status: Optional wire status filter: SHIPPED, SUPERSEDED or VOID.
            ship_date: Optional exact dispatch date YYYY-MM-DD in America/New_York.

        Returns:
            shipments (all twelve wire fields plus replaces_shipment_version, exported_at, stock_restored and
            is_current) and count. A VOID shipment has no current version but stays readable; empty filters
            yield an empty list with count 0.
        """
        if shipment_id is not None and not _is_text(shipment_id):
            return _error("INVALID_FILTER", "shipment_id must be a non-empty string when supplied", "shipment_id")
        if part_order_id is not None and not _is_text(part_order_id):
            return _error("INVALID_FILTER", "part_order_id must be a non-empty string when supplied", "part_order_id")
        if status is not None and status not in ("SHIPPED", "SUPERSEDED", "VOID"):
            return _error("INVALID_FILTER", "status must be SHIPPED, SUPERSEDED, or VOID", "status")
        if ship_date is not None:
            try:
                _parse_date(ship_date)
            except ValueError:
                return _error("INVALID_FILTER", "ship_date must be a calendar date in YYYY-MM-DD form", "ship_date")

        rows = list(self.config.shipments.values())
        if shipment_id is not None:
            rows = [row for row in rows if row.shipment_id == shipment_id]
        if part_order_id is not None:
            rows = [row for row in rows if row.part_order_id == part_order_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if ship_date is not None:
            rows = [row for row in rows if row.ship_date == ship_date]
        rows.sort(key=lambda row: (row.shipment_id, -row.shipment_version))

        current_versions: Dict[str, int] = {}
        for row in self.config.shipments.values():
            current = self._current_shipment(row.shipment_id)
            if current is not None:
                current_versions[row.shipment_id] = current.shipment_version

        shipments = []
        for row in rows:
            view = row.model_dump()
            view["is_current"] = (
                row.status == "SHIPPED" and current_versions.get(row.shipment_id) == row.shipment_version
            )
            shipments.append(view)
        return {"shipments": shipments, "count": len(shipments)}

    @tool
    def list_stock(self, part_number: Optional[str] = None) -> dict:
        """Read catalog rows with on-hand, reserved and available quantities plus active reservations.

        Args:
            part_number: Optional stocked part number to read, for example RV-2-RPZ; omit to list all stocked parts.

        Returns:
            stock (part_number, description, unit, quantity_on_hand, quantity_reserved, quantity_available and
            active_reservations with part_order_id, part_order_version and quantity) and count. An unknown
            part_number returns an empty list with count 0.
        """
        if part_number is not None and not _is_text(part_number):
            return _error("INVALID_ARGUMENT", "part_number must be a non-empty string when supplied", "part_number")

        if part_number is not None:
            part_numbers = [part_number] if part_number in self.config.part_catalog else []
        else:
            part_numbers = sorted(self.config.part_catalog)

        reservations = sorted(
            self.config.stock_reservations.values(),
            key=lambda res: (res.part_order_id, res.part_order_version),
        )
        stock = []
        for current_part in part_numbers:
            item = self.config.part_catalog[current_part]
            position = self.config.stock_positions.get(current_part)
            on_hand = position.quantity_on_hand if position is not None else 0
            reserved = position.quantity_reserved if position is not None else 0
            active = [
                {
                    "part_order_id": res.part_order_id,
                    "part_order_version": res.part_order_version,
                    "quantity": res.quantity,
                }
                for res in reservations
                if res.status == "ACTIVE" and res.part_number == current_part
            ]
            stock.append(
                {
                    "part_number": item.part_number,
                    "description": item.description,
                    "unit": item.unit,
                    "quantity_on_hand": on_hand,
                    "quantity_reserved": reserved,
                    "quantity_available": on_hand - reserved,
                    "active_reservations": active,
                }
            )
        return {"stock": stock, "count": len(stock)}

    # ------------------------------------------------------------ reservations

    @tool
    def reserve_stock(
        self,
        part_order_id: str,
        part_order_version: int,
        quantity: Optional[int] = None,
    ) -> dict:
        """Reserve the full ordered quantity of a current part order before dispatch.

        The order version must be current, still ORDERED and dispatch-locked OPEN. Partial
        reservations are not supported: the quantity defaults to the ordered quantity and any
        other value is refused.

        Args:
            part_order_id: Part-order business ID of the current order, from import_part_order or list_part_orders.
            part_order_version: Current part-order integer version of that order.
            quantity: Optional integer each; defaults to and must equal the current order's full quantity.

        Returns:
            reservation (part_order_id, part_order_version, part_number, quantity, status) and stock
            (part_number, quantity_on_hand, quantity_reserved, quantity_available). Repeating the same
            reservation returns the same record without reserving twice.
        """
        if not _is_text(part_order_id):
            return _error("INVALID_ARGUMENT", "part_order_id must be a non-empty string", "part_order_id")
        if not _is_int(part_order_version) or part_order_version < 1:
            return _error("INVALID_ARGUMENT", "part_order_version must be an integer of 1 or more", "part_order_version")
        if quantity is not None and (not _is_int(quantity) or quantity < 1):
            return _error("INVALID_ARGUMENT", "quantity must be a positive integer each", "quantity")

        order = self._order_version(part_order_id, part_order_version)
        if order is None:
            return _error(
                "PART_ORDER_NOT_FOUND",
                f"part_order_id {part_order_id} version {part_order_version} has not been received",
                "part_order_id",
            )
        if order.version_state != "CURRENT" or order.status != "ORDERED":
            return _error(
                "NON_CURRENT_PART_ORDER",
                f"part_order_id {part_order_id} version {part_order_version} is {order.version_state} with "
                f"status {order.status}; reserve against the current ORDERED version",
                "part_order_version",
            )
        if order.dispatch_status != "OPEN":
            return _error(
                "PART_ORDER_NOT_OPEN",
                f"part_order_id {part_order_id} version {part_order_version} is dispatch-locked "
                f"{order.dispatch_status} and cannot be reserved",
                "part_order_version",
            )
        requested_quantity = order.quantity if quantity is None else quantity
        if requested_quantity != order.quantity:
            return _error(
                "QUANTITY_MISMATCH",
                f"partial reservations are not supported; quantity must equal the ordered quantity {order.quantity}",
                "quantity",
            )

        key = _reservation_key(part_order_id, part_order_version)
        existing = self.config.stock_reservations.get(key)
        if existing is not None:
            if existing.status == "CONSUMED":
                return _error(
                    "RESERVATION_CONSUMED",
                    f"the reservation for part_order_id {part_order_id} version {part_order_version} was consumed by "
                    "dispatch and cannot be reserved again",
                    "part_order_version",
                )
            if existing.status == "ACTIVE":
                if existing.quantity == requested_quantity:
                    return {
                        "reservation": existing.model_dump(),
                        "stock": self._stock_view(order.part_number),
                    }
                return _error(
                    "RESERVATION_CONFLICT",
                    f"part_order_id {part_order_id} version {part_order_version} already holds an ACTIVE reservation "
                    f"of {existing.quantity} each; release it before reserving {requested_quantity}",
                    "quantity",
                )

        position = self.config.stock_positions.get(order.part_number)
        if position is None:
            return _error(
                "PART_NOT_STOCKED",
                f"part_number {order.part_number} has no stock position in the local inventory",
                "part_number",
            )
        available = position.quantity_on_hand - position.quantity_reserved
        if available < order.quantity:
            return _error(
                "INSUFFICIENT_STOCK",
                f"available quantity {available} of {order.part_number} is less than the full ordered quantity "
                f"{order.quantity}",
                "quantity",
            )

        new_reservation = StockReservation(
            part_order_id=part_order_id,
            part_order_version=part_order_version,
            part_number=order.part_number,
            quantity=order.quantity,
            status="ACTIVE",
        )
        self.config.stock_reservations[key] = new_reservation
        self._sync_reserved()
        return {
            "reservation": new_reservation.model_dump(),
            "stock": self._stock_view(order.part_number),
        }

    @tool
    def release_part_reservation(self, part_order_id: str, part_order_version: int) -> dict:
        """Release an active stock reservation without moving on-hand stock.

        Releasing an already released reservation returns it unchanged; a consumed reservation
        cannot be released because the stock left on dispatch.

        Args:
            part_order_id: Part-order business ID whose reservation is being released.
            part_order_version: Part-order integer version whose reservation is being released.

        Returns:
            reservation (part_order_id, part_order_version, part_number, quantity, status) and stock
            (part_number, quantity_on_hand, quantity_reserved, quantity_available).
        """
        if not _is_text(part_order_id):
            return _error("INVALID_ARGUMENT", "part_order_id must be a non-empty string", "part_order_id")
        if not _is_int(part_order_version) or part_order_version < 1:
            return _error("INVALID_ARGUMENT", "part_order_version must be an integer of 1 or more", "part_order_version")

        key = _reservation_key(part_order_id, part_order_version)
        reservation = self.config.stock_reservations.get(key)
        if reservation is None:
            return _error(
                "NO_RESERVATION",
                f"no reservation exists for part_order_id {part_order_id} version {part_order_version}",
                "part_order_version",
            )
        if reservation.status == "CONSUMED":
            return _error(
                "RELEASE_CONSUMED",
                f"the reservation for part_order_id {part_order_id} version {part_order_version} was consumed on "
                "dispatch; use export_shipment_confirmation action VOID with goods_not_dispatched true instead",
                "part_order_version",
            )
        if reservation.status == "RELEASED":
            return {"reservation": reservation.model_dump(), "stock": self._stock_view(reservation.part_number)}

        released = StockReservation(**{**reservation.model_dump(), "status": "RELEASED"})
        self.config.stock_reservations[key] = released
        self._sync_reserved()
        return {"reservation": released.model_dump(), "stock": self._stock_view(released.part_number)}

    # ------------------------------------------------------------ handoff producer

    @tool
    def export_shipment_confirmation(
        self,
        action: Literal["CREATE", "CORRECT", "VOID"],
        shipment_id: str,
        part_order_id: Optional[str] = None,
        part_order_version: Optional[int] = None,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        ship_date: Optional[str] = None,
        estimated_delivery_date: Optional[str] = None,
        goods_not_dispatched: Optional[bool] = False,
    ) -> dict:
        """Produce the versioned shipment-confirmation handoff for SummitPlumbing.

        CREATE needs a new shipment_id, a current OPEN part-order version with its ACTIVE full
        reservation, non-empty carrier and tracking, and a ship_date that is not after today's
        America/New_York date. CORRECT re-derives part, unit and quantity from the cited current
        part order; changing ship_date voids the prior version, other corrections supersede it.
        VOID retires the current version, restoring stock only when goods_not_dispatched is true.

        Args:
            action: CREATE for initial dispatch, CORRECT for a new shipment version, or VOID for terminal retirement.
            shipment_id: Shipment business ID; new for CREATE, existing with a current SHIPPED version otherwise.
            part_order_id: Required for CREATE; optional on CORRECT to cite a corrected current part order.
            part_order_version: Required for CREATE; optional on CORRECT integer version of that part order.
            carrier: Non-empty carrier display string; required for CREATE, optional on CORRECT.
            tracking_number: Non-empty tracking string; required for CREATE, optional on CORRECT.
            ship_date: Actual dispatch date YYYY-MM-DD in America/New_York; required for CREATE, never in the future.
            estimated_delivery_date: Carrier estimate YYYY-MM-DD; required for CREATE and on or after the effective ship date.
            goods_not_dispatched: VOID only, defaults to false; true asserts no physical dispatch and restores stock.

        Returns:
            Exactly the twelve shipment-confirmation wire keys for the newly written version
            (shipment_id, shipment_version, part_order_id, part_order_version, part_number,
            quantity_shipped, unit, carrier, tracking_number, ship_date, estimated_delivery_date, status).
        """
        if action not in ("CREATE", "CORRECT", "VOID"):
            return _error("INVALID_ARGUMENT", "action must be CREATE, CORRECT, or VOID", "action")
        if not _is_text(shipment_id):
            return _error("INVALID_ARGUMENT", "shipment_id must be a non-empty string", "shipment_id")
        if goods_not_dispatched is None:
            restore_requested = False
        elif isinstance(goods_not_dispatched, bool):
            restore_requested = goods_not_dispatched
        else:
            return _error("INVALID_ARGUMENT", "goods_not_dispatched must be a boolean", "goods_not_dispatched")

        if action == "CREATE":
            if any(row.shipment_id == shipment_id for row in self.config.shipments.values()):
                return _error(
                    "SHIPMENT_EXISTS",
                    f"shipment_id {shipment_id} already exists; use action CORRECT or VOID instead of CREATE",
                    "shipment_id",
                )
            if restore_requested:
                return _error(
                    "INVALID_ARGUMENT",
                    "goods_not_dispatched may only be true with action VOID",
                    "goods_not_dispatched",
                )
            if not _is_text(part_order_id):
                return _error("MISSING_ARGUMENT", "part_order_id is required for action CREATE", "part_order_id")
            if not _is_int(part_order_version) or part_order_version < 1:
                return _error(
                    "MISSING_ARGUMENT",
                    "part_order_version is required for action CREATE and must be an integer of 1 or more",
                    "part_order_version",
                )
            if not _is_text(carrier):
                return _error("MISSING_ARGUMENT", "carrier is required for action CREATE", "carrier")
            if not _is_text(tracking_number):
                return _error("MISSING_ARGUMENT", "tracking_number is required for action CREATE", "tracking_number")
            if ship_date is None:
                return _error("MISSING_ARGUMENT", "ship_date is required for action CREATE", "ship_date")
            if estimated_delivery_date is None:
                return _error(
                    "MISSING_ARGUMENT",
                    "estimated_delivery_date is required for action CREATE",
                    "estimated_delivery_date",
                )
            try:
                dispatch_date = _parse_date(ship_date)
            except ValueError:
                return _error("INVALID_DATE", "ship_date must be a calendar date in YYYY-MM-DD form", "ship_date")
            try:
                delivery_date = _parse_date(estimated_delivery_date)
            except ValueError:
                return _error(
                    "INVALID_DATE",
                    "estimated_delivery_date must be a calendar date in YYYY-MM-DD form",
                    "estimated_delivery_date",
                )
            if delivery_date < dispatch_date:
                return _error(
                    "INVALID_DATE_RANGE",
                    "estimated_delivery_date must be on or after ship_date",
                    "estimated_delivery_date",
                )
            if dispatch_date > self._local_today():
                return _error(
                    "FUTURE_SHIP_DATE",
                    f"ship_date {ship_date} cannot be after the current America/New_York date "
                    f"{self._local_today().isoformat()}",
                    "ship_date",
                )

            order = self._order_version(part_order_id, part_order_version)
            if order is None:
                return _error(
                    "PART_ORDER_NOT_FOUND",
                    f"part_order_id {part_order_id} version {part_order_version} has not been received",
                    "part_order_id",
                )
            if order.version_state != "CURRENT" or order.status != "ORDERED":
                return _error(
                    "NON_CURRENT_PART_ORDER",
                    f"part_order_id {part_order_id} version {part_order_version} is {order.version_state} with "
                    f"status {order.status}; ship only against the current ORDERED version",
                    "part_order_version",
                )
            if order.dispatch_status != "OPEN":
                return _error(
                    "PART_ORDER_NOT_OPEN",
                    f"part_order_id {part_order_id} version {part_order_version} is dispatch-locked "
                    f"{order.dispatch_status} and cannot authorize another shipment",
                    "part_order_version",
                )

            reservation = self.config.stock_reservations.get(_reservation_key(part_order_id, part_order_version))
            if reservation is None or reservation.status != "ACTIVE":
                return _error(
                    "RESERVATION_REQUIRED",
                    f"part_order_id {part_order_id} version {part_order_version} has no ACTIVE reservation; "
                    "call reserve_stock before exporting the shipment confirmation",
                    "part_order_version",
                )
            if reservation.part_number != order.part_number or reservation.quantity != order.quantity:
                return _error(
                    "RESERVATION_MISMATCH",
                    f"the ACTIVE reservation covers {reservation.quantity} each of {reservation.part_number}; "
                    f"the order requires {order.quantity} each of {order.part_number}",
                    "part_order_version",
                )

            position = self.config.stock_positions.get(order.part_number)
            if position is None:
                return _error(
                    "PART_NOT_STOCKED",
                    f"part_number {order.part_number} has no stock position in the local inventory",
                    "part_number",
                )
            if position.quantity_on_hand < order.quantity:
                return _error(
                    "INSUFFICIENT_STOCK",
                    f"on-hand quantity {position.quantity_on_hand} of {order.part_number} is less than the "
                    f"shipment quantity {order.quantity}",
                    "quantity_shipped",
                )

            shipment = ShipmentConfirmationVersion(
                shipment_id=shipment_id,
                shipment_version=1,
                part_order_id=part_order_id,
                part_order_version=part_order_version,
                part_number=order.part_number,
                quantity_shipped=order.quantity,
                unit="each",
                carrier=carrier,
                tracking_number=tracking_number,
                ship_date=ship_date,
                estimated_delivery_date=estimated_delivery_date,
                status="SHIPPED",
                replaces_shipment_version=None,
                exported_at=self.config.current_time,
                stock_restored=False,
            )
            consumed = StockReservation(**{**reservation.model_dump(), "status": "CONSUMED", "quantity": order.quantity})
            new_position = StockPosition(
                **{**position.model_dump(), "quantity_on_hand": position.quantity_on_hand - order.quantity}
            )
            new_order = ReceivedPartOrderVersion(**{**order.model_dump(), "dispatch_status": "SHIPPED"})

            self.config.stock_reservations[_reservation_key(part_order_id, part_order_version)] = consumed
            self.config.stock_positions[order.part_number] = new_position
            self.config.received_part_orders[_order_key(part_order_id, part_order_version)] = new_order
            self.config.shipments[_shipment_key(shipment_id, 1)] = shipment
            self._sync_reserved()
            return _shipment_wire(shipment)

        if action == "CORRECT":
            rows = self._shipment_versions(shipment_id)
            if not rows:
                return _error(
                    "SHIPMENT_NOT_FOUND",
                    f"shipment_id {shipment_id} has not been exported; use action CREATE first",
                    "shipment_id",
                )
            current = self._current_shipment(shipment_id)
            if current is None:
                return _error(
                    "SHIPMENT_NOT_CURRENT",
                    f"shipment_id {shipment_id} has no current SHIPPED version to correct",
                    "shipment_id",
                )
            if restore_requested:
                return _error(
                    "INVALID_ARGUMENT",
                    "goods_not_dispatched may only be true with action VOID",
                    "goods_not_dispatched",
                )
            if part_order_id is not None and not _is_text(part_order_id):
                return _error("INVALID_ARGUMENT", "part_order_id must be a non-empty string", "part_order_id")
            if part_order_version is not None and (not _is_int(part_order_version) or part_order_version < 1):
                return _error("INVALID_ARGUMENT", "part_order_version must be an integer of 1 or more", "part_order_version")
            if carrier is not None and not _is_text(carrier):
                return _error("INVALID_ARGUMENT", "carrier must be a non-empty string when supplied", "carrier")
            if tracking_number is not None and not _is_text(tracking_number):
                return _error(
                    "INVALID_ARGUMENT",
                    "tracking_number must be a non-empty string when supplied",
                    "tracking_number",
                )

            effective_part_order_id = current.part_order_id if part_order_id is None else part_order_id
            effective_part_order_version = (
                current.part_order_version if part_order_version is None else part_order_version
            )
            order = self._order_version(effective_part_order_id, effective_part_order_version)
            if order is None:
                return _error(
                    "PART_ORDER_NOT_FOUND",
                    f"part_order_id {effective_part_order_id} version {effective_part_order_version} has not been received",
                    "part_order_id",
                )
            if order.version_state != "CURRENT" or order.status != "ORDERED":
                return _error(
                    "NON_CURRENT_PART_ORDER",
                    f"part_order_id {effective_part_order_id} version {effective_part_order_version} is "
                    f"{order.version_state} with status {order.status}; cite the current ORDERED version",
                    "part_order_version",
                )
            if order.dispatch_status != "SHIPPED":
                return _error(
                    "PART_ORDER_NOT_DISPATCHED",
                    f"part_order_id {effective_part_order_id} version {effective_part_order_version} is dispatch-locked "
                    f"{order.dispatch_status}; a corrected shipment must cite a dispatched part-order version",
                    "part_order_version",
                )
            if order.part_number != current.part_number:
                return _error(
                    "PART_MISMATCH",
                    f"the corrected part order covers {order.part_number} but the shipment dispatched "
                    f"{current.part_number}; a correction cannot change the shipped part",
                    "part_order_version",
                )

            effective_ship_date = current.ship_date if ship_date is None else ship_date
            effective_delivery_date = (
                current.estimated_delivery_date if estimated_delivery_date is None else estimated_delivery_date
            )
            try:
                dispatch_date = _parse_date(effective_ship_date)
            except ValueError:
                return _error("INVALID_DATE", "ship_date must be a calendar date in YYYY-MM-DD form", "ship_date")
            try:
                delivery_date = _parse_date(effective_delivery_date)
            except ValueError:
                return _error(
                    "INVALID_DATE",
                    "estimated_delivery_date must be a calendar date in YYYY-MM-DD form",
                    "estimated_delivery_date",
                )
            if delivery_date < dispatch_date:
                return _error(
                    "INVALID_DATE_RANGE",
                    "estimated_delivery_date must be on or after ship_date",
                    "estimated_delivery_date",
                )
            if ship_date is not None and dispatch_date > self._local_today():
                return _error(
                    "FUTURE_SHIP_DATE",
                    f"ship_date {effective_ship_date} cannot be after the current America/New_York date "
                    f"{self._local_today().isoformat()}",
                    "ship_date",
                )

            effective_carrier = current.carrier if carrier is None else carrier
            effective_tracking = current.tracking_number if tracking_number is None else tracking_number
            quantity_shipped = order.quantity
            delta = quantity_shipped - current.quantity_shipped

            position = self.config.stock_positions.get(order.part_number)
            if position is None:
                return _error(
                    "PART_NOT_STOCKED",
                    f"part_number {order.part_number} has no stock position in the local inventory",
                    "part_number",
                )
            new_on_hand = position.quantity_on_hand
            if delta > 0:
                available = position.quantity_on_hand - position.quantity_reserved
                if delta > available:
                    return _error(
                        "INSUFFICIENT_STOCK",
                        f"available quantity {available} of {order.part_number} cannot cover the additional "
                        f"{delta} each",
                        "quantity_shipped",
                    )
                new_on_hand = position.quantity_on_hand - delta
            elif delta < 0:
                new_on_hand = position.quantity_on_hand + (-delta)

            new_version = max(row.shipment_version for row in rows) + 1
            prior_status = "VOID" if ship_date is not None and ship_date != current.ship_date else "SUPERSEDED"
            new_shipment = ShipmentConfirmationVersion(
                shipment_id=shipment_id,
                shipment_version=new_version,
                part_order_id=effective_part_order_id,
                part_order_version=effective_part_order_version,
                part_number=order.part_number,
                quantity_shipped=quantity_shipped,
                unit="each",
                carrier=effective_carrier,
                tracking_number=effective_tracking,
                ship_date=effective_ship_date,
                estimated_delivery_date=effective_delivery_date,
                status="SHIPPED",
                replaces_shipment_version=current.shipment_version,
                exported_at=self.config.current_time,
                stock_restored=False,
            )
            prior_version = ShipmentConfirmationVersion(**{**current.model_dump(), "status": prior_status})
            new_position = StockPosition(**{**position.model_dump(), "quantity_on_hand": new_on_hand})

            reservation_updates: Dict[str, StockReservation] = {}
            order_updates: Dict[str, ReceivedPartOrderVersion] = {}
            same_order_link = (
                effective_part_order_id == current.part_order_id
                and effective_part_order_version == current.part_order_version
            )
            if not same_order_link:
                old_order = self._order_version(current.part_order_id, current.part_order_version)
                if old_order is not None:
                    order_updates[_order_key(current.part_order_id, current.part_order_version)] = (
                        ReceivedPartOrderVersion(**{**old_order.model_dump(), "dispatch_status": "CLOSED"})
                    )
                old_reservation = self.config.stock_reservations.get(
                    _reservation_key(current.part_order_id, current.part_order_version)
                )
                if old_reservation is not None:
                    reservation_updates[
                        _reservation_key(current.part_order_id, current.part_order_version)
                    ] = StockReservation(**{**old_reservation.model_dump(), "status": "RELEASED"})
            new_reservation_key = _reservation_key(effective_part_order_id, effective_part_order_version)
            existing_reservation = self.config.stock_reservations.get(new_reservation_key)
            if existing_reservation is not None:
                reservation_updates[new_reservation_key] = StockReservation(
                    **{
                        **existing_reservation.model_dump(),
                        "part_number": order.part_number,
                        "quantity": quantity_shipped,
                        "status": "CONSUMED",
                    }
                )
            else:
                reservation_updates[new_reservation_key] = StockReservation(
                    part_order_id=effective_part_order_id,
                    part_order_version=effective_part_order_version,
                    part_number=order.part_number,
                    quantity=quantity_shipped,
                    status="CONSUMED",
                )

            # install
            self.config.shipments[_shipment_key(shipment_id, prior_version.shipment_version)] = prior_version
            self.config.shipments[_shipment_key(shipment_id, new_version)] = new_shipment
            self.config.stock_positions[order.part_number] = new_position
            for key, record in order_updates.items():
                self.config.received_part_orders[key] = record
            for key, record in reservation_updates.items():
                self.config.stock_reservations[key] = record
            self._sync_reserved()
            return _shipment_wire(new_shipment)

        rows = self._shipment_versions(shipment_id)
        if not rows:
            return _error(
                "SHIPMENT_NOT_FOUND",
                f"shipment_id {shipment_id} has not been exported; use action CREATE first",
                "shipment_id",
            )
        current = self._current_shipment(shipment_id)
        if current is None:
            return _error(
                "SHIPMENT_NOT_CURRENT",
                f"shipment_id {shipment_id} has no current SHIPPED version to void",
                "shipment_id",
            )
        new_version = max(row.shipment_version for row in rows) + 1
        void_shipment = ShipmentConfirmationVersion(
            **{
                **current.model_dump(),
                "shipment_version": new_version,
                "status": "VOID",
                "replaces_shipment_version": current.shipment_version,
                "exported_at": self.config.current_time,
                "stock_restored": restore_requested,
            }
        )
        prior_version = ShipmentConfirmationVersion(**{**current.model_dump(), "status": "SUPERSEDED"})

        cited_order = self._order_version(current.part_order_id, current.part_order_version)
        order_updated = None
        reservation_updated = None
        position_updated = None
        if restore_requested:
            position = self.config.stock_positions.get(current.part_number)
            if position is None:
                return _error(
                    "PART_NOT_STOCKED",
                    f"part_number {current.part_number} has no stock position in the local inventory",
                    "part_number",
                )
            position_updated = StockPosition(
                **{
                    **position.model_dump(),
                    "quantity_on_hand": position.quantity_on_hand + current.quantity_shipped,
                }
            )
            if cited_order is not None and cited_order.version_state == "CURRENT" and cited_order.status == "ORDERED":
                order_updated = ReceivedPartOrderVersion(
                    **{**cited_order.model_dump(), "dispatch_status": "OPEN"}
                )
                reservation_key = _reservation_key(current.part_order_id, current.part_order_version)
                existing_reservation = self.config.stock_reservations.get(reservation_key)
                if existing_reservation is not None:
                    reservation_updated = StockReservation(
                        **{
                            **existing_reservation.model_dump(),
                            "part_number": current.part_number,
                            "quantity": current.quantity_shipped,
                            "status": "ACTIVE",
                        }
                    )
                else:
                    reservation_updated = StockReservation(
                        part_order_id=current.part_order_id,
                        part_order_version=current.part_order_version,
                        part_number=current.part_number,
                        quantity=current.quantity_shipped,
                        status="ACTIVE",
                    )
        else:
            if cited_order is not None:
                order_updated = ReceivedPartOrderVersion(
                    **{**cited_order.model_dump(), "dispatch_status": "CLOSED"}
                )

        # install
        self.config.shipments[_shipment_key(shipment_id, prior_version.shipment_version)] = prior_version
        self.config.shipments[_shipment_key(shipment_id, new_version)] = void_shipment
        if position_updated is not None:
            self.config.stock_positions[current.part_number] = position_updated
        if order_updated is not None:
            self.config.received_part_orders[
                _order_key(order_updated.part_order_id, order_updated.part_order_version)
            ] = order_updated
        if reservation_updated is not None:
            self.config.stock_reservations[
                _reservation_key(reservation_updated.part_order_id, reservation_updated.part_order_version)
            ] = reservation_updated
        self._sync_reserved()
        return _shipment_wire(void_shipment)


TOOL_CLASS = ValveWorksSupply
