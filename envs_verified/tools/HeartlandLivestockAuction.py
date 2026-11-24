"""HeartlandLivestockAuction — the auction manager's sale console for the 2026 Cedar County
Fair market-livestock sale in Hartington, Nebraska.

The console imports versioned sale eligibility from CedarCountyFairBoard, catalogs only
eligible lots, records and versions sale results, exports sale results back to the fair
board, exports transport requests to PrairieHaul, and retains PrairieHaul's versioned
delivery confirmations. At opening only the shared static reference data exists.
"""

from datetime import datetime
from decimal import Decimal
from math import isfinite
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

FAIR_ID = "FAIR-2026-CEDAR"
DIVISION_CODES = ("MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT")
CLEARANCE_STATUSES = ("CLEARED", "HOLD", "REJECTED", "WITHDRAWN")
SALE_LOT_STATUSES = ("ELIGIBLE", "BLOCKED", "WITHDRAWN")
CATALOG_STATES = ("CATALOGED", "BLOCKED", "WITHDRAWN", "STALE", "SOLD", "CLOSED")
SALE_OUTCOMES = ("SOLD", "NO_SALE", "VOID")
SETTLEMENT_STATUSES = ("PENDING", "SETTLED", "VOID")
TRANSPORT_STATUSES = ("REQUESTED", "CANCELLED")
DELIVERY_STATUSES = ("DELIVERED", "EXCEPTION", "VOID")
OPENING_INSTANT = "2026-07-20T13:00:00+00:00"

_WIRE_INSTANT_FIELDS = frozenset(
    {
        "generated_at",
        "sold_at",
        "requested_at",
        "pickup_at",
        "delivered_at",
        "pickup_window_start",
        "pickup_window_end",
    }
)


# --------------------------------------------------------------------------------------
# small validation helpers
# --------------------------------------------------------------------------------------
def _is_text(value) -> bool:
    return isinstance(value, str) and value != ""


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isfinite(float(value))


def _parse_instant(value, field_name: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise ValueError(f"{field_name} must be an ISO 8601 timezone-aware instant")
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field_name} must be an ISO 8601 timezone-aware instant, received {value!r}")
    if parsed.tzinfo is None:
        raise ValueError(f"{field_name} must carry a timezone offset, received {value!r}")
    return parsed


def _decimals_ok(value, places: int) -> bool:
    try:
        dec = Decimal(str(value))
    except Exception:
        return False
    if not dec.is_finite():
        return False
    exponent = dec.as_tuple().exponent
    if not isinstance(exponent, int):
        return False
    return exponent >= -places


def _wire_equal(left: dict, right: dict) -> bool:
    if set(left.keys()) != set(right.keys()):
        return False
    for key, value in left.items():
        other = right[key]
        if key in _WIRE_INSTANT_FIELDS and isinstance(value, str) and isinstance(other, str):
            try:
                if _parse_instant(value, key) != _parse_instant(other, key):
                    return False
                continue
            except ValueError:
                pass
        if value != other:
            return False
    return True


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _now_dt(state) -> Optional[datetime]:
    try:
        return _parse_instant(state.current_time, "current_time")
    except ValueError:
        return None


def _location_codes(state) -> set:
    return {code for code, record in state.reference_records.items() if record.kind == "LOCATION"}


def _current_eligibility(state, sale_lot_id: str):
    rows = state.sale_eligibility_versions.get(sale_lot_id) or []
    if not rows:
        return None
    return max(rows, key=lambda row: row.version)


def _current_sale_result(state, sale_result_id: str):
    rows = state.sale_result_versions.get(sale_result_id) or []
    if not rows:
        return None
    return max(rows, key=lambda row: row.version)


def _current_transport(state, transport_request_id: str):
    rows = state.transport_request_versions.get(transport_request_id) or []
    if not rows:
        return None
    return max(rows, key=lambda row: row.version)


def _current_delivery(state, delivery_confirmation_id: str):
    rows = state.delivery_confirmations.get(delivery_confirmation_id) or []
    if not rows:
        return None
    return max(rows, key=lambda row: row.version)


def _sale_result_for_lot(state, sale_lot_id: str):
    """Most recently created sale result for the lot, at its own current version."""
    latest = None
    for rows in state.sale_result_versions.values():
        if not rows:
            continue
        row = max(rows, key=lambda candidate: candidate.version)
        if row.sale_lot_id != sale_lot_id:
            continue
        latest = row
    return latest


def _live_sale_result_for_lot(state, sale_lot_id: str):
    """Current SOLD or NO_SALE sale result for the lot; a current VOID is terminal evidence only."""
    latest = _sale_result_for_lot(state, sale_lot_id)
    if latest is not None and latest.sale_outcome in ("SOLD", "NO_SALE"):
        return latest
    return None


def _project_catalog_from_current(state, sale_lot_id: str, current) -> None:
    """Project a new current eligibility version onto an open local catalog entry."""
    lot = state.catalog_lots.get(sale_lot_id)
    if lot is None:
        return
    if lot.catalog_state not in ("CATALOGED", "BLOCKED", "STALE"):
        return
    if current.sale_lot_status == "WITHDRAWN":
        lot.catalog_state = "WITHDRAWN"
    elif current.sale_lot_status == "BLOCKED" or current.clearance_status != "CLEARED":
        lot.catalog_state = "BLOCKED"
    elif current.version != lot.cataloged_eligibility_version:
        lot.catalog_state = "STALE"


def _require_shippable_sale(state, sale_result):
    if sale_result.sale_outcome != "SOLD":
        return _error(
            "INVALID_STATE",
            f"sale result {sale_result.sale_result_id} version {sale_result.version} is "
            f"{sale_result.sale_outcome}; only a current SOLD result can be transported",
            "sale_result_id",
        )
    lot = state.catalog_lots.get(sale_result.sale_lot_id)
    if lot is None:
        return _error(
            "INVALID_STATE",
            f"sale lot {sale_result.sale_lot_id} has no local catalog entry",
            "sale_result_id",
        )
    current = _current_eligibility(state, sale_result.sale_lot_id)
    if current is None:
        return _error(
            "NOT_FOUND",
            f"no sale eligibility is stored for sale lot {sale_result.sale_lot_id}",
            "sale_result_id",
        )
    if current.sale_lot_status != "ELIGIBLE" or current.clearance_status != "CLEARED":
        return _error(
            "INVALID_STATE",
            f"sale lot {sale_result.sale_lot_id} current version {current.version} is "
            f"{current.sale_lot_status} with clearance_status {current.clearance_status}; only an "
            "ELIGIBLE lot with CLEARED clearance can be transported",
            "sale_lot_id",
        )
    if sale_result.sale_eligibility_version != current.version:
        return _error(
            "INVALID_STATE",
            f"sale result {sale_result.sale_result_id} version {sale_result.version} cites sale "
            f"eligibility version {sale_result.sale_eligibility_version} but version {current.version} "
            "is current; revise the sale result before exporting a transport request",
            "sale_result_id",
        )
    if not _is_text(sale_result.buyer_id):
        return _error(
            "INVALID_STATE",
            f"sale result {sale_result.sale_result_id} version {sale_result.version} has no buyer_id",
            "sale_result_id",
        )
    return None


def _transport_operational(state, head_count, pickup_location, delivery_location, window_start, window_end):
    if not _is_int(head_count) or head_count < 1:
        return None, _error("VALIDATION_ERROR", "head_count must be a positive integer", "head_count")
    locations = _location_codes(state)
    if not _is_text(pickup_location) or pickup_location not in locations:
        return None, _error(
            "VALIDATION_ERROR",
            f"pickup_location must be a LOCATION reference code such as LOADING-DOCK; received {pickup_location!r}",
            "pickup_location",
        )
    if not _is_text(delivery_location) or delivery_location not in locations:
        return None, _error(
            "VALIDATION_ERROR",
            f"delivery_location must be a LOCATION reference code such as HARTINGTON-FEEDLOT; received {delivery_location!r}",
            "delivery_location",
        )
    if not _is_text(window_start) or not _is_text(window_end):
        return None, _error(
            "VALIDATION_ERROR",
            "pickup_window_start and pickup_window_end are required ISO 8601 instants for a REQUESTED version",
            "pickup_window_start",
        )
    try:
        start_dt = _parse_instant(window_start, "pickup_window_start")
    except ValueError as exc:
        return None, _error("VALIDATION_ERROR", str(exc), "pickup_window_start")
    try:
        end_dt = _parse_instant(window_end, "pickup_window_end")
    except ValueError as exc:
        return None, _error("VALIDATION_ERROR", str(exc), "pickup_window_end")
    if start_dt >= end_dt:
        return None, _error(
            "VALIDATION_ERROR",
            f"pickup_window_start {window_start} must precede pickup_window_end {window_end}",
            "pickup_window_end",
        )
    return (
        {
            "head_count": head_count,
            "pickup_location": pickup_location,
            "delivery_location": delivery_location,
        },
        None,
    )


def _delivery_flags(state, row) -> List[str]:
    flags: List[str] = []
    rows = state.transport_request_versions.get(row.transport_request_id) or []
    cited = next((r for r in rows if r.version == row.transport_request_version), None)
    current = max(rows, key=lambda r: r.version) if rows else None
    if cited is not None:
        if row.head_count_delivered != cited.head_count:
            flags.append("HEAD_COUNT_MISMATCH")
    if row.delivery_status == "EXCEPTION":
        flags.append("DELIVERY_EXCEPTION")
    if row.delivery_status == "VOID":
        flags.append("DELIVERY_VOID")
    if cited is not None and current is not None and cited.version != current.version:
        flags.append("STALE_TRANSPORT_VERSION")
    if cited is not None and cited.transport_status == "CANCELLED":
        flags.append("CANCELLED_TRANSPORT_REQUEST")
    return flags


def _matches_current_transport(state, row) -> bool:
    current = _current_transport(state, row.transport_request_id)
    if current is None:
        return False
    return current.version == row.transport_request_version


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------
DivisionCode = Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"]
ClearanceStatus = Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"]
SaleLotStatus = Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"]
CatalogState = Literal["CATALOGED", "BLOCKED", "WITHDRAWN", "STALE", "SOLD", "CLOSED"]
SaleOutcome = Literal["SOLD", "NO_SALE", "VOID"]
SettlementStatus = Literal["PENDING", "SETTLED", "VOID"]
TransportStatus = Literal["REQUESTED", "CANCELLED"]
DeliveryStatus = Literal["DELIVERED", "EXCEPTION", "VOID"]
ReferenceKind = Literal["FAIR", "SITE", "LOCATION", "DIVISION", "CURRENCY", "TIMEZONE"]


def _default_reference_records() -> Dict[str, "ReferenceRecord"]:
    rows = [
        ("FAIR-2026-CEDAR", "FAIR", "Cedar County Fair 2026"),
        ("SITE-CEDAR-FAIRGROUNDS", "SITE", "Cedar County Fairgrounds, Hartington, Nebraska"),
        ("LOADING-DOCK", "LOCATION", "Fairgrounds Livestock Loading Dock"),
        ("HARTINGTON-FEEDLOT", "LOCATION", "Hartington Feedlot, Hartington, Nebraska"),
        ("MARKET_STEER", "DIVISION", "Market Steer"),
        ("MARKET_HOG", "DIVISION", "Market Hog"),
        ("MARKET_LAMB", "DIVISION", "Market Lamb"),
        ("MARKET_GOAT", "DIVISION", "Market Goat"),
        ("USD", "CURRENCY", "United States dollar"),
        ("America/Chicago", "TIMEZONE", "Central Time (America/Chicago)"),
    ]
    return {code: ReferenceRecord(code=code, kind=kind, label=label) for code, kind, label in rows}


