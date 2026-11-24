"""Meadowview Stallion Station - 2026 Kentucky breeding-season stallion console.

Station-side state for STN-004: received semen order versions, local acceptance
decisions, stallion collection plans and measurements, semen dose inventory and
versioned outbound semen shipment wires to the receiving veterinarian.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time as dt_time, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally present
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

STATION_ID = "STN-004"
SEASON_ID = "BRD-2026-KY"
OPENING_TIME = "2026-03-02T13:00:00+00:00"
SEASON_START = date(2026, 2, 15)
SEASON_END = date(2026, 6, 30)
COOLED_CONTAINERS = ("EQ-CONT-17", "EQ-CONT-18", "EQ-CONT-19")
CARRIER_SERVICES = ("FEDEX_PRIORITY_OVERNIGHT", "AIRLINE_COUNTER_TO_COUNTER")
COOLED_TEMP_MIN = Decimal("4.0")
COOLED_TEMP_MAX = Decimal("6.0")
FROZEN_TEMP_MAX = Decimal("-150.0")
FROZEN_MOTILITY_MIN = Decimal("30.0")
FROZEN_MOTILE_PER_DOSE_MIN = 200

ORDER_STATUSES = ("REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN")
TERMINAL_ORDER_STATUSES = ("CANCELLED", "WITHDRAWN")
SHIPMENT_STATUSES = ("SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED")
TERMINAL_SHIPMENT_STATUSES = ("DELIVERED", "EXCEPTION", "CANCELLED")
SEMEN_TYPES = ("FRESH_COOLED", "FROZEN")
SHIPPING_METHODS = ("COOLED_OVERNIGHT", "FROZEN_OVERNIGHT")

WIRE_ORDER_KEYS = (
    "semen_order_id",
    "version",
    "predecessor_version",
    "season_id",
    "farm_id",
    "mare_id",
    "stallion_id",
    "collection_date",
    "doses_requested",
    "dose_unit",
    "semen_type",
    "shipping_method",
    "receiving_vet_id",
    "status",
    "requested_ship_date",
)

WIRE_SHIPMENT_KEYS = (
    "semen_shipment_id",
    "version",
    "predecessor_version",
    "semen_order_id",
    "semen_order_version",
    "stallion_id",
    "mare_id",
    "collection_date",
    "doses_shipped",
    "dose_unit",
    "shipped_at",
    "shipping_method",
    "container_id",
    "temperature_c",
    "receiving_vet_id",
    "status",
)


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _q1(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _parse_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError("date must be YYYY-MM-DD")
    return date(int(text[0:4]), int(text[5:7]), int(text[8:10]))


def _parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _fallback_eastern(moment: datetime) -> datetime:
    naive = moment.astimezone(timezone.utc).replace(tzinfo=None)
    year = naive.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), dt_time(2, 0)) + timedelta(hours=5)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), dt_time(2, 0)) + timedelta(hours=4)
    offset = -4 if dst_start <= naive < dst_end else -5
    return naive + timedelta(hours=offset)


def _ny_date_of(moment: datetime, tz_name: str) -> date:
    if ZoneInfo is not None:
        try:
            return moment.astimezone(ZoneInfo(tz_name)).date()
        except Exception:
            pass
    return _fallback_eastern(moment).date()


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _order_key(semen_order_id: str, version: int) -> str:
    return f"{semen_order_id}@v{version}"


def _shipment_key(semen_shipment_id: str, version: int) -> str:
    return f"{semen_shipment_id}@v{version}"


def _sort_ts(value: str) -> str:
    """Canonical UTC text for deterministic sorting that tolerates seeded values."""
    try:
        return _fmt_ts(_parse_timestamp(value))
    except (ValueError, TypeError):
        return value if isinstance(value, str) else ""


def _doses_from_measurements(volume_ml: float, concentration: float, motility: float) -> Tuple[float, int]:
    """Total progressively motile sperm in billions (3 dp) and integer doses."""
    volume = _dec(volume_ml)
    concentration_d = _dec(concentration)
    motility_d = _dec(motility)
    total = volume * concentration_d * motility_d / Decimal(100) / Decimal(1000)
    total_q = total.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    doses = int(total_q.to_integral_value(rounding=ROUND_FLOOR))
    return float(total_q), max(doses, 0)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class Stallion(BaseModel):
    """Local station reference row for a stallion standing at Meadowview."""

    stallion_id: str = Field(default="", description="Shared stallion reference ID, e.g. STL-2026-0021.")
    registered_name: str = Field(default="", description="Registered name of the stallion.")
    registry_id: str = Field(default="REG-ASH", description="Breed registry reference, e.g. REG-ASH.")
    season_id: str = Field(default=SEASON_ID, description="Breeding season reference, e.g. BRD-2026-KY.")
    standing_farm_id: str = Field(default=STATION_ID, description="Station where the stallion stands, e.g. STN-004.")
    collection_status: Literal["COLLECTING", "RESTING", "INELIGIBLE"] = Field(
        default="COLLECTING",
        description="COLLECTING, RESTING or INELIGIBLE; only COLLECTING permits scheduling and recording collections.",
    )
    default_collection_cadence_days: int = Field(
        default=2,
        ge=1,
        description="Minimum calendar-day gap between non-cancelled collections for this stallion.",
    )


class Collection(BaseModel):
    """Planned or completed stallion collection event."""

    collection_id: str = Field(default="", description="Station-generated collection ID COL-2026-####.")
    stallion_id: str = Field(default="", description="Stallion collected or planned for collection.")
    collection_date: str = Field(default="", description="America/New_York calendar date (YYYY-MM-DD) of the collection.")
    semen_type: Literal["FRESH_COOLED", "FROZEN"] = Field(default="FRESH_COOLED", description="FRESH_COOLED or FROZEN.")
    linked_order_ids: List[str] = Field(
        default_factory=list,
        description="Received semen order IDs linked to this collection; local routing only, never on the wire.",
    )
    status: Literal["PLANNED", "COLLECTED", "CANCELLED"] = Field(
        default="PLANNED", description="PLANNED, COLLECTED or CANCELLED."
    )
    volume_ml: Optional[float] = Field(default=None, ge=0.0, description="Gel-free volume in mL, one decimal; null until recorded.")
    concentration_million_per_ml: Optional[float] = Field(
        default=None, ge=0.0, description="Sperm concentration in million/mL, one decimal; null until recorded."
    )
    progressive_motility_pct: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="Progressive motility percent, one decimal; null until recorded."
    )
    total_sperm_billion: Optional[float] = Field(
        default=None, ge=0.0, description="Derived billions of progressively motile sperm, three decimals."
    )
    extender: Optional[str] = Field(default=None, description="Extender used, such as INRA 96 or BotuSemen.")


class SemenLot(BaseModel):
    """Dose inventory produced from one collection."""

    lot_id: str = Field(default="", description="Station-generated lot ID LOT-2026-####.")
    stallion_id: str = Field(default="", description="Stallion that produced the lot.")
    collection_id: str = Field(default="", description="Collection event that produced the lot.")
    semen_type: Literal["FRESH_COOLED", "FROZEN"] = Field(default="FRESH_COOLED", description="FRESH_COOLED or FROZEN.")
    doses_produced: int = Field(default=0, ge=0, description="Integer doses produced from the collection.")
    doses_available: int = Field(default=0, ge=0, description="Integer doses currently unallocated and shippable.")
    doses_released: int = Field(default=0, ge=0, description="Integer doses committed to SHIPPED or DELIVERED shipment versions.")
    doses_written_off: int = Field(default=0, ge=0, description="Integer doses lost through EXCEPTION or failed frozen evaluation.")
    quality_status: Literal["AVAILABLE", "AWAITING_EVALUATION", "QUALIFIED", "FAILED", "VOID"] = Field(
        default="AWAITING_EVALUATION", description="AVAILABLE, AWAITING_EVALUATION, QUALIFIED, FAILED or VOID."
    )
    freeze_date: Optional[str] = Field(default=None, description="America/New_York freeze date for a FROZEN lot; null for cooled.")
    post_thaw_progressive_motility_pct: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="Post-thaw progressive motility percent; null until evaluated."
    )
    post_thaw_motile_sperm_million_per_dose: Optional[int] = Field(
        default=None, ge=0, description="Post-thaw progressively motile sperm per frozen dose in millions."
    )


class SemenOrder(BaseModel):
    """Immutable received version of a broodmare farm's semen order wire."""

    semen_order_id: str = Field(default="", description="Stable business ID of the semen order.")
    version: int = Field(default=1, ge=1, description="Version number supplied by the producer.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    season_id: str = Field(default=SEASON_ID, description="Breeding season reference.")
    farm_id: str = Field(default="", description="Ordering farm reference, e.g. FRM-001.")
    mare_id: str = Field(default="", description="Mare reference, e.g. MARE-2026-0147.")
    stallion_id: str = Field(default="", description="Stallion reference, e.g. STL-2026-0021.")
    collection_date: str = Field(default="", description="America/New_York requested collection date (YYYY-MM-DD).")
    doses_requested: int = Field(default=0, ge=0, description="Integer doses requested.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Dose unit; always 'dose'.")
    semen_type: Literal["FRESH_COOLED", "FROZEN"] = Field(default="FRESH_COOLED", description="FRESH_COOLED or FROZEN.")
    shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"] = Field(
        default="COOLED_OVERNIGHT", description="COOLED_OVERNIGHT or FROZEN_OVERNIGHT."
    )
    receiving_vet_id: str = Field(default="", description="Receiving veterinarian reference, e.g. VET-012.")
    status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"] = Field(
        default="REQUESTED", description="Producer-owned order status; never changed by this station."
    )
    requested_ship_date: str = Field(default="", description="America/New_York requested shipment date (YYYY-MM-DD).")
    received_at: str = Field(default=OPENING_TIME, description="UTC timestamp when this version was imported; local audit only.")


class OrderDecision(BaseModel):
    """Local station acceptance or decline decision for one received order version."""

    semen_order_id: str = Field(default="", description="Received order business ID.")
    semen_order_version: int = Field(default=1, ge=1, description="The exact received order version decided.")
    decision: Literal["ACCEPTED", "DECLINED"] = Field(default="ACCEPTED", description="ACCEPTED or DECLINED.")
    decided_at: str = Field(default=OPENING_TIME, description="UTC timestamp of the latest local decision.")


class SemenShipment(BaseModel):
    """Versioned outbound semen shipment wire and the station's shipment record."""

    semen_shipment_id: str = Field(default="", description="Stable business ID of the shipment.")
    version: int = Field(default=1, ge=1, description="Version number; highest version is current.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    semen_order_id: str = Field(default="", description="Received semen order business ID cited by this shipment.")
    semen_order_version: int = Field(default=1, ge=1, description="Exact received order version cited by this shipment.")
    stallion_id: str = Field(default="", description="Stallion reference.")
    mare_id: str = Field(default="", description="Mare reference.")
    collection_date: str = Field(default="", description="America/New_York collection date of the shipped lot.")
    doses_shipped: int = Field(default=0, ge=0, description="Integer doses on the shipment.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Dose unit; always 'dose'.")
    shipped_at: str = Field(default=OPENING_TIME, description="UTC ISO 8601 shipment timestamp.")
    shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"] = Field(
        default="COOLED_OVERNIGHT", description="COOLED_OVERNIGHT or FROZEN_OVERNIGHT."
    )
    container_id: str = Field(default="", description="Cooling container ID or frozen dry-shipper identifier.")
    temperature_c: float = Field(default=0.0, description="Packaging temperature in Celsius, one decimal.")
    receiving_vet_id: str = Field(default="", description="Receiving veterinarian reference.")
    status: Literal["SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED"] = Field(
        default="SHIPPED", description="SHIPPED, DELIVERED, EXCEPTION or CANCELLED; DELIVERED is courier evidence only."
    )
    semen_lot_id: str = Field(default="", description="Internal local lot link used for dose accounting; never on the wire.")


class CourierRelease(BaseModel):
    """Local carrier-release record for one shipment version."""

    courier_release_id: str = Field(default="", description="Local release record ID CRL-2026-####.")
    semen_shipment_id: str = Field(default="", description="Shipment business ID.")
    semen_shipment_version: int = Field(default=1, ge=1, description="Shipment version this release supports.")
    carrier_service: str = Field(default="", description="FEDEX_PRIORITY_OVERNIGHT or AIRLINE_COUNTER_TO_COUNTER.")
    waybill_number: str = Field(default="", description="Carrier waybill or tracking number.")
    prepared_at: str = Field(default=OPENING_TIME, description="UTC timestamp set to the shipment shipped_at.")
    released_by: str = Field(default=STATION_ID, description="Station reference STN-004.")


