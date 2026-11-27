"""SupperDesk: the Haywood Table coordinator's dinner-case desk."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TZ_NAME = "America/New_York"
# America/New_York on 2026-07-24 is EDT (UTC-4). Stored, never hard-coded per scope.
EDT_OFFSET = timedelta(hours=-4)
DIETARY_CODES = ["vegetarian", "gluten_free", "tree_nut_allergy"]
ALLERGEN_CODES = ["gluten", "dairy", "tree_nut"]
ARRANGEMENT_TYPES = ["table_reservation", "prepaid_package", "delivery_order"]
REFUSAL_REASON_CODES = [
    "no_table_for_party",
    "menu_unavailable",
    "outside_delivery_window",
    "over_budget",
]
CASE_STATUSES = ["unconfirmed", "confirmed", "blocked_by_dietary_conflict"]

DietaryCode = Literal["vegetarian", "gluten_free", "tree_nut_allergy"]
AllergenCode = Literal["gluten", "dairy", "tree_nut"]
ArrangementType = Literal["table_reservation", "prepaid_package", "delivery_order"]
CaseStatus = Literal["unconfirmed", "confirmed", "blocked_by_dietary_conflict"]
RecordStatus = Literal["active", "superseded", "stale_menu_version"]
ShortlistStatus = Literal["shortlisted", "chosen", "set_aside"]


def money(value: Decimal) -> float:
    """USD amount rounded HALF_UP to cents for reporting."""
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def dec(value: float) -> Decimal:
    return Decimal(str(value))


def local_to_utc(local_text: str) -> str:
    """'YYYY-MM-DD HH:MM' America/New_York -> UTC ISO-8601 with Z."""
    stamp = datetime.strptime(local_text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone(EDT_OFFSET))
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_to_local(utc_text: str) -> str:
    stamp = parse_instant(utc_text)
    if stamp is None:
        return ""
    return stamp.astimezone(timezone(EDT_OFFSET)).strftime("%Y-%m-%d %H:%M")


def parse_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def parse_day(text: str) -> Optional[date]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.isoformat() != raw:
        return None
    return parsed


def parse_clock(text: str) -> Optional[str]:
    """Return canonical 'HH:MM' or None for a bad clock string."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    parts = raw.split(":")
    if len(parts) != 2:
        return None
    if not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    if len(parts[0]) != 2 or len(parts[1]) != 2:
        return None
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


# ---------------------------------------------------------------------------
# Reference (dining guide / MenuBoard / PackageDesk / ClubRoster) fixtures
# ---------------------------------------------------------------------------

REFERENCE_MERCHANTS: List[dict] = [
    {
        "merchant_reference": "MCH-BELLWETHER",
        "display_name": "Bellwether Kitchen",
        "street_address": "743 Haywood Road",
        "neighbourhood": "West Asheville",
        "cuisine": "New American family-style",
        "delivery_coverage": "within 5 km of Haywood Road",
        "delivery_fee_usd": 12.0,
        "delivery_radius_km": 5.0,
        "rating": 4.6,
        "review_count": 118,
        "review_visit_dates": ["2026-05-29", "2026-06-12", "2026-07-03"],
        "profile_source_version": "MI-2026-07-18.3",
    },
    {
        "merchant_reference": "MCH-SOUTHERN-LARDER",
        "display_name": "The Southern Larder",
        "street_address": "1189 Haywood Road",
        "neighbourhood": "West Asheville",
        "cuisine": "Southern comfort",
        "delivery_coverage": "pickup only, no delivery",
        "delivery_fee_usd": 0.0,
        "delivery_radius_km": 0.0,
        "rating": 4.2,
        "review_count": 74,
        "review_visit_dates": ["2026-04-18", "2026-06-05"],
        "profile_source_version": "MI-2026-07-18.3",
    },
    {
        "merchant_reference": "MCH-CEDAR-RUN",
        "display_name": "Cedar Run Canteen",
        "street_address": "45 Vermont Avenue",
        "neighbourhood": "West Asheville",
        "cuisine": "Levantine mezze",
        "delivery_coverage": "within 2 km of Haywood Road",
        "delivery_fee_usd": 9.0,
        "delivery_radius_km": 2.0,
        "rating": 4.4,
        "review_count": 51,
        "review_visit_dates": ["2026-05-02", "2026-06-27"],
        "profile_source_version": "MI-2026-07-18.3",
    },
]

_MENU_LINES = [
    {
        "dish_name": "Sourdough and cultured butter",
        "course": "bread",
        "allergen_codes": ["gluten", "dairy"],
        "is_vegetarian": True,
    },
    {
        "dish_name": "Summer vegetable gratin (vegetarian main)",
        "course": "main",
        "allergen_codes": ["gluten", "dairy"],
        "is_vegetarian": True,
    },
    {
        "dish_name": "Summer vegetable gratin, gluten-free variant",
        "course": "main",
        "allergen_codes": ["dairy"],
        "is_vegetarian": True,
    },
    {
        "dish_name": "Buttermilk fried chicken",
        "course": "main",
        "allergen_codes": ["gluten", "dairy"],
        "is_vegetarian": False,
    },
    {
        "dish_name": "Cast-iron trout with wheat-flour crust",
        "course": "main",
        "allergen_codes": ["gluten", "dairy"],
        "is_vegetarian": False,
    },
    {
        "dish_name": "Stone fruit crostata",
        "course": "dessert",
        "allergen_codes": ["gluten", "dairy"],
        "is_vegetarian": True,
    },
]

_MENU_RECIPES = [
    {
        "dish_name": "Summer vegetable gratin (vegetarian main)",
        "ingredients": [
            "yellow squash 1.2 kg",
            "sweet onion 400 g",
            "cultured butter 120 g",
            "wheat-flour crumb 150 g",
            "thyme 10 g",
        ],
        "steps": [
            "Slice squash and onion thinly and layer in a buttered gratin dish",
            "Top with wheat-flour crumb and bake at 200C for 30 minutes",
            "Rest 10 minutes before serving family-style",
        ],
    },
    {
        "dish_name": "Summer vegetable gratin, gluten-free variant",
        "ingredients": [
            "yellow squash 1.2 kg",
            "sweet onion 400 g",
            "cultured butter 120 g",
            "rice-flour crumb 150 g",
            "thyme 10 g",
        ],
        "steps": [
            "Slice squash and onion thinly and layer in a buttered gratin dish",
            "Top with rice-flour crumb and bake at 200C for 30 minutes",
            "Rest 10 minutes before serving family-style",
        ],
    },
]

REFERENCE_MENU_VERSIONS: List[dict] = [
    {
        "menu_version_reference": "MENU-BK-FRI-v3",
        "merchant_reference": "MCH-BELLWETHER",
        "version_number": 3,
        "published_at": "2026-07-08T13:00:00Z",
        "service_day": "Friday",
        "per_head_price_usd": 36.0,
        "dish_lines": _MENU_LINES,
        "recipes": _MENU_RECIPES,
    },
    {
        "menu_version_reference": "MENU-BK-FRI-v4",
        "merchant_reference": "MCH-BELLWETHER",
        "version_number": 4,
        "published_at": "2026-07-15T13:00:00Z",
        "service_day": "Friday",
        "per_head_price_usd": 38.0,
        "dish_lines": _MENU_LINES,
        "recipes": _MENU_RECIPES,
    },
]

REFERENCE_PACKAGE_OFFERS: List[dict] = [
    {
        "package_offer_reference": "PKG-BK-FRI",
        "merchant_reference": "MCH-BELLWETHER",
        "menu_version_reference": "MENU-BK-FRI-v4",
        "per_head_usd": 42.0,
        "minimum_headcount": 8,
        "voucher_terms": {
            "valid_date": "2026-07-24",
            "transferable_times": 1,
            "cancellable_until_local": "2026-07-22 17:00",
            "service_included": True,
        },
    }
]

_ROSTER_V1_MEMBERS = [
    {"person_reference": "HT-M-0001", "dietary_requirement_codes": ["vegetarian"], "per_dinner_ceiling_usd": 52.0},
    {"person_reference": "HT-M-0002", "dietary_requirement_codes": ["vegetarian"], "per_dinner_ceiling_usd": 48.0},
    {"person_reference": "HT-M-0003", "dietary_requirement_codes": ["gluten_free"], "per_dinner_ceiling_usd": 45.0},
    {"person_reference": "HT-M-0004", "dietary_requirement_codes": ["gluten_free"], "per_dinner_ceiling_usd": 50.0},
    {"person_reference": "HT-M-0005", "dietary_requirement_codes": ["vegetarian", "tree_nut_allergy"], "per_dinner_ceiling_usd": 45.0},
    {"person_reference": "HT-M-0006", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 55.0},
    {"person_reference": "HT-M-0007", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 60.0},
    {"person_reference": "HT-M-0008", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 47.0},
    {"person_reference": "HT-M-0009", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 46.0},
    {"person_reference": "HT-M-0010", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 58.0},
    {"person_reference": "HT-M-0011", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 49.0},
    {"person_reference": "HT-M-0012", "dietary_requirement_codes": [], "per_dinner_ceiling_usd": 51.0},
]

REFERENCE_ROSTER_VERSIONS: List[dict] = [
    {
        "roster_version_reference": "ROSTER-2026-07-24-v1",
        "dinner_date": "2026-07-24",
        "issued_at": "2026-07-19T18:00:00Z",
        "attending_count": 12,
        "members": _ROSTER_V1_MEMBERS,
    }
]


def requirement_counts(members: List[dict]) -> Dict[str, int]:
    counts = {code: 0 for code in DIETARY_CODES}
    for member in members:
        for code in member.get("dietary_requirement_codes", []):
            if code in counts:
                counts[code] += 1
    return counts


def minimum_ceiling(members: List[dict]) -> float:
    ceilings = [dec(m["per_dinner_ceiling_usd"]) for m in members]
    return money(min(ceilings))


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class RosterMember(BaseModel):
    person_reference: str
    dietary_requirement_codes: List[DietaryCode] = Field(default_factory=list)
    per_dinner_ceiling_usd: float = Field(gt=0)


class RosterPin(BaseModel):
    roster_version_reference: str
    dinner_date: str
    issued_at: str
    attending_count: int
    members: List[RosterMember]
    minimum_ceiling_usd: float
    requirement_counts: Dict[str, int]
    pinned_at: str
    status: RecordStatus = "active"
    superseded_by_reference: Optional[str] = None


class MerchantShortlistEntry(BaseModel):
    merchant_reference: str
    display_name: str
    street_address: str
    neighbourhood: str
    cuisine: str
    delivery_coverage: str
    delivery_fee_usd: float
    delivery_radius_km: float
    rating: float
    review_count: int
    review_visit_dates: List[str] = Field(default_factory=list)
    profile_read_at: str
    profile_source_version: str
    shortlist_status: ShortlistStatus = "shortlisted"
    recorded_at: str
    updated_at: str


class DishLine(BaseModel):
    dish_name: str
    course: str
    allergen_codes: List[AllergenCode] = Field(default_factory=list)
    is_vegetarian: bool


class Recipe(BaseModel):
    dish_name: str
    ingredients: List[str] = Field(default_factory=list)
    steps: List[str] = Field(default_factory=list)


class MenuCitation(BaseModel):
    menu_version_reference: str
    merchant_reference: str
    version_number: int
    published_at: str
    service_day: str
    per_head_price_usd: float
    dish_lines: List[DishLine]
    recipes: List[Recipe] = Field(default_factory=list)
    cited_at: str
    status: RecordStatus = "active"
    superseded_by_reference: Optional[str] = None


class TableReference(BaseModel):
    reservation_reference: Optional[str] = None
    merchant_reference: str
    service_date: str
    seating_time_local: Optional[str] = None
    party_size: Optional[int] = None
    room: Optional[str] = None
    outcome: Literal["accepted", "declined"]
    refusal_reason_code: Optional[Literal["no_table_for_party"]] = None
    invalidated_by_decline: bool = False
    status: RecordStatus = "active"
    recorded_at: str


class VoucherTerms(BaseModel):
    valid_date: str
    transferable_times: int
    cancellable_until_local: str
    service_included: bool


class PackageAcceptance(BaseModel):
    acceptance_reference: str
    package_offer_reference: str
    menu_version_reference: str
    merchant_reference: str
    headcount: int
    per_head_usd: float
    party_total_usd: float
    voucher_terms: VoucherTerms
    seated_reservation_reference: str
    status: RecordStatus = "active"
    recorded_at: str


class Substitution(BaseModel):
    replaced_dish_names: List[str]
    replacement_dish_name: str
    replacement_allergen_codes: List[AllergenCode]
    replacement_is_vegetarian: bool
    per_head_delta_usd: float
    recorded_at: str


class DeliveryLine(BaseModel):
    dish_name: str
    per_head_price_usd: float
    allergen_codes: List[AllergenCode] = Field(default_factory=list)
    is_vegetarian: bool


class DeliveryRecord(BaseModel):
    delivery_reference: str
    kind: Literal["estimate", "order"]
    merchant_reference: str
    menu_version_reference: str
    delivery_address: str
    headcount: int
    lines: List[DeliveryLine]
    substitutions: List[Substitution] = Field(default_factory=list)
    delivery_fee_usd: float
    subtotal_usd: float
    amount_owed_usd: float
    window_start_local: str
    window_end_local: str
    payment_state: Optional[Literal["pending", "authorized", "paid"]] = None
    order_status: Optional[Literal["placed", "confirmed", "in_transit", "delivered", "cancelled"]] = None
    status: RecordStatus = "active"
    recorded_at: str


class DietaryCoverageCheck(BaseModel):
    status: Literal["covered", "conflict", "not_applicable"]
    conflict_requirement_codes: List[DietaryCode] = Field(default_factory=list)
    menu_version_reference: Optional[str] = None
    served_dish_names: List[str] = Field(default_factory=list)