class ReferenceRecord(BaseModel):
    code: str = Field(description="Exact reference code, such as FAIR-2026-CEDAR or LOADING-DOCK.")
    kind: ReferenceKind = Field(
        description="Reference category: FAIR, SITE, LOCATION, DIVISION, CURRENCY or TIMEZONE."
    )
    label: str = Field(description="Human-readable meaning of the code.")


class SaleEligibilityVersion(BaseModel):
    sale_lot_id: str = Field(description="Exact business key; versions sharing it form one history.")
    version: int = Field(ge=1, description="Version 1 or later; the highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    fair_id: str = Field(description="Fair identifier; always FAIR-2026-CEDAR.")
    roster_id: str = Field(description="Youth eligibility roster identifier cited by the fair board.")
    roster_version: int = Field(ge=1, description="Roster version cited by the fair board.")
    animal_id: str = Field(description="Exact animal identifier.")
    exhibitor_id: str = Field(description="Exact exhibitor identifier.")
    division_code: DivisionCode = Field(description="Market division the fair board authorized for the lot.")
    weigh_in_weight_lb: float = Field(ge=0, description="Weigh-in weight in pounds rounded to 0.1 lb.")
    weight_unit: Literal["lb"] = Field(description="Weight unit; exactly lb.")
    clearance_id: str = Field(description="Veterinary clearance identifier cited by the fair board.")
    clearance_version: int = Field(ge=1, description="Version of the cited veterinary clearance.")
    clearance_status: ClearanceStatus = Field(description="Clearance status cited by the fair board.")
    sale_lot_status: SaleLotStatus = Field(description="Fair board sale gate for the lot.")
    blocked_reason: Optional[str] = Field(
        default=None, description="Null when sale_lot_status is ELIGIBLE; producer text otherwise."
    )
    generated_at: str = Field(description="ISO 8601 timezone-aware instant the fair board generated the wire.")

    @model_validator(mode="after")
    def _check_shape(self):
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("version 1 must have supersedes_version null")
        elif self.supersedes_version != self.version - 1:
            raise ValueError(
                f"version {self.version} must have supersedes_version {self.version - 1}, "
                f"got {self.supersedes_version!r}"
            )
        if self.sale_lot_status == "ELIGIBLE":
            if self.blocked_reason is not None:
                raise ValueError("blocked_reason must be null when sale_lot_status is ELIGIBLE")
        elif not self.blocked_reason:
            raise ValueError(
                f"blocked_reason must be supplied when sale_lot_status is {self.sale_lot_status}"
            )
        return self


class CatalogLot(BaseModel):
    sale_lot_id: str = Field(description="Unique local catalog key.")
    fair_id: str = Field(description="Fair identifier copied from the relied-on eligibility version.")
    animal_id: str = Field(description="Animal identifier copied from the relied-on eligibility version.")
    exhibitor_id: str = Field(description="Exhibitor identifier copied from the relied-on eligibility version.")
    division_code: DivisionCode = Field(description="Division copied from the relied-on eligibility version.")
    weigh_in_weight_lb: float = Field(ge=0, description="Weigh-in pounds copied from the eligibility version.")
    weight_unit: Literal["lb"] = Field(default="lb", description="Weight unit; exactly lb.")
    cataloged_eligibility_version: int = Field(
        ge=1, description="Exact sale-eligibility version evaluated when the entry was last set."
    )
    cataloged_at: str = Field(description="ISO 8601 instant when the catalog entry was last set.")
    catalog_state: CatalogState = Field(description="Local catalog state of the lot.")


class SaleResultVersion(BaseModel):
    sale_result_id: str = Field(description="Exact sale result business identifier.")
    version: int = Field(ge=1, description="Version 1 or later; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    sale_id: str = Field(description="Auction sale transaction identifier, generated with the result.")
    sale_lot_id: str = Field(description="Lot identifier from the catalog and eligibility record.")
    sale_eligibility_version: int = Field(ge=1, description="Exact sale-eligibility version cited by this result.")
    fair_id: str = Field(description="Fair identifier copied from the eligibility record.")
    animal_id: str = Field(description="Animal identifier copied from the eligibility record.")
    exhibitor_id: str = Field(description="Exhibitor identifier copied from the eligibility record.")
    buyer_id: Optional[str] = Field(
        default=None, description="Winning buyer identifier; null only on NO_SALE; preserved on VOID."
    )
    sale_price_usd: float = Field(
        default=0.0, ge=0, description="USD amount with two decimal places; 0.00 on NO_SALE; preserved on VOID."
    )
    sale_outcome: SaleOutcome = Field(description="SOLD, NO_SALE or VOID.")
    sold_at: Optional[str] = Field(
        default=None, description="ISO 8601 sale instant; null on NO_SALE; preserved on VOID."
    )
    settlement_status: SettlementStatus = Field(
        description="PENDING while sold, VOID on a void outcome; this console never emits SETTLED."
    )

    @model_validator(mode="after")
    def _check_shape(self):
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("version 1 must have supersedes_version null")
        elif self.supersedes_version != self.version - 1:
            raise ValueError(
                f"version {self.version} must have supersedes_version {self.version - 1}, "
                f"got {self.supersedes_version!r}"
            )
        if self.sale_outcome == "SOLD":
            if not self.buyer_id:
                raise ValueError("SOLD requires a non-null buyer_id")
            if not self.sold_at:
                raise ValueError("SOLD requires a non-null sold_at")
            if self.settlement_status == "VOID":
                raise ValueError("a SOLD result cannot carry settlement_status VOID")
        elif self.sale_outcome == "NO_SALE":
            if self.buyer_id is not None:
                raise ValueError("NO_SALE requires buyer_id null")
            if self.sold_at is not None:
                raise ValueError("NO_SALE requires sold_at null")
            if self.sale_price_usd != 0:
                raise ValueError("NO_SALE requires sale_price_usd 0.00")
            if self.settlement_status == "VOID":
                raise ValueError("a NO_SALE result cannot carry settlement_status VOID")
        else:
            if self.settlement_status != "VOID":
                raise ValueError("a VOID result requires settlement_status VOID")
        return self


class TransportRequestVersion(BaseModel):
    transport_request_id: str = Field(description="Exact transport request business identifier.")
    version: int = Field(ge=1, description="Version 1 or later; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    sale_id: str = Field(description="Sale transaction identifier copied from the cited sale result.")
    sale_result_id: str = Field(description="Sale result identifier cited by the request.")
    sale_result_version: int = Field(ge=1, description="Exact sale result version evaluated for this request.")
    sale_lot_id: str = Field(description="Lot identifier copied from the cited sale result.")
    sale_eligibility_version: int = Field(ge=1, description="Sale-eligibility version cited through the sale result.")
    animal_id: str = Field(description="Animal identifier copied from the cited sale result.")
    buyer_id: str = Field(description="Buyer identifier copied from the cited sale result.")
    head_count: int = Field(ge=1, description="Positive integer number of head to move.")
    pickup_location: str = Field(description="Known LOCATION reference code for pickup.")
    delivery_location: str = Field(description="Known LOCATION reference code for delivery.")
    pickup_window_start: str = Field(description="ISO 8601 instant; precedes pickup_window_end.")
    pickup_window_end: str = Field(description="ISO 8601 instant; bounds pickup planning, not delivery.")
    transport_status: TransportStatus = Field(description="REQUESTED or CANCELLED.")
    cancellation_reason: Optional[str] = Field(
        default=None, description="Null unless transport_status is CANCELLED."
    )
    special_handling: Optional[str] = Field(default=None, description="Hauler-facing handling text, or null.")
    requested_at: str = Field(description="ISO 8601 instant when this request version was issued.")

    @model_validator(mode="after")
    def _check_shape(self):
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("version 1 must have supersedes_version null")
        elif self.supersedes_version != self.version - 1:
            raise ValueError(
                f"version {self.version} must have supersedes_version {self.version - 1}, "
                f"got {self.supersedes_version!r}"
            )
        if self.transport_status == "CANCELLED":
            if not self.cancellation_reason:
                raise ValueError("CANCELLED requires a non-null cancellation_reason")
        elif self.cancellation_reason is not None:
            raise ValueError("cancellation_reason must be null when transport_status is REQUESTED")
        return self


class DeliveryConfirmationVersion(BaseModel):
    delivery_confirmation_id: str = Field(description="Exact delivery confirmation business identifier.")
    version: int = Field(ge=1, description="Version 1 or later; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediate predecessor version."
    )
    transport_request_id: str = Field(description="Transport request identifier cited by the confirmation.")
    transport_request_version: int = Field(ge=1, description="Exact transport request version evaluated.")
    sale_lot_id: str = Field(description="Lot identifier; matches the cited transport request version.")
    animal_id: str = Field(description="Animal identifier; matches the cited transport request version.")
    pickup_at: str = Field(description="ISO 8601 instant of physical pickup.")
    delivered_at: Optional[str] = Field(
        default=None, description="ISO 8601 instant of delivery; null on EXCEPTION or VOID."
    )
    delivery_status: DeliveryStatus = Field(description="DELIVERED, EXCEPTION or VOID.")
    exception_code: Optional[str] = Field(
        default=None, description="Null on DELIVERED; non-null on EXCEPTION; preserved as supplied on VOID."
    )
    driver_id: str = Field(description="Hauler driver identifier.")
    trailer_id: str = Field(description="Hauler trailer identifier.")
    head_count_delivered: int = Field(ge=0, description="Integer head count delivered.")

    @model_validator(mode="after")
    def _check_shape(self):
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("version 1 must have supersedes_version null")
        elif self.supersedes_version != self.version - 1:
            raise ValueError(
                f"version {self.version} must have supersedes_version {self.version - 1}, "
                f"got {self.supersedes_version!r}"
            )
        if self.delivery_status == "DELIVERED":
            if not self.delivered_at:
                raise ValueError("DELIVERED requires a non-null delivered_at")
            if self.exception_code is not None:
                raise ValueError("DELIVERED requires exception_code null")
        elif self.delivery_status == "EXCEPTION":
            if self.delivered_at is not None:
                raise ValueError("EXCEPTION requires delivered_at null")
            if not self.exception_code:
                raise ValueError("EXCEPTION requires a non-null exception_code")
        else:
            if self.delivered_at is not None:
                raise ValueError("VOID requires delivered_at null")
        return self


class HeartlandLivestockAuctionState(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Console clock as an ISO 8601 timezone-aware instant; the runtime advances it.",
    )
    reference_records: Dict[str, ReferenceRecord] = Field(
        default_factory=_default_reference_records,
        description="Static shared reference data keyed by exact reference code.",
    )
    sale_eligibility_versions: Dict[str, List[SaleEligibilityVersion]] = Field(
        default_factory=dict,
        description="Received sale-eligibility wires keyed by sale_lot_id, each holding its version history.",
    )
    catalog_lots: Dict[str, CatalogLot] = Field(
        default_factory=dict, description="Local catalog decisions keyed by sale_lot_id."
    )
    sale_result_versions: Dict[str, List[SaleResultVersion]] = Field(
        default_factory=dict,
        description="Sale result versions keyed by sale_result_id, each holding its version history.",
    )
    transport_request_versions: Dict[str, List[TransportRequestVersion]] = Field(
        default_factory=dict,
        description="Transport request versions keyed by transport_request_id.",
    )
    delivery_confirmations: Dict[str, List[DeliveryConfirmationVersion]] = Field(
        default_factory=dict,
        description="Received delivery confirmation versions keyed by delivery_confirmation_id.",
    )
    sale_result_seq: int = Field(
        default=0, ge=0, description="Last numeric suffix issued for sale_result_id and sale_id."
    )
    transport_request_seq: int = Field(
        default=0, ge=0, description="Last numeric suffix issued for transport_request_id."
    )


DATABASE_SCHEMA = [
    ReferenceRecord,
    SaleEligibilityVersion,
    CatalogLot,
    SaleResultVersion,
    TransportRequestVersion,
    DeliveryConfirmationVersion,
    HeartlandLivestockAuctionState,
]


AUTHORING_POLICY = {
    "seed": ["/reference_records"],
    "advance": ["/sale_eligibility_versions", "/delivery_confirmations"],
    "protected": [],
    "collections": {
        "/reference_records": {"key": "code"},
        "/catalog_lots": {"key": "sale_lot_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored world state against the auction's cross-record invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    versioned = (
        ("sale_eligibility_versions", "sale_lot_id"),
        ("sale_result_versions", "sale_result_id"),
        ("transport_request_versions", "transport_request_id"),
        ("delivery_confirmations", "delivery_confirmation_id"),
    )

    # committed history stays readable and immutable
    for field, _key_field in versioned:
        old = before.get(field) or {}
        new = after.get(field) or {}
        for business_id, rows in old.items():
            new_rows = new.get(business_id)
            if not isinstance(new_rows, list):
                raise ValueError(
                    f"{field}[{business_id}] would be removed; already recorded versions must stay readable"
                )
            by_version = {}
            for row in new_rows:
                if isinstance(row, dict):
                    by_version[row.get("version")] = row
            for row in rows:
                if not isinstance(row, dict):
                    continue
                version = row.get("version")
                if version not in by_version:
                    raise ValueError(
                        f"{field}[{business_id}] version {version} would be removed; recorded versions are immutable"
                    )
                if by_version[version] != row:
                    raise ValueError(
                        f"{field}[{business_id}] version {version} would be modified; record a new version instead"
                    )

    # version-chain shape
    for field, key_field in versioned:
        for business_id, rows in (after.get(field) or {}).items():
            if not isinstance(rows, list):
                raise ValueError(f"{field}[{business_id}] must be a list of versions")
            seen = []
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError(f"{field}[{business_id}] contains a non-record entry")
                if row.get(key_field) != business_id:
                    raise ValueError(
                        f"{field}[{business_id}] stores a row whose {key_field} is "
                        f"{row.get(key_field)!r}; a row must be keyed by its own {key_field}"
                    )
                version = row.get("version")
                if not _is_int(version) or version < 1:
                    raise ValueError(
                        f"{field}[{business_id}] has version {version!r}; versions are integers from 1"
                    )
                seen.append(version)
                supersedes = row.get("supersedes_version")
                if version == 1 and supersedes is not None:
                    raise ValueError(
                        f"{field}[{business_id}] version 1 must have supersedes_version null, got {supersedes!r}"
                    )
                if version > 1 and supersedes != version - 1:
                    raise ValueError(
                        f"{field}[{business_id}] version {version} must have supersedes_version "
                        f"{version - 1}, got {supersedes!r}"
                    )
            if len(set(seen)) != len(seen):
                raise ValueError(f"{field}[{business_id}] repeats a version number; each version appears once")

    # eligibility wire consistency
    for lot_id, rows in (after.get("sale_eligibility_versions") or {}).items():
        for row in rows:
            status = row.get("sale_lot_status")
            reason = row.get("blocked_reason")
            version = row.get("version")
            if status == "ELIGIBLE" and reason is not None:
                raise ValueError(
                    f"sale_eligibility_versions[{lot_id}] version {version} is ELIGIBLE but carries "
                    f"blocked_reason {reason!r}; ELIGIBLE versions must have blocked_reason null"
                )
            if status in ("BLOCKED", "WITHDRAWN") and not reason:
                raise ValueError(
                    f"sale_eligibility_versions[{lot_id}] version {version} is {status} and requires a "
                    "non-null blocked_reason"
                )
            if row.get("weight_unit") != "lb":
                raise ValueError(
                    f"sale_eligibility_versions[{lot_id}] version {version} has weight_unit "
                    f"{row.get('weight_unit')!r}; it must be 'lb'"
                )

    # sale results reference a cataloged lot and a stored eligibility version
    catalogs = after.get("catalog_lots") or {}
    eligibility = after.get("sale_eligibility_versions") or {}
    for result_id, rows in (after.get("sale_result_versions") or {}).items():
        for row in rows:
            lot_id = row.get("sale_lot_id")
            version = row.get("version")
            if lot_id not in catalogs:
                raise ValueError(
                    f"sale_result_versions[{result_id}] version {version} cites sale lot {lot_id!r} that "
                    "has no local catalog entry; catalog the lot first"
                )
            known = {r.get("version") for r in (eligibility.get(lot_id) or [])}
            if row.get("sale_eligibility_version") not in known:
                raise ValueError(
                    f"sale_result_versions[{result_id}] version {version} cites sale eligibility version "
                    f"{row.get('sale_eligibility_version')!r}, which is not stored for lot {lot_id}; stored "
                    f"versions are {sorted(v for v in known if isinstance(v, int))}"
                )
            outcome = row.get("sale_outcome")
            if outcome == "SOLD" and (not row.get("buyer_id") or not row.get("sold_at")):
                raise ValueError(
                    f"sale_result_versions[{result_id}] version {version} is SOLD and requires a buyer_id "
                    "and sold_at"
                )
            if outcome == "NO_SALE" and (
                row.get("buyer_id") is not None
                or row.get("sold_at") is not None
                or row.get("sale_price_usd") != 0
            ):
                raise ValueError(
                    f"sale_result_versions[{result_id}] version {version} is NO_SALE and requires buyer_id "
                    "null, sold_at null and sale_price_usd 0.00"
                )
            if outcome == "VOID" and row.get("settlement_status") != "VOID":
                raise ValueError(
                    f"sale_result_versions[{result_id}] version {version} is VOID and requires "
                    "settlement_status VOID"
                )

    # transport requests reference a stored sale-result version and known locations
    sale_results = after.get("sale_result_versions") or {}
    locations = {
        code
        for code, record in (after.get("reference_records") or {}).items()
        if isinstance(record, dict) and record.get("kind") == "LOCATION"
    }
    for request_id, rows in (after.get("transport_request_versions") or {}).items():
        for row in rows:
            version = row.get("version")
            result_id = row.get("sale_result_id")
            if result_id not in sale_results:
                raise ValueError(
                    f"transport_request_versions[{request_id}] version {version} cites sale result "
                    f"{result_id!r}, which is not stored"
                )
            if not any(r.get("version") == row.get("sale_result_version") for r in sale_results[result_id]):
                raise ValueError(
                    f"transport_request_versions[{request_id}] version {version} cites sale result version "
                    f"{row.get('sale_result_version')!r}, which is not stored for {result_id}"
                )
            if not _is_int(row.get("head_count")) or row.get("head_count") < 1:
                raise ValueError(
                    f"transport_request_versions[{request_id}] version {version} has head_count "
                    f"{row.get('head_count')!r}; it must be a positive integer"
                )
            for code_field in ("pickup_location", "delivery_location"):
                code = row.get(code_field)
                if code not in locations:
                    raise ValueError(
                        f"transport_request_versions[{request_id}] version {version} has {code_field} "
                        f"{code!r}; it must be a stored LOCATION reference code "
                        f"({sorted(locations)})"
                    )
            status = row.get("transport_status")
            if status == "CANCELLED" and not row.get("cancellation_reason"):
                raise ValueError(
                    f"transport_request_versions[{request_id}] version {version} is CANCELLED and requires "
                    "a non-null cancellation_reason"
                )
            if status == "REQUESTED" and row.get("cancellation_reason") is not None:
                raise ValueError(
                    f"transport_request_versions[{request_id}] version {version} is REQUESTED and requires "
                    "cancellation_reason null"
                )

    # delivery confirmations cite a stored transport request version and copy its lot and animal
    transports = after.get("transport_request_versions") or {}
    for confirmation_id, rows in (after.get("delivery_confirmations") or {}).items():
        for row in rows:
            version = row.get("version")
            request_id = row.get("transport_request_id")
            cited_version = row.get("transport_request_version")
            if request_id not in transports:
                raise ValueError(
                    f"delivery_confirmations[{confirmation_id}] version {version} cites transport request "
                    f"{request_id!r}, which is not stored"
                )
            cited = [r for r in transports[request_id] if r.get("version") == cited_version]
            if not cited:
                raise ValueError(
                    f"delivery_confirmations[{confirmation_id}] version {version} cites transport request "
                    f"{request_id} version {cited_version!r}, which is not stored"
                )
            cited_row = cited[0]
            if cited_row.get("sale_lot_id") != row.get("sale_lot_id") or cited_row.get(
                "animal_id"
            ) != row.get("animal_id"):
                raise ValueError(
                    f"delivery_confirmations[{confirmation_id}] version {version} copies sale_lot_id "
                    f"{row.get('sale_lot_id')!r} and animal_id {row.get('animal_id')!r} but transport "
                    f"request {request_id} version {cited_version} names {cited_row.get('sale_lot_id')!r} "
                    f"and {cited_row.get('animal_id')!r}"
                )
            status = row.get("delivery_status")
            if status == "DELIVERED":
                if row.get("delivered_at") is None:
                    raise ValueError(
                        f"delivery_confirmations[{confirmation_id}] version {version} is DELIVERED and "
                        "requires a non-null delivered_at"
                    )
                if row.get("exception_code") is not None:
                    raise ValueError(
                        f"delivery_confirmations[{confirmation_id}] version {version} is DELIVERED and "
                        "requires exception_code null"
                    )
            elif status in ("EXCEPTION", "VOID"):
                if row.get("delivered_at") is not None:
                    raise ValueError(
                        f"delivery_confirmations[{confirmation_id}] version {version} is {status} and "
                        "requires delivered_at null"
                    )
                if status == "EXCEPTION" and not row.get("exception_code"):
                    raise ValueError(
                        f"delivery_confirmations[{confirmation_id}] version {version} is EXCEPTION and "
                        "requires a non-null exception_code"
                    )
            else:
                raise ValueError(
                    f"delivery_confirmations[{confirmation_id}] version {version} has delivery_status "
                    f"{status!r}; accepted values are DELIVERED, EXCEPTION or VOID"
                )

    # runtime-owned counters never move backwards
    for counter in ("sale_result_seq", "transport_request_seq"):
        old_value = before.get(counter, 0) or 0
        new_value = after.get(counter, 0) or 0
        if not _is_int(new_value) or new_value < old_value:
            raise ValueError(
                f"{counter} must stay an integer and never decrease (was {old_value}, got {new_value!r})"
            )


class HeartlandLivestockAuction:
    """Auction manager's sale console for the 2026 Cedar County Fair market-livestock sale."""

    def __init__(self, config: dict):
        self.config = HeartlandLivestockAuctionState(**config)

    def _commit(self, new_state: HeartlandLivestockAuctionState) -> Optional[dict]:
        try:
            self.config = HeartlandLivestockAuctionState(**new_state.model_dump())
        except Exception as exc:
            return _error("VALIDATION_ERROR", f"the resulting state would be invalid: {exc}")
        return None

    # ----------------------------------------------------------------------------------
    # intake and catalog
    # ----------------------------------------------------------------------------------
    @tool
    def import_sale_eligibility(
        self,
        sale_lot_id: str,
        version: int,
        supersedes_version: Optional[int],
        fair_id: str,
        roster_id: str,
        roster_version: int,
        animal_id: str,
        exhibitor_id: str,
        division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"],
        weigh_in_weight_lb: float,
        weight_unit: str,
        clearance_id: str,
        clearance_version: int,
        clearance_status: Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"],
        sale_lot_status: Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"],
        blocked_reason: Optional[str],
        generated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one CedarCountyFairBoard sale-eligibility wire version and keep it verbatim.

        The highest received version per sale_lot_id becomes current; lower versions stay readable.
        A new current version of an open local catalog lot immediately sets that lot to WITHDRAWN,
        BLOCKED, or STALE (a newer ELIGIBLE, CLEARED version needs re-cataloging).

        Args:
            sale_lot_id: Exact lot business key; versions sharing it form one history.
            version: Version 1 or later, as emitted by the fair board.
            supersedes_version: Null on version 1; otherwise the immediate predecessor version.
            fair_id: Must be FAIR-2026-CEDAR.
            roster_id: Youth eligibility roster identifier cited by the fair board.
            roster_version: Roster version cited by the fair board, 1 or later.
            animal_id: Exact animal identifier.
            exhibitor_id: Exact exhibitor identifier.
            division_code: MARKET_STEER, MARKET_HOG, MARKET_LAMB or MARKET_GOAT.
            weigh_in_weight_lb: Weigh-in pounds rounded to 0.1 lb.
            weight_unit: Exactly lb.
            clearance_id: Veterinary clearance identifier cited by the fair board.
            clearance_version: Version of the cited clearance, 1 or later.
            clearance_status: CLEARED, HOLD, REJECTED or WITHDRAWN.
            sale_lot_status: ELIGIBLE, BLOCKED or WITHDRAWN.
            blocked_reason: Null when sale_lot_status is ELIGIBLE; producer text otherwise.
            generated_at: ISO 8601 timezone-aware instant, not later than the console clock.

        Returns:
            The stored wire with is_current for the lot history, or an error envelope with code
            DUPLICATE_IMPORT or VERSION_CONFLICT (neither writes state).
        """
        text_fields = (
            ("sale_lot_id", sale_lot_id),
            ("fair_id", fair_id),
            ("roster_id", roster_id),
            ("animal_id", animal_id),
            ("exhibitor_id", exhibitor_id),
            ("clearance_id", clearance_id),
            ("weight_unit", weight_unit),
            ("generated_at", generated_at),
        )
        for name, value in text_fields:
            if not _is_text(value):
                return _error("VALIDATION_ERROR", f"{name} must be a non-empty string", name)
        if fair_id != FAIR_ID:
            return _error("VALIDATION_ERROR", f"fair_id must be {FAIR_ID}; received {fair_id!r}", "fair_id")
        for name, value in (
            ("version", version),
            ("roster_version", roster_version),
            ("clearance_version", clearance_version),
        ):
            if not _is_int(value) or value < 1:
                return _error("VALIDATION_ERROR", f"{name} must be an integer of 1 or more", name)
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error(
                "VALIDATION_ERROR", "supersedes_version must be null or an integer of 1 or more", "supersedes_version"
            )
        if version == 1 and supersedes_version is not None:
            return _error(
                "VALIDATION_ERROR", "supersedes_version must be null on version 1", "supersedes_version"
            )
        if version > 1 and supersedes_version != version - 1:
            return _error(
                "VALIDATION_ERROR",
                f"version {version} must name supersedes_version {version - 1}; received {supersedes_version!r}",
                "supersedes_version",
            )
        if division_code not in DIVISION_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"division_code must be one of {', '.join(DIVISION_CODES)}; received {division_code!r}",
                "division_code",
            )
        if clearance_status not in CLEARANCE_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"clearance_status must be one of {', '.join(CLEARANCE_STATUSES)}; received {clearance_status!r}",
                "clearance_status",
            )
        if sale_lot_status not in SALE_LOT_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"sale_lot_status must be one of {', '.join(SALE_LOT_STATUSES)}; received {sale_lot_status!r}",
                "sale_lot_status",
            )
        if weight_unit != "lb":
            return _error("VALIDATION_ERROR", f"weight_unit must be exactly lb; received {weight_unit!r}", "weight_unit")
        if not _is_number(weigh_in_weight_lb) or weigh_in_weight_lb < 0:
            return _error(
                "VALIDATION_ERROR", "weigh_in_weight_lb must be a finite non-negative number", "weigh_in_weight_lb"
            )
        if not _decimals_ok(weigh_in_weight_lb, 1):
            return _error(
                "VALIDATION_ERROR",
                f"weigh_in_weight_lb must be rounded to 0.1 lb; received {weigh_in_weight_lb!r}",
                "weigh_in_weight_lb",
            )
        if sale_lot_status == "ELIGIBLE":
            if blocked_reason is not None:
                return _error(
                    "VALIDATION_ERROR", "blocked_reason must be null when sale_lot_status is ELIGIBLE", "blocked_reason"
                )
        elif not _is_text(blocked_reason):
            return _error(
                "VALIDATION_ERROR",
                f"blocked_reason is required when sale_lot_status is {sale_lot_status}",
                "blocked_reason",
            )
        try:
            generated_dt = _parse_instant(generated_at, "generated_at")
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), "generated_at")
        now_dt = _now_dt(self.config)
        if now_dt is not None and generated_dt > now_dt:
            return _error(
                "VALIDATION_ERROR",
                f"generated_at {generated_at} is later than the console current_time {self.config.current_time}",
                "generated_at",
            )

        candidate_wire = {
            "sale_lot_id": sale_lot_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "fair_id": fair_id,
            "roster_id": roster_id,
            "roster_version": roster_version,
            "animal_id": animal_id,
            "exhibitor_id": exhibitor_id,
            "division_code": division_code,
            "weigh_in_weight_lb": float(weigh_in_weight_lb),
            "weight_unit": weight_unit,
            "clearance_id": clearance_id,
            "clearance_version": clearance_version,
            "clearance_status": clearance_status,
            "sale_lot_status": sale_lot_status,
            "blocked_reason": blocked_reason,
            "generated_at": generated_at,
        }
        try:
            record = SaleEligibilityVersion(**candidate_wire)
        except Exception as exc:
            return _error("VALIDATION_ERROR", f"sale eligibility wire is invalid: {exc}", "version")

        for row in self.config.sale_eligibility_versions.get(sale_lot_id, []):
            if row.version != version:
                continue
            if _wire_equal(row.model_dump(), candidate_wire):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"sale eligibility {sale_lot_id} version {version} was already imported",
                    "version",
                )
            return _error(
                "VERSION_CONFLICT",
                f"sale eligibility {sale_lot_id} version {version} is already stored with different values; "
                "the stored wire is not overwritten, ask the fair board for a later version",
                "version",
            )

        new_state = self.config.model_copy(deep=True)
        rows = new_state.sale_eligibility_versions.setdefault(sale_lot_id, [])
        rows.append(record)
        rows.sort(key=lambda row: row.version)
        is_current = max(row.version for row in rows) == version
        if is_current:
            _project_catalog_from_current(new_state, sale_lot_id, record)
        err = self._commit(new_state)
        if err:
            return err
        out = record.model_dump()
        out["is_current"] = is_current
        return out

    @tool
    def list_sale_eligibility(
        self,
        sale_lot_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        sale_lot_status: Optional[Literal["ELIGIBLE", "BLOCKED", "WITHDRAWN"]] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read back received sale-eligibility versions with every wire value and currentness.

        Args:
            sale_lot_id: Optional exact lot identifier filter.
            animal_id: Optional exact animal identifier filter.
            exhibitor_id: Optional exact exhibitor identifier filter.
            sale_lot_status: Optional filter, one of ELIGIBLE, BLOCKED or WITHDRAWN.
            version: Optional exact version number filter.

        Returns:
            items, each carrying the full stored wire plus is_current (true only for the highest
            received version of its sale_lot_id). An unmatched filter returns an empty items list.
        """
        if sale_lot_status is not None and sale_lot_status not in SALE_LOT_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"sale_lot_status must be one of {', '.join(SALE_LOT_STATUSES)}",
                "sale_lot_status",
            )
        if version is not None and (not _is_int(version) or version < 1):
            return _error("VALIDATION_ERROR", "version must be an integer of 1 or more", "version")
        state = self.config
        items = []
        for lot_id in sorted(state.sale_eligibility_versions):
            rows = sorted(state.sale_eligibility_versions[lot_id], key=lambda row: row.version)
            if not rows:
                continue
            current_version = rows[-1].version
            for row in rows:
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and row.exhibitor_id != exhibitor_id:
                    continue
                if sale_lot_status is not None and row.sale_lot_status != sale_lot_status:
                    continue
                if version is not None and row.version != version:
                    continue
                item = row.model_dump()
                item["is_current"] = row.version == current_version
                items.append(item)
        return {"items": items}

    @tool
    def catalog_sale_lot(self, sale_lot_id: str) -> dict:
        """Create or refresh the local catalog entry for a currently sellable lot.

        Requires a received sale eligibility whose current version has sale_lot_status ELIGIBLE and
        clearance_status CLEARED, and no live sale result for the lot, where live means the lot's
        latest sale result is current SOLD or NO_SALE. A current VOID is terminal evidence and does
        not block a replacement, so a CLOSED entry left by a VOID can be refreshed here. A lot
        already CATALOGED at the same current eligibility version is refused as a duplicate;
        BLOCKED, WITHDRAWN or STALE entries are refreshed against the current version. Sale
        eligibility is never altered.

        Args:
            sale_lot_id: Exact lot identifier from list_sale_eligibility or list_sale_lots.

        Returns:
            The resulting CatalogLot with the copied lot attributes, cataloged_eligibility_version,
            cataloged_at and catalog_state.
        """
        if not _is_text(sale_lot_id):
            return _error("VALIDATION_ERROR", "sale_lot_id must be a non-empty string", "sale_lot_id")
        state = self.config
        current = _current_eligibility(state, sale_lot_id)
        if current is None:
            return _error(
                "NOT_FOUND",
                f"no sale eligibility has been received for lot {sale_lot_id}; import the fair board wire first",
                "sale_lot_id",
            )
        if current.sale_lot_status != "ELIGIBLE":
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} current eligibility version {current.version} is "
                f"{current.sale_lot_status}; only an ELIGIBLE lot can be cataloged",
                "sale_lot_id",
            )
        if current.clearance_status != "CLEARED":
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} current eligibility version {current.version} cites clearance_status "
                f"{current.clearance_status}; only CLEARED clearance can be cataloged",
                "sale_lot_id",
            )
        live = _live_sale_result_for_lot(state, sale_lot_id)
        if live is not None:
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} has a live sale result {live.sale_result_id} version "
                f"{live.version} with sale_outcome {live.sale_outcome}; use revise_sale_result for a "
                "correction or void instead of re-cataloging",
                "sale_lot_id",
            )
        existing = state.catalog_lots.get(sale_lot_id)
        if (
            existing is not None
            and existing.catalog_state == "CATALOGED"
            and existing.cataloged_eligibility_version == current.version
        ):
            return _error(
                "ALREADY_CATALOGED",
                f"sale lot {sale_lot_id} is already cataloged against eligibility version {current.version}",
                "sale_lot_id",
            )
        entry = CatalogLot(
            sale_lot_id=sale_lot_id,
            fair_id=current.fair_id,
            animal_id=current.animal_id,
            exhibitor_id=current.exhibitor_id,
            division_code=current.division_code,
            weigh_in_weight_lb=current.weigh_in_weight_lb,
            weight_unit=current.weight_unit,
            cataloged_eligibility_version=current.version,
            cataloged_at=state.current_time,
            catalog_state="CATALOGED",
        )
        new_state = self.config.model_copy(deep=True)
        new_state.catalog_lots[sale_lot_id] = entry
        err = self._commit(new_state)
        if err:
            return err
        return entry.model_dump()

    @tool
    def withdraw_catalog_lot(self, sale_lot_id: str) -> dict:
        """Withdraw an open local catalog entry so the lot is no longer considered for sale.

        Requires an existing catalog entry with no sale result that is not already WITHDRAWN. Sale
        eligibility, sale results and transport records are untouched, and the lot can be
        re-cataloged later if the current eligibility is again ELIGIBLE and CLEARED.

        Args:
            sale_lot_id: Exact lot identifier from list_sale_lots.

        Returns:
            The resulting CatalogLot with catalog_state WITHDRAWN.
        """
        if not _is_text(sale_lot_id):
            return _error("VALIDATION_ERROR", "sale_lot_id must be a non-empty string", "sale_lot_id")
        state = self.config
        lot = state.catalog_lots.get(sale_lot_id)
        if lot is None:
            return _error(
                "NOT_FOUND", f"sale lot {sale_lot_id} has no catalog entry; call catalog_sale_lot first", "sale_lot_id"
            )
        live = _live_sale_result_for_lot(state, sale_lot_id)
        if live is not None:
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} has a live sale result {live.sale_result_id} version "
                f"{live.version} with sale_outcome {live.sale_outcome}; a sold or closed lot cannot be "
                "withdrawn",
                "sale_lot_id",
            )
        if lot.catalog_state == "WITHDRAWN":
            return _error(
                "INVALID_STATE", f"sale lot {sale_lot_id} catalog entry is already WITHDRAWN", "sale_lot_id"
            )
        if lot.catalog_state in ("SOLD", "CLOSED"):
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} catalog entry is {lot.catalog_state} and cannot be withdrawn",
                "sale_lot_id",
            )
        new_state = self.config.model_copy(deep=True)
        new_state.catalog_lots[sale_lot_id].catalog_state = "WITHDRAWN"
        err = self._commit(new_state)
        if err:
            return err
        return new_state.catalog_lots[sale_lot_id].model_dump()

    @tool
    def list_sale_lots(
        self,
        sale_lot_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        division_code: Optional[Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"]] = None,
        catalog_state: Optional[
            Literal["CATALOGED", "BLOCKED", "WITHDRAWN", "STALE", "SOLD", "CLOSED"]
        ] = None,
    ) -> dict:
        """Read back local catalog decisions with current eligibility and sale information.

        Args:
            sale_lot_id: Optional exact lot identifier filter.
            animal_id: Optional exact animal identifier filter.
            exhibitor_id: Optional exact exhibitor identifier filter.
            division_code: Optional filter, one of MARKET_STEER, MARKET_HOG, MARKET_LAMB, MARKET_GOAT.
            catalog_state: Optional filter, one of CATALOGED, BLOCKED, WITHDRAWN, STALE, SOLD, CLOSED.

        Returns:
            items, each with the stored catalog fields plus current_eligibility_version,
            current_sale_lot_status, current_clearance_status, current_sale_result_id and
            current_sale_outcome. An unmatched filter returns an empty items list.
        """
        if division_code is not None and division_code not in DIVISION_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"division_code must be one of {', '.join(DIVISION_CODES)}",
                "division_code",
            )
        if catalog_state is not None and catalog_state not in CATALOG_STATES:
            return _error(
                "VALIDATION_ERROR",
                f"catalog_state must be one of {', '.join(CATALOG_STATES)}",
                "catalog_state",
            )
        state = self.config
        items = []
        for lot_key in sorted(state.catalog_lots):
            lot = state.catalog_lots[lot_key]
            if sale_lot_id is not None and lot.sale_lot_id != sale_lot_id:
                continue
            if animal_id is not None and lot.animal_id != animal_id:
                continue
            if exhibitor_id is not None and lot.exhibitor_id != exhibitor_id:
                continue
            if division_code is not None and lot.division_code != division_code:
                continue
            if catalog_state is not None and lot.catalog_state != catalog_state:
                continue
            current = _current_eligibility(state, lot.sale_lot_id)
            result = _sale_result_for_lot(state, lot.sale_lot_id)
            item = lot.model_dump()
            item["current_eligibility_version"] = current.version if current else None
            item["current_sale_lot_status"] = current.sale_lot_status if current else None
            item["current_clearance_status"] = current.clearance_status if current else None
            item["current_sale_result_id"] = result.sale_result_id if result else None
            item["current_sale_outcome"] = result.sale_outcome if result else None
            items.append(item)
        return {"items": items}

    # ----------------------------------------------------------------------------------
    # sale results
    # ----------------------------------------------------------------------------------
    @tool
    def record_sale_result(
        self,
        sale_lot_id: str,
        sale_outcome: Literal["SOLD", "NO_SALE"],
        buyer_id: Optional[str] = None,
        sale_price_usd: Optional[float] = None,
        sold_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Record version 1 of a sale result for one currently cataloged lot.

        Requires a CATALOGED lot whose cataloged eligibility version is the current ELIGIBLE,
        CLEARED version and that has no live sale result; a current VOID result never blocks a
        replacement once the lot is re-cataloged with catalog_sale_lot. SOLD needs a buyer_id, a
        non-negative USD price with at most two decimals, and a sold_at between the eligibility
        generated_at and the console clock. NO_SALE needs buyer_id null, sold_at null and price 0.00.
        Settlement starts PENDING and this console never settles.

        Args:
            sale_lot_id: Exact cataloged lot identifier from list_sale_lots.
            sale_outcome: SOLD or NO_SALE; VOID is only available through revise_sale_result.
            buyer_id: Winning buyer identifier; required for SOLD, must be null for NO_SALE.
            sale_price_usd: USD amount with at most two decimal places; required for SOLD, 0.00 for NO_SALE.
            sold_at: ISO 8601 sale instant; required for SOLD, must be null for NO_SALE.

        Returns:
            The exact sale-result wire including the generated sale_result_id and sale_id, version 1,
            settlement_status PENDING and the recorded outcome values.
        """
        if not _is_text(sale_lot_id):
            return _error("VALIDATION_ERROR", "sale_lot_id must be a non-empty string", "sale_lot_id")
        if sale_outcome not in ("SOLD", "NO_SALE"):
            return _error(
                "VALIDATION_ERROR",
                f"sale_outcome must be SOLD or NO_SALE; received {sale_outcome!r} (VOID uses revise_sale_result)",
                "sale_outcome",
            )
        if sale_price_usd is not None and not _is_number(sale_price_usd):
            return _error(
                "VALIDATION_ERROR",
                "sale_price_usd must be a finite JSON number; NaN, infinities, overflow and numeric "
                "text are refused",
                "sale_price_usd",
            )
        state = self.config
        lot = state.catalog_lots.get(sale_lot_id)
        if lot is None:
            return _error(
                "NOT_FOUND",
                f"sale lot {sale_lot_id} has no catalog entry; call catalog_sale_lot first",
                "sale_lot_id",
            )
        if lot.catalog_state != "CATALOGED":
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} catalog entry is {lot.catalog_state}; only a CATALOGED lot can "
                "be sold, so re-catalog it if its current eligibility is again ELIGIBLE and CLEARED",
                "sale_lot_id",
            )
        current = _current_eligibility(state, sale_lot_id)
        if current is None:
            return _error(
                "NOT_FOUND", f"no sale eligibility is stored for lot {sale_lot_id}", "sale_lot_id"
            )
        if lot.cataloged_eligibility_version != current.version:
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} was cataloged against eligibility version "
                f"{lot.cataloged_eligibility_version} but version {current.version} is current; "
                "re-catalog the lot before recording a sale",
                "sale_lot_id",
            )
        if current.sale_lot_status != "ELIGIBLE" or current.clearance_status != "CLEARED":
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} current eligibility version {current.version} is "
                f"{current.sale_lot_status} with clearance_status {current.clearance_status}; "
                "only an ELIGIBLE lot with CLEARED clearance can be sold",
                "sale_lot_id",
            )
        live = _live_sale_result_for_lot(state, sale_lot_id)
        if live is not None:
            return _error(
                "INVALID_STATE",
                f"sale lot {sale_lot_id} has a live sale result {live.sale_result_id} version "
                f"{live.version} with sale_outcome {live.sale_outcome}; revise that result instead of "
                "recording a new one",
                "sale_lot_id",
            )

        if sale_outcome == "SOLD":
            if not _is_text(buyer_id):
                return _error(
                    "VALIDATION_ERROR", "buyer_id is required when sale_outcome is SOLD", "buyer_id"
                )
            if sale_price_usd is None:
                return _error(
                    "VALIDATION_ERROR", "sale_price_usd is required when sale_outcome is SOLD", "sale_price_usd"
                )
            if not _is_number(sale_price_usd) or sale_price_usd < 0:
                return _error(
                    "VALIDATION_ERROR",
                    "sale_price_usd must be a finite non-negative USD amount",
                    "sale_price_usd",
                )
            if not _decimals_ok(sale_price_usd, 2):
                return _error(
                    "VALIDATION_ERROR",
                    f"sale_price_usd must have at most two decimal places; received {sale_price_usd!r}",
                    "sale_price_usd",
                )
            if not _is_text(sold_at):
                return _error(
                    "VALIDATION_ERROR", "sold_at is required when sale_outcome is SOLD", "sold_at"
                )
            try:
                sold_dt = _parse_instant(sold_at, "sold_at")
            except ValueError as exc:
                return _error("VALIDATION_ERROR", str(exc), "sold_at")
            now_dt = _now_dt(state)
            if now_dt is not None and sold_dt > now_dt:
                return _error(
                    "VALIDATION_ERROR",
                    f"sold_at {sold_at} is later than the console current_time {state.current_time}",
                    "sold_at",
                )
            try:
                eligible_from = _parse_instant(current.generated_at, "generated_at")
            except ValueError:
                eligible_from = None
            if eligible_from is not None and sold_dt < eligible_from:
                return _error(
                    "VALIDATION_ERROR",
                    f"sold_at {sold_at} is earlier than the cited eligibility generated_at {current.generated_at}",
                    "sold_at",
                )
            stored_price = float(Decimal(str(sale_price_usd)))
        else:
            if buyer_id is not None:
                return _error(
                    "VALIDATION_ERROR", "buyer_id must be null when sale_outcome is NO_SALE", "buyer_id"
                )
            if sold_at is not None:
                return _error(
                    "VALIDATION_ERROR", "sold_at must be null when sale_outcome is NO_SALE", "sold_at"
                )
            if sale_price_usd is not None:
                if not _is_number(sale_price_usd) or float(sale_price_usd) != 0.0:
                    return _error(
                        "VALIDATION_ERROR",
                        "sale_price_usd must be 0.00 when sale_outcome is NO_SALE",
                        "sale_price_usd",
                    )
                if not _decimals_ok(sale_price_usd, 2):
                    return _error(
                        "VALIDATION_ERROR",
                        "sale_price_usd must be 0.00 when sale_outcome is NO_SALE",
                        "sale_price_usd",
                    )
            stored_price = 0.0

        new_state = self.config.model_copy(deep=True)
        taken_results = set(new_state.sale_result_versions.keys())
        taken_sales = {
            row.sale_id for rows in new_state.sale_result_versions.values() for row in rows
        }
        sequence = new_state.sale_result_seq
        while True:
            sequence += 1
            candidate_id = f"SRES-2026-{sequence:04d}"
            candidate_sale = f"SALE-2026-{sequence:04d}"
            if candidate_id in taken_results or candidate_sale in taken_sales:
                continue
            break
        new_state.sale_result_seq = sequence
        record = SaleResultVersion(
            sale_result_id=candidate_id,
            version=1,
            supersedes_version=None,
            sale_id=candidate_sale,
            sale_lot_id=sale_lot_id,
            sale_eligibility_version=current.version,
            fair_id=current.fair_id,
            animal_id=current.animal_id,
            exhibitor_id=current.exhibitor_id,
            buyer_id=buyer_id if sale_outcome == "SOLD" else None,
            sale_price_usd=stored_price,
            sale_outcome=sale_outcome,
            sold_at=sold_at if sale_outcome == "SOLD" else None,
            settlement_status="PENDING",
        )
        new_state.sale_result_versions.setdefault(candidate_id, []).append(record)
        new_state.catalog_lots[sale_lot_id].catalog_state = "SOLD" if sale_outcome == "SOLD" else "CLOSED"
        err = self._commit(new_state)
        if err:
            return err
        return record.model_dump()

    @tool
    def revise_sale_result(
        self,
        sale_result_id: str,
        sale_outcome: Literal["SOLD", "NO_SALE", "VOID"],
        buyer_id: Optional[str] = None,
        sale_price_usd: Optional[float] = None,
        sold_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Create the next version of a sale result as a correction or a void.

        The new version supersedes the current version and prior versions stay immutable. SOLD and
        NO_SALE re-evaluate the lot against the current sale eligibility, which must still be
        ELIGIBLE with CLEARED clearance, and cite that current version. VOID preserves the prior
        buyer_id, sale_price_usd and sold_at and sets settlement_status VOID; a VOID result is
        terminal for its sale_result_id, so a replacement sale is recorded by re-cataloging the lot
        and calling record_sale_result for a new sale_result_id. A live transport request for the lot
        should be reissued or cancelled afterwards.

        Args:
            sale_result_id: Exact sale result identifier from record_sale_result or list_sale_results.
            sale_outcome: SOLD, NO_SALE or VOID.
            buyer_id: Winning buyer identifier; required for SOLD, null or omitted for NO_SALE, omitted for VOID.
            sale_price_usd: USD amount with at most two decimals; required for SOLD, 0.00 for NO_SALE, omitted for VOID.
            sold_at: ISO 8601 sale instant; required for SOLD, omitted or null for NO_SALE, omitted for VOID.

        Returns:
            The exact new sale-result wire with version, supersedes_version naming the prior version,
            the newly cited sale_eligibility_version and the resulting settlement_status.
        """
        if not _is_text(sale_result_id):
            return _error("VALIDATION_ERROR", "sale_result_id must be a non-empty string", "sale_result_id")
        if sale_outcome not in SALE_OUTCOMES:
            return _error(
                "VALIDATION_ERROR",
                f"sale_outcome must be one of {', '.join(SALE_OUTCOMES)}; received {sale_outcome!r}",
                "sale_outcome",
            )
        if sale_price_usd is not None and not _is_number(sale_price_usd):
            return _error(
                "VALIDATION_ERROR",
                "sale_price_usd must be a finite JSON number; NaN, infinities, overflow and numeric "
                "text are refused",
                "sale_price_usd",
            )
        state = self.config
        prior = _current_sale_result(state, sale_result_id)
        if prior is None:
            return _error(
                "NOT_FOUND", f"no sale result {sale_result_id} has been recorded", "sale_result_id"
            )
        if prior.sale_outcome == "VOID":
            return _error(
                "INVALID_STATE",
                f"sale result {sale_result_id} version {prior.version} is VOID; a voided result is terminal",
                "sale_result_id",
            )
        new_version = prior.version + 1

        if sale_outcome == "VOID":
            record = prior.model_copy(
                update={
                    "version": new_version,
                    "supersedes_version": prior.version,
                    "sale_outcome": "VOID",
                    "settlement_status": "VOID",
                }
            )
        else:
            current = _current_eligibility(state, prior.sale_lot_id)
            if current is None:
                return _error(
                    "NOT_FOUND",
                    f"no sale eligibility is stored for lot {prior.sale_lot_id}",
                    "sale_result_id",
                )
            if current.sale_lot_status != "ELIGIBLE" or current.clearance_status != "CLEARED":
                return _error(
                    "INVALID_STATE",
                    f"sale lot {prior.sale_lot_id} current eligibility version {current.version} is "
                    f"{current.sale_lot_status} with clearance_status {current.clearance_status}; record a "
                    "void instead of a SOLD or NO_SALE correction",
                    "sale_outcome",
                )
            prior_cited = next(
                (
                    row
                    for row in state.sale_eligibility_versions.get(prior.sale_lot_id, [])
                    if row.version == prior.sale_eligibility_version
                ),
                None,
            )
            try:
                event_floor = _parse_instant(
                    prior_cited.generated_at if prior_cited is not None else current.generated_at,
                    "generated_at",
                )
            except ValueError:
                event_floor = None

            if sale_outcome == "SOLD":
                if not _is_text(buyer_id):
                    return _error(
                        "VALIDATION_ERROR", "buyer_id is required when sale_outcome is SOLD", "buyer_id"
                    )
                if sale_price_usd is None:
                    return _error(
                        "VALIDATION_ERROR",
                        "sale_price_usd is required when sale_outcome is SOLD",
                        "sale_price_usd",
                    )
                if not _is_number(sale_price_usd) or sale_price_usd < 0:
                    return _error(
                        "VALIDATION_ERROR",
                        "sale_price_usd must be a finite non-negative USD amount",
                        "sale_price_usd",
                    )
                if not _decimals_ok(sale_price_usd, 2):
                    return _error(
                        "VALIDATION_ERROR",
                        f"sale_price_usd must have at most two decimal places; received {sale_price_usd!r}",
                        "sale_price_usd",
                    )
                if not _is_text(sold_at):
                    return _error(
                        "VALIDATION_ERROR", "sold_at is required when sale_outcome is SOLD", "sold_at"
                    )
                try:
                    sold_dt = _parse_instant(sold_at, "sold_at")
                except ValueError as exc:
                    return _error("VALIDATION_ERROR", str(exc), "sold_at")
                now_dt = _now_dt(state)
                if now_dt is not None and sold_dt > now_dt:
                    return _error(
                        "VALIDATION_ERROR",
                        f"sold_at {sold_at} is later than the console current_time {state.current_time}",
                        "sold_at",
                    )
                if event_floor is not None and sold_dt < event_floor:
                    return _error(
                        "VALIDATION_ERROR",
                        f"sold_at {sold_at} is earlier than the sale event floor {event_floor.isoformat()} "
                        "of the eligibility version this result relies on",
                        "sold_at",
                    )
                stored_price = float(Decimal(str(sale_price_usd)))
            else:
                if buyer_id is not None:
                    return _error(
                        "VALIDATION_ERROR", "buyer_id must be null when sale_outcome is NO_SALE", "buyer_id"
                    )
                if sold_at is not None:
                    return _error(
                        "VALIDATION_ERROR", "sold_at must be null when sale_outcome is NO_SALE", "sold_at"
                    )
                if sale_price_usd is not None:
                    if not _is_number(sale_price_usd) or float(sale_price_usd) != 0.0:
                        return _error(
                            "VALIDATION_ERROR",
                            "sale_price_usd must be 0.00 when sale_outcome is NO_SALE",
                            "sale_price_usd",
                        )
                stored_price = 0.0

            record = prior.model_copy(
                update={
                    "version": new_version,
                    "supersedes_version": prior.version,
                    "sale_eligibility_version": current.version,
                    "buyer_id": buyer_id if sale_outcome == "SOLD" else None,
                    "sale_price_usd": stored_price,
                    "sale_outcome": sale_outcome,
                    "sold_at": sold_at if sale_outcome == "SOLD" else None,
                    "settlement_status": "PENDING",
                }
            )

        new_state = self.config.model_copy(deep=True)
        rows = new_state.sale_result_versions.setdefault(sale_result_id, [])
        rows.append(record)
        rows.sort(key=lambda row: row.version)
        lot = new_state.catalog_lots.get(prior.sale_lot_id)
        if lot is not None:
            lot.catalog_state = "SOLD" if sale_outcome == "SOLD" else "CLOSED"
        err = self._commit(new_state)
        if err:
            return err
        return record.model_dump()

    @tool
    def export_sale_result(self, sale_result_id: str) -> dict:
        """Emit the current sale-result wire for CedarCountyFairBoard without changing any state.

        The peer holds only versions actually emitted, so a correction or void recorded locally is
        invisible to the fair board until it is exported. Exporting may be repeated and does not
        depend on current eligibility.

        Args:
            sale_result_id: Exact sale result identifier from record_sale_result, revise_sale_result or
                list_sale_results.

        Returns:
            The exact current wire with sale_result_id, version, sale_id, sale_lot_id, buyer_id,
            sale_price_usd, sale_outcome, sold_at and settlement_status.
        """
        if not _is_text(sale_result_id):
            return _error("VALIDATION_ERROR", "sale_result_id must be a non-empty string", "sale_result_id")
        current = _current_sale_result(self.config, sale_result_id)
        if current is None:
            return _error(
                "NOT_FOUND", f"no sale result {sale_result_id} has been recorded", "sale_result_id"
            )
        return current.model_dump()

    @tool
    def list_sale_results(
        self,
        sale_result_id: Optional[str] = None,
        sale_id: Optional[str] = None,
        sale_lot_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        sale_outcome: Optional[Literal["SOLD", "NO_SALE", "VOID"]] = None,
        settlement_status: Optional[Literal["PENDING", "SETTLED", "VOID"]] = None,
    ) -> dict:
        """Read back sale-result versions with every wire value and computed currentness.

        Args:
            sale_result_id: Optional exact sale result identifier filter.
            sale_id: Optional exact sale transaction identifier filter.
            sale_lot_id: Optional exact lot identifier filter.
            animal_id: Optional exact animal identifier filter.
            exhibitor_id: Optional exact exhibitor identifier filter.
            sale_outcome: Optional filter, one of SOLD, NO_SALE, VOID.
            settlement_status: Optional filter, one of PENDING, SETTLED, VOID.

        Returns:
            items, each with the full stored wire plus is_current (true only for the highest version of
            its sale_result_id). An unmatched filter returns an empty items list.
        """
        if sale_outcome is not None and sale_outcome not in SALE_OUTCOMES:
            return _error(
                "VALIDATION_ERROR",
                f"sale_outcome must be one of {', '.join(SALE_OUTCOMES)}",
                "sale_outcome",
            )
        if settlement_status is not None and settlement_status not in SETTLEMENT_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"settlement_status must be one of {', '.join(SETTLEMENT_STATUSES)}",
                "settlement_status",
            )
        state = self.config
        items = []
        for result_key in sorted(state.sale_result_versions):
            rows = sorted(state.sale_result_versions[result_key], key=lambda row: row.version)
            if not rows:
                continue
            current_version = rows[-1].version
            for row in rows:
                if sale_result_id is not None and row.sale_result_id != sale_result_id:
                    continue
                if sale_id is not None and row.sale_id != sale_id:
                    continue
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if exhibitor_id is not None and row.exhibitor_id != exhibitor_id:
                    continue
                if sale_outcome is not None and row.sale_outcome != sale_outcome:
                    continue
                if settlement_status is not None and row.settlement_status != settlement_status:
                    continue
                item = row.model_dump()
                item["is_current"] = row.version == current_version
                items.append(item)
        return {"items": items}

    # ----------------------------------------------------------------------------------
    # transport requests and delivery confirmations
    # ----------------------------------------------------------------------------------
    @tool
    def export_transport_request(
        self,
        sale_result_id: str,
        transport_status: Literal["REQUESTED", "CANCELLED"],
        transport_request_id: Optional[str] = None,
        supersedes_version: Optional[int] = None,
        head_count: Optional[int] = None,
        pickup_location: Optional[str] = None,
        delivery_location: Optional[str] = None,
        pickup_window_start: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        pickup_window_end: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        special_handling: Optional[str] = None,
        cancellation_reason: Optional[str] = None,
    ) -> dict:
        """Export a versioned transport request to PrairieHaul, or issue a reissue/cancellation version.

        Omit transport_request_id and supersedes_version to create version 1 for a sale result that
        has none. A new or reissued REQUESTED version needs the current sale result to be SOLD, the
        lot's current sale eligibility to be ELIGIBLE with CLEARED clearance, and the sale result to
        cite that exact eligibility version; it also needs a positive head_count, LOCATION reference
        codes from list_reference_data, and pickup_window_start before pickup_window_end. To cancel,
        supply transport_request_id and the current supersedes_version with a cancellation_reason;
        operational fields are omitted and the prior values are preserved.

        Args:
            sale_result_id: Exact sale result identifier; must match the request's sale result.
            transport_status: REQUESTED for a new or reissued request, CANCELLED to retire it.
            transport_request_id: Omit for a new request; supply to version an existing one.
            supersedes_version: Required with transport_request_id; must equal its current version.
            head_count: Positive integer head count; required for REQUESTED.
            pickup_location: LOCATION reference code, e.g. LOADING-DOCK; required for REQUESTED.
            delivery_location: LOCATION reference code, e.g. HARTINGTON-FEEDLOT; required for REQUESTED.
            pickup_window_start: ISO 8601 instant; required for REQUESTED and earlier than the end.
            pickup_window_end: ISO 8601 instant; required for REQUESTED and later than the start.
            special_handling: Optional hauler-facing text; null when not supplied.
            cancellation_reason: Required non-null for CANCELLED; omit for REQUESTED.

        Returns:
            The exact new transport-request wire with transport_request_id, version,
            supersedes_version, the cited sale_result_version and sale_eligibility_version, and the
            operational fields PrairieHaul needs.
        """
        state = self.config
        if not _is_text(sale_result_id):
            return _error("VALIDATION_ERROR", "sale_result_id must be a non-empty string", "sale_result_id")
        if transport_status not in TRANSPORT_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"transport_status must be one of {', '.join(TRANSPORT_STATUSES)}; received {transport_status!r}",
                "transport_status",
            )
        if transport_request_id is not None and not _is_text(transport_request_id):
            return _error(
                "VALIDATION_ERROR",
                "transport_request_id must be a non-empty string when supplied",
                "transport_request_id",
            )
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error(
                "VALIDATION_ERROR", "supersedes_version must be an integer of 1 or more", "supersedes_version"
            )
        now = state.current_time
        if _now_dt(state) is None:
            return _error(
                "INVALID_STATE", f"current_time {now!r} is not an ISO 8601 instant", "current_time"
            )
        result_rows = state.sale_result_versions.get(sale_result_id)
        if not result_rows:
            return _error(
                "NOT_FOUND", f"no sale result {sale_result_id} has been recorded", "sale_result_id"
            )

        if transport_request_id is None:
            if supersedes_version is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "supersedes_version must be omitted when creating a new transport request",
                    "supersedes_version",
                )
            if transport_status != "REQUESTED":
                return _error(
                    "VALIDATION_ERROR",
                    "a new transport request must have transport_status REQUESTED; cancel an existing "
                    "request version instead",
                    "transport_status",
                )
            existing_requests = sorted(
                request_id
                for request_id, rows in state.transport_request_versions.items()
                if any(row.sale_result_id == sale_result_id for row in rows)
            )
            if existing_requests:
                return _error(
                    "INVALID_STATE",
                    f"sale result {sale_result_id} already has transport request {existing_requests[0]}; "
                    "issue a new version of that request instead",
                    "sale_result_id",
                )
            operational, err = _transport_operational(
                state, head_count, pickup_location, delivery_location, pickup_window_start, pickup_window_end
            )
            if err:
                return err
            current_result = max(result_rows, key=lambda row: row.version)
            err = _require_shippable_sale(state, current_result)
            if err:
                return err

            new_state = self.config.model_copy(deep=True)
            taken = set(new_state.transport_request_versions.keys())
            sequence = new_state.transport_request_seq
            while True:
                sequence += 1
                candidate_id = f"TRQ-2026-{sequence:04d}"
                if candidate_id not in taken:
                    break
            new_state.transport_request_seq = sequence
            record = TransportRequestVersion(
                transport_request_id=candidate_id,
                version=1,
                supersedes_version=None,
                sale_id=current_result.sale_id,
                sale_result_id=current_result.sale_result_id,
                sale_result_version=current_result.version,
                sale_lot_id=current_result.sale_lot_id,
                sale_eligibility_version=current_result.sale_eligibility_version,
                animal_id=current_result.animal_id,
                buyer_id=current_result.buyer_id,
                head_count=operational["head_count"],
                pickup_location=operational["pickup_location"],
                delivery_location=operational["delivery_location"],
                pickup_window_start=pickup_window_start,
                pickup_window_end=pickup_window_end,
                transport_status="REQUESTED",
                cancellation_reason=None,
                special_handling=special_handling,
                requested_at=now,
            )
            new_state.transport_request_versions.setdefault(candidate_id, []).append(record)
            err = self._commit(new_state)
            if err:
                return err
            return record.model_dump()

        rows = state.transport_request_versions.get(transport_request_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                f"no transport request {transport_request_id} has been exported",
                "transport_request_id",
            )
        current_request = max(rows, key=lambda row: row.version)
        if supersedes_version is None:
            return _error(
                "VERSION_CONFLICT",
                f"supersedes_version is required; the current version of {transport_request_id} is "
                f"{current_request.version}",
                "supersedes_version",
            )
        if supersedes_version != current_request.version:
            return _error(
                "VERSION_CONFLICT",
                f"transport request {transport_request_id} current version is {current_request.version}; "
                f"supersedes_version must be {current_request.version} (received {supersedes_version})",
                "supersedes_version",
            )
        if current_request.sale_result_id != sale_result_id:
            return _error(
                "VALIDATION_ERROR",
                f"transport request {transport_request_id} cites sale result "
                f"{current_request.sale_result_id}; sale_result_id must match",
                "sale_result_id",
            )

        if transport_status == "CANCELLED":
            if current_request.transport_status == "CANCELLED":
                return _error(
                    "INVALID_STATE",
                    f"transport request {transport_request_id} version {current_request.version} is already "
                    "CANCELLED",
                    "transport_status",
                )
            if not _is_text(cancellation_reason):
                return _error(
                    "VALIDATION_ERROR",
                    "cancellation_reason is required when transport_status is CANCELLED",
                    "cancellation_reason",
                )
            supplied = {
                "head_count": head_count,
                "pickup_location": pickup_location,
                "delivery_location": delivery_location,
                "pickup_window_start": pickup_window_start,
                "pickup_window_end": pickup_window_end,
                "special_handling": special_handling,
            }
            offending = sorted(name for name, value in supplied.items() if value is not None)
            if offending:
                return _error(
                    "VALIDATION_ERROR",
                    f"omit {', '.join(offending)} when cancelling; the prior version's values are preserved",
                    offending[0],
                )
            record = current_request.model_copy(
                update={
                    "version": current_request.version + 1,
                    "supersedes_version": current_request.version,
                    "transport_status": "CANCELLED",
                    "cancellation_reason": cancellation_reason,
                    "requested_at": now,
                }
            )
        else:
            if cancellation_reason is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "cancellation_reason must be omitted when transport_status is REQUESTED",
                    "cancellation_reason",
                )
            operational, err = _transport_operational(
                state, head_count, pickup_location, delivery_location, pickup_window_start, pickup_window_end
            )
            if err:
                return err
            current_result = max(result_rows, key=lambda row: row.version)
            err = _require_shippable_sale(state, current_result)
            if err:
                return err
            record = current_request.model_copy(
                update={
                    "version": current_request.version + 1,
                    "supersedes_version": current_request.version,
                    "sale_id": current_result.sale_id,
                    "sale_result_version": current_result.version,
                    "sale_eligibility_version": current_result.sale_eligibility_version,
                    "buyer_id": current_result.buyer_id,
                    "head_count": operational["head_count"],
                    "pickup_location": operational["pickup_location"],
                    "delivery_location": operational["delivery_location"],
                    "pickup_window_start": pickup_window_start,
                    "pickup_window_end": pickup_window_end,
                    "transport_status": "REQUESTED",
                    "cancellation_reason": None,
                    "special_handling": special_handling,
                    "requested_at": now,
                }
            )

        new_state = self.config.model_copy(deep=True)
        rows_copy = new_state.transport_request_versions.setdefault(transport_request_id, [])
        rows_copy.append(record)
        rows_copy.sort(key=lambda row: row.version)
        err = self._commit(new_state)
        if err:
            return err
        return record.model_dump()

    @tool
    def list_transport_requests(
        self,
        transport_request_id: Optional[str] = None,
        sale_result_id: Optional[str] = None,
        sale_lot_id: Optional[str] = None,
        buyer_id: Optional[str] = None,
        transport_status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read back transport-request versions with every wire value and computed currentness.

        Args:
            transport_request_id: Optional exact transport request identifier filter.
            sale_result_id: Optional exact sale result identifier filter.
            sale_lot_id: Optional exact lot identifier filter.
            buyer_id: Optional exact buyer identifier filter.
            transport_status: Optional filter, one of REQUESTED, CANCELLED.
            version: Optional exact version number filter.

        Returns:
            items, each with the full stored wire plus is_current (true only for the highest version of
            its transport_request_id). An unmatched filter returns an empty items list.
        """
        if transport_status is not None and transport_status not in TRANSPORT_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"transport_status must be one of {', '.join(TRANSPORT_STATUSES)}",
                "transport_status",
            )
        if version is not None and (not _is_int(version) or version < 1):
            return _error("VALIDATION_ERROR", "version must be an integer of 1 or more", "version")
        state = self.config
        items = []
        for request_key in sorted(state.transport_request_versions):
            rows = sorted(state.transport_request_versions[request_key], key=lambda row: row.version)
            if not rows:
                continue
            current_version = rows[-1].version
            for row in rows:
                if transport_request_id is not None and row.transport_request_id != transport_request_id:
                    continue
                if sale_result_id is not None and row.sale_result_id != sale_result_id:
                    continue
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if buyer_id is not None and row.buyer_id != buyer_id:
                    continue
                if transport_status is not None and row.transport_status != transport_status:
                    continue
                if version is not None and row.version != version:
                    continue
                item = row.model_dump()
                item["is_current"] = row.version == current_version
                items.append(item)
        return {"items": items}

    @tool
    def import_delivery_confirmation(
        self,
        delivery_confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        transport_request_id: str,
        transport_request_version: int,
        sale_lot_id: str,
        animal_id: str,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        delivered_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        delivery_status: Literal["DELIVERED", "EXCEPTION", "VOID"],
        exception_code: Optional[str],
        driver_id: str,
        trailer_id: str,
        head_count_delivered: int,
    ) -> dict:
        """Receive one PrairieHaul delivery-confirmation wire version and keep it verbatim.

        The cited transport_request_id and transport_request_version must be stored, and sale_lot_id
        and animal_id must match that cited version. pickup_at must fall between the cited request's
        requested_at and the console clock, and delivered_at (when present) between pickup_at and the
        console clock. DELIVERED requires a delivered_at and no exception_code; EXCEPTION requires a
        null delivered_at and an exception_code; VOID requires a null delivered_at. Custody
        discrepancies are surfaced, never applied to sale results, settlement or eligibility.

        Args:
            delivery_confirmation_id: Exact confirmation business identifier.
            version: Version 1 or later; the highest version is current.
            supersedes_version: Null on version 1; otherwise the immediate predecessor version.
            transport_request_id: Exact cited transport request identifier.
            transport_request_version: Exact cited transport request version, 1 or later.
            sale_lot_id: Lot identifier; must match the cited transport request version.
            animal_id: Animal identifier; must match the cited transport request version.
            pickup_at: ISO 8601 pickup instant, not before the request's requested_at.
            delivered_at: ISO 8601 delivery instant; null for EXCEPTION or VOID.
            delivery_status: DELIVERED, EXCEPTION or VOID.
            exception_code: Null for DELIVERED, non-null for EXCEPTION, preserved as supplied for VOID.
            driver_id: Hauler driver identifier.
            trailer_id: Hauler trailer identifier.
            head_count_delivered: Non-negative integer head count delivered.

        Returns:
            The stored wire plus is_current, matches_current_transport_version and discrepancy_flags
            (HEAD_COUNT_MISMATCH, DELIVERY_EXCEPTION, DELIVERY_VOID, STALE_TRANSPORT_VERSION,
            CANCELLED_TRANSPORT_REQUEST), or a DUPLICATE_IMPORT / VERSION_CONFLICT error with no write.
        """
        text_fields = (
            ("delivery_confirmation_id", delivery_confirmation_id),
            ("transport_request_id", transport_request_id),
            ("sale_lot_id", sale_lot_id),
            ("animal_id", animal_id),
            ("driver_id", driver_id),
            ("trailer_id", trailer_id),
            ("pickup_at", pickup_at),
        )
        for name, value in text_fields:
            if not _is_text(value):
                return _error("VALIDATION_ERROR", f"{name} must be a non-empty string", name)
        for name, value in (
            ("version", version),
            ("transport_request_version", transport_request_version),
        ):
            if not _is_int(value) or value < 1:
                return _error("VALIDATION_ERROR", f"{name} must be an integer of 1 or more", name)
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error(
                "VALIDATION_ERROR", "supersedes_version must be null or an integer of 1 or more", "supersedes_version"
            )
        if version == 1 and supersedes_version is not None:
            return _error(
                "VALIDATION_ERROR", "supersedes_version must be null on version 1", "supersedes_version"
            )
        if version > 1 and supersedes_version != version - 1:
            return _error(
                "VALIDATION_ERROR",
                f"version {version} must name supersedes_version {version - 1}; received {supersedes_version!r}",
                "supersedes_version",
            )
        if delivery_status not in DELIVERY_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"delivery_status must be one of {', '.join(DELIVERY_STATUSES)}; received {delivery_status!r}",
                "delivery_status",
            )
        if not _is_int(head_count_delivered) or head_count_delivered < 0:
            return _error(
                "VALIDATION_ERROR",
                "head_count_delivered must be a non-negative integer",
                "head_count_delivered",
            )
        if delivery_status == "DELIVERED":
            if not _is_text(delivered_at):
                return _error(
                    "VALIDATION_ERROR", "delivered_at is required when delivery_status is DELIVERED", "delivered_at"
                )
            if exception_code is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "exception_code must be null when delivery_status is DELIVERED",
                    "exception_code",
                )
        elif delivery_status == "EXCEPTION":
            if delivered_at is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "delivered_at must be null when delivery_status is EXCEPTION",
                    "delivered_at",
                )
            if not _is_text(exception_code):
                return _error(
                    "VALIDATION_ERROR",
                    "exception_code is required when delivery_status is EXCEPTION",
                    "exception_code",
                )
        else:
            if delivered_at is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "delivered_at must be null when delivery_status is VOID",
                    "delivered_at",
                )

        state = self.config
        request_rows = state.transport_request_versions.get(transport_request_id) or []
        cited = next((row for row in request_rows if row.version == transport_request_version), None)
        if cited is None:
            return _error(
                "NOT_FOUND",
                f"no stored transport request {transport_request_id} version {transport_request_version}; "
                "the confirmation must cite a version this console exported",
                "transport_request_version",
            )
        if cited.sale_lot_id != sale_lot_id:
            return _error(
                "VALIDATION_ERROR",
                f"transport request {transport_request_id} version {transport_request_version} names lot "
                f"{cited.sale_lot_id}; received {sale_lot_id!r}",
                "sale_lot_id",
            )
        if cited.animal_id != animal_id:
            return _error(
                "VALIDATION_ERROR",
                f"transport request {transport_request_id} version {transport_request_version} names animal "
                f"{cited.animal_id}; received {animal_id!r}",
                "animal_id",
            )
        try:
            pickup_dt = _parse_instant(pickup_at, "pickup_at")
        except ValueError as exc:
            return _error("VALIDATION_ERROR", str(exc), "pickup_at")
        try:
            requested_dt = _parse_instant(cited.requested_at, "requested_at")
        except ValueError:
            requested_dt = None
        now_dt = _now_dt(state)
        if requested_dt is not None and pickup_dt < requested_dt:
            return _error(
                "VALIDATION_ERROR",
                f"pickup_at {pickup_at} is earlier than the cited request's requested_at {cited.requested_at}",
                "pickup_at",
            )
        if now_dt is not None and pickup_dt > now_dt:
            return _error(
                "VALIDATION_ERROR",
                f"pickup_at {pickup_at} is later than the console current_time {state.current_time}",
                "pickup_at",
            )
        delivered_dt = None
        if delivered_at is not None:
            try:
                delivered_dt = _parse_instant(delivered_at, "delivered_at")
            except ValueError as exc:
                return _error("VALIDATION_ERROR", str(exc), "delivered_at")
            if delivered_dt < pickup_dt:
                return _error(
                    "VALIDATION_ERROR",
                    f"delivered_at {delivered_at} is earlier than pickup_at {pickup_at}",
                    "delivered_at",
                )
            if now_dt is not None and delivered_dt > now_dt:
                return _error(
                    "VALIDATION_ERROR",
                    f"delivered_at {delivered_at} is later than the console current_time {state.current_time}",
                    "delivered_at",
                )

        candidate_wire = {
            "delivery_confirmation_id": delivery_confirmation_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "transport_request_id": transport_request_id,
            "transport_request_version": transport_request_version,
            "sale_lot_id": sale_lot_id,
            "animal_id": animal_id,
            "pickup_at": pickup_at,
            "delivered_at": delivered_at,
            "delivery_status": delivery_status,
            "exception_code": exception_code,
            "driver_id": driver_id,
            "trailer_id": trailer_id,
            "head_count_delivered": head_count_delivered,
        }
        try:
            record = DeliveryConfirmationVersion(**candidate_wire)
        except Exception as exc:
            return _error("VALIDATION_ERROR", f"delivery confirmation wire is invalid: {exc}", "version")

        for row in state.delivery_confirmations.get(delivery_confirmation_id, []):
            if row.version != version:
                continue
            if _wire_equal(row.model_dump(), candidate_wire):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"delivery confirmation {delivery_confirmation_id} version {version} was already imported",
                    "version",
                )
            return _error(
                "VERSION_CONFLICT",
                f"delivery confirmation {delivery_confirmation_id} version {version} is already stored with "
                "different values; the stored wire is not overwritten, ask PrairieHaul for a later version",
                "version",
            )

        new_state = self.config.model_copy(deep=True)
        rows = new_state.delivery_confirmations.setdefault(delivery_confirmation_id, [])
        rows.append(record)
        rows.sort(key=lambda row: row.version)
        err = self._commit(new_state)
        if err:
            return err
        out = record.model_dump()
        out["is_current"] = max(row.version for row in rows) == version
        out["matches_current_transport_version"] = _matches_current_transport(self.config, record)
        out["discrepancy_flags"] = _delivery_flags(self.config, record)
        return out

    @tool
    def list_delivery_confirmations(
        self,
        delivery_confirmation_id: Optional[str] = None,
        transport_request_id: Optional[str] = None,
        sale_lot_id: Optional[str] = None,
        delivery_status: Optional[Literal["DELIVERED", "EXCEPTION", "VOID"]] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read back delivery-confirmation versions with every wire value, currentness and discrepancies.

        Args:
            delivery_confirmation_id: Optional exact confirmation identifier filter.
            transport_request_id: Optional exact cited transport request identifier filter.
            sale_lot_id: Optional exact lot identifier filter.
            delivery_status: Optional filter, one of DELIVERED, EXCEPTION, VOID.
            version: Optional exact version number filter.

        Returns:
            items, each with the full stored wire plus is_current, matches_current_transport_version and
            discrepancy_flags computed from the cited transport request version. An unmatched filter
            returns an empty items list.
        """
        if delivery_status is not None and delivery_status not in DELIVERY_STATUSES:
            return _error(
                "VALIDATION_ERROR",
                f"delivery_status must be one of {', '.join(DELIVERY_STATUSES)}",
                "delivery_status",
            )
        if version is not None and (not _is_int(version) or version < 1):
            return _error("VALIDATION_ERROR", "version must be an integer of 1 or more", "version")
        state = self.config
        items = []
        for confirmation_key in sorted(state.delivery_confirmations):
            rows = sorted(state.delivery_confirmations[confirmation_key], key=lambda row: row.version)
            if not rows:
                continue
            current_version = rows[-1].version
            for row in rows:
                if (
                    delivery_confirmation_id is not None
                    and row.delivery_confirmation_id != delivery_confirmation_id
                ):
                    continue
                if transport_request_id is not None and row.transport_request_id != transport_request_id:
                    continue
                if sale_lot_id is not None and row.sale_lot_id != sale_lot_id:
                    continue
                if delivery_status is not None and row.delivery_status != delivery_status:
                    continue
                if version is not None and row.version != version:
                    continue
                item = row.model_dump()
                item["is_current"] = row.version == current_version
                item["matches_current_transport_version"] = _matches_current_transport(state, row)
                item["discrepancy_flags"] = _delivery_flags(state, row)
                items.append(item)
        return {"items": items}

    # ----------------------------------------------------------------------------------
    # reference data
    # ----------------------------------------------------------------------------------
    @tool
    def list_reference_data(self) -> dict:
        """List the shared static reference values this console validates against.

        Returns the fair, site, location, division, currency and IANA time-zone records that ship
        with the environment, including the LOCATION codes accepted by export_transport_request.
        Species are not included because the sale-eligibility wire does not carry species.

        Returns:
            fair and site objects, locations and divisions lists of code/label pairs, the USD currency
            code and the America/Chicago time zone. Reading changes no state.
        """
        records = self.config.reference_records

        def first_of(kind: str):
            for code in sorted(records):
                record = records[code]
                if record.kind == kind:
                    return {"code": record.code, "label": record.label}
            return None

        def all_of(kind: str) -> List[dict]:
            return [
                {"code": records[code].code, "label": records[code].label}
                for code in sorted(records)
                if records[code].kind == kind
            ]

        currency = first_of("CURRENCY")
        timezone_record = first_of("TIMEZONE")
        return {
            "fair": first_of("FAIR"),
            "site": first_of("SITE"),
            "locations": all_of("LOCATION"),
            "divisions": all_of("DIVISION"),
            "currency": currency["code"] if currency else None,
            "time_zone": timezone_record["code"] if timezone_record else None,
        }


TOOL_CLASS = HeartlandLivestockAuction