def _default_stallions() -> Dict[str, Stallion]:
    return {
        "STL-2026-0021": Stallion(
            stallion_id="STL-2026-0021",
            registered_name="Cedar's Comet",
            registry_id="REG-ASH",
            season_id=SEASON_ID,
            standing_farm_id=STATION_ID,
            collection_status="COLLECTING",
            default_collection_cadence_days=2,
        )
    }


class StationState(BaseModel):
    """Complete Meadowview Stallion Station state."""

    current_time: str = Field(default=OPENING_TIME, description="Current UTC ISO 8601 instant owned by the runtime.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone used for every calendar date and deadline.")
    station_id: str = Field(default=STATION_ID, description="This station's reference ID.")
    season_id: str = Field(default=SEASON_ID, description="Breeding season this station operates in.")
    collection_seq: int = Field(default=0, ge=0, description="Last issued collection ID number.")
    lot_seq: int = Field(default=0, ge=0, description="Last issued semen lot ID number.")
    courier_release_seq: int = Field(default=0, ge=0, description="Last issued courier release ID number.")
    stallions: Dict[str, Stallion] = Field(default_factory=_default_stallions, description="Station stallion reference rows.")
    collections: Dict[str, Collection] = Field(default_factory=dict, description="Collection events keyed by collection_id.")
    semen_lots: Dict[str, SemenLot] = Field(default_factory=dict, description="Semen dose lots keyed by lot_id.")
    semen_orders: Dict[str, SemenOrder] = Field(
        default_factory=dict, description="Received semen order versions keyed by semen_order_id@v{version}."
    )
    order_decisions: Dict[str, OrderDecision] = Field(
        default_factory=dict, description="Local decisions keyed by semen_order_id@v{version}."
    )
    semen_shipments: Dict[str, SemenShipment] = Field(
        default_factory=dict, description="Shipment versions keyed by semen_shipment_id@v{version}."
    )
    courier_releases: Dict[str, CourierRelease] = Field(
        default_factory=dict, description="Courier release records keyed by courier_release_id."
    )


DATABASE_SCHEMA = [
    Stallion,
    Collection,
    SemenLot,
    SemenOrder,
    OrderDecision,
    SemenShipment,
    CourierRelease,
    StationState,
]


