"""MerchantIndex — the West Asheville dining guide's merchant-and-review index.

The guide editor keeps published merchant profiles (cuisine, neighbourhood, delivery
coverage) that a supper-club coordinator compares on visit-dated reviews, and gates the
diner submissions that set each merchant's published standing.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EDITOR_ACTOR_REF = "editor_guide_wavl"
LOCAL_TZ = ZoneInfo("America/New_York")

WITHDRAWAL_CODES = (
    "incorrect_visit_date",
    "incorrect_rating",
    "wrong_merchant",
    "duplicate_submission",
    "other",
)



# --------------------------------------------------------------------------- models


class CuisineCategory(BaseModel):
    alias: str = Field(description="Cuisine alias from the guide catalog, e.g. newamerican.")
    title: str = Field(description="Human-readable cuisine title, e.g. New American.")


class Coordinates(BaseModel):
    latitude: float = Field(description="Decimal latitude in degrees, -90 to 90.")
    longitude: float = Field(description="Decimal longitude in degrees, -180 to 180.")


class DeliveryCoverage(BaseModel):
    offers_delivery: bool = Field(description="Whether the merchant delivers at all.")
    radius_km: Optional[float] = Field(
        default=None, description="Delivery radius in kilometres; null when the merchant does not deliver."
    )
    origin_address: Optional[str] = Field(
        default=None, description="Address the delivery radius is measured from; null when not delivering."
    )
    note: Optional[str] = Field(default=None, description="Free-text delivery note.")


ChangeValue = Union[
    str,
    int,
    float,
    bool,
    List[CuisineCategory],
    DeliveryCoverage,
    Coordinates,
]


class FieldChange(BaseModel):
    field: str = Field(description="Dotted field name that changed, e.g. delivery_coverage.note.")
    before: Optional[ChangeValue] = Field(default=None, description="Superseded value.")
    after: Optional[ChangeValue] = Field(default=None, description="Value written by the action.")


class EditorEvent(BaseModel):
    event_id: str = Field(description="Opaque monotonic audit identifier.")
    entity_type: Literal["merchant_profile", "review"] = Field(description="merchant_profile | review.")
    entity_ref: str = Field(description="merchant_ref or review_ref the event belongs to.")
    action: Literal[
        "merchant_registered",
        "merchant_corrected",
        "merchant_retired",
        "merchant_reinstated",
        "review_submitted",
        "review_corrected",
        "review_discarded",
        "review_published",
        "review_withdrawn",
    ] = Field(description="Action recorded by the editor desk.")
    actor_ref: str = Field(description="Fixed reference of the signed-in guide editor.")
    occurred_at: str = Field(description="UTC instant of the action.")
    changes: List[FieldChange] = Field(
        default_factory=list, description="List of {field, before, after} entries for the action."
    )


class MerchantProfile(BaseModel):
    merchant_ref: str = Field(description="Stable opaque merchant identifier, never reused.")
    name: str = Field(description="Published merchant name.")
    street_address: str = Field(description="Street line of the merchant's location.")
    city: str = Field(description="City name.")
    state: str = Field(description="Two-letter US state code.")
    postal_code: str = Field(description="US postal code.")
    neighborhood: str = Field(description="Guide neighbourhood name used for comparison scoping.")
    cuisine_categories: List[CuisineCategory] = Field(description="Non-empty list of cuisine pairs.")
    price_band: int = Field(ge=1, le=4, description="Price band 1-4 rendered $ to $$$$.")
    coordinates: Coordinates = Field(description="{latitude, longitude} decimal degrees.")
    delivery_coverage: DeliveryCoverage = Field(description="Delivery coverage for this merchant.")
    status: Literal["published", "retired"] = Field(description="published | retired.")
    published_at: str = Field(description="UTC instant the profile was first published.")
    updated_at: str = Field(description="UTC instant of the most recent profile action.")
    aggregate_rating: Optional[float] = Field(
        default=None, description="Mean published review rating rounded to one decimal; null when none."
    )
    review_count: int = Field(default=0, ge=0, description="Number of currently published reviews.")
    latest_visit_date: Optional[str] = Field(
        default=None, description="Latest published review visit date (YYYY-MM-DD); null when none."
    )


class Reviewer(BaseModel):
    reviewer_ref: str = Field(description="Opaque reviewer identifier.")
    display_name: str = Field(description="Published author name.")


class WithdrawalReason(BaseModel):
    code: Literal[
        "incorrect_visit_date",
        "incorrect_rating",
        "wrong_merchant",
        "duplicate_submission",
        "other",
    ] = Field(description="Withdrawal reason code.")
    note: str = Field(description="Required free-text explanation kept with the withdrawal.")


class Review(BaseModel):
    review_ref: str = Field(description="Stable opaque review identifier.")
    merchant_ref: str = Field(description="The MerchantProfile this review attaches to.")
    reviewer: Reviewer = Field(description="{reviewer_ref, display_name}.")
    visit_date: str = Field(description="America/New_York calendar date (YYYY-MM-DD) the reviewer visited.")
    rating: int = Field(ge=1, le=5, description="Integer rating 1-5.")
    text: str = Field(description="Non-empty review body, at most 5000 characters.")
    status: Literal["draft", "published", "withdrawn", "discarded"] = Field(
        description="draft | published | withdrawn | discarded."
    )
    submitted_at: str = Field(description="UTC instant the draft was first recorded.")
    published_at: Optional[str] = Field(default=None, description="UTC instant the review passed the gate.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant the review was withdrawn.")
    discarded_at: Optional[str] = Field(default=None, description="UTC instant the draft was discarded.")
    withdrawal_reason: Optional[WithdrawalReason] = Field(
        default=None, description="{code, note} present only when withdrawn."
    )
    submitted_via_reference: Optional[str] = Field(
        default=None, description="Optional opaque upstream reference kept for traceability."
    )


# --------------------------------------------------------------------------- fixtures


def _seed_merchants() -> Dict[str, MerchantProfile]:
    bellwether = MerchantProfile(
        merchant_ref="mrc_bellwether",
        name="Bellwether Kitchen",
        street_address="743 Haywood Road",
        city="Asheville",
        state="NC",
        postal_code="28806",
        neighborhood="West Asheville",
        cuisine_categories=[
            CuisineCategory(alias="newamerican", title="New American"),
            CuisineCategory(alias="southern", title="Southern"),
        ],
        price_band=3,
        coordinates=Coordinates(latitude=35.5789, longitude=-82.6053),
        delivery_coverage=DeliveryCoverage(
            offers_delivery=True,
            radius_km=5.0,
            origin_address="743 Haywood Road, West Asheville, NC 28806",
            note="Delivers within 5 km of Haywood Road",
        ),
        status="published",
        published_at="2026-05-02T13:10:00Z",
        updated_at="2026-07-06T16:40:00Z",
        aggregate_rating=4.7,
        review_count=3,
        latest_visit_date="2026-07-10",
    )
    hominy = MerchantProfile(
        merchant_ref="mrc_hominyandrye",
        name="Hominy & Rye",
        street_address="410 Haywood Road",
        city="Asheville",
        state="NC",
        postal_code="28806",
        neighborhood="West Asheville",
        cuisine_categories=[CuisineCategory(alias="southern", title="Southern")],
        price_band=3,
        coordinates=Coordinates(latitude=35.5805, longitude=-82.603),
        delivery_coverage=DeliveryCoverage(
            offers_delivery=True,
            radius_km=3.0,
            origin_address="410 Haywood Road, West Asheville, NC 28806",
            note="Delivers within 3 km of Haywood Road",
        ),
        status="published",
        published_at="2026-04-30T14:20:00Z",
        updated_at="2026-06-20T16:25:00Z",
        aggregate_rating=4.0,
        review_count=2,
        latest_visit_date="2026-06-19",
    )
    creekside = MerchantProfile(
        merchant_ref="mrc_creeksidecantina",
        name="Creekside Cantina",
        street_address="12 Craven Street",
        city="Asheville",
        state="NC",
        postal_code="28806",
        neighborhood="West Asheville",
        cuisine_categories=[CuisineCategory(alias="mexican", title="Mexican")],
        price_band=2,
        coordinates=Coordinates(latitude=35.576, longitude=-82.599),
        delivery_coverage=DeliveryCoverage(
            offers_delivery=False, radius_km=None, origin_address=None, note="Pickup only"
        ),
        status="published",
        published_at="2026-04-18T15:00:00Z",
        updated_at="2026-07-04T14:45:00Z",
        aggregate_rating=3.5,
        review_count=2,
        latest_visit_date="2026-07-03",
    )
    return {m.merchant_ref: m for m in (bellwether, hominy, creekside)}


def _seed_review(
    review_ref: str,
    merchant_ref: str,
    reviewer_ref: str,
    display_name: str,
    visit_date: str,
    rating: int,
    text: str,
    published_at: str,
) -> Review:
    return Review(
        review_ref=review_ref,
        merchant_ref=merchant_ref,
        reviewer=Reviewer(reviewer_ref=reviewer_ref, display_name=display_name),
        visit_date=visit_date,
        rating=rating,
        text=text,
        status="published",
        submitted_at=published_at,
        published_at=published_at,
    )


def _seed_reviews() -> Dict[str, Review]:
    seeded = [
        _seed_review(
            "rev_bellwether_0612",
            "mrc_bellwether",
            "rvw_marisol_t",
            "Marisol T.",
            "2026-06-12",
            5,
            "Family-style Friday was generous and the kitchen handled our gluten-free guest without fuss.",
            "2026-06-13T15:02:00Z",
        ),
        _seed_review(
            "rev_bellwether_0626",
            "mrc_bellwether",
            "rvw_devon_p",
            "Devon P.",
            "2026-06-26",
            4,
            "Solid family-style spread; the vegetarian main was the highlight and the room was quiet enough to talk.",
            "2026-06-27T13:40:00Z",
        ),
        _seed_review(
            "rev_bellwether_0710",
            "mrc_bellwether",
            "rvw_marisol_t",
            "Marisol T.",
            "2026-07-10",
            5,
            "Family-style Friday was generous and the gluten-free main was handled without fuss.",
            "2026-07-11T15:02:00Z",
        ),
        _seed_review(
            "rev_hominy_0605",
            "mrc_hominyandrye",
            "rvw_casey_l",
            "Casey L.",
            "2026-06-05",
            4,
            "Good southern plates and a short delivery run to Haywood Road.",
            "2026-06-06T14:10:00Z",
        ),
        _seed_review(
            "rev_hominy_0619",
            "mrc_hominyandrye",
            "rvw_devon_p",
            "Devon P.",
            "2026-06-19",
            4,
            "Reliable for a group, though the dining room fills fast on Fridays.",
            "2026-06-20T16:25:00Z",
        ),
        _seed_review(
            "rev_creekside_0620",
            "mrc_creeksidecantina",
            "rvw_casey_l",
            "Casey L.",
            "2026-06-20",
            4,
            "Bright mexican plates and quick service; pickup only, so plan for that.",
            "2026-06-21T13:05:00Z",
        ),
        _seed_review(
            "rev_creekside_0703",
            "mrc_creeksidecantina",
            "rvw_jordan_h",
            "Jordan H.",
            "2026-07-03",
            3,
            "Decent food but the room was loud and there is no delivery.",
            "2026-07-04T14:45:00Z",
        ),
    ]
    return {r.review_ref: r for r in seeded}


def _seed_events() -> Dict[str, EditorEvent]:
    def ev(
        event_id: str,
        entity_type: str,
        entity_ref: str,
        action: str,
        occurred_at: str,
        changes: Optional[List[FieldChange]] = None,
    ) -> EditorEvent:
        return EditorEvent(
            event_id=event_id,
            entity_type=entity_type,
            entity_ref=entity_ref,
            action=action,
            actor_ref=EDITOR_ACTOR_REF,
            occurred_at=occurred_at,
            changes=changes or [],
        )

    published = [FieldChange(field="status", before="draft", after="published")]
    seeded = [
        ev("evt_000001", "merchant_profile", "mrc_creeksidecantina", "merchant_registered", "2026-04-18T15:00:00Z"),
        ev("evt_000002", "merchant_profile", "mrc_hominyandrye", "merchant_registered", "2026-04-30T14:20:00Z"),
        ev("evt_000003", "merchant_profile", "mrc_bellwether", "merchant_registered", "2026-05-02T13:10:00Z"),
        ev("evt_000004", "review", "rev_hominy_0605", "review_published", "2026-06-06T14:10:00Z", list(published)),
        ev("evt_000005", "review", "rev_bellwether_0612", "review_published", "2026-06-13T15:02:00Z", list(published)),
        ev("evt_000006", "review", "rev_hominy_0619", "review_published", "2026-06-20T16:25:00Z", list(published)),
        ev("evt_000007", "review", "rev_creekside_0620", "review_published", "2026-06-21T13:05:00Z", list(published)),
        ev("evt_000008", "review", "rev_bellwether_0626", "review_published", "2026-06-27T13:40:00Z", list(published)),
        ev("evt_000009", "review", "rev_creekside_0703", "review_published", "2026-07-04T14:45:00Z", list(published)),
        ev("evt_000010", "review", "rev_bellwether_0710", "review_published", "2026-07-11T15:02:00Z", list(published)),
    ]
    return {e.event_id: e for e in seeded}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant (UTC ISO-8601) the desk stamps records with.",
    )
    merchants: Dict[str, MerchantProfile] = Field(
        default_factory=_seed_merchants, description="Published and retired merchant profiles keyed by merchant_ref."
    )
    reviews: Dict[str, Review] = Field(
        default_factory=_seed_reviews, description="Diner reviews in every status keyed by review_ref."
    )
    events: Dict[str, EditorEvent] = Field(
        default_factory=_seed_events, description="Append-only editor audit trail keyed by event_id."
    )


DATABASE_SCHEMA = [
    CuisineCategory,
    Coordinates,
    DeliveryCoverage,
    FieldChange,
    EditorEvent,
    MerchantProfile,
    Reviewer,
    WithdrawalReason,
    Review,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/merchants", "/reviews"],
    "advance": [],
    "protected": [
        "/merchants/*/merchant_ref",
        "/reviews/*/review_ref",
        "/events",
    ],
    "collections": {
        "/merchants": {"key": "merchant_ref"},
        "/reviews": {"key": "review_ref"},
    },
}


# --------------------------------------------------------------------------- helpers


def _parse_iso_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _next_ref(existing: Iterable[str], prefix: str) -> str:
    highest = 0
    for key in existing:
        if not key.startswith(prefix):
            continue
        tail = key[len(prefix):]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{prefix}{highest + 1:06d}"


def _mean_rating(ratings: List[int]) -> Optional[float]:
    if not ratings:
        return None
    mean = Decimal(sum(ratings)) / Decimal(len(ratings))
    return float(mean.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _build_cuisines(raw):
    if not isinstance(raw, list) or not raw:
        return None, (
            "empty_cuisine_categories",
            "cuisine_categories must be a non-empty list of {alias, title} pairs.",
            "cuisine_categories",
        )
    built: List[CuisineCategory] = []
    seen: List[str] = []
    for item in raw:
        if not isinstance(item, dict):
            return None, (
                "invalid_cuisine_category",
                "Each cuisine_categories entry must be an object with a non-empty alias and title.",
                "cuisine_categories",
            )
        alias = item.get("alias")
        title = item.get("title")
        if not isinstance(alias, str) or not alias.strip():
            return None, (
                "invalid_cuisine_category",
                "Each cuisine_categories entry needs a non-empty string alias.",
                "cuisine_categories",
            )
        if not isinstance(title, str) or not title.strip():
            return None, (
                "invalid_cuisine_category",
                "Each cuisine_categories entry needs a non-empty string title.",
                "cuisine_categories",
            )
        if alias in seen:
            continue
        seen.append(alias)
        built.append(CuisineCategory(alias=alias, title=title))
    return built, None


def _build_coverage(raw):
    if not isinstance(raw, dict):
        return None, (
            "invalid_delivery_coverage",
            "delivery_coverage must be an object with offers_delivery, radius_km, origin_address and note.",
            "delivery_coverage",
        )
    offers = raw.get("offers_delivery")
    if not isinstance(offers, bool):
        return None, (
            "invalid_delivery_coverage",
            "delivery_coverage.offers_delivery must be true or false.",
            "delivery_coverage",
        )
    radius = raw.get("radius_km")
    origin = raw.get("origin_address")
    note = raw.get("note")
    if note is not None and not isinstance(note, str):
        return None, (
            "invalid_delivery_coverage",
            "delivery_coverage.note must be a string or null.",
            "delivery_coverage",
        )
    if radius is not None:
        if isinstance(radius, bool) or not isinstance(radius, (int, float)) or not math.isfinite(float(radius)):
            return None, (
                "invalid_delivery_coverage",
                "delivery_coverage.radius_km must be a finite number or null.",
                "delivery_coverage",
            )
        radius = float(radius)
    if origin is not None and not isinstance(origin, str):
        return None, (
            "invalid_delivery_coverage",
            "delivery_coverage.origin_address must be a string or null.",
            "delivery_coverage",
        )
    if offers:
        if radius is None or radius <= 0:
            return None, (
                "invalid_delivery_coverage",
                "delivery_coverage.radius_km must be a number greater than 0 when offers_delivery is true.",
                "delivery_coverage",
            )
        if not isinstance(origin, str) or not origin.strip():
            return None, (
                "invalid_delivery_coverage",
                "delivery_coverage.origin_address must be a non-empty string when offers_delivery is true.",
                "delivery_coverage",
            )
    elif radius is not None and radius < 0:
        return None, (
            "invalid_delivery_coverage",
            "delivery_coverage.radius_km must be 0 or greater when given.",
            "delivery_coverage",
        )
    return DeliveryCoverage(offers_delivery=offers, radius_km=radius, origin_address=origin, note=note), None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check for Seed/Advance edits."""
    merchants = after.get("merchants") or {}
    reviews = after.get("reviews") or {}
    events = after.get("events") or {}

    for ref, merchant in merchants.items():
        if merchant.get("merchant_ref") != ref:
            raise ValueError(
                f"merchant {ref} field merchant_ref is {merchant.get('merchant_ref')!r}; "
                f"the dictionary key must equal the merchant_ref"
            )

    for ref, review in reviews.items():
        if review.get("review_ref") != ref:
            raise ValueError(
                f"review {ref} field review_ref is {review.get('review_ref')!r}; "
                f"the dictionary key must equal the review_ref"
            )
        merchant_ref = review.get("merchant_ref")
        if merchant_ref not in merchants:
            raise ValueError(
                f"review {ref} field merchant_ref is {merchant_ref!r}, which names no merchant profile; "
                f"use one of {sorted(merchants)}"
            )
        visit = review.get("visit_date")
        if _parse_iso_date(visit) is None:
            raise ValueError(
                f"review {ref} field visit_date is {visit!r}; use a YYYY-MM-DD calendar date"
            )

    published_keys: Dict[tuple, str] = {}
    for ref, review in reviews.items():
        if review.get("status") != "published":
            continue
        reviewer = review.get("reviewer") or {}
        key = (review.get("merchant_ref"), reviewer.get("reviewer_ref"), review.get("visit_date"))
        if key in published_keys:
            raise ValueError(
                f"review {ref} repeats the published key merchant_ref={key[0]!r}, reviewer_ref={key[1]!r}, "
                f"visit_date={key[2]!r} already held by review {published_keys[key]}; "
                f"withdraw the earlier review before publishing a replacement"
            )
        published_keys[key] = ref

    for ref, merchant in merchants.items():
        published = [
            review
            for review in reviews.values()
            if review.get("merchant_ref") == ref and review.get("status") == "published"
        ]
        ratings = [int(review.get("rating")) for review in published]
        expected_rating = _mean_rating(ratings)
        expected_count = len(ratings)
        expected_latest = max((review.get("visit_date") for review in published), default=None)
        if merchant.get("review_count") != expected_count:
            raise ValueError(
                f"merchant {ref} field review_count is {merchant.get('review_count')!r} but its published "
                f"reviews number {expected_count}; set review_count to {expected_count}"
            )
        if merchant.get("aggregate_rating") != expected_rating:
            raise ValueError(
                f"merchant {ref} field aggregate_rating is {merchant.get('aggregate_rating')!r} but the mean of its "
                f"published ratings is {expected_rating!r}; set aggregate_rating to {expected_rating!r}"
            )
        if merchant.get("latest_visit_date") != expected_latest:
            raise ValueError(
                f"merchant {ref} field latest_visit_date is {merchant.get('latest_visit_date')!r} but the latest "
                f"published visit date is {expected_latest!r}; set latest_visit_date to {expected_latest!r}"
            )

    before_events = before.get("events") or {}
    for event_id, event in before_events.items():
        if events.get(event_id) != event:
            raise ValueError(
                f"event {event_id} is append-only and must not be edited or removed; append a new event instead"
            )

    for ref, old in (before.get("merchants") or {}).items():
        new = merchants.get(ref)
        if new is None:
            raise ValueError(f"merchant {ref} cannot be deleted; retire it with status retired instead")
        if new.get("published_at") != old.get("published_at"):
            raise ValueError(
                f"merchant {ref} field published_at is immutable; keep {old.get('published_at')!r}"
            )

    for ref, old in (before.get("reviews") or {}).items():
        new = reviews.get(ref)
        if new is None:
            raise ValueError(f"review {ref} cannot be deleted; keep the record and use status withdrawn or discarded")
        if old.get("status") == "published" and new.get("status") == "published":
            frozen = ("merchant_ref", "visit_date", "rating", "text")
            changed = [field for field in frozen if old.get(field) != new.get(field)]
            if changed:
                raise ValueError(
                    f"review {ref} is published and fields {changed} are immutable; "
                    f"withdraw it and submit a replacement review instead"
                )


