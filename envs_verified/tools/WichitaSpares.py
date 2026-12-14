"""Wichita Spares parts-counter console for the AirCapitalMRO cluster.

Owns tagged stock lots, reservations, shipment drafts and the versioned
shipment-confirmation wire exported to Stearman Aero. It records dispatch only:
it never issues an 8130-3, never makes an airworthiness determination and never
touches another member's records.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/Chicago calendar dates for every date and date window.
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - tzdata fallback
    _CHICAGO_TZ = None

_UTC = timezone.utc
_UNSET = "__OMITTED__"

WIRE_FIELDS = (
    "shipment_confirmation_id",
    "version",
    "part_order_id",
    "part_order_version",
    "shipment_status",
    "part_number",
    "quantity_shipped",
    "unit",
    "lot_number",
    "airworthiness_tag_number",
    "carrier",
    "tracking_number",
    "shipped_at",
)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _parse_instant(value) -> Optional[datetime]:
    """Parse a timezone-aware ISO 8601 instant, returning None when invalid."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _parse_date(value) -> Optional[date]:
    """Parse a YYYY-MM-DD calendar date, returning None when invalid."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _fallback_central(dt: datetime) -> timezone:
    """US Central offset for the brief interval when tzdata is unavailable."""
    utc_dt = dt.astimezone(_UTC)
    year = utc_dt.year
    march = date(year, 3, 8)
    while march.weekday() != 6:
        march += timedelta(days=1)
    november = date(year, 11, 1)
    while november.weekday() != 6:
        november += timedelta(days=1)
    start = datetime(march.year, march.month, march.day, 8, 0, tzinfo=_UTC)
    end = datetime(november.year, november.month, november.day, 7, 0, tzinfo=_UTC)
    if start <= utc_dt < end:
        return timezone(timedelta(hours=-5))
    return timezone(timedelta(hours=-6))


def _chicago_date(dt: datetime) -> date:
    if _CHICAGO_TZ is not None:
        return dt.astimezone(_CHICAGO_TZ).date()
    return dt.astimezone(_fallback_central(dt)).date()


def _as_str(value) -> Optional[str]:
    if isinstance(value, str) and value.strip() != "":
        return value
    return None


def _as_int(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _as_bool(value) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return None


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _order_key(part_order_id: str, version: int) -> str:
    return "{}::{}".format(part_order_id, int(version))


def _shipment_key(shipment_confirmation_id: str, version: int) -> str:
    return "{}::{}".format(shipment_confirmation_id, int(version))


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class SharedReference(BaseModel):
    """Static shared identifier row; never a business document."""

    reference_id: str = Field(description="Exact shared code, e.g. SUP-0412 or CRS-145-2214.")
    display_name: str = Field(description="Exact shared display name paired with the code.")


class CarrierReference(BaseModel):
    """Local carrier label used to fill shipment carrier and tracking rules."""

    carrier: str = Field(description="Exact carrier label written to the wire.")
    display_name: str = Field(description="Human-readable carrier name.")
    own_driver: bool = Field(description="True only for WICHITA_SPARES_OWN_DRIVER.")


class ReceivedPartOrder(BaseModel):
    """Verbatim local copy of one Stearman Aero part-order version."""

    part_order_id: str = Field(description="Stearman Aero part-order business ID from the wire.")
    version: int = Field(ge=1, description="Integer version at least 1; highest held is current.")
    order_status: Literal["OPEN", "CANCELLED"] = Field(description="OPEN or CANCELLED.")
    work_order_id: str = Field(description="Cited work-order business ID, preserved verbatim.")
    work_order_version: int = Field(ge=1, description="Cited work-order version.")
    part_number: str = Field(description="Exact part number demanded.")
    description: str = Field(description="Exact part description from the wire.")
    quantity: int = Field(ge=1, description="Whole EA units ordered.")
    unit: Literal["EA"] = Field(description="Unit-of-measure code; EA in this setting.")
    certification_required: Literal["8130_3", "NONE"] = Field(
        description="8130_3 or NONE; sets the tag requirement for any shipment."
    )
    required_by: str = Field(description="Calendar date YYYY-MM-DD in America/Chicago.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 instant Stearman Aero issued the order.")
    received_at: str = Field(description="Local instant the version was imported; off the wire.")
    is_current: bool = Field(default=False, description="True only for the highest version held.")


class StockLot(BaseModel):
    """Local tagged or untagged inventory lot."""

    lot_number: str = Field(description="Exact local lot identifier, unique across all stock.")
    part_number: str = Field(description="Exact part number of the lot.")
    description: str = Field(description="Exact stock description.")
    airworthiness_tag_number: Optional[str] = Field(
        default=None, description="Exact 8130-3 tag from incoming documentation; null when untagged."
    )
    certificate_number: Optional[str] = Field(
        default=None, description="Upstream certificate number; required when a tag is present."
    )
    supplier_code: str = Field(description="Upstream supplier code recorded at receipt.")
    quantity_on_hand: int = Field(ge=0, description="Total whole units physically held.")
    shelf_life_expiry: Optional[str] = Field(
        default=None, description="Last issueable date YYYY-MM-DD; null means no limit."
    )
    condition: Literal["AVAILABLE", "QUARANTINE"] = Field(
        default="AVAILABLE", description="AVAILABLE or QUARANTINE; QUARANTINE blocks new issue."
    )
    received_at: str = Field(description="Local instant the lot was recorded.")


class StockReservation(BaseModel):
    """Allocation of exact stock units to one part-order version."""

    reservation_id: str = Field(description="Local identifier returned by reserve_stock.")
    part_order_id: str = Field(description="Part-order business ID the reservation serves.")
    part_order_version: int = Field(ge=1, description="Exact part-order version served.")
    lot_number: str = Field(description="Stock lot allocated.")
    quantity: int = Field(ge=1, description="Whole EA units held.")
    status: Literal["HELD", "DRAFT", "CONSUMED", "RELEASED"] = Field(description="Reservation state.")
    created_at: str = Field(description="Local instant the reservation was created.")


class ShipmentDraft(BaseModel):
    """Unsent working copy of a first, correction or cancellation shipment."""

    draft_id: str = Field(description="Local identifier used by update, discard and export.")
    intent: Literal["FIRST", "CORRECTION", "CANCELLATION"] = Field(description="Draft purpose.")
    status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(description="DRAFT, EXPORTED or DISCARDED.")
    shipment_confirmation_id: str = Field(description="Candidate or continuing shipment business ID.")
    base_version: Optional[int] = Field(default=None, description="Cloned shipment version; null for FIRST.")
    part_order_id: str = Field(description="Part-order business ID cited by the draft.")
    part_order_version: int = Field(ge=1, description="Exact part-order version cited.")
    part_number: str = Field(description="Exact part number to ship.")
    quantity_shipped: int = Field(ge=1, description="Whole EA units to ship.")
    unit: Literal["EA"] = Field(default="EA", description="EA.")
    lot_number: str = Field(description="Stock lot to cite.")
    airworthiness_tag_number: Optional[str] = Field(
        default=None, description="Exact lot tag for 8130_3 orders; null for NONE orders."
    )
    carrier: str = Field(description="Carrier label from list_reference_data.")
    tracking_number: Optional[str] = Field(
        default=None, description="Carrier tracking number; null exactly for own-driver delivery."
    )
    shipped_at: str = Field(description="Timezone-aware ISO 8601 dispatch instant.")
    reservation_id: Optional[str] = Field(default=None, description="Reservation consumed by a FIRST export.")
    exported_version: Optional[int] = Field(default=None, description="Version created at export.")
    created_at: str = Field(description="Local instant the draft was created.")


class ShipmentConfirmation(BaseModel):
    """Immutable exported shipment-confirmation version; dispatch evidence only."""

    shipment_confirmation_id: str = Field(description="Business ID written to the wire.")
    version: int = Field(ge=1, description="Integer version at least 1; highest held is current.")
    part_order_id: str = Field(description="Cited part-order business ID.")
    part_order_version: int = Field(ge=1, description="Cited part-order version.")
    shipment_status: Literal["SHIPPED", "CANCELLED"] = Field(description="SHIPPED or CANCELLED.")
    part_number: str = Field(description="Exact part number shipped.")
    quantity_shipped: int = Field(ge=1, description="Whole EA units shipped.")
    unit: Literal["EA"] = Field(default="EA", description="EA.")
    lot_number: str = Field(description="Exact stock lot cited.")
    airworthiness_tag_number: Optional[str] = Field(
        default=None, description="Exact lot tag when certification_required is 8130_3; null for NONE."
    )
    carrier: str = Field(description="Carrier label from list_reference_data.")
    tracking_number: Optional[str] = Field(
        default=None, description="Carrier tracking number; null exactly for own-driver delivery."
    )
    shipped_at: str = Field(description="Timezone-aware ISO 8601 dispatch instant.")
    exported_at: str = Field(description="Local instant this version was exported.")
    is_current: bool = Field(default=False, description="True only for the highest version held.")


def _default_shared_references() -> Dict[str, SharedReference]:
    return {
        "SUP-0412": SharedReference(reference_id="SUP-0412", display_name="Wichita Spares"),
        "CRS-145-2214": SharedReference(reference_id="CRS-145-2214", display_name="Stearman Aero"),
    }


def _default_carriers() -> Dict[str, CarrierReference]:
    return {
        "FedEx": CarrierReference(carrier="FedEx", display_name="FedEx", own_driver=False),
        "UPS": CarrierReference(carrier="UPS", display_name="UPS", own_driver=False),
        "WICHITA_SPARES_OWN_DRIVER": CarrierReference(
            carrier="WICHITA_SPARES_OWN_DRIVER",
            display_name="Wichita Spares own driver",
            own_driver=True,
        ),
    }


def _default_stock_lots() -> Dict[str, StockLot]:
    return {
        "LOT-26-0814": StockLot(
            lot_number="LOT-26-0814",
            part_number="161A1130-14",
            description="MLG DOOR ACTUATOR SEAL KIT",
            airworthiness_tag_number="8130-3-8814-26",
            certificate_number="PQ2291-26",
            supplier_code="SUP-0287",
            quantity_on_hand=4,
            shelf_life_expiry=None,
            condition="AVAILABLE",
            received_at="2026-08-24T16:20:00+00:00",
        ),
        "LOT-26-0901": StockLot(
            lot_number="LOT-26-0901",
            part_number="161A1130-14",
            description="MLG DOOR ACTUATOR SEAL KIT",
            airworthiness_tag_number=None,
            certificate_number=None,
            supplier_code="SUP-0333",
            quantity_on_hand=10,
            shelf_life_expiry=None,
            condition="AVAILABLE",
            received_at="2026-09-02T15:05:00+00:00",
        ),
        "LOT-26-0701": StockLot(
            lot_number="LOT-26-0701",
            part_number="161A1130-14",
            description="MLG DOOR ACTUATOR SEAL KIT",
            airworthiness_tag_number="8130-3-7701-26",
            certificate_number="PQ2291-25",
            supplier_code="SUP-0287",
            quantity_on_hand=3,
            shelf_life_expiry="2026-09-01",
            condition="AVAILABLE",
            received_at="2026-06-15T14:00:00+00:00",
        ),
    }


class MainModel(BaseModel):
    """Complete Wichita Spares state."""

    current_time: str = Field(
        default="2026-09-14T14:00:00+00:00",
        description="Timezone-aware instant the environment reads as now.",
    )
    shared_references: Dict[str, SharedReference] = Field(default_factory=_default_shared_references)
    carriers: Dict[str, CarrierReference] = Field(default_factory=_default_carriers)
    part_orders: Dict[str, ReceivedPartOrder] = Field(default_factory=dict)
    stock_lots: Dict[str, StockLot] = Field(default_factory=_default_stock_lots)
    reservations: Dict[str, StockReservation] = Field(default_factory=dict)
    drafts: Dict[str, ShipmentDraft] = Field(default_factory=dict)
    shipments: Dict[str, ShipmentConfirmation] = Field(default_factory=dict)
    reservation_seq: int = Field(default=0, ge=0)
    draft_seq: int = Field(default=0, ge=0)


AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/carriers",
        "/part_orders",
        "/stock_lots",
        "/reservations",
        "/drafts",
        "/shipments",
    ],
    "advance": ["/part_orders", "/stock_lots"],
    "protected": [
        "/shared_references/*/reference_id",
        "/carriers/*/carrier",
        "/current_time",
    ],
    "collections": {
        "/reservations": {"key": "reservation_id", "counter": "/reservation_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard domain invariants when Seed or Advance authors state directly."""
    part_orders = after.get("part_orders") or {}
    stock_lots = after.get("stock_lots") or {}
    reservations = after.get("reservations") or {}
    drafts = after.get("drafts") or {}
    shipments = after.get("shipments") or {}

    # 1. keys must match the identity field they are stored under
    order_pairs: Dict[str, dict] = {}
    order_versions: Dict[str, int] = {}
    for key, row in part_orders.items():
        expected = _order_key(row["part_order_id"], row["version"])
        if key != expected:
            raise ValueError(
                "part order {} v{}: stored under {} but its identity key is {}".format(
                    row["part_order_id"], row["version"], key, expected
                )
            )
        order_pairs[expected] = row
        current_best = order_versions.get(row["part_order_id"])
        if current_best is None or row["version"] > current_best:
            order_versions[row["part_order_id"]] = row["version"]
    for row in part_orders.values():
        want = row["version"] == order_versions[row["part_order_id"]]
        if bool(row.get("is_current")) != want:
            raise ValueError(
                "part order {} v{}: is_current must be {} because the highest version held is current".format(
                    row["part_order_id"], row["version"], want
                )
            )

    for key, row in stock_lots.items():
        if key != row["lot_number"]:
            raise ValueError(
                "stock lot {}: stored under {} but its lot_number is {}".format(
                    row["lot_number"], key, row["lot_number"]
                )
            )

    for key, row in reservations.items():
        if key != row["reservation_id"]:
            raise ValueError(
                "reservation {}: stored under {} instead of its reservation_id".format(
                    row["reservation_id"], key
                )
            )
        pair = _order_key(row["part_order_id"], row["part_order_version"])
        if pair not in order_pairs:
            raise ValueError(
                "reservation {}: cites part order {} v{}, which is not held; import that part-order version first".format(
                    row["reservation_id"], row["part_order_id"], row["part_order_version"]
                )
            )
        if row["lot_number"] not in stock_lots:
            raise ValueError(
                "reservation {}: cites lot {} which does not exist".format(
                    row["reservation_id"], row["lot_number"]
                )
            )
        order = order_pairs[pair]
        if stock_lots[row["lot_number"]]["part_number"] != order["part_number"]:
            raise ValueError(
                "reservation {}: lot {} carries part_number {} but the cited part order demands {}".format(
                    row["reservation_id"],
                    row["lot_number"],
                    stock_lots[row["lot_number"]]["part_number"],
                    order["part_number"],
                )
            )

    for key, row in drafts.items():
        if key != row["draft_id"]:
            raise ValueError(
                "shipment draft {}: stored under {} instead of its draft_id".format(row["draft_id"], key)
            )
        pair = _order_key(row["part_order_id"], row["part_order_version"])
        if pair not in order_pairs:
            raise ValueError(
                "shipment draft {}: cites part order {} v{}, which is not held".format(
                    row["draft_id"], row["part_order_id"], row["part_order_version"]
                )
            )
        if row["lot_number"] not in stock_lots:
            raise ValueError(
                "shipment draft {}: cites lot {} which does not exist".format(
                    row["draft_id"], row["lot_number"]
                )
            )

    shipment_versions: Dict[str, int] = {}
    for key, row in shipments.items():
        expected = _shipment_key(row["shipment_confirmation_id"], row["version"])
        if key != expected:
            raise ValueError(
                "shipment {} v{}: stored under {} instead of its identity key {}".format(
                    row["shipment_confirmation_id"], row["version"], key, expected
                )
            )
        pair = _order_key(row["part_order_id"], row["part_order_version"])
        if pair not in order_pairs:
            raise ValueError(
                "shipment {} v{}: cites part order {} v{}, which is not held".format(
                    row["shipment_confirmation_id"],
                    row["version"],
                    row["part_order_id"],
                    row["part_order_version"],
                )
            )
        if row["lot_number"] not in stock_lots:
            raise ValueError(
                "shipment {} v{}: cites lot {} which does not exist".format(
                    row["shipment_confirmation_id"], row["version"], row["lot_number"]
                )
            )
        best = shipment_versions.get(row["shipment_confirmation_id"])
        if best is None or row["version"] > best:
            shipment_versions[row["shipment_confirmation_id"]] = row["version"]
    for row in shipments.values():
        want = row["version"] == shipment_versions[row["shipment_confirmation_id"]]
        if bool(row.get("is_current")) != want:
            raise ValueError(
                "shipment {} v{}: is_current must be {} because the highest version held is current".format(
                    row["shipment_confirmation_id"], row["version"], want
                )
            )

    # 2. conserved stock: on hand minus reservations and current shipped commitments
    reserved: Dict[str, int] = {}
    for row in reservations.values():
        if row["status"] in ("HELD", "DRAFT"):
            reserved[row["lot_number"]] = reserved.get(row["lot_number"], 0) + row["quantity"]
    committed: Dict[str, int] = {}
    for row in shipments.values():
        if row.get("is_current") and row["shipment_status"] == "SHIPPED":
            committed[row["lot_number"]] = committed.get(row["lot_number"], 0) + row["quantity_shipped"]
    for lot_number, lot in stock_lots.items():
        r = reserved.get(lot_number, 0)
        c = committed.get(lot_number, 0)
        available = lot["quantity_on_hand"] - r - c
        if available < 0:
            raise ValueError(
                "stock lot {}: quantity_available would be {} (quantity_on_hand {}, reserved {}, committed {}); "
                "quantity_on_hand must be at least {}".format(
                    lot_number, available, lot["quantity_on_hand"], r, c, r + c
                )
            )

    # 3. committed history: imported orders and exported shipments never change value
    before_shipments = before.get("shipments") or {}
    for key, old in before_shipments.items():
        new = shipments.get(key)
        if new is None:
            raise ValueError(
                "shipment {} v{}: exported versions must be retained, not removed".format(
                    old["shipment_confirmation_id"], old["version"]
                )
            )
        for field_name in WIRE_FIELDS:
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "shipment {} v{}: field {} is immutable ({} -> {}); export a new version instead".format(
                        old["shipment_confirmation_id"],
                        old["version"],
                        field_name,
                        old.get(field_name),
                        new.get(field_name),
                    )
                )

    before_orders = before.get("part_orders") or {}
    immutable_order_fields = (
        "part_order_id",
        "version",
        "order_status",
        "work_order_id",
        "work_order_version",
        "part_number",
        "description",
        "quantity",
        "unit",
        "certification_required",
        "required_by",
        "issued_at",
        "received_at",
    )
    for key, old in before_orders.items():
        new = part_orders.get(key)
        if new is None:
            raise ValueError(
                "part order {} v{}: imported versions must be retained, not removed".format(
                    old["part_order_id"], old["version"]
                )
            )
        for field_name in immutable_order_fields:
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "part order {} v{}: field {} is immutable ({} -> {})".format(
                        old["part_order_id"],
                        old["version"],
                        field_name,
                        old.get(field_name),
                        new.get(field_name),
                    )
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class WichitaSpares:
    """Parts-counter console for supplier SUP-0412 Wichita Spares."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock -------------------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 9, 14, 14, 0, tzinfo=_UTC)
        return parsed

    def _today(self) -> date:
        return _chicago_date(self._now())

    def _is_expired(self, lot: StockLot) -> bool:
        if lot.shelf_life_expiry is None:
            return False
        expiry = _parse_date(lot.shelf_life_expiry)
        if expiry is None:
            return True
        return expiry < self._today()

    # -- indexes -----------------------------------------------------------
    def _order(self, part_order_id: str, version: int) -> Optional[ReceivedPartOrder]:
        return self.config.part_orders.get(_order_key(part_order_id, version))

    def _order_is_current(self, part_order_id: str, version: int) -> bool:
        best = 0
        for row in self.config.part_orders.values():
            if row.part_order_id == part_order_id and row.version > best:
                best = row.version
        return best == version

    def _current_shipment(self, shipment_confirmation_id: str) -> Optional[ShipmentConfirmation]:
        best: Optional[ShipmentConfirmation] = None
        for row in self.config.shipments.values():
            if row.shipment_confirmation_id != shipment_confirmation_id:
                continue
            if best is None or row.version > best.version:
                best = row
        return best

    def _current_shipments(self) -> List[ShipmentConfirmation]:
        best: Dict[str, ShipmentConfirmation] = {}
        for row in self.config.shipments.values():
            held = best.get(row.shipment_confirmation_id)
            if held is None or row.version > held.version:
                best[row.shipment_confirmation_id] = row
        return [best[key] for key in sorted(best.keys())]

    def _stock_maps(self):
        reserved: Dict[str, int] = {}
        for row in self.config.reservations.values():
            if row.status in ("HELD", "DRAFT"):
                reserved[row.lot_number] = reserved.get(row.lot_number, 0) + row.quantity
        committed: Dict[str, int] = {}
        for row in self._current_shipments():
            if row.shipment_status == "SHIPPED":
                committed[row.lot_number] = committed.get(row.lot_number, 0) + row.quantity_shipped
        return reserved, committed

    def _shipped_total_for_order(
        self, part_order_id: str, version: int, exclude_shipment_id: Optional[str] = None
    ) -> int:
        total = 0
        for row in self._current_shipments():
            if row.shipment_status != "SHIPPED":
                continue
            if row.part_order_id != part_order_id or row.part_order_version != version:
                continue
            if exclude_shipment_id is not None and row.shipment_confirmation_id == exclude_shipment_id:
                continue
            total += row.quantity_shipped
        return total

    def _active_reserved_for_order(self, part_order_id: str, version: int) -> int:
        total = 0
        for row in self.config.reservations.values():
            if (
                row.part_order_id == part_order_id
                and row.part_order_version == version
                and row.status in ("HELD", "DRAFT")
            ):
                total += row.quantity
        return total

    def _refresh_order_flags(self) -> None:
        best: Dict[str, int] = {}
        for row in self.config.part_orders.values():
            held = best.get(row.part_order_id)
            if held is None or row.version > held:
                best[row.part_order_id] = row.version
        for row in self.config.part_orders.values():
            row.is_current = row.version == best[row.part_order_id]

    def _refresh_shipment_flags(self) -> None:
        best: Dict[str, int] = {}
        for row in self.config.shipments.values():
            held = best.get(row.shipment_confirmation_id)
            if held is None or row.version > held:
                best[row.shipment_confirmation_id] = row.version
        for row in self.config.shipments.values():
            row.is_current = row.version == best[row.shipment_confirmation_id]

    def _allocate_reservation_id(self) -> str:
        seq = self.config.reservation_seq
        while True:
            seq += 1
            candidate = "RES-{:06d}".format(seq)
            if candidate not in self.config.reservations:
                break
        self.config.reservation_seq = seq
        return candidate

    def _allocate_draft_id(self) -> str:
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = "DRF-{:06d}".format(seq)
            if candidate not in self.config.drafts:
                break
        self.config.draft_seq = seq
        return candidate

    # -- shared validation helpers ----------------------------------------
    def _tracking_error(self, carrier: str, tracking_number: Optional[str]) -> Optional[dict]:
        ref = self.config.carriers.get(carrier)
        if ref is None:
            return _error(
                "unknown_carrier",
                "carrier {!r} is not a known carrier label; use one returned by list_reference_data".format(
                    carrier
                ),
                "carrier",
            )
        if ref.own_driver:
            if tracking_number is not None:
                return _error(
                    "tracking_not_allowed",
                    "carrier {} is own-driver delivery, so tracking_number must be null".format(carrier),
                    "tracking_number",
                )
            return None
        if _as_str(tracking_number) is None:
            return _error(
                "tracking_required",
                "carrier {} requires a non-empty tracking_number".format(carrier),
                "tracking_number",
            )
        return None

    def _check_first_stock(self, order: ReceivedPartOrder, lot: StockLot) -> Optional[dict]:
        if lot.part_number != order.part_number:
            return _error(
                "part_mismatch",
                "stock lot {} carries part number {}; part order {} v{} demands {}".format(
                    lot.lot_number, lot.part_number, order.part_order_id, order.version, order.part_number
                ),
                "lot_number",
            )
        if lot.condition != "AVAILABLE":
            return _error(
                "lot_not_issueable",
                "stock lot {} is in condition {}; only AVAILABLE stock may be reserved or shipped".format(
                    lot.lot_number, lot.condition
                ),
                "lot_number",
            )
        if self._is_expired(lot):
            return _error(
                "lot_not_issueable",
                "stock lot {} expired on {} and may not be issued".format(
                    lot.lot_number, lot.shelf_life_expiry
                ),
                "lot_number",
            )
        if order.certification_required == "8130_3" and lot.airworthiness_tag_number is None:
            return _error(
                "certification_mismatch",
                "part order {} v{} requires an 8130_3 tag but stock lot {} is untagged".format(
                    order.part_order_id, order.version, lot.lot_number
                ),
                "lot_number",
            )
        if order.certification_required == "NONE" and lot.airworthiness_tag_number is not None:
            return _error(
                "certification_mismatch",
                "part order {} v{} requires NONE certification but stock lot {} carries tag {}".format(
                    order.part_order_id, order.version, lot.lot_number, lot.airworthiness_tag_number
                ),
                "lot_number",
            )
        return None

    def _expected_tag(self, order: ReceivedPartOrder, lot: StockLot) -> Optional[str]:
        if order.certification_required == "8130_3":
            return lot.airworthiness_tag_number
        return None

    def _check_correction_stock(self, base, order, lot_number, quantity):
        lot = self.config.stock_lots.get(lot_number)
        if lot is None:
            return (
                _error(
                    "lot_not_found",
                    "stock lot {} does not exist; record the receipt first".format(lot_number),
                    "lot_number",
                ),
                None,
            )
        if lot.part_number != base.part_number:
            return (
                _error(
                    "part_mismatch",
                    "stock lot {} carries part number {} but shipment {} cites {}".format(
                        lot.lot_number, lot.part_number, base.shipment_confirmation_id, base.part_number
                    ),
                    "lot_number",
                ),
                None,
            )
        tag = self._expected_tag(order, lot)
        if order.certification_required == "8130_3" and tag is None:
            return (
                _error(
                    "certification_mismatch",
                    "part order {} v{} requires an 8130_3 tag but stock lot {} is untagged".format(
                        order.part_order_id, order.version, lot.lot_number
                    ),
                    "lot_number",
                ),
                None,
            )
        if order.certification_required == "NONE" and lot.airworthiness_tag_number is not None:
            return (
                _error(
                    "certification_mismatch",
                    "part order {} v{} requires NONE certification but stock lot {} carries tag {}".format(
                        order.part_order_id, order.version, lot.lot_number, lot.airworthiness_tag_number
                    ),
                    "lot_number",
                ),
                None,
            )

        reserved, committed = self._stock_maps()
        available = (
            lot.quantity_on_hand
            - reserved.get(lot.lot_number, 0)
            - committed.get(lot.lot_number, 0)
        )
        same_lot = lot.lot_number == base.lot_number
        if same_lot:
            # superseding the base version releases its commitment on this lot
            available += base.quantity_shipped
        issueable = lot.condition == "AVAILABLE" and not self._is_expired(lot)
        base_dt = _parse_instant(base.shipped_at)
        if not same_lot:
            if not issueable:
                return (
                    _error(
                        "lot_not_issueable",
                        "replacement stock lot {} is {} and cannot back a correction".format(
                            lot.lot_number,
                            "expired on {}".format(lot.shelf_life_expiry)
                            if self._is_expired(lot)
                            else "in condition {}".format(lot.condition),
                        ),
                        "lot_number",
                    ),
                    None,
                )
            lot_dt = _parse_instant(lot.received_at)
            if base_dt is not None and lot_dt is not None and lot_dt > base_dt:
                return (
                    _error(
                        "lot_received_after_shipment",
                        "stock lot {} was received at {} which is after the preserved shipped_at {}; "
                        "a replacement lot must have been on hand when the shipment left".format(
                            lot.lot_number, lot.received_at, base.shipped_at
                        ),
                        "lot_number",
                    ),
                    None,
                )
        else:
            if quantity > base.quantity_shipped and not issueable:
                return (
                    _error(
                        "lot_not_issueable",
                        "stock lot {} cannot be issued, so the corrected quantity {} may not exceed the shipped quantity {}".format(
                            lot.lot_number, quantity, base.quantity_shipped
                        ),
                        "lot_number",
                    ),
                    None,
                )
        if available < quantity:
            return (
                _error(
                    "insufficient_stock",
                    "stock lot {} has {} EA available after releasing the base commitment; {} EA requested".format(
                        lot.lot_number, available, quantity
                    ),
                    "quantity_shipped",
                ),
                None,
            )
        return None, tag

    def _check_correction_quantity(self, base, order, quantity) -> Optional[dict]:
        if self._order_is_current(order.part_order_id, order.version) and order.order_status == "OPEN":
            other = self._shipped_total_for_order(
                order.part_order_id, order.version, exclude_shipment_id=base.shipment_confirmation_id
            )
            if other + quantity > order.quantity:
                return _error(
                    "quantity_exceeds_order_remaining",
                    "part order {} v{} allows {} EA; {} EA already shipped elsewhere plus {} EA would exceed it".format(
                        order.part_order_id, order.version, order.quantity, other, quantity
                    ),
                    "quantity_shipped",
                )
            return None
        if quantity > base.quantity_shipped:
            return _error(
                "quantity_exceeds_base",
                "part order {} v{} is no longer current OPEN, so the corrected quantity {} may not exceed the base shipped quantity {}".format(
                    order.part_order_id, order.version, quantity, base.quantity_shipped
                ),
                "quantity_shipped",
            )
        return None

    # -- read serialisers --------------------------------------------------
    def _part_order_current(self, row: ReceivedPartOrder) -> bool:
        return self._order_is_current(row.part_order_id, row.version)

    def _part_order_view(self, row: ReceivedPartOrder) -> dict:
        return {
            "part_order_id": row.part_order_id,
            "version": row.version,
            "order_status": row.order_status,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "part_number": row.part_number,
            "description": row.description,
            "quantity": row.quantity,
            "unit": row.unit,
            "certification_required": row.certification_required,
            "required_by": row.required_by,
            "issued_at": row.issued_at,
            "received_at": row.received_at,
            "is_current": self._part_order_current(row),
        }

    def _lot_view(self, lot: StockLot, reserved: Dict[str, int], committed: Dict[str, int]) -> dict:
        held = reserved.get(lot.lot_number, 0)
        shipped = committed.get(lot.lot_number, 0)
        available = lot.quantity_on_hand - held - shipped
        active = []
        for row in self.config.reservations.values():
            if row.lot_number == lot.lot_number and row.status in ("HELD", "DRAFT"):
                active.append(
                    {
                        "reservation_id": row.reservation_id,
                        "part_order_id": row.part_order_id,
                        "part_order_version": row.part_order_version,
                        "quantity": row.quantity,
                        "status": row.status,
                    }
                )
        active.sort(key=lambda item: item["reservation_id"])
        return {
            "lot_number": lot.lot_number,
            "part_number": lot.part_number,
            "description": lot.description,
            "airworthiness_tag_number": lot.airworthiness_tag_number,
            "certificate_number": lot.certificate_number,
            "supplier_code": lot.supplier_code,
            "quantity_on_hand": lot.quantity_on_hand,
            "quantity_reserved": held,
            "quantity_committed": shipped,
            "quantity_available": available,
            "shelf_life_expiry": lot.shelf_life_expiry,
            "condition": lot.condition,
            "received_at": lot.received_at,
            "issueable": lot.condition == "AVAILABLE" and not self._is_expired(lot) and available > 0,
            "reservations": active,
        }

    def _draft_view(self, row: ShipmentDraft) -> dict:
        return {
            "draft_id": row.draft_id,
            "intent": row.intent,
            "status": row.status,
            "shipment_confirmation_id": row.shipment_confirmation_id,
            "base_version": row.base_version,
            "part_order_id": row.part_order_id,
            "part_order_version": row.part_order_version,
            "part_number": row.part_number,
            "quantity_shipped": row.quantity_shipped,
            "unit": row.unit,
            "lot_number": row.lot_number,
            "airworthiness_tag_number": row.airworthiness_tag_number,
            "carrier": row.carrier,
            "tracking_number": row.tracking_number,
            "shipped_at": row.shipped_at,
            "reservation_id": row.reservation_id,
            "exported_version": row.exported_version,
            "created_at": row.created_at,
        }

    def _shipment_view(self, row: ShipmentConfirmation) -> dict:
        current = self._current_shipment(row.shipment_confirmation_id)
        view = {name: getattr(row, name) for name in WIRE_FIELDS}
        view["exported_at"] = row.exported_at
        view["is_current"] = current is not None and current.version == row.version
        return view

    # ------------------------------------------------------------------
    # inbound wire
    # ------------------------------------------------------------------
    @tool
    def import_part_order(
        self,
        part_order_id: str,
        version: int,
        order_status: str,
        work_order_id: str,
        work_order_version: int,
        part_number: str,
        description: str,
        quantity: int,
        unit: str,
        certification_required: str,
        required_by: Annotated[str, Field(json_schema_extra={"format": "date"})],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import exactly one Stearman Aero part-order version from the handoff wire.

        This is the only inbound part-order path. Every wire value is preserved verbatim, the
        highest version held for a part_order_id becomes current, and an exact duplicate
        (part_order_id, version) is refused with no write. The cited work order is not
        cross-checked because Wichita Spares does not hold it.

        Args:
            part_order_id: Stearman Aero part-order business ID, exact string.
            version: Integer version of at least 1; the highest held becomes current.
            order_status: OPEN or CANCELLED; a current CANCELLED version withdraws demand.
            work_order_id: Cited Stearman Aero work-order business ID, preserved verbatim.
            work_order_version: Cited work-order version, an integer of at least 1.
            part_number: Exact part number demanded.
            description: Exact part description.
            quantity: Whole EA units ordered, an integer of at least 1.
            unit: Unit-of-measure code; must be EA.
            certification_required: 8130_3 or NONE; controls the tag a shipment may cite.
            required_by: Calendar date YYYY-MM-DD in America/Chicago; a late dispatch is allowed.
            issued_at: Timezone-aware ISO 8601 instant when Stearman Aero issued the order; must not
                be after current_time nor after the Chicago date of required_by.

        Returns:
            The stored version with all wire keys plus received_at and is_current, or an error
            envelope (code duplicate_version) leaving state unchanged.
        """
        pid = _as_str(part_order_id)
        if pid is None:
            return _error("invalid_part_order_id", "part_order_id must be a non-empty string", "part_order_id")
        ver = _as_int(version)
        if ver is None or ver < 1:
            return _error("invalid_version", "version must be an integer of at least 1", "version")
        if order_status not in ("OPEN", "CANCELLED"):
            return _error("invalid_order_status", "order_status must be OPEN or CANCELLED", "order_status")
        woid = _as_str(work_order_id)
        if woid is None:
            return _error(
                "invalid_work_order_id", "work_order_id must be a non-empty string", "work_order_id"
            )
        wover = _as_int(work_order_version)
        if wover is None or wover < 1:
            return _error(
                "invalid_work_order_version",
                "work_order_version must be an integer of at least 1",
                "work_order_version",
            )
        pn = _as_str(part_number)
        if pn is None:
            return _error("invalid_part_number", "part_number must be a non-empty string", "part_number")
        desc = _as_str(description)
        if desc is None:
            return _error("invalid_description", "description must be a non-empty string", "description")
        qty = _as_int(quantity)
        if qty is None or qty < 1:
            return _error("invalid_quantity", "quantity must be an integer of at least 1", "quantity")
        if unit != "EA":
            return _error("invalid_unit", "unit must be EA in this setting", "unit")
        if certification_required not in ("8130_3", "NONE"):
            return _error(
                "invalid_certification_required",
                "certification_required must be 8130_3 or NONE",
                "certification_required",
            )
        issued_dt = _parse_instant(issued_at)
        if issued_dt is None:
            return _error(
                "invalid_issued_at",
                "issued_at must be a timezone-aware ISO 8601 instant",
                "issued_at",
            )
        if issued_dt > self._now():
            return _error(
                "issued_at_in_future",
                "issued_at {} is after current_time {}".format(
                    issued_dt.isoformat(), self.config.current_time
                ),
                "issued_at",
            )
        required_date = _parse_date(required_by)
        if required_date is None:
            return _error(
                "invalid_required_by",
                "required_by must be a calendar date in YYYY-MM-DD form",
                "required_by",
            )
        if required_date < _chicago_date(issued_dt):
            return _error(
                "invalid_required_by",
                "required_by {} is before the America/Chicago calendar date of issued_at ({})".format(
                    required_date.isoformat(), _chicago_date(issued_dt).isoformat()
                ),
                "required_by",
            )
        key = _order_key(pid, ver)
        if key in self.config.part_orders:
            return _error(
                "duplicate_version",
                "Part order version already imported",
                "version",
            )

        row = ReceivedPartOrder(
            part_order_id=pid,
            version=ver,
            order_status=order_status,
            work_order_id=woid,
            work_order_version=wover,
            part_number=pn,
            description=desc,
            quantity=qty,
            unit=unit,
            certification_required=certification_required,
            required_by=required_date.isoformat(),
            issued_at=issued_dt.isoformat(),
            received_at=self.config.current_time,
            is_current=True,
        )
        self.config.part_orders[key] = row
        self._refresh_order_flags()
        return self._part_order_view(row)

    @tool
    def list_part_orders(
        self,
        part_order_id: Optional[str] = None,
        version: Optional[int] = None,
        order_status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported part-order versions with every wire value and a current marker.

        Sorted by part_order_id ascending then version descending; use it to obtain the exact
        part_order_id and version that reserve_stock needs.

        Args:
            part_order_id: Optional exact part-order business ID filter.
            version: Optional exact integer version filter of at least 1.
            order_status: Optional filter, OPEN or CANCELLED.
            current_only: When true, only the highest version held per part_order_id is returned.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items (each with all wire keys plus received_at and is_current), total, limit and
            offset. An empty result is a successful empty page.
        """
        current_flag = _as_bool(current_only)
        if current_flag is None:
            return _error("invalid_current_only", "current_only must be a boolean", "current_only")
        size = _as_int(limit)
        if size is None or size < 1 or size > 200:
            return _error("invalid_limit", "limit must be an integer from 1 to 200", "limit")
        start = _as_int(offset)
        if start is None or start < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")

        want_id = None
        if part_order_id is not None:
            want_id = _as_str(part_order_id)
            if want_id is None:
                return _error(
                    "invalid_part_order_id", "part_order_id must be a non-empty string", "part_order_id"
                )
        want_version = None
        if version is not None:
            want_version = _as_int(version)
            if want_version is None or want_version < 1:
                return _error("invalid_version", "version must be an integer of at least 1", "version")
        want_status = None
        if order_status is not None:
            if order_status not in ("OPEN", "CANCELLED"):
                return _error(
                    "invalid_order_status", "order_status must be OPEN or CANCELLED", "order_status"
                )
            want_status = order_status

        rows = list(self.config.part_orders.values())
        if want_id is not None:
            rows = [row for row in rows if row.part_order_id == want_id]
        if want_version is not None:
            rows = [row for row in rows if row.version == want_version]
        if want_status is not None:
            rows = [row for row in rows if row.order_status == want_status]
        if current_flag:
            rows = [row for row in rows if self._part_order_current(row)]
        rows.sort(key=lambda row: (row.part_order_id, -row.version))
        total = len(rows)
        page = rows[start : start + size]
        return {
            "items": [self._part_order_view(row) for row in page],
            "total": total,
            "limit": size,
            "offset": start,
        }

    # ------------------------------------------------------------------
    # stock
    # ------------------------------------------------------------------
    @tool
    def record_stock_receipt(
        self,
        part_number: str,
        description: str,
        lot_number: str,
        airworthiness_tag_number: Optional[str],
        certificate_number: Optional[str],
        supplier_code: str,
        quantity: int,
        shelf_life_expiry: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        condition: str = "AVAILABLE",
    ) -> dict:
        """Record a local tagged or untagged stock lot from receiving documentation.

        The lot becomes the only source of lot_number and airworthiness_tag_number a shipment
        may cite; the tag is copied from incoming documentation and never minted here.

        Args:
            part_number: Exact part number of the received stock.
            description: Exact stock description.
            lot_number: Exact local lot identifier, unique across all stock.
            airworthiness_tag_number: Exact 8130-3 tag number from the incoming documentation, or
                null for untagged stock.
            certificate_number: Upstream certificate number; required non-empty when a tag is
                given, may be null for untagged stock.
            supplier_code: Upstream supplier code recorded at receipt.
            quantity: Whole EA units received, an integer of at least 1.
            shelf_life_expiry: Last issueable date YYYY-MM-DD in America/Chicago, or null for no
                limit; a past date is accepted and the lot is expired immediately.
            condition: AVAILABLE or QUARANTINE; defaults to AVAILABLE.

        Returns:
            The stock lot with derived quantity_reserved, quantity_committed, quantity_available,
            issueable and an empty reservations list, or an error envelope (duplicate_lot) with
            no write.
        """
        pn = _as_str(part_number)
        if pn is None:
            return _error("invalid_part_number", "part_number must be a non-empty string", "part_number")
        desc = _as_str(description)
        if desc is None:
            return _error("invalid_description", "description must be a non-empty string", "description")
        lot_no = _as_str(lot_number)
        if lot_no is None:
            return _error("invalid_lot_number", "lot_number must be a non-empty string", "lot_number")
        supplier = _as_str(supplier_code)
        if supplier is None:
            return _error(
                "invalid_supplier_code", "supplier_code must be a non-empty string", "supplier_code"
            )
        qty = _as_int(quantity)
        if qty is None or qty < 1:
            return _error("invalid_quantity", "quantity must be an integer of at least 1", "quantity")
        if condition not in ("AVAILABLE", "QUARANTINE"):
            return _error(
                "invalid_condition", "condition must be AVAILABLE or QUARANTINE", "condition"
            )

        tag = None
        if airworthiness_tag_number is not None:
            tag = _as_str(airworthiness_tag_number)
            if tag is None:
                return _error(
                    "invalid_airworthiness_tag_number",
                    "airworthiness_tag_number must be a non-empty string or null",
                    "airworthiness_tag_number",
                )
        certificate = None
        if certificate_number is not None:
            certificate = _as_str(certificate_number)
            if certificate is None:
                return _error(
                    "invalid_certificate_number",
                    "certificate_number must be a non-empty string or null",
                    "certificate_number",
                )
        if tag is not None and certificate is None:
            return _error(
                "certificate_required_for_tag",
                "a tagged lot requires a non-empty certificate_number from its documentation",
                "certificate_number",
            )
        expiry = None
        if shelf_life_expiry is not None:
            parsed = _parse_date(shelf_life_expiry)
            if parsed is None:
                return _error(
                    "invalid_shelf_life_expiry",
                    "shelf_life_expiry must be a calendar date in YYYY-MM-DD form or null",
                    "shelf_life_expiry",
                )
            expiry = parsed.isoformat()
        if lot_no in self.config.stock_lots:
            return _error(
                "duplicate_lot",
                "stock lot {} already exists; use adjust_stock to correct it".format(lot_no),
                "lot_number",
            )

        lot = StockLot(
            lot_number=lot_no,
            part_number=pn,
            description=desc,
            airworthiness_tag_number=tag,
            certificate_number=certificate,
            supplier_code=supplier,
            quantity_on_hand=qty,
            shelf_life_expiry=expiry,
            condition=condition,
            received_at=self.config.current_time,
        )
        self.config.stock_lots[lot_no] = lot
        reserved, committed = self._stock_maps()
        return self._lot_view(lot, reserved, committed)

    @tool
    def list_stock(
        self,
        part_number: Optional[str] = None,
        lot_number: Optional[str] = None,
        condition: Optional[str] = None,
        issueable_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stock lots with on-hand, reserved, committed and available EA quantities.

        Expiry and availability are computed from current_time and the live reservations and
        current SHIPPED shipments; the read never persists them.

        Args:
            part_number: Optional exact part-number filter.
            lot_number: Optional exact lot-number filter.
            condition: Optional filter, AVAILABLE or QUARANTINE.
            issueable_only: When true, only lots with AVAILABLE condition, unexpired shelf life
                and positive available quantity are returned.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items (stock fields plus issueable and active HELD/DRAFT reservations), total, limit
            and offset, sorted by part_number then lot_number.
        """
        only_issueable = _as_bool(issueable_only)
        if only_issueable is None:
            return _error(
                "invalid_issueable_only", "issueable_only must be a boolean", "issueable_only"
            )
        size = _as_int(limit)
        if size is None or size < 1 or size > 200:
            return _error("invalid_limit", "limit must be an integer from 1 to 200", "limit")
        start = _as_int(offset)
        if start is None or start < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")
        want_part = None
        if part_number is not None:
            want_part = _as_str(part_number)
            if want_part is None:
                return _error("invalid_part_number", "part_number must be a non-empty string", "part_number")
        want_lot = None
        if lot_number is not None:
            want_lot = _as_str(lot_number)
            if want_lot is None:
                return _error("invalid_lot_number", "lot_number must be a non-empty string", "lot_number")
        want_condition = None
        if condition is not None:
            if condition not in ("AVAILABLE", "QUARANTINE"):
                return _error(
                    "invalid_condition", "condition must be AVAILABLE or QUARANTINE", "condition"
                )
            want_condition = condition

        reserved, committed = self._stock_maps()
        items = []
        for key in sorted(self.config.stock_lots.keys()):
            lot = self.config.stock_lots[key]
            if want_part is not None and lot.part_number != want_part:
                continue
            if want_lot is not None and lot.lot_number != want_lot:
                continue
            if want_condition is not None and lot.condition != want_condition:
                continue
            view = self._lot_view(lot, reserved, committed)
            if only_issueable and not view["issueable"]:
                continue
            items.append(view)
        items.sort(key=lambda item: (item["part_number"], item["lot_number"]))
        total = len(items)
        page = items[start : start + size]
        return {"items": page, "total": total, "limit": size, "offset": start}

    @tool
    def adjust_stock(
        self,
        lot_number: str,
        new_lot_number: Optional[str] = None,
        part_number: Optional[str] = None,
        description: Optional[str] = None,
        airworthiness_tag_number: Optional[str] = _UNSET,
        certificate_number: Optional[str] = _UNSET,
        supplier_code: Optional[str] = None,
        quantity_on_hand: Optional[int] = None,
        shelf_life_expiry: Optional[str] = _UNSET,
        condition: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed stock receipt while protecting reservations and shipped evidence.

        Omitted fields are unchanged; an explicit null clears a nullable tag, certificate or
        shelf-life date. The lot identifier and part number may change only while no reservation
        and no shipment of any version cites the lot. Tag corrections never rewrite exported
        shipment versions: export a correction draft to publish the corrected tag.

        Args:
            lot_number: Exact lot identifier of the stock row to correct.
            new_lot_number: Optional replacement lot identifier; must be unique and uncited.
            part_number: Optional corrected part number; allowed only while the lot is uncited.
            description: Optional corrected stock description.
            airworthiness_tag_number: Optional corrected tag; null clears it; omit to keep it.
            certificate_number: Optional corrected upstream certificate; null clears it.
            supplier_code: Optional corrected upstream supplier code.
            quantity_on_hand: Optional corrected total; may not fall below reserved plus committed.
            shelf_life_expiry: Optional corrected last issueable date YYYY-MM-DD in America/Chicago;
                null clears the limit; omit to keep it.
            condition: Optional corrected condition, AVAILABLE or QUARANTINE.

        Returns:
            The updated stock lot with derived quantities and active reservations, or an error
            envelope (lot_not_found, duplicate_lot, lot_referenced, quantity_below_allocated,
            no_changes) leaving state unchanged.
        """
        lot_no = _as_str(lot_number)
        if lot_no is None:
            return _error("invalid_lot_number", "lot_number must be a non-empty string", "lot_number")
        lot = self.config.stock_lots.get(lot_no)
        if lot is None:
            return _error("lot_not_found", "stock lot {} does not exist".format(lot_no), "lot_number")

        touch_tag = airworthiness_tag_number is not _UNSET
        touch_certificate = certificate_number is not _UNSET
        touch_expiry = shelf_life_expiry is not _UNSET
        touched = any(
            [
                new_lot_number is not None,
                part_number is not None,
                description is not None,
                supplier_code is not None,
                quantity_on_hand is not None,
                condition is not None,
                touch_tag,
                touch_certificate,
                touch_expiry,
            ]
        )
        if not touched:
            return _error(
                "no_changes",
                "supply at least one field to correct; every optional field was omitted",
                None,
            )

        cited = any(
            row.lot_number == lot_no for row in self.config.reservations.values()
        ) or any(row.lot_number == lot_no for row in self.config.shipments.values())

        new_lot = lot.lot_number
        if new_lot_number is not None:
            candidate = _as_str(new_lot_number)
            if candidate is None:
                return _error(
                    "invalid_new_lot_number", "new_lot_number must be a non-empty string", "new_lot_number"
                )
            if candidate != lot.lot_number:
                if cited:
                    return _error(
                        "lot_referenced",
                        "lot {} is cited by a reservation or shipment, so its identifier cannot change".format(
                            lot.lot_number
                        ),
                        "new_lot_number",
                    )
                if candidate in self.config.stock_lots:
                    return _error(
                        "duplicate_lot",
                        "stock lot {} already exists".format(candidate),
                        "new_lot_number",
                    )
                new_lot = candidate

        new_part = lot.part_number
        if part_number is not None:
            candidate = _as_str(part_number)
            if candidate is None:
                return _error("invalid_part_number", "part_number must be a non-empty string", "part_number")
            if candidate != lot.part_number and cited:
                return _error(
                    "lot_referenced",
                    "lot {} is cited by a reservation or shipment, so its part number cannot change".format(
                        lot.lot_number
                    ),
                    "part_number",
                )
            new_part = candidate

        new_description = lot.description
        if description is not None:
            candidate = _as_str(description)
            if candidate is None:
                return _error("invalid_description", "description must be a non-empty string", "description")
            new_description = candidate

        new_supplier = lot.supplier_code
        if supplier_code is not None:
            candidate = _as_str(supplier_code)
            if candidate is None:
                return _error(
                    "invalid_supplier_code", "supplier_code must be a non-empty string", "supplier_code"
                )
            new_supplier = candidate

        new_tag = lot.airworthiness_tag_number
        if touch_tag:
            if airworthiness_tag_number is None:
                new_tag = None
            else:
                candidate = _as_str(airworthiness_tag_number)
                if candidate is None:
                    return _error(
                        "invalid_airworthiness_tag_number",
                        "airworthiness_tag_number must be a non-empty string or null",
                        "airworthiness_tag_number",
                    )
                new_tag = candidate

        new_certificate = lot.certificate_number
        if touch_certificate:
            if certificate_number is None:
                new_certificate = None
            else:
                candidate = _as_str(certificate_number)
                if candidate is None:
                    return _error(
                        "invalid_certificate_number",
                        "certificate_number must be a non-empty string or null",
                        "certificate_number",
                    )
                new_certificate = candidate
        if new_tag is not None and new_certificate is None:
            return _error(
                "certificate_required_for_tag",
                "a tagged lot requires a non-empty certificate_number; supply both or clear the tag",
                "certificate_number",
            )

        new_expiry = lot.shelf_life_expiry
        if touch_expiry:
            if shelf_life_expiry is None:
                new_expiry = None
            else:
                parsed = _parse_date(shelf_life_expiry)
                if parsed is None:
                    return _error(
                        "invalid_shelf_life_expiry",
                        "shelf_life_expiry must be a calendar date in YYYY-MM-DD form or null",
                        "shelf_life_expiry",
                    )
                new_expiry = parsed.isoformat()

        reserved, committed = self._stock_maps()
        allocated = reserved.get(lot.lot_number, 0) + committed.get(lot.lot_number, 0)
        new_on_hand = lot.quantity_on_hand
        if quantity_on_hand is not None:
            candidate = _as_int(quantity_on_hand)
            if candidate is None or candidate < 0:
                return _error(
                    "invalid_quantity_on_hand",
                    "quantity_on_hand must be an integer of at least 0",
                    "quantity_on_hand",
                )
            if candidate < allocated:
                return _error(
                    "quantity_below_allocated",
                    "quantity_on_hand {} is below reserved {} plus committed {} EA for lot {}".format(
                        candidate,
                        reserved.get(lot.lot_number, 0),
                        committed.get(lot.lot_number, 0),
                        lot.lot_number,
                    ),
                    "quantity_on_hand",
                )
            new_on_hand = candidate

        new_condition = lot.condition
        if condition is not None:
            if condition not in ("AVAILABLE", "QUARANTINE"):
                return _error(
                    "invalid_condition", "condition must be AVAILABLE or QUARANTINE", "condition"
                )
            new_condition = condition

        lot.part_number = new_part
        lot.description = new_description
        lot.airworthiness_tag_number = new_tag
        lot.certificate_number = new_certificate
        lot.supplier_code = new_supplier
        lot.quantity_on_hand = new_on_hand
        lot.shelf_life_expiry = new_expiry
        lot.condition = new_condition
        if new_lot != lot.lot_number:
            del self.config.stock_lots[lot.lot_number]
            lot.lot_number = new_lot
            self.config.stock_lots[new_lot] = lot
        reserved, committed = self._stock_maps()
        return self._lot_view(lot, reserved, committed)

    @tool
    def reserve_stock(
        self,
        part_order_id: str,
        part_order_version: int,
        lot_number: str,
        quantity: int,
    ) -> dict:
        """Allocate whole units of one issueable stock lot to a current OPEN part-order version.

        The lot must match the ordered part number, be AVAILABLE, unexpired at the current
        America/Chicago date and carry exactly the certification basis the order demands. The
        requested quantity must fit both the order's remaining demand and the lot's available EA.

        Args:
            part_order_id: Part-order business ID to reserve against.
            part_order_version: Exact part-order version, at least 1, which must be current OPEN.
            lot_number: Exact stock lot to allocate.
            quantity: Whole EA units to reserve, at least 1.

        Returns:
            The HELD reservation with reservation_id, part_order_id, part_order_version,
            lot_number, quantity, status and created_at; pass reservation_id to
            create_shipment_draft. A refusal leaves state unchanged.
        """
        pid = _as_str(part_order_id)
        if pid is None:
            return _error("invalid_part_order_id", "part_order_id must be a non-empty string", "part_order_id")
        ver = _as_int(part_order_version)
        if ver is None or ver < 1:
            return _error(
                "invalid_part_order_version",
                "part_order_version must be an integer of at least 1",
                "part_order_version",
            )
        lot_no = _as_str(lot_number)
        if lot_no is None:
            return _error("invalid_lot_number", "lot_number must be a non-empty string", "lot_number")
        qty = _as_int(quantity)
        if qty is None or qty < 1:
            return _error("invalid_quantity", "quantity must be an integer of at least 1", "quantity")

        order = self._order(pid, ver)
        if order is None:
            return _error(
                "part_order_not_found",
                "part order {} v{} has not been imported".format(pid, ver),
                "part_order_version",
            )
        if not self._order_is_current(pid, ver) or order.order_status != "OPEN":
            return _error(
                "order_not_current_open",
                "part order {} v{} is {} and {}; only the current OPEN version may be reserved".format(
                    pid,
                    ver,
                    "superseded" if not self._order_is_current(pid, ver) else "current",
                    order.order_status,
                ),
                "part_order_version",
            )
        lot = self.config.stock_lots.get(lot_no)
        if lot is None:
            return _error("lot_not_found", "stock lot {} does not exist".format(lot_no), "lot_number")
        if lot.part_number != order.part_number:
            return _error(
                "part_mismatch",
                "stock lot {} carries part number {}; part order {} v{} demands {}".format(
                    lot.lot_number, lot.part_number, pid, ver, order.part_number
                ),
                "lot_number",
            )
        stock_error = self._check_first_stock(order, lot)
        if stock_error is not None:
            return stock_error
        remaining = (
            order.quantity
            - self._shipped_total_for_order(pid, ver)
            - self._active_reserved_for_order(pid, ver)
        )
        if qty > remaining:
            return _error(
                "quantity_exceeds_order_remaining",
                "part order {} v{} has {} EA of unreserved demand; {} EA requested".format(
                    pid, ver, remaining, qty
                ),
                "quantity",
            )
        reserved, committed = self._stock_maps()
        available = (
            lot.quantity_on_hand
            - reserved.get(lot.lot_number, 0)
            - committed.get(lot.lot_number, 0)
        )
        if available < qty:
            return _error(
                "insufficient_stock",
                "stock lot {} has {} EA available; {} EA requested".format(lot.lot_number, available, qty),
                "quantity",
            )

        reservation_id = self._allocate_reservation_id()
        row = StockReservation(
            reservation_id=reservation_id,
            part_order_id=pid,
            part_order_version=ver,
            lot_number=lot.lot_number,
            quantity=qty,
            status="HELD",
            created_at=self.config.current_time,
        )
        self.config.reservations[reservation_id] = row
        return {
            "reservation_id": row.reservation_id,
            "part_order_id": row.part_order_id,
            "part_order_version": row.part_order_version,
            "lot_number": row.lot_number,
            "quantity": row.quantity,
            "status": row.status,
            "created_at": row.created_at,
        }

    @tool
    def release_order_reservation(self, part_order_id: str, part_order_version: int) -> dict:
        """Release every HELD reservation for one exact part-order version.

        Used when demand is cancelled or superseded. A DRAFT reservation blocks the release
        because an unsent draft still holds it; discard that draft first. CONSUMED and already
        RELEASED rows are untouched, and exported shipments are unaffected.

        Args:
            part_order_id: Part-order business ID whose HELD reservations are released.
            part_order_version: Exact part-order version, an integer of at least 1.

        Returns:
            part_order_id, part_order_version, released_count, released_quantity and the released
            reservation rows (reservation_id, lot_number, quantity, status). Refusals write nothing.
        """
        pid = _as_str(part_order_id)
        if pid is None:
            return _error("invalid_part_order_id", "part_order_id must be a non-empty string", "part_order_id")
        ver = _as_int(part_order_version)
        if ver is None or ver < 1:
            return _error(
                "invalid_part_order_version",
                "part_order_version must be an integer of at least 1",
                "part_order_version",
            )
        rows = [
            row
            for row in self.config.reservations.values()
            if row.part_order_id == pid and row.part_order_version == ver
        ]
        if any(row.status == "DRAFT" for row in rows):
            return _error(
                "draft_reservation_active",
                "part order {} v{} has a DRAFT reservation held by an unsent shipment draft; discard "
                "or export that draft first".format(pid, ver),
                "part_order_version",
            )
        held = sorted([row for row in rows if row.status == "HELD"], key=lambda row: row.reservation_id)
        if not held:
            return _error(
                "no_active_reservation",
                "part order {} v{} has no HELD reservation to release".format(pid, ver),
                "part_order_version",
            )
        released = []
        total = 0
        for row in held:
            row.status = "RELEASED"
            total += row.quantity
            released.append(
                {
                    "reservation_id": row.reservation_id,
                    "lot_number": row.lot_number,
                    "quantity": row.quantity,
                    "status": row.status,
                }
            )
        return {
            "part_order_id": pid,
            "part_order_version": ver,
            "released_count": len(released),
            "released_quantity": total,
            "reservations": released,
        }

    # ------------------------------------------------------------------
    # shipment drafts
    # ------------------------------------------------------------------
    @tool
    def create_shipment_draft(
        self,
        shipment_confirmation_id: str,
        reservation_id: str,
        carrier: str,
        tracking_number: Optional[str],
        shipped_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Assemble an unsent FIRST shipment draft from a HELD reservation.

        Nothing is exported and no stock moves until export_shipment_confirmation runs. The
        reservation's part-order version must still be current OPEN, the lot must still match the
        order's part number, condition, expiry and certification basis, and shipped_at must not
        be after current_time nor before the order or the lot receipt.

        Args:
            shipment_confirmation_id: New business ID for the FIRST shipment; must not exist in any
                shipment version or active FIRST draft.
            reservation_id: Reservation identifier returned by reserve_stock; must be HELD.
            carrier: Carrier label from list_reference_data: FedEx, UPS or
                WICHITA_SPARES_OWN_DRIVER.
            tracking_number: Carrier tracking number; required non-empty for FedEx and UPS, and
                must be null for WICHITA_SPARES_OWN_DRIVER.
            shipped_at: Timezone-aware ISO 8601 dispatch instant.

        Returns:
            The draft with draft_id, candidate wire values, reservation_id and created_at; pass
            draft_id to update_shipment_draft, discard_shipment_draft or
            export_shipment_confirmation. A refusal leaves the reservation HELD and writes nothing.
        """
        sid = _as_str(shipment_confirmation_id)
        if sid is None:
            return _error(
                "invalid_shipment_confirmation_id",
                "shipment_confirmation_id must be a non-empty string",
                "shipment_confirmation_id",
            )
        rid = _as_str(reservation_id)
        if rid is None:
            return _error(
                "invalid_reservation_id", "reservation_id must be a non-empty string", "reservation_id"
            )
        carrier_label = _as_str(carrier)
        if carrier_label is None:
            return _error("invalid_carrier", "carrier must be a non-empty carrier label", "carrier")
        tracking_error = self._tracking_error(carrier_label, tracking_number)
        if tracking_error is not None:
            return tracking_error
        shipped_dt = _parse_instant(shipped_at)
        if shipped_dt is None:
            return _error(
                "invalid_shipped_at",
                "shipped_at must be a timezone-aware ISO 8601 instant",
                "shipped_at",
            )
        if any(row.shipment_confirmation_id == sid for row in self.config.shipments.values()):
            return _error(
                "duplicate_shipment_id",
                "shipment confirmation {} already exists; a new business ID is required for a new dispatch".format(
                    sid
                ),
                "shipment_confirmation_id",
            )
        for row in self.config.drafts.values():
            if row.status == "DRAFT" and row.intent == "FIRST" and row.shipment_confirmation_id == sid:
                return _error(
                    "duplicate_shipment_id",
                    "shipment confirmation {} is already held by active draft {}".format(sid, row.draft_id),
                    "shipment_confirmation_id",
                )
        reservation = self.config.reservations.get(rid)
        if reservation is None:
            return _error(
                "reservation_not_found",
                "reservation {} does not exist; reserve_stock first".format(rid),
                "reservation_id",
            )
        if reservation.status != "HELD":
            return _error(
                "reservation_not_held",
                "reservation {} is {} and cannot start a new shipment draft".format(rid, reservation.status),
                "reservation_id",
            )
        order = self._order(reservation.part_order_id, reservation.part_order_version)
        if order is None:
            return _error(
                "part_order_not_found",
                "reservation {} cites part order {} v{}, which is not held".format(
                    rid, reservation.part_order_id, reservation.part_order_version
                ),
                "reservation_id",
            )
        if not self._order_is_current(order.part_order_id, order.version) or order.order_status != "OPEN":
            return _error(
                "order_not_current_open",
                "part order {} v{} is no longer the current OPEN version, so reservation {} cannot be shipped".format(
                    order.part_order_id, order.version, rid
                ),
                "reservation_id",
            )
        lot = self.config.stock_lots.get(reservation.lot_number)
        if lot is None:
            return _error(
                "lot_not_found",
                "stock lot {} does not exist".format(reservation.lot_number),
                "reservation_id",
            )
        stock_error = self._check_first_stock(order, lot)
        if stock_error is not None:
            return stock_error
        order_dt = _parse_instant(order.issued_at)
        if order_dt is not None and shipped_dt < order_dt:
            return _error(
                "shipped_at_before_order",
                "shipped_at {} is before part order {} v{} was issued at {}".format(
                    shipped_dt.isoformat(), order.part_order_id, order.version, order.issued_at
                ),
                "shipped_at",
            )
        lot_dt = _parse_instant(lot.received_at)
        if lot_dt is not None and shipped_dt < lot_dt:
            return _error(
                "shipped_at_before_stock_receipt",
                "shipped_at {} is before stock lot {} was received at {}".format(
                    shipped_dt.isoformat(), lot.lot_number, lot.received_at
                ),
                "shipped_at",
            )
        if shipped_dt > self._now():
            return _error(
                "shipped_at_in_future",
                "shipped_at {} is after current_time {}".format(shipped_dt.isoformat(), self.config.current_time),
                "shipped_at",
            )
        reserved, committed = self._stock_maps()
        available = (
            lot.quantity_on_hand
            - reserved.get(lot.lot_number, 0)
            - committed.get(lot.lot_number, 0)
        )
        if available < 0:
            return _error(
                "insufficient_stock",
                "stock lot {} has {} EA available and cannot cover the draft".format(
                    lot.lot_number, available
                ),
                "reservation_id",
            )

        draft_id = self._allocate_draft_id()
        draft = ShipmentDraft(
            draft_id=draft_id,
            intent="FIRST",
            status="DRAFT",
            shipment_confirmation_id=sid,
            base_version=None,
            part_order_id=order.part_order_id,
            part_order_version=order.version,
            part_number=order.part_number,
            quantity_shipped=reservation.quantity,
            unit="EA",
            lot_number=lot.lot_number,
            airworthiness_tag_number=self._expected_tag(order, lot),
            carrier=carrier_label,
            tracking_number=tracking_number,
            shipped_at=shipped_dt.isoformat(),
            reservation_id=rid,
            exported_version=None,
            created_at=self.config.current_time,
        )
        self.config.drafts[draft_id] = draft
        reservation.status = "DRAFT"
        return self._draft_view(draft)

    @tool
    def create_shipment_correction_draft(
        self,
        shipment_confirmation_id: str,
        lot_number: str,
        quantity_shipped: int,
        carrier: str,
        tracking_number: Optional[str],
    ) -> dict:
        """Clone the current SHIPPED version into an unsent correction that keeps its identity.

        The business ID, cited part order and version, part number and shipped_at are preserved;
        only carrier, tracking, cited lot, quantity and its derived tag may change. Changing
        shipped_at, the cited part-order version or the part number requires a terminal
        cancellation plus a fresh shipment under a new ID.

        Args:
            shipment_confirmation_id: Business ID of the current SHIPPED version to correct.
            lot_number: Stock lot to cite; must match the shipped part number and the order's
                certification basis.
            quantity_shipped: Corrected whole EA quantity, an integer of at least 1.
            carrier: Carrier label from list_reference_data.
            tracking_number: Carrier tracking number; required non-empty for FedEx and UPS, and
                must be null for WICHITA_SPARES_OWN_DRIVER.

        Returns:
            The CORRECTION draft with base_version, the candidate wire values and draft_id for
            update, discard or export. A refusal writes nothing.
        """
        sid = _as_str(shipment_confirmation_id)
        if sid is None:
            return _error(
                "invalid_shipment_confirmation_id",
                "shipment_confirmation_id must be a non-empty string",
                "shipment_confirmation_id",
            )
        lot_no = _as_str(lot_number)
        if lot_no is None:
            return _error("invalid_lot_number", "lot_number must be a non-empty string", "lot_number")
        qty = _as_int(quantity_shipped)
        if qty is None or qty < 1:
            return _error(
                "invalid_quantity_shipped",
                "quantity_shipped must be an integer of at least 1",
                "quantity_shipped",
            )
        carrier_label = _as_str(carrier)
        if carrier_label is None:
            return _error("invalid_carrier", "carrier must be a non-empty carrier label", "carrier")
        tracking_error = self._tracking_error(carrier_label, tracking_number)
        if tracking_error is not None:
            return tracking_error
        base = self._current_shipment(sid)
        if base is None:
            return _error(
                "shipment_not_found",
                "shipment confirmation {} has not been exported".format(sid),
                "shipment_confirmation_id",
            )
        if base.shipment_status != "SHIPPED":
            return _error(
                "shipment_terminal",
                "shipment confirmation {} v{} is CANCELLED and terminal; correct the replacement shipment instead".format(
                    sid, base.version
                ),
                "shipment_confirmation_id",
            )
        for row in self.config.drafts.values():
            if row.status == "DRAFT" and row.shipment_confirmation_id == sid:
                return _error(
                    "draft_exists",
                    "shipment confirmation {} already has active draft {}".format(sid, row.draft_id),
                    "shipment_confirmation_id",
                )
        order = self._order(base.part_order_id, base.part_order_version)
        if order is None:
            return _error(
                "part_order_not_found",
                "shipment {} cites part order {} v{}, which is not held".format(
                    sid, base.part_order_id, base.part_order_version
                ),
                "shipment_confirmation_id",
            )
        stock_error, tag = self._check_correction_stock(base, order, lot_no, qty)
        if stock_error is not None:
            return stock_error
        quantity_error = self._check_correction_quantity(base, order, qty)
        if quantity_error is not None:
            return quantity_error

        draft_id = self._allocate_draft_id()
        draft = ShipmentDraft(
            draft_id=draft_id,
            intent="CORRECTION",
            status="DRAFT",
            shipment_confirmation_id=sid,
            base_version=base.version,
            part_order_id=base.part_order_id,
            part_order_version=base.part_order_version,
            part_number=base.part_number,
            quantity_shipped=qty,
            unit=base.unit,
            lot_number=lot_no,
            airworthiness_tag_number=tag,
            carrier=carrier_label,
            tracking_number=tracking_number,
            shipped_at=base.shipped_at,
            reservation_id=None,
            exported_version=None,
            created_at=self.config.current_time,
        )
        self.config.drafts[draft_id] = draft
        return self._draft_view(draft)

    @tool
    def create_shipment_cancellation_draft(self, shipment_confirmation_id: str) -> dict:
        """Clone the current SHIPPED version into an unsent terminal CANCELLED version.

        Every wire value is cloned; exporting the draft retires the business ID without deleting
        history and releases the stock commitment. The cited part order need not be current OPEN.

        Args:
            shipment_confirmation_id: Business ID of the current SHIPPED version to cancel.

        Returns:
            The CANCELLATION draft with base_version, the cloned wire values and draft_id for
            update, discard or export. A refusal writes nothing.
        """
        sid = _as_str(shipment_confirmation_id)
        if sid is None:
            return _error(
                "invalid_shipment_confirmation_id",
                "shipment_confirmation_id must be a non-empty string",
                "shipment_confirmation_id",
            )
        base = self._current_shipment(sid)
        if base is None:
            return _error(
                "shipment_not_found",
                "shipment confirmation {} has not been exported".format(sid),
                "shipment_confirmation_id",
            )
        if base.shipment_status != "SHIPPED":
            return _error(
                "shipment_terminal",
                "shipment confirmation {} v{} is CANCELLED and terminal".format(sid, base.version),
                "shipment_confirmation_id",
            )
        for row in self.config.drafts.values():
            if row.status == "DRAFT" and row.shipment_confirmation_id == sid:
                return _error(
                    "draft_exists",
                    "shipment confirmation {} already has active draft {}".format(sid, row.draft_id),
                    "shipment_confirmation_id",
                )
        draft_id = self._allocate_draft_id()
        draft = ShipmentDraft(
            draft_id=draft_id,
            intent="CANCELLATION",
            status="DRAFT",
            shipment_confirmation_id=sid,
            base_version=base.version,
            part_order_id=base.part_order_id,
            part_order_version=base.part_order_version,
            part_number=base.part_number,
            quantity_shipped=base.quantity_shipped,
            unit=base.unit,
            lot_number=base.lot_number,
            airworthiness_tag_number=base.airworthiness_tag_number,
            carrier=base.carrier,
            tracking_number=base.tracking_number,
            shipped_at=base.shipped_at,
            reservation_id=None,
            exported_version=None,
            created_at=self.config.current_time,
        )
        self.config.drafts[draft_id] = draft
        return self._draft_view(draft)

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = _UNSET,
        shipped_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Edit an unsent draft's carrier, tracking number or FIRST dispatch instant.

        Omitted fields are unchanged and an explicit null clears the tracking number. Tracking
        must be null exactly for the own-driver carrier and non-empty for FedEx or UPS. Only FIRST
        drafts may change shipped_at; for corrections and cancellations the preserved dispatch
        instant cannot change.

        Args:
            draft_id: Local draft identifier to edit; the draft must be DRAFT.
            carrier: Optional replacement carrier label from list_reference_data.
            tracking_number: Optional replacement tracking number; null clears it; omit to keep it.
            shipped_at: Optional replacement dispatch instant; FIRST drafts only, not after
                current_time and not before the order or the lot receipt.

        Returns:
            The updated draft with every candidate wire value, or an error envelope
            (draft_not_found, draft_not_editable, no_changes, event_time_change_requires_new_id)
            with no stock or wire effect.
        """
        did = _as_str(draft_id)
        if did is None:
            return _error("invalid_draft_id", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.drafts.get(did)
        if draft is None:
            return _error("draft_not_found", "shipment draft {} does not exist".format(did), "draft_id")
        if draft.status != "DRAFT":
            return _error(
                "draft_not_editable",
                "shipment draft {} is {} and can no longer be edited".format(did, draft.status),
                "draft_id",
            )
        touch_tracking = tracking_number is not _UNSET
        if carrier is None and shipped_at is None and not touch_tracking:
            return _error(
                "no_changes", "supply carrier, tracking_number or shipped_at to edit the draft", None
            )

        new_carrier = draft.carrier
        if carrier is not None:
            candidate = _as_str(carrier)
            if candidate is None:
                return _error("invalid_carrier", "carrier must be a non-empty carrier label", "carrier")
            new_carrier = candidate
        new_tracking = draft.tracking_number
        if touch_tracking:
            if tracking_number is None:
                new_tracking = None
            else:
                candidate = _as_str(tracking_number)
                if candidate is None:
                    return _error(
                        "invalid_tracking_number",
                        "tracking_number must be a non-empty string or null",
                        "tracking_number",
                    )
                new_tracking = candidate
        tracking_error = self._tracking_error(new_carrier, new_tracking)
        if tracking_error is not None:
            return tracking_error

        new_shipped_at = draft.shipped_at
        if shipped_at is not None:
            parsed = _parse_instant(shipped_at)
            if parsed is None:
                return _error(
                    "invalid_shipped_at",
                    "shipped_at must be a timezone-aware ISO 8601 instant",
                    "shipped_at",
                )
            current_dt = _parse_instant(draft.shipped_at)
            if draft.intent != "FIRST":
                if current_dt is None or parsed != current_dt:
                    return _error(
                        "event_time_change_requires_new_id",
                        "a {} draft must preserve the exported shipped_at {}; export a terminal "
                        "CANCELLED version and a fresh shipment under a new ID instead".format(
                            draft.intent, draft.shipped_at
                        ),
                        "shipped_at",
                    )
            else:
                if parsed > self._now():
                    return _error(
                        "shipped_at_in_future",
                        "shipped_at {} is after current_time {}".format(
                            parsed.isoformat(), self.config.current_time
                        ),
                        "shipped_at",
                    )
                order = self._order(draft.part_order_id, draft.part_order_version)
                if order is not None:
                    order_dt = _parse_instant(order.issued_at)
                    if order_dt is not None and parsed < order_dt:
                        return _error(
                            "shipped_at_before_order",
                            "shipped_at {} is before part order {} v{} was issued at {}".format(
                                parsed.isoformat(), order.part_order_id, order.version, order.issued_at
                            ),
                            "shipped_at",
                        )
                lot = self.config.stock_lots.get(draft.lot_number)
                if lot is not None:
                    lot_dt = _parse_instant(lot.received_at)
                    if lot_dt is not None and parsed < lot_dt:
                        return _error(
                            "shipped_at_before_stock_receipt",
                            "shipped_at {} is before stock lot {} was received at {}".format(
                                parsed.isoformat(), lot.lot_number, lot.received_at
                            ),
                            "shipped_at",
                        )
                new_shipped_at = parsed.isoformat()

        draft.carrier = new_carrier
        draft.tracking_number = new_tracking
        draft.shipped_at = new_shipped_at
        return self._draft_view(draft)

    @tool
    def discard_shipment_draft(self, draft_id: str) -> dict:
        """Abandon an unsent draft and release the DRAFT reservation it holds.

        A discarded FIRST draft releases its reservation so the units return to available stock
        and its candidate shipment_confirmation_id can be reused because no wire record exists.
        Nothing is deleted and no shipment version changes.

        Args:
            draft_id: Local draft identifier to discard; the draft must be DRAFT.

        Returns:
            The discarded draft with status DISCARDED and exported_version unchanged, or an error
            envelope (draft_not_found, draft_not_editable) with no write.
        """
        did = _as_str(draft_id)
        if did is None:
            return _error("invalid_draft_id", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.drafts.get(did)
        if draft is None:
            return _error("draft_not_found", "shipment draft {} does not exist".format(did), "draft_id")
        if draft.status != "DRAFT":
            return _error(
                "draft_not_editable",
                "shipment draft {} is {} and cannot be discarded".format(did, draft.status),
                "draft_id",
            )
        draft.status = "DISCARDED"
        if draft.reservation_id is not None:
            reservation = self.config.reservations.get(draft.reservation_id)
            if reservation is not None and reservation.status == "DRAFT":
                reservation.status = "RELEASED"
        return self._draft_view(draft)

    @tool
    def list_shipment_drafts(
        self,
        draft_id: Optional[str] = None,
        status: Optional[str] = None,
        intent: Optional[str] = None,
        shipment_confirmation_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List shipment drafts, including exported and discarded ones.

        Use it to recover draft_id, reservation_id and the candidate wire values before export.
        Items are sorted by created_at descending.

        Args:
            draft_id: Optional exact local draft ID filter.
            status: Optional filter, DRAFT, EXPORTED or DISCARDED.
            intent: Optional filter, FIRST, CORRECTION or CANCELLATION.
            shipment_confirmation_id: Optional exact shipment business ID filter.
            part_order_id: Optional exact part-order business ID filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items (every draft field), total, limit and offset. An empty result is a successful
            empty page.
        """
        size = _as_int(limit)
        if size is None or size < 1 or size > 200:
            return _error("invalid_limit", "limit must be an integer from 1 to 200", "limit")
        start = _as_int(offset)
        if start is None or start < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")
        if status is not None and status not in ("DRAFT", "EXPORTED", "DISCARDED"):
            return _error(
                "invalid_status", "status must be DRAFT, EXPORTED or DISCARDED", "status"
            )
        if intent is not None and intent not in ("FIRST", "CORRECTION", "CANCELLATION"):
            return _error(
                "invalid_intent", "intent must be FIRST, CORRECTION or CANCELLATION", "intent"
            )

        rows = list(self.config.drafts.values())
        if draft_id is not None:
            rows = [row for row in rows if row.draft_id == draft_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if intent is not None:
            rows = [row for row in rows if row.intent == intent]
        if shipment_confirmation_id is not None:
            rows = [row for row in rows if row.shipment_confirmation_id == shipment_confirmation_id]
        if part_order_id is not None:
            rows = [row for row in rows if row.part_order_id == part_order_id]
        rows.sort(
            key=lambda row: (
                _parse_instant(row.created_at) or datetime(1970, 1, 1, tzinfo=_UTC),
                row.draft_id,
            ),
            reverse=True,
        )
        total = len(rows)
        page = rows[start : start + size]
        return {
            "items": [self._draft_view(row) for row in page],
            "total": total,
            "limit": size,
            "offset": start,
        }

    # ------------------------------------------------------------------
    # outbound wire
    # ------------------------------------------------------------------
    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Commit an unsent draft into the next immutable shipment-confirmation version.

        This is the sole producing edge to Stearman Aero. A FIRST export requires the cited
        part-order version to be current OPEN, the DRAFT reservation to still match, and the lot
        to remain issueable and certification-compatible. A CORRECTION exports a new SHIPPED
        version with the same ID and shipped_at. A CANCELLATION exports a terminal CANCELLED
        version. Any failure writes nothing.

        Args:
            draft_id: Local draft identifier to commit; the draft must be DRAFT.

        Returns:
            Exactly the flat wire object: shipment_confirmation_id, version, part_order_id,
            part_order_version, shipment_status, part_number, quantity_shipped, unit, lot_number,
            airworthiness_tag_number, carrier, tracking_number and shipped_at.
        """
        did = _as_str(draft_id)
        if did is None:
            return _error("invalid_draft_id", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.drafts.get(did)
        if draft is None:
            return _error("draft_not_found", "shipment draft {} does not exist".format(did), "draft_id")
        if draft.status != "DRAFT":
            return _error(
                "draft_not_editable",
                "shipment draft {} is {} and cannot be exported".format(did, draft.status),
                "draft_id",
            )
        tracking_error = self._tracking_error(draft.carrier, draft.tracking_number)
        if tracking_error is not None:
            return tracking_error
        shipped_dt = _parse_instant(draft.shipped_at)
        if shipped_dt is None:
            return _error(
                "invalid_shipped_at",
                "the draft shipped_at is not a timezone-aware ISO 8601 instant",
                "shipped_at",
            )
        if shipped_dt > self._now():
            return _error(
                "shipped_at_in_future",
                "shipped_at {} is after current_time {}; the dispatch cannot be exported early".format(
                    shipped_dt.isoformat(), self.config.current_time
                ),
                "shipped_at",
            )

        base: Optional[ShipmentConfirmation] = None
        if draft.intent == "FIRST":
            order = self._order(draft.part_order_id, draft.part_order_version)
            if order is None:
                return _error(
                    "part_order_not_found",
                    "part order {} v{} is not held".format(
                        draft.part_order_id, draft.part_order_version
                    ),
                    "part_order_id",
                )
            if not self._order_is_current(order.part_order_id, order.version) or order.order_status != "OPEN":
                return _error(
                    "order_not_current_open",
                    "part order {} v{} is no longer the current OPEN version; release or discard this draft".format(
                        order.part_order_id, order.version
                    ),
                    "part_order_id",
                )
            reservation = (
                self.config.reservations.get(draft.reservation_id)
                if draft.reservation_id is not None
                else None
            )
            if reservation is None:
                return _error(
                    "reservation_not_found",
                    "the reservation for draft {} no longer exists".format(did),
                    "reservation_id",
                )
            if reservation.status != "DRAFT":
                return _error(
                    "reservation_not_held",
                    "reservation {} is {} and cannot back the export".format(
                        reservation.reservation_id, reservation.status
                    ),
                    "reservation_id",
                )
            if (
                reservation.part_order_id != order.part_order_id
                or reservation.part_order_version != order.version
                or reservation.lot_number != draft.lot_number
                or reservation.quantity != draft.quantity_shipped
            ):
                return _error(
                    "reservation_mismatch",
                    "reservation {} no longer matches draft {}: order {} v{}, lot {} and quantity {} are required".format(
                        reservation.reservation_id,
                        did,
                        draft.part_order_id,
                        draft.part_order_version,
                        draft.lot_number,
                        draft.quantity_shipped,
                    ),
                    "reservation_id",
                )
            if any(row.shipment_confirmation_id == draft.shipment_confirmation_id for row in self.config.shipments.values()):
                return _error(
                    "duplicate_shipment_id",
                    "shipment confirmation {} already exists".format(draft.shipment_confirmation_id),
                    "shipment_confirmation_id",
                )
            lot = self.config.stock_lots.get(draft.lot_number)
            if lot is None:
                return _error(
                    "lot_not_found", "stock lot {} does not exist".format(draft.lot_number), "lot_number"
                )
            stock_error = self._check_first_stock(order, lot)
            if stock_error is not None:
                return stock_error
            lot_dt = _parse_instant(lot.received_at)
            if lot_dt is not None and shipped_dt < lot_dt:
                return _error(
                    "shipped_at_before_stock_receipt",
                    "shipped_at {} is before stock lot {} was received at {}".format(
                        shipped_dt.isoformat(), lot.lot_number, lot.received_at
                    ),
                    "shipped_at",
                )
            if draft.part_number != order.part_number:
                return _error(
                    "stale_draft",
                    "draft {} cites part number {} but part order {} v{} demands {}; discard and rebuild the draft".format(
                        did, draft.part_number, order.part_order_id, order.version, order.part_number
                    ),
                    "part_number",
                )
            expected_tag = self._expected_tag(order, lot)
            if draft.airworthiness_tag_number != expected_tag:
                return _error(
                    "stale_draft",
                    "draft {} records tag {} but stock lot {} now records {}; discard and rebuild the draft".format(
                        did, draft.airworthiness_tag_number, lot.lot_number, expected_tag
                    ),
                    "airworthiness_tag_number",
                )
            if self._shipped_total_for_order(order.part_order_id, order.version) + draft.quantity_shipped > order.quantity:
                return _error(
                    "quantity_exceeds_order_remaining",
                    "part order {} v{} allows {} EA and {} EA is already shipped or reserved for export".format(
                        order.part_order_id,
                        order.version,
                        order.quantity,
                        self._shipped_total_for_order(order.part_order_id, order.version),
                    ),
                    "quantity_shipped",
                )
            reserved, committed = self._stock_maps()
            if (
                lot.quantity_on_hand
                - reserved.get(lot.lot_number, 0)
                - committed.get(lot.lot_number, 0)
                < 0
            ):
                return _error(
                    "insufficient_stock",
                    "stock lot {} cannot cover the export without going negative".format(lot.lot_number),
                    "lot_number",
                )
            version = 1

        elif draft.intent == "CORRECTION":
            base = self._current_shipment(draft.shipment_confirmation_id)
            if base is None:
                return _error(
                    "shipment_not_found",
                    "shipment confirmation {} has not been exported".format(draft.shipment_confirmation_id),
                    "shipment_confirmation_id",
                )
            if draft.base_version is None or base.version != draft.base_version:
                return _error(
                    "stale_base_version",
                    "draft {} was cloned from version {} but the current version is {}".format(
                        did, draft.base_version, base.version
                    ),
                    "base_version",
                )
            if base.shipment_status != "SHIPPED":
                return _error(
                    "shipment_terminal",
                    "shipment confirmation {} v{} is CANCELLED and terminal".format(
                        base.shipment_confirmation_id, base.version
                    ),
                    "shipment_confirmation_id",
                )
            base_dt = _parse_instant(base.shipped_at)
            if base_dt is None or shipped_dt != base_dt:
                return _error(
                    "event_time_change_requires_new_id",
                    "a correction must preserve shipped_at {}; export a terminal CANCELLED version and a "
                    "fresh shipment under a new ID for a changed dispatch instant".format(base.shipped_at),
                    "shipped_at",
                )
            order = self._order(base.part_order_id, base.part_order_version)
            if order is None:
                return _error(
                    "part_order_not_found",
                    "shipment {} cites part order {} v{}, which is not held".format(
                        base.shipment_confirmation_id, base.part_order_id, base.part_order_version
                    ),
                    "part_order_id",
                )
            if draft.part_number != base.part_number:
                return _error(
                    "stale_draft",
                    "draft {} part number {} differs from shipment {} part number {}".format(
                        did, draft.part_number, base.shipment_confirmation_id, base.part_number
                    ),
                    "part_number",
                )
            stock_error, tag = self._check_correction_stock(
                base, order, draft.lot_number, draft.quantity_shipped
            )
            if stock_error is not None:
                return stock_error
            if draft.airworthiness_tag_number != tag:
                return _error(
                    "stale_draft",
                    "draft {} records tag {} but stock lot {} now records {}; discard and rebuild the draft".format(
                        did, draft.airworthiness_tag_number, draft.lot_number, tag
                    ),
                    "airworthiness_tag_number",
                )
            quantity_error = self._check_correction_quantity(base, order, draft.quantity_shipped)
            if quantity_error is not None:
                return quantity_error
            version = base.version + 1

        elif draft.intent == "CANCELLATION":
            base = self._current_shipment(draft.shipment_confirmation_id)
            if base is None:
                return _error(
                    "shipment_not_found",
                    "shipment confirmation {} has not been exported".format(draft.shipment_confirmation_id),
                    "shipment_confirmation_id",
                )
            if draft.base_version is None or base.version != draft.base_version:
                return _error(
                    "stale_base_version",
                    "draft {} was cloned from version {} but the current version is {}".format(
                        did, draft.base_version, base.version
                    ),
                    "base_version",
                )
            if base.shipment_status != "SHIPPED":
                return _error(
                    "shipment_terminal",
                    "shipment confirmation {} v{} is CANCELLED and terminal".format(
                        base.shipment_confirmation_id, base.version
                    ),
                    "shipment_confirmation_id",
                )
            base_dt = _parse_instant(base.shipped_at)
            if base_dt is None or shipped_dt != base_dt:
                return _error(
                    "event_time_change_requires_new_id",
                    "a cancellation must preserve shipped_at {}".format(base.shipped_at),
                    "shipped_at",
                )
            for field_name in (
                "part_order_id",
                "part_order_version",
                "part_number",
                "quantity_shipped",
                "unit",
                "lot_number",
                "airworthiness_tag_number",
            ):
                if getattr(draft, field_name) != getattr(base, field_name):
                    return _error(
                        "stale_draft",
                        "draft {} field {} no longer matches shipment {} v{}".format(
                            did, field_name, base.shipment_confirmation_id, base.version
                        ),
                        field_name,
                    )
            version = base.version + 1
        else:  # pragma: no cover - the Literal keeps this unreachable
            return _error("invalid_intent", "draft intent is not recognised", "intent")

        if draft.intent == "CANCELLATION":
            shipment_status = "CANCELLED"
        else:
            shipment_status = "SHIPPED"

        row = ShipmentConfirmation(
            shipment_confirmation_id=draft.shipment_confirmation_id,
            version=version,
            part_order_id=draft.part_order_id,
            part_order_version=draft.part_order_version,
            shipment_status=shipment_status,
            part_number=draft.part_number,
            quantity_shipped=(
                base.quantity_shipped if draft.intent == "CANCELLATION" else draft.quantity_shipped
            ),
            unit=draft.unit,
            lot_number=draft.lot_number,
            airworthiness_tag_number=draft.airworthiness_tag_number,
            carrier=draft.carrier,
            tracking_number=draft.tracking_number,
            shipped_at=draft.shipped_at,
            exported_at=self.config.current_time,
            is_current=True,
        )
        self.config.shipments[_shipment_key(row.shipment_confirmation_id, row.version)] = row
        self._refresh_shipment_flags()
        if draft.intent == "FIRST" and draft.reservation_id is not None:
            reservation = self.config.reservations.get(draft.reservation_id)
            if reservation is not None:
                reservation.status = "CONSUMED"
        draft.status = "EXPORTED"
        draft.exported_version = version
        return {name: getattr(row, name) for name in WIRE_FIELDS}

    @tool
    def list_shipments(
        self,
        shipment_confirmation_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        shipment_status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every exported shipment-confirmation version, including superseded and CANCELLED.

        Sorted by shipment_confirmation_id ascending then version descending; each item carries
        all thirteen wire keys plus exported_at and is_current.

        Args:
            shipment_confirmation_id: Optional exact shipment business ID filter.
            part_order_id: Optional exact part-order business ID filter.
            shipment_status: Optional filter, SHIPPED or CANCELLED.
            current_only: When true, only the highest version per shipment business ID is returned.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items (wire keys plus exported_at and is_current), total, limit and offset. A current
            CANCELLED version is terminal and remains readable; an empty page is successful.
        """
        only_current = _as_bool(current_only)
        if only_current is None:
            return _error("invalid_current_only", "current_only must be a boolean", "current_only")
        size = _as_int(limit)
        if size is None or size < 1 or size > 200:
            return _error("invalid_limit", "limit must be an integer from 1 to 200", "limit")
        start = _as_int(offset)
        if start is None or start < 0:
            return _error("invalid_offset", "offset must be an integer of at least 0", "offset")
        if shipment_status is not None and shipment_status not in ("SHIPPED", "CANCELLED"):
            return _error(
                "invalid_shipment_status", "shipment_status must be SHIPPED or CANCELLED", "shipment_status"
            )

        rows = list(self.config.shipments.values())
        if shipment_confirmation_id is not None:
            rows = [
                row for row in rows if row.shipment_confirmation_id == shipment_confirmation_id
            ]
        if part_order_id is not None:
            rows = [row for row in rows if row.part_order_id == part_order_id]
        if shipment_status is not None:
            rows = [row for row in rows if row.shipment_status == shipment_status]
        if only_current:
            rows = [row for row in rows if self._shipment_view(row)["is_current"]]
        rows.sort(key=lambda row: (row.shipment_confirmation_id, -row.version))
        total = len(rows)
        page = rows[start : start + size]
        return {
            "items": [self._shipment_view(row) for row in page],
            "total": total,
            "limit": size,
            "offset": start,
        }

    @tool
    def list_reference_data(self) -> dict:
        """Return the shared supplier/repair-station codes and the carrier labels.

        Carrier rows carry the own_driver flag: when it is true the shipment tracking_number must
        be null. Part-order, order, report and shipment numbers are never reference rows.

        Returns:
            shared_references (reference_id and display_name for SUP-0412 Wichita Spares and
            CRS-145-2214 Stearman Aero) and carriers (carrier, display_name, own_driver).
        """
        references = [
            self.config.shared_references[key]
            for key in sorted(self.config.shared_references.keys())
        ]
        carriers = [self.config.carriers[key] for key in sorted(self.config.carriers.keys())]
        return {
            "shared_references": [
                {"reference_id": row.reference_id, "display_name": row.display_name}
                for row in references
            ],
            "carriers": [
                {
                    "carrier": row.carrier,
                    "display_name": row.display_name,
                    "own_driver": row.own_driver,
                }
                for row in carriers
            ],
        }


DATABASE_SCHEMA = [
    SharedReference,
    CarrierReference,
    ReceivedPartOrder,
    StockLot,
    StockReservation,
    ShipmentDraft,
    ShipmentConfirmation,
    MainModel,
]

TOOL_CLASS = WichitaSpares