AUTHORING_POLICY = {
    "seed": [
        "/stallions",
        "/collections",
        "/semen_lots",
        "/semen_orders",
        "/order_decisions",
        "/semen_shipments",
        "/courier_releases",
    ],
    "advance": [
        "/semen_orders",
        "/order_decisions",
        "/semen_shipments",
        "/courier_releases",
    ],
    "protected": [
        "/stallions/*/stallion_id",
        "/semen_orders/*/semen_order_id",
        "/semen_orders/*/version",
        "/semen_orders/*/predecessor_version",
        "/semen_shipments/*/semen_shipment_id",
        "/semen_shipments/*/version",
        "/semen_shipments/*/predecessor_version",
    ],
    "collections": {
        "/collections": {"key": "collection_id", "counter": "/collection_seq", "counter_prefix": "COL-2026-", "counter_offset": 0},
        "/semen_lots": {"key": "lot_id", "counter": "/lot_seq", "counter_prefix": "LOT-2026-", "counter_offset": 0},
        "/courier_releases": {
            "key": "courier_release_id",
            "counter": "/courier_release_seq",
            "counter_prefix": "CRL-2026-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# authoring validation hook
# ---------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that break station links or rewrite committed records."""
    before_orders = before.get("semen_orders") or {}
    after_orders = after.get("semen_orders") or {}
    for key, row in before_orders.items():
        if key in after_orders and after_orders[key] != row:
            raise ValueError(
                f"Received semen order version {key} is immutable; import the corrected order as a new version "
                f"of semen_order_id {row.get('semen_order_id')} instead of editing it"
            )
    before_shipments = before.get("semen_shipments") or {}
    after_shipments = after.get("semen_shipments") or {}
    for key, row in before_shipments.items():
        if key in after_shipments and after_shipments[key] != row:
            raise ValueError(
                f"Committed semen shipment version {key} is immutable; add version "
                f"{(row.get('version') or 0) + 1} of semen_shipment_id {row.get('semen_shipment_id')} instead of editing it"
            )

    stallions = after.get("stallions") or {}
    collections = after.get("collections") or {}
    lots = after.get("semen_lots") or {}
    orders = after.get("semen_orders") or {}
    decisions = after.get("order_decisions") or {}
    shipments = after.get("semen_shipments") or {}
    releases = after.get("courier_releases") or {}

    for key, collection in collections.items():
        if collection.get("stallion_id") not in stallions:
            raise ValueError(
                f"Collection {key} references unknown stallion_id {collection.get('stallion_id')}; "
                f"accepted stallion ids are {sorted(stallions)}"
            )
        try:
            _parse_date(collection.get("collection_date"))
        except ValueError:
            raise ValueError(
                f"Collection {key} collection_date {collection.get('collection_date')} must be a YYYY-MM-DD date"
            )

    for key, lot in lots.items():
        collection = collections.get(lot.get("collection_id"))
        if collection is None:
            raise ValueError(
                f"Semen lot {key} references unknown collection_id {lot.get('collection_id')}; "
                f"accepted collection ids are {sorted(collections)}"
            )
        if lot.get("stallion_id") != collection.get("stallion_id"):
            raise ValueError(
                f"Semen lot {key} stallion_id {lot.get('stallion_id')} must copy its collection stallion_id "
                f"{collection.get('stallion_id')}"
            )
        if lot.get("semen_type") != collection.get("semen_type"):
            raise ValueError(
                f"Semen lot {key} semen_type {lot.get('semen_type')} must copy its collection semen_type "
                f"{collection.get('semen_type')}"
            )
        produced = lot.get("doses_produced") or 0
        available = lot.get("doses_available") or 0
        released = lot.get("doses_released") or 0
        written_off = lot.get("doses_written_off") or 0
        if min(produced, available, released, written_off) < 0:
            raise ValueError(f"Semen lot {key} dose counters must be non-negative integers")
        if available + released + written_off > produced:
            raise ValueError(
                f"Semen lot {key} accounts for {available + released + written_off} doses but produced only {produced}; "
                "doses_available + doses_released + doses_written_off must not exceed doses_produced"
            )

    for key, decision in decisions.items():
        cited = _order_key(decision.get("semen_order_id") or "", decision.get("semen_order_version") or 0)
        if cited not in orders:
            raise ValueError(
                f"Order decision {key} cites semen order {decision.get('semen_order_id')} version "
                f"{decision.get('semen_order_version')}, which has not been received"
            )

    for key, shipment in shipments.items():
        lot = lots.get(shipment.get("semen_lot_id") or "")
        if lot is None:
            raise ValueError(
                f"Semen shipment {key} references unknown semen_lot_id {shipment.get('semen_lot_id')}; "
                f"accepted lot ids are {sorted(lots)}"
            )
        cited = _order_key(shipment.get("semen_order_id") or "", shipment.get("semen_order_version") or 0)
        order = orders.get(cited)
        if order is None:
            raise ValueError(
                f"Semen shipment {key} cites semen order {shipment.get('semen_order_id')} version "
                f"{shipment.get('semen_order_version')}, which has not been received"
            )
        if shipment.get("stallion_id") != lot.get("stallion_id"):
            raise ValueError(
                f"Semen shipment {key} stallion_id {shipment.get('stallion_id')} must copy lot {lot.get('lot_id')} "
                f"stallion_id {lot.get('stallion_id')}"
            )
        lot_collection = collections.get(lot.get("collection_id") or "") or {}
        if shipment.get("collection_date") != lot_collection.get("collection_date"):
            raise ValueError(
                f"Semen shipment {key} collection_date {shipment.get('collection_date')} must copy the collection "
                f"{lot.get('collection_id')} collection_date {lot_collection.get('collection_date')} of lot "
                f"{lot.get('lot_id')}"
            )
        if shipment.get("mare_id") != order.get("mare_id"):
            raise ValueError(
                f"Semen shipment {key} mare_id {shipment.get('mare_id')} must copy cited order {cited} mare_id "
                f"{order.get('mare_id')}"
            )
        if shipment.get("receiving_vet_id") != order.get("receiving_vet_id"):
            raise ValueError(
                f"Semen shipment {key} receiving_vet_id {shipment.get('receiving_vet_id')} must copy cited order {cited} "
                f"receiving_vet_id {order.get('receiving_vet_id')}"
            )

    for key, release in releases.items():
        cited = _shipment_key(release.get("semen_shipment_id") or "", release.get("semen_shipment_version") or 0)
        if cited not in shipments:
            raise ValueError(
                f"Courier release {key} references unknown semen shipment version {release.get('semen_shipment_id')} "
                f"version {release.get('semen_shipment_version')}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MeadowviewStallionStation:
    """Meadowview Stallion Station breeding-manager console."""

    def __init__(self, config: dict):
        self.config = StationState(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        try:
            return _parse_timestamp(self.config.current_time)
        except ValueError:
            return _parse_timestamp(OPENING_TIME)

    def _now_text(self) -> str:
        return _fmt_ts(self._now())

    def _ny_today(self) -> date:
        return _ny_date_of(self._now(), self.config.time_zone)

    def _commit(self, work: StationState) -> StationState:
        validated = StationState(**work.model_dump())
        self.config = validated
        return validated

    @staticmethod
    def _orders_for(state: StationState, semen_order_id: str) -> List[SemenOrder]:
        rows = [row for row in state.semen_orders.values() if row.semen_order_id == semen_order_id]
        rows.sort(key=lambda row: row.version)
        return rows

    @staticmethod
    def _find_collection(state: StationState, collection_id: str) -> Optional[Collection]:
        for row in state.collections.values():
            if row.collection_id == collection_id:
                return row
        return None

    @staticmethod
    def _find_lot(state: StationState, lot_id: str) -> Optional[SemenLot]:
        for row in state.semen_lots.values():
            if row.lot_id == lot_id:
                return row
        return None

    @staticmethod
    def _lot_for_collection(state: StationState, collection_id: str) -> Optional[SemenLot]:
        rows = [row for row in state.semen_lots.values() if row.collection_id == collection_id]
        rows.sort(key=lambda row: row.lot_id)
        return rows[0] if rows else None

    @staticmethod
    def _lot_collection_date(state: StationState, lot: SemenLot) -> Optional[str]:
        """Return the lot's collection date, read from the collection event that produced it."""
        for row in state.collections.values():
            if row.collection_id == lot.collection_id:
                return row.collection_date
        return None

    @staticmethod
    def _shipment_versions(state: StationState, semen_shipment_id: str) -> List[SemenShipment]:
        rows = [row for row in state.semen_shipments.values() if row.semen_shipment_id == semen_shipment_id]
        rows.sort(key=lambda row: row.version)
        return rows

    @staticmethod
    def _release_for(state: StationState, semen_shipment_id: str, version: int) -> Optional[CourierRelease]:
        rows = [
            row
            for row in state.courier_releases.values()
            if row.semen_shipment_id == semen_shipment_id and row.semen_shipment_version == version
        ]
        rows.sort(key=lambda row: row.courier_release_id)
        return rows[0] if rows else None

    @staticmethod
    def _allocate(work: StationState, seq_attr: str, prefix: str, taken) -> str:
        seq = getattr(work, seq_attr)
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in taken:
                break
        setattr(work, seq_attr, seq)
        return candidate

    def _add_release(
        self,
        work: StationState,
        semen_shipment_id: str,
        version: int,
        carrier_service: str,
        waybill_number: str,
        prepared_at: str,
    ) -> None:
        release_id = self._allocate(work, "courier_release_seq", "CRL-2026-", work.courier_releases)
        work.courier_releases[release_id] = CourierRelease(
            courier_release_id=release_id,
            semen_shipment_id=semen_shipment_id,
            semen_shipment_version=version,
            carrier_service=carrier_service,
            waybill_number=waybill_number,
            prepared_at=prepared_at,
            released_by=STATION_ID,
        )

    @staticmethod
    def _collection_payload(collection: Collection) -> dict:
        return {
            "collection_id": collection.collection_id,
            "stallion_id": collection.stallion_id,
            "collection_date": collection.collection_date,
            "semen_type": collection.semen_type,
            "linked_order_ids": list(collection.linked_order_ids),
            "status": collection.status,
            "volume_ml": collection.volume_ml,
            "concentration_million_per_ml": collection.concentration_million_per_ml,
            "progressive_motility_pct": collection.progressive_motility_pct,
            "total_sperm_billion": collection.total_sperm_billion,
            "extender": collection.extender,
        }

    @staticmethod
    def _lot_payload(lot: SemenLot) -> dict:
        return {
            "lot_id": lot.lot_id,
            "stallion_id": lot.stallion_id,
            "collection_id": lot.collection_id,
            "semen_type": lot.semen_type,
            "doses_produced": lot.doses_produced,
            "doses_available": lot.doses_available,
            "doses_released": lot.doses_released,
            "doses_written_off": lot.doses_written_off,
            "quality_status": lot.quality_status,
            "freeze_date": lot.freeze_date,
            "post_thaw_progressive_motility_pct": lot.post_thaw_progressive_motility_pct,
            "post_thaw_motile_sperm_million_per_dose": lot.post_thaw_motile_sperm_million_per_dose,
        }

    @staticmethod
    def _shipment_wire(shipment: SemenShipment) -> dict:
        return {key: getattr(shipment, key) for key in WIRE_SHIPMENT_KEYS}

    @staticmethod
    def _order_wire(order: SemenOrder) -> dict:
        return {key: getattr(order, key) for key in WIRE_ORDER_KEYS}

    @staticmethod
    def _decision_payload(state: StationState, semen_order_id: str, version: int) -> Optional[dict]:
        decision = state.order_decisions.get(_order_key(semen_order_id, version))
        if decision is None:
            return None
        return {"decision": decision.decision, "decided_at": decision.decided_at}

    def _normalise_measurements(
        self,
        volume_ml,
        concentration_million_per_ml,
        progressive_motility_pct,
        extender,
    ) -> Tuple[Optional[dict], Optional[Tuple[float, float, float, str]]]:
        if not _is_number(volume_ml) or float(volume_ml) <= 0:
            return _error("INVALID_MEASUREMENT", "volume_ml must be a finite number greater than zero", "volume_ml"), None
        if not _is_number(concentration_million_per_ml) or float(concentration_million_per_ml) <= 0:
            return (
                _error(
                    "INVALID_MEASUREMENT",
                    "concentration_million_per_ml must be a finite number greater than zero",
                    "concentration_million_per_ml",
                ),
                None,
            )
        if not _is_number(progressive_motility_pct):
            return _error("INVALID_MEASUREMENT", "progressive_motility_pct must be a number", "progressive_motility_pct"), None
        if float(progressive_motility_pct) < 0.0 or float(progressive_motility_pct) > 100.0:
            return (
                _error("INVALID_MEASUREMENT", "progressive_motility_pct must be from 0 through 100", "progressive_motility_pct"),
                None,
            )
        if not isinstance(extender, str) or not extender.strip():
            return _error("INVALID_ARGUMENT", "extender must be a non-empty string, such as INRA 96 or BotuSemen", "extender"), None
        volume = float(_q1(_dec(volume_ml)))
        concentration = float(_q1(_dec(concentration_million_per_ml)))
        motility = float(_q1(_dec(progressive_motility_pct)))
        if volume <= 0 or concentration <= 0:
            return _error("INVALID_MEASUREMENT", "volume_ml and concentration_million_per_ml must round to a value greater than zero", "volume_ml"), None
        return None, (volume, concentration, motility, extender.strip())

    def _check_linked_orders(
        self,
        state: StationState,
        linked_order_ids,
        stallion_id: str,
        semen_type: str,
        collection_date_text: str,
    ) -> Tuple[Optional[dict], List[str]]:
        if linked_order_ids is None:
            return None, []
        if not isinstance(linked_order_ids, list):
            return _error("INVALID_ARGUMENT", "linked_order_ids must be a list of semen order IDs", "linked_order_ids"), []
        kept: List[str] = []
        for order_id in linked_order_ids:
            if not isinstance(order_id, str) or not order_id.strip():
                return _error("INVALID_ARGUMENT", "linked_order_ids must contain non-empty semen order IDs", "linked_order_ids"), []
            order_id = order_id.strip()
            if order_id in kept:
                continue
            kept.append(order_id)
            rows = self._orders_for(state, order_id)
            if not rows:
                return _error("UNKNOWN_ORDER", f"Semen order {order_id} was not received", "linked_order_ids"), []
            current = rows[-1]
            if current.status in TERMINAL_ORDER_STATUSES:
                return (
                    _error(
                        "TERMINAL_ORDER",
                        f"Semen order {order_id} version {current.version} is {current.status} and cannot be linked",
                        "linked_order_ids",
                    ),
                    [],
                )
            if current.stallion_id != stallion_id:
                return (
                    _error(
                        "ORDER_STALLION_MISMATCH",
                        f"Semen order {order_id} is for stallion {current.stallion_id}",
                        "linked_order_ids",
                    ),
                    [],
                )
            if current.semen_type != semen_type:
                return (
                    _error(
                        "ORDER_SEMEN_TYPE_MISMATCH",
                        f"Semen order {order_id} is for semen_type {current.semen_type}",
                        "semen_type",
                    ),
                    [],
                )
            if semen_type == "FRESH_COOLED":
                if collection_date_text != current.collection_date:
                    return (
                        _error(
                            "ORDER_COLLECTION_DATE_MISMATCH",
                            f"Semen order {order_id} requires a FRESH_COOLED collection on {current.collection_date}",
                            "collection_date",
                        ),
                        [],
                    )
            else:
                try:
                    ship_by = _parse_date(current.requested_ship_date)
                    collected = _parse_date(collection_date_text)
                except ValueError:
                    ship_by, collected = None, None
                if ship_by is not None and collected is not None and collected > ship_by:
                    return (
                        _error(
                            "ORDER_DATE_RULE",
                            f"A FROZEN collection for semen order {order_id} must be on or before "
                            f"requested_ship_date {current.requested_ship_date}",
                            "collection_date",
                        ),
                        [],
                    )
        return None, kept

    def _shipment_reasons(
        self,
        state: StationState,
        semen_order_id: str,
        semen_order_version: int,
        lot_id: str,
        doses_shipped: int,
        shipping_method: str,
        container_id: str,
        temperature: Decimal,
        shipped_at: datetime,
        receiving_vet_id: str,
        stallion_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        collection_date: Optional[str] = None,
    ) -> List[Tuple[str, str, str]]:
        reasons: List[Tuple[str, str, str]] = []
        rows = self._orders_for(state, semen_order_id)
        if not rows:
            return [("UNKNOWN_ORDER", f"Semen order {semen_order_id} was not received", "semen_order_id")]
        order = next((row for row in rows if row.version == semen_order_version), None)
        if order is None:
            return [
                (
                    "UNKNOWN_VERSION",
                    f"Semen order {semen_order_id} version {semen_order_version} was not received",
                    "semen_order_version",
                )
            ]
        highest = rows[-1]
        if highest.version != order.version:
            reasons.append(
                (
                    "ORDER_VERSION_NOT_CURRENT",
                    f"Semen order {semen_order_id} version {order.version} is not current; version {highest.version} is",
                    "semen_order_version",
                )
            )
        if order.status in TERMINAL_ORDER_STATUSES:
            reasons.append(
                (
                    "ORDER_TERMINAL",
                    f"Semen order {semen_order_id} version {order.version} is {order.status} and cannot authorize an export",
                    "semen_order_id",
                )
            )
        decision = state.order_decisions.get(_order_key(semen_order_id, order.version))
        if decision is None or decision.decision != "ACCEPTED":
            reasons.append(
                (
                    "ORDER_NOT_ACCEPTED",
                    f"Semen order {semen_order_id} version {order.version} has no ACCEPTED local decision",
                    "semen_order_version",
                )
            )
        lot = self._find_lot(state, lot_id)
        if lot is None:
            reasons.append(("UNKNOWN_LOT", f"Semen lot {lot_id} was not found", "lot_id"))
            return reasons
        required_quality = "AVAILABLE" if order.semen_type == "FRESH_COOLED" else "QUALIFIED"
        if lot.quality_status != required_quality:
            reasons.append(
                (
                    "LOT_NOT_SHIPPABLE",
                    f"Semen lot {lot_id} has quality_status {lot.quality_status}; {required_quality} is required",
                    "lot_id",
                )
            )
        if lot.stallion_id != order.stallion_id:
            reasons.append(
                ("LOT_STALLION_MISMATCH", f"Semen lot {lot_id} is from stallion {lot.stallion_id}", "lot_id")
            )
        if lot.semen_type != order.semen_type:
            reasons.append(
                (
                    "SEMEN_TYPE_MISMATCH",
                    f"Semen lot {lot_id} semen_type {lot.semen_type} does not match the order's {order.semen_type}",
                    "lot_id",
                )
            )
        expected_method = "COOLED_OVERNIGHT" if lot.semen_type == "FRESH_COOLED" else "FROZEN_OVERNIGHT"
        if shipping_method != expected_method:
            reasons.append(
                (
                    "SHIPPING_METHOD_MISMATCH",
                    f"Semen type {lot.semen_type} requires shipping_method {expected_method}",
                    "shipping_method",
                )
            )
        lot_collection_date = self._lot_collection_date(state, lot)
        try:
            lot_date = _parse_date(lot_collection_date)
            order_collection_date = _parse_date(order.collection_date)
            order_ship_by = _parse_date(order.requested_ship_date)
        except ValueError:
            lot_date, order_collection_date, order_ship_by = None, None, None
            reasons.append(
                (
                    "INVALID_COLLECTION_DATE",
                    f"Semen lot {lot_id} has no readable collection_date on its collection event",
                    "lot_id",
                )
            )
        if lot_date is not None:
            if lot.semen_type == "FRESH_COOLED":
                if order_collection_date is not None and lot_date != order_collection_date:
                    reasons.append(
                        (
                            "COLLECTION_DATE_RULE",
                            f"A FRESH_COOLED order requires a lot collected on {order.collection_date}",
                            "lot_id",
                        )
                    )
            elif order_ship_by is not None and lot_date > order_ship_by:
                reasons.append(
                    (
                        "COLLECTION_DATE_RULE",
                        f"A FROZEN order requires a lot collected on or before {order.requested_ship_date}",
                        "lot_id",
                    )
                )
        if receiving_vet_id != order.receiving_vet_id:
            reasons.append(
                (
                    "RECEIVING_VET_MISMATCH",
                    f"receiving_vet_id must match the order's {order.receiving_vet_id}",
                    "receiving_vet_id",
                )
            )
        if doses_shipped < 1:
            reasons.append(("INVALID_DOSES", "doses_shipped must be at least 1", "doses_shipped"))
        else:
            if doses_shipped > order.doses_requested:
                reasons.append(
                    (
                        "DOSES_EXCEED_ORDER",
                        f"doses_shipped {doses_shipped} exceeds the order's doses_requested {order.doses_requested}",
                        "doses_shipped",
                    )
                )
            if doses_shipped > lot.doses_available:
                reasons.append(
                    (
                        "INSUFFICIENT_DOSES",
                        f"Semen lot {lot_id} has {lot.doses_available} doses_available",
                        "doses_shipped",
                    )
                )
        if lot.semen_type == "FRESH_COOLED":
            if container_id not in COOLED_CONTAINERS:
                reasons.append(
                    (
                        "INVALID_CONTAINER",
                        "Cooled shipments require container_id EQ-CONT-17, EQ-CONT-18 or EQ-CONT-19",
                        "container_id",
                    )
                )
            if temperature < COOLED_TEMP_MIN or temperature > COOLED_TEMP_MAX:
                reasons.append(
                    (
                        "TEMPERATURE_OUT_OF_RANGE",
                        "Cooled shipment temperature_c must be between 4.0 and 6.0",
                        "temperature_c",
                    )
                )
        else:
            if not container_id:
                reasons.append(
                    ("INVALID_CONTAINER", "Frozen shipments require a non-empty dry-shipper container_id", "container_id")
                )
            if temperature > FROZEN_TEMP_MAX:
                reasons.append(
                    (
                        "TEMPERATURE_OUT_OF_RANGE",
                        "Frozen shipment temperature_c must be at or below -150.0",
                        "temperature_c",
                    )
                )
        if shipped_at > self._now():
            reasons.append(("SHIPPED_AT_IN_FUTURE", "shipped_at must not be after current_time", "shipped_at"))
        ship_date = _ny_date_of(shipped_at, state.time_zone)
        if lot_date is not None and ship_date < lot_date:
            reasons.append(
                (
                    "SHIP_DATE_BEFORE_COLLECTION",
                    f"shipped_at New York date {ship_date.isoformat()} precedes collection_date {lot_collection_date}",
                    "shipped_at",
                )
            )
        elif ship_date < SEASON_START or ship_date > SEASON_END:
            reasons.append(
                (
                    "SHIP_DATE_OUT_OF_SEASON",
                    "shipped_at New York date must fall inside 2026-02-15 through 2026-06-30",
                    "shipped_at",
                )
            )
        if stallion_id is not None and stallion_id != order.stallion_id:
            reasons.append(
                ("STALLION_MISMATCH", f"stallion_id must match the order's {order.stallion_id}", "stallion_id")
            )
        if mare_id is not None and mare_id != order.mare_id:
            reasons.append(("MARE_MISMATCH", f"mare_id must match the order's {order.mare_id}", "mare_id"))
        if collection_date is not None and lot_date is not None and collection_date != lot_collection_date:
            reasons.append(
                (
                    "COLLECTION_DATE_MISMATCH",
                    f"collection_date must match the lot's collection date {lot_collection_date}",
                    "collection_date",
                )
            )
        return reasons

    # -- handoff: receive semen orders -------------------------------------
    @tool
    def import_semen_order(
        self,
        semen_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        season_id: str,
        farm_id: str,
        mare_id: str,
        stallion_id: str,
        collection_date: str,
        doses_requested: int,
        dose_unit: str,
        semen_type: str,
        shipping_method: str,
        receiving_vet_id: str,
        status: str,
        requested_ship_date: str,
    ) -> dict:
        """Receive one versioned semen order wire from Bluegrass Broodmare Farm and store it verbatim.

        The version must follow the producer's sequence: version 1 needs a null predecessor_version,
        and every later version must be the next number after the highest received version and cite
        that version. Once the current version is CANCELLED or WITHDRAWN no later version is accepted.
        An exact duplicate is refused and nothing is written.

        Args:
            semen_order_id: Stable semen order business ID from the producer, such as SEM-2026-0034.
            version: Version number supplied by the producer, at least 1.
            predecessor_version: Immediately prior version, or null for version 1.
            season_id: Breeding season reference, such as BRD-2026-KY.
            farm_id: Ordering farm reference, such as FRM-001.
            mare_id: Mare reference, such as MARE-2026-0147.
            stallion_id: Stallion reference, such as STL-2026-0021.
            collection_date: America/New_York requested collection date, YYYY-MM-DD.
            doses_requested: Integer doses requested, at least 1.
            dose_unit: Must be "dose".
            semen_type: FRESH_COOLED or FROZEN.
            shipping_method: COOLED_OVERNIGHT or FROZEN_OVERNIGHT.
            receiving_vet_id: Receiving veterinarian reference, such as VET-012.
            status: REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN.
            requested_ship_date: America/New_York requested shipment date, YYYY-MM-DD.

        Returns:
            The exact stored semen_order wire object with all fifteen wire keys. On refusal, an error
            object with code DUPLICATE_IMPORT, VERSION_CONFLICT, OUT_OF_SEQUENCE or TERMINAL_ORDER and
            the state left unchanged.
        """
        for field_name, value in (
            ("semen_order_id", semen_order_id),
            ("season_id", season_id),
            ("farm_id", farm_id),
            ("mare_id", mare_id),
            ("stallion_id", stallion_id),
            ("receiving_vet_id", receiving_vet_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_ARGUMENT", f"{field_name} must be a non-empty string", field_name)
        if not _is_int(version) or version < 1:
            return _error("INVALID_ARGUMENT", "version must be an integer of at least 1", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error(
                "INVALID_ARGUMENT", "predecessor_version must be null or an integer of at least 1", "predecessor_version"
            )
        if not _is_int(doses_requested) or doses_requested < 1:
            return _error("INVALID_ARGUMENT", "doses_requested must be a positive integer", "doses_requested")
        if dose_unit != "dose":
            return _error("INVALID_DOSE_UNIT", "dose_unit must be 'dose'", "dose_unit")
        if semen_type not in SEMEN_TYPES:
            return _error("INVALID_ARGUMENT", "semen_type must be FRESH_COOLED or FROZEN", "semen_type")
        if shipping_method not in SHIPPING_METHODS:
            return _error(
                "INVALID_ARGUMENT", "shipping_method must be COOLED_OVERNIGHT or FROZEN_OVERNIGHT", "shipping_method"
            )
        if status not in ORDER_STATUSES:
            return _error(
                "INVALID_ARGUMENT", "status must be REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN", "status"
            )
        try:
            _parse_date(collection_date)
        except ValueError:
            return _error("INVALID_DATE", "collection_date must be a YYYY-MM-DD calendar date", "collection_date")
        try:
            _parse_date(requested_ship_date)
        except ValueError:
            return _error("INVALID_DATE", "requested_ship_date must be a YYYY-MM-DD calendar date", "requested_ship_date")

        incoming = {
            "semen_order_id": semen_order_id,
            "version": version,
            "predecessor_version": predecessor_version,
            "season_id": season_id,
            "farm_id": farm_id,
            "mare_id": mare_id,
            "stallion_id": stallion_id,
            "collection_date": collection_date,
            "doses_requested": doses_requested,
            "dose_unit": dose_unit,
            "semen_type": semen_type,
            "shipping_method": shipping_method,
            "receiving_vet_id": receiving_vet_id,
            "status": status,
            "requested_ship_date": requested_ship_date,
        }

        rows = self._orders_for(self.config, semen_order_id)
        existing = next((row for row in rows if row.version == version), None)
        if existing is not None:
            if all(getattr(existing, key) == incoming[key] for key in WIRE_ORDER_KEYS):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Semen order {semen_order_id} version {version} has already been imported",
                    "version",
                )
            return _error(
                "VERSION_CONFLICT",
                f"Semen order {semen_order_id} version {version} was already imported with different values; "
                "a correction must be a new version",
                "version",
            )
        highest = rows[-1] if rows else None
        if version == 1:
            if predecessor_version is not None:
                return _error(
                    "OUT_OF_SEQUENCE",
                    f"Semen order {semen_order_id} version 1 must have predecessor_version null",
                    "predecessor_version",
                )
        else:
            if predecessor_version is None:
                return _error(
                    "OUT_OF_SEQUENCE",
                    f"Semen order {semen_order_id} version {version} must cite predecessor_version {version - 1}",
                    "predecessor_version",
                )
            if highest is None:
                return _error(
                    "OUT_OF_SEQUENCE",
                    f"Semen order {semen_order_id} has no version {predecessor_version} on file; version 1 must arrive first",
                    "predecessor_version",
                )
            if predecessor_version != highest.version:
                return _error(
                    "OUT_OF_SEQUENCE",
                    f"predecessor_version {predecessor_version} does not match the current highest version "
                    f"{highest.version} of semen order {semen_order_id}",
                    "predecessor_version",
                )
            if version != highest.version + 1:
                return _error(
                    "OUT_OF_SEQUENCE",
                    f"Semen order {semen_order_id} version {version} skips version {highest.version + 1}",
                    "version",
                )
            if highest.status in TERMINAL_ORDER_STATUSES:
                return _error(
                    "TERMINAL_ORDER",
                    f"Semen order {semen_order_id} version {highest.version} is {highest.status} and is not replaced",
                    "version",
                )

        work = self.config.model_copy(deep=True)
        stored = SemenOrder(**incoming, received_at=self._now_text())
        work.semen_orders[_order_key(semen_order_id, version)] = stored
        state = self._commit(work)
        return self._order_wire(state.semen_orders[_order_key(semen_order_id, version)])

    @tool
    def list_semen_orders(self, status: Optional[str] = None) -> dict:
        """List the current version of every received semen order for review, decision and export.

        Read-only. Every received order contributes exactly one item, its highest received version,
        with the station's local decision for that version.

        Args:
            status: Optional current status filter: REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN.

        Returns:
            An object with an orders list ordered by received_at descending, each item carrying
            semen_order_id, current_version, status, farm_id, mare_id, stallion_id, collection_date,
            requested_ship_date, doses_requested, dose_unit, semen_type, shipping_method,
            receiving_vet_id and local_decision (null, or decision plus decided_at).
        """
        if status is not None and status not in ORDER_STATUSES:
            return _error("INVALID_ARGUMENT", "status must be REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN", "status")
        current_rows: List[SemenOrder] = []
        for semen_order_id in sorted({row.semen_order_id for row in self.config.semen_orders.values()}):
            rows = self._orders_for(self.config, semen_order_id)
            if rows:
                current_rows.append(rows[-1])
        if status is not None:
            current_rows = [row for row in current_rows if row.status == status]
        current_rows.sort(key=lambda row: row.semen_order_id)
        current_rows.sort(key=lambda row: _sort_ts(row.received_at), reverse=True)
        orders = []
        for row in current_rows:
            orders.append(
                {
                    "semen_order_id": row.semen_order_id,
                    "current_version": row.version,
                    "status": row.status,
                    "farm_id": row.farm_id,
                    "mare_id": row.mare_id,
                    "stallion_id": row.stallion_id,
                    "collection_date": row.collection_date,
                    "requested_ship_date": row.requested_ship_date,
                    "doses_requested": row.doses_requested,
                    "dose_unit": row.dose_unit,
                    "semen_type": row.semen_type,
                    "shipping_method": row.shipping_method,
                    "receiving_vet_id": row.receiving_vet_id,
                    "local_decision": self._decision_payload(self.config, row.semen_order_id, row.version),
                }
            )
        return {"orders": orders}

    @tool
    def get_semen_order(self, semen_order_id: str, version: Optional[int] = None) -> dict:
        """Read one received semen order version with every wire value, receipt time and local decision.

        Read-only.

        Args:
            semen_order_id: Received semen order business ID, such as SEM-2026-0034.
            version: Optional exact received version; omit for the highest received version.

        Returns:
            An object with semen_order (all fifteen wire keys), received_at, is_current and
            local_decision (null, or decision plus decided_at). Refuses with UNKNOWN_ORDER or
            UNKNOWN_VERSION when the business ID or version was never received.
        """
        if not isinstance(semen_order_id, str) or not semen_order_id.strip():
            return _error("INVALID_ARGUMENT", "semen_order_id must be a non-empty string", "semen_order_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("INVALID_ARGUMENT", "version must be an integer of at least 1", "version")
        rows = self._orders_for(self.config, semen_order_id)
        if not rows:
            return _error("UNKNOWN_ORDER", f"Semen order {semen_order_id} was not received", "semen_order_id")
        highest = rows[-1]
        if version is None:
            row = highest
        else:
            row = next((item for item in rows if item.version == version), None)
            if row is None:
                return _error(
                    "UNKNOWN_VERSION",
                    f"Semen order {semen_order_id} version {version} was not received; received versions are "
                    f"{[item.version for item in rows]}",
                    "version",
                )
        return {
            "semen_order": self._order_wire(row),
            "received_at": row.received_at,
            "is_current": row.version == highest.version,
            "local_decision": self._decision_payload(self.config, row.semen_order_id, row.version),
        }

    @tool
    def decide_semen_order(self, semen_order_id: str, semen_order_version: int, decision: Literal["ACCEPTED", "DECLINED"]) -> dict:
        """Record the station's local acceptance or decline decision for the current order version.

        The cited version must be the highest received version and the received status must not be
        CANCELLED or WITHDRAWN. The station never edits the received order wire; export requires the
        latest decision for the cited current version to be ACCEPTED.

        Args:
            semen_order_id: Received semen order business ID.
            semen_order_version: Exact received order version to decide; must be current.
            decision: ACCEPTED or DECLINED.

        Returns:
            The decision object with semen_order_id, semen_order_version, decision and decided_at.
            Refuses with UNKNOWN_ORDER, UNKNOWN_VERSION, ORDER_VERSION_NOT_CURRENT or TERMINAL_ORDER.
        """
        if not isinstance(semen_order_id, str) or not semen_order_id.strip():
            return _error("INVALID_ARGUMENT", "semen_order_id must be a non-empty string", "semen_order_id")
        if not _is_int(semen_order_version) or semen_order_version < 1:
            return _error("INVALID_ARGUMENT", "semen_order_version must be an integer of at least 1", "semen_order_version")
        if decision not in ("ACCEPTED", "DECLINED"):
            return _error("INVALID_ARGUMENT", "decision must be ACCEPTED or DECLINED", "decision")
        rows = self._orders_for(self.config, semen_order_id)
        if not rows:
            return _error("UNKNOWN_ORDER", f"Semen order {semen_order_id} was not received", "semen_order_id")
        row = next((item for item in rows if item.version == semen_order_version), None)
        if row is None:
            return _error(
                "UNKNOWN_VERSION",
                f"Semen order {semen_order_id} version {semen_order_version} was not received",
                "semen_order_version",
            )
        if rows[-1].version != row.version:
            return _error(
                "ORDER_VERSION_NOT_CURRENT",
                f"Semen order {semen_order_id} version {row.version} is not current; version {rows[-1].version} is",
                "semen_order_version",
            )
        if row.status in TERMINAL_ORDER_STATUSES:
            return _error(
                "TERMINAL_ORDER",
                f"Semen order {semen_order_id} version {row.version} is {row.status} and cannot be decided",
                "semen_order_version",
            )
        work = self.config.model_copy(deep=True)
        key = _order_key(semen_order_id, row.version)
        work.order_decisions[key] = OrderDecision(
            semen_order_id=semen_order_id,
            semen_order_version=row.version,
            decision=decision,
            decided_at=self._now_text(),
        )
        state = self._commit(work)
        stored = state.order_decisions[key]
        return {
            "semen_order_id": stored.semen_order_id,
            "semen_order_version": stored.semen_order_version,
            "decision": stored.decision,
            "decided_at": stored.decided_at,
        }

    # -- stallion planning --------------------------------------------------
    @tool
    def list_stallions(self) -> dict:
        """List the station's stallion reference rows with collection status and default cadence.

        Read-only.

        Returns:
            An object with a stallions list ordered by stallion_id; each row carries stallion_id,
            registered_name, registry_id, season_id, standing_farm_id, collection_status and
            default_collection_cadence_days.
        """
        stallions = [row for _, row in sorted(self.config.stallions.items(), key=lambda item: item[0])]
        return {
            "stallions": [
                {
                    "stallion_id": row.stallion_id,
                    "registered_name": row.registered_name,
                    "registry_id": row.registry_id,
                    "season_id": row.season_id,
                    "standing_farm_id": row.standing_farm_id,
                    "collection_status": row.collection_status,
                    "default_collection_cadence_days": row.default_collection_cadence_days,
                }
                for row in stallions
            ]
        }

    @tool
    def schedule_collection(
        self,
        stallion_id: str,
        collection_date: str,
        semen_type: Literal["FRESH_COOLED", "FROZEN"],
        linked_order_ids: Optional[List[str]] = None,
    ) -> dict:
        """Plan a stallion collection on a date and semen type, enforcing season and cadence.

        The stallion must exist and be COLLECTING. The date must be a valid America/New_York calendar
        date inside 2026-02-15 through 2026-06-30, not before the current New York date, and at least
        the stallion's default cadence (2 days) away from every other PLANNED or COLLECTED collection.
        Linked orders must be received, current and non-terminal, match the stallion and semen type,
        and satisfy the semen-type date rule.

        Args:
            stallion_id: Stallion reference, such as STL-2026-0021.
            collection_date: America/New_York collection date, YYYY-MM-DD.
            semen_type: FRESH_COOLED or FROZEN.
            linked_order_ids: Optional received semen order IDs to link; defaults to no links.

        Returns:
            The planned collection with a generated collection_id and null measurement fields.
            Refusals carry codes UNKNOWN_STALLION, STALLION_NOT_COLLECTING, OUT_OF_SEASON,
            DATE_IN_PAST or CADENCE_CONFLICT.
        """
        if not isinstance(stallion_id, str) or not stallion_id.strip():
            return _error("INVALID_ARGUMENT", "stallion_id must be a non-empty string", "stallion_id")
        if semen_type not in SEMEN_TYPES:
            return _error("INVALID_ARGUMENT", "semen_type must be FRESH_COOLED or FROZEN", "semen_type")
        try:
            wanted = _parse_date(collection_date)
        except ValueError:
            return _error("INVALID_DATE", "collection_date must be a YYYY-MM-DD calendar date", "collection_date")
        stallion = self.config.stallions.get(stallion_id)
        if stallion is None:
            return _error(
                "UNKNOWN_STALLION",
                f"Stallion {stallion_id} is not on this station's roster; known ids are {sorted(self.config.stallions)}",
                "stallion_id",
            )
        if stallion.collection_status != "COLLECTING":
            return _error(
                "STALLION_NOT_COLLECTING",
                f"Stallion {stallion_id} has collection_status {stallion.collection_status}; COLLECTING is required",
                "stallion_id",
            )
        if wanted < SEASON_START or wanted > SEASON_END:
            return _error(
                "OUT_OF_SEASON",
                f"collection_date must fall inside the 2026-02-15 through 2026-06-30 breeding season",
                "collection_date",
            )
        if wanted < self._ny_today():
            return _error(
                "DATE_IN_PAST",
                f"collection_date {wanted.isoformat()} is before the current New York date {self._ny_today().isoformat()}",
                "collection_date",
            )
        cadence = max(stallion.default_collection_cadence_days, 1)
        for row in sorted(self.config.collections.values(), key=lambda item: item.collection_id):
            if row.stallion_id != stallion_id or row.status == "CANCELLED":
                continue
            try:
                other = _parse_date(row.collection_date)
            except ValueError:
                continue
            if abs((wanted - other).days) < cadence:
                return _error(
                    "CADENCE_CONFLICT",
                    f"Stallion {stallion_id} already has a collection on {row.collection_date}; "
                    f"collections must be at least {cadence} days apart",
                    "collection_date",
                )
        problem, kept = self._check_linked_orders(
            self.config, linked_order_ids, stallion_id, semen_type, collection_date
        )
        if problem is not None:
            return problem
        work = self.config.model_copy(deep=True)
        collection_id = self._allocate(work, "collection_seq", "COL-2026-", work.collections)
        work.collections[collection_id] = Collection(
            collection_id=collection_id,
            stallion_id=stallion_id,
            collection_date=collection_date,
            semen_type=semen_type,
            linked_order_ids=kept,
            status="PLANNED",
        )
        state = self._commit(work)
        return self._collection_payload(state.collections[collection_id])

    @tool
    def cancel_collection(self, collection_id: str) -> dict:
        """Cancel a planned collection, or void a collected lot that has no released or lost doses.

        A PLANNED collection becomes CANCELLED. A COLLECTED collection may be voided only while its
        lot shows zero doses_released and zero doses_written_off; then the collection becomes
        CANCELLED, the lot becomes VOID and doses_available drops to 0 while measurements and
        doses_produced stay readable. Collection IDs are never reused.

        Args:
            collection_id: Collection business ID, such as COL-2026-0001.

        Returns:
            An object with the resulting collection and its semen_lot (null when the collection was
            only PLANNED). Refusals carry UNKNOWN_COLLECTION, ALREADY_CANCELLED or LOT_IN_USE.
        """
        if not isinstance(collection_id, str) or not collection_id.strip():
            return _error("INVALID_ARGUMENT", "collection_id must be a non-empty string", "collection_id")
        collection = self._find_collection(self.config, collection_id)
        if collection is None:
            return _error("UNKNOWN_COLLECTION", f"Collection {collection_id} was not found", "collection_id")
        if collection.status == "CANCELLED":
            return _error("ALREADY_CANCELLED", f"Collection {collection_id} is already CANCELLED", "collection_id")
        lot = self._lot_for_collection(self.config, collection_id) if collection.status == "COLLECTED" else None
        if lot is not None and (lot.doses_released > 0 or lot.doses_written_off > 0):
            return _error(
                "LOT_IN_USE",
                f"Collection {collection_id} has released doses and cannot be voided",
                "collection_id",
            )
        work = self.config.model_copy(deep=True)
        work_collection = self._find_collection(work, collection_id)
        work_collection.status = "CANCELLED"
        work_lot = self._lot_for_collection(work, collection_id) if collection.status == "COLLECTED" else None
        if work_lot is not None:
            work_lot.quality_status = "VOID"
            work_lot.doses_available = 0
        state = self._commit(work)
        state_collection = self._find_collection(state, collection_id)
        state_lot = self._lot_for_collection(state, collection_id) if collection.status == "COLLECTED" else None
        return {
            "collection": self._collection_payload(state_collection),
            "semen_lot": self._lot_payload(state_lot) if state_lot is not None else None,
        }

    @tool
    def record_collection(
        self,
        collection_id: str,
        volume_ml: float,
        concentration_million_per_ml: float,
        progressive_motility_pct: float,
        extender: str,
    ) -> dict:
        """Record a planned collection's measurements, compute total sperm and create its semen lot.

        The collection must still be PLANNED, its New York date must not be after the current New York
        date, and the stallion must be COLLECTING. Measurements are stored to one decimal.
        total_sperm_billion is volume x concentration x motility percent / 100 / 1000 rounded to three
        decimals and doses_produced is its floor. FRESH_COOLED lots become AVAILABLE with those doses;
        FROZEN lots become AWAITING_EVALUATION with zero shippable doses until post-thaw evaluation.

        Args:
            collection_id: Planned collection business ID.
            volume_ml: Gel-free volume in mL, one decimal and greater than zero.
            concentration_million_per_ml: Sperm concentration in million/mL, one decimal and greater than zero.
            progressive_motility_pct: Progressive motility percent, one decimal from 0 through 100.
            extender: Extender used, such as INRA 96 or BotuSemen.

        Returns:
            An object with the collected collection and the newly created semen_lot. Refusals carry
            UNKNOWN_COLLECTION, COLLECTION_NOT_PLANNED, FUTURE_COLLECTION_DATE,
            STALLION_NOT_COLLECTING or an ORDER_* / TERMINAL_ORDER link refusal.
        """
        if not isinstance(collection_id, str) or not collection_id.strip():
            return _error("INVALID_ARGUMENT", "collection_id must be a non-empty string", "collection_id")
        problem, measurements = self._normalise_measurements(
            volume_ml, concentration_million_per_ml, progressive_motility_pct, extender
        )
        if problem is not None:
            return problem
        volume, concentration, motility, extender_text = measurements
        collection = self._find_collection(self.config, collection_id)
        if collection is None:
            return _error("UNKNOWN_COLLECTION", f"Collection {collection_id} was not found", "collection_id")
        if collection.status != "PLANNED":
            return _error(
                "COLLECTION_NOT_PLANNED", f"Collection {collection_id} is not PLANNED", "collection_id"
            )
        stallion = self.config.stallions.get(collection.stallion_id)
        if stallion is None:
            return _error(
                "UNKNOWN_STALLION",
                f"Collection {collection_id} references unknown stallion {collection.stallion_id}",
                "stallion_id",
            )
        if stallion.collection_status != "COLLECTING":
            return _error(
                "STALLION_NOT_COLLECTING",
                f"Stallion {collection.stallion_id} has collection_status {stallion.collection_status}; COLLECTING is required",
                "stallion_id",
            )
        try:
            collection_day = _parse_date(collection.collection_date)
        except ValueError:
            return _error("INVALID_DATE", "The collection_date on file is not a YYYY-MM-DD date", "collection_date")
        if collection_day > self._ny_today():
            return _error(
                "FUTURE_COLLECTION_DATE",
                f"Collection {collection_id} is scheduled for {collection.collection_date}, after the current New York date "
                f"{self._ny_today().isoformat()}",
                "collection_id",
            )
        problem, _ = self._check_linked_orders(
            self.config, collection.linked_order_ids, collection.stallion_id, collection.semen_type, collection.collection_date
        )
        if problem is not None:
            return problem
        total_sperm, doses = _doses_from_measurements(volume, concentration, motility)
        work = self.config.model_copy(deep=True)
        lot_id = self._allocate(work, "lot_seq", "LOT-2026-", work.semen_lots)
        work_collection = self._find_collection(work, collection_id)
        work_collection.status = "COLLECTED"
        work_collection.volume_ml = volume
        work_collection.concentration_million_per_ml = concentration
        work_collection.progressive_motility_pct = motility
        work_collection.total_sperm_billion = total_sperm
        work_collection.extender = extender_text
        cooled = collection.semen_type == "FRESH_COOLED"
        work.semen_lots[lot_id] = SemenLot(
            lot_id=lot_id,
            stallion_id=collection.stallion_id,
            collection_id=collection_id,
            semen_type=collection.semen_type,
            doses_produced=doses,
            doses_available=doses if cooled else 0,
            doses_released=0,
            doses_written_off=0,
            quality_status="AVAILABLE" if cooled else "AWAITING_EVALUATION",
            freeze_date=None,
            post_thaw_progressive_motility_pct=None,
            post_thaw_motile_sperm_million_per_dose=None,
        )
        state = self._commit(work)
        return {
            "collection": self._collection_payload(self._find_collection(state, collection_id)),
            "semen_lot": self._lot_payload(state.semen_lots[lot_id]),
        }

    @tool
    def correct_collection_measurements(
        self,
        collection_id: str,
        volume_ml: float,
        concentration_million_per_ml: float,
        progressive_motility_pct: float,
        extender: str,
    ) -> dict:
        """Correct measured values on a collected lot before any dose is released or a frozen lot evaluated.

        Allowed only while the lot is AVAILABLE (cooled) or AWAITING_EVALUATION (frozen) with zero
        doses_released and zero doses_written_off. Total sperm and doses_produced are recomputed; a
        cooled lot's doses_available follows the new doses_produced while a frozen lot stays at zero.
        Collection date, stallion, semen type and lot_id never change.

        Args:
            collection_id: Collected collection business ID whose measurements are corrected.
            volume_ml: Corrected gel-free volume in mL, one decimal and greater than zero.
            concentration_million_per_ml: Corrected sperm concentration in million/mL, greater than zero.
            progressive_motility_pct: Corrected progressive motility percent from 0 through 100.
            extender: Corrected extender, such as INRA 96 or BotuSemen.

        Returns:
            An object with the corrected collection and its semen_lot. Refusals carry
            UNKNOWN_COLLECTION, COLLECTION_NOT_COLLECTED, UNKNOWN_LOT, LOT_ALREADY_EVALUATED,
            LOT_VOID or LOT_IN_USE.
        """
        if not isinstance(collection_id, str) or not collection_id.strip():
            return _error("INVALID_ARGUMENT", "collection_id must be a non-empty string", "collection_id")
        problem, measurements = self._normalise_measurements(
            volume_ml, concentration_million_per_ml, progressive_motility_pct, extender
        )
        if problem is not None:
            return problem
        volume, concentration, motility, extender_text = measurements
        collection = self._find_collection(self.config, collection_id)
        if collection is None:
            return _error("UNKNOWN_COLLECTION", f"Collection {collection_id} was not found", "collection_id")
        if collection.status != "COLLECTED":
            return _error(
                "COLLECTION_NOT_COLLECTED", f"Collection {collection_id} is not COLLECTED", "collection_id"
            )
        lot = self._lot_for_collection(self.config, collection_id)
        if lot is None:
            return _error("UNKNOWN_LOT", f"Collection {collection_id} has no semen lot", "collection_id")
        if lot.quality_status == "VOID":
            return _error("LOT_VOID", f"Semen lot {lot.lot_id} is VOID and cannot be corrected", "collection_id")
        if lot.quality_status in ("QUALIFIED", "FAILED"):
            return _error(
                "LOT_ALREADY_EVALUATED",
                f"Frozen lot {lot.lot_id} has already been evaluated as {lot.quality_status}",
                "collection_id",
            )
        if lot.doses_released > 0 or lot.doses_written_off > 0:
            return _error(
                "LOT_IN_USE",
                f"Semen lot {lot.lot_id} already has released or written-off doses and cannot be corrected",
                "collection_id",
            )
        total_sperm, doses = _doses_from_measurements(volume, concentration, motility)
        work = self.config.model_copy(deep=True)
        work_collection = self._find_collection(work, collection_id)
        work_collection.volume_ml = volume
        work_collection.concentration_million_per_ml = concentration
        work_collection.progressive_motility_pct = motility
        work_collection.total_sperm_billion = total_sperm
        work_collection.extender = extender_text
        work_lot = self._lot_for_collection(work, collection_id)
        work_lot.doses_produced = doses
        work_lot.doses_available = doses if work_lot.semen_type == "FRESH_COOLED" else 0
        state = self._commit(work)
        return {
            "collection": self._collection_payload(self._find_collection(state, collection_id)),
            "semen_lot": self._lot_payload(self._lot_for_collection(state, collection_id)),
        }

    @tool
    def evaluate_frozen_lot(
        self,
        lot_id: str,
        freeze_date: str,
        post_thaw_progressive_motility_pct: float,
        post_thaw_motile_sperm_million_per_dose: int,
    ) -> dict:
        """Record the required post-thaw evaluation of a frozen lot and release doses only if it qualifies.

        The lot must be FROZEN and AWAITING_EVALUATION. freeze_date must be on or after the collection
        date and not after the current New York date. At least 30.0% post-thaw progressive motility and
        at least 200 million post-thaw progressively motile sperm per dose makes the lot QUALIFIED with
        doses_available equal to doses_produced; otherwise it becomes FAILED with zero available and its
        produced doses written off. No re-evaluation is allowed.

        Args:
            lot_id: Frozen semen lot ID, such as LOT-2026-0002.
            freeze_date: America/New_York freeze date, YYYY-MM-DD.
            post_thaw_progressive_motility_pct: Post-thaw progressive motility percent, one decimal.
            post_thaw_motile_sperm_million_per_dose: Post-thaw progressively motile sperm per dose in millions.

        Returns:
            The evaluated semen lot object. Refusals carry UNKNOWN_LOT, LOT_NOT_FROZEN,
            LOT_NOT_AWAITING_EVALUATION, FREEZE_DATE_BEFORE_COLLECTION or FREEZE_DATE_IN_FUTURE.
        """
        if not isinstance(lot_id, str) or not lot_id.strip():
            return _error("INVALID_ARGUMENT", "lot_id must be a non-empty string", "lot_id")
        if not _is_number(post_thaw_progressive_motility_pct):
            return _error(
                "INVALID_ARGUMENT",
                "post_thaw_progressive_motility_pct must be a number",
                "post_thaw_progressive_motility_pct",
            )
        if float(post_thaw_progressive_motility_pct) < 0.0 or float(post_thaw_progressive_motility_pct) > 100.0:
            return _error(
                "INVALID_ARGUMENT",
                "post_thaw_progressive_motility_pct must be from 0 through 100",
                "post_thaw_progressive_motility_pct",
            )
        if not _is_int(post_thaw_motile_sperm_million_per_dose) or post_thaw_motile_sperm_million_per_dose < 0:
            return _error(
                "INVALID_ARGUMENT",
                "post_thaw_motile_sperm_million_per_dose must be a non-negative integer",
                "post_thaw_motile_sperm_million_per_dose",
            )
        try:
            freeze_day = _parse_date(freeze_date)
        except ValueError:
            return _error("INVALID_DATE", "freeze_date must be a YYYY-MM-DD calendar date", "freeze_date")
        lot = self._find_lot(self.config, lot_id)
        if lot is None:
            return _error("UNKNOWN_LOT", f"Semen lot {lot_id} was not found", "lot_id")
        if lot.semen_type != "FROZEN":
            return _error(
                "LOT_NOT_FROZEN", f"Semen lot {lot_id} has semen_type {lot.semen_type}; FROZEN is required", "lot_id"
            )
        if lot.quality_status != "AWAITING_EVALUATION":
            return _error(
                "LOT_NOT_AWAITING_EVALUATION",
                f"Lot {lot_id} is not awaiting frozen evaluation; quality_status is {lot.quality_status}",
                "lot_id",
            )
        collection = self._find_collection(self.config, lot.collection_id)
        if collection is not None:
            try:
                collected_day = _parse_date(collection.collection_date)
            except ValueError:
                collected_day = None
            if collected_day is not None and freeze_day < collected_day:
                return _error(
                    "FREEZE_DATE_BEFORE_COLLECTION",
                    f"freeze_date must be on or after the collection date {collection.collection_date}",
                    "freeze_date",
                )
        if freeze_day > self._ny_today():
            return _error(
                "FREEZE_DATE_IN_FUTURE",
                f"freeze_date must not be after the current New York date {self._ny_today().isoformat()}",
                "freeze_date",
            )
        motility = float(_q1(_dec(post_thaw_progressive_motility_pct)))
        qualified = (
            _dec(motility) >= FROZEN_MOTILITY_MIN
            and post_thaw_motile_sperm_million_per_dose >= FROZEN_MOTILE_PER_DOSE_MIN
        )
        work = self.config.model_copy(deep=True)
        work_lot = self._find_lot(work, lot_id)
        work_lot.freeze_date = freeze_date
        work_lot.post_thaw_progressive_motility_pct = motility
        work_lot.post_thaw_motile_sperm_million_per_dose = post_thaw_motile_sperm_million_per_dose
        if qualified:
            work_lot.quality_status = "QUALIFIED"
            work_lot.doses_available = work_lot.doses_produced
        else:
            work_lot.quality_status = "FAILED"
            work_lot.doses_available = 0
            work_lot.doses_written_off = work_lot.doses_written_off + work_lot.doses_produced
        state = self._commit(work)
        return self._lot_payload(self._find_lot(state, lot_id))

    @tool
    def list_collections(self, stallion_id: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List station collection events with status, linked orders, measurements and their lot.

        Read-only.

        Args:
            stallion_id: Optional stallion reference filter, such as STL-2026-0021.
            status: Optional status filter: PLANNED, COLLECTED or CANCELLED.

        Returns:
            An object with a collections list ordered by collection_date descending then collection_id;
            each item includes collection_id, stallion_id, collection_date, semen_type,
            linked_order_ids, status, the four measurement fields, extender and semen_lot_id (null
            before record_collection).
        """
        if status is not None and status not in ("PLANNED", "COLLECTED", "CANCELLED"):
            return _error("INVALID_ARGUMENT", "status must be PLANNED, COLLECTED or CANCELLED", "status")
        rows = [row for row in self.config.collections.values()]
        if stallion_id is not None:
            if not isinstance(stallion_id, str) or not stallion_id.strip():
                return _error("INVALID_ARGUMENT", "stallion_id must be a non-empty string", "stallion_id")
            rows = [row for row in rows if row.stallion_id == stallion_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: row.collection_id)
        rows.sort(key=lambda row: row.collection_date, reverse=True)
        collections = []
        for row in rows:
            lot = self._lot_for_collection(self.config, row.collection_id)
            item = self._collection_payload(row)
            item["semen_lot_id"] = lot.lot_id if lot is not None else None
            collections.append(item)
        return {"collections": collections}

    @tool
    def list_semen_lots(
        self,
        stallion_id: Optional[str] = None,
        semen_type: Optional[str] = None,
        available_only: bool = False,
    ) -> dict:
        """List station semen lots with dose balances and frozen quality status for shipment planning.

        Read-only.

        Args:
            stallion_id: Optional stallion reference filter, such as STL-2026-0021.
            semen_type: Optional semen type filter: FRESH_COOLED or FROZEN.
            available_only: When true, return only lots with doses_available greater than zero and a
                shippable quality status (AVAILABLE or QUALIFIED). Defaults to false.

        Returns:
            An object with a lots list ordered by collection_date descending then lot_id; each item has
            lot_id, stallion_id, collection_id, collection_date, semen_type, doses_produced,
            doses_available, doses_released, doses_written_off, quality_status, freeze_date and the two
            post-thaw fields.
        """
        if stallion_id is not None and (not isinstance(stallion_id, str) or not stallion_id.strip()):
            return _error("INVALID_ARGUMENT", "stallion_id must be a non-empty string", "stallion_id")
        if semen_type is not None and semen_type not in SEMEN_TYPES:
            return _error("INVALID_ARGUMENT", "semen_type must be FRESH_COOLED or FROZEN", "semen_type")
        if not isinstance(available_only, bool):
            return _error("INVALID_ARGUMENT", "available_only must be a boolean", "available_only")
        rows = [row for row in self.config.semen_lots.values()]
        if stallion_id is not None:
            rows = [row for row in rows if row.stallion_id == stallion_id]
        if semen_type is not None:
            rows = [row for row in rows if row.semen_type == semen_type]
        if available_only:
            rows = [
                row
                for row in rows
                if row.doses_available > 0 and row.quality_status in ("AVAILABLE", "QUALIFIED")
            ]

        def collected_on(lot: SemenLot) -> str:
            collection = self._find_collection(self.config, lot.collection_id)
            return collection.collection_date if collection is not None else ""

        rows.sort(key=lambda lot: lot.lot_id)
        rows.sort(key=lambda lot: collected_on(lot), reverse=True)
        lots = []
        for row in rows:
            item = self._lot_payload(row)
            item["collection_date"] = collected_on(row)
            lots.append({key: item[key] for key in (
                "lot_id",
                "stallion_id",
                "collection_id",
                "collection_date",
                "semen_type",
                "doses_produced",
                "doses_available",
                "doses_released",
                "doses_written_off",
                "quality_status",
                "freeze_date",
                "post_thaw_progressive_motility_pct",
                "post_thaw_motile_sperm_million_per_dose",
            )})
        return {"lots": lots}

    # -- shipment planning and export ---------------------------------------
    @tool
    def preview_semen_shipment(
        self,
        semen_order_id: str,
        semen_order_version: int,
        lot_id: str,
        doses_shipped: int,
        shipping_method: str,
        container_id: str,
        temperature_c: float,
        shipped_at: str,
        receiving_vet_id: str,
    ) -> dict:
        """Check a proposed first-version shipment against every export precondition without writing.

        Verifies order currentness, local ACCEPTED decision, non-terminal order status, lot stallion and
        semen type, lot quality, dose balance and order dose cap, shipping-method compatibility,
        receiving vet, mare and stallion match, the cooled or frozen collection-date rule, container,
        cold-chain temperature band, shipped_at not in the future, its New York date not before the
        collection date and inside the 2026 season. Shipment ID uniqueness is not checked.

        Args:
            semen_order_id: Received semen order business ID to evaluate.
            semen_order_version: Exact received order version to cite.
            lot_id: Semen lot intended for shipment.
            doses_shipped: Proposed integer doses, at least 1.
            shipping_method: COOLED_OVERNIGHT or FROZEN_OVERNIGHT.
            container_id: EQ-CONT-17, EQ-CONT-18 or EQ-CONT-19 for cooled semen; a non-empty
                dry-shipper identifier for frozen semen.
            temperature_c: Proposed packaging temperature in Celsius, one decimal.
            shipped_at: Proposed UTC ISO 8601 shipment timestamp.
            receiving_vet_id: Receiving veterinarian reference, such as VET-012.

        Returns:
            An object with valid (boolean) and reasons, an ordered list of reason codes such as
            ORDER_NOT_ACCEPTED, LOT_NOT_SHIPPABLE, INSUFFICIENT_DOSES, TEMPERATURE_OUT_OF_RANGE or
            SHIPPED_AT_IN_FUTURE; empty when every check passes.
        """
        if not isinstance(semen_order_id, str) or not semen_order_id.strip():
            return _error("INVALID_ARGUMENT", "semen_order_id must be a non-empty string", "semen_order_id")
        if not _is_int(semen_order_version) or semen_order_version < 1:
            return _error("INVALID_ARGUMENT", "semen_order_version must be an integer of at least 1", "semen_order_version")
        if not isinstance(lot_id, str) or not lot_id.strip():
            return _error("INVALID_ARGUMENT", "lot_id must be a non-empty string", "lot_id")
        if not _is_int(doses_shipped) or doses_shipped < 1:
            return _error("INVALID_ARGUMENT", "doses_shipped must be a positive integer", "doses_shipped")
        if shipping_method not in SHIPPING_METHODS:
            return _error(
                "INVALID_ARGUMENT", "shipping_method must be COOLED_OVERNIGHT or FROZEN_OVERNIGHT", "shipping_method"
            )
        if not isinstance(container_id, str):
            return _error("INVALID_ARGUMENT", "container_id must be a string", "container_id")
        if not _is_number(temperature_c):
            return _error("INVALID_ARGUMENT", "temperature_c must be a finite number", "temperature_c")
        if not isinstance(receiving_vet_id, str) or not receiving_vet_id.strip():
            return _error("INVALID_ARGUMENT", "receiving_vet_id must be a non-empty string", "receiving_vet_id")
        try:
            shipped_moment = _parse_timestamp(shipped_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "shipped_at must be an ISO 8601 UTC timestamp", "shipped_at")
        temperature = _q1(_dec(temperature_c))
        reasons = self._shipment_reasons(
            self.config,
            semen_order_id=semen_order_id,
            semen_order_version=semen_order_version,
            lot_id=lot_id,
            doses_shipped=doses_shipped,
            shipping_method=shipping_method,
            container_id=container_id,
            temperature=temperature,
            shipped_at=shipped_moment,
            receiving_vet_id=receiving_vet_id,
        )
        return {"valid": not reasons, "reasons": [reason[0] for reason in reasons]}

    @tool
    def export_semen_shipment(
        self,
        semen_shipment_id: str,
        predecessor_version: Optional[int],
        semen_order_id: str,
        semen_order_version: int,
        lot_id: str,
        stallion_id: str,
        mare_id: str,
        collection_date: str,
        doses_shipped: int,
        shipped_at: str,
        shipping_method: str,
        container_id: str,
        temperature_c: float,
        receiving_vet_id: str,
        status: str,
        carrier_service: Optional[str] = None,
        waybill_number: Optional[str] = None,
    ) -> dict:
        """Produce the versioned semen shipment wire for the receiving veterinarian and update dose inventory.

        A null predecessor_version creates version 1 for a new semen_shipment_id and requires
        status SHIPPED plus carrier_service and waybill_number. Otherwise predecessor_version must
        equal the current highest version: with status SHIPPED it creates a correction version that may
        change only doses_shipped, container_id, temperature_c and shipping_method, and with DELIVERED,
        EXCEPTION or CANCELLED it creates the terminal version carrying identical wire values and no
        carrier fields. Doses are consumed, adjusted by the correction difference, returned on
        cancellation or written off on an exception.

        Args:
            semen_shipment_id: Station-assigned shipment business ID, such as SHP-2026-0088.
            predecessor_version: Null for version 1; otherwise the current highest version replaced.
            semen_order_id: Received semen order business ID cited by the shipment.
            semen_order_version: Exact received order version cited; must be current for a new shipment.
            lot_id: Semen lot supplying the doses; must match the current lot on a correction.
            stallion_id: Stallion reference, such as STL-2026-0021.
            mare_id: Mare reference, such as MARE-2026-0147.
            collection_date: America/New_York collection date of the shipped lot, YYYY-MM-DD.
            doses_shipped: Integer doses on the shipment, at least 1.
            shipped_at: UTC ISO 8601 shipment timestamp; must not be after current_time.
            shipping_method: COOLED_OVERNIGHT or FROZEN_OVERNIGHT.
            container_id: EQ-CONT-17, EQ-CONT-18 or EQ-CONT-19 for cooled semen; a non-empty
                dry-shipper identifier for frozen semen.
            temperature_c: Packaging temperature in Celsius, one decimal; 4.0 through 6.0 for cooled,
                at or below -150.0 for frozen.
            receiving_vet_id: Receiving veterinarian reference, such as VET-012.
            status: SHIPPED, DELIVERED, EXCEPTION or CANCELLED; a new shipment must be SHIPPED.
            carrier_service: FEDEX_PRIORITY_OVERNIGHT or AIRLINE_COUNTER_TO_COUNTER; required when
                status is SHIPPED and omitted on terminal transitions.
            waybill_number: Carrier waybill or tracking number; required when status is SHIPPED and
                omitted on terminal transitions.

        Returns:
            Only the flat semen_shipment wire object with all sixteen wire keys. Refusals carry a code
            such as ORDER_NOT_ACCEPTED, INSUFFICIENT_DOSES, TEMPERATURE_OUT_OF_RANGE,
            DUPLICATE_SHIPMENT_ID, UNKNOWN_SHIPMENT or TERMINAL_SHIPMENT and leave state unchanged.
        """
        if not isinstance(semen_shipment_id, str) or not semen_shipment_id.strip():
            return _error("INVALID_ARGUMENT", "semen_shipment_id must be a non-empty string", "semen_shipment_id")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error(
                "INVALID_ARGUMENT", "predecessor_version must be null or an integer of at least 1", "predecessor_version"
            )
        for field_name, value in (
            ("semen_order_id", semen_order_id),
            ("lot_id", lot_id),
            ("stallion_id", stallion_id),
            ("mare_id", mare_id),
            ("receiving_vet_id", receiving_vet_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_ARGUMENT", f"{field_name} must be a non-empty string", field_name)
        if not _is_int(semen_order_version) or semen_order_version < 1:
            return _error("INVALID_ARGUMENT", "semen_order_version must be an integer of at least 1", "semen_order_version")
        if not _is_int(doses_shipped) or doses_shipped < 1:
            return _error("INVALID_ARGUMENT", "doses_shipped must be a positive integer", "doses_shipped")
        if shipping_method not in SHIPPING_METHODS:
            return _error(
                "INVALID_ARGUMENT", "shipping_method must be COOLED_OVERNIGHT or FROZEN_OVERNIGHT", "shipping_method"
            )
        if not isinstance(container_id, str) or not container_id.strip():
            return _error("INVALID_ARGUMENT", "container_id must be a non-empty string", "container_id")
        if not _is_number(temperature_c):
            return _error("INVALID_ARGUMENT", "temperature_c must be a finite number", "temperature_c")
        if status not in SHIPMENT_STATUSES:
            return _error(
                "INVALID_ARGUMENT", "status must be SHIPPED, DELIVERED, EXCEPTION or CANCELLED", "status"
            )
        if carrier_service is not None and carrier_service not in CARRIER_SERVICES:
            return _error(
                "INVALID_ARGUMENT",
                "carrier_service must be FEDEX_PRIORITY_OVERNIGHT or AIRLINE_COUNTER_TO_COUNTER",
                "carrier_service",
            )
        if waybill_number is not None and not isinstance(waybill_number, str):
            return _error("INVALID_ARGUMENT", "waybill_number must be a string", "waybill_number")
        try:
            _parse_date(collection_date)
        except ValueError:
            return _error("INVALID_DATE", "collection_date must be a YYYY-MM-DD calendar date", "collection_date")
        try:
            shipped_moment = _parse_timestamp(shipped_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "shipped_at must be an ISO 8601 UTC timestamp", "shipped_at")
        shipped_text = _fmt_ts(shipped_moment)
        temperature = _q1(_dec(temperature_c))

        work = self.config.model_copy(deep=True)
        versions = self._shipment_versions(work, semen_shipment_id)

        if predecessor_version is None:
            if versions:
                return _error(
                    "DUPLICATE_SHIPMENT_ID",
                    f"Semen shipment {semen_shipment_id} already exists at version {versions[-1].version}; "
                    "supply predecessor_version to add a version",
                    "semen_shipment_id",
                )
            if status != "SHIPPED":
                return _error("INVALID_STATUS", "A new semen shipment must have status SHIPPED", "status")
            if not isinstance(carrier_service, str) or not carrier_service.strip():
                return _error(
                    "CARRIER_REQUIRED",
                    "carrier_service is required for a SHIPPED shipment (FEDEX_PRIORITY_OVERNIGHT or AIRLINE_COUNTER_TO_COUNTER)",
                    "carrier_service",
                )
            if not isinstance(waybill_number, str) or not waybill_number.strip():
                return _error("CARRIER_REQUIRED", "waybill_number is required for a SHIPPED shipment", "waybill_number")
            reasons = self._shipment_reasons(
                work,
                semen_order_id=semen_order_id,
                semen_order_version=semen_order_version,
                lot_id=lot_id,
                doses_shipped=doses_shipped,
                shipping_method=shipping_method,
                container_id=container_id,
                temperature=temperature,
                shipped_at=shipped_moment,
                receiving_vet_id=receiving_vet_id,
                stallion_id=stallion_id,
                mare_id=mare_id,
                collection_date=collection_date,
            )
            if reasons:
                return _error(*reasons[0])
            lot = self._find_lot(work, lot_id)
            lot.doses_available -= doses_shipped
            lot.doses_released += doses_shipped
            key = _shipment_key(semen_shipment_id, 1)
            work.semen_shipments[key] = SemenShipment(
                semen_shipment_id=semen_shipment_id,
                version=1,
                predecessor_version=None,
                semen_order_id=semen_order_id,
                semen_order_version=semen_order_version,
                stallion_id=stallion_id,
                mare_id=mare_id,
                collection_date=collection_date,
                doses_shipped=doses_shipped,
                dose_unit="dose",
                shipped_at=shipped_text,
                shipping_method=shipping_method,
                container_id=container_id,
                temperature_c=float(temperature),
                receiving_vet_id=receiving_vet_id,
                status="SHIPPED",
                semen_lot_id=lot_id,
            )
            self._add_release(work, semen_shipment_id, 1, carrier_service, waybill_number.strip(), shipped_text)
            state = self._commit(work)
            return self._shipment_wire(state.semen_shipments[key])

        if not versions:
            return _error("UNKNOWN_SHIPMENT", f"Semen shipment {semen_shipment_id} was not found", "semen_shipment_id")
        current = versions[-1]
        if predecessor_version != current.version:
            return _error(
                "OUT_OF_SEQUENCE",
                f"predecessor_version must equal the current highest version {current.version} of semen shipment "
                f"{semen_shipment_id}",
                "predecessor_version",
            )
        if current.status != "SHIPPED":
            return _error(
                "TERMINAL_SHIPMENT",
                f"Semen shipment {semen_shipment_id} version {current.version} is {current.status} and accepts no further version",
                "semen_shipment_id",
            )
        new_version = current.version + 1
        new_key = _shipment_key(semen_shipment_id, new_version)

        if status == "SHIPPED":
            if not isinstance(carrier_service, str) or not carrier_service.strip():
                return _error(
                    "CARRIER_REQUIRED",
                    "carrier_service is required for a SHIPPED shipment",
                    "carrier_service",
                )
            if not isinstance(waybill_number, str) or not waybill_number.strip():
                return _error("CARRIER_REQUIRED", "waybill_number is required for a SHIPPED shipment", "waybill_number")
            if semen_order_id != current.semen_order_id:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"semen_order_id {semen_order_id} cannot be corrected; the shipment cites {current.semen_order_id}. "
                    "Cancel this shipment and export a new semen_shipment_id",
                    "semen_order_id",
                )
            if semen_order_version != current.semen_order_version:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"semen_order_version {semen_order_version} cannot be corrected; the shipment cites "
                    f"{current.semen_order_version}",
                    "semen_order_version",
                )
            if stallion_id != current.stallion_id:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"stallion_id {stallion_id} cannot be corrected; the shipment carries {current.stallion_id}. "
                    "Cancel this shipment and export a new semen_shipment_id",
                    "stallion_id",
                )
            if mare_id != current.mare_id:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"mare_id {mare_id} cannot be corrected; the shipment carries {current.mare_id}. "
                    "Cancel this shipment and export a new semen_shipment_id",
                    "mare_id",
                )
            if collection_date != current.collection_date:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"collection_date {collection_date} cannot be corrected; the shipment carries "
                    f"{current.collection_date}",
                    "collection_date",
                )
            if shipped_text != current.shipped_at:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"shipped_at is the original dispatch time {current.shipped_at} and cannot be corrected",
                    "shipped_at",
                )
            if receiving_vet_id != current.receiving_vet_id:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"receiving_vet_id {receiving_vet_id} cannot be corrected; the shipment carries "
                    f"{current.receiving_vet_id}",
                    "receiving_vet_id",
                )
            if lot_id != current.semen_lot_id:
                return _error(
                    "SUBJECT_IMMUTABLE",
                    f"lot_id {lot_id} cannot be corrected; the shipment carries lot {current.semen_lot_id}. "
                    "Cancel this shipment and export a new semen_shipment_id",
                    "lot_id",
                )
            lot = self._find_lot(work, lot_id)
            if lot is None:
                return _error("UNKNOWN_LOT", f"Semen lot {lot_id} was not found", "lot_id")
            expected_method = "COOLED_OVERNIGHT" if lot.semen_type == "FRESH_COOLED" else "FROZEN_OVERNIGHT"
            if shipping_method != expected_method:
                return _error(
                    "SHIPPING_METHOD_MISMATCH",
                    f"Semen type {lot.semen_type} requires shipping_method {expected_method}",
                    "shipping_method",
                )
            if lot.semen_type == "FRESH_COOLED":
                if container_id not in COOLED_CONTAINERS:
                    return _error(
                        "INVALID_CONTAINER",
                        "Cooled shipments require container_id EQ-CONT-17, EQ-CONT-18 or EQ-CONT-19",
                        "container_id",
                    )
                if temperature < COOLED_TEMP_MIN or temperature > COOLED_TEMP_MAX:
                    return _error(
                        "TEMPERATURE_OUT_OF_RANGE",
                        "Cooled shipment temperature_c must be between 4.0 and 6.0",
                        "temperature_c",
                    )
            else:
                if temperature > FROZEN_TEMP_MAX:
                    return _error(
                        "TEMPERATURE_OUT_OF_RANGE",
                        "Frozen shipment temperature_c must be at or below -150.0",
                        "temperature_c",
                    )
            order_row = next(
                (
                    row
                    for row in self._orders_for(work, current.semen_order_id)
                    if row.version == current.semen_order_version
                ),
                None,
            )
            if order_row is not None and doses_shipped > order_row.doses_requested:
                return _error(
                    "DOSES_EXCEED_ORDER",
                    f"doses_shipped {doses_shipped} exceeds the order's doses_requested {order_row.doses_requested}",
                    "doses_shipped",
                )
            delta = doses_shipped - current.doses_shipped
            if delta > 0 and delta > lot.doses_available:
                return _error(
                    "INSUFFICIENT_DOSES",
                    f"Semen lot {lot_id} has {lot.doses_available} doses_available; {delta} more are required",
                    "doses_shipped",
                )
            lot.doses_available -= delta
            lot.doses_released += delta
            work.semen_shipments[new_key] = SemenShipment(
                semen_shipment_id=semen_shipment_id,
                version=new_version,
                predecessor_version=current.version,
                semen_order_id=current.semen_order_id,
                semen_order_version=current.semen_order_version,
                stallion_id=current.stallion_id,
                mare_id=current.mare_id,
                collection_date=current.collection_date,
                doses_shipped=doses_shipped,
                dose_unit="dose",
                shipped_at=current.shipped_at,
                shipping_method=shipping_method,
                container_id=container_id,
                temperature_c=float(temperature),
                receiving_vet_id=current.receiving_vet_id,
                status="SHIPPED",
                semen_lot_id=current.semen_lot_id,
            )
            self._add_release(work, semen_shipment_id, new_version, carrier_service, waybill_number.strip(), current.shipped_at)
            state = self._commit(work)
            return self._shipment_wire(state.semen_shipments[new_key])

        # terminal transition: DELIVERED, EXCEPTION or CANCELLED
        if carrier_service is not None or waybill_number is not None:
            return _error(
                "CARRIER_FIELDS_NOT_ALLOWED",
                "carrier_service and waybill_number are not accepted on a terminal transition",
                "carrier_service",
            )
        unchanged_checks = (
            ("semen_order_id", semen_order_id, current.semen_order_id),
            ("semen_order_version", semen_order_version, current.semen_order_version),
            ("stallion_id", stallion_id, current.stallion_id),
            ("mare_id", mare_id, current.mare_id),
            ("collection_date", collection_date, current.collection_date),
            ("doses_shipped", doses_shipped, current.doses_shipped),
            ("shipping_method", shipping_method, current.shipping_method),
            ("container_id", container_id, current.container_id),
            ("shipped_at", shipped_text, current.shipped_at),
            ("receiving_vet_id", receiving_vet_id, current.receiving_vet_id),
            ("lot_id", lot_id, current.semen_lot_id),
        )
        for field_name, supplied, stored in unchanged_checks:
            if supplied != stored:
                return _error(
                    "TERMINAL_TRANSITION_MISMATCH",
                    f"A {status} version must repeat the current {field_name} {stored}; only status may change",
                    field_name,
                )
        if temperature != _q1(_dec(current.temperature_c)):
            return _error(
                "TERMINAL_TRANSITION_MISMATCH",
                f"A {status} version must repeat the current temperature_c {current.temperature_c}; only status may change",
                "temperature_c",
            )
        lot = self._find_lot(work, current.semen_lot_id)
        if status == "CANCELLED":
            if lot is not None:
                lot.doses_available += current.doses_shipped
                lot.doses_released = max(lot.doses_released - current.doses_shipped, 0)
        elif status == "EXCEPTION":
            if lot is not None:
                lot.doses_released = max(lot.doses_released - current.doses_shipped, 0)
                lot.doses_written_off += current.doses_shipped
        work.semen_shipments[new_key] = SemenShipment(
            semen_shipment_id=semen_shipment_id,
            version=new_version,
            predecessor_version=current.version,
            semen_order_id=current.semen_order_id,
            semen_order_version=current.semen_order_version,
            stallion_id=current.stallion_id,
            mare_id=current.mare_id,
            collection_date=current.collection_date,
            doses_shipped=current.doses_shipped,
            dose_unit="dose",
            shipped_at=current.shipped_at,
            shipping_method=current.shipping_method,
            container_id=current.container_id,
            temperature_c=current.temperature_c,
            receiving_vet_id=current.receiving_vet_id,
            status=status,
            semen_lot_id=current.semen_lot_id,
        )
        prior_release = self._release_for(work, semen_shipment_id, current.version)
        if prior_release is not None:
            self._add_release(
                work,
                semen_shipment_id,
                new_version,
                prior_release.carrier_service,
                prior_release.waybill_number,
                prior_release.prepared_at,
            )
        state = self._commit(work)
        return self._shipment_wire(state.semen_shipments[new_key])

    @tool
    def list_semen_shipments(self, status: Optional[str] = None, semen_order_id: Optional[str] = None) -> dict:
        """List the current version of each semen shipment for readback and correction discovery.

        Read-only. Every shipment contributes exactly one item, its highest version.

        Args:
            status: Optional current status filter: SHIPPED, DELIVERED, EXCEPTION or CANCELLED.
            semen_order_id: Optional received order business ID filter.

        Returns:
            An object with a shipments list ordered by shipped_at descending then semen_shipment_id;
            each item is the exact flat semen_shipment wire object with all sixteen wire keys.
        """
        if status is not None and status not in SHIPMENT_STATUSES:
            return _error("INVALID_ARGUMENT", "status must be SHIPPED, DELIVERED, EXCEPTION or CANCELLED", "status")
        if semen_order_id is not None and (not isinstance(semen_order_id, str) or not semen_order_id.strip()):
            return _error("INVALID_ARGUMENT", "semen_order_id must be a non-empty string", "semen_order_id")
        current_rows: List[SemenShipment] = []
        for shipment_id in sorted({row.semen_shipment_id for row in self.config.semen_shipments.values()}):
            versions = self._shipment_versions(self.config, shipment_id)
            if versions:
                current_rows.append(versions[-1])
        if status is not None:
            current_rows = [row for row in current_rows if row.status == status]
        if semen_order_id is not None:
            current_rows = [row for row in current_rows if row.semen_order_id == semen_order_id]
        current_rows.sort(key=lambda row: row.semen_shipment_id)
        current_rows.sort(key=lambda row: _sort_ts(row.shipped_at), reverse=True)
        return {"shipments": [self._shipment_wire(row) for row in current_rows]}

    @tool
    def get_semen_shipment(self, semen_shipment_id: str, version: Optional[int] = None) -> dict:
        """Read one shipment version with every wire value, currentness and its local courier release.

        Read-only.

        Args:
            semen_shipment_id: Shipment business ID, such as SHP-2026-0088.
            version: Optional exact shipment version; omit for the highest version.

        Returns:
            An object with semen_shipment (all sixteen wire keys), is_current and courier_release
            (courier_release_id, carrier_service, waybill_number, prepared_at, released_by, or null).
            Refuses with UNKNOWN_SHIPMENT or UNKNOWN_VERSION.
        """
        if not isinstance(semen_shipment_id, str) or not semen_shipment_id.strip():
            return _error("INVALID_ARGUMENT", "semen_shipment_id must be a non-empty string", "semen_shipment_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("INVALID_ARGUMENT", "version must be an integer of at least 1", "version")
        versions = self._shipment_versions(self.config, semen_shipment_id)
        if not versions:
            return _error("UNKNOWN_SHIPMENT", f"Semen shipment {semen_shipment_id} was not found", "semen_shipment_id")
        highest = versions[-1]
        if version is None:
            row = highest
        else:
            row = next((item for item in versions if item.version == version), None)
            if row is None:
                return _error(
                    "UNKNOWN_VERSION",
                    f"Semen shipment {semen_shipment_id} version {version} was not found; versions on file are "
                    f"{[item.version for item in versions]}",
                    "version",
                )
        release = self._release_for(self.config, semen_shipment_id, row.version)
        return {
            "semen_shipment": self._shipment_wire(row),
            "is_current": row.version == highest.version,
            "courier_release": (
                {
                    "courier_release_id": release.courier_release_id,
                    "carrier_service": release.carrier_service,
                    "waybill_number": release.waybill_number,
                    "prepared_at": release.prepared_at,
                    "released_by": release.released_by,
                }
                if release is not None
                else None
            ),
        }


TOOL_CLASS = MeadowviewStallionStation