# --------------------------------------------------------------------------- environment


class MerchantIndex:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---- private helpers -------------------------------------------------

    def _refuse(self, code: str, message: str, field: str):
        return {"error": {"code": code, "message": message, "field": field}}

    def _standing(self, merchant_ref: str):
        published = [
            review
            for review in self.config.reviews.values()
            if review.merchant_ref == merchant_ref and review.status == "published"
        ]
        ratings = [review.rating for review in published]
        latest = max((review.visit_date for review in published), default=None)
        return _mean_rating(ratings), len(ratings), latest

    def _apply_standing(self, merchant_ref: str) -> None:
        merchant = self.config.merchants[merchant_ref]
        rating, count, latest = self._standing(merchant_ref)
        merchant.aggregate_rating = rating
        merchant.review_count = count
        merchant.latest_visit_date = latest

    def _standing_row(self, merchant_ref: str):
        rating, count, latest = self._standing(merchant_ref)
        return {
            "merchant_ref": merchant_ref,
            "aggregate_rating": rating,
            "review_count": count,
            "latest_visit_date": latest,
        }

    def _coverage(self, coverage: DeliveryCoverage):
        return {
            "offers_delivery": coverage.offers_delivery,
            "radius_km": coverage.radius_km,
            "origin_address": coverage.origin_address,
            "note": coverage.note,
        }

    def _cuisines(self, merchant: MerchantProfile):
        return [{"alias": item.alias, "title": item.title} for item in merchant.cuisine_categories]

    def _merchant_row(self, merchant: MerchantProfile):
        rating, count, latest = self._standing(merchant.merchant_ref)
        return {
            "merchant_ref": merchant.merchant_ref,
            "name": merchant.name,
            "neighborhood": merchant.neighborhood,
            "cuisine_categories": self._cuisines(merchant),
            "price_band": merchant.price_band,
            "delivery_coverage": self._coverage(merchant.delivery_coverage),
            "status": merchant.status,
            "aggregate_rating": rating,
            "review_count": count,
            "latest_visit_date": latest,
        }

    def _merchant_full(self, merchant: MerchantProfile):
        row = self._merchant_row(merchant)
        row.update(
            {
                "street_address": merchant.street_address,
                "city": merchant.city,
                "state": merchant.state,
                "postal_code": merchant.postal_code,
                "coordinates": {
                    "latitude": merchant.coordinates.latitude,
                    "longitude": merchant.coordinates.longitude,
                },
                "published_at": merchant.published_at,
                "updated_at": merchant.updated_at,
            }
        )
        return row

    def _review_public(self, review: Review):
        return {
            "review_ref": review.review_ref,
            "merchant_ref": review.merchant_ref,
            "reviewer": {
                "reviewer_ref": review.reviewer.reviewer_ref,
                "display_name": review.reviewer.display_name,
            },
            "visit_date": review.visit_date,
            "rating": review.rating,
            "text": review.text,
            "status": review.status,
            "submitted_at": review.submitted_at,
            "published_at": review.published_at,
            "withdrawn_at": review.withdrawn_at,
            "discarded_at": review.discarded_at,
            "withdrawal_reason": (
                {"code": review.withdrawal_reason.code, "note": review.withdrawal_reason.note}
                if review.withdrawal_reason is not None
                else None
            ),
            "submitted_via_reference": review.submitted_via_reference,
        }

    def _review_list_row(self, review: Review):
        row = {
            "review_ref": review.review_ref,
            "merchant_ref": review.merchant_ref,
            "reviewer": {
                "reviewer_ref": review.reviewer.reviewer_ref,
                "display_name": review.reviewer.display_name,
            },
            "visit_date": review.visit_date,
            "rating": review.rating,
            "text": review.text,
            "status": review.status,
            "published_at": review.published_at,
        }
        if review.status == "withdrawn":
            row["withdrawn_at"] = review.withdrawn_at
            row["withdrawal_reason"] = (
                {"code": review.withdrawal_reason.code, "note": review.withdrawal_reason.note}
                if review.withdrawal_reason is not None
                else None
            )
        return row

    def _published_reviews(self, merchant_ref: str):
        published = [
            review
            for review in self.config.reviews.values()
            if review.merchant_ref == merchant_ref and review.status == "published"
        ]
        published.sort(key=lambda review: review.review_ref)
        published.sort(key=lambda review: review.visit_date, reverse=True)
        return published

    def _local_today(self) -> date:
        return _instant(self.config.current_time).astimezone(LOCAL_TZ).date()

    def _next_event_id(self) -> str:
        return _next_ref(self.config.events.keys(), "evt_")

    def _log_event(self, entity_type: str, entity_ref: str, action: str, changes) -> None:
        event_id = self._next_event_id()
        self.config.events[event_id] = EditorEvent(
            event_id=event_id,
            entity_type=entity_type,
            entity_ref=entity_ref,
            action=action,
            actor_ref=EDITOR_ACTOR_REF,
            occurred_at=self.config.current_time,
            changes=changes,
        )

    def _duplicate_published(self, merchant_ref: str, reviewer_ref: str, visit_date: str, exclude: str = ""):
        for review in self.config.reviews.values():
            if review.review_ref == exclude or review.status != "published":
                continue
            if (
                review.merchant_ref == merchant_ref
                and review.reviewer.reviewer_ref == reviewer_ref
                and review.visit_date == visit_date
            ):
                return review
        return None

    def _validate_review_fields(self, merchant_ref, reviewer_ref, display_name, visit_date, rating, text):
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        if not isinstance(reviewer_ref, str) or not reviewer_ref.strip():
            return self._refuse("invalid_reviewer", "reviewer_ref must be a non-empty string.", "reviewer_ref")
        if not isinstance(display_name, str) or not display_name.strip():
            return self._refuse("invalid_reviewer", "display_name must be a non-empty string.", "display_name")
        if isinstance(rating, bool) or not isinstance(rating, int) or rating < 1 or rating > 5:
            return self._refuse("invalid_rating", "rating must be a whole number from 1 to 5.", "rating")
        if not isinstance(text, str) or len(text) == 0:
            return self._refuse("invalid_text", "text must be a non-empty review body.", "text")
        if len(text) > 5000:
            return self._refuse("invalid_text", "text must be at most 5000 characters.", "text")
        parsed = _parse_iso_date(visit_date)
        if parsed is None:
            return self._refuse(
                "invalid_visit_date",
                "visit_date must be a YYYY-MM-DD calendar date in America/New_York.",
                "visit_date",
            )
        today = self._local_today()
        if parsed > today:
            return self._refuse(
                "visit_date_in_future",
                f"visit_date {visit_date} is later than the current local date {today.isoformat()}.",
                "visit_date",
            )
        merchant = self.config.merchants.get(merchant_ref)
        if merchant is None:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        if merchant.status != "published":
            return self._refuse(
                "merchant_retired",
                f"Merchant {merchant_ref!r} is retired; reinstate it before publishing reviews against it.",
                "merchant_ref",
            )
        return None

    # ---- discover / compare ---------------------------------------------

    def _check_page(self, limit, offset, maximum: int, default_limit: int):
        if limit is None:
            limit = default_limit
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int):
            return None, None, self._refuse(
                "invalid_pagination",
                f"limit must be a whole number between 1 and {maximum}.",
                "limit",
            )
        if isinstance(offset, bool) or not isinstance(offset, int):
            return None, None, self._refuse(
                "invalid_pagination", "offset must be a whole number of 0 or greater.", "offset"
            )
        if limit < 1 or limit > maximum:
            return None, None, self._refuse(
                "invalid_pagination",
                f"limit must be between 1 and {maximum} and offset must be 0 or greater.",
                "limit",
            )
        if offset < 0:
            return None, None, self._refuse(
                "invalid_pagination",
                f"limit must be between 1 and {maximum} and offset must be 0 or greater.",
                "offset",
            )
        return limit, offset, None

    @tool
    def search_merchants(
        self,
        query: Optional[str] = None,
        neighborhood: Optional[str] = None,
        cuisine_category: Optional[str] = None,
        offers_delivery: Optional[bool] = None,
        include_retired: bool = False,
        limit: int = 20,
        offset: int = 0,
    ):
        """Searches published merchant profiles for a dinner-case shortlist.

        Filters by free text over the merchant name and cuisine titles, an exact
        neighbourhood, a cuisine alias and delivery coverage. Retired profiles are
        excluded unless include_retired is true. Results are ordered by aggregate rating
        (highest first, unreviewed last) then name; each row carries the merchant_ref that
        get_merchant and compare_merchants take.

        Args:
            query: Case-insensitive text matched against merchant name and cuisine titles.
            neighborhood: Exact neighbourhood name, e.g. West Asheville.
            cuisine_category: Cuisine alias from the guide catalog, e.g. newamerican, southern, mexican.
            offers_delivery: true keeps only delivering merchants, false only non-delivering ones.
            include_retired: Include retired profiles in the results; defaults to false.
            limit: Page size from 1 to 50; defaults to 20.
            offset: Number of matching profiles to skip; defaults to 0.

        Returns:
            {total, limit, offset, merchants[]} where each merchant row carries merchant_ref, name,
            neighborhood, cuisine_categories, price_band, delivery_coverage, status, aggregate_rating,
            review_count and latest_visit_date; a bad page or filter returns an error object.
        """
        limit, offset, refusal = self._check_page(limit, offset, 50, 20)
        if refusal is not None:
            return refusal
        for name, value in (
            ("query", query),
            ("neighborhood", neighborhood),
            ("cuisine_category", cuisine_category),
        ):
            if value is not None and not isinstance(value, str):
                return self._refuse("invalid_filter", f"{name} must be a string when supplied.", name)
        if offers_delivery is not None and not isinstance(offers_delivery, bool):
            return self._refuse(
                "invalid_filter", "offers_delivery must be true or false when supplied.", "offers_delivery"
            )
        if not isinstance(include_retired, bool):
            return self._refuse("invalid_filter", "include_retired must be true or false.", "include_retired")

        needle = query.strip().lower() if isinstance(query, str) and query.strip() else None
        matches: List[MerchantProfile] = []
        for merchant in self.config.merchants.values():
            if merchant.status == "retired" and not include_retired:
                continue
            if needle is not None:
                haystack = [merchant.name.lower()] + [item.title.lower() for item in merchant.cuisine_categories]
                if not any(needle in value for value in haystack):
                    continue
            if neighborhood is not None and merchant.neighborhood != neighborhood:
                continue
            if cuisine_category is not None:
                if cuisine_category not in [item.alias for item in merchant.cuisine_categories]:
                    continue
            if offers_delivery is not None:
                if merchant.delivery_coverage.offers_delivery is not offers_delivery:
                    continue
            matches.append(merchant)

        rows = [self._merchant_row(merchant) for merchant in matches]
        rows.sort(key=lambda row: row["name"])
        rows.sort(key=lambda row: (row["aggregate_rating"] is None, -(row["aggregate_rating"] or 0.0)))
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "merchants": rows[offset:offset + limit],
        }

    @tool
    def get_merchant(self, merchant_ref: str):
        """Reads one merchant profile in full, including its published-review standing.

        Args:
            merchant_ref: Merchant identifier from search_merchants, compare_merchants or register_merchant.
                Retired profiles stay readable by reference.

        Returns:
            {merchant} with identity, location, cuisine_categories, price_band, coordinates,
            delivery_coverage, status, published_at, updated_at, aggregate_rating, review_count and
            latest_visit_date; an unknown reference returns an error object with code merchant_not_found.
        """
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        merchant = self.config.merchants.get(merchant_ref)
        if merchant is None:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        return {"merchant": self._merchant_full(merchant)}

    @tool
    def compare_merchants(self, merchant_refs: List[str], include_retired: bool = False):
        """Compares 2-5 shortlisted merchants side by side, with their published reviews.

        Each row carries the merchant's neighbourhood, cuisine, price band, delivery coverage and
        standing plus its published reviews (review_ref, visit_date, rating, reviewer display name
        and text) so a coordinator can say which merchant comes out ahead. Drafts, discarded drafts
        and withdrawn reviews never appear here.

        Args:
            merchant_refs: 2-5 distinct merchant_ref values, typically the shortlist; rows come back in
                the supplied order.
            include_retired: Allow retired profiles in the comparison; defaults to false.

        Returns:
            {merchants[]} each with merchant_ref, name, neighborhood, cuisine_categories, price_band,
            delivery_coverage, status, aggregate_rating, review_count, latest_visit_date and
            published_reviews; unknown, retired or wrongly sized shortlists return an error object.
        """
        if not isinstance(merchant_refs, list):
            return self._refuse(
                "invalid_shortlist", "merchant_refs must be a list of 2 to 5 merchant identifiers.", "merchant_refs"
            )
        if not isinstance(include_retired, bool):
            return self._refuse("invalid_filter", "include_retired must be true or false.", "include_retired")
        if len(merchant_refs) < 2 or len(merchant_refs) > 5:
            return self._refuse(
                "invalid_shortlist",
                f"merchant_refs must hold 2 to 5 merchant identifiers; {len(merchant_refs)} were given.",
                "merchant_refs",
            )
        for ref in merchant_refs:
            if not isinstance(ref, str) or not ref.strip():
                return self._refuse(
                    "invalid_shortlist", "Every merchant_refs entry must be a merchant identifier.", "merchant_refs"
                )
        if len(dict.fromkeys(merchant_refs)) != len(merchant_refs):
            return self._refuse(
                "invalid_shortlist", "merchant_refs must be distinct merchant identifiers.", "merchant_refs"
            )
        for ref in merchant_refs:
            merchant = self.config.merchants.get(ref)
            if merchant is None:
                return self._refuse(
                    "merchant_not_found",
                    f"No merchant profile exists for merchant_ref {ref!r}.",
                    "merchant_refs",
                )
            if merchant.status == "retired" and not include_retired:
                return self._refuse(
                    "merchant_retired",
                    f"Merchant {ref!r} is retired; pass include_retired true to compare it.",
                    "merchant_refs",
                )
        rows = []
        for ref in merchant_refs:
            merchant = self.config.merchants[ref]
            row = self._merchant_row(merchant)
            row["published_reviews"] = [
                {
                    "review_ref": review.review_ref,
                    "visit_date": review.visit_date,
                    "rating": review.rating,
                    "reviewer": {"display_name": review.reviewer.display_name},
                    "text": review.text,
                }
                for review in self._published_reviews(ref)
            ]
            rows.append(row)
        return {"merchants": rows}

    @tool
    def list_merchant_reviews(
        self,
        merchant_ref: str,
        include_withdrawn: bool = False,
        limit: int = 20,
        offset: int = 0,
    ):
        """Lists one merchant's published reviews, newest visit date first.

        Drafts and discarded drafts never appear here; withdrawn reviews appear only with
        include_withdrawn true, together with their withdrawal reason, so the correction trail
        stays readable.

        Args:
            merchant_ref: Merchant identifier whose reviews are listed; retired merchants are readable.
            include_withdrawn: Also return withdrawn reviews with withdrawn_at and withdrawal_reason.
            limit: Page size from 1 to 50; defaults to 20.
            offset: Number of reviews to skip; defaults to 0.

        Returns:
            {total, limit, offset, reviews[]} with review_ref, merchant_ref, reviewer, visit_date, rating,
            text, status and published_at per review; a bad page or unknown merchant returns an error object.
        """
        limit, offset, refusal = self._check_page(limit, offset, 50, 20)
        if refusal is not None:
            return refusal
        if not isinstance(include_withdrawn, bool):
            return self._refuse("invalid_filter", "include_withdrawn must be true or false.", "include_withdrawn")
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        if merchant_ref not in self.config.merchants:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        wanted = ["published"] + (["withdrawn"] if include_withdrawn else [])
        reviews = [
            review
            for review in self.config.reviews.values()
            if review.merchant_ref == merchant_ref and review.status in wanted
        ]
        reviews.sort(key=lambda review: review.review_ref)
        reviews.sort(key=lambda review: review.visit_date, reverse=True)
        rows = [self._review_list_row(review) for review in reviews]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "reviews": rows[offset:offset + limit],
        }

    # ---- profile maintenance ---------------------------------------------

    def _slug_ref(self, name: str) -> str:
        letters = [ch for ch in name.lower() if ch.isalnum()]
        base = "mrc_" + "".join(letters) if letters else "mrc_merchant"
        candidate = base
        suffix = 2
        while candidate in self.config.merchants:
            candidate = f"{base}{suffix}"
            suffix += 1
        return candidate

    def _duplicate_merchant(self, name: str, street_address: str, exclude: str = "") -> Optional[str]:
        for ref, merchant in self.config.merchants.items():
            if ref == exclude:
                continue
            if (
                merchant.name.strip().lower() == name.strip().lower()
                and merchant.street_address.strip().lower() == street_address.strip().lower()
            ):
                return ref
        return None

    def _check_text(self, field: str, value, required: bool = True):
        if value is None:
            if required:
                return self._refuse("invalid_field", f"{field} is required.", field)
            return None
        if not isinstance(value, str) or len(value) == 0:
            return self._refuse("invalid_field", f"{field} must be a non-empty string.", field)
        return None

    def _check_price_band(self, price_band):
        if isinstance(price_band, bool) or not isinstance(price_band, int) or price_band < 1 or price_band > 4:
            return self._refuse("invalid_price_band", "price_band must be a whole number from 1 to 4.", "price_band")
        return None

    def _check_coordinate(self, field: str, value, bound: float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return self._refuse("invalid_coordinates", f"{field} must be a decimal degree number.", field)
        number = float(value)
        if not math.isfinite(number) or number < -bound or number > bound:
            return self._refuse(
                "invalid_coordinates", f"{field} must be between {-bound} and {bound} decimal degrees.", field
            )
        return None

    @tool
    def register_merchant(
        self,
        name: str,
        street_address: str,
        postal_code: str,
        neighborhood: str,
        cuisine_categories: List[Dict[str, str]],
        price_band: int,
        latitude: float,
        longitude: float,
        delivery_coverage: Dict[str, Union[bool, float, str, None]],
        city: Optional[str] = None,
        state: Optional[str] = None,
    ):
        """Registers a new merchant profile, which publishes it to the guide immediately.

        Registration is the only creation path and the returned merchant_ref is what a dinner case
        copies and what submit_review requires. The new profile starts with no published reviews, so
        its aggregate_rating and latest_visit_date are null and its review_count is 0.

        Args:
            name: Published merchant name, e.g. Sunset Slice Co.
            street_address: Street line, e.g. 88 State Street.
            postal_code: US postal code, e.g. 28806.
            neighborhood: Guide neighbourhood name, e.g. West Asheville.
            cuisine_categories: Non-empty list of {alias, title} pairs, e.g.
                [{"alias": "pizza", "title": "Pizza"}].
            price_band: Price band 1-4 rendered $ to $$$$.
            latitude: Decimal latitude, -90 to 90.
            longitude: Decimal longitude, -180 to 180.
            delivery_coverage: {offers_delivery, radius_km, origin_address, note}; radius_km greater than 0
                and origin_address are required when offers_delivery is true.
            city: City name; defaults to Asheville when omitted.
            state: Two-letter US state code; defaults to NC when omitted.

        Returns:
            {merchant} the full published profile including merchant_ref, published_at, updated_at and the
            null review standing; invalid fields or a duplicate name and street return an error object.
        """
        for field, value in (
            ("name", name),
            ("street_address", street_address),
            ("postal_code", postal_code),
            ("neighborhood", neighborhood),
        ):
            refusal = self._check_text(field, value)
            if refusal is not None:
                return refusal
        for field, value in (("city", city), ("state", state)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return self._refuse("invalid_field", f"{field} must be a non-empty string when supplied.", field)
        cuisines, refusal = _build_cuisines(cuisine_categories)
        if refusal is not None:
            return self._refuse(*refusal)
        refusal = self._check_price_band(price_band)
        if refusal is not None:
            return refusal
        for field, value, bound in (("latitude", latitude, 90.0), ("longitude", longitude, 180.0)):
            refusal = self._check_coordinate(field, value, bound)
            if refusal is not None:
                return refusal
        coverage, refusal = _build_coverage(delivery_coverage)
        if refusal is not None:
            return self._refuse(*refusal)
        existing = self._duplicate_merchant(name, street_address)
        if existing is not None:
            return self._refuse(
                "duplicate_merchant",
                f"Merchant {existing!r} already holds name {name!r} at {street_address!r}; "
                f"correct that profile with update_merchant instead.",
                "name",
            )

        merchant_ref = self._slug_ref(name)
        merchant = MerchantProfile(
            merchant_ref=merchant_ref,
            name=name,
            street_address=street_address,
            city=city if city is not None else "Asheville",
            state=state if state is not None else "NC",
            postal_code=postal_code,
            neighborhood=neighborhood,
            cuisine_categories=cuisines,
            price_band=price_band,
            coordinates=Coordinates(latitude=float(latitude), longitude=float(longitude)),
            delivery_coverage=coverage,
            status="published",
            published_at=self.config.current_time,
            updated_at=self.config.current_time,
            aggregate_rating=None,
            review_count=0,
            latest_visit_date=None,
        )
        self.config.merchants[merchant_ref] = merchant
        self._log_event("merchant_profile", merchant_ref, "merchant_registered", [])
        return {"merchant": self._merchant_full(merchant)}

    @tool
    def update_merchant(
        self,
        merchant_ref: str,
        name: Optional[str] = None,
        street_address: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        neighborhood: Optional[str] = None,
        cuisine_categories: Optional[List[Dict[str, str]]] = None,
        price_band: Optional[int] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        delivery_coverage: Optional[Dict[str, Union[bool, float, str, None]]] = None,
    ):
        """Corrects a merchant profile without disturbing its status, publication date or standing.

        Only supplied fields change; every supplied value is validated exactly as at registration and
        the corrected name and street must not duplicate another profile. The review-derived
        aggregate_rating, review_count and latest_visit_date are untouched, and one audit event keeps
        each superseded value readable through list_editor_events.

        Args:
            merchant_ref: Merchant identifier of the profile to correct.
            name: Replacement merchant name.
            street_address: Replacement street line.
            city: Replacement city.
            state: Replacement two-letter US state code.
            postal_code: Replacement US postal code.
            neighborhood: Replacement neighbourhood name.
            cuisine_categories: Replacement non-empty list of {alias, title} pairs; replaces the whole list.
            price_band: Replacement price band 1-4.
            latitude: Replacement decimal latitude, -90 to 90.
            longitude: Replacement decimal longitude, -180 to 180.
            delivery_coverage: Replacement {offers_delivery, radius_km, origin_address, note} object.

        Returns:
            {merchant} the corrected profile; an unknown merchant, invalid field, duplicate name and street
            or a call with nothing to change returns an error object and stores nothing.
        """
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        merchant = self.config.merchants.get(merchant_ref)
        if merchant is None:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        supplied = {
            "name": name,
            "street_address": street_address,
            "city": city,
            "state": state,
            "postal_code": postal_code,
            "neighborhood": neighborhood,
            "cuisine_categories": cuisine_categories,
            "price_band": price_band,
            "latitude": latitude,
            "longitude": longitude,
            "delivery_coverage": delivery_coverage,
        }
        if all(value is None for value in supplied.values()):
            return self._refuse(
                "no_changes",
                "No recognised field was supplied; pass at least one field to correct.",
                "merchant_ref",
            )
        for field in ("name", "street_address", "city", "state", "postal_code", "neighborhood"):
            value = supplied[field]
            if value is not None:
                refusal = self._check_text(field, value)
                if refusal is not None:
                    return refusal
        if cuisine_categories is not None:
            cuisines, refusal = _build_cuisines(cuisine_categories)
            if refusal is not None:
                return self._refuse(*refusal)
            supplied["cuisine_categories"] = cuisines
        if price_band is not None:
            refusal = self._check_price_band(price_band)
            if refusal is not None:
                return refusal
        for field, bound in (("latitude", 90.0), ("longitude", 180.0)):
            if supplied[field] is not None:
                refusal = self._check_coordinate(field, supplied[field], bound)
                if refusal is not None:
                    return refusal
        if delivery_coverage is not None:
            coverage, refusal = _build_coverage(delivery_coverage)
            if refusal is not None:
                return self._refuse(*refusal)
            supplied["delivery_coverage"] = coverage

        candidate = merchant.model_copy(deep=True)
        if latitude is not None:
            candidate.coordinates.latitude = float(latitude)
        if longitude is not None:
            candidate.coordinates.longitude = float(longitude)
        changes: List[FieldChange] = []
        for field in (
            "name",
            "street_address",
            "city",
            "state",
            "postal_code",
            "neighborhood",
            "price_band",
        ):
            value = supplied[field]
            if value is None:
                continue
            before = getattr(candidate, field)
            if before == value:
                continue
            setattr(candidate, field, value)
            changes.append(FieldChange(field=field, before=before, after=value))
        if cuisine_categories is not None:
            before = [{"alias": item.alias, "title": item.title} for item in candidate.cuisine_categories]
            after = [{"alias": item.alias, "title": item.title} for item in supplied["cuisine_categories"]]
            if before != after:
                candidate.cuisine_categories = supplied["cuisine_categories"]
                changes.append(FieldChange(field="cuisine_categories", before=before, after=after))
        if delivery_coverage is not None:
            before = self._coverage(candidate.delivery_coverage)
            after = self._coverage(supplied["delivery_coverage"])
            if before != after:
                candidate.delivery_coverage = supplied["delivery_coverage"]
                changes.append(
                    FieldChange(
                        field="delivery_coverage",
                        before=DeliveryCoverage(**before),
                        after=supplied["delivery_coverage"],
                    )
                )
        if latitude is not None:
            before = merchant.coordinates.latitude
            if before != float(latitude):
                changes.append(FieldChange(field="latitude", before=before, after=float(latitude)))
        if longitude is not None:
            before = merchant.coordinates.longitude
            if before != float(longitude):
                changes.append(FieldChange(field="longitude", before=before, after=float(longitude)))
        if not changes:
            return self._refuse(
                "no_changes",
                "The supplied values already match the profile; nothing was changed.",
                "merchant_ref",
            )
        duplicate = self._duplicate_merchant(candidate.name, candidate.street_address, exclude=merchant_ref)
        if duplicate is not None:
            return self._refuse(
                "duplicate_merchant",
                f"Merchant {duplicate!r} already holds name {candidate.name!r} at "
                f"{candidate.street_address!r}; choose a different name or street.",
                "name",
            )

        candidate.updated_at = self.config.current_time
        self.config.merchants[merchant_ref] = candidate
        self._log_event("merchant_profile", merchant_ref, "merchant_corrected", changes)
        return {"merchant": self._merchant_full(candidate)}

    @tool
    def retire_merchant(self, merchant_ref: str):
        """Retires a published profile so it leaves default search and cannot receive new reviews.

        Existing published reviews and the merchant's standing stay readable by reference, and drafts
        pointing at the merchant are kept but will refuse to publish until it is reinstated.

        Args:
            merchant_ref: Merchant identifier of the published profile to retire.

        Returns:
            {merchant} the retired profile with its unchanged aggregates; an unknown merchant returns
            merchant_not_found and an already retired one returns invalid_status, storing nothing.
        """
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        merchant = self.config.merchants.get(merchant_ref)
        if merchant is None:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        if merchant.status != "published":
            return self._refuse(
                "invalid_status",
                f"Merchant {merchant_ref!r} is already retired; no change was made.",
                "merchant_ref",
            )
        merchant.status = "retired"
        merchant.updated_at = self.config.current_time
        self._log_event(
            "merchant_profile",
            merchant_ref,
            "merchant_retired",
            [FieldChange(field="status", before="published", after="retired")],
        )
        return {"merchant": self._merchant_full(merchant)}

    @tool
    def reinstate_merchant(self, merchant_ref: str):
        """Returns a retired profile to published status so it is searchable and comparable again.

        published_at and every review aggregate are unchanged and nothing is published by the act:
        each blocked draft still needs its own publish_review call.

        Args:
            merchant_ref: Merchant identifier of the retired profile to reinstate.

        Returns:
            {merchant} the reinstated profile; an unknown merchant returns merchant_not_found and an
            already published one returns invalid_status, storing nothing.
        """
        if not isinstance(merchant_ref, str) or not merchant_ref.strip():
            return self._refuse("merchant_not_found", "merchant_ref must be a merchant identifier.", "merchant_ref")
        merchant = self.config.merchants.get(merchant_ref)
        if merchant is None:
            return self._refuse(
                "merchant_not_found",
                f"No merchant profile exists for merchant_ref {merchant_ref!r}.",
                "merchant_ref",
            )
        if merchant.status != "retired":
            return self._refuse(
                "invalid_status",
                f"Merchant {merchant_ref!r} is already published; no change was made.",
                "merchant_ref",
            )
        merchant.status = "published"
        merchant.updated_at = self.config.current_time
        self._log_event(
            "merchant_profile",
            merchant_ref,
            "merchant_reinstated",
            [FieldChange(field="status", before="retired", after="published")],
        )
        return {"merchant": self._merchant_full(merchant)}

    # ---- review gate -----------------------------------------------------

    def _next_review_ref(self) -> str:
        return _next_ref(self.config.reviews.keys(), "rev_")

    @tool
    def submit_review(
        self,
        merchant_ref: str,
        reviewer_ref: str,
        display_name: str,
        visit_date: str,
        rating: int,
        text: str,
        submitted_via_reference: Optional[str] = None,
    ):
        """Records a diner's review submission as a draft for the editor gate.

        A draft has no effect on the merchant's standing or on any comparison read. The visit date must
        be a YYYY-MM-DD America/New_York calendar date on or before the current local date, and the
        merchant must exist and be published. A published review for the same merchant, reviewer and
        visit date blocks the submission.

        Args:
            merchant_ref: Merchant being reviewed, from search_merchants or compare_merchants.
            reviewer_ref: Opaque reviewer identifier, e.g. the coordinator's club reference.
            display_name: Author name shown with the published review.
            visit_date: Visit calendar date, YYYY-MM-DD in America/New_York; not later than today locally.
            rating: Whole-number rating 1-5.
            text: Review body, 1-5000 characters.
            submitted_via_reference: Optional opaque upstream reference kept for traceability only.

        Returns:
            {review} the stored draft with its review_ref, status draft and submitted_at; an unknown or
            retired merchant, future visit date, bad rating or text, or duplicate key returns an error object.
        """
        refusal = self._validate_review_fields(
            merchant_ref, reviewer_ref, display_name, visit_date, rating, text
        )
        if refusal is not None:
            return refusal
        if submitted_via_reference is not None and not isinstance(submitted_via_reference, str):
            return self._refuse(
                "invalid_field",
                "submitted_via_reference must be a string when supplied.",
                "submitted_via_reference",
            )
        duplicate = self._duplicate_published(merchant_ref, reviewer_ref, visit_date)
        if duplicate is not None:
            return self._refuse(
                "duplicate_review",
                f"Published review {duplicate.review_ref} already covers merchant_ref {merchant_ref!r}, "
                f"reviewer_ref {reviewer_ref!r} and visit_date {visit_date!r}; withdraw it before "
                f"submitting a replacement.",
                "visit_date",
            )
        review_ref = self._next_review_ref()
        review = Review(
            review_ref=review_ref,
            merchant_ref=merchant_ref,
            reviewer=Reviewer(reviewer_ref=reviewer_ref, display_name=display_name),
            visit_date=visit_date,
            rating=rating,
            text=text,
            status="draft",
            submitted_at=self.config.current_time,
            published_at=None,
            withdrawn_at=None,
            discarded_at=None,
            withdrawal_reason=None,
            submitted_via_reference=submitted_via_reference,
        )
        self.config.reviews[review_ref] = review
        self._log_event("review", review_ref, "review_submitted", [])
        return {"review": self._review_public(review)}

    @tool
    def update_draft_review(
        self,
        review_ref: str,
        merchant_ref: Optional[str] = None,
        display_name: Optional[str] = None,
        visit_date: Optional[str] = None,
        rating: Optional[int] = None,
        text: Optional[str] = None,
    ):
        """Corrects an unpublished draft review, re-validating the complete resulting record.

        Only drafts can be corrected; a published, withdrawn or discarded review is never edited in
        place. Every supplied value is re-checked exactly as at submission, including the merchant's
        published status, the local visit-date rule and the duplicate published key.

        Args:
            review_ref: Draft review identifier returned by submit_review.
            merchant_ref: Replacement merchant reference, e.g. when the draft was aimed at the wrong merchant.
            display_name: Replacement author display name.
            visit_date: Replacement visit date, YYYY-MM-DD in America/New_York; not later than today locally.
            rating: Replacement whole-number rating 1-5.
            text: Replacement review body, 1-5000 characters.

        Returns:
            {review} the corrected draft with submitted_at unchanged; a non-draft reference returns
            review_not_draft and any invalid field or duplicate key returns an error object, storing nothing.
        """
        if not isinstance(review_ref, str) or not review_ref.strip():
            return self._refuse("review_not_found", "review_ref must be a review identifier.", "review_ref")
        review = self.config.reviews.get(review_ref)
        if review is None:
            return self._refuse(
                "review_not_found", f"No review exists for review_ref {review_ref!r}.", "review_ref"
            )
        if review.status != "draft":
            return self._refuse(
                "review_not_draft",
                f"Review {review_ref!r} has status {review.status!r}; only drafts can be corrected.",
                "review_ref",
            )
        supplied = {
            "merchant_ref": merchant_ref,
            "display_name": display_name,
            "visit_date": visit_date,
            "rating": rating,
            "text": text,
        }
        if all(value is None for value in supplied.values()):
            return self._refuse(
                "no_changes", "No field was supplied; pass at least one field to correct.", "review_ref"
            )
        resulting_merchant = merchant_ref if merchant_ref is not None else review.merchant_ref
        resulting_name = display_name if display_name is not None else review.reviewer.display_name
        resulting_visit = visit_date if visit_date is not None else review.visit_date
        resulting_rating = rating if rating is not None else review.rating
        resulting_text = text if text is not None else review.text
        refusal = self._validate_review_fields(
            resulting_merchant,
            review.reviewer.reviewer_ref,
            resulting_name,
            resulting_visit,
            resulting_rating,
            resulting_text,
        )
        if refusal is not None:
            return refusal
        duplicate = self._duplicate_published(
            resulting_merchant, review.reviewer.reviewer_ref, resulting_visit, exclude=review_ref
        )
        if duplicate is not None:
            return self._refuse(
                "duplicate_review",
                f"Published review {duplicate.review_ref} already covers merchant_ref {resulting_merchant!r}, "
                f"reviewer_ref {review.reviewer.reviewer_ref!r} and visit_date {resulting_visit!r}; withdraw it "
                f"before submitting a replacement.",
                "visit_date",
            )
        changes: List[FieldChange] = []
        if merchant_ref is not None and merchant_ref != review.merchant_ref:
            changes.append(FieldChange(field="merchant_ref", before=review.merchant_ref, after=merchant_ref))
            review.merchant_ref = merchant_ref
        if display_name is not None and display_name != review.reviewer.display_name:
            changes.append(
                FieldChange(field="display_name", before=review.reviewer.display_name, after=display_name)
            )
            review.reviewer = Reviewer(reviewer_ref=review.reviewer.reviewer_ref, display_name=display_name)
        if visit_date is not None and visit_date != review.visit_date:
            changes.append(FieldChange(field="visit_date", before=review.visit_date, after=visit_date))
            review.visit_date = visit_date
        if rating is not None and rating != review.rating:
            changes.append(FieldChange(field="rating", before=review.rating, after=rating))
            review.rating = rating
        if text is not None and text != review.text:
            changes.append(FieldChange(field="text", before=review.text, after=text))
            review.text = text
        if not changes:
            return self._refuse(
                "no_changes",
                "The supplied values already match the draft; nothing was changed.",
                "review_ref",
            )
        self.config.reviews[review_ref] = review
        self._log_event("review", review_ref, "review_corrected", changes)
        return {"review": self._review_public(review)}

    @tool
    def discard_draft_review(self, review_ref: str):
        """Discards a draft submission so it never reaches the guide, keeping it readable.

        The discarded draft changes no merchant aggregate because a draft never contributed to one.
        It cannot afterwards be corrected, published or withdrawn; start again with submit_review.

        Args:
            review_ref: Draft review identifier to discard.

        Returns:
            {review} the discarded review with status discarded and discarded_at; an unknown reference
            returns review_not_found and a non-draft one returns review_not_draft, storing nothing.
        """
        if not isinstance(review_ref, str) or not review_ref.strip():
            return self._refuse("review_not_found", "review_ref must be a review identifier.", "review_ref")
        review = self.config.reviews.get(review_ref)
        if review is None:
            return self._refuse(
                "review_not_found", f"No review exists for review_ref {review_ref!r}.", "review_ref"
            )
        if review.status != "draft":
            return self._refuse(
                "review_not_draft",
                f"Review {review_ref!r} has status {review.status!r}; only drafts can be discarded.",
                "review_ref",
            )
        review.status = "discarded"
        review.discarded_at = self.config.current_time
        self.config.reviews[review_ref] = review
        self._log_event(
            "review",
            review_ref,
            "review_discarded",
            [FieldChange(field="status", before="draft", after="discarded")],
        )
        return {"review": self._review_public(review)}

    @tool
    def publish_review(self, review_ref: str):
        """Runs the editor gate that publishes a draft and moves the merchant's standing.

        At publication it re-checks that the merchant still exists and is published, that the visit
        date is not later than the current America/New_York date and that no published review already
        holds the same merchant, reviewer and visit date. On success the merchant's aggregate rating,
        review count and latest visit date are recomputed from its published reviews only.

        Args:
            review_ref: Draft review identifier to publish.

        Returns:
            {review, merchant_standing} with the published review and the merchant's recomputed
            merchant_ref, aggregate_rating, review_count and latest_visit_date; a refused gate returns
            an error object and leaves the draft unchanged and correctable.
        """
        if not isinstance(review_ref, str) or not review_ref.strip():
            return self._refuse("review_not_found", "review_ref must be a review identifier.", "review_ref")
        review = self.config.reviews.get(review_ref)
        if review is None:
            return self._refuse(
                "review_not_found", f"No review exists for review_ref {review_ref!r}.", "review_ref"
            )
        if review.status != "draft":
            return self._refuse(
                "review_not_draft",
                f"Review {review_ref!r} has status {review.status!r}; only drafts can be published.",
                "review_ref",
            )
        refusal = self._validate_review_fields(
            review.merchant_ref,
            review.reviewer.reviewer_ref,
            review.reviewer.display_name,
            review.visit_date,
            review.rating,
            review.text,
        )
        if refusal is not None:
            return refusal
        duplicate = self._duplicate_published(
            review.merchant_ref, review.reviewer.reviewer_ref, review.visit_date, exclude=review_ref
        )
        if duplicate is not None:
            return self._refuse(
                "duplicate_review",
                f"Published review {duplicate.review_ref} already covers merchant_ref {review.merchant_ref!r}, "
                f"reviewer_ref {review.reviewer.reviewer_ref!r} and visit_date {review.visit_date!r}; withdraw it "
                f"before publishing this draft.",
                "review_ref",
            )
        review.status = "published"
        review.published_at = self.config.current_time
        self.config.reviews[review_ref] = review
        self._apply_standing(review.merchant_ref)
        self._log_event(
            "review",
            review_ref,
            "review_published",
            [FieldChange(field="status", before="draft", after="published")],
        )
        return {
            "review": self._review_public(review),
            "merchant_standing": self._standing_row(review.merchant_ref),
        }

    @tool
    def withdraw_review(
        self,
        review_ref: str,
        reason_code: Literal[
            "incorrect_visit_date",
            "incorrect_rating",
            "wrong_merchant",
            "duplicate_submission",
            "other",
        ],
        note: str,
    ):
        """Withdraws a published review with a reason, keeping it readable and out of the standing.

        The withdrawn record stays readable through get_review and through list_merchant_reviews with
        include_withdrawn true, but no longer appears in compare_merchants or the merchant's aggregates.
        The merchant's rating, review count and latest visit date are recomputed without it, and the
        published-review key is free again so a replacement is a fresh submit_review.

        Args:
            review_ref: Published review identifier to withdraw.
            reason_code: incorrect_visit_date | incorrect_rating | wrong_merchant | duplicate_submission | other.
            note: Required free-text explanation kept with the withdrawal.

        Returns:
            {review, merchant_standing} with the withdrawn review and the merchant's recomputed standing;
            a non-published reference or invalid reason returns an error object, storing nothing.
        """
        if not isinstance(review_ref, str) or not review_ref.strip():
            return self._refuse("review_not_found", "review_ref must be a review identifier.", "review_ref")
        review = self.config.reviews.get(review_ref)
        if review is None:
            return self._refuse(
                "review_not_found", f"No review exists for review_ref {review_ref!r}.", "review_ref"
            )
        if review.status != "published":
            return self._refuse(
                "review_not_draft",
                f"Review {review_ref!r} has status {review.status!r}; only published reviews can be withdrawn.",
                "review_ref",
            )
        if reason_code not in WITHDRAWAL_CODES:
            return self._refuse(
                "invalid_withdrawal_reason",
                f"reason_code must be one of {', '.join(WITHDRAWAL_CODES)}.",
                "reason_code",
            )
        if not isinstance(note, str) or len(note) == 0:
            return self._refuse(
                "invalid_withdrawal_reason",
                "note must be a non-empty explanation kept with the withdrawal.",
                "note",
            )
        review.status = "withdrawn"
        review.withdrawn_at = self.config.current_time
        review.withdrawal_reason = WithdrawalReason(code=reason_code, note=note)
        self.config.reviews[review_ref] = review
        self._apply_standing(review.merchant_ref)
        self._log_event(
            "review",
            review_ref,
            "review_withdrawn",
            [
                FieldChange(field="status", before="published", after="withdrawn"),
                FieldChange(field="withdrawal_reason.code", before=None, after=reason_code),
                FieldChange(field="withdrawal_reason.note", before=None, after=note),
            ],
        )
        return {
            "review": self._review_public(review),
            "merchant_standing": self._standing_row(review.merchant_ref),
        }

    @tool
    def get_review(self, review_ref: str):
        """Reads one review in any status, including drafts and discarded submissions.

        Args:
            review_ref: Review identifier from submit_review, publish_review, withdraw_review or a
                merchant review list.

        Returns:
            {review} with review_ref, merchant_ref, merchant_name, reviewer, visit_date, rating, text,
            status, submitted_at, published_at, discarded_at, withdrawn_at, withdrawal_reason,
            submitted_via_reference and counts_toward_standing; an unknown reference returns review_not_found.
        """
        if not isinstance(review_ref, str) or not review_ref.strip():
            return self._refuse("review_not_found", "review_ref must be a review identifier.", "review_ref")
        review = self.config.reviews.get(review_ref)
        if review is None:
            return self._refuse(
                "review_not_found", f"No review exists for review_ref {review_ref!r}.", "review_ref"
            )
        row = self._review_public(review)
        merchant = self.config.merchants.get(review.merchant_ref)
        row["merchant_name"] = merchant.name if merchant is not None else None
        row["counts_toward_standing"] = review.status == "published"
        return {"review": row}

    @tool
    def list_editor_events(
        self,
        entity_type: Literal["merchant_profile", "review"],
        entity_ref: str,
        limit: int = 50,
        offset: int = 0,
    ):
        """Reads the append-only audit trail for one merchant profile or one review.

        Retired profiles and withdrawn or discarded reviews keep their full history, so superseded
        profile values and every review-gate transition stay inspectable.

        Args:
            entity_type: merchant_profile | review.
            entity_ref: merchant_ref or review_ref whose audit history is requested.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Number of events to skip; defaults to 0.

        Returns:
            {total, limit, offset, events[]} with event_id, entity_type, entity_ref, action, actor_ref,
            occurred_at and changes[{field, before, after}] ordered oldest first; an unknown entity type,
            unknown reference or bad page returns an error object.
        """
        if entity_type not in ("merchant_profile", "review"):
            return self._refuse(
                "invalid_entity_type", "entity_type must be merchant_profile or review.", "entity_type"
            )
        limit, offset, refusal = self._check_page(limit, offset, 100, 50)
        if refusal is not None:
            return refusal
        if not isinstance(entity_ref, str) or not entity_ref.strip():
            return self._refuse("record_not_found", "entity_ref must be a record identifier.", "entity_ref")
        known = self.config.merchants if entity_type == "merchant_profile" else self.config.reviews
        if entity_ref not in known:
            return self._refuse(
                "record_not_found",
                f"No {entity_type} record exists for entity_ref {entity_ref!r}.",
                "entity_ref",
            )
        events = [
            event
            for event in self.config.events.values()
            if event.entity_type == entity_type and event.entity_ref == entity_ref
        ]
        events.sort(key=lambda event: event.event_id)
        events.sort(key=lambda event: _instant(event.occurred_at))
        rows = [
            {
                "event_id": event.event_id,
                "entity_type": event.entity_type,
                "entity_ref": event.entity_ref,
                "action": event.action,
                "actor_ref": event.actor_ref,
                "occurred_at": event.occurred_at,
                "changes": [
                    {
                        "field": change.field,
                        "before": (
                            change.before.model_dump()
                            if isinstance(change.before, BaseModel)
                            else [
                                item.model_dump() if isinstance(item, BaseModel) else item
                                for item in change.before
                            ]
                            if isinstance(change.before, list)
                            else change.before
                        ),
                        "after": (
                            change.after.model_dump()
                            if isinstance(change.after, BaseModel)
                            else [
                                item.model_dump() if isinstance(item, BaseModel) else item
                                for item in change.after
                            ]
                            if isinstance(change.after, list)
                            else change.after
                        ),
                    }
                    for change in event.changes
                ],
            }
            for event in events
        ]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "events": rows[offset:offset + limit],
        }


TOOL_CLASS = MerchantIndex