class ConfirmedArrangement(BaseModel):
    arrangement_reference: str
    case_reference: str
    arrangement_type: ArrangementType
    merchant_reference: str
    per_head_cost_usd: Optional[float] = None
    party_total_usd: Optional[float] = None
    reservation_reference: Optional[str] = None
    package_acceptance_reference: Optional[str] = None
    delivery_order_reference: Optional[str] = None
    voucher_terms: Optional[VoucherTerms] = None
    dietary_coverage_check: DietaryCoverageCheck
    status: Literal["active", "blocked_by_dietary_conflict", "superseded", "withdrawn"] = "active"
    status_reason: Optional[str] = None
    confirmed_at: str
    status_changed_at: str


class VisitReviewSubmission(BaseModel):
    review_reference: str
    case_reference: str
    merchant_reference: str
    visit_date: str
    rating: int
    body: str
    publication_state: Literal["published"] = "published"
    submitted_at: str


class CaseEvent(BaseModel):
    event_reference: str
    case_reference: str
    event_type: str
    at: str
    at_local: str
    reason_code: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    note: Optional[str] = None


class DinnerCase(BaseModel):
    case_reference: str
    dinner_date: str
    window_start_local: str
    window_end_local: str
    target_seating_time_local: str
    time_zone: str = TZ_NAME
    case_status: CaseStatus = "unconfirmed"
    headcount: int
    cap_per_head_usd: float
    cap_party_total_usd: float
    dietary_requirement_counts: Dict[str, int]
    pinned_roster_version_reference: str
    current_menu_version_reference: Optional[str] = None
    chosen_merchant_reference: Optional[str] = None
    current_arrangement_reference: Optional[str] = None
    created_at: str
    updated_at: str


class MerchantIndexRecord(BaseModel):
    merchant_reference: str
    display_name: str
    street_address: str
    neighbourhood: str
    cuisine: str
    delivery_coverage: str
    delivery_fee_usd: float
    delivery_radius_km: float
    rating: float
    review_count: int
    review_visit_dates: List[str] = Field(default_factory=list)
    profile_source_version: str


