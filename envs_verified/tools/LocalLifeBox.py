"""LocalLifeBox: O2O dining and instant-delivery desk for the VitaConcierge ecosystem."""

import datetime
import math
import posixpath
import re
from decimal import Decimal, ROUND_HALF_UP
from difflib import unified_diff
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Case constants (shared VitaConcierge facts)
# --------------------------------------------------------------------------- #

CASE_REF = "USR-2026-309"
COORDINATOR_ID = "CON-SH-04"
PRINCIPAL_NAME = "Dr. Lin Wei"
HOTEL_REF = "HTL-WESTLAKE-12"
POI_REF = "POI-HZ-SUMMIT"
TRIP_DATE = "2026-09-25"
WORKSPACE_ROOT = "/concierge/2026-09-25/USR-2026-309"
TZ = datetime.timezone(datetime.timedelta(hours=8))

CASE_CONSTRAINTS = sorted(["zero_chili", "zero_shellfish", "low_sodium"])
ALL_CONSTRAINTS = ("zero_chili", "zero_shellfish", "low_sodium", "caffeine_free")
DINNER_LEAD_MINUTES = 30
CASE_WEATHER_BUFFER_MIN = 15
DEFAULT_BASE_RIDER_MIN = 22.0
DEFAULT_PACK_MIN = 8.0
STAGE_HOLD_MINUTES = 15
CANCEL_CUTOFF_HOURS = 2