def _default_merchant_index() -> Dict[str, MerchantIndexRecord]:
    return {
        merchant["merchant_reference"]: MerchantIndexRecord(**copy.deepcopy(merchant))
        for merchant in REFERENCE_MERCHANTS
    }


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    time_zone: str = TZ_NAME
    merchant_index: Dict[str, MerchantIndexRecord] = Field(default_factory=_default_merchant_index)
    dinner_cases: Dict[str, DinnerCase] = Field(default_factory=dict)
    roster_pins: Dict[str, RosterPin] = Field(default_factory=dict)
    shortlist_entries: Dict[str, MerchantShortlistEntry] = Field(default_factory=dict)
    menu_citations: Dict[str, MenuCitation] = Field(default_factory=dict)
    table_answers: Dict[str, TableReference] = Field(default_factory=dict)
    package_acceptances: Dict[str, PackageAcceptance] = Field(default_factory=dict)
    delivery_records: Dict[str, DeliveryRecord] = Field(default_factory=dict)
    arrangements: Dict[str, ConfirmedArrangement] = Field(default_factory=dict)
    visit_reviews: Dict[str, VisitReviewSubmission] = Field(default_factory=dict)
    case_events: Dict[str, CaseEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    RosterMember,
    RosterPin,
    MerchantShortlistEntry,
    DishLine,
    Recipe,
    MenuCitation,
    TableReference,
    VoucherTerms,
    PackageAcceptance,
    Substitution,
    DeliveryLine,
    DeliveryRecord,
    DietaryCoverageCheck,
    ConfirmedArrangement,
    VisitReviewSubmission,
    CaseEvent,
    DinnerCase,
    MerchantIndexRecord,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/merchant_index",
        "/dinner_cases",
        "/roster_pins",
        "/shortlist_entries",
        "/menu_citations",
        "/table_answers",
        "/package_acceptances",
        "/delivery_records",
        "/arrangements",
        "/visit_reviews",
        "/case_events",
    ],
    "advance": [
        "/current_time",
        "/merchant_index",
        "/shortlist_entries",
        "/delivery_records",
    ],
    "protected": [
        "/time_zone",
        "/dinner_cases/*/case_reference",
        "/arrangements/*/arrangement_reference",
        "/case_events/*/event_reference",
        "/visit_reviews/*/review_reference",
    ],
    "collections": {
        "/merchant_index": {"key": "merchant_reference"},
        "/arrangements": {"key": "arrangement_reference"},
        "/case_events": {"key": "event_reference"},
        "/visit_reviews": {"key": "review_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links, copies and committed history."""
    cases = after.get("dinner_cases", {}) or {}
    pins = after.get("roster_pins", {}) or {}
    citations = after.get("menu_citations", {}) or {}
    answers = after.get("table_answers", {}) or {}
    acceptances = after.get("package_acceptances", {}) or {}
    deliveries = after.get("delivery_records", {}) or {}
    arrangements = after.get("arrangements", {}) or {}
    shortlist = after.get("shortlist_entries", {}) or {}

    for case_ref, case in cases.items():
        if not case.get("pinned_roster_version_reference"):
            raise ValueError(f"case {case_ref} field pinned_roster_version_reference: a case must pin a roster version")
        pin = pins.get(f"{case_ref}::{case['pinned_roster_version_reference']}") or pins.get(
            case["pinned_roster_version_reference"]
        )
        if pin is None:
            raise ValueError(
                f"case {case_ref} field pinned_roster_version_reference: no roster pin record for "
                f"{case['pinned_roster_version_reference']}"
            )
        if pin.get("status") == "active":
            if case.get("headcount") != pin.get("attending_count"):
                raise ValueError(
                    f"case {case_ref} field headcount: must equal pinned attending_count "
                    f"{pin.get('attending_count')}"
                )
            if dec(case.get("cap_per_head_usd", 0)) != dec(pin.get("minimum_ceiling_usd", -1)):
                raise ValueError(
                    f"case {case_ref} field cap_per_head_usd: must equal pinned minimum_ceiling_usd "
                    f"{pin.get('minimum_ceiling_usd')}"
                )
            expected_total = money(dec(case.get("cap_per_head_usd", 0)) * case.get("headcount", 0))
            if dec(case.get("cap_party_total_usd", 0)) != dec(expected_total):
                raise ValueError(
                    f"case {case_ref} field cap_party_total_usd: must equal cap_per_head_usd x headcount "
                    f"= {expected_total}"
                )
        menu_ref = case.get("current_menu_version_reference")
        if menu_ref:
            citation = citations.get(f"{case_ref}::{menu_ref}")
            if citation is None:
                raise ValueError(
                    f"case {case_ref} field current_menu_version_reference: no citation record for {menu_ref}"
                )
        chosen = case.get("chosen_merchant_reference")
        if chosen:
            entry = shortlist.get(f"{case_ref}::{chosen}")
            if entry is None:
                raise ValueError(
                    f"case {case_ref} field chosen_merchant_reference: {chosen} is not on the case shortlist"
                )
            if entry.get("shortlist_status") != "chosen":
                raise ValueError(
                    f"case {case_ref} field chosen_merchant_reference: shortlist entry {chosen} must have "
                    f"shortlist_status chosen"
                )
        current = case.get("current_arrangement_reference")
        if current:
            arr = arrangements.get(current)
            if arr is None:
                raise ValueError(f"case {case_ref} field current_arrangement_reference: no arrangement {current}")
            if arr.get("status") not in ("active", "blocked_by_dietary_conflict"):
                raise ValueError(
                    f"case {case_ref} field current_arrangement_reference: arrangement {current} has status "
                    f"{arr.get('status')}, which cannot be the current arrangement"
                )

    for key, entry in acceptances.items():
        if entry.get("status") != "active":
            continue
        seated = entry.get("seated_reservation_reference")
        match = [
            a
            for a in answers.values()
            if a.get("reservation_reference") == seated and a.get("outcome") == "accepted"
        ]
        if not match:
            raise ValueError(
                f"package acceptance {key} field seated_reservation_reference: no accepted table answer with "
                f"reference {seated}"
            )
        expected_total = money(dec(entry.get("per_head_usd", 0)) * entry.get("headcount", 0))
        if dec(entry.get("party_total_usd", 0)) != dec(expected_total):
            raise ValueError(
                f"package acceptance {key} field party_total_usd: must equal per_head_usd x headcount "
                f"= {expected_total}"
            )

    for key, record in deliveries.items():
        delta = sum(dec(s.get("per_head_delta_usd", 0)) for s in record.get("substitutions", []))
        citation = None
        for c in citations.values():
            if c.get("menu_version_reference") == record.get("menu_version_reference"):
                citation = c
                break
        base = dec(citation.get("per_head_price_usd", 0)) if citation else None
        if base is not None:
            expected_subtotal = money((base + delta) * record.get("headcount", 0))
            if dec(record.get("subtotal_usd", 0)) != dec(expected_subtotal):
                raise ValueError(
                    f"delivery record {key} field subtotal_usd: must equal (cited per head + substitutions) x "
                    f"headcount = {expected_subtotal}"
                )
            expected_owed = money(dec(expected_subtotal) + dec(record.get("delivery_fee_usd", 0)))
            if dec(record.get("amount_owed_usd", 0)) != dec(expected_owed):
                raise ValueError(
                    f"delivery record {key} field amount_owed_usd: must equal subtotal + delivery fee "
                    f"= {expected_owed}"
                )

    for key, arr in arrangements.items():
        if arr.get("arrangement_type") == "table_reservation":
            if arr.get("per_head_cost_usd") is not None or arr.get("voucher_terms") is not None:
                raise ValueError(
                    f"arrangement {key} fields per_head_cost_usd/voucher_terms: a table_reservation carries no "
                    f"menu price and no voucher terms"
                )
        if arr.get("status") in ("active", "blocked_by_dietary_conflict"):
            case_ref = arr.get("case_reference")
            case = cases.get(case_ref) if case_ref else None
            if case is None:
                raise ValueError(
                    f"arrangement {key} field case_reference: no dinner case {case_ref} for this arrangement"
                )
            if case.get("current_arrangement_reference") != arr.get("arrangement_reference"):
                raise ValueError(
                    f"arrangement {arr.get('arrangement_reference')} field status: an active arrangement must "
                    f"be the case's current arrangement"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite(value) -> bool:
    return _is_number(value) and value == value and value not in (float("inf"), float("-inf"))


def _alloc_numeric(prefix: str, width: int, start: int, taken: List[str]) -> str:
    used = set()
    for existing in taken:
        if not isinstance(existing, str) or not existing.startswith(prefix):
            continue
        suffix = existing[len(prefix):]
        if suffix.isdigit():
            used.add(int(suffix))
    number = start
    while number in used:
        number += 1
    return f"{prefix}{number:0{width}d}"


class SupperDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_local_day(self) -> Optional[date]:
        stamp = parse_instant(self.config.current_time)
        if stamp is None:
            return None
        return stamp.astimezone(timezone(EDT_OFFSET)).date()

    def _append_event(
        self,
        case_reference: str,
        event_type: str,
        changed_fields: Optional[List[str]] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> None:
        reference = _alloc_numeric("EVT-", 4, 1, list(self.config.case_events.keys()))
        self.config.case_events[reference] = CaseEvent(
            event_reference=reference,
            case_reference=case_reference,
            event_type=event_type,
            at=self._now(),
            at_local=utc_to_local(self._now()),
            reason_code=reason_code,
            changed_fields=list(changed_fields or []),
            note=note,
        )

    def _case(self, case_reference) -> Optional[DinnerCase]:
        if not isinstance(case_reference, str):
            return None
        return self.config.dinner_cases.get(case_reference)

    def _case_refusal(self, case_reference) -> Optional[dict]:
        if not isinstance(case_reference, str) or not case_reference.strip():
            return refusal("invalid_request", "case_reference must be a non-empty string", "case_reference")
        if case_reference not in self.config.dinner_cases:
            return refusal("not_found", "no dinner case with that case_reference", "case_reference")
        return None

    def _case_records(self, case_reference: str, kind: str) -> List:
        store = getattr(self.config, kind)
        rows = []
        for key, row in store.items():
            row_case = getattr(row, "case_reference", None)
            if row_case is not None:
                if row_case == case_reference:
                    rows.append(row)
            elif key.startswith(f"{case_reference}::"):
                rows.append(row)
        return rows

    def _active_pin(self, case_reference: str) -> Optional[RosterPin]:
        for pin in self._case_records(case_reference, "roster_pins"):
            if pin.status == "active":
                return pin
        return None

    def _active_citation(self, case_reference: str) -> Optional[MenuCitation]:
        for citation in self._case_records(case_reference, "menu_citations"):
            if citation.status == "active":
                return citation
        return None

    def _active_answer(self, case_reference: str) -> Optional[TableReference]:
        for answer in self._case_records(case_reference, "table_answers"):
            if answer.status == "active":
                return answer
        return None

    def _active_acceptance(self, case_reference: str) -> Optional[PackageAcceptance]:
        for row in self._case_records(case_reference, "package_acceptances"):
            if row.status == "active":
                return row
        return None

    def _active_delivery(self, case_reference: str, kind: str) -> Optional[DeliveryRecord]:
        for row in self._case_records(case_reference, "delivery_records"):
            if row.status == "active" and row.kind == kind:
                return row
        return None

    def _delivery_by_reference(self, case_reference: str, reference: str) -> Optional[DeliveryRecord]:
        for row in self._case_records(case_reference, "delivery_records"):
            if row.delivery_reference == reference:
                return row
        return None

    def _current_arrangement(self, case_reference: str) -> Optional[ConfirmedArrangement]:
        case = self.config.dinner_cases[case_reference]
        if not case.current_arrangement_reference:
            return None
        arrangement = self.config.arrangements.get(case.current_arrangement_reference)
        if arrangement is None or arrangement.case_reference != case_reference:
            return None
        return arrangement

    def _shortlist(self, case_reference: str) -> List[MerchantShortlistEntry]:
        rows = self._case_records(case_reference, "shortlist_entries")
        return sorted(rows, key=lambda r: r.merchant_reference)

    def _merchant(self, merchant_reference: str) -> Optional[MerchantIndexRecord]:
        if not isinstance(merchant_reference, str):
            return None
        return self.config.merchant_index.get(merchant_reference)

    def _menu_version(self, menu_version_reference: str) -> Optional[dict]:
        for version in REFERENCE_MENU_VERSIONS:
            if version["menu_version_reference"] == menu_version_reference:
                return version
        return None

    def _package_offer(self, offer_reference: str) -> Optional[dict]:
        for offer in REFERENCE_PACKAGE_OFFERS:
            if offer["package_offer_reference"] == offer_reference:
                return offer
        return None

    # -- serializers -----------------------------------------------------

    def _case_out(self, case: DinnerCase) -> dict:
        return {
            "case_reference": case.case_reference,
            "dinner_date": case.dinner_date,
            "window_start_local": case.window_start_local,
            "window_end_local": case.window_end_local,
            "target_seating_time_local": case.target_seating_time_local,
            "time_zone": case.time_zone,
            "case_status": case.case_status,
            "headcount": case.headcount,
            "cap_per_head_usd": case.cap_per_head_usd,
            "cap_party_total_usd": case.cap_party_total_usd,
            "dietary_requirement_counts": dict(case.dietary_requirement_counts),
            "pinned_roster_version_reference": case.pinned_roster_version_reference,
            "current_menu_version_reference": case.current_menu_version_reference,
            "chosen_merchant_reference": case.chosen_merchant_reference,
            "current_arrangement_reference": case.current_arrangement_reference,
            "created_at": case.created_at,
            "updated_at": case.updated_at,
        }

    def _pin_out(self, pin: RosterPin, with_members: bool = True) -> dict:
        out = {
            "roster_version_reference": pin.roster_version_reference,
            "issued_at": pin.issued_at,
            "attending_count": pin.attending_count,
            "minimum_ceiling_usd": pin.minimum_ceiling_usd,
            "requirement_counts": dict(pin.requirement_counts),
            "pinned_at": pin.pinned_at,
            "status": pin.status,
            "superseded_by_reference": pin.superseded_by_reference,
        }
        if with_members:
            out["members"] = [member.model_dump() for member in pin.members]
        return out

    def _shortlist_out(self, entry: MerchantShortlistEntry) -> dict:
        return entry.model_dump()

    def _citation_out(self, citation: MenuCitation) -> dict:
        return citation.model_dump()

    def _answer_out(self, answer: TableReference) -> dict:
        return {
            "reservation_reference": answer.reservation_reference,
            "merchant_reference": answer.merchant_reference,
            "service_date": answer.service_date,
            "seating_time_local": answer.seating_time_local,
            "party_size": answer.party_size,
            "room": answer.room,
            "outcome": answer.outcome,
            "refusal_reason_code": answer.refusal_reason_code,
            "status": answer.status,
            "recorded_at": answer.recorded_at,
        }

    def _voucher_out(self, terms: VoucherTerms) -> dict:
        return {
            "valid_date": terms.valid_date,
            "transferable_times": terms.transferable_times,
            "cancellable_until_local": terms.cancellable_until_local,
            "cancellable_until_utc": local_to_utc(terms.cancellable_until_local),
            "service_included": terms.service_included,
        }

    def _acceptance_out(self, row: PackageAcceptance) -> dict:
        return {
            "acceptance_reference": row.acceptance_reference,
            "package_offer_reference": row.package_offer_reference,
            "menu_version_reference": row.menu_version_reference,
            "merchant_reference": row.merchant_reference,
            "headcount": row.headcount,
            "per_head_usd": row.per_head_usd,
            "party_total_usd": row.party_total_usd,
            "voucher_terms": self._voucher_out(row.voucher_terms),
            "seated_reservation_reference": row.seated_reservation_reference,
            "status": row.status,
            "recorded_at": row.recorded_at,
        }

    def _delivery_out(self, row: DeliveryRecord) -> dict:
        return row.model_dump()

    def _arrangement_out(self, row: ConfirmedArrangement) -> dict:
        out = row.model_dump()
        out.pop("case_reference", None)
        if row.voucher_terms is not None:
            out["voucher_terms"] = self._voucher_out(row.voucher_terms)
        return out

    def _review_out(self, row: VisitReviewSubmission) -> dict:
        return row.model_dump()

    def _event_out(self, row: CaseEvent) -> dict:
        return row.model_dump()

    def _validate_members(self, raw) -> Tuple[Optional[List[RosterMember]], Optional[dict]]:
        if not isinstance(raw, list) or not raw:
            return None, refusal(
                "invalid_request", "roster_members must be a non-empty array of member objects", "roster_members"
            )
        members: List[RosterMember] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, refusal(
                    "invalid_request",
                    f"roster_members[{index}] must be an object with person_reference, "
                    f"dietary_requirement_codes and per_dinner_ceiling_usd",
                    "roster_members",
                )
            person = item.get("person_reference")
            if not isinstance(person, str) or not person.strip():
                return None, refusal(
                    "invalid_request",
                    f"roster_members[{index}].person_reference must be a non-empty string",
                    "roster_members",
                )
            if person in seen:
                return None, refusal(
                    "invalid_request",
                    f"roster_members[{index}].person_reference duplicates {person}",
                    "roster_members",
                )
            seen.append(person)
            codes = item.get("dietary_requirement_codes", [])
            if codes is None:
                codes = []
            if not isinstance(codes, list):
                return None, refusal(
                    "invalid_request",
                    f"roster_members[{index}].dietary_requirement_codes must be an array",
                    "roster_members",
                )
            cleaned: List[str] = []
            for code in codes:
                if not isinstance(code, str) or code not in DIETARY_CODES:
                    return None, refusal(
                        "invalid_request",
                        f"roster_members[{index}].dietary_requirement_codes contains {code!r}; "
                        f"allowed values are vegetarian, gluten_free, tree_nut_allergy",
                        "roster_members",
                    )
                if code not in cleaned:
                    cleaned.append(code)
            ceiling = item.get("per_dinner_ceiling_usd")
            if not _finite(ceiling) or ceiling <= 0:
                return None, refusal(
                    "invalid_request",
                    f"roster_members[{index}].per_dinner_ceiling_usd must be a positive number of USD",
                    "roster_members",
                )
            members.append(
                RosterMember(
                    person_reference=person,
                    dietary_requirement_codes=cleaned,
                    per_dinner_ceiling_usd=float(ceiling),
                )
            )
        return members, None

    def _derive(self, members: List[RosterMember]) -> Tuple[int, float, float, Dict[str, int]]:
        headcount = len(members)
        cap = minimum_ceiling([member.model_dump() for member in members])
        total = money(dec(cap) * headcount)
        counts = requirement_counts([member.model_dump() for member in members])
        return headcount, cap, total, counts

    def _supersede_arrangement(self, case: DinnerCase, reason: str) -> Optional[str]:
        arrangement = self._current_arrangement(case.case_reference)
        if arrangement is None:
            return None
        if arrangement.status not in ("active", "blocked_by_dietary_conflict"):
            return None
        arrangement.status = "superseded"
        arrangement.status_reason = reason
        arrangement.status_changed_at = self._now()
        case.current_arrangement_reference = None
        case.case_status = "unconfirmed"
        case.updated_at = self._now()
        self._append_event(
            case.case_reference,
            "arrangement_superseded",
            ["case_status", "current_arrangement_reference"],
            reason_code=reason,
            note=f"{arrangement.arrangement_reference} superseded",
        )
        return arrangement.arrangement_reference

    def _recompute_case(self, case: DinnerCase, pin: RosterPin) -> None:
        headcount, cap, total, counts = self._derive(pin.members)
        case.headcount = headcount
        case.cap_per_head_usd = cap
        case.cap_party_total_usd = total
        case.dietary_requirement_counts = counts
        case.pinned_roster_version_reference = pin.roster_version_reference
        case.updated_at = self._now()

    def _arrangement_reference(self, case_reference: str) -> str:
        taken = [row.arrangement_reference for row in self.config.arrangements.values()]
        return _alloc_numeric("ARR-", 4, 1, taken)

    def _review_reference(self) -> str:
        taken = [row.review_reference for row in self.config.visit_reviews.values()]
        return _alloc_numeric("REV-MI-", 4, 9001, taken)

    def _case_reference_for(self, dinner_date: str) -> str:
        taken = list(self.config.dinner_cases.keys())
        base = f"CASE-{dinner_date[0:4]}-{dinner_date[5:7]}{dinner_date[8:10]}"
        if base not in taken:
            return base
        suffix = 2
        while f"{base}-{suffix}" in taken:
            suffix += 1
        return f"{base}-{suffix}"

    # -- reference read --------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Reads the shipped reference records and closed code sets.

        Pure read. Returns the dining guide's merchant profiles with comparison facts and delivery
        terms, Bellwether Kitchen's published menu versions with dish lines and recipes, the prepaid
        package offers with voucher terms, and the ClubRoster roster versions issued for the dinner.

        Returns:
            dict: current_time, time_zone, utc_offset_on_dinner_date, the closed code sets, and the
            merchants, menu_versions, package_offers and roster_versions lists.
        """
        offsets = {
            "time_zone": self.config.time_zone,
            "utc_offset_on_dinner_date": "-04:00",
        }
        return {
            "current_time": self.config.current_time,
            **offsets,
            "dietary_requirement_codes": list(DIETARY_CODES),
            "allergen_codes": list(ALLERGEN_CODES),
            "arrangement_types": list(ARRANGEMENT_TYPES),
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "case_statuses": list(CASE_STATUSES),
            "merchants": [
                self.config.merchant_index[m["merchant_reference"]].model_dump()
                for m in REFERENCE_MERCHANTS
                if m["merchant_reference"] in self.config.merchant_index
            ],
            "menu_versions": [copy.deepcopy(v) for v in REFERENCE_MENU_VERSIONS],
            "package_offers": [copy.deepcopy(o) for o in REFERENCE_PACKAGE_OFFERS],
            "roster_versions": [copy.deepcopy(r) for r in REFERENCE_ROSTER_VERSIONS],
        }

    # -- case lifecycle --------------------------------------------------

    @tool
    def open_dinner_case(
        self,
        dinner_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        window_start_local: str,
        window_end_local: str,
        target_seating_time_local: str,
        roster_version_reference: str,
        roster_issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        roster_members: List[Dict[str, object]],
    ) -> dict:
        """Opens the dinner case and pins the ClubRoster roster version it rests on.

        Headcount, cap_per_head_usd, cap_party_total_usd and dietary_requirement_counts are derived
        from roster_members and cannot be supplied. The case opens unconfirmed with no menu
        citation, no chosen merchant and no arrangement; the returned case_reference is the
        identifier every later tool uses.

        Args:
            dinner_date: Service date in America/New_York as YYYY-MM-DD.
            window_start_local: Window start in 24-hour HH:MM local.
            window_end_local: Window end in HH:MM local, later than the start.
            target_seating_time_local: Requested seating time in HH:MM local, inside the window.
            roster_version_reference: ClubRoster roster version reference for this dinner.
            roster_issued_at: UTC date-time the roster version was issued; not later than now.
            roster_members: Attending members, each with person_reference,
                dietary_requirement_codes (vegetarian, gluten_free, tree_nut_allergy) and
                per_dinner_ceiling_usd; the party size is this array's length.

        Returns:
            dict: case header with derived constraints plus the roster_pin, or an error object.
        """
        day = parse_day(dinner_date) if isinstance(dinner_date, str) else None
        if day is None:
            return refusal("invalid_request", "dinner_date must be a calendar date as YYYY-MM-DD", "dinner_date")
        today = self._now_local_day()
        if today is not None and day < today:
            return refusal(
                "invalid_request", "dinner_date must not precede the current America/New_York date", "dinner_date"
            )
        start = parse_clock(window_start_local)
        if start is None:
            return refusal("invalid_request", "window_start_local must be a 24-hour HH:MM time", "window_start_local")
        end = parse_clock(window_end_local)
        if end is None:
            return refusal("invalid_request", "window_end_local must be a 24-hour HH:MM time", "window_end_local")
        if start >= end:
            return refusal(
                "invalid_request", "window_start_local must be earlier than window_end_local", "window_start_local"
            )
        seating = parse_clock(target_seating_time_local)
        if seating is None:
            return refusal(
                "invalid_request",
                "target_seating_time_local must be a 24-hour HH:MM time",
                "target_seating_time_local",
            )
        if not (start <= seating < end):
            return refusal(
                "invalid_request",
                "target_seating_time_local must fall inside the case window",
                "target_seating_time_local",
            )
        if not isinstance(roster_version_reference, str) or not roster_version_reference.strip():
            return refusal(
                "invalid_request",
                "roster_version_reference must be a non-empty string",
                "roster_version_reference",
            )
        issued = parse_instant(roster_issued_at) if isinstance(roster_issued_at, str) else None
        if issued is None:
            return refusal(
                "invalid_request", "roster_issued_at must be an ISO-8601 date-time", "roster_issued_at"
            )
        now = parse_instant(self.config.current_time)
        if now is not None and issued > now:
            return refusal(
                "invalid_request", "roster_issued_at is later than the current time", "roster_issued_at"
            )
        members, error = self._validate_members(roster_members)
        if error is not None:
            return error

        case_reference = self._case_reference_for(day.isoformat())
        headcount, cap, total, counts = self._derive(members)
        pin = RosterPin(
            roster_version_reference=roster_version_reference,
            dinner_date=day.isoformat(),
            issued_at=roster_issued_at,
            attending_count=headcount,
            members=members,
            minimum_ceiling_usd=cap,
            requirement_counts=counts,
            pinned_at=self._now(),
            status="active",
            superseded_by_reference=None,
        )
        case = DinnerCase(
            case_reference=case_reference,
            dinner_date=day.isoformat(),
            window_start_local=start,
            window_end_local=end,
            target_seating_time_local=seating,
            time_zone=self.config.time_zone,
            case_status="unconfirmed",
            headcount=headcount,
            cap_per_head_usd=cap,
            cap_party_total_usd=total,
            dietary_requirement_counts=counts,
            pinned_roster_version_reference=roster_version_reference,
            current_menu_version_reference=None,
            chosen_merchant_reference=None,
            current_arrangement_reference=None,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.dinner_cases[case_reference] = case
        self.config.roster_pins[f"{case_reference}::{roster_version_reference}"] = pin
        self._append_event(
            case_reference,
            "case_opened",
            ["case_status", "pinned_roster_version_reference"],
            note=f"{roster_version_reference} pinned with {headcount} attending",
        )
        return {"case": self._case_out(case), "roster_pin": self._pin_out(pin)}

    @tool
    def get_dinner_case(self, case_reference: str) -> dict:
        """Reads one dinner case end to end.

        Pure read keyed by case_reference: derived party constraints, active and superseded roster
        pins, the shortlist comparison, the active menu citation with dish lines and recipes,
        table answers, package acceptances, delivery records, arrangements and the visit review.
        Never changes state.

        Args:
            case_reference: Case identifier from open_dinner_case or list_dinner_cases.

        Returns:
            dict: the case header plus roster_pins, shortlist, menu_citation, menu_citations,
            table_answers, package_acceptances, delivery_records, arrangements and visit_review,
            or an error object when the case is unknown.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        pins = sorted(self._case_records(case_reference, "roster_pins"), key=lambda r: r.pinned_at)
        citations = sorted(self._case_records(case_reference, "menu_citations"), key=lambda r: r.cited_at)
        answers = sorted(self._case_records(case_reference, "table_answers"), key=lambda r: r.recorded_at)
        acceptances = sorted(
            self._case_records(case_reference, "package_acceptances"), key=lambda r: r.recorded_at
        )
        deliveries = sorted(self._case_records(case_reference, "delivery_records"), key=lambda r: r.recorded_at)
        arrangements = sorted(
            self._case_records(case_reference, "arrangements"), key=lambda r: r.arrangement_reference
        )
        reviews = sorted(self._case_records(case_reference, "visit_reviews"), key=lambda r: r.submitted_at)
        active_citation = self._active_citation(case_reference)
        return {
            "case": self._case_out(case),
            "roster_pins": [self._pin_out(pin) for pin in pins],
            "shortlist": [self._shortlist_out(entry) for entry in self._shortlist(case_reference)],
            "menu_citation": self._citation_out(active_citation) if active_citation else None,
            "menu_citations": [self._citation_out(row) for row in citations],
            "table_answers": [self._answer_out(row) for row in answers],
            "package_acceptances": [self._acceptance_out(row) for row in acceptances],
            "delivery_records": [self._delivery_out(row) for row in deliveries],
            "arrangements": [self._arrangement_out(row) for row in arrangements],
            "visit_review": self._review_out(reviews[-1]) if reviews else None,
        }

    @tool
    def list_dinner_cases(
        self,
        case_status: Optional[str] = None,
        dinner_date: Optional[str] = None,
        merchant_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Lists dinner cases by status, dinner date or chosen merchant.

        Pure read; filters combine with AND and results are ordered newest dinner_date first.

        Args:
            case_status: unconfirmed, confirmed or blocked_by_dietary_conflict.
            dinner_date: Service date as YYYY-MM-DD in America/New_York.
            merchant_reference: Chosen merchant reference, e.g. MCH-BELLWETHER.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of cases to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and items, each a compact case header with case_reference and
            case_status for the next call, or an error object.
        """
        if case_status is not None:
            if not isinstance(case_status, str) or case_status not in CASE_STATUSES:
                return refusal(
                    "invalid_request",
                    "case_status must be one of unconfirmed, confirmed, blocked_by_dietary_conflict",
                    "case_status",
                )
        if dinner_date is not None:
            day = parse_day(dinner_date) if isinstance(dinner_date, str) else None
            if day is None:
                return refusal(
                    "invalid_request", "dinner_date must be a calendar date as YYYY-MM-DD", "dinner_date"
                )
            dinner_date = day.isoformat()
        if merchant_reference is not None and not isinstance(merchant_reference, str):
            return refusal(
                "invalid_request", "merchant_reference must be a string", "merchant_reference"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return refusal("invalid_request", "limit must be an integer from 1 to 100", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return refusal("invalid_request", "offset must be an integer of 0 or more", "offset")
        rows = list(self.config.dinner_cases.values())
        if case_status is not None:
            rows = [row for row in rows if row.case_status == case_status]
        if dinner_date is not None:
            rows = [row for row in rows if row.dinner_date == dinner_date]
        if merchant_reference is not None:
            rows = [row for row in rows if row.chosen_merchant_reference == merchant_reference]
        rows.sort(key=lambda row: (row.dinner_date, row.case_reference), reverse=True)
        window = rows[offset: offset + limit]
        items = []
        for row in window:
            items.append(
                {
                    "case_reference": row.case_reference,
                    "dinner_date": row.dinner_date,
                    "window_start_local": row.window_start_local,
                    "window_end_local": row.window_end_local,
                    "headcount": row.headcount,
                    "cap_per_head_usd": row.cap_per_head_usd,
                    "case_status": row.case_status,
                    "chosen_merchant_reference": row.chosen_merchant_reference,
                    "current_arrangement_reference": row.current_arrangement_reference,
                }
            )
        return {"total": len(rows), "limit": limit, "offset": offset, "items": items}

    @tool
    def repin_roster_version(
        self,
        case_reference: str,
        roster_version_reference: str,
        roster_issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        roster_members: List[Dict[str, object]],
    ) -> dict:
        """Pins a newer ClubRoster roster version and re-derives the case's party constraints.

        The active pin becomes superseded and a new active pin is created. When headcount,
        requirement counts or the minimum ceiling change, the active or blocked arrangement, the
        accepted table answer and any package acceptance seated on it are superseded and the case
        returns to unconfirmed until a matching reservation and acceptance exist again.

        Args:
            case_reference: Case to re-pin, from open_dinner_case or list_dinner_cases.
            roster_version_reference: New ClubRoster roster version reference.
            roster_issued_at: UTC date-time the new version was issued; later than the pinned one
                and not later than now.
            roster_members: Members of the new version with person_reference,
                dietary_requirement_codes and per_dinner_ceiling_usd.

        Returns:
            dict: the re-derived case plus superseded_arrangement_reference,
            superseded_table_answer_reference and superseded_package_acceptance_reference, or an
            error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        active = self._active_pin(case_reference)
        if not isinstance(roster_version_reference, str) or not roster_version_reference.strip():
            return refusal(
                "invalid_request", "roster_version_reference must be a non-empty string", "roster_version_reference"
            )
        if active is not None and roster_version_reference == active.roster_version_reference:
            return refusal(
                "invalid_request",
                "roster_version_reference is already the active pin; supply the newer version reference",
                "roster_version_reference",
            )
        issued = parse_instant(roster_issued_at) if isinstance(roster_issued_at, str) else None
        if issued is None:
            return refusal("invalid_request", "roster_issued_at must be an ISO-8601 date-time", "roster_issued_at")
        now = parse_instant(self.config.current_time)
        if now is not None and issued > now:
            return refusal("invalid_request", "roster_issued_at is later than the current time", "roster_issued_at")
        if active is not None:
            pinned_at = parse_instant(active.issued_at)
            if pinned_at is not None and issued <= pinned_at:
                return refusal(
                    "invalid_request",
                    "roster_issued_at must be later than the pinned roster version",
                    "roster_issued_at",
                )
        members, member_error = self._validate_members(roster_members)
        if member_error is not None:
            return member_error
        if f"{case_reference}::{roster_version_reference}" in self.config.roster_pins:
            return refusal(
                "invalid_request",
                "roster_version_reference was already pinned on this case",
                "roster_version_reference",
            )

        headcount, cap, total, counts = self._derive(members)
        changed = (
            active is None
            or active.attending_count != headcount
            or active.requirement_counts != counts
            or dec(active.minimum_ceiling_usd) != dec(cap)
        )
        pin = RosterPin(
            roster_version_reference=roster_version_reference,
            dinner_date=case.dinner_date,
            issued_at=roster_issued_at,
            attending_count=headcount,
            members=members,
            minimum_ceiling_usd=cap,
            requirement_counts=counts,
            pinned_at=self._now(),
            status="active",
            superseded_by_reference=None,
        )
        if active is not None:
            active.status = "superseded"
            active.superseded_by_reference = roster_version_reference
        self.config.roster_pins[f"{case_reference}::{roster_version_reference}"] = pin
        self._recompute_case(case, pin)
        self._append_event(
            case_reference,
            "roster_repinned",
            ["pinned_roster_version_reference", "headcount", "cap_per_head_usd", "cap_party_total_usd"],
            note=f"{roster_version_reference} pinned with {headcount} attending",
        )

        superseded_arrangement = None
        superseded_answer = None
        superseded_acceptance = None
        if changed:
            superseded_arrangement = self._supersede_arrangement(case, "roster_repinned")
            answer = self._active_answer(case_reference)
            if answer is not None and answer.outcome == "accepted":
                answer.status = "superseded"
                superseded_answer = answer.reservation_reference
            for row in self._case_records(case_reference, "package_acceptances"):
                if row.status == "active" and row.headcount != headcount:
                    row.status = "superseded"
                    if superseded_acceptance is None:
                        superseded_acceptance = row.acceptance_reference
            case.updated_at = self._now()
        return {
            "case": self._case_out(case),
            "roster_pin": self._pin_out(pin),
            "superseded_arrangement_reference": superseded_arrangement,
            "superseded_table_answer_reference": superseded_answer,
            "superseded_package_acceptance_reference": superseded_acceptance,
        }

    @tool
    def update_case_header(
        self,
        case_reference: str,
        dinner_date: Optional[str] = None,
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
        target_seating_time_local: Optional[str] = None,
    ) -> dict:
        """Corrects a wrongly opened case's dinner date, window or requested seating time.

        Headcount and the cap stay derived from the roster pin and cannot be passed here. A dinner
        date or seating-time change supersedes active table answers and the package acceptances
        seated on them; any active or blocked arrangement becomes superseded and the case returns
        to unconfirmed.

        Args:
            case_reference: Case to correct.
            dinner_date: Corrected service date as YYYY-MM-DD in America/New_York.
            window_start_local: Corrected window start in HH:MM local.
            window_end_local: Corrected window end in HH:MM local.
            target_seating_time_local: Corrected requested seating time in HH:MM local.

        Returns:
            dict: the corrected case plus superseded_arrangement_reference,
            superseded_table_answers and superseded_package_acceptances, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if all(
            value is None
            for value in (dinner_date, window_start_local, window_end_local, target_seating_time_local)
        ):
            return refusal(
                "invalid_request",
                "supply at least one of dinner_date, window_start_local, window_end_local or "
                "target_seating_time_local",
                "dinner_date",
            )
        case = self.config.dinner_cases[case_reference]
        new_day = case.dinner_date
        if dinner_date is not None:
            day = parse_day(dinner_date) if isinstance(dinner_date, str) else None
            if day is None:
                return refusal(
                    "invalid_request", "dinner_date must be a calendar date as YYYY-MM-DD", "dinner_date"
                )
            today = self._now_local_day()
            if today is not None and day < today:
                return refusal(
                    "invalid_request",
                    "dinner_date must not precede the current America/New_York date",
                    "dinner_date",
                )
            new_day = day.isoformat()
        new_start = case.window_start_local
        if window_start_local is not None:
            parsed = parse_clock(window_start_local)
            if parsed is None:
                return refusal(
                    "invalid_request", "window_start_local must be a 24-hour HH:MM time", "window_start_local"
                )
            new_start = parsed
        new_end = case.window_end_local
        if window_end_local is not None:
            parsed = parse_clock(window_end_local)
            if parsed is None:
                return refusal(
                    "invalid_request", "window_end_local must be a 24-hour HH:MM time", "window_end_local"
                )
            new_end = parsed
        new_seating = case.target_seating_time_local
        if target_seating_time_local is not None:
            parsed = parse_clock(target_seating_time_local)
            if parsed is None:
                return refusal(
                    "invalid_request",
                    "target_seating_time_local must be a 24-hour HH:MM time",
                    "target_seating_time_local",
                )
            new_seating = parsed
        if new_start >= new_end:
            return refusal(
                "invalid_request", "window_start_local must be earlier than window_end_local", "window_start_local"
            )
        if not (new_start <= new_seating < new_end):
            return refusal(
                "invalid_request",
                "target_seating_time_local must fall inside the case window",
                "target_seating_time_local",
            )

        party_changed = new_day != case.dinner_date or new_seating != case.target_seating_time_local
        case.dinner_date = new_day
        case.window_start_local = new_start
        case.window_end_local = new_end
        case.target_seating_time_local = new_seating
        case.updated_at = self._now()
        superseded_answers: List[str] = []
        superseded_acceptances: List[str] = []
        superseded_arrangement = None
        if party_changed:
            for answer in self._case_records(case_reference, "table_answers"):
                if answer.status == "active":
                    answer.status = "superseded"
                    if answer.reservation_reference:
                        superseded_answers.append(answer.reservation_reference)
            for row in self._case_records(case_reference, "package_acceptances"):
                if row.status == "active":
                    row.status = "superseded"
                    superseded_acceptances.append(row.acceptance_reference)
            superseded_arrangement = self._supersede_arrangement(case, "header_corrected")
        self._append_event(
            case_reference,
            "header_corrected",
            [
                "dinner_date",
                "window_start_local",
                "window_end_local",
                "target_seating_time_local",
            ],
            note=f"window {new_start}-{new_end} on {new_day}",
        )
        return {
            "case": self._case_out(case),
            "superseded_arrangement_reference": superseded_arrangement,
            "superseded_table_answers": sorted(superseded_answers),
            "superseded_package_acceptances": sorted(superseded_acceptances),
        }

    # -- merchant comparison ---------------------------------------------

    @tool
    def record_merchant_profile(self, case_reference: str, merchant_reference: str) -> dict:
        """Records one dining-guide merchant on the case's shortlist with its published comparison facts.

        Copies display name, address, neighbourhood, cuisine, delivery coverage and fee, radius,
        rating, review count, review visit dates and profile source version from the index and
        stamps profile_read_at with the current time; caller-supplied ratings or fees are not
        accepted. A merchant already shortlisted is refreshed in place and keeps its status.

        Args:
            case_reference: Case receiving the shortlist entry.
            merchant_reference: Merchant identifier from get_reference_data's merchants list.

        Returns:
            dict: the shortlist_entry with rating, review_count, review_visit_dates, delivery terms
            and shortlist_status, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        merchant = self._merchant(merchant_reference) if isinstance(merchant_reference, str) else None
        if merchant is None:
            return refusal(
                "not_found",
                "no merchant with that merchant_reference in the dining guide",
                "merchant_reference",
            )
        case = self.config.dinner_cases[case_reference]
        key = f"{case_reference}::{merchant_reference}"
        existing = self.config.shortlist_entries.get(key)
        facts = merchant.model_dump()
        if existing is not None:
            merged_dates = list(facts["review_visit_dates"])
            extra_dates = [d for d in existing.review_visit_dates if d not in merged_dates]
            merged_dates.extend(extra_dates)
            existing.display_name = facts["display_name"]
            existing.street_address = facts["street_address"]
            existing.neighbourhood = facts["neighbourhood"]
            existing.cuisine = facts["cuisine"]
            existing.delivery_coverage = facts["delivery_coverage"]
            existing.delivery_fee_usd = facts["delivery_fee_usd"]
            existing.delivery_radius_km = facts["delivery_radius_km"]
            existing.rating = facts["rating"]
            existing.review_count = max(
                int(facts["review_count"]) + len(extra_dates), existing.review_count
            )
            existing.review_visit_dates = merged_dates
            existing.profile_read_at = self._now()
            existing.profile_source_version = facts["profile_source_version"]
            existing.updated_at = self._now()
            entry = existing
        else:
            entry = MerchantShortlistEntry(
                merchant_reference=facts["merchant_reference"],
                display_name=facts["display_name"],
                street_address=facts["street_address"],
                neighbourhood=facts["neighbourhood"],
                cuisine=facts["cuisine"],
                delivery_coverage=facts["delivery_coverage"],
                delivery_fee_usd=facts["delivery_fee_usd"],
                delivery_radius_km=facts["delivery_radius_km"],
                rating=facts["rating"],
                review_count=facts["review_count"],
                review_visit_dates=list(facts["review_visit_dates"]),
                profile_read_at=self._now(),
                profile_source_version=facts["profile_source_version"],
                shortlist_status="shortlisted",
                recorded_at=self._now(),
                updated_at=self._now(),
            )
            self.config.shortlist_entries[key] = entry
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "merchant_recorded",
            ["shortlist"],
            note=f"{merchant_reference} {entry.shortlist_status}",
        )
        return {"shortlist_entry": self._shortlist_out(entry)}

    @tool
    def choose_merchant(self, case_reference: str, merchant_reference: str) -> dict:
        """Marks one shortlisted merchant as the case's chosen merchant and sets the previous one aside.

        The chosen merchant is the only source of table, package, delivery and menu records for the
        case. When the choice actually changes, references belonging to the previous merchant are
        retired: the active arrangement, table answers, package acceptances and delivery records are
        superseded, the menu citation is superseded with no replacement, and the case returns to
        unconfirmed. Re-choosing the current merchant is a no-op.

        Args:
            case_reference: Case whose shortlist decision changes.
            merchant_reference: Shortlist entry to choose, as recorded by record_merchant_profile.

        Returns:
            dict: the case header, the shortlist with each entry's status, and the superseded
            arrangement and menu version references, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if not isinstance(merchant_reference, str) or not merchant_reference.strip():
            return refusal("invalid_request", "merchant_reference must be a non-empty string", "merchant_reference")
        case = self.config.dinner_cases[case_reference]
        key = f"{case_reference}::{merchant_reference}"
        target = self.config.shortlist_entries.get(key)
        if target is None:
            return refusal(
                "not_found", "merchant_reference is not on this case's shortlist", "merchant_reference"
            )
        if case.chosen_merchant_reference == merchant_reference and target.shortlist_status == "chosen":
            return {
                "case": self._case_out(case),
                "shortlist": [
                    {"merchant_reference": row.merchant_reference, "shortlist_status": row.shortlist_status}
                    for row in self._shortlist(case_reference)
                ],
                "superseded_arrangement_reference": None,
                "superseded_menu_version_reference": None,
            }

        previous = case.chosen_merchant_reference
        for row in self._case_records(case_reference, "shortlist_entries"):
            if row.merchant_reference == merchant_reference:
                row.shortlist_status = "chosen"
                row.updated_at = self._now()
            elif row.shortlist_status == "chosen":
                row.shortlist_status = "set_aside"
                row.updated_at = self._now()
        case.chosen_merchant_reference = merchant_reference
        case.updated_at = self._now()

        superseded_arrangement = None
        superseded_menu = None
        if previous is not None and previous != merchant_reference:
            superseded_arrangement = self._supersede_arrangement(case, "merchant_changed")
            for answer in self._case_records(case_reference, "table_answers"):
                if answer.status == "active":
                    answer.status = "superseded"
            for row in self._case_records(case_reference, "package_acceptances"):
                if row.status == "active":
                    row.status = "superseded"
            for row in self._case_records(case_reference, "delivery_records"):
                if row.status == "active":
                    row.status = "superseded"
            citation = self._active_citation(case_reference)
            if citation is not None:
                citation.status = "superseded"
                citation.superseded_by_reference = None
                superseded_menu = citation.menu_version_reference
            case.current_menu_version_reference = None
            case.updated_at = self._now()
        self._append_event(
            case_reference,
            "merchant_change",
            ["chosen_merchant_reference", "current_menu_version_reference"],
            note=f"chosen {merchant_reference}" + (f" replacing {previous}" if previous else ""),
        )
        return {
            "case": self._case_out(case),
            "shortlist": [
                {"merchant_reference": row.merchant_reference, "shortlist_status": row.shortlist_status}
                for row in self._shortlist(case_reference)
            ],
            "superseded_arrangement_reference": superseded_arrangement,
            "superseded_menu_version_reference": superseded_menu,
        }

    @tool
    def cite_menu_version(self, case_reference: str, menu_version_reference: str) -> dict:
        """Cites one published MenuBoard menu version on the case.

        Copies the version number, publication time, service day, per-head price, dish lines with
        allergen codes and the recipes from the published menu; caller-supplied prices or allergen
        codes are not accepted. The new citation becomes active and the previous one superseded.
        Package acceptances and delivery records resting on another version become stale, and any
        active arrangement is superseded, returning the case to unconfirmed.

        Args:
            case_reference: Case receiving the citation.
            menu_version_reference: Menu version reference from get_reference_data's menu_versions.

        Returns:
            dict: the menu_citation, the case header and the superseded menu version plus any stale
            package acceptances and delivery records, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return refusal(
                "not_found",
                "choose a merchant before citing a menu version",
                "menu_version_reference",
            )
        version = self._menu_version(menu_version_reference) if isinstance(menu_version_reference, str) else None
        if version is None or version["merchant_reference"] != case.chosen_merchant_reference:
            return refusal(
                "not_found",
                "no published menu version with that reference for the chosen merchant",
                "menu_version_reference",
            )
        published = parse_instant(version["published_at"])
        now = parse_instant(self.config.current_time)
        if published is not None and now is not None and published > now:
            return refusal(
                "not_found",
                "that menu version is not published yet",
                "menu_version_reference",
            )
        active = self._active_citation(case_reference)
        if active is not None and active.menu_version_reference == menu_version_reference:
            return {
                "menu_citation": self._citation_out(active),
                "case": self._case_out(case),
                "superseded_menu_version_reference": None,
                "stale_package_acceptances": [],
                "stale_delivery_records": [],
            }

        citation = MenuCitation(
            menu_version_reference=version["menu_version_reference"],
            merchant_reference=version["merchant_reference"],
            version_number=version["version_number"],
            published_at=version["published_at"],
            service_day=version["service_day"],
            per_head_price_usd=version["per_head_price_usd"],
            dish_lines=[DishLine(**copy.deepcopy(line)) for line in version["dish_lines"]],
            recipes=[Recipe(**copy.deepcopy(recipe)) for recipe in version["recipes"]],
            cited_at=self._now(),
            status="active",
            superseded_by_reference=None,
        )
        superseded_menu = None
        if active is not None:
            active.status = "superseded"
            active.superseded_by_reference = menu_version_reference
            superseded_menu = active.menu_version_reference
        self.config.menu_citations[f"{case_reference}::{menu_version_reference}"] = citation
        case.current_menu_version_reference = menu_version_reference
        case.updated_at = self._now()

        stale_acceptances: List[str] = []
        stale_deliveries: List[str] = []
        for row in self._case_records(case_reference, "package_acceptances"):
            if row.status == "active" and row.menu_version_reference != menu_version_reference:
                row.status = "stale_menu_version"
                stale_acceptances.append(row.acceptance_reference)
        for row in self._case_records(case_reference, "delivery_records"):
            if row.status == "active" and row.menu_version_reference != menu_version_reference:
                row.status = "stale_menu_version"
                stale_deliveries.append(row.delivery_reference)
        superseded_arrangement = None
        if superseded_menu is not None and superseded_menu != menu_version_reference:
            superseded_arrangement = self._supersede_arrangement(case, "menu_recited")
        self._append_event(
            case_reference,
            "menu_cited",
            ["current_menu_version_reference"],
            note=f"cited {menu_version_reference}",
        )
        return {
            "menu_citation": self._citation_out(citation),
            "case": self._case_out(case),
            "superseded_menu_version_reference": superseded_menu,
            "superseded_arrangement_reference": superseded_arrangement,
            "stale_package_acceptances": sorted(stale_acceptances),
            "stale_delivery_records": sorted(stale_deliveries),
        }

    @tool
    def record_table_answer(
        self,
        case_reference: str,
        outcome: Literal["accepted", "declined"],
        service_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        reservation_reference: Optional[str] = None,
        seating_time_local: Optional[str] = None,
        party_size: Optional[int] = None,
        room: Optional[str] = None,
        refusal_reason_code: Optional[Literal["no_table_for_party"]] = None,
    ) -> dict:
        """Transcribes the reservations host's answer for the case's party.

        An accepted answer fixes seats, headcount and seating time and must match the case dinner
        date, target seating time and headcount; it carries no menu price and no voucher terms. A
        decline must carry reason code no_table_for_party and no reservation reference. The new
        answer becomes active and earlier answers are superseded; a decline that replaces an
        accepted reservation also supersedes the arrangement and package acceptance resting on it.

        Args:
            case_reference: Case the answer belongs to.
            outcome: accepted or declined.
            service_date: Service date of the answer as YYYY-MM-DD; must equal the case dinner_date.
            reservation_reference: Reference issued by the reservations host; accepted only.
            seating_time_local: Seating time in HH:MM local; accepted only, equals the target time.
            party_size: Party size fixed by the reservation; accepted only, equals the headcount.
            room: Room assigned by the host; accepted only.
            refusal_reason_code: no_table_for_party for a decline.

        Returns:
            dict: the table_answer, the case status and the superseded answer, package acceptance
            and arrangement references, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if outcome not in ("accepted", "declined"):
            return refusal("invalid_request", "outcome must be accepted or declined", "outcome")
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return refusal(
                "invalid_request", "choose a merchant before recording a table answer", "case_reference"
            )
        day = parse_day(service_date) if isinstance(service_date, str) else None
        if day is None:
            return refusal("invalid_request", "service_date must be a calendar date as YYYY-MM-DD", "service_date")
        if day.isoformat() != case.dinner_date:
            return refusal(
                "invalid_request",
                f"service_date must equal the case dinner_date of {case.dinner_date}",
                "service_date",
            )

        if outcome == "accepted":
            if refusal_reason_code is not None:
                return refusal(
                    "invalid_request", "refusal_reason_code must be omitted for an accepted answer", "refusal_reason_code"
                )
            if not isinstance(reservation_reference, str) or not reservation_reference.strip():
                return refusal(
                    "invalid_request",
                    "reservation_reference is required for an accepted answer",
                    "reservation_reference",
                )
            seating = parse_clock(seating_time_local)
            if seating is None:
                return refusal(
                    "invalid_request",
                    "seating_time_local is required for an accepted answer as HH:MM local",
                    "seating_time_local",
                )
            if seating != case.target_seating_time_local:
                return refusal(
                    "invalid_request",
                    f"seating_time_local must equal the case target seating time of "
                    f"{case.target_seating_time_local}",
                    "seating_time_local",
                )
            if not isinstance(party_size, int) or isinstance(party_size, bool):
                return refusal(
                    "invalid_request", "party_size is required for an accepted answer as an integer", "party_size"
                )
            if party_size != case.headcount:
                return refusal(
                    "invalid_request",
                    f"party_size must equal the case headcount of {case.headcount}",
                    "party_size",
                )
            if not isinstance(room, str) or not room.strip():
                return refusal(
                    "invalid_request", "room is required for an accepted answer", "room"
                )
            for row in self._case_records(case_reference, "table_answers"):
                if row.reservation_reference == reservation_reference and row.invalidated_by_decline:
                    return refusal(
                        "invalid_request",
                        "that reservation reference was declined and cannot be reused",
                        "reservation_reference",
                    )
            answer = TableReference(
                reservation_reference=reservation_reference,
                merchant_reference=case.chosen_merchant_reference,
                service_date=day.isoformat(),
                seating_time_local=seating,
                party_size=party_size,
                room=room,
                outcome="accepted",
                refusal_reason_code=None,
                status="active",
                recorded_at=self._now(),
            )
        else:
            if refusal_reason_code != "no_table_for_party":
                return refusal(
                    "invalid_request",
                    "refusal_reason_code must be no_table_for_party for a decline",
                    "refusal_reason_code",
                )
            for field_name, value in (
                ("reservation_reference", reservation_reference),
                ("seating_time_local", seating_time_local),
                ("party_size", party_size),
                ("room", room),
            ):
                if value is not None:
                    return refusal(
                        "invalid_request",
                        f"{field_name} must be omitted for a declined answer",
                        field_name,
                    )
            answer = TableReference(
                reservation_reference=None,
                merchant_reference=case.chosen_merchant_reference,
                service_date=day.isoformat(),
                seating_time_local=None,
                party_size=None,
                room=None,
                outcome="declined",
                refusal_reason_code="no_table_for_party",
                status="active",
                recorded_at=self._now(),
            )

        previous = self._active_answer(case_reference)
        superseded_answer = None
        superseded_acceptance = None
        superseded_arrangement = None
        if previous is not None:
            previous.status = "superseded"
            superseded_answer = previous.reservation_reference
            if outcome == "declined" and previous.outcome == "accepted":
                previous.invalidated_by_decline = True
                for row in self._case_records(case_reference, "package_acceptances"):
                    if row.status == "active" and row.seated_reservation_reference == previous.reservation_reference:
                        row.status = "superseded"
                        superseded_acceptance = row.acceptance_reference
                superseded_arrangement = self._supersede_arrangement(case, "peer_cancelled")
        self.config.table_answers[f"{case_reference}::{answer.recorded_at}::{len(self._case_records(case_reference, 'table_answers'))}"] = answer
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "table_answered",
            ["table_answers", "case_status"],
            reason_code=answer.refusal_reason_code,
            note=(answer.reservation_reference or "declined") + f" {answer.outcome}",
        )
        return {
            "table_answer": self._answer_out(answer),
            "case": self._case_out(case),
            "superseded_table_answer_reference": superseded_answer,
            "superseded_package_acceptance_reference": superseded_acceptance,
            "superseded_arrangement_reference": superseded_arrangement,
        }

    # -- package acceptance ----------------------------------------------

    @tool
    def record_package_acceptance(
        self,
        case_reference: str,
        acceptance_reference: str,
        package_offer_reference: str,
        seated_reservation_reference: str,
    ) -> dict:
        """Transcribes the private-events manager's package acceptance for the case.

        The acceptance is the fact that fixes headcount, per-head price, party total and voucher
        terms. It must name the case's active accepted reservation and rest on the published offer
        whose menu version is the case's active citation; per-head price, party total, voucher
        terms and menu version are copied from the published offer, never supplied by the caller.
        A declined table answer blocks the acceptance, so the coordinator must go to delivery.

        Args:
            case_reference: Case receiving the acceptance.
            acceptance_reference: Reference issued by the private-events manager.
            package_offer_reference: Offer reference from get_reference_data's package_offers.
            seated_reservation_reference: Reservation the package seats; must match the case's
                active accepted table answer.

        Returns:
            dict: the package_acceptance with voucher terms, the case headcount and cap, and any
            superseded acceptance reference, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return refusal(
                "invalid_state", "choose a merchant before recording a package acceptance", "case_reference"
            )
        for name, value in (
            ("acceptance_reference", acceptance_reference),
            ("package_offer_reference", package_offer_reference),
            ("seated_reservation_reference", seated_reservation_reference),
        ):
            if not isinstance(value, str) or not value.strip():
                return refusal("invalid_request", f"{name} must be a non-empty string", name)
        answer = self._active_answer(case_reference)
        if answer is not None and answer.outcome == "declined":
            return refusal(
                "no_table_for_party",
                "a package cannot be seated on a declined table answer",
                "seated_reservation_reference",
            )
        if answer is None or answer.outcome != "accepted":
            return refusal(
                "invalid_state",
                "record an accepted table answer before the package acceptance",
                "seated_reservation_reference",
            )
        if answer.service_date != case.dinner_date or answer.seating_time_local != case.target_seating_time_local:
            return refusal(
                "invalid_state",
                "the active table answer does not match the case date window and seating time",
                "seated_reservation_reference",
            )
        if answer.party_size != case.headcount:
            return refusal(
                "invalid_state",
                f"the active table answer seats {answer.party_size}, not the case headcount of "
                f"{case.headcount}",
                "seated_reservation_reference",
            )
        if answer.reservation_reference != seated_reservation_reference:
            return refusal(
                "invalid_request",
                f"seated_reservation_reference must match the active accepted reservation "
                f"{answer.reservation_reference}",
                "seated_reservation_reference",
            )
        offer = self._package_offer(package_offer_reference)
        if offer is None or offer["merchant_reference"] != case.chosen_merchant_reference:
            return refusal(
                "not_found",
                "no package offer with that reference for the chosen merchant",
                "package_offer_reference",
            )
        citation = self._active_citation(case_reference)
        if citation is None or citation.menu_version_reference != offer["menu_version_reference"]:
            return refusal(
                "menu_unavailable",
                "the package offer rests on a menu version the case has not cited",
                "package_offer_reference",
            )
        if offer["minimum_headcount"] > case.headcount:
            return refusal(
                "invalid_request",
                f"the package offer requires at least {offer['minimum_headcount']} guests, more than the case "
                f"headcount of {case.headcount}",
                "package_offer_reference",
            )
        for row in self._case_records(case_reference, "package_acceptances"):
            if row.acceptance_reference == acceptance_reference and row.status != "active":
                return refusal(
                    "invalid_request",
                    "that acceptance_reference was already recorded on this case and is no longer active",
                    "acceptance_reference",
                )
        per_head = dec(offer["per_head_usd"])
        party_total = money(per_head * case.headcount)
        terms = offer["voucher_terms"]
        acceptance = PackageAcceptance(
            acceptance_reference=acceptance_reference,
            package_offer_reference=offer["package_offer_reference"],
            menu_version_reference=offer["menu_version_reference"],
            merchant_reference=offer["merchant_reference"],
            headcount=case.headcount,
            per_head_usd=money(per_head),
            party_total_usd=party_total,
            voucher_terms=VoucherTerms(**copy.deepcopy(terms)),
            seated_reservation_reference=seated_reservation_reference,
            status="active",
            recorded_at=self._now(),
        )
        previous = self._active_acceptance(case_reference)
        superseded = None
        if previous is not None:
            previous.status = "superseded"
            superseded = previous.acceptance_reference
        count = len(self._case_records(case_reference, "package_acceptances"))
        self.config.package_acceptances[f"{case_reference}::{acceptance_reference}::{count}"] = acceptance
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "package_accepted",
            ["package_acceptances"],
            note=f"{acceptance_reference} {money(per_head)} per head for {case.headcount}",
        )
        return {
            "package_acceptance": self._acceptance_out(acceptance),
            "case": self._case_out(case),
            "superseded_package_acceptance_reference": superseded,
        }

    # -- delivery --------------------------------------------------------

    def _delivery_lines(self, citation: MenuCitation) -> List[DeliveryLine]:
        return [
            DeliveryLine(
                dish_name=line.dish_name,
                per_head_price_usd=citation.per_head_price_usd,
                allergen_codes=list(line.allergen_codes),
                is_vegetarian=line.is_vegetarian,
            )
            for line in citation.dish_lines
        ]

    def _delivery_totals(
        self, citation: MenuCitation, headcount: int, fee: float, substitutions: List[Substitution]
    ) -> Tuple[float, float]:
        delta = sum((dec(row.per_head_delta_usd) for row in substitutions), Decimal("0"))
        subtotal = money((dec(citation.per_head_price_usd) + delta) * headcount)
        owed = money(dec(subtotal) + dec(fee))
        return subtotal, owed

    def _delivery_preconditions(self, case_reference: str) -> Tuple[Optional[dict], Optional[DinnerCase], Optional[MenuCitation], Optional[MerchantShortlistEntry]]:
        error = self._case_refusal(case_reference)
        if error is not None:
            return error, None, None, None
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return (
                refusal("invalid_state", "choose a merchant before recording delivery", "case_reference"),
                None,
                None,
                None,
            )
        citation = self._active_citation(case_reference)
        if citation is None:
            return (
                refusal("menu_unavailable", "cite a menu version before recording delivery", "case_reference"),
                None,
                None,
                None,
            )
        entry = self.config.shortlist_entries.get(f"{case_reference}::{case.chosen_merchant_reference}")
        if entry is None or entry.delivery_radius_km <= 0:
            return (
                refusal(
                    "outside_delivery_window",
                    "the chosen merchant publishes no delivery coverage",
                    "delivery_address",
                ),
                None,
                None,
                None,
            )
        return None, case, citation, entry

    def _delivery_window(self, window_start_local, window_end_local) -> Tuple[Optional[str], Optional[str], Optional[dict]]:
        start = parse_clock(window_start_local)
        if start is None:
            return None, None, refusal(
                "invalid_request", "window_start_local must be a 24-hour HH:MM time", "window_start_local"
            )
        end = parse_clock(window_end_local)
        if end is None:
            return None, None, refusal(
                "invalid_request", "window_end_local must be a 24-hour HH:MM time", "window_end_local"
            )
        if start >= end:
            return None, None, refusal(
                "invalid_request",
                "window_start_local must be earlier than window_end_local",
                "window_start_local",
            )
        return start, end, None

    @tool
    def record_delivery_estimate(
        self,
        case_reference: str,
        estimate_reference: str,
        delivery_address: str,
        window_start_local: str,
        window_end_local: str,
    ) -> dict:
        """Records the delivery expediter's priced comparison for the cited menu version.

        An estimate is not an order and can never confirm the case. Item lines, headcount,
        subtotal, delivery fee and amount owed are derived from the cited menu version and the
        merchant's published fee; only the estimate reference, address and promised window are
        transcribed. The window is stored as given and confirm_arrangement applies the case-window
        check later.

        Args:
            case_reference: Case receiving the estimate.
            estimate_reference: Reference issued by the delivery expediter.
            delivery_address: Delivery address as quoted, e.g. 743 Haywood Road, West Asheville.
            window_start_local: Promised window start in HH:MM local, e.g. 19:15.
            window_end_local: Promised window end in HH:MM local, e.g. 19:45.

        Returns:
            dict: the delivery_record with lines, subtotal_usd, delivery_fee_usd,
            amount_owed_usd and the promised window, plus superseded_delivery_reference, or an
            error object.
        """
        error, case, citation, entry = self._delivery_preconditions(case_reference)
        if error is not None:
            return error
        for name, value in (
            ("estimate_reference", estimate_reference),
            ("delivery_address", delivery_address),
        ):
            if not isinstance(value, str) or not value.strip():
                return refusal("invalid_request", f"{name} must be a non-empty string", name)
        start, end, window_error = self._delivery_window(window_start_local, window_end_local)
        if window_error is not None:
            return window_error
        lines = self._delivery_lines(citation)
        subtotal, owed = self._delivery_totals(citation, case.headcount, entry.delivery_fee_usd, [])
        record = DeliveryRecord(
            delivery_reference=estimate_reference,
            kind="estimate",
            merchant_reference=case.chosen_merchant_reference,
            menu_version_reference=citation.menu_version_reference,
            delivery_address=delivery_address,
            headcount=case.headcount,
            lines=lines,
            substitutions=[],
            delivery_fee_usd=entry.delivery_fee_usd,
            subtotal_usd=subtotal,
            amount_owed_usd=owed,
            window_start_local=start,
            window_end_local=end,
            payment_state=None,
            order_status=None,
            status="active",
            recorded_at=self._now(),
        )
        previous = self._active_delivery(case_reference, "estimate")
        superseded = None
        if previous is not None:
            previous.status = "superseded"
            superseded = previous.delivery_reference
        count = len(self._case_records(case_reference, "delivery_records"))
        self.config.delivery_records[f"{case_reference}::{estimate_reference}::{count}"] = record
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "delivery_recorded",
            ["delivery_records"],
            note=f"{estimate_reference} estimate {owed}",
        )
        return {"delivery_record": self._delivery_out(record), "superseded_delivery_reference": superseded}

    @tool
    def record_delivery_substitution(
        self,
        case_reference: str,
        order_reference: str,
        replaced_dish_names: List[str],
        replacement_dish_name: str,
        replacement_allergen_codes: List[AllergenCode],
        replacement_is_vegetarian: bool,
        per_head_delta_usd: float,
        window_start_local: str,
        window_end_local: str,
    ) -> dict:
        """Records the expediter's substitution on a delivery order.

        The replaced dishes leave the order and the replacement dish joins it with its allergen
        codes; the amount owed is re-derived as headcount x cited per-head price plus the per-head
        deltas x headcount plus the delivery fee, and the promised window becomes the supplied one.
        Any arrangement resting on the order is superseded and the case returns to unconfirmed so
        the revised amount and window can be re-checked against the cap and the dietary codes.

        Args:
            case_reference: Case holding the delivery order.
            order_reference: Delivery order reference from record_delivery_order.
            replaced_dish_names: Dish names currently served that the expediter removes.
            replacement_dish_name: Dish now served in their place.
            replacement_allergen_codes: Allergen codes of the replacement, from gluten, dairy,
                tree_nut.
            replacement_is_vegetarian: Whether the replacement dish is vegetarian.
            per_head_delta_usd: Price change per head in USD, non-zero, negative for a reduction.
            window_start_local: Revised promised window start in HH:MM local.
            window_end_local: Revised promised window end in HH:MM local.

        Returns:
            dict: the delivery_record with substitutions, revised subtotal_usd, amount_owed_usd and
            window, plus the case status and superseded arrangement reference, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        if not isinstance(order_reference, str) or not order_reference.strip():
            return refusal("invalid_request", "order_reference must be a non-empty string", "order_reference")
        record = self._delivery_by_reference(case_reference, order_reference)
        if record is None or record.kind != "order":
            return refusal("not_found", "no delivery order with that reference on this case", "order_reference")
        if record.status != "active":
            return refusal("invalid_state", "that delivery order is no longer active", "order_reference")
        if record.order_status not in ("placed", "confirmed"):
            return refusal(
                "invalid_state",
                "substitutions may only be recorded while the order is placed or confirmed",
                "order_reference",
            )
        if not isinstance(replaced_dish_names, list) or not replaced_dish_names:
            return refusal(
                "invalid_request",
                "replaced_dish_names must be a non-empty array of dish names",
                "replaced_dish_names",
            )
        served_names = [line.dish_name for line in record.lines]
        already_replaced: List[str] = []
        for row in record.substitutions:
            already_replaced.extend(row.replaced_dish_names)
        seen: List[str] = []
        for name in replaced_dish_names:
            if not isinstance(name, str) or not name.strip():
                return refusal(
                    "invalid_request",
                    "replaced_dish_names must contain non-empty dish names",
                    "replaced_dish_names",
                )
            if name not in served_names:
                return refusal(
                    "invalid_request",
                    f"{name} is not served on this order; served dishes are: {', '.join(served_names)}",
                    "replaced_dish_names",
                )
            if name in already_replaced:
                return refusal(
                    "invalid_request", f"{name} has already been substituted", "replaced_dish_names"
                )
            if name in seen:
                return refusal(
                    "invalid_request", f"{name} is listed twice in replaced_dish_names", "replaced_dish_names"
                )
            seen.append(name)
        if not isinstance(replacement_dish_name, str) or not replacement_dish_name.strip():
            return refusal(
                "invalid_request", "replacement_dish_name must be a non-empty string", "replacement_dish_name"
            )
        if replacement_dish_name in served_names and replacement_dish_name not in seen:
            return refusal(
                "invalid_request",
                "replacement_dish_name is already served on this order",
                "replacement_dish_name",
            )
        if not isinstance(replacement_allergen_codes, list):
            return refusal(
                "invalid_request", "replacement_allergen_codes must be an array", "replacement_allergen_codes"
            )
        cleaned_codes: List[str] = []
        for code in replacement_allergen_codes:
            if not isinstance(code, str) or code not in ALLERGEN_CODES:
                return refusal(
                    "invalid_request",
                    f"replacement_allergen_codes contains {code!r}; allowed values are gluten, dairy, tree_nut",
                    "replacement_allergen_codes",
                )
            if code not in cleaned_codes:
                cleaned_codes.append(code)
        if not isinstance(replacement_is_vegetarian, bool):
            return refusal(
                "invalid_request", "replacement_is_vegetarian must be a boolean", "replacement_is_vegetarian"
            )
        if not _finite(per_head_delta_usd) or dec(per_head_delta_usd) == 0:
            return refusal(
                "invalid_request", "per_head_delta_usd must be a non-zero USD amount", "per_head_delta_usd"
            )
        start, end, window_error = self._delivery_window(window_start_local, window_end_local)
        if window_error is not None:
            return window_error
        citation = self._active_citation(case_reference)
        if citation is None or citation.menu_version_reference != record.menu_version_reference:
            return refusal(
                "menu_unavailable",
                "the order does not rest on the case's active menu citation",
                "order_reference",
            )
        substitution = Substitution(
            replaced_dish_names=seen,
            replacement_dish_name=replacement_dish_name,
            replacement_allergen_codes=cleaned_codes,
            replacement_is_vegetarian=replacement_is_vegetarian,
            per_head_delta_usd=float(per_head_delta_usd),
            recorded_at=self._now(),
        )
        record.substitutions.append(substitution)
        subtotal, owed = self._delivery_totals(
            citation, record.headcount, record.delivery_fee_usd, record.substitutions
        )
        record.subtotal_usd = subtotal
        record.amount_owed_usd = owed
        record.window_start_local = start
        record.window_end_local = end
        superseded_arrangement = None
        arrangement = self._current_arrangement(case_reference)
        if (
            arrangement is not None
            and arrangement.status in ("active", "blocked_by_dietary_conflict")
            and arrangement.delivery_order_reference == order_reference
        ):
            superseded_arrangement = self._supersede_arrangement(case, "delivery_substituted")
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "delivery_substituted",
            ["delivery_records", "case_status"],
            note=f"{', '.join(seen)} replaced by {replacement_dish_name}",
        )
        return {
            "delivery_record": self._delivery_out(record),
            "case": self._case_out(case),
            "superseded_arrangement_reference": superseded_arrangement,
        }

    @tool
    def update_delivery_order_status(
        self,
        case_reference: str,
        order_reference: str,
        order_status: Literal["confirmed", "in_transit", "delivered", "cancelled"],
    ) -> dict:
        """Advances the transcribed delivery order status or cancels the order.

        Allowed transitions are placed to confirmed, confirmed to in_transit, in_transit to
        delivered, and placed or confirmed to cancelled; delivered and cancelled are terminal.
        Cancelling an order that the current arrangement rests on supersedes that arrangement and
        returns the case to unconfirmed; advancing to delivered leaves the arrangement untouched.

        Args:
            case_reference: Case holding the delivery order.
            order_reference: Delivery order reference to advance.
            order_status: confirmed, in_transit, delivered or cancelled.

        Returns:
            dict: the delivery_record with its new order_status, the case status and any superseded
            arrangement reference, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        if not isinstance(order_reference, str) or not order_reference.strip():
            return refusal("invalid_request", "order_reference must be a non-empty string", "order_reference")
        if order_status not in ("confirmed", "in_transit", "delivered", "cancelled"):
            return refusal(
                "invalid_request",
                "order_status must be one of confirmed, in_transit, delivered, cancelled",
                "order_status",
            )
        record = self._delivery_by_reference(case_reference, order_reference)
        if record is None or record.kind != "order":
            return refusal("not_found", "no delivery order with that reference on this case", "order_reference")
        if record.status != "active":
            return refusal("invalid_state", "that delivery order is no longer active", "order_reference")
        allowed = {
            "placed": ("confirmed", "cancelled"),
            "confirmed": ("in_transit", "cancelled"),
            "in_transit": ("delivered",),
            "delivered": (),
            "cancelled": (),
        }
        current = record.order_status or "placed"
        if order_status not in allowed.get(current, ()):
            return refusal(
                "invalid_state",
                f"cannot move a {current} order to {order_status}",
                "order_status",
            )
        record.order_status = order_status
        superseded_arrangement = None
        if order_status == "cancelled":
            arrangement = self._current_arrangement(case_reference)
            if (
                arrangement is not None
                and arrangement.status in ("active", "blocked_by_dietary_conflict")
                and arrangement.delivery_order_reference == order_reference
            ):
                superseded_arrangement = self._supersede_arrangement(case, "delivery_cancelled")
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "delivery_status_changed",
            ["delivery_records", "case_status"],
            note=f"{order_reference} {order_status}",
        )
        return {
            "delivery_record": self._delivery_out(record),
            "case": self._case_out(case),
            "superseded_arrangement_reference": superseded_arrangement,
        }

    @tool
    def record_delivery_order(
        self,
        case_reference: str,
        order_reference: str,
        delivery_address: str,
        window_start_local: str,
        window_end_local: str,
        payment_state: Literal["pending", "authorized", "paid"],
    ) -> dict:
        """Records the expediter's actual delivery order for the club.

        Only an order can be confirmed on the case; item lines, subtotal, delivery fee and amount
        owed are derived from the cited menu version and the merchant's published fee. The order
        starts with order status placed, no substitutions and no table reservation.

        Args:
            case_reference: Case receiving the order.
            order_reference: Reference issued by the delivery expediter.
            delivery_address: Delivery address, e.g. 743 Haywood Road, West Asheville.
            window_start_local: Promised window start in HH:MM local.
            window_end_local: Promised window end in HH:MM local.
            payment_state: pending, authorized or paid.

        Returns:
            dict: the delivery_record with lines, amount_owed_usd, promised window, payment_state
            and order_status, plus superseded_delivery_reference, or an error object.
        """
        error, case, citation, entry = self._delivery_preconditions(case_reference)
        if error is not None:
            return error
        for name, value in (
            ("order_reference", order_reference),
            ("delivery_address", delivery_address),
        ):
            if not isinstance(value, str) or not value.strip():
                return refusal("invalid_request", f"{name} must be a non-empty string", name)
        if payment_state not in ("pending", "authorized", "paid"):
            return refusal(
                "invalid_request",
                "payment_state must be one of pending, authorized, paid",
                "payment_state",
            )
        start, end, window_error = self._delivery_window(window_start_local, window_end_local)
        if window_error is not None:
            return window_error
        lines = self._delivery_lines(citation)
        subtotal, owed = self._delivery_totals(citation, case.headcount, entry.delivery_fee_usd, [])
        record = DeliveryRecord(
            delivery_reference=order_reference,
            kind="order",
            merchant_reference=case.chosen_merchant_reference,
            menu_version_reference=citation.menu_version_reference,
            delivery_address=delivery_address,
            headcount=case.headcount,
            lines=lines,
            substitutions=[],
            delivery_fee_usd=entry.delivery_fee_usd,
            subtotal_usd=subtotal,
            amount_owed_usd=owed,
            window_start_local=start,
            window_end_local=end,
            payment_state=payment_state,
            order_status="placed",
            status="active",
            recorded_at=self._now(),
        )
        previous = self._active_delivery(case_reference, "order")
        superseded = None
        if previous is not None:
            previous.status = "superseded"
            superseded = previous.delivery_reference
        count = len(self._case_records(case_reference, "delivery_records"))
        self.config.delivery_records[f"{case_reference}::{order_reference}::{count}"] = record
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "delivery_recorded",
            ["delivery_records"],
            note=f"{order_reference} order {owed}",
        )
        return {"delivery_record": self._delivery_out(record), "superseded_delivery_reference": superseded}

    # -- confirmation ----------------------------------------------------

    def _coverage(
        self, requirement_counts_map: Dict[str, int], served: List[DeliveryLine], menu_reference: str
    ) -> DietaryCoverageCheck:
        conflicts: List[str] = []
        if requirement_counts_map.get("vegetarian", 0) > 0:
            if not any(line.is_vegetarian for line in served):
                conflicts.append("vegetarian")
        if requirement_counts_map.get("gluten_free", 0) > 0:
            if not any("gluten" not in line.allergen_codes for line in served):
                conflicts.append("gluten_free")
        if requirement_counts_map.get("tree_nut_allergy", 0) > 0:
            if any("tree_nut" in line.allergen_codes for line in served):
                conflicts.append("tree_nut_allergy")
        return DietaryCoverageCheck(
            status="conflict" if conflicts else "covered",
            conflict_requirement_codes=conflicts,
            menu_version_reference=menu_reference,
            served_dish_names=[line.dish_name for line in served],
        )

    def _served_for_order(self, record: DeliveryRecord) -> List[DeliveryLine]:
        removed: List[str] = []
        replacements: List[DeliveryLine] = []
        base_price = record.lines[0].per_head_price_usd if record.lines else 0.0
        for row in record.substitutions:
            removed.extend(row.replaced_dish_names)
            replacements.append(
                DeliveryLine(
                    dish_name=row.replacement_dish_name,
                    per_head_price_usd=money(dec(base_price) + dec(row.per_head_delta_usd)),
                    allergen_codes=list(row.replacement_allergen_codes),
                    is_vegetarian=row.replacement_is_vegetarian,
                )
            )
        served = [line for line in record.lines if line.dish_name not in removed]
        return served + replacements

    @tool
    def confirm_arrangement(
        self,
        case_reference: str,
        arrangement_type: ArrangementType,
        reservation_reference: Optional[str] = None,
        package_acceptance_reference: Optional[str] = None,
        delivery_order_reference: Optional[str] = None,
    ) -> dict:
        """Records the single confirmed arrangement on the case.

        Requires a chosen merchant and no arrangement already active or blocked. A
        table_reservation needs the active accepted table answer and carries no menu price and no
        voucher terms; a prepaid_package needs the active acceptance resting on the active menu
        citation and seated on the active reservation; a delivery_order needs an active order on
        the active citation, never an estimate. Amounts above the case cap are refused over_budget
        and a delivery window outside the case window is refused outside_delivery_window; an
        unsatisfied pinned dietary code stores the arrangement blocked, not confirmed.

        Args:
            case_reference: Case being settled.
            arrangement_type: table_reservation, prepaid_package or delivery_order.
            reservation_reference: Accepted reservation reference; table_reservation and
                prepaid_package only.
            package_acceptance_reference: Package acceptance reference; prepaid_package only.
            delivery_order_reference: Delivery order reference; delivery_order only.

        Returns:
            dict: the arrangement with per-head cost, party total, voucher terms and dietary
            coverage, plus the case status and current arrangement reference, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if arrangement_type not in ARRANGEMENT_TYPES:
            return refusal(
                "invalid_request",
                "arrangement_type must be table_reservation, prepaid_package or delivery_order",
                "arrangement_type",
            )
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return refusal(
                "invalid_state", "choose a merchant before confirming an arrangement", "case_reference"
            )
        existing = self._current_arrangement(case_reference)
        if existing is not None and existing.status in ("active", "blocked_by_dietary_conflict"):
            return refusal(
                "arrangement_exists",
                "the case already has an active arrangement; withdraw it before recording another",
                "case_reference",
            )

        answer = self._active_answer(case_reference)
        accepted = (
            answer is not None
            and answer.outcome == "accepted"
            and answer.service_date == case.dinner_date
            and answer.seating_time_local == case.target_seating_time_local
            and answer.party_size == case.headcount
        )

        per_head: Optional[float] = None
        party_total: Optional[float] = None
        terms: Optional[VoucherTerms] = None
        seated_reference: Optional[str] = None
        package_reference: Optional[str] = None
        order_reference: Optional[str] = None
        served: List[DeliveryLine] = []
        menu_reference: Optional[str] = None
        coverage = DietaryCoverageCheck(status="not_applicable")

        if arrangement_type == "table_reservation":
            if not accepted:
                return refusal(
                    "invalid_state",
                    "table_reservation requires the active accepted table answer for the case party",
                    "reservation_reference",
                )
            if reservation_reference is not None and reservation_reference != answer.reservation_reference:
                return refusal(
                    "invalid_request",
                    f"reservation_reference must match the active accepted reservation "
                    f"{answer.reservation_reference}",
                    "reservation_reference",
                )
            if package_acceptance_reference is not None or delivery_order_reference is not None:
                return refusal(
                    "invalid_request",
                    "package_acceptance_reference and delivery_order_reference must be omitted for a "
                    "table_reservation",
                    "arrangement_type",
                )
            seated_reference = answer.reservation_reference
        elif arrangement_type == "prepaid_package":
            if not isinstance(package_acceptance_reference, str) or not package_acceptance_reference.strip():
                return refusal(
                    "invalid_request",
                    "package_acceptance_reference is required for a prepaid_package",
                    "package_acceptance_reference",
                )
            if delivery_order_reference is not None:
                return refusal(
                    "invalid_request",
                    "delivery_order_reference must be omitted for a prepaid_package",
                    "delivery_order_reference",
                )
            if answer is not None and answer.outcome == "declined":
                return refusal(
                    "no_table_for_party",
                    "a package cannot be seated on a declined table answer",
                    "reservation_reference",
                )
            acceptance = None
            for row in self._case_records(case_reference, "package_acceptances"):
                if row.acceptance_reference == package_acceptance_reference:
                    acceptance = row
                    break
            if acceptance is None or acceptance.status != "active":
                return refusal(
                    "menu_unavailable",
                    "no active package acceptance with that reference on this case",
                    "package_acceptance_reference",
                )
            citation = self._active_citation(case_reference)
            if citation is None or citation.menu_version_reference != acceptance.menu_version_reference:
                return refusal(
                    "menu_unavailable",
                    "the package acceptance does not rest on the case's active menu citation",
                    "package_acceptance_reference",
                )
            if not accepted or acceptance.seated_reservation_reference != answer.reservation_reference:
                return refusal(
                    "invalid_state",
                    "the package acceptance must seat the case's active accepted reservation",
                    "reservation_reference",
                )
            if reservation_reference is not None and reservation_reference != answer.reservation_reference:
                return refusal(
                    "invalid_request",
                    f"reservation_reference must match the active accepted reservation "
                    f"{answer.reservation_reference}",
                    "reservation_reference",
                )
            if acceptance.headcount != case.headcount:
                return refusal(
                    "invalid_state",
                    "the package acceptance headcount no longer matches the case headcount",
                    "package_acceptance_reference",
                )
            if dec(acceptance.per_head_usd) > dec(case.cap_per_head_usd) or dec(
                acceptance.party_total_usd
            ) > dec(case.cap_party_total_usd):
                return refusal(
                    "over_budget",
                    f"party total {acceptance.party_total_usd:.2f} exceeds the case cap of "
                    f"{case.cap_party_total_usd:.2f}",
                    "package_acceptance_reference",
                )
            per_head = acceptance.per_head_usd
            party_total = acceptance.party_total_usd
            terms = acceptance.voucher_terms.model_copy(deep=True)
            seated_reference = answer.reservation_reference
            package_reference = acceptance.acceptance_reference
            menu_reference = citation.menu_version_reference
            served = [
                DeliveryLine(
                    dish_name=line.dish_name,
                    per_head_price_usd=citation.per_head_price_usd,
                    allergen_codes=list(line.allergen_codes),
                    is_vegetarian=line.is_vegetarian,
                )
                for line in citation.dish_lines
            ]
            coverage = self._coverage(case.dietary_requirement_counts, served, menu_reference)
        else:
            if not isinstance(delivery_order_reference, str) or not delivery_order_reference.strip():
                return refusal(
                    "invalid_request",
                    "delivery_order_reference is required for a delivery_order",
                    "delivery_order_reference",
                )
            if package_acceptance_reference is not None:
                return refusal(
                    "invalid_request",
                    "package_acceptance_reference must be omitted for a delivery_order",
                    "package_acceptance_reference",
                )
            record = self._delivery_by_reference(case_reference, delivery_order_reference)
            if record is None or record.kind != "order" or record.status != "active":
                return refusal(
                    "menu_unavailable",
                    "no active delivery order with that reference on this case; an estimate cannot "
                    "confirm a case",
                    "delivery_order_reference",
                )
            if record.order_status in ("cancelled", "delivered"):
                return refusal(
                    "invalid_state",
                    f"the delivery order is {record.order_status} and cannot be confirmed",
                    "delivery_order_reference",
                )
            citation = self._active_citation(case_reference)
            if citation is None or citation.menu_version_reference != record.menu_version_reference:
                return refusal(
                    "menu_unavailable",
                    "the delivery order does not rest on the case's active menu citation",
                    "delivery_order_reference",
                )
            if record.headcount != case.headcount:
                return refusal(
                    "invalid_state",
                    "the delivery order headcount no longer matches the case headcount",
                    "delivery_order_reference",
                )
            if not (
                case.window_start_local <= record.window_start_local
                and record.window_end_local <= case.window_end_local
            ):
                return refusal(
                    "outside_delivery_window",
                    f"promised window {record.window_start_local}-{record.window_end_local} is not inside "
                    f"the case window {case.window_start_local}-{case.window_end_local}",
                    "delivery_order_reference",
                )
            head_per = dec(record.amount_owed_usd) / case.headcount
            if head_per > dec(case.cap_per_head_usd) or dec(record.amount_owed_usd) > dec(
                case.cap_party_total_usd
            ):
                return refusal(
                    "over_budget",
                    f"party total {record.amount_owed_usd:.2f} exceeds the case cap of "
                    f"{case.cap_party_total_usd:.2f}",
                    "delivery_order_reference",
                )
            per_head = money(head_per)
            party_total = record.amount_owed_usd
            terms = None
            order_reference = record.delivery_reference
            menu_reference = record.menu_version_reference
            served = self._served_for_order(record)
            coverage = self._coverage(case.dietary_requirement_counts, served, menu_reference)

        reference = self._arrangement_reference(case_reference)
        blocked = coverage.status == "conflict"
        arrangement = ConfirmedArrangement(
            arrangement_reference=reference,
            case_reference=case_reference,
            arrangement_type=arrangement_type,
            merchant_reference=case.chosen_merchant_reference,
            per_head_cost_usd=per_head,
            party_total_usd=party_total,
            reservation_reference=seated_reference,
            package_acceptance_reference=package_reference,
            delivery_order_reference=order_reference,
            voucher_terms=terms,
            dietary_coverage_check=coverage,
            status="blocked_by_dietary_conflict" if blocked else "active",
            status_reason="dietary_conflict" if blocked else None,
            confirmed_at=self._now(),
            status_changed_at=self._now(),
        )
        self.config.arrangements[reference] = arrangement
        case.current_arrangement_reference = reference
        case.case_status = "blocked_by_dietary_conflict" if blocked else "confirmed"
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "arrangement_confirmed" if not blocked else "arrangement_blocked",
            ["case_status", "current_arrangement_reference"],
            reason_code="dietary_conflict" if blocked else None,
            note=f"{reference} {arrangement_type}",
        )
        return {"arrangement": self._arrangement_out(arrangement), "case": self._case_out(case)}

    @tool
    def withdraw_arrangement(self, case_reference: str, arrangement_reference: str) -> dict:
        """Withdraws the case's active or blocked arrangement, keeping the record readable.

        The arrangement becomes withdrawn, the case returns to unconfirmed and the current
        arrangement pointer is cleared. The underlying table answer, package acceptance and
        delivery order keep their own statuses so the same references can be re-confirmed.

        Args:
            case_reference: Case whose arrangement is withdrawn.
            arrangement_reference: Arrangement reference from get_dinner_case or
                confirm_arrangement.

        Returns:
            dict: the withdrawn arrangement and the unconfirmed case header, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if not isinstance(arrangement_reference, str) or not arrangement_reference.strip():
            return refusal(
                "invalid_request", "arrangement_reference must be a non-empty string", "arrangement_reference"
            )
        arrangement = None
        for row in self._case_records(case_reference, "arrangements"):
            if row.arrangement_reference == arrangement_reference:
                arrangement = row
                break
        if arrangement is None:
            return refusal(
                "not_found", "no arrangement with that reference on this case", "arrangement_reference"
            )
        if arrangement.status not in ("active", "blocked_by_dietary_conflict"):
            return refusal(
                "invalid_state", f"the arrangement is already {arrangement.status}", "arrangement_reference"
            )
        arrangement.status = "withdrawn"
        arrangement.status_reason = "withdrawn_by_coordinator"
        arrangement.status_changed_at = self._now()
        case = self.config.dinner_cases[case_reference]
        case.current_arrangement_reference = None
        case.case_status = "unconfirmed"
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "arrangement_withdrawn",
            ["case_status", "current_arrangement_reference"],
            note=f"{arrangement_reference} withdrawn",
        )
        return {"arrangement": self._arrangement_out(arrangement), "case": self._case_out(case)}

    @tool
    def submit_visit_review(
        self,
        case_reference: str,
        visit_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        rating: int,
        body: str,
    ) -> dict:
        """Submits the coordinator's one post-visit review and reads back its publication.

        Refused before the visit date, for a visit date other than the case dinner date, and when
        the case already carries a review. Publication increments the chosen shortlist entry's
        review count and adds the visit date; the arrangement and case status are unchanged.

        Args:
            case_reference: Case whose dinner was visited.
            visit_date: Visit date as YYYY-MM-DD; must equal the case dinner date.
            rating: Rating on a 1-5 integer scale.
            body: Review text as published.

        Returns:
            dict: the visit_review with its review_reference and publication state plus the updated
            shortlist_entry review facts, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        case = self.config.dinner_cases[case_reference]
        if not case.chosen_merchant_reference:
            return refusal("invalid_state", "choose a merchant before submitting a review", "case_reference")
        if not self._case_records(case_reference, "arrangements"):
            return refusal(
                "invalid_state", "record an arrangement before reviewing the visit", "case_reference"
            )
        if self._case_records(case_reference, "visit_reviews"):
            return refusal("invalid_state", "a review was already submitted for this case", "case_reference")
        day = parse_day(visit_date) if isinstance(visit_date, str) else None
        if day is None:
            return refusal("invalid_request", "visit_date must be a calendar date as YYYY-MM-DD", "visit_date")
        if day.isoformat() != case.dinner_date:
            return refusal(
                "invalid_request",
                f"visit_date must equal the case dinner_date of {case.dinner_date}",
                "visit_date",
            )
        today = self._now_local_day()
        if today is not None and day > today:
            return refusal(
                "invalid_request", f"visit_date {day.isoformat()} is later than the current date", "visit_date"
            )
        if not isinstance(rating, int) or isinstance(rating, bool) or rating < 1 or rating > 5:
            return refusal("invalid_request", "rating must be an integer from 1 to 5", "rating")
        if not isinstance(body, str) or not body.strip():
            return refusal("invalid_request", "body must be a non-empty review text", "body")
        reference = self._review_reference()
        review = VisitReviewSubmission(
            review_reference=reference,
            case_reference=case_reference,
            merchant_reference=case.chosen_merchant_reference,
            visit_date=day.isoformat(),
            rating=rating,
            body=body,
            publication_state="published",
            submitted_at=self._now(),
        )
        self.config.visit_reviews[reference] = review
        entry = self.config.shortlist_entries.get(f"{case_reference}::{case.chosen_merchant_reference}")
        if entry is not None:
            entry.review_count += 1
            if day.isoformat() not in entry.review_visit_dates:
                entry.review_visit_dates = entry.review_visit_dates + [day.isoformat()]
            entry.updated_at = self._now()
        index_record = self.config.merchant_index.get(case.chosen_merchant_reference)
        if index_record is not None:
            index_record.review_count += 1
            if day.isoformat() not in index_record.review_visit_dates:
                index_record.review_visit_dates = index_record.review_visit_dates + [day.isoformat()]
        case.updated_at = self._now()
        self._append_event(
            case_reference,
            "review_published",
            ["visit_reviews"],
            note=f"{reference} rating {rating} for {day.isoformat()}",
        )
        return {
            "visit_review": self._review_out(review),
            "shortlist_entry": (
                {
                    "merchant_reference": entry.merchant_reference,
                    "rating": entry.rating,
                    "review_count": entry.review_count,
                    "review_visit_dates": list(entry.review_visit_dates),
                }
                if entry is not None
                else None
            ),
        }

    @tool
    def list_case_events(self, case_reference: str, limit: int = 50, offset: int = 0) -> dict:
        """Lists the append-only event trail for a dinner case, oldest first.

        Pure read: pinning, citations, table answers, acceptances, delivery changes,
        confirmations, supersessions, withdrawals and published reviews, each with its UTC and
        America/New_York time.

        Args:
            case_reference: Case whose events are read.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of events to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and items, each with event_reference, event_type, at,
            at_local, reason_code, changed_fields and note, or an error object.
        """
        error = self._case_refusal(case_reference)
        if error is not None:
            return error
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return refusal("invalid_request", "limit must be an integer from 1 to 200", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return refusal("invalid_request", "offset must be an integer of 0 or more", "offset")
        rows = sorted(self._case_records(case_reference, "case_events"), key=lambda row: row.event_reference)
        window = rows[offset: offset + limit]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "items": [self._event_out(row) for row in window],
        }


TOOL_CLASS = SupperDesk