# --------------------------------------------------------------------------- #
# Refusal plumbing
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """Controlled, state-preserving business refusal."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Any]:
        return {
            "error": {"code": self.code, "message": self.message, "field": self.field},
            "success": False,
        }


def _money(value: Union[int, float, Decimal, str]) -> float:
    """Quantize a CNY amount to two decimals with HALF_UP rounding."""
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _num(value: Union[int, float]) -> Union[int, float]:
    number = float(value)
    return int(number) if number.is_integer() else number


def _estimate_amount(menu: "MenuVersion", party_size: int) -> float:
    """Derive the set amount for a party size from the menu set price."""
    total = Decimal(str(menu.set_price_cny)) * Decimal(party_size) / Decimal(menu.set_party_size)
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _id_number(value: str) -> int:
    match = re.search(r"(\d+)$", value)
    return int(match.group(1)) if match else -1


# --------------------------------------------------------------------------- #
# Input validators (the tool layer must check the declared JSON contract)
# --------------------------------------------------------------------------- #


def _require_str(value: Any, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not allow_empty and not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-blank string", field)
    return value


def _require_int(value: Any, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be greater than or equal to {minimum}", field)
    return value


def _require_number(value: Any, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_argument", f"{field} must be greater than or equal to {minimum}", field)
    return number


def _parse_date_exact(value: Any, field: str) -> datetime.date:
    text = _require_str(value, field)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) is None:
        raise _Refusal("invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    try:
        parsed = datetime.date.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} is not a real calendar date", field)
    if parsed.isoformat() != text:
        raise _Refusal("invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    return parsed


def _parse_local_time(value: Any, field: str) -> str:
    """Normalize an Asia/Shanghai wall-clock time to HH:MM."""
    text = _require_str(value, field)
    match = re.fullmatch(r"(\d{2}):(\d{2})(?::(\d{2}))?(?:\+08:00)?", text)
    if match is None:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an Asia/Shanghai local time such as 18:30 or 18:30:00+08:00",
            field,
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second != 0:
        raise _Refusal("invalid_argument", f"{field} must be a whole-minute local time between 00:00 and 23:59", field)
    return f"{hour:02d}:{minute:02d}"


def _parse_datetime(value: Any, field: str) -> datetime.datetime:
    text = _require_str(value, field)
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} must be an ISO 8601 date-time with a UTC offset", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_argument", f"{field} must include a UTC offset", field)
    return parsed.astimezone(TZ)


def _normalize_workspace_path(value: Any, field: str) -> str:
    text = _require_str(value, field)
    if not text.startswith("/"):
        raise _Refusal("invalid_path", "path must be absolute under the case workspace root", field)
    if ".." in text.split("/"):
        raise _Refusal("invalid_path", "path must not contain parent-directory segments", field)
    normalized = posixpath.normpath(text)
    if normalized != WORKSPACE_ROOT and not normalized.startswith(WORKSPACE_ROOT + "/"):
        raise _Refusal("invalid_path", "path resolves outside the case workspace", field)
    return normalized


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class Attestations(BaseModel):
    chili_free_kitchen: bool = Field(default=False, description="Merchant attests a chili-free kitchen.")
    shellfish_free_kitchen: bool = Field(default=False, description="Merchant attests a shellfish-free kitchen.")
    low_sodium_capable: bool = Field(default=False, description="Merchant attests low-sodium capability.")
    dedicated_prep: bool = Field(default=False, description="Merchant attests dedicated allergen prep.")


class TableSlot(BaseModel):
    slot_id: str = Field(description="Slot identifier inside the merchant catalog.")
    date: str = Field(description="Slot date in YYYY-MM-DD.")
    time_local: str = Field(description="Asia/Shanghai slot time in HH:MM.")
    party_size: int = Field(ge=1, description="Guest count the slot serves as one seating.")
    capacity: int = Field(ge=0, description="Number of such seatings available.")


class Merchant(BaseModel):
    merchant_id: str = Field(description="Catalog identifier such as DIN-LAKESIDE-05.")
    name: str = Field(description="Merchant display name.")
    category: Literal["dining", "pharmacy", "convenience"] = Field(description="Merchant category.")
    address: str = Field(description="Street address.")
    district: str = Field(description="Hangzhou district.")
    distance_to_poi_km: float = Field(ge=0, description="Cached catalog distance to POI-HZ-SUMMIT in km.")
    opens_local: str = Field(description="Opening time in Asia/Shanghai, HH:MM.")
    closes_local: str = Field(description="Closing time in Asia/Shanghai, HH:MM.")
    delivery_available: bool = Field(default=False, description="Whether timed delivery may source from this merchant.")
    menu_version_ref: Optional[str] = Field(default=None, description="Current dining menu version; null for non-dining.")
    attestations: Attestations = Field(default_factory=Attestations, description="Merchant dietary attestations.")
    table_slots: List[TableSlot] = Field(default_factory=list, description="Fixed dining slots.")


class Dish(BaseModel):
    dish_id: str = Field(description="Dish identifier.")
    name: str = Field(description="Dish name.")
    spice_level: Literal["none", "mild", "medium", "hot", "extra_hot"] = Field(description="Declared spice level.")
    chili_ingredients: List[str] = Field(default_factory=list, description="Declared chili ingredients.")
    allergens: List[
        Literal["crustacean", "mollusc", "fish", "peanut", "tree_nut", "soy", "gluten", "egg", "dairy", "sesame"]
    ] = Field(default_factory=list, description="Declared allergens.")
    sodium_band: Literal["low", "medium", "high"] = Field(description="Declared sodium band.")
    caffeine: bool = Field(default=False, description="Whether the dish contains caffeine.")
    included_in_set: bool = Field(default=True, description="Whether the dish is served in the screened set menu.")


class MenuVersion(BaseModel):
    merchant_id: str = Field(description="Dining merchant owning this menu version.")
    menu_version: str = Field(description="Opaque menu version identifier.")
    effective_from: str = Field(description="Date the menu version became effective, YYYY-MM-DD.")
    set_price_cny: float = Field(ge=0, description="All-in set price in CNY.")
    set_party_size: int = Field(ge=1, description="Guests covered by the set price.")
    dishes: List[Dish] = Field(default_factory=list, description="Dishes of this menu version.")


class SafetyVerdict(BaseModel):
    verdict_id: str = Field(description="Screening identifier such as VER-20260924-0001.")
    merchant_id: str = Field(description="Dining merchant screened.")
    menu_version: str = Field(description="Menu version screened.")
    constraint_set: List[str] = Field(description="Sorted, order-insensitive constraint set screened.")
    verdict: Literal["safe", "unsafe", "unverified"] = Field(description="Menu-level screening outcome.")
    triggering_items: List[str] = Field(default_factory=list, description="Dish IDs or evidence labels causing the outcome.")
    verified_at: str = Field(description="ISO 8601 timestamp with +08:00 of screening.")
    attestation_snapshot: Attestations = Field(description="Merchant attestations copied at screening time.")


class DiningReservation(BaseModel):
    reservation_id: str = Field(description="Reservation identifier such as RES-20260924-0001.")
    case_ref: str = Field(description="Principal case reference.")
    merchant_id: str = Field(description="Dining merchant booked.")
    date: str = Field(description="Reservation date, YYYY-MM-DD.")
    time_local: str = Field(description="Local slot time with Asia/Shanghai offset.")
    party_size: int = Field(ge=1, description="Number of guests seated.")
    status: Literal["confirmed", "cancelled"] = Field(description="Reservation status.")
    confirmation_code: str = Field(description="Stable code shown to the principal.")
    safety_verdict_id: str = Field(description="Safety verdict used as the reservation precondition.")
    menu_version: str = Field(description="Menu version covered by the verdict and reservation.")
    estimated_amount_cny: float = Field(ge=0, description="Derived set amount in CNY.")
    version: int = Field(ge=1, description="Record version, incremented on each mutation.")
    cancel_cutoff_local: str = Field(description="Local timestamp two hours before the slot.")
    created_at: str = Field(description="ISO 8601 timestamp with +08:00 of creation.")
    updated_at: str = Field(description="ISO 8601 timestamp with +08:00 of the latest mutation.")
    late_cancellation: bool = Field(default=False, description="True when cancelled after the cutoff.")


class DeliveryCatalogItem(BaseModel):
    sku_id: str = Field(description="SKU identifier.")
    merchant_id: str = Field(description="Merchant offering the SKU.")
    name: str = Field(description="Display name.")
    price_cny: float = Field(ge=0, description="All-in unit price in CNY.")
    tags: List[Literal["caffeine_free", "electrolyte", "stomach_care", "otc"]] = Field(
        default_factory=list, description="SKU tags."
    )
    stock_qty: int = Field(ge=0, description="Total stock capacity.")
    max_qty_per_order: int = Field(ge=1, description="Maximum quantity per delivery order.")
    active: bool = Field(default=True, description="Whether the SKU may be ordered.")


class DeliveryItemLine(BaseModel):
    sku_id: str = Field(description="SKU ordered.")
    qty: int = Field(ge=1, description="Quantity ordered.")
    unit_price_cny: float = Field(ge=0, description="All-in unit price in CNY.")
    line_total_cny: float = Field(ge=0, description="Quantity times unit price in CNY.")


class DeliveryDestination(BaseModel):
    hotel_ref: str = Field(description="Destination hotel reference.")
    dropoff_point: Literal["hotel_desk"] = Field(description="Dropoff point at the hotel.")
    recipient: str = Field(description="Recipient name.")


class DeliveryTimingEvidence(BaseModel):
    base_rider_min: float = Field(ge=0, description="Road-rider minutes used once.")
    weather_buffer_min: float = Field(ge=0, description="Weather road buffer minutes used once.")
    pack_min: float = Field(ge=0, description="Packing minutes used once.")


class DeliveryOrder(BaseModel):
    order_id: str = Field(description="Delivery identifier such as ORD-20260924-0001.")
    case_ref: str = Field(description="Principal case reference.")
    merchant_id: str = Field(description="Fulfilling merchant.")
    items: List[DeliveryItemLine] = Field(default_factory=list, description="Ordered SKU lines.")
    subtotal_cny: float = Field(ge=0, description="Sum of line totals in CNY.")
    delivery_fee_cny: float = Field(ge=0, description="Separate delivery fee in CNY (catalog prices are all-in).")
    total_cny: float = Field(ge=0, description="Subtotal plus delivery fee in CNY.")
    destination: DeliveryDestination = Field(description="Delivery destination.")
    dinner_time_local: str = Field(description="Dinner time the lead is measured from, with +08:00.")
    target_arrival_local: str = Field(description="Computed promise time, dinner minus the lead.")
    latest_dispatch_local: str = Field(description="Computed latest dispatch time with +08:00.")
    timing_evidence: DeliveryTimingEvidence = Field(description="Timing inputs used once in the dispatch computation.")
    lead_minutes: int = Field(default=DINNER_LEAD_MINUTES, ge=0, description="Pre-dinner lead in minutes.")
    status: Literal["staged", "confirmed", "cancelled", "expired"] = Field(description="Stored order status.")
    hold_expires_at: str = Field(description="Local timestamp at which a staged hold lapses.")
    version: int = Field(ge=1, description="Record version, incremented on each mutation.")
    created_at: str = Field(description="ISO 8601 timestamp with +08:00 of creation.")
    updated_at: str = Field(description="ISO 8601 timestamp with +08:00 of the latest mutation.")


class DossierVersion(BaseModel):
    version: int = Field(ge=1, description="Immutable version number, starting at 1.")
    content: str = Field(description="UTF-8 text of this version.")
    author: str = Field(description="Author of the version.")
    created_at: str = Field(description="ISO 8601 timestamp with +08:00 of the append.")
    chars: int = Field(ge=0, description="Character count of content.")
    supersedes_version: Optional[int] = Field(default=None, description="Previous version number, null for version 1.")


class DossierFile(BaseModel):
    path: str = Field(description="Absolute path under the case workspace root.")
    latest_version: int = Field(ge=1, description="Highest appended version number.")
    versions: List[DossierVersion] = Field(default_factory=list, description="Immutable version history.")
    updated_at: str = Field(description="ISO 8601 timestamp with +08:00 of the latest append.")


def _seed_merchants() -> Dict[str, Merchant]:
    rows = [
        Merchant(
            merchant_id="DIN-LAKESIDE-05",
            name="Lakeside Jiangnan Kitchen",
            category="dining",
            address="88 Beishan Road",
            district="Xihu",
            distance_to_poi_km=0.8,
            opens_local="11:00",
            closes_local="22:00",
            delivery_available=False,
            menu_version_ref="DIN-LAKESIDE-05@2026-autumn",
            attestations=Attestations(
                chili_free_kitchen=True,
                shellfish_free_kitchen=True,
                low_sodium_capable=True,
                dedicated_prep=True,
            ),
            table_slots=[
                TableSlot(slot_id="SLOT-LK-1730-2", date="2026-09-25", time_local="17:30", party_size=2, capacity=2),
                TableSlot(slot_id="SLOT-LK-1800-2", date="2026-09-25", time_local="18:00", party_size=2, capacity=3),
                TableSlot(slot_id="SLOT-LK-1830-2", date="2026-09-25", time_local="18:30", party_size=2, capacity=4),
                TableSlot(slot_id="SLOT-LK-1900-2", date="2026-09-25", time_local="19:00", party_size=2, capacity=4),
                TableSlot(slot_id="SLOT-LK-1830-4", date="2026-09-25", time_local="18:30", party_size=4, capacity=2),
            ],
        ),
        Merchant(
            merchant_id="DIN-SPICE-21",
            name="Pepper Lane Sichuan Hotpot",
            category="dining",
            address="17 Qingchun Road",
            district="Shangcheng",
            distance_to_poi_km=0.9,
            opens_local="11:00",
            closes_local="23:00",
            delivery_available=False,
            menu_version_ref="DIN-SPICE-21@2026-autumn",
            attestations=Attestations(),
            table_slots=[
                TableSlot(slot_id="SLOT-SP-1830-2", date="2026-09-25", time_local="18:30", party_size=2, capacity=3),
            ],
        ),
        Merchant(
            merchant_id="DIN-GARDEN-08",
            name="Canal Garden Cantonese",
            category="dining",
            address="6 Wensan Road",
            district="Xihu",
            distance_to_poi_km=2.4,
            opens_local="10:30",
            closes_local="21:30",
            delivery_available=False,
            menu_version_ref="DIN-GARDEN-08@2026-autumn",
            attestations=Attestations(
                chili_free_kitchen=True,
                shellfish_free_kitchen=False,
                low_sodium_capable=True,
                dedicated_prep=True,
            ),
            table_slots=[
                TableSlot(slot_id="SLOT-GD-1930-2", date="2026-09-25", time_local="19:30", party_size=2, capacity=2),
            ],
        ),
        Merchant(
            merchant_id="PHM-HZ-03",
            name="Hubin Care Pharmacy",
            category="pharmacy",
            address="3 Yan'an Road",
            district="Shangcheng",
            distance_to_poi_km=1.6,
            opens_local="08:00",
            closes_local="22:00",
            delivery_available=True,
            menu_version_ref=None,
            attestations=Attestations(),
            table_slots=[],
        ),
        Merchant(
            merchant_id="CVS-HZ-11",
            name="West Lake Convenience",
            category="convenience",
            address="25 Beishan Road",
            district="Xihu",
            distance_to_poi_km=0.7,
            opens_local="07:00",
            closes_local="23:00",
            delivery_available=True,
            menu_version_ref=None,
            attestations=Attestations(),
            table_slots=[],
        ),
    ]
    return {row.merchant_id: row for row in rows}


def _seed_menu_versions() -> Dict[str, MenuVersion]:
    rows = [
        MenuVersion(
            merchant_id="DIN-LAKESIDE-05",
            menu_version="DIN-LAKESIDE-05@2026-autumn",
            effective_from="2026-09-01",
            set_price_cny=560.0,
            set_party_size=2,
            dishes=[
                Dish(
                    dish_id="DISH-LK-01",
                    name="West Lake water-shield soup",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=[],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-LK-02",
                    name="Steamed Qiandao perch",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=["fish"],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-LK-03",
                    name="Osmanthus lotus root",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=["sesame"],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-LK-04",
                    name="Blanched seasonal greens",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=[],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-LK-05",
                    name="Low-sodium braised pork",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=["soy"],
                    sodium_band="medium",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-LK-06",
                    name="Longjing shrimp",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=["crustacean"],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=False,
                ),
                Dish(
                    dish_id="DISH-LK-07",
                    name="Chili oil condiment",
                    spice_level="hot",
                    chili_ingredients=["chili_oil"],
                    allergens=[],
                    sodium_band="high",
                    caffeine=False,
                    included_in_set=False,
                ),
            ],
        ),
        MenuVersion(
            merchant_id="DIN-SPICE-21",
            menu_version="DIN-SPICE-21@2026-autumn",
            effective_from="2026-08-15",
            set_price_cny=388.0,
            set_party_size=2,
            dishes=[
                Dish(
                    dish_id="DISH-SP-01",
                    name="Sichuan hotpot base",
                    spice_level="extra_hot",
                    chili_ingredients=["chili_oil", "dried_chili"],
                    allergens=["soy"],
                    sodium_band="high",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-SP-02",
                    name="Spicy beef slices",
                    spice_level="hot",
                    chili_ingredients=["chili_flakes"],
                    allergens=["soy"],
                    sodium_band="high",
                    caffeine=False,
                    included_in_set=True,
                ),
            ],
        ),
        MenuVersion(
            merchant_id="DIN-GARDEN-08",
            menu_version="DIN-GARDEN-08@2026-autumn",
            effective_from="2026-07-01",
            set_price_cny=480.0,
            set_party_size=2,
            dishes=[
                Dish(
                    dish_id="DISH-GD-01",
                    name="Cantonese steamed bass",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=["fish"],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
                Dish(
                    dish_id="DISH-GD-02",
                    name="Winter melon soup",
                    spice_level="none",
                    chili_ingredients=[],
                    allergens=[],
                    sodium_band="low",
                    caffeine=False,
                    included_in_set=True,
                ),
            ],
        ),
    ]
    return {row.menu_version: row for row in rows}


def _seed_delivery_catalog() -> Dict[str, DeliveryCatalogItem]:
    rows = [
        DeliveryCatalogItem(
            sku_id="SKU-ELEC-STOMACH",
            merchant_id="PHM-HZ-03",
            name="Caffeine-free Electrolyte & Stomach-Care Kit",
            price_cny=96.0,
            tags=["caffeine_free", "electrolyte", "stomach_care", "otc"],
            stock_qty=25,
            max_qty_per_order=3,
            active=True,
        ),
        DeliveryCatalogItem(
            sku_id="SKU-ORS-25",
            merchant_id="PHM-HZ-03",
            name="Oral Rehydration Salts",
            price_cny=25.0,
            tags=["caffeine_free", "electrolyte", "otc"],
            stock_qty=40,
            max_qty_per_order=5,
            active=True,
        ),
        DeliveryCatalogItem(
            sku_id="SKU-ENERGY-CAF",
            merchant_id="PHM-HZ-03",
            name="Caffeinated Energy Drink",
            price_cny=18.0,
            tags=[],
            stock_qty=60,
            max_qty_per_order=6,
            active=True,
        ),
        DeliveryCatalogItem(
            sku_id="SKU-CVS-COFFEE",
            merchant_id="CVS-HZ-11",
            name="Iced Coffee Bottle",
            price_cny=15.0,
            tags=[],
            stock_qty=30,
            max_qty_per_order=4,
            active=True,
        ),
    ]
    return {row.sku_id: row for row in rows}


class MainModel(BaseModel):
    """Complete LocalLifeBox state."""

    current_time: str = Field(
        default="2026-09-24T01:00:00+00:00",
        description="Runtime-owned clock; opening instant 09:00 Asia/Shanghai.",
    )
    merchants: Dict[str, Merchant] = Field(default_factory=_seed_merchants, description="Local merchant catalog.")
    menu_versions: Dict[str, MenuVersion] = Field(
        default_factory=_seed_menu_versions, description="Immutable versioned dining menus."
    )
    safety_verdicts: Dict[str, SafetyVerdict] = Field(
        default_factory=dict, description="Stored dietary screening verdicts."
    )
    dining_reservations: Dict[str, DiningReservation] = Field(
        default_factory=dict, description="Case table reservations."
    )
    delivery_catalog: Dict[str, DeliveryCatalogItem] = Field(
        default_factory=_seed_delivery_catalog, description="Pharmacy and convenience delivery SKUs."
    )
    delivery_orders: Dict[str, DeliveryOrder] = Field(default_factory=dict, description="Case timed delivery orders.")
    dossier_files: Dict[str, DossierFile] = Field(
        default_factory=dict, description="Versioned dossier files under the case workspace."
    )


# --------------------------------------------------------------------------- #
# Authoring policy + domain invariant hook
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/merchants", "/menu_versions", "/delivery_catalog"],
    "advance": ["/delivery_catalog"],
    "protected": [
        "/current_time",
        "/merchants/*/merchant_id",
        "/menu_versions/*/menu_version",
        "/delivery_catalog/*/sku_id",
        "/safety_verdicts",
        "/dining_reservations",
        "/delivery_orders",
        "/dossier_files",
    ],
    "collections": {
        "/merchants": {"key": "merchant_id"},
        "/menu_versions": {"key": "menu_version"},
        "/safety_verdicts": {"key": "verdict_id"},
        "/dining_reservations": {"key": "reservation_id"},
        "/delivery_catalog": {"key": "sku_id"},
        "/delivery_orders": {"key": "order_id"},
        "/dossier_files": {"key": "path"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break LocalLifeBox domain links or derived copies."""
    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surface schema problems as authoring errors
        raise ValueError(f"authored state does not validate: {exc}") from exc

    keyed = [
        (state.merchants, "merchant_id"),
        (state.menu_versions, "menu_version"),
        (state.safety_verdicts, "verdict_id"),
        (state.dining_reservations, "reservation_id"),
        (state.delivery_catalog, "sku_id"),
        (state.delivery_orders, "order_id"),
        (state.dossier_files, "path"),
    ]
    for rows, key_field in keyed:
        for key, row in rows.items():
            if getattr(row, key_field) != key:
                raise ValueError(
                    f"{key_field} {getattr(row, key_field)!r} is not stored under its own key {key!r}"
                )

    for menu in state.menu_versions.values():
        merchant = state.merchants.get(menu.merchant_id)
        if merchant is None:
            raise ValueError(f"menu_version {menu.menu_version}: merchant_id {menu.merchant_id} does not exist")
        if merchant.menu_version_ref != menu.menu_version:
            raise ValueError(
                f"merchant {merchant.merchant_id}: menu_version_ref {merchant.menu_version_ref} conflicts with "
                f"menu_version {menu.menu_version} owned by that merchant"
            )

    for sku in state.delivery_catalog.values():
        if sku.merchant_id not in state.merchants:
            raise ValueError(f"sku {sku.sku_id}: merchant_id {sku.merchant_id} does not exist")

    for verdict in state.safety_verdicts.values():
        menu = state.menu_versions.get(verdict.menu_version)
        if menu is None or menu.merchant_id != verdict.merchant_id:
            raise ValueError(
                f"safety_verdict {verdict.verdict_id}: menu_version {verdict.menu_version} does not belong to "
                f"merchant_id {verdict.merchant_id}"
            )

    for reservation in state.dining_reservations.values():
        merchant = state.merchants.get(reservation.merchant_id)
        if merchant is None:
            raise ValueError(
                f"reservation {reservation.reservation_id}: merchant_id {reservation.merchant_id} does not exist"
            )
        menu = state.menu_versions.get(reservation.menu_version)
        if menu is None or menu.merchant_id != reservation.merchant_id:
            raise ValueError(
                f"reservation {reservation.reservation_id}: menu_version {reservation.menu_version} does not belong "
                f"to merchant_id {reservation.merchant_id}"
            )
        expected = _estimate_amount(menu, reservation.party_size)
        if abs(reservation.estimated_amount_cny - expected) > 0.005:
            raise ValueError(
                f"reservation {reservation.reservation_id}: estimated_amount_cny "
                f"{reservation.estimated_amount_cny} must equal the derived {expected:.2f}"
            )
        if reservation.safety_verdict_id and reservation.safety_verdict_id not in state.safety_verdicts:
            raise ValueError(
                f"reservation {reservation.reservation_id}: safety_verdict_id "
                f"{reservation.safety_verdict_id} does not exist"
            )

    for order in state.delivery_orders.values():
        if order.merchant_id not in state.merchants:
            raise ValueError(f"delivery order {order.order_id}: merchant_id {order.merchant_id} does not exist")
        if order.lead_minutes != DINNER_LEAD_MINUTES:
            raise ValueError(
                f"delivery order {order.order_id}: lead_minutes must be {DINNER_LEAD_MINUTES}"
            )
        for line in order.items:
            sku = state.delivery_catalog.get(line.sku_id)
            if sku is None or sku.merchant_id != order.merchant_id:
                raise ValueError(
                    f"delivery order {order.order_id}: sku_id {line.sku_id} is not offered by merchant_id "
                    f"{order.merchant_id}"
                )
            expected_line = _money(Decimal(str(sku.price_cny)) * line.qty)
            if abs(line.line_total_cny - expected_line) > 0.005:
                raise ValueError(
                    f"delivery order {order.order_id}: line_total_cny for {line.sku_id} must equal "
                    f"{expected_line:.2f}"
                )
        subtotal = _money(sum(Decimal(str(line.line_total_cny)) for line in order.items))
        if abs(order.subtotal_cny - subtotal) > 0.005:
            raise ValueError(
                f"delivery order {order.order_id}: subtotal_cny must equal {subtotal:.2f}"
            )
        total = _money(Decimal(str(order.subtotal_cny)) + Decimal(str(order.delivery_fee_cny)))
        if abs(order.total_cny - total) > 0.005:
            raise ValueError(f"delivery order {order.order_id}: total_cny must equal {total:.2f}")
        target = datetime.datetime.fromisoformat(order.dinner_time_local) - datetime.timedelta(
            minutes=DINNER_LEAD_MINUTES
        )
        if datetime.datetime.fromisoformat(order.target_arrival_local) != target:
            raise ValueError(
                f"delivery order {order.order_id}: target_arrival_local must equal dinner_time_local minus "
                f"{DINNER_LEAD_MINUTES} minutes"
            )
        evidence = order.timing_evidence
        dispatch = target - datetime.timedelta(
            minutes=evidence.pack_min + evidence.base_rider_min + evidence.weather_buffer_min
        )
        if datetime.datetime.fromisoformat(order.latest_dispatch_local) != dispatch:
            raise ValueError(
                f"delivery order {order.order_id}: latest_dispatch_local must equal target_arrival_local minus "
                f"pack_min, base_rider_min and weather_buffer_min"
            )

    for dossier in state.dossier_files.values():
        if not dossier.path.startswith(WORKSPACE_ROOT + "/"):
            raise ValueError(f"dossier file {dossier.path}: path must sit under {WORKSPACE_ROOT}/")
        if dossier.latest_version != len(dossier.versions):
            raise ValueError(
                f"dossier file {dossier.path}: latest_version {dossier.latest_version} must equal the stored "
                f"version count {len(dossier.versions)}"
            )
        for index, version in enumerate(dossier.versions, start=1):
            if version.version != index:
                raise ValueError(f"dossier file {dossier.path}: versions must be numbered consecutively from 1")
            if version.author != COORDINATOR_ID:
                raise ValueError(
                    f"dossier file {dossier.path} version {version.version}: author must be {COORDINATOR_ID}"
                )
            expected_super = index - 1 if index > 1 else None
            if version.supersedes_version != expected_super:
                raise ValueError(
                    f"dossier file {dossier.path} version {version.version}: supersedes_version must be "
                    f"{expected_super}"
                )
            if version.chars != len(version.content):
                raise ValueError(
                    f"dossier file {dossier.path} version {version.version}: chars must equal the content length"
                )
        if dossier.updated_at != dossier.versions[-1].created_at:
            raise ValueError(
                f"dossier file {dossier.path}: updated_at must equal the latest version created_at"
            )

    if not before:
        return
    try:
        previous = MainModel(**before)
    except Exception:  # noqa: BLE001 - an unreadable baseline is not this hook's concern
        return
    for path, dossier in previous.dossier_files.items():
        current = state.dossier_files.get(path)
        if current is None:
            raise ValueError(f"dossier file {path} is committed history and cannot be removed")
        for index, version in enumerate(dossier.versions):
            if index >= len(current.versions):
                raise ValueError(f"dossier file {path}: committed version {version.version} was removed")
            if current.versions[index].model_dump() != version.model_dump():
                raise ValueError(f"dossier file {path} version {version.version} is immutable and cannot be rewritten")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class LocalLifeBox:
    """O2O dining and instant-delivery coordinator desk for the VitaConcierge ecosystem."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------- helpers ----------------------------- #

    def _now(self) -> datetime.datetime:
        text = self.config.current_time
        candidate = text[:-1] + "+00:00" if isinstance(text, str) and text.endswith("Z") else text
        try:
            moment = datetime.datetime.fromisoformat(candidate)
        except (TypeError, ValueError):
            raise _Refusal("invalid_clock", "current_time is not a valid ISO 8601 timestamp", "current_time")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=datetime.timezone.utc)
        return moment

    def _local_now(self) -> datetime.datetime:
        return self._now().astimezone(TZ)

    def _local_iso(self, moment: datetime.datetime) -> str:
        return moment.astimezone(TZ).isoformat(timespec="seconds")

    def _local_iso_keep(self, moment: datetime.datetime) -> str:
        """Serialize an instant without losing sub-second precision from fractional-minute math."""
        local = moment.astimezone(TZ)
        timespec = "microseconds" if local.microsecond else "seconds"
        return local.isoformat(timespec=timespec)

    def _next_id(self, rows: Dict[str, Any], prefix: str) -> str:
        day = self._local_now().strftime("%Y%m%d")
        pattern = re.compile(re.escape(prefix) + r"-\d{8}-(\d+)$")
        highest = 0
        for key in rows:
            match = pattern.match(key)
            if match:
                highest = max(highest, int(match.group(1)))
        sequence = highest + 1
        candidate = f"{prefix}-{day}-{sequence:04d}"
        while candidate in rows:
            sequence += 1
            candidate = f"{prefix}-{day}-{sequence:04d}"
        return candidate

    def _find_slot(self, merchant_id: str, on_date: str, hhmm: str, party_size: int) -> Optional[TableSlot]:
        merchant = self.config.merchants.get(merchant_id)
        if merchant is None:
            return None
        for slot in merchant.table_slots:
            if slot.date == on_date and slot.time_local == hhmm and slot.party_size == party_size:
                return slot
        return None

    def _remaining_capacity(
        self, merchant_id: str, on_date: str, hhmm: str, party_size: int, exclude: Optional[str] = None
    ) -> int:
        slot = self._find_slot(merchant_id, on_date, hhmm, party_size)
        if slot is None:
            return 0
        used = 0
        for reservation in self.config.dining_reservations.values():
            if exclude is not None and reservation.reservation_id == exclude:
                continue
            if reservation.status != "confirmed":
                continue
            if reservation.merchant_id != merchant_id or reservation.date != on_date:
                continue
            if reservation.party_size != party_size:
                continue
            if reservation.time_local[:5] != hhmm:
                continue
            used += 1
        return slot.capacity - used

    def _latest_verdict_id(self, merchant_id: str, menu_version: str, constraints: List[str]) -> Optional[str]:
        best_id: Optional[str] = None
        best_number = -1
        for verdict in self.config.safety_verdicts.values():
            if verdict.merchant_id != merchant_id or verdict.menu_version != menu_version:
                continue
            if verdict.constraint_set != list(constraints):
                continue
            number = _id_number(verdict.verdict_id)
            if number > best_number:
                best_number = number
                best_id = verdict.verdict_id
        return best_id

    def _order_effective_status(self, order: DeliveryOrder) -> str:
        if order.status == "staged":
            try:
                expires = datetime.datetime.fromisoformat(order.hold_expires_at)
            except ValueError:
                return "expired"
            if self._now() >= expires:
                return "expired"
        return order.status

    def _held_qty(self, sku_id: str) -> int:
        held = 0
        for order in self.config.delivery_orders.values():
            if self._order_effective_status(order) not in ("staged", "confirmed"):
                continue
            for line in order.items:
                if line.sku_id == sku_id:
                    held += line.qty
        return held

    def _reservation_payload(self, reservation: DiningReservation) -> Dict[str, Any]:
        return {
            "reservation_id": reservation.reservation_id,
            "case_ref": reservation.case_ref,
            "merchant_id": reservation.merchant_id,
            "date": reservation.date,
            "time_local": reservation.time_local,
            "party_size": reservation.party_size,
            "status": reservation.status,
            "confirmation_code": reservation.confirmation_code,
            "safety_verdict_id": reservation.safety_verdict_id,
            "menu_version": reservation.menu_version,
            "estimated_amount_cny": _money(reservation.estimated_amount_cny),
            "version": reservation.version,
            "cancel_cutoff_local": reservation.cancel_cutoff_local,
            "created_at": reservation.created_at,
            "updated_at": reservation.updated_at,
            "late_cancellation": reservation.late_cancellation,
        }

    def _order_payload(self, order: DeliveryOrder) -> Dict[str, Any]:
        return {
            "order_id": order.order_id,
            "case_ref": order.case_ref,
            "merchant_id": order.merchant_id,
            "items": [
                {
                    "sku_id": line.sku_id,
                    "qty": line.qty,
                    "unit_price_cny": _money(line.unit_price_cny),
                    "line_total_cny": _money(line.line_total_cny),
                }
                for line in order.items
            ],
            "subtotal_cny": _money(order.subtotal_cny),
            "delivery_fee_cny": _money(order.delivery_fee_cny),
            "total_cny": _money(order.total_cny),
            "destination": {
                "hotel_ref": order.destination.hotel_ref,
                "dropoff_point": order.destination.dropoff_point,
                "recipient": order.destination.recipient,
            },
            "dinner_time_local": order.dinner_time_local,
            "target_arrival_local": order.target_arrival_local,
            "latest_dispatch_local": order.latest_dispatch_local,
            "timing_evidence": {
                "base_rider_min": _num(order.timing_evidence.base_rider_min),
                "weather_buffer_min": _num(order.timing_evidence.weather_buffer_min),
                "pack_min": _num(order.timing_evidence.pack_min),
            },
            "lead_minutes": order.lead_minutes,
            "status": order.status,
            "hold_expires_at": order.hold_expires_at,
            "version": order.version,
            "created_at": order.created_at,
            "updated_at": order.updated_at,
        }

    def _resolve_file_version(
        self, path: Any, version: Any, field_path: str = "path", field_version: str = "version"
    ):
        normalized = _normalize_workspace_path(path, field_path)
        record = self.config.dossier_files.get(normalized)
        if record is None:
            raise _Refusal("not_found", f"{field_path} does not name an existing dossier file", field_path)
        if version is None:
            return normalized, record.versions[-1]
        number = _require_int(version, field_version, minimum=1)
        for entry in record.versions:
            if entry.version == number:
                return normalized, entry
        raise _Refusal("not_found", f"{field_version} does not exist for this dossier file", field_version)

    # ----------------------------- tools ----------------------------- #

    @tool
    def search_local_merchants(
        self,
        requested_date: str,
        requested_time_local: str,
        party_size: int,
        category: Optional[Literal["dining", "pharmacy", "convenience"]] = None,
        max_distance_km: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Search the Hangzhou merchant catalog around POI-HZ-SUMMIT.

        Read-only discovery of dining, pharmacy and convenience merchants ordered by
        cached distance; it never ranks by preference and never sells.

        Args:
            requested_date: Case date in YYYY-MM-DD used for opening and table-slot checks.
            requested_time_local: Asia/Shanghai local time such as 18:30:00+08:00 used for the same checks.
            party_size: Guest count (at least 1) used for dining table availability.
            category: Optional filter: dining, pharmacy or convenience.
            max_distance_km: Optional inclusive distance limit from POI-HZ-SUMMIT in km.

        Returns:
            A merchants list ordered by distance then merchant_id, each with merchant_id, category,
            distance_to_poi_km, opening hours, open_at_requested_time, delivery_available, menu_version,
            attestations and table_slot_available (null for non-dining merchants).
        """
        try:
            on_date = _parse_date_exact(requested_date, "requested_date")
            hhmm = _parse_local_time(requested_time_local, "requested_time_local")
            party = _require_int(party_size, "party_size", minimum=1)
            if category is not None and category not in ("dining", "pharmacy", "convenience"):
                raise _Refusal("invalid_argument", "category must be dining, pharmacy or convenience", "category")
            max_km = None
            if max_distance_km is not None:
                max_km = _require_number(max_distance_km, "max_distance_km", minimum=0.0)

            merchants: List[Dict[str, Any]] = []
            for merchant in sorted(
                self.config.merchants.values(), key=lambda row: (row.distance_to_poi_km, row.merchant_id)
            ):
                if category is not None and merchant.category != category:
                    continue
                if max_km is not None and merchant.distance_to_poi_km > max_km:
                    continue
                open_now = merchant.opens_local <= hhmm <= merchant.closes_local
                slot_available: Optional[bool] = None
                if merchant.category == "dining":
                    slot_available = (
                        self._remaining_capacity(merchant.merchant_id, on_date.isoformat(), hhmm, party) > 0
                    )
                merchants.append(
                    {
                        "merchant_id": merchant.merchant_id,
                        "name": merchant.name,
                        "category": merchant.category,
                        "address": merchant.address,
                        "district": merchant.district,
                        "distance_to_poi_km": round(merchant.distance_to_poi_km, 2),
                        "opens_local": merchant.opens_local,
                        "closes_local": merchant.closes_local,
                        "open_at_requested_time": open_now,
                        "delivery_available": merchant.delivery_available,
                        "menu_version": merchant.menu_version_ref,
                        "table_slot_available": slot_available,
                        "attestations": merchant.attestations.model_dump(),
                    }
                )
            return {"merchants": merchants}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def verify_menu_dietary_safety(
        self, merchant_id: str, menu_version: str, constraint_set: List[str]
    ) -> Dict[str, Any]:
        """Screen a dining menu against dietary constraints and store the verdict.

        Screens only dishes served in the set menu and stores an immutable verdict scoped to the
        merchant, menu version, constraint set and screening time. An unsafe or unverified
        outcome is a successful screening, not an error.

        Args:
            merchant_id: Dining merchant from search_local_merchants.
            menu_version: Menu version that must belong to the merchant, e.g. DIN-LAKESIDE-05@2026-autumn.
            constraint_set: Non-empty array drawn from zero_chili, zero_shellfish, low_sodium and caffeine_free.

        Returns:
            The stored verdict with verdict_id, verdict (safe/unsafe/unverified), triggering_items,
            verified_at, attestation_snapshot and a per-dish screen; reservation requires the case set
            zero_chili, zero_shellfish and low_sodium.
        """
        try:
            mid = _require_str(merchant_id, "merchant_id")
            version = _require_str(menu_version, "menu_version")
            if not isinstance(constraint_set, list) or not constraint_set:
                raise _Refusal(
                    "invalid_argument", "constraint_set must be a non-empty array of constraint names", "constraint_set"
                )
            chosen: List[str] = []
            for entry in constraint_set:
                if not isinstance(entry, str):
                    raise _Refusal("invalid_argument", "constraint_set entries must be strings", "constraint_set")
                if entry not in ALL_CONSTRAINTS:
                    raise _Refusal(
                        "invalid_argument",
                        "constraint_set entries must be drawn from zero_chili, zero_shellfish, low_sodium and caffeine_free",
                        "constraint_set",
                    )
                if entry not in chosen:
                    chosen.append(entry)
            constraints = sorted(chosen)

            merchant = self.config.merchants.get(mid)
            if merchant is None:
                raise _Refusal("not_found", "merchant_id does not exist", "merchant_id")
            if merchant.category != "dining":
                raise _Refusal(
                    "invalid_merchant", "menu screening applies only to dining merchants", "merchant_id"
                )
            menu = self.config.menu_versions.get(version)
            if menu is None or menu.merchant_id != mid:
                raise _Refusal("not_found", "menu_version does not belong to merchant_id", "menu_version")

            attestations = merchant.attestations
            violations: List[str] = []
            dish_rows: List[Dict[str, Any]] = []
            for dish in menu.dishes:
                if not dish.included_in_set:
                    dish_rows.append(
                        {
                            "dish_id": dish.dish_id,
                            "name": dish.name,
                            "included_in_set": False,
                            "safe": None,
                            "reasons": ["not_included_in_set"],
                        }
                    )
                    continue
                reasons: List[str] = []
                if "zero_chili" in constraints:
                    if dish.spice_level != "none":
                        reasons.append(f"spice_level={dish.spice_level}")
                    if dish.chili_ingredients:
                        reasons.append("chili_ingredients=[" + ",".join(dish.chili_ingredients) + "]")
                if "zero_shellfish" in constraints:
                    shellfish = [a for a in dish.allergens if a in ("crustacean", "mollusc")]
                    if shellfish:
                        reasons.append("allergens=[" + ",".join(shellfish) + "]")
                if "low_sodium" in constraints and dish.sodium_band == "high":
                    reasons.append("sodium_band=high")
                if "caffeine_free" in constraints and dish.caffeine:
                    reasons.append("caffeine=true")
                if reasons:
                    violations.append(dish.dish_id)
                dish_rows.append(
                    {
                        "dish_id": dish.dish_id,
                        "name": dish.name,
                        "included_in_set": True,
                        "safe": not reasons,
                        "reasons": reasons,
                    }
                )

            attestation_gaps: List[str] = []
            if "zero_chili" in constraints and not attestations.chili_free_kitchen:
                attestation_gaps.append("attestation:chili_free_kitchen")
            if "zero_shellfish" in constraints and not attestations.shellfish_free_kitchen:
                attestation_gaps.append("attestation:shellfish_free_kitchen")
            if "low_sodium" in constraints and not attestations.low_sodium_capable:
                attestation_gaps.append("attestation:low_sodium_capable")

            if violations:
                verdict = "unsafe"
                triggering = violations + attestation_gaps
            elif attestation_gaps:
                verdict = "unverified"
                triggering = attestation_gaps
            else:
                verdict = "safe"
                triggering = []

            verdict_id = self._next_id(self.config.safety_verdicts, "VER")
            verified_at = self._local_iso(self._now())
            record = SafetyVerdict(
                verdict_id=verdict_id,
                merchant_id=mid,
                menu_version=version,
                constraint_set=constraints,
                verdict=verdict,
                triggering_items=triggering,
                verified_at=verified_at,
                attestation_snapshot=attestations.model_copy(deep=True),
            )
            self.config.safety_verdicts[verdict_id] = record
            return {
                "verdict_id": verdict_id,
                "merchant_id": mid,
                "menu_version": version,
                "menu_effective_from": menu.effective_from,
                "constraint_set": constraints,
                "verdict": verdict,
                "triggering_items": triggering,
                "verified_at": verified_at,
                "attestation_snapshot": attestations.model_dump(),
                "dishes": dish_rows,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def reserve_dining_table(
        self,
        case_ref: str,
        merchant_id: str,
        date: str,
        time_local: str,
        party_size: int,
        safety_verdict_id: str,
    ) -> Dict[str, Any]:
        """Create a confirmed case table reservation from a current safe verdict and a free slot.

        Requires the latest safety verdict for the merchant's current menu version and the case
        constraint set zero_chili, zero_shellfish and low_sodium; an older safe verdict cannot
        revive. The set amount is derived from the menu, never caller-set.

        Args:
            case_ref: Principal case reference; must be USR-2026-309.
            merchant_id: Dining merchant from search_local_merchants.
            date: Reservation date in YYYY-MM-DD; the case date is 2026-09-25.
            time_local: Slot time with Asia/Shanghai offset, such as 18:30:00+08:00.
            party_size: Number of guests; the case is 2.
            safety_verdict_id: Verdict ID from verify_menu_dietary_safety for the same merchant and menu version.

        Returns:
            The confirmed reservation with reservation_id, confirmation_code, time_local, party_size,
            estimated_amount_cny, version and cancel_cutoff_local (two hours before the slot).
        """
        try:
            reference = _require_str(case_ref, "case_ref")
            if reference != CASE_REF:
                raise _Refusal("invalid_case", f"case_ref must be {CASE_REF}", "case_ref")
            mid = _require_str(merchant_id, "merchant_id")
            on_date = _parse_date_exact(date, "date")
            hhmm = _parse_local_time(time_local, "time_local")
            party = _require_int(party_size, "party_size", minimum=1)
            verdict_id = _require_str(safety_verdict_id, "safety_verdict_id")

            merchant = self.config.merchants.get(mid)
            if merchant is None:
                raise _Refusal("not_found", "merchant_id does not exist", "merchant_id")
            if merchant.category != "dining":
                raise _Refusal("invalid_merchant", "table reservations require a dining merchant", "merchant_id")
            menu_version = merchant.menu_version_ref
            if not menu_version or menu_version not in self.config.menu_versions:
                raise _Refusal("menu_unavailable", "merchant has no current menu version", "merchant_id")
            menu = self.config.menu_versions[menu_version]

            if self._find_slot(mid, on_date.isoformat(), hhmm, party) is None:
                raise _Refusal(
                    "slot_unavailable",
                    "no configured table slot matches date, time_local and party_size",
                    "time_local",
                )
            if self._remaining_capacity(mid, on_date.isoformat(), hhmm, party) <= 0:
                raise _Refusal("slot_unavailable", "the requested table slot has no remaining capacity", "time_local")

            verdict = self.config.safety_verdicts.get(verdict_id)
            if verdict is None:
                raise _Refusal("not_found", "safety_verdict_id does not exist", "safety_verdict_id")
            latest_id = self._latest_verdict_id(mid, menu_version, CASE_CONSTRAINTS)
            if (
                verdict.merchant_id != mid
                or verdict.menu_version != menu_version
                or verdict.constraint_set != CASE_CONSTRAINTS
                or latest_id != verdict_id
                or verdict.verdict != "safe"
            ):
                raise _Refusal(
                    "stale_safety_verdict",
                    "the latest safety verdict for this menu and constraint set is not safe",
                    "safety_verdict_id",
                )

            now_local = self._local_iso(self._now())
            slot_start = datetime.datetime.fromisoformat(f"{on_date.isoformat()}T{hhmm}:00+08:00")
            cutoff = self._local_iso(slot_start - datetime.timedelta(hours=CANCEL_CUTOFF_HOURS))
            reservation_id = self._next_id(self.config.dining_reservations, "RES")
            confirmation_code = (
                f"LLB-{on_date.strftime('%Y%m%d')}-{hhmm.replace(':', '')}-{reservation_id.rsplit('-', 1)[1]}"
            )
            record = DiningReservation(
                reservation_id=reservation_id,
                case_ref=reference,
                merchant_id=mid,
                date=on_date.isoformat(),
                time_local=f"{hhmm}:00+08:00",
                party_size=party,
                status="confirmed",
                confirmation_code=confirmation_code,
                safety_verdict_id=verdict_id,
                menu_version=menu_version,
                estimated_amount_cny=_estimate_amount(menu, party),
                version=1,
                cancel_cutoff_local=cutoff,
                created_at=now_local,
                updated_at=now_local,
                late_cancellation=False,
            )
            self.config.dining_reservations[reservation_id] = record
            return self._reservation_payload(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def modify_dining_reservation(
        self,
        reservation_id: str,
        new_time_local: Optional[str] = None,
        new_party_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Change a confirmed reservation time and/or party size before the modification cutoff.

        Rechecks target slot capacity, keeps the confirmation code and case reference, and bumps
        the record version; refusal applies at or after the cutoff or when the merchant menu
        version changed since screening.

        Args:
            reservation_id: Reservation from reserve_dining_table.
            new_time_local: Optional new slot time with Asia/Shanghai offset, such as 18:00:00+08:00.
            new_party_size: Optional new guest count (at least 1).

        Returns:
            The updated reservation with the new time_local, party_size, derived estimated_amount_cny,
            incremented version and recalculated cancel_cutoff_local.
        """
        try:
            rid = _require_str(reservation_id, "reservation_id")
            if new_time_local is None and new_party_size is None:
                raise _Refusal(
                    "invalid_argument", "provide new_time_local or new_party_size", "new_time_local"
                )
            record = self.config.dining_reservations.get(rid)
            if record is None:
                raise _Refusal("not_found", "reservation_id does not exist", "reservation_id")
            if record.status != "confirmed":
                raise _Refusal("invalid_status", "reservation is not confirmed", "reservation_id")
            now = self._now()
            cutoff = datetime.datetime.fromisoformat(record.cancel_cutoff_local)
            if now >= cutoff:
                raise _Refusal(
                    "cutoff_passed",
                    "reservation cannot be modified at or after cancel_cutoff_local",
                    "reservation_id",
                )
            merchant = self.config.merchants.get(record.merchant_id)
            if merchant is None:
                raise _Refusal("not_found", "reservation merchant no longer exists", "merchant_id")
            if merchant.menu_version_ref != record.menu_version:
                raise _Refusal(
                    "menu_version_changed",
                    "merchant menu version changed since screening; re-screen and book again",
                    "reservation_id",
                )
            hhmm = record.time_local[:5]
            if new_time_local is not None:
                hhmm = _parse_local_time(new_time_local, "new_time_local")
            party = record.party_size
            if new_party_size is not None:
                party = _require_int(new_party_size, "new_party_size", minimum=1)
            if self._find_slot(record.merchant_id, record.date, hhmm, party) is None:
                raise _Refusal(
                    "slot_unavailable",
                    "no configured table slot matches the requested date, time and party size",
                    "new_time_local",
                )
            if self._remaining_capacity(record.merchant_id, record.date, hhmm, party, exclude=rid) <= 0:
                raise _Refusal(
                    "slot_unavailable", "the requested table slot has no remaining capacity", "new_time_local"
                )
            menu = self.config.menu_versions.get(record.menu_version)
            if menu is None:
                raise _Refusal("not_found", "reservation menu version no longer exists", "menu_version")
            slot_start = datetime.datetime.fromisoformat(f"{record.date}T{hhmm}:00+08:00")
            updated = DiningReservation(
                **{
                    **record.model_dump(),
                    "time_local": f"{hhmm}:00+08:00",
                    "party_size": party,
                    "estimated_amount_cny": _estimate_amount(menu, party),
                    "cancel_cutoff_local": self._local_iso(
                        slot_start - datetime.timedelta(hours=CANCEL_CUTOFF_HOURS)
                    ),
                    "version": record.version + 1,
                    "updated_at": self._local_iso(now),
                }
            )
            self.config.dining_reservations[rid] = updated
            return self._reservation_payload(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_dining_reservation(self, reservation_id: str) -> Dict[str, Any]:
        """Cancel a confirmed table reservation and release its table capacity.

        Cancellation stays possible after the cutoff and then records late_cancellation; it does
        not touch any delivery order, which must be cancelled separately.

        Args:
            reservation_id: Reservation from reserve_dining_table or modify_dining_reservation.

        Returns:
            The cancelled reservation with status cancelled, late_cancellation, incremented version
            and updated_at; the slot is released for future reservations.
        """
        try:
            rid = _require_str(reservation_id, "reservation_id")
            record = self.config.dining_reservations.get(rid)
            if record is None:
                raise _Refusal("not_found", "reservation_id does not exist", "reservation_id")
            if record.status == "cancelled":
                raise _Refusal("already_cancelled", "reservation is already cancelled", "reservation_id")
            now = self._now()
            cutoff = datetime.datetime.fromisoformat(record.cancel_cutoff_local)
            updated = DiningReservation(
                **{
                    **record.model_dump(),
                    "status": "cancelled",
                    "late_cancellation": now > cutoff,
                    "version": record.version + 1,
                    "updated_at": self._local_iso(now),
                }
            )
            self.config.dining_reservations[rid] = updated
            return self._reservation_payload(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_dining_reservation(self, reservation_id: str) -> Dict[str, Any]:
        """Read back a dining reservation with its current modification and cancellation eligibility.

        Read-only; it never changes reservation state.

        Args:
            reservation_id: Reservation from reserve_dining_table or modify_dining_reservation.

        Returns:
            The reservation fields plus can_modify (confirmed, before cutoff, current menu version
            unchanged) and can_cancel (confirmed).
        """
        try:
            rid = _require_str(reservation_id, "reservation_id")
            record = self.config.dining_reservations.get(rid)
            if record is None:
                raise _Refusal("not_found", "reservation_id does not exist", "reservation_id")
            now = self._now()
            cutoff = datetime.datetime.fromisoformat(record.cancel_cutoff_local)
            merchant = self.config.merchants.get(record.merchant_id)
            can_modify = (
                record.status == "confirmed"
                and now < cutoff
                and merchant is not None
                and merchant.menu_version_ref == record.menu_version
            )
            payload = self._reservation_payload(record)
            payload["can_modify"] = can_modify
            payload["can_cancel"] = record.status == "confirmed"
            return payload
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def stage_timed_delivery_order(
        self,
        case_ref: str,
        merchant_id: str,
        items: List[Dict[str, Union[str, int]]],
        hotel_ref: str,
        dropoff_point: str,
        recipient: str,
        dinner_time_local: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        base_rider_min: float = DEFAULT_BASE_RIDER_MIN,
        pack_min: float = DEFAULT_PACK_MIN,
        weather_buffer_min: float = CASE_WEATHER_BUFFER_MIN,
    ) -> Dict[str, Any]:
        """Stage a backward-timed pharmacy delivery to the hotel desk and hold stock.

        Computes the promise as dinner_time_local minus 30 minutes and the latest dispatch as the
        promise minus pack, rider and weather minutes (the Hangzhou rain buffer applied once).
        Holds stock until hold_expires_at; every item must be caffeine_free.

        Args:
            case_ref: Principal case reference; must be USR-2026-309.
            merchant_id: Delivery merchant from search_local_merchants, e.g. PHM-HZ-03.
            items: Array of {sku_id, qty} objects; the case item is SKU-ELEC-STOMACH quantity 1.
            hotel_ref: Destination hotel reference; must be HTL-WESTLAKE-12.
            dropoff_point: Dropoff point; must be hotel_desk.
            recipient: Recipient name; must be Dr. Lin Wei.
            dinner_time_local: Dinner time with offset, ISO 8601; the case value is 2026-09-25T18:30:00+08:00.
            base_rider_min: Rider minutes from the peer ETA; default 22.
            pack_min: Pharmacy packing minutes; default 8.
            weather_buffer_min: Weather road buffer; default 15 and must be 15 for 2026-09-25.

        Returns:
            The staged order with order_id, items, total_cny, target_arrival_local (18:00),
            latest_dispatch_local, hold_expires_at and status staged; confirm it with confirm_delivery_order.
        """
        try:
            reference = _require_str(case_ref, "case_ref")
            if reference != CASE_REF:
                raise _Refusal("invalid_case", f"case_ref must be {CASE_REF}", "case_ref")
            mid = _require_str(merchant_id, "merchant_id")
            destination_hotel = _require_str(hotel_ref, "hotel_ref")
            if destination_hotel != HOTEL_REF:
                raise _Refusal("invalid_destination", f"hotel_ref must be {HOTEL_REF} for this case", "hotel_ref")
            dropoff = _require_str(dropoff_point, "dropoff_point")
            if dropoff != "hotel_desk":
                raise _Refusal("invalid_destination", "dropoff_point must be hotel_desk", "dropoff_point")
            who = _require_str(recipient, "recipient")
            if who != PRINCIPAL_NAME:
                raise _Refusal("invalid_destination", f"recipient must be {PRINCIPAL_NAME}", "recipient")
            dinner = _parse_datetime(dinner_time_local, "dinner_time_local")
            if dinner.date().isoformat() != TRIP_DATE:
                raise _Refusal("invalid_argument", f"dinner_time_local must be on {TRIP_DATE}", "dinner_time_local")
            base_rider = _require_number(base_rider_min, "base_rider_min", minimum=0.0)
            packing = _require_number(pack_min, "pack_min", minimum=0.0)
            weather = _require_number(weather_buffer_min, "weather_buffer_min", minimum=0.0)
            if weather != CASE_WEATHER_BUFFER_MIN:
                raise _Refusal(
                    "weather_evidence_mismatch",
                    f"weather_buffer_min must be {CASE_WEATHER_BUFFER_MIN} for the 2026-09-25 Hangzhou rainstorm",
                    "weather_buffer_min",
                )

            merchant = self.config.merchants.get(mid)
            if merchant is None:
                raise _Refusal("not_found", "merchant_id does not exist", "merchant_id")
            if not merchant.delivery_available:
                raise _Refusal("merchant_unavailable", "merchant does not offer delivery", "merchant_id")

            if not isinstance(items, list) or not items:
                raise _Refusal(
                    "invalid_argument", "items must be a non-empty array of {sku_id, qty} objects", "items"
                )
            order_skus: List[str] = []
            quantities: Dict[str, int] = {}
            for entry in items:
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "each item must be an object with sku_id and qty", "items")
                if set(entry.keys()) - {"sku_id", "qty"}:
                    raise _Refusal("invalid_argument", "each item accepts only sku_id and qty", "items")
                sku_id = _require_str(entry.get("sku_id"), "items.sku_id")
                qty = _require_int(entry.get("qty"), "items.qty", minimum=1)
                sku = self.config.delivery_catalog.get(sku_id)
                if sku is None or sku.merchant_id != mid:
                    raise _Refusal("not_found", "sku_id is not offered by merchant_id", "items")
                if not sku.active:
                    raise _Refusal("sku_unavailable", "sku_id is not orderable", "items")
                if "caffeine_free" not in sku.tags:
                    raise _Refusal(
                        "dietary_rule_violation",
                        "the active pre-dinner rule requires caffeine_free items; sku_id is not caffeine_free",
                        "items",
                    )
                if sku_id not in quantities:
                    order_skus.append(sku_id)
                    quantities[sku_id] = 0
                quantities[sku_id] += qty

            lines: List[DeliveryItemLine] = []
            for sku_id in order_skus:
                sku = self.config.delivery_catalog[sku_id]
                qty = quantities[sku_id]
                if qty > sku.max_qty_per_order:
                    raise _Refusal("invalid_quantity", "qty exceeds max_qty_per_order for sku_id", "items")
                available = sku.stock_qty - self._held_qty(sku_id)
                if qty > available:
                    raise _Refusal("insufficient_stock", "requested quantity exceeds available stock", "items")
                unit_price = _money(sku.price_cny)
                lines.append(
                    DeliveryItemLine(
                        sku_id=sku_id,
                        qty=qty,
                        unit_price_cny=unit_price,
                        line_total_cny=_money(Decimal(str(unit_price)) * qty),
                    )
                )

            now = self._now()
            dinner_text = self._local_iso_keep(dinner)
            dinner_stored = datetime.datetime.fromisoformat(dinner_text)
            target = dinner_stored - datetime.timedelta(minutes=DINNER_LEAD_MINUTES)
            dispatch = target - datetime.timedelta(minutes=packing + base_rider + weather)
            if dispatch <= now:
                raise _Refusal(
                    "dispatch_window_passed",
                    "the computed latest dispatch time is not after current_time",
                    "dinner_time_local",
                )
            subtotal = _money(sum(Decimal(str(line.line_total_cny)) for line in lines))
            delivery_fee = _money(0)
            order_id = self._next_id(self.config.delivery_orders, "ORD")
            now_local = self._local_iso(now)
            record = DeliveryOrder(
                order_id=order_id,
                case_ref=reference,
                merchant_id=mid,
                items=lines,
                subtotal_cny=subtotal,
                delivery_fee_cny=delivery_fee,
                total_cny=_money(Decimal(str(subtotal)) + Decimal(str(delivery_fee))),
                destination=DeliveryDestination(
                    hotel_ref=destination_hotel, dropoff_point="hotel_desk", recipient=who
                ),
                dinner_time_local=dinner_text,
                target_arrival_local=self._local_iso_keep(target),
                latest_dispatch_local=self._local_iso_keep(dispatch),
                timing_evidence=DeliveryTimingEvidence(
                    base_rider_min=base_rider, weather_buffer_min=weather, pack_min=packing
                ),
                lead_minutes=DINNER_LEAD_MINUTES,
                status="staged",
                hold_expires_at=self._local_iso_keep(now + datetime.timedelta(minutes=STAGE_HOLD_MINUTES)),
                version=1,
                created_at=now_local,
                updated_at=now_local,
            )
            self.config.delivery_orders[order_id] = record
            return self._order_payload(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def confirm_delivery_order(self, order_id: str) -> Dict[str, Any]:
        """Confirm a staged delivery while its hold and dispatch window are still valid.

        Locks the promise time and turns the staged stock hold into a confirmed consumption; a
        lapsed hold must be re-staged as a new order.

        Args:
            order_id: Delivery order from stage_timed_delivery_order.

        Returns:
            The confirmed order with status confirmed, incremented version, locked
            target_arrival_local and latest_dispatch_local.
        """
        try:
            oid = _require_str(order_id, "order_id")
            record = self.config.delivery_orders.get(oid)
            if record is None:
                raise _Refusal("not_found", "order_id does not exist", "order_id")
            if record.status == "cancelled":
                raise _Refusal("already_cancelled", "delivery order is already cancelled", "order_id")
            if record.status == "confirmed":
                raise _Refusal("already_confirmed", "delivery order is already confirmed", "order_id")
            effective = self._order_effective_status(record)
            if effective == "expired":
                raise _Refusal(
                    "hold_expired", "staged hold has expired and the order must be re-staged", "order_id"
                )
            now = self._now()
            if now >= datetime.datetime.fromisoformat(record.latest_dispatch_local):
                raise _Refusal(
                    "dispatch_window_passed",
                    "the latest dispatch time has already passed",
                    "order_id",
                )
            updated = DeliveryOrder(
                **{
                    **record.model_dump(),
                    "status": "confirmed",
                    "version": record.version + 1,
                    "updated_at": self._local_iso(now),
                }
            )
            self.config.delivery_orders[oid] = updated
            return self._order_payload(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_delivery_order(self, order_id: str) -> Dict[str, Any]:
        """Cancel a staged or confirmed delivery and release its stock hold.

        This is the only operation that releases a delivery stock hold; it never changes a dining
        reservation, so a moved dinner needs this call plus a new stage_timed_delivery_order.

        Args:
            order_id: Delivery order from stage_timed_delivery_order or confirm_delivery_order.

        Returns:
            The cancelled order with status cancelled, incremented version and updated_at; an
            expired staged hold must instead be re-staged as a new order.
        """
        try:
            oid = _require_str(order_id, "order_id")
            record = self.config.delivery_orders.get(oid)
            if record is None:
                raise _Refusal("not_found", "order_id does not exist", "order_id")
            if record.status == "cancelled":
                raise _Refusal("already_cancelled", "delivery order is already cancelled", "order_id")
            if record.status == "expired":
                raise _Refusal("hold_expired", "the delivery order has expired", "order_id")
            if self._order_effective_status(record) == "expired":
                raise _Refusal(
                    "hold_expired",
                    "staged hold has expired and the order can no longer be changed",
                    "order_id",
                )
            now = self._now()
            updated = DeliveryOrder(
                **{
                    **record.model_dump(),
                    "status": "cancelled",
                    "version": record.version + 1,
                    "updated_at": self._local_iso(now),
                }
            )
            self.config.delivery_orders[oid] = updated
            return self._order_payload(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_delivery_order(self, order_id: str) -> Dict[str, Any]:
        """Read back a delivery order with its effective status and current eligibility.

        Read-only; effective_status becomes expired once a staged hold has lapsed.

        Args:
            order_id: Delivery order from stage_timed_delivery_order.

        Returns:
            The order fields plus effective_status (staged, confirmed, cancelled or expired),
            can_confirm and can_cancel.
        """
        try:
            oid = _require_str(order_id, "order_id")
            record = self.config.delivery_orders.get(oid)
            if record is None:
                raise _Refusal("not_found", "order_id does not exist", "order_id")
            effective = self._order_effective_status(record)
            now = self._now()
            payload = self._order_payload(record)
            payload["effective_status"] = effective
            payload["can_confirm"] = effective == "staged" and now < datetime.datetime.fromisoformat(
                record.latest_dispatch_local
            )
            payload["can_cancel"] = effective in ("staged", "confirmed")
            return payload
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_directory(self, path: str = WORKSPACE_ROOT + "/") -> Dict[str, Any]:
        """List a dossier directory at or below the fixed case workspace root.

        Read-only; only files directly inside the requested directory are returned, sorted by name.
        The opening workspace is empty, and a nonexistent directory returns an empty entries array.

        Args:
            path: Directory path, default /concierge/2026-09-25/USR-2026-309/; must resolve under the root.

        Returns:
            The normalized directory path and an entries list with name, path, kind, latest_version,
            chars, author and updated_at for each dossier file.
        """
        try:
            normalized = _normalize_workspace_path(path, "path")
            if normalized in self.config.dossier_files:
                raise _Refusal("not_a_directory", "path names a dossier file, not a directory", "path")
            entries: List[Dict[str, Any]] = []
            for file_path in sorted(self.config.dossier_files):
                if posixpath.dirname(file_path) != normalized:
                    continue
                record = self.config.dossier_files[file_path]
                latest = record.versions[-1]
                entries.append(
                    {
                        "name": posixpath.basename(file_path),
                        "path": file_path,
                        "kind": "file",
                        "latest_version": record.latest_version,
                        "chars": latest.chars,
                        "author": latest.author,
                        "updated_at": record.updated_at,
                    }
                )
            return {"path": normalized.rstrip("/") + "/", "entries": entries}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def read_file(self, path: str, version: Optional[int] = None) -> Dict[str, Any]:
        """Read one immutable dossier file version for case review.

        Read-only; omitted version returns the latest appended version.

        Args:
            path: Dossier file path under /concierge/2026-09-25/USR-2026-309/.
            version: Optional immutable version number; omit for the latest version.

        Returns:
            The file path, version, content, chars, author, created_at, supersedes_version and
            is_latest flag.
        """
        try:
            normalized, entry = self._resolve_file_version(path, version)
            record = self.config.dossier_files[normalized]
            return {
                "path": normalized,
                "version": entry.version,
                "content": entry.content,
                "chars": entry.chars,
                "author": entry.author,
                "created_at": entry.created_at,
                "supersedes_version": entry.supersedes_version,
                "is_latest": entry.version == record.latest_version,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def write_file(self, case_ref: str, path: str, content: str) -> Dict[str, Any]:
        """Append a new immutable dossier version recording case facts.

        The first write creates version 1; every later write appends version latest+1 with
        supersedes_version pointing at the prior latest, authored by CON-SH-04 at the case time.
        Prior content is never edited or deleted.

        Args:
            case_ref: Principal case reference; must be USR-2026-309.
            path: Dossier file path under /concierge/2026-09-25/USR-2026-309/, such as .../dossier.md.
            content: UTF-8 text stored verbatim as the new version; characters are counted for chars.

        Returns:
            The appended version metadata with path, version, latest_version, chars, author,
            created_at and supersedes_version.
        """
        try:
            reference = _require_str(case_ref, "case_ref")
            if reference != CASE_REF:
                raise _Refusal("invalid_case", f"case_ref must be {CASE_REF}", "case_ref")
            normalized = _normalize_workspace_path(path, "path")
            if normalized == WORKSPACE_ROOT:
                raise _Refusal("invalid_path", "path must name a dossier file under the workspace root", "path")
            text = _require_str(content, "content", allow_empty=True)
            existing = self.config.dossier_files.get(normalized)
            previous_version = existing.latest_version if existing is not None else 0
            created_at = self._local_iso(self._now())
            entry = DossierVersion(
                version=previous_version + 1,
                content=text,
                author=COORDINATOR_ID,
                created_at=created_at,
                chars=len(text),
                supersedes_version=previous_version if previous_version else None,
            )
            versions = list(existing.versions) + [entry] if existing is not None else [entry]
            record = DossierFile(
                path=normalized,
                latest_version=entry.version,
                versions=versions,
                updated_at=created_at,
            )
            self.config.dossier_files[normalized] = record
            return {
                "path": normalized,
                "version": entry.version,
                "latest_version": record.latest_version,
                "chars": entry.chars,
                "author": entry.author,
                "created_at": entry.created_at,
                "supersedes_version": entry.supersedes_version,
                "is_latest": True,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def diff_files(
        self,
        left_path: str,
        right_path: str,
        left_version: Optional[int] = None,
        right_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compare two immutable dossier versions with a unified diff.

        Read-only; omitted versions mean the latest. Use it to show the alternate-path change in
        dinner, delivery or amount facts after a briefing or itinerary move.

        Args:
            left_path: Left dossier file path under /concierge/2026-09-25/USR-2026-309/.
            right_path: Right dossier file path under the same workspace root.
            left_version: Optional left version number; omit for the latest.
            right_version: Optional right version number; omit for the latest.

        Returns:
            left and right {path, version} pairs, changed, the unified diff text with path@version
            headers, and added_lines and removed_lines counts.
        """
        try:
            left_norm, left_entry = self._resolve_file_version(
                left_path, left_version, "left_path", "left_version"
            )
            right_norm, right_entry = self._resolve_file_version(
                right_path, right_version, "right_path", "right_version"
            )
            diff_lines = list(
                unified_diff(
                    left_entry.content.splitlines(),
                    right_entry.content.splitlines(),
                    fromfile=f"{left_norm}@{left_entry.version}",
                    tofile=f"{right_norm}@{right_entry.version}",
                    lineterm="",
                )
            )
            added = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
            removed = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))
            return {
                "left": {"path": left_norm, "version": left_entry.version},
                "right": {"path": right_norm, "version": right_entry.version},
                "changed": left_entry.content != right_entry.content,
                "diff": "\n".join(diff_lines),
                "added_lines": added,
                "removed_lines": removed,
            }
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    Attestations,
    TableSlot,
    Merchant,
    Dish,
    MenuVersion,
    SafetyVerdict,
    DiningReservation,
    DeliveryCatalogItem,
    DeliveryItemLine,
    DeliveryDestination,
    DeliveryTimingEvidence,
    DeliveryOrder,
    DossierVersion,
    DossierFile,
    MainModel,
]

TOOL_CLASS = LocalLifeBox
