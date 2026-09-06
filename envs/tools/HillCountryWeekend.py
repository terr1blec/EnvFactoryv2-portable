"""Hill Country Weekend — Texas Hill Country lodging + winery reservation environment.

Implements an Expedia Rapid-style lodging booking flow, a Tock-style winery
reservation flow, the 290 Wine Shuttle hop-on/hop-off pass, and a weekend trip
aggregation layer. All state lives in the Pydantic main model so that
``model_dump()`` captures everything deterministically.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Patron(BaseModel):
    """A traveler identity shared across trip, lodging, winery, and shuttle."""
    id: int = Field(..., ge=0, description="Unique patron id assigned by the system")
    email: str = Field(..., description="Unique patron email used as the lookup key across all tools")
    first_name: str = Field(..., description="Patron first name")
    last_name: str = Field(..., description="Patron last name")
    phone: str = Field(default="", description="Optional patron phone number without country code")
    phone_country_code: str = Field(default="", description="Optional phone country code, e.g. '+1 US'")
    zip_code: str = Field(default="", description="Patron postal code, e.g. '78701'")
    iso_country_code: str = Field(default="US", description="ISO country code")


class CancelPenalty(BaseModel):
    """Rapid-style cancellation penalty object (informational in this environment)."""
    start: str = Field(..., description="Penalty window start date")
    end: str = Field(..., description="Penalty window end date")
    amount: str = Field(..., description="Penalty description")
    currency: str = Field(default="USD", description="Penalty currency")


class RoomRate(BaseModel):
    """A bookable room/rate offer inside a property's availability catalog."""
    room_id: str = Field(..., description="Rapid-style room id unique per property")
    room_name: str = Field(..., description="Room display name")
    bed_groups: List[str] = Field(default=[], description="Bed configurations such as ['1 King Bed']")
    sleeps: int = Field(..., ge=1, le=8, description="Maximum occupancy derived from the bed configuration")
    rate_id: str = Field(..., description="Rapid-style rate id unique per room")
    rate_name: str = Field(..., description="Rate display name")
    status: str = Field(default="available", description="One of available, price_changed, sold_out")
    available_rooms: int = Field(default=0, ge=0, description="Remaining bookable rooms at this rate")
    refundable: bool = Field(default=True, description="Whether the rate is refundable")
    nightly_rate_cents: int = Field(..., ge=0, description="One-night room rate in cents")
    cancel_penalties: List[CancelPenalty] = Field(default=[], description="Cancellation penalty objects")
    merchant_of_record: str = Field(default="expedia", description="Either expedia or property")


class Property(BaseModel):
    """Read-only catalog of Fredericksburg-area lodging."""
    property_id: str = Field(..., description="Unique Expedia-style property id")
    name: str = Field(..., description="Property display name")
    property_type: str = Field(..., description="One of hotel, bed_and_breakfast, winery_resort, cabin, motel")
    address: str = Field(default="", description="Street address")
    city: str = Field(..., description="Fredericksburg, Johnson City, or Stonewall")
    zip_code: str = Field(..., description="Property postal code")
    star_rating: float = Field(default=0.0, ge=0, le=5, description="Star rating from 1 to 5")
    amenities: List[str] = Field(default=[], description="Amenity flags such as pool, wifi, parking")
    resort_fee_usd: int = Field(default=0, ge=0, description="Daily resort/amenity fee in whole USD")
    weekend_min_stay: int = Field(default=1, ge=1, description="Minimum nights for a weekend stay")
    cancellation_cutoff_hours: int = Field(default=48, ge=0, description="Cancellation notice in hours before check-in")
    description: str = Field(default="", description="Marketing copy")


class RoomCatalog(BaseModel):
    """Room/rate availability for one property, keyed by room_id then rate_id."""
    rooms: Dict[str, Dict[str, RoomRate]] = Field(default={}, description="room_id -> rate_id -> RoomRate")


class Winery(BaseModel):
    """Read-only catalog of Wine Road 290 wineries."""
    winery_id: str = Field(..., description="Unique slug id")
    name: str = Field(..., description="Winery display name")
    region: str = Field(..., description="One of highway_290, downtown, hye, stonewall, johnson_city")
    address: str = Field(default="", description="Street address")
    features: List[str] = Field(default=[], description="Wine Road 290 feature flags")
    tasting_fee_avg_usd: int = Field(default=22, ge=0, description="Average tasting fee in whole USD")
    booking_system: str = Field(default="tock", description="One of tock, cellarpass, walk_in")
    description: str = Field(default="", description="Distilled marketing copy")
    business_id: int = Field(default=0, ge=0, description="Internal Tock-style business id")
    domain_name: str = Field(default="", description="Internal Tock-style business domain")


class ExperienceOption(BaseModel):
    """A Tock-style add-on option offered on a tasting experience."""
    id: int = Field(..., ge=0, description="Option id unique per experience")
    name: str = Field(..., description="Option display name")
    amount_cents: int = Field(..., ge=0, description="Per-unit price in cents")
    pos_sku: str = Field(default="", description="POS SKU")


class TastingExperience(BaseModel):
    """A priced Tock-style winery offering."""
    id: int = Field(..., ge=0, description="Experience id unique per winery")
    winery_id: str = Field(..., description="Foreign key to Winery.winery_id")
    name: str = Field(..., description="Experience display name")
    amount_cents: int = Field(..., ge=0, description="Per-guest experience price in cents")
    variety: str = Field(default="RESERVATION", description="One of RESERVATION, PREPAID, DEPOSIT, EVENT")
    duration_minutes: int = Field(default=60, ge=45, le=120, description="Typical duration in minutes")
    min_party_size: int = Field(default=1, ge=1, description="Minimum party size")
    max_party_size: int = Field(default=12, ge=1, le=12, description="Maximum party size")
    time_slots: List[str] = Field(default=[], description="Service-day opening times in 24-hour HH:MM")
    slot_capacity: int = Field(default=12, ge=1, description="Total seats per time slot")
    cancellation_policy: str = Field(default="flexible_48h", description="One of flexible_48h or non_refundable")
    options: List[ExperienceOption] = Field(default=[], description="Add-on options offered on the experience")
    description: str = Field(default="", description="Experience marketing copy")
    pos_sku: str = Field(default="", description="POS SKU used in Tock-style snapshots")


class WineryCatalog(BaseModel):
    """A winery plus its bookable tasting experiences."""
    winery: Winery = Field(..., description="Winery catalog entry")
    experiences: Dict[int, TastingExperience] = Field(default={}, description="experience id -> TastingExperience")


class TockBusiness(BaseModel):
    """Tock Business object embedded in a reservation."""
    id: int = Field(..., ge=0, description="Business id")
    name: str = Field(..., description="Business display name")
    domain_name: str = Field(default="", description="Business domain name")
    locale: str = Field(default="en-us", description="Locale")
    currency_code: str = Field(default="USD", description="Currency code")
    time_zone: str = Field(default="America/Chicago", description="Business time zone")


class ReservationExperience(BaseModel):
    """Tock PurchasedExperience snapshot stored on a reservation."""
    id: int = Field(..., ge=0, description="Experience id")
    name: str = Field(..., description="Experience display name")
    amount_cents: int = Field(..., ge=0, description="Per-guest price in cents")
    pos_sku: str = Field(default="", description="POS SKU")
    variety: str = Field(default="RESERVATION", description="Experience variety")
    cancellation_policy: str = Field(default="flexible_48h", description="Cancellation policy snapshot")


class ReservationOption(BaseModel):
    """Tock PurchasedOption snapshot stored on a reservation."""
    id: int = Field(..., ge=0, description="Option id")
    name: str = Field(..., description="Option display name")
    amount_cents: int = Field(..., ge=0, description="Price in cents")
    pos_sku: str = Field(default="", description="POS SKU")


class TockFee(BaseModel):
    """Tock PurchasedFee (automatic fee) record."""
    id: int = Field(..., ge=0, description="Fee id")
    name: str = Field(..., description="Fee name")
    amount_cents: int = Field(..., ge=0, description="Fee amount in cents")


class TockPayment(BaseModel):
    """Tock Payment record."""
    id: int = Field(..., ge=0, description="Payment id")
    amount: int = Field(..., ge=0, description="Payment amount in cents")
    payment_type: str = Field(..., description="CREDIT_CARD, PAY_ON_SITE, or TOCK_GIFT_CARD")
    processor_id: str = Field(default="", description="Processor id")
    processor_fee_cents: int = Field(default=0, ge=0, description="Processor fee in cents")
    tock_fee_cents: int = Field(default=0, ge=0, description="Tock fee in cents")


class TockRefund(BaseModel):
    """Tock Refund record."""
    id: int = Field(..., ge=0, description="Refund id")
    amount: int = Field(..., ge=0, description="Refund amount in cents")
    is_dispute: bool = Field(default=False, description="Whether the refund is disputed")
    status: str = Field(default="COMPLETE", description="COMPLETE, DEFERRED, or ERROR")
    processor_id: str = Field(default="", description="Processor id")
    processor_fee_refunded_cents: int = Field(default=0, ge=0, description="Refunded processor fee in cents")
    tock_fee_refunded_cents: int = Field(default=0, ge=0, description="Refunded Tock fee in cents")


class TockQuestion(BaseModel):
    """Checkout question and responses."""
    name: str = Field(..., description="Question name")
    response: List[str] = Field(default=[], description="Question responses")


class WineryReservation(BaseModel):
    """A Tock-style winery tasting reservation."""
    id: int = Field(..., ge=0, description="Unique reservation id")
    business: TockBusiness = Field(..., description="Tock Business object")
    date_time: str = Field(..., description="Start time in business time zone, 24-hour HH:MM")
    party_size: int = Field(..., ge=1, description="Number of guests")
    experience: ReservationExperience = Field(..., description="Tock PurchasedExperience snapshot")
    option: List[ReservationOption] = Field(default=[], description="Selected add-on options")
    fee: List[TockFee] = Field(default=[], description="Automatic fees")
    subtotal_cents: int = Field(..., ge=0, description="Experience x party size plus options")
    tax_rate: float = Field(default=0.0825, description="Applied sales tax rate")
    tax_cents: int = Field(..., ge=0, description="Calculated tax in cents")
    service_charge_cents: int = Field(default=0, ge=0, description="Service charge in cents")
    gratuity_cents: int = Field(default=0, ge=0, description="Gratuity in cents")
    total_price_cents: int = Field(..., ge=0, description="Final total in cents")
    net_amount_paid_cents: int = Field(..., ge=0, description="Amount collected at booking")
    amount_due_cents: int = Field(..., ge=0, description="total_price_cents minus net_amount_paid_cents")
    created_timestamp: int = Field(..., ge=0, description="Creation time in ms since Unix epoch")
    last_updated_timestamp: int = Field(..., ge=0, description="Last modification time in ms since Unix epoch")
    service_date_timestamp: int = Field(..., ge=0, description="Service date in ms since Unix epoch")
    is_cancelled: bool = Field(default=False, description="True once cancelled; no modifications after cancel")
    owner_patron: Patron = Field(..., description="Tock Patron object of the reservation owner")
    diner_patron: Patron = Field(..., description="Tock Patron object of the diner")
    party_state: str = Field(default="EXPECTED", description="EXPECTED, ARRIVED, SEATED, LEFT, NO_SHOW, CANCELLED")
    sequence_id: int = Field(default=0, ge=0, description="Increments on each accepted edit")
    confirmation_code: str = Field(..., description="Always 8 characters")
    payment: List[TockPayment] = Field(default=[], description="Payment records")
    refund: List[TockRefund] = Field(default=[], description="Refund records")
    question: List[TockQuestion] = Field(default=[], description="Checkout questions and responses")
    winery_id: str = Field(default="", description="Internal foreign key to Winery.winery_id")
    service_date: str = Field(default="", description="Service date in YYYY-MM-DD")


class RoomTotals(BaseModel):
    """Per-room totals stored on a lodging itinerary."""
    room_total: int = Field(..., ge=0, description="Room total in cents")
    tax: int = Field(..., ge=0, description="Tax in cents")
    resort_fee: int = Field(..., ge=0, description="Resort fee in cents")
    grand_total: int = Field(..., ge=0, description="Grand total in cents")
    billable_currency: str = Field(default="USD", description="Billable currency")


class ItineraryRate(BaseModel):
    """Rate snapshot inside an itinerary room."""
    id: str = Field(..., description="Rate id")
    status: str = Field(default="available", description="Rate status")
    totals: RoomTotals = Field(..., description="Per-room totals")


class ItineraryRoom(BaseModel):
    """A confirmed room inside a lodging itinerary."""
    id: str = Field(..., description="Room id")
    confirmation_number: str = Field(default="", description="Property confirmation number")
    room_id: str = Field(..., description="Room id")
    status: str = Field(default="booked", description="Room status (booked or cancelled)")
    rates: ItineraryRate = Field(..., description="Rate snapshot with totals")
    given_name: str = Field(default="", description="Guest first name")
    family_name: str = Field(default="", description="Guest last name")
    traveler_reference: str = Field(default="", description="Traveler reference")


class LodgingTotals(BaseModel):
    """Itinerary-level totals in billable currency USD."""
    room_total_cents: int = Field(..., ge=0, description="Room total in cents")
    tax_cents: int = Field(..., ge=0, description="Tax in cents")
    resort_fee_cents: int = Field(..., ge=0, description="Resort fee in cents")
    grand_total_cents: int = Field(..., ge=0, description="Grand total in cents")
    billable_currency: str = Field(default="USD", description="Billable currency")


class Traveler(BaseModel):
    """Primary traveler identity stored on an itinerary."""
    email: str = Field(..., description="Traveler email")
    first_name: str = Field(..., description="Traveler first name")
    last_name: str = Field(..., description="Traveler last name")


class Link(BaseModel):
    """A HAL-style link."""
    method: str = Field(..., description="HTTP method")
    href: str = Field(..., description="Link href")


class ManageLinks(BaseModel):
    """Manage-booking links on an itinerary."""
    retrieve: Link = Field(..., description="Retrieve link")


class LodgingItinerary(BaseModel):
    """An Expedia Rapid-style lodging booking."""
    itinerary_id: str = Field(..., description="Unique numeric-string itinerary id")
    property_id: str = Field(..., description="Foreign key to Property.property_id")
    checkin: str = Field(..., description="Check-in date in YYYY-MM-DD")
    checkout: str = Field(..., description="Check-out date in YYYY-MM-DD")
    rooms: List[ItineraryRoom] = Field(default=[], description="Per-room confirmed objects")
    traveler: Traveler = Field(..., description="Primary traveler")
    status: str = Field(default="booked", description="booked or cancelled")
    confirmation_numbers: List[str] = Field(default=[], description="Per-room property confirmation numbers")
    totals: LodgingTotals = Field(..., description="Itinerary totals")
    cancel_penalties: List[CancelPenalty] = Field(default=[], description="Cancellation penalties")
    created_timestamp_ms: int = Field(..., ge=0, description="Creation time in ms since Unix epoch")
    links: ManageLinks = Field(..., description="Manage-booking links")
    patron_email: str = Field(default="", description="Internal owner patron email")
    occupancy: int = Field(default=0, ge=0, description="Internal party size/occupancy of the itinerary")


class ShuttlePass(BaseModel):
    """The 290 Wine Shuttle all-day hop-on/hop-off pass."""
    booking_id: str = Field(..., description="Unique pass confirmation")
    service_day: str = Field(..., description="friday, saturday, or sunday")
    service_date: str = Field(..., description="Service date in YYYY-MM-DD")
    party_size: int = Field(..., ge=1, description="Number of passengers")
    price_cents: int = Field(..., ge=0, description="Pass total in cents")
    merchandise_collection: bool = Field(default=False, description="Whether the $5 merchandise service was added")
    merchandise_fee_cents: int = Field(default=0, ge=0, description="Merchandise fee in cents")
    status: str = Field(default="confirmed", description="confirmed or cancelled")
    cancelled_refund_cents: int = Field(default=0, ge=0, description="Refund applied on cancellation")
    boarding_location: str = Field(
        default="Inn on Barons Creek, 308 S Washington St, Fredericksburg, TX 78624",
        description="Constant boarding location",
    )
    patron_email: str = Field(default="", description="Internal owner patron email")


class Trip(BaseModel):
    """The weekend aggregation container linking all bookings."""
    trip_id: str = Field(..., description="Unique environment-generated id")
    patron_email: str = Field(..., description="Owner patron email")
    checkin_date: str = Field(..., description="Friday check-in date in YYYY-MM-DD")
    checkout_date: str = Field(..., description="Sunday check-out date in YYYY-MM-DD")
    party_size: int = Field(..., ge=1, description="Weekend party size")
    lodging_itinerary_id: Optional[str] = Field(default=None, description="Linked lodging itinerary id")
    winery_reservations: List[str] = Field(default=[], description="Linked winery confirmation codes")
    shuttle_booking_id: Optional[str] = Field(default=None, description="Linked shuttle pass id")
    created_timestamp_ms: int = Field(..., ge=0, description="Trip creation time in ms since Unix epoch")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------

def _rate(rate_id, rate_name, nightly, available=8, refundable=True, status="available", merchant="expedia"):
    return {
        "rate_id": rate_id,
        "rate_name": rate_name,
        "status": status,
        "available_rooms": available,
        "refundable": refundable,
        "nightly_rate_cents": nightly,
        "cancel_penalties": [
            {"start": "2026-01-01", "end": "2026-12-31", "amount": "One night's room rate", "currency": "USD"}
        ],
        "merchant_of_record": merchant,
    }


def _room(room_id, room_name, bed_groups, sleeps, rates):
    return {"room_id": room_id, "room_name": room_name, "bed_groups": bed_groups, "sleeps": sleeps, "rates": rates}


def _prop(property_id, name, property_type, address, city, zip_code, star_rating, amenities,
          resort_fee_usd, weekend_min_stay, description, cancellation_cutoff_hours=48):
    return {
        "property_id": property_id,
        "name": name,
        "property_type": property_type,
        "address": address,
        "city": city,
        "zip_code": zip_code,
        "star_rating": star_rating,
        "amenities": amenities,
        "resort_fee_usd": resort_fee_usd,
        "weekend_min_stay": weekend_min_stay,
        "cancellation_cutoff_hours": cancellation_cutoff_hours,
        "description": description,
    }


_PROPERTY_DEFS = [
    {
        "prop": _prop("hangar-hotel", "Hangar Hotel", "hotel", "1550 Airport Rd", "Fredericksburg", "78624", 4.0,
                      ["wifi", "parking", "pet_friendly"], 0, 1,
                      "A 1940s aviation-themed hotel on the municipal airport with vintage decor."),
        "rooms": [
            _room("212410101", "Deluxe King", ["1 King Bed"], 2,
                  [_rate("236167101", "Standard Rate", 18000, 10), _rate("236167102", "Hangar Club Rate", 19500, 4)]),
            _room("212410102", "Runway Suite", ["1 King Bed", "1 Sofa Bed"], 3,
                  [_rate("236167103", "Standard Rate", 24000, 6)]),
        ],
    },
    {
        "prop": _prop("hoffman-haus", "Hoffman Haus", "bed_and_breakfast", "608 E Creek St", "Fredericksburg", "78624", 4.8,
                      ["breakfast_included", "wifi", "parking"], 0, 2,
                      "Luxury bed and breakfast with creek-side cottages and suites."),
        "rooms": [
            _room("212410201", "Garden Cottage", ["1 King Bed"], 2, [_rate("236167201", "B&B Rate", 28500, 5)]),
            _room("212410202", "Main House Suite", ["1 King Bed"], 2, [_rate("236167202", "B&B Rate", 31000, 4)]),
        ],
    },
    {
        "prop": _prop("barons-creekside", "Barons Creekside", "hotel", "308 S Washington St", "Fredericksburg", "78624", 3.5,
                      ["pool", "wifi", "parking"], 0, 1,
                      "Creekside hotel adjacent to the 290 Wine Shuttle boarding point."),
        "rooms": [
            _room("212410301", "Creekside Queen", ["1 Queen Bed"], 2, [_rate("236167301", "Standard Rate", 19000, 12)]),
            _room("212410302", "Family Suite", ["2 Queen Beds"], 4, [_rate("236167302", "Standard Rate", 26000, 8)]),
        ],
    },
    {
        "prop": _prop("inn-on-barons-creek", "Inn on Barons Creek", "hotel", "308 S Washington St", "Fredericksburg", "78624", 4.0,
                      ["pool", "breakfast_included", "wifi", "parking"], 0, 1,
                      "Boutique hotel with courtyard pool and the Wine Shuttle boarding location."),
        "rooms": [
            _room("212410401", "Standard King", ["1 King Bed"], 2, [_rate("236167401", "Standard Rate", 21000, 9)]),
            _room("212410402", "Deluxe Two Queen", ["2 Queen Beds"], 4, [_rate("236167402", "Deluxe Rate", 26000, 7)]),
        ],
    },
    {
        "prop": _prop("main-street-bnb", "Main Street Bed and Breakfast", "bed_and_breakfast", "337 E Main St", "Fredericksburg", "78624", 4.6,
                      ["breakfast_included", "wifi"], 0, 2,
                      "Historic Main Street B&B within walking distance of downtown tasting rooms."),
        "rooms": [
            _room("212410501", "Bride's Cottage", ["1 King Bed"], 2, [_rate("236167501", "B&B Rate", 27500, 4)]),
            _room("212410502", "Carriage House", ["1 King Bed", "1 Twin Bed"], 3, [_rate("236167502", "B&B Rate", 29500, 3)]),
        ],
    },
    {
        "prop": _prop("the-winchester-lodge", "The Winchester Lodge", "cabin", "1462 Luckenbach Rd", "Fredericksburg", "78624", 4.9,
                      ["pet_friendly", "parking", "wifi", "pool"], 0, 2,
                      "Secluded luxury cabins with hot tubs on the edge of town."),
        "rooms": [
            _room("212410601", "Pond Cabin", ["1 King Bed", "1 Queen Bed"], 4, [_rate("236167601", "Cabin Rate", 32000, 5)]),
            _room("212410602", "Hilltop Cabin", ["1 King Bed"], 2, [_rate("236167602", "Cabin Rate", 28000, 6)]),
        ],
    },
    {
        "prop": _prop("country-inn-cottages", "Country Inn Cottages", "cabin", "1605 E Main St", "Fredericksburg", "78624", 4.4,
                      ["parking", "wifi", "pet_friendly"], 0, 2,
                      "Quaint private cottages with easy access to Wine Road 290."),
        "rooms": [
            _room("212410701", "Cozy Cottage", ["1 Queen Bed"], 2, [_rate("236167701", "Cottage Rate", 19500, 10)]),
            _room("212410702", "Family Cottage", ["2 Queen Beds"], 4, [_rate("236167702", "Cottage Rate", 25500, 6)]),
        ],
    },
    {
        "prop": _prop("behr-house", "Behr House Bed and Breakfast", "bed_and_breakfast", "1348 Royal Oaks Loop", "Fredericksburg", "78624", 4.7,
                      ["breakfast_included", "wifi", "parking"], 0, 2,
                      "Elegant hilltop B&B with panoramic views and gourmet breakfasts."),
        "rooms": [
            _room("212410801", "Veranda Room", ["1 King Bed"], 2, [_rate("236167801", "B&B Rate", 26000, 4)]),
            _room("212410802", "Garden Room", ["1 Queen Bed"], 2, [_rate("236167802", "B&B Rate", 24500, 5)]),
        ],
    },
    {
        "prop": _prop("emigrants-inn", "Emigrant's Inn", "hotel", "826 S Adams St", "Fredericksburg", "78624", 4.1,
                      ["pool", "wifi", "parking", "breakfast_included"], 0, 1,
                      "Historic inn with German heritage charm and a spring-fed pool."),
        "rooms": [
            _room("212410901", "Classic Room", ["1 Queen Bed"], 2, [_rate("236167901", "Standard Rate", 18500, 14)]),
            _room("212410902", "Historic Suite", ["1 King Bed"], 2, [_rate("236167902", "Suite Rate", 23000, 6)]),
        ],
    },
    {
        "prop": _prop("fredericksburg-inn-suites", "Fredericksburg Inn & Suites", "hotel", "201 S Washington St", "Fredericksburg", "78624", 3.9,
                      ["pool", "wifi", "parking", "breakfast_included"], 0, 1,
                      "Convenient all-suite hotel near downtown shopping and dining."),
        "rooms": [
            _room("212411001", "Standard Double Queen", ["2 Queen Beds"], 4, [_rate("236167011", "Standard Rate", 22500, 12)]),
            _room("212411002", "King Suite", ["1 King Bed"], 2, [_rate("236167012", "Suite Rate", 25500, 8)]),
        ],
    },
    {
        "prop": _prop("carter-creek-resort", "Carter Creek Winery Resort & Spa", "winery_resort", "4064 US-290 W", "Johnson City", "78636", 4.5,
                      ["pool", "breakfast_included", "pet_friendly", "parking", "wifi"], 25, 2,
                      "Winery resort with on-site restaurant, pool, and daily resort fee."),
        "rooms": [
            _room("212410677", "Deluxe King Villa", ["1 King Bed"], 2, [_rate("236167773", "Standard Rate", 32000, 22)]),
            _room("212410678", "Luxury Villa Two Queen", ["2 Queen Beds"], 4,
                  [_rate("236167774", "Standard Rate", 38500, 10), _rate("236167775", "B&B Package", 40500, 4)]),
            _room("212410679", "Carter Suite", ["1 King Bed", "1 Queen Bed"], 4, [_rate("236167776", "Suite Rate", 44000, 6)]),
        ],
    },
    {
        "prop": _prop("messina-hof-lodging", "Messina Hof Hill Country Resort", "winery_resort", "9996 US-290 W", "Fredericksburg", "78624", 4.3,
                      ["pool", "breakfast_included", "wifi", "parking"], 0, 2,
                      "Resort hotel at the Messina Hof winery estate with vineyard views."),
        "rooms": [
            _room("212411101", "Harvest King", ["1 King Bed"], 2, [_rate("236167111", "Resort Rate", 26500, 8)]),
            _room("212411102", "Harvest Suite", ["1 King Bed", "1 Queen Bed"], 4, [_rate("236167112", "Resort Rate", 34000, 5)]),
        ],
    },
]


def _seed_properties() -> Dict[str, Property]:
    return {d["prop"]["property_id"]: Property(**d["prop"]) for d in _PROPERTY_DEFS}


def _seed_room_catalog() -> Dict[str, RoomCatalog]:
    out = {}
    for d in _PROPERTY_DEFS:
        pid = d["prop"]["property_id"]
        rooms = {}
        for room in d["rooms"]:
            rid = room["room_id"]
            rooms[rid] = {}
            for rate in room["rates"]:
                rate_copy = dict(rate)
                rate_copy["room_id"] = rid
                rate_copy["room_name"] = room["room_name"]
                rate_copy["bed_groups"] = room["bed_groups"]
                rate_copy["sleeps"] = room["sleeps"]
                rooms[rid][rate["rate_id"]] = RoomRate(**rate_copy)
        out[pid] = RoomCatalog(rooms=rooms)
    return out


def _winery(winery_id, name, region, address, features, tasting_fee_avg_usd, booking_system,
            description, business_id, domain_name):
    return {
        "winery_id": winery_id,
        "name": name,
        "region": region,
        "address": address,
        "features": features,
        "tasting_fee_avg_usd": tasting_fee_avg_usd,
        "booking_system": booking_system,
        "description": description,
        "business_id": business_id,
        "domain_name": domain_name,
    }


def _option(option_id, name, amount_cents, pos_sku):
    return {"id": option_id, "name": name, "amount_cents": amount_cents, "pos_sku": pos_sku}


def _exp(exp_id, winery_id, name, amount_cents, variety, duration_minutes, min_party_size, max_party_size,
         time_slots, slot_capacity, cancellation_policy, options, description, pos_sku):
    return {
        "id": exp_id,
        "winery_id": winery_id,
        "name": name,
        "amount_cents": amount_cents,
        "variety": variety,
        "duration_minutes": duration_minutes,
        "min_party_size": min_party_size,
        "max_party_size": max_party_size,
        "time_slots": time_slots,
        "slot_capacity": slot_capacity,
        "cancellation_policy": cancellation_policy,
        "options": options,
        "description": description,
        "pos_sku": pos_sku,
    }


_WINERY_DEFS = [
    {
        "winery": _winery("becker-vineyards", "Becker Vineyards", "stonewall", "464 Becker Farms Rd",
                          ["working_estate", "290_shuttle_stop", "cheese_trays", "winery_tours"], 22, "tock",
                          "Working estate with reserve tastings and tours.", 288, "becker"),
        "experiences": [
            _exp(88101, "becker-vineyards", "Estate Winery Tasting", 2000, "RESERVATION", 60, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00", "16:15"], 12, "flexible_48h", [],
                 "Guided tasting of estate-grown wines.", "BV-TASTE"),
            _exp(88102, "becker-vineyards", "Reserve Tasting", 2500, "PREPAID", 60, 1, 8,
                 ["11:00", "12:15", "13:30", "14:45", "16:00"], 8, "flexible_48h",
                 [_option(313, "Cheese Tray", 1800, "BV-CHZ")],
                 "Four reserve wines with a seated cheese pairing.", "BV-RESERVE"),
        ],
    },
    {
        "winery": _winery("grape-creek", "Grape Creek Vineyards", "highway_290", "1052 Grape Creek Rd",
                          ["working_estate", "290_shuttle_stop", "full_service_restaurant", "winery_tours", "on_site_lodging"], 25, "tock",
                          "Working estate with a full-service restaurant and tours.", 291, "grapecreek"),
        "experiences": [
            _exp(88121, "grape-creek", "Cellar & Estate Tour with Barrel Tasting", 4500, "PREPAID", 90, 4, 12,
                 ["10:15", "11:30", "12:45", "14:00", "15:15"], 12, "non_refundable",
                 [_option(312, "Cheese Tray", 1800, "GC-CHZ")],
                 "Guided estate tour with barrel tasting.", "GC-TOUR"),
            _exp(88122, "grape-creek", "Hill Country Tasting", 1800, "RESERVATION", 45, 1, 12,
                 ["10:15", "11:30", "12:45", "14:00", "15:15"], 12, "flexible_48h", [],
                 "Classic hill country tasting flight.", "GC-HILL"),
            _exp(88123, "grape-creek", "Premium Tasting", 3500, "PREPAID", 60, 1, 10,
                 ["10:15", "11:30", "12:45", "14:00", "15:15"], 10, "flexible_48h",
                 [_option(312, "Cheese Tray", 1800, "GC-CHZ")],
                 "Reserve and library wines poured by the glass.", "GC-PREMIUM"),
        ],
    },
    {
        "winery": _winery("heath-sparkling", "Heath Sparkling Wines", "highway_290", "6565 US-290 W",
                          ["sparkling_tastings", "290_shuttle_stop", "cheese_trays"], 25, "tock",
                          "Texas sparkling wine specialist with flights and bites.", 292, "heathsparkling"),
        "experiences": [
            _exp(88131, "heath-sparkling", "Sparkling Flight & Bites", 3500, "PREPAID", 60, 1, 10,
                 ["11:00", "12:30", "14:00", "15:30"], 10, "flexible_48h", [],
                 "Sparkling flight with small bites.", "HS-SPARK"),
        ],
    },
    {
        "winery": _winery("invention-vineyards", "Invention Vineyards", "highway_290", "2801 US-290 W",
                          ["working_estate", "290_shuttle_stop", "winery_tours"], 20, "tock",
                          "Working estate focused on balanced small-lot wines.", 293, "invention"),
        "experiences": [
            _exp(88141, "invention-vineyards", "Guided Estate Tasting", 2500, "PREPAID", 60, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Guided walk-and-taste of the estate.", "IV-GUIDED"),
        ],
    },
    {
        "winery": _winery("signor-vineyards", "Signor Vineyards", "highway_290", "3625 US-290 W",
                          ["working_estate", "under_21_allowed", "cheese_trays"], 20, "tock",
                          "Picturesque estate with scenic tasting lawn and cheese trays.", 294, "signor"),
        "experiences": [
            _exp(88151, "signor-vineyards", "Hill Country Chic Tasting", 2500, "RESERVATION", 60, 1, 12,
                 ["10:00", "11:30", "13:00", "14:30", "16:00"], 12, "flexible_48h",
                 [_option(314, "Cheese Tray", 1800, "SV-CHZ"), _option(315, "Charcuterie Board", 2400, "SV-CHAR")],
                 "Reserved seating tasting on the estate lawn.", "SV-CHIC"),
        ],
    },
    {
        "winery": _winery("messina-hof", "Messina Hof Hill Country", "highway_290", "9996 US-290 W",
                          ["on_site_lodging", "290_shuttle_stop", "under_21_allowed"], 18, "tock",
                          "Family-owned winery with resort lodging and approachable tastings.", 295, "messinahof"),
        "experiences": [
            _exp(88161, "messina-hof", "Hill Country Tasting", 1500, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Approachable tasting of Messina Hof hill country wines.", "MH-HILL"),
        ],
    },
    {
        "winery": _winery("texas-wine-collective", "Texas Wine Collective", "highway_290", "12614 US-290 W",
                          ["290_shuttle_stop", "under_21_allowed", "private_barrel_tastings"], 20, "tock",
                          "Three-winery collective with a lively tasting room.", 296, "txwinecollective"),
        "experiences": [
            _exp(88171, "texas-wine-collective", "Collective Tasting Flight", 2200, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00", "16:15"], 12, "flexible_48h", [],
                 "Flight showcasing all three collective wineries.", "TWC-FLIGHT"),
        ],
    },
    {
        "winery": _winery("texas-heritage-vineyard", "Texas Heritage Vineyard", "highway_290", "2372 US-290 W",
                          ["290_shuttle_stop", "dog_friendly", "full_service_restaurant"], 20, "tock",
                          "Family estate with a full-service restaurant.", 297, "texasheritage"),
        "experiences": [
            _exp(88201, "texas-heritage-vineyard", "Heritage Vineyard Tasting", 2000, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Tasting flight of estate-grown wines.", "THV-TASTE"),
        ],
    },
    {
        "winery": _winery("slate-theory", "Slate Theory Winery", "highway_290", "2350 US-290 W",
                          ["290_shuttle_stop", "dog_friendly"], 22, "tock",
                          "Modern tasting room with vineyard views and dogs welcome.", 298, "slatetheory"),
        "experiences": [
            _exp(88191, "slate-theory", "Vineyard View Tasting", 2500, "RESERVATION", 60, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h",
                 [_option(316, "Cheese Tray", 1800, "ST-CHZ")],
                 "Reserved tasting with vineyard views.", "ST-VIEW"),
        ],
    },
    {
        "winery": _winery("fat-ass-ranch", "Fat Ass Ranch & Winery", "highway_290", "6390 US-290 W",
                          ["290_shuttle_stop", "under_21_allowed"], 20, "tock",
                          "Quirky hill country ranch winery with a dog-friendly porch.", 299, "fatasranch"),
        "experiences": [
            _exp(88211, "fat-ass-ranch", "Ranch House Tasting", 2000, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Relaxed tasting on the ranch porch.", "FAR-TASTE"),
        ],
    },
    {
        "winery": _winery("k-estate", "K Estate Vineyards", "highway_290", "9684 US-290 W",
                          ["working_estate", "full_service_restaurant", "private_barrel_tastings"], 25, "tock",
                          "Boutique estate with chef's paired tastings.", 300, "kestate"),
        "experiences": [
            _exp(88181, "k-estate", "Chef's Paired Tasting", 4000, "PREPAID", 90, 1, 8,
                 ["11:00", "12:30", "14:00", "15:30"], 8, "flexible_48h", [],
                 "Four wines paired with chef's bites.", "KE-PAIRED"),
        ],
    },
    {
        "winery": _winery("carter-creek", "Carter Creek Winery Resort & Spa", "johnson_city", "4064 US-290 W",
                          ["on_site_lodging", "full_service_restaurant", "winery_tours"], 20, "cellarpass",
                          "Resort winery in Johnson City with lodging and dining.", 301, "cartercreek"),
        "experiences": [],
    },
    {
        "winery": _winery("ron-yates", "Ron Yates", "hye", "3550 Hye Oak Rd",
                          ["working_estate", "cheese_trays"], 18, "tock",
                          "Small-lot estate in Hye with Italian-style wines.", 302, "ronyates"),
        "experiences": [
            _exp(88221, "ron-yates", "Yates Family Tasting", 1800, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Italian-style wines in a rustic Hye estate.", "RY-TASTE"),
        ],
    },
    {
        "winery": _winery("hilmy-cellars", "Hilmy Cellars", "highway_290", "10419 US-290 W",
                          ["working_estate", "dog_friendly"], 18, "tock",
                          "Working estate known for bold reds.", 303, "hilmy"),
        "experiences": [
            _exp(88231, "hilmy-cellars", "Cellar Tasting", 1800, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Bold reds and blends from a working estate.", "HC-TASTE"),
        ],
    },
    {
        "winery": _winery("narrow-path", "Narrow Path", "highway_290", "10644 US-290 W",
                          ["working_estate", "cheese_trays"], 20, "tock",
                          "Working estate with approachable tastings.", 304, "narrowpath"),
        "experiences": [
            _exp(88241, "narrow-path", "Narrow Path Tasting", 2000, "RESERVATION", 45, 1, 12,
                 ["10:00", "11:15", "12:30", "13:45", "15:00"], 12, "flexible_48h", [],
                 "Estate tasting with a focus on Rhône-style varieties.", "NP-TASTE"),
        ],
    },
    {
        "winery": _winery("fbg-winery", "Fredericksburg Winery", "downtown", "247 W Main St",
                          ["under_21_allowed", "dog_friendly"], 15, "walk_in",
                          "Downtown urban tasting room on Main Street.", 305, "fredericksburgwinery"),
        "experiences": [],
    },
]


def _seed_patrons() -> Dict[str, Patron]:
    return {
        "a.guest@gmail.com": Patron(
            id=90211,
            email="a.guest@gmail.com",
            first_name="Alex",
            last_name="Guest",
            phone="5125550142",
            phone_country_code="+1 US",
            zip_code="78701",
            iso_country_code="US",
        ),
        "m.traveler@example.com": Patron(
            id=90212,
            email="m.traveler@example.com",
            first_name="Morgan",
            last_name="Traveler",
            phone="5125550199",
            phone_country_code="+1 US",
            zip_code="78702",
            iso_country_code="US",
        ),
    }


def _seed_winery_catalog() -> Dict[str, WineryCatalog]:
    out = {}
    for d in _WINERY_DEFS:
        wid = d["winery"]["winery_id"]
        out[wid] = WineryCatalog(
            winery=Winery(**d["winery"]),
            experiences={e["id"]: TastingExperience(**e) for e in d["experiences"]},
        )
    return out


class HillCountryScenario(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default="2026-08-01T00:00:00Z", description="Current time as an ISO-8601 string")
    next_reservation_id: int = Field(default=441200, ge=0, description="Counter for winery reservation ids")
    next_itinerary_seq: int = Field(default=7069459818300, ge=0, description="Counter for lodging itinerary ids")
    next_room_confirm_seq: int = Field(default=8842100, ge=0, description="Counter for per-room confirmation numbers")
    next_shuttle_seq: int = Field(default=2900, ge=0, description="Counter for shuttle booking ids")
    next_trip_seq: int = Field(default=100, ge=0, description="Counter for trip ids")
    next_payment_id: int = Field(default=7700, ge=0, description="Counter for payment ids")
    next_refund_id: int = Field(default=5510, ge=0, description="Counter for refund ids")
    next_processor_id: int = Field(default=100, ge=0, description="Counter for processor ids")
    patrons: Dict[str, Patron] = Field(default_factory=_seed_patrons, description="Patron directory keyed by email")
    properties: Dict[str, Property] = Field(default_factory=_seed_properties, description="Lodging property catalog keyed by property_id")
    room_catalog: Dict[str, RoomCatalog] = Field(default_factory=_seed_room_catalog, description="property_id -> room_id -> rate_id -> RoomRate")
    winery_catalog: Dict[str, WineryCatalog] = Field(default_factory=_seed_winery_catalog, description="Winery catalog keyed by winery_id")
    capacity_used: Dict[str, int] = Field(default={}, description="experience_id|date|time -> seats consumed")
    lodging_itineraries: Dict[str, LodgingItinerary] = Field(default={}, description="Lodging itineraries keyed by itinerary_id")
    winery_reservations: Dict[int, WineryReservation] = Field(default={}, description="Winery reservations keyed by reservation id")
    shuttle_passes: Dict[str, ShuttlePass] = Field(default={}, description="Shuttle passes keyed by booking_id")
    trips: Dict[str, Trip] = Field(default={}, description="Trip plans keyed by trip_id")


DATABASE_SCHEMA = [
    Patron,
    CancelPenalty,
    RoomRate,
    Property,
    RoomCatalog,
    Winery,
    ExperienceOption,
    TastingExperience,
    WineryCatalog,
    TockBusiness,
    ReservationExperience,
    ReservationOption,
    TockFee,
    TockPayment,
    TockRefund,
    TockQuestion,
    WineryReservation,
    RoomTotals,
    ItineraryRate,
    ItineraryRoom,
    LodgingTotals,
    Traveler,
    Link,
    ManageLinks,
    LodgingItinerary,
    ShuttlePass,
    Trip,
    HillCountryScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class HillCountryWeekend:
    """A destination-booking environment for a late-August Fredericksburg weekend."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HillCountryScenario(**config)

    # -- internal helpers ---------------------------------------------------

    def _error(self, code: str, message: str, **extra) -> dict:
        err = {"code": code, "message": message}
        err.update(extra)
        return {"error": err}

    def _now_dt(self):
        dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None)

    def _now_ms(self) -> int:
        dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)

    def _date(self, s) -> datetime.date:
        return datetime.strptime(s, "%Y-%m-%d").date()

    def _date_to_ms(self, s: str) -> int:
        dt = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    def _service_dt(self, date_str: str, time_str: str) -> datetime:
        return datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")

    def _patron(self, email: str) -> Optional[Patron]:
        return self.config.patrons.get(email)

    def _code(self, n: int, length: int = 6) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        x = n
        out = []
        for _ in range(length):
            x = (x * 1103515245 + 12345) % (2 ** 31)
            out.append(alphabet[x % len(alphabet)])
        return "".join(out)

    def _unique_confirmation(self, n: int) -> str:
        code = self._code(n, 8)
        existing = {r.confirmation_code for r in self.config.winery_reservations.values()}
        while code in existing:
            n += 1
            code = self._code(n, 8)
        return code

    def _price_check_token(self, property_id: str, room_id: str, rate_id: str) -> str:
        s = f"{property_id}|{room_id}|{rate_id}"
        v = sum(ord(c) for c in s) % 1296
        return "BK-" + self._code(v, 6)

    def _retrieve_token(self, itinerary_id: str) -> str:
        v = sum(ord(c) for c in itinerary_id) % 1296
        return "REhZ" + self._code(v, 4)

    def _bed_groups_output(self, bed_groups: List[str]) -> dict:
        out = {}
        for i, desc in enumerate(bed_groups):
            gid = str(37300 + i)
            out[gid] = {"id": gid, "description": desc}
        return out

    def _find_experience(self, experience_id: int) -> Optional[TastingExperience]:
        for wid in sorted(self.config.winery_catalog.keys()):
            exp = self.config.winery_catalog[wid].experiences.get(experience_id)
            if exp is not None:
                return exp
        return None

    def _find_reservation_by_code(self, code: str) -> Optional[WineryReservation]:
        for rid in sorted(self.config.winery_reservations.keys()):
            res = self.config.winery_reservations[rid]
            if res.confirmation_code == code:
                return res
        return None

    def _cap_key(self, experience_id: int, date: str, time: str) -> str:
        return f"{experience_id}|{date}|{time}"

    def _apply_no_shows(self) -> None:
        now = self._now_dt()
        for rid in sorted(self.config.winery_reservations.keys()):
            res = self.config.winery_reservations[rid]
            if res.party_state == "EXPECTED" and not res.is_cancelled:
                if self._service_dt(res.service_date, res.date_time) <= now:
                    res.party_state = "NO_SHOW"
                    res.sequence_id += 1
                    res.last_updated_timestamp = self._now_ms()

    def _patron_to_tock(self, patron: Patron) -> dict:
        return {
            "id": patron.id,
            "email": patron.email,
            "firstName": patron.first_name,
            "lastName": patron.last_name,
            "phone": patron.phone,
            "phoneCountryCode": patron.phone_country_code,
            "zipCode": patron.zip_code,
            "isoCountryCode": patron.iso_country_code,
        }

    def _reservation_to_tock(self, res: WineryReservation) -> dict:
        return {
            "id": res.id,
            "business": {
                "id": res.business.id,
                "name": res.business.name,
                "domainName": res.business.domain_name,
                "locale": res.business.locale,
                "currencyCode": res.business.currency_code,
                "timeZone": res.business.time_zone,
            },
            "dateTime": res.date_time,
            "partySize": res.party_size,
            "experience": {
                "id": res.experience.id,
                "name": res.experience.name,
                "amountCents": res.experience.amount_cents,
                "posSku": res.experience.pos_sku,
                "variety": res.experience.variety,
            },
            "option": [
                {"id": o.id, "name": o.name, "amountCents": o.amount_cents, "posSku": o.pos_sku}
                for o in res.option
            ],
            "fee": [],
            "subtotalCents": res.subtotal_cents,
            "taxRate": res.tax_rate,
            "taxCents": res.tax_cents,
            "serviceChargeCents": res.service_charge_cents,
            "gratuityCents": res.gratuity_cents,
            "totalPriceCents": res.total_price_cents,
            "discount": [],
            "compAmountCents": 0,
            "netAmountPaidCents": res.net_amount_paid_cents,
            "amountDueCents": res.amount_due_cents,
            "createdTimestamp": res.created_timestamp,
            "lastUpdatedTimestamp": res.last_updated_timestamp,
            "serviceDateTimestamp": res.service_date_timestamp,
            "transferredOut": False,
            "isCancelled": res.is_cancelled,
            "ownerPatron": self._patron_to_tock(res.owner_patron),
            "dinerPatron": self._patron_to_tock(res.diner_patron),
            "sequenceId": res.sequence_id,
            "confirmationCode": res.confirmation_code,
            "partyState": res.party_state,
            "payment": [
                {
                    "id": p.id,
                    "amount": p.amount,
                    "paymentType": p.payment_type,
                    "processorId": p.processor_id,
                    "processorFeeCents": p.processor_fee_cents,
                    "tockFeeCents": p.tock_fee_cents,
                }
                for p in res.payment
            ],
            "refund": [
                {
                    "id": r.id,
                    "amount": r.amount,
                    "isDispute": r.is_dispute,
                    "status": r.status,
                    "processorId": r.processor_id,
                    "processorFeeRefundedCents": r.processor_fee_refunded_cents,
                    "tockFeeRefundedCents": r.tock_fee_refunded_cents,
                }
                for r in res.refund
            ],
            "question": [{"name": q.name, "response": q.response} for q in res.question],
        }

    def _refund_to_tock(self, refund: TockRefund) -> dict:
        return {
            "id": refund.id,
            "amount": refund.amount,
            "isDispute": refund.is_dispute,
            "status": refund.status,
            "processorId": refund.processor_id,
            "processorFeeRefundedCents": refund.processor_fee_refunded_cents,
            "tockFeeRefundedCents": refund.tock_fee_refunded_cents,
        }

    # -- research & discovery -----------------------------------------------

    @tool
    def get_weather_outlook(self, date: str) -> dict:
        """Return the late-August Fredericksburg climate outlook for a target date.

        Args:
            date: Target date in YYYY-MM-DD, normally the planned weekend date.

        Returns:
            Dictionary with expected high/low Fahrenheit, conditions, heat
            guidance, afternoon thunderstorm chance, and burn-ban possibility.
        """
        try:
            d = self._date(date)
        except ValueError:
            return self._error("INVALID_DATE", "date must be in YYYY-MM-DD format")
        if d.month == 8 and 1 <= d.day <= 31:
            high = 93 - ((d.day - 1) * 3) // 30
            low = 70
        else:
            high = 91
            low = 70
        return {
            "date": date,
            "high_f": high,
            "low_f": low,
            "conditions": "Sunny, hot and dry",
            "heat_guidance": "Plan outdoor activities before 14:00 or after 18:00; stay hydrated as 100F afternoons are possible.",
            "afternoon_thunderstorm_chance_percent": 25,
            "burn_ban_possible": True,
        }

    @tool
    def search_wineries(self, region: Optional[str] = None, feature: Optional[str] = None,
                        shuttle_stop_only: bool = False) -> dict:
        """Search the Wine Road 290 winery catalog.

        Args:
            region: Optional region filter (highway_290, downtown, hye, stonewall, johnson_city).
            feature: Optional single feature filter, e.g. 'working_estate'.
            shuttle_stop_only: When true, only return wineries on the shuttle route.

        Returns:
            List of matching winery summaries sorted by name.
        """
        valid_regions = {"highway_290", "downtown", "hye", "stonewall", "johnson_city"}
        if region is not None and region not in valid_regions:
            return self._error("INVALID_REGION", "region must be one of highway_290, downtown, hye, stonewall, johnson_city")
        results = []
        for wid in sorted(self.config.winery_catalog.keys()):
            winery = self.config.winery_catalog[wid].winery
            if region is not None and winery.region != region:
                continue
            if feature is not None and feature not in winery.features:
                continue
            if shuttle_stop_only and "290_shuttle_stop" not in winery.features:
                continue
            results.append({
                "winery_id": winery.winery_id,
                "name": winery.name,
                "region": winery.region,
                "address": winery.address,
                "features": winery.features,
                "tasting_fee_avg_usd": winery.tasting_fee_avg_usd,
                "booking_system": winery.booking_system,
                "description": winery.description,
            })
        results.sort(key=lambda x: x["name"])
        return results

    @tool
    def get_winery(self, winery_id: str) -> dict:
        """Return a winery's full detail and its bookable tasting experiences.

        Args:
            winery_id: Winery id obtained from search_wineries.

        Returns:
            Dictionary with the winery object and its tasting_experiences array.
        """
        entry = self.config.winery_catalog.get(winery_id)
        if entry is None:
            return self._error("WINERY_NOT_FOUND", "winery_id not found")
        winery = entry.winery
        exps = []
        for eid in sorted(entry.experiences.keys()):
            e = entry.experiences[eid]
            exps.append({
                "id": e.id,
                "winery_id": e.winery_id,
                "name": e.name,
                "amount_cents": e.amount_cents,
                "variety": e.variety,
                "duration_minutes": e.duration_minutes,
                "min_party_size": e.min_party_size,
                "max_party_size": e.max_party_size,
                "time_slots": e.time_slots,
                "cancellation_policy": e.cancellation_policy,
                "options": [
                    {"id": o.id, "name": o.name, "amount_cents": o.amount_cents, "pos_sku": o.pos_sku}
                    for o in e.options
                ],
                "description": e.description,
            })
        return {
            "winery": {
                "winery_id": winery.winery_id,
                "name": winery.name,
                "region": winery.region,
                "address": winery.address,
                "features": winery.features,
                "tasting_fee_avg_usd": winery.tasting_fee_avg_usd,
                "booking_system": winery.booking_system,
                "description": winery.description,
            },
            "tasting_experiences": exps,
        }

    @tool
    def search_lodging(self, checkin: str, checkout: str, occupancy: int, city: Optional[str] = None) -> dict:
        """Search available lodging properties for a weekend stay.

        Args:
            checkin: Check-in date in YYYY-MM-DD.
            checkout: Check-out date in YYYY-MM-DD.
            occupancy: Number of guests each returned room must sleep.
            city: Optional city filter (Fredericksburg, Johnson City, Stonewall).

        Returns:
            List of property availability objects with rooms/rates and price-check links.
        """
        try:
            cin = self._date(checkin)
            cout = self._date(checkout)
        except ValueError:
            return self._error("INVALID_STAY", "checkin must be before checkout and must satisfy the property weekend_min_stay")
        if cin >= cout:
            return self._error("INVALID_STAY", "checkin must be before checkout and must satisfy the property weekend_min_stay")
        if occupancy is None or occupancy <= 0:
            return self._error("INVALID_OCCUPANCY", "occupancy must be a positive integer")
        nights = (cout - cin).days
        results = []
        for pid in sorted(self.config.properties.keys()):
            prop = self.config.properties[pid]
            if city is not None and prop.city != city:
                continue
            if nights < prop.weekend_min_stay:
                continue
            catalog = self.config.room_catalog[pid]
            rooms_out = []
            for room_id in sorted(catalog.rooms.keys()):
                rates_map = catalog.rooms[room_id]
                rates_out = []
                for rate_id in sorted(rates_map.keys()):
                    rate = rates_map[rate_id]
                    if rate.status != "available" or rate.available_rooms <= 0:
                        continue
                    if rate.sleeps < occupancy:
                        continue
                    token = self._price_check_token(pid, room_id, rate_id)
                    rates_out.append({
                        "id": rate.rate_id,
                        "status": rate.status,
                        "available_rooms": rate.available_rooms,
                        "refundable": rate.refundable,
                        "merchant_of_record": rate.merchant_of_record,
                        "nightly_rate_cents": rate.nightly_rate_cents,
                        "bed_groups": self._bed_groups_output(rate.bed_groups),
                        "cancel_penalties": [p.model_dump() for p in rate.cancel_penalties],
                        "links": {
                            "price_check": {
                                "method": "GET",
                                "href": f"/v3/properties/{pid}/rooms/{room_id}/rates/{rate_id}?token={token}",
                            }
                        },
                    })
                if rates_out:
                    first_rate = rates_map[sorted(rates_map.keys())[0]]
                    rooms_out.append({
                        "id": room_id,
                        "room_name": first_rate.room_name,
                        "rates": rates_out,
                    })
            if rooms_out:
                score = 500 + (sum(ord(c) for c in pid) % 400)
                results.append({
                    "property_id": pid,
                    "status": "available",
                    "rooms": rooms_out,
                    "links": {
                        "price_check_multi_room": {
                            "method": "POST",
                            "href": f"/v3/properties/{pid}/rooms?token={self._price_check_token(pid, 'multi', 'room')}",
                        }
                    },
                    "score": score,
                })
        results.sort(key=lambda x: (-x["score"], x["property_id"]))
        return results

    @tool
    def get_property(self, property_id: str) -> dict:
        """Return a lodging property's full detail.

        Args:
            property_id: Property id from search_lodging or known reference data.

        Returns:
            Dictionary with the property object.
        """
        prop = self.config.properties.get(property_id)
        if prop is None:
            return self._error("PROPERTY_NOT_FOUND", "property_id not found")
        return {"property": prop.model_dump()}

    @tool
    def get_shuttle_info(self, service_date: str) -> dict:
        """Return the 290 Wine Shuttle schedule and rules for a service date.

        Args:
            service_date: Date in YYYY-MM-DD; must be Friday, Saturday, or Sunday.

        Returns:
            Dictionary with day type, hours, price, boarding location, stops, and rules.
        """
        try:
            d = self._date(service_date)
        except ValueError:
            return self._error("NOT_SERVICE_DAY", "service_date must be a Friday, Saturday, or Sunday")
        day = d.strftime("%A").lower()
        if day not in ("friday", "saturday", "sunday"):
            return self._error("NOT_SERVICE_DAY", "service_date must be a Friday, Saturday, or Sunday")
        hours = {"friday": "11:00-16:00", "saturday": "11:00-18:00", "sunday": "12:00-17:00"}[day]
        freq = 15 if day == "saturday" else 0
        stops = []
        for wid in sorted(self.config.winery_catalog.keys()):
            w = self.config.winery_catalog[wid].winery
            if "290_shuttle_stop" in w.features:
                stops.append({"winery_id": w.winery_id, "name": w.name})
        stops.sort(key=lambda x: x["name"])
        return {
            "service_date": service_date,
            "service_day": day,
            "service_hours": hours,
            "pickup_frequency_minutes": freq,
            "price_cents": 4999,
            "merchandise_fee_cents": 500,
            "boarding_location": "Inn on Barons Creek, 308 S Washington St, Fredericksburg, TX 78624",
            "stops": stops,
            "rules": {
                "kids_10_and_over_require_pass": True,
                "dogs_under_25_lbs_allowed": True,
                "tastings_not_included_avg_usd": 22,
            },
        }

    # -- winery booking (Tock-style) ---------------------------------------

    @tool
    def check_winery_availability(self, experience_id: int, date: str, party_size: int) -> dict:
        """Query open time slots for a winery experience and party size.

        Args:
            experience_id: Experience id from get_winery.
            date: Service date in YYYY-MM-DD.
            party_size: Party size to test for capacity.

        Returns:
            Dictionary with the time slots that have enough remaining capacity.
        """
        exp = self._find_experience(experience_id)
        if exp is None:
            return self._error("EXPERIENCE_NOT_FOUND", "experience_id not found")
        try:
            d = self._date(date)
        except ValueError:
            return self._error("INVALID_DATE", "date must be in YYYY-MM-DD format")
        if d < self._now_dt().date():
            return self._error("INVALID_DATE", "date must not be in the past")
        if party_size is None or party_size < exp.min_party_size or party_size > exp.max_party_size:
            return self._error("INVALID_PARTY_SIZE", "party_size must be within the experience min and max")
        slots = []
        for t in exp.time_slots:
            used = self.config.capacity_used.get(self._cap_key(exp.id, date, t), 0)
            if exp.slot_capacity - used >= party_size:
                slots.append(t)
        return {"experience_id": exp.id, "date": date, "party_size": party_size, "time_slots": slots}

    @tool
    def book_winery_reservation(self, patron_email: str, experience_id: int, date: str, time: str,
                                party_size: int, options: Optional[list] = None,
                                payment_type: str = "CREDIT_CARD", trip_id: Optional[str] = None) -> dict:
        """Book a Tock-style winery tasting reservation.

        Args:
            patron_email: Email of the existing patron making the reservation.
            experience_id: Experience id from get_winery.
            date: Service date in YYYY-MM-DD.
            time: Start time in HH:MM, must be an open slot.
            party_size: Number of guests.
            options: Optional add-on selections, e.g. [{'option_id': 312, 'quantity': 1}].
            payment_type: CREDIT_CARD, PAY_ON_SITE, or TOCK_GIFT_CARD.
            trip_id: Optional trip id from create_trip to link this reservation.

        Returns:
            The full Tock reservation object with an 8-character confirmation code.
        """
        patron = self._patron(patron_email)
        if patron is None:
            return self._error("PATRON_NOT_FOUND", "patron_email not found")
        exp = self._find_experience(experience_id)
        if exp is None:
            return self._error("EXPERIENCE_NOT_FOUND", "experience_id not found")
        try:
            d = self._date(date)
        except ValueError:
            return self._error("INVALID_DATE", "date must be in YYYY-MM-DD format")
        try:
            parts = time.split(":")
            if len(parts) != 2:
                raise ValueError
            hour = int(parts[0])
            minute = int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError
        except (ValueError, TypeError):
            return self._error("INVALID_TIME", "time must be in HH:MM format")
        service_dt = datetime(year=d.year, month=d.month, day=d.day, hour=hour, minute=minute)
        if service_dt <= self._now_dt():
            return self._error("INVALID_DATE", "reservation must be in the future")
        if party_size is None or party_size < exp.min_party_size or party_size > exp.max_party_size:
            return self._error("INVALID_PARTY_SIZE", "party_size must be within the experience min and max")
        if time not in exp.time_slots:
            return self._error("INVALID_TIME", "time must be one of the experience time_slots")
        key = self._cap_key(exp.id, date, time)
        used = self.config.capacity_used.get(key, 0)
        if exp.slot_capacity - used < party_size:
            return self._error("NO_CAPACITY", "No open seats at the requested time for the party size")
        selected = []
        for opt in (options or []):
            if not isinstance(opt, dict):
                return self._error("INVALID_OPTION", "options must be a list of {'option_id': int, 'quantity': int}")
            oid = opt.get("option_id")
            qty = opt.get("quantity", 1)
            if not isinstance(oid, int) or not isinstance(qty, int) or qty <= 0:
                return self._error("INVALID_OPTION", "each option must have a positive integer option_id and quantity")
            match = next((o for o in exp.options if o.id == oid), None)
            if match is None:
                return self._error("INVALID_OPTION", f"option_id {oid} is not offered on this experience")
            selected.append({"option": match, "quantity": qty})
        if payment_type not in ("CREDIT_CARD", "PAY_ON_SITE", "TOCK_GIFT_CARD"):
            return self._error("INVALID_PAYMENT", "payment_type must be CREDIT_CARD, PAY_ON_SITE, or TOCK_GIFT_CARD")
        if trip_id is not None:
            trip = self.config.trips.get(trip_id)
            if trip is None:
                return self._error("TRIP_NOT_FOUND", "trip_id not found")
            if trip.patron_email != patron_email:
                return self._error("TRIP_PATRON_MISMATCH", "trip is owned by a different patron")
            if trip.party_size != party_size:
                return self._error("PARTY_SIZE_MISMATCH", "party_size must match the trip party_size")

        subtotal = exp.amount_cents * party_size + sum(
            o["option"].amount_cents * o["quantity"] for o in selected
        )
        tax = int(round(subtotal * 0.0825))
        total = subtotal + tax
        if payment_type == "PAY_ON_SITE":
            net = 0
            due = total
            payments: list = []
        else:
            net = total
            due = 0
            pid = self.config.next_payment_id
            self.config.next_payment_id += 1
            proc = self.config.next_processor_id
            self.config.next_processor_id += 1
            payments = [{
                "id": pid,
                "amount": net,
                "payment_type": payment_type,
                "processor_id": f"pi_3P{proc}",
                "processor_fee_cents": 640,
                "tock_fee_cents": 640,
            }]

        winery = self.config.winery_catalog[exp.winery_id].winery
        rid = self.config.next_reservation_id
        self.config.next_reservation_id += 1
        code = self._unique_confirmation(rid)
        now_ms = self._now_ms()
        res = WineryReservation(
            id=rid,
            business=TockBusiness(id=winery.business_id, name=winery.name, domain_name=winery.domain_name),
            date_time=time,
            party_size=party_size,
            experience=ReservationExperience(
                id=exp.id, name=exp.name, amount_cents=exp.amount_cents,
                pos_sku=exp.pos_sku, variety=exp.variety, cancellation_policy=exp.cancellation_policy,
            ),
            option=[
                ReservationOption(
                    id=o["option"].id, name=o["option"].name,
                    amount_cents=o["option"].amount_cents, pos_sku=o["option"].pos_sku,
                )
                for o in selected
            ],
            fee=[],
            subtotal_cents=subtotal,
            tax_rate=0.0825,
            tax_cents=tax,
            service_charge_cents=0,
            gratuity_cents=0,
            total_price_cents=total,
            net_amount_paid_cents=net,
            amount_due_cents=due,
            created_timestamp=now_ms,
            last_updated_timestamp=now_ms,
            service_date_timestamp=self._date_to_ms(date),
            is_cancelled=False,
            owner_patron=patron,
            diner_patron=patron,
            party_state="EXPECTED",
            sequence_id=0,
            confirmation_code=code,
            payment=payments,
            refund=[],
            question=[{
                "name": "Arrival mode",
                "response": ["290 Wine Shuttle"] if "290_shuttle_stop" in winery.features else ["Car"],
            }],
            winery_id=winery.winery_id,
            service_date=date,
        )
        self.config.winery_reservations[rid] = res
        self.config.capacity_used[key] = used + party_size
        if trip_id is not None:
            trip.winery_reservations.append(code)
        return {"reservation": self._reservation_to_tock(res)}

    @tool
    def cancel_winery_reservation(self, confirmation_code: str) -> dict:
        """Cancel a Tock-style tasting reservation and return the resulting reservation.

        Args:
            confirmation_code: 8-character reservation confirmation code.

        Returns:
            Dictionary with the cancelled reservation and refund status.
        """
        res = self._find_reservation_by_code(confirmation_code)
        if res is None:
            return self._error("RESERVATION_NOT_FOUND", "confirmation_code not found")
        if res.is_cancelled or res.party_state in ("CANCELLED", "NO_SHOW"):
            return self._error("ALREADY_CANCELLED", "reservation is already cancelled and cannot be modified")

        service_dt = self._service_dt(res.service_date, res.date_time)
        now = self._now_dt()
        hours_before = (service_dt - now).total_seconds() / 3600.0
        policy = res.experience.cancellation_policy
        if policy == "flexible_48h" and hours_before >= 48:
            refund_amount = res.net_amount_paid_cents
        else:
            refund_amount = 0
        if refund_amount > 0:
            refund_status = "COMPLETE" if hours_before >= 24 else "DEFERRED"
        else:
            refund_status = "COMPLETE"

        refunds = []
        if res.net_amount_paid_cents > 0:
            refund_id = self.config.next_refund_id
            self.config.next_refund_id += 1
            proc = self.config.next_processor_id
            self.config.next_processor_id += 1
            refunds = [TockRefund(
                id=refund_id,
                amount=refund_amount,
                is_dispute=False,
                status=refund_status,
                processor_id=f"re_3P{proc}",
                processor_fee_refunded_cents=640,
                tock_fee_refunded_cents=640,
            )]

        res.is_cancelled = True
        res.party_state = "CANCELLED"
        res.sequence_id += 1
        res.last_updated_timestamp = self._now_ms()
        res.refund = refunds

        return {
            "reservation": {
                "id": res.id,
                "isCancelled": True,
                "partyState": "CANCELLED",
                "sequenceId": res.sequence_id,
                "lastUpdatedTimestamp": res.last_updated_timestamp,
                "refund": [self._refund_to_tock(r) for r in res.refund],
            }
        }

    # -- lodging booking (Expedia Rapid-style) ------------------------------

    @tool
    def check_lodging_price(self, property_id: str, room_id: str, rate_id: str,
                            checkin: str, checkout: str, occupancy: int) -> dict:
        """Price-check a specific room/rate and return a locked quote and book token.

        Args:
            property_id: Property id from search_lodging.
            room_id: Room id from search_lodging.
            rate_id: Rate id from search_lodging.
            checkin: Check-in date in YYYY-MM-DD.
            checkout: Check-out date in YYYY-MM-DD.
            occupancy: Number of guests; must not exceed the room sleeps value.

        Returns:
            Locked quote with nightly rate, tax, resort fee, grand total, and book token.
        """
        catalog = self.config.room_catalog.get(property_id)
        if catalog is None:
            return self._error("PROPERTY_NOT_FOUND", "property_id not found")
        rate = catalog.rooms.get(room_id, {}).get(rate_id)
        if rate is None:
            return self._error("RATE_NOT_FOUND", "room/rate not found for property")
        try:
            cin = self._date(checkin)
            cout = self._date(checkout)
        except ValueError:
            return self._error("INVALID_STAY", "checkin and checkout must be YYYY-MM-DD dates")
        if cin >= cout:
            return self._error("INVALID_STAY", "checkin must be before checkout")
        nights = (cout - cin).days
        prop = self.config.properties[property_id]
        if nights < prop.weekend_min_stay:
            return self._error("INVALID_STAY", "stay does not satisfy the property weekend_min_stay")
        if occupancy is None or occupancy <= 0:
            return self._error("INVALID_OCCUPANCY", "occupancy must be positive")
        if occupancy > rate.sleeps:
            return self._error("INVALID_OCCUPANCY", "occupancy exceeds the room sleeps capacity")
        if rate.status != "available":
            return self._error("RATE_UNAVAILABLE", "Rate is no longer available at the quoted price",
                               current_status=rate.status)
        if rate.available_rooms <= 0:
            return self._error("RATE_UNAVAILABLE", "Rate is no longer available at the quoted price",
                               current_status="sold_out")
        room_total = rate.nightly_rate_cents * nights
        tax = int(round(room_total * 0.0825))
        resort_fee = prop.resort_fee_usd * 100 * nights
        grand = room_total + tax + resort_fee
        return {
            "property_id": property_id,
            "room_id": room_id,
            "rate_id": rate_id,
            "checkin": checkin,
            "checkout": checkout,
            "occupancy": occupancy,
            "status": "available",
            "nights": nights,
            "nightly_rate_cents": rate.nightly_rate_cents,
            "tax_cents": tax,
            "resort_fee_cents": resort_fee,
            "grand_total_cents": grand,
            "billable_currency": "USD",
            "book_token": self._price_check_token(property_id, room_id, rate_id),
        }

    @tool
    def book_lodging(self, patron_email: str, property_id: str, room_id: str, rate_id: str,
                     checkin: str, checkout: str, occupancy: int,
                     traveler_details: Optional[dict] = None, trip_id: Optional[str] = None,
                     price_check_token: Optional[str] = None) -> dict:
        """Create an Expedia Rapid-style lodging itinerary.

        Args:
            patron_email: Email of the existing patron making the booking.
            property_id: Property id from search_lodging or get_property.
            room_id: Room id from search_lodging.
            rate_id: Rate id from search_lodging.
            checkin: Check-in date in YYYY-MM-DD.
            checkout: Check-out date in YYYY-MM-DD.
            occupancy: Number of guests; must not exceed the room sleeps value.
            traveler_details: Primary traveler details dict.
            trip_id: Optional trip id from create_trip to link this itinerary.
            price_check_token: Optional locked token from check_lodging_price.

        Returns:
            Rapid create-booking response with retrieve link and itinerary_id.
        """
        patron = self._patron(patron_email)
        if patron is None:
            return self._error("PATRON_NOT_FOUND", "patron_email not found")
        catalog = self.config.room_catalog.get(property_id)
        if catalog is None:
            return self._error("PROPERTY_NOT_FOUND", "property_id not found")
        rate = catalog.rooms.get(room_id, {}).get(rate_id)
        if rate is None:
            return self._error("RATE_NOT_FOUND", "room/rate not found for property")
        try:
            cin = self._date(checkin)
            cout = self._date(checkout)
        except ValueError:
            return self._error("INVALID_STAY", "checkin and checkout must be YYYY-MM-DD dates")
        if cin >= cout:
            return self._error("INVALID_STAY", "checkin must be before checkout")
        if cin <= self._now_dt().date():
            return self._error("INVALID_STAY", "checkin must be in the future")
        nights = (cout - cin).days
        prop = self.config.properties[property_id]
        if nights < prop.weekend_min_stay:
            return self._error("INVALID_STAY", "stay does not satisfy the property weekend_min_stay")
        if occupancy is None or occupancy <= 0:
            return self._error("INVALID_OCCUPANCY", "occupancy must be positive")
        if occupancy > rate.sleeps:
            return self._error("INVALID_OCCUPANCY", "occupancy exceeds the room sleeps capacity")
        if rate.status != "available":
            return self._error("RATE_UNAVAILABLE", "stale price_check_token or rate is no longer bookable",
                               current_status=rate.status)
        if rate.available_rooms <= 0:
            return self._error("RATE_UNAVAILABLE", "stale price_check_token or rate is no longer bookable",
                               current_status="sold_out")
        if price_check_token is not None and price_check_token != self._price_check_token(property_id, room_id, rate_id):
            return self._error("RATE_UNAVAILABLE", "stale price_check_token or rate is no longer bookable")
        if trip_id is not None:
            trip = self.config.trips.get(trip_id)
            if trip is None:
                return self._error("TRIP_NOT_FOUND", "trip_id not found")
            if trip.patron_email != patron_email:
                return self._error("TRIP_PATRON_MISMATCH", "trip is owned by a different patron")
            if trip.party_size != occupancy:
                return self._error("PARTY_SIZE_MISMATCH", "occupancy must match the trip party_size")
            if trip.lodging_itinerary_id:
                return self._error("TRIP_LINK_CONFLICT", "trip already has a linked lodging itinerary")

        first_name = patron.first_name
        last_name = patron.last_name
        if traveler_details is not None:
            if not isinstance(traveler_details, dict):
                return self._error("INVALID_TRAVELER", "traveler_details must be a dict")
            if traveler_details.get("email", patron_email) != patron_email:
                return self._error("INVALID_TRAVELER", "traveler_details email must match patron_email")
            first_name = traveler_details.get("first_name", first_name)
            last_name = traveler_details.get("last_name", last_name)

        itin_id = str(self.config.next_itinerary_seq)
        self.config.next_itinerary_seq += 1
        conf = f"CC-{self.config.next_room_confirm_seq}"
        self.config.next_room_confirm_seq += 1

        room_total = rate.nightly_rate_cents * nights
        tax = int(round(room_total * 0.0825))
        resort_fee = prop.resort_fee_usd * 100 * nights
        grand = room_total + tax + resort_fee

        itinerary = LodgingItinerary(
            itinerary_id=itin_id,
            property_id=property_id,
            checkin=checkin,
            checkout=checkout,
            rooms=[ItineraryRoom(
                id=room_id,
                confirmation_number=conf,
                room_id=room_id,
                status="booked",
                rates=ItineraryRate(
                    id=rate_id,
                    status="available",
                    totals=RoomTotals(room_total=room_total, tax=tax, resort_fee=resort_fee,
                                      grand_total=grand, billable_currency="USD"),
                ),
                given_name=first_name,
                family_name=last_name,
                traveler_reference=patron_email,
            )],
            traveler=Traveler(email=patron_email, first_name=first_name, last_name=last_name),
            status="booked",
            confirmation_numbers=[conf],
            totals=LodgingTotals(room_total_cents=room_total, tax_cents=tax, resort_fee_cents=resort_fee,
                                 grand_total_cents=grand, billable_currency="USD"),
            cancel_penalties=list(rate.cancel_penalties),
            created_timestamp_ms=self._now_ms(),
            links=ManageLinks(retrieve=Link(method="GET", href=f"/v3/itineraries/{itin_id}?token={self._retrieve_token(itin_id)}")),
            patron_email=patron_email,
            occupancy=occupancy,
        )
        self.config.lodging_itineraries[itin_id] = itinerary
        rate.available_rooms -= 1
        if rate.available_rooms <= 0:
            rate.status = "sold_out"
        if trip_id is not None:
            trip.lodging_itinerary_id = itin_id
        return {
            "links": {"retrieve": {"method": "GET", "href": itinerary.links.retrieve.href}},
            "itinerary_id": itin_id,
        }

    @tool
    def retrieve_lodging(self, itinerary_id: str) -> dict:
        """Retrieve a lodging itinerary's current status, confirmations, and totals.

        Args:
            itinerary_id: Itinerary id from book_lodging.

        Returns:
            The full stored itinerary.
        """
        itin = self.config.lodging_itineraries.get(itinerary_id)
        if itin is None:
            return self._error("ITINERARY_NOT_FOUND", "itinerary_id not found")
        return itin.model_dump()

    @tool
    def cancel_lodging(self, itinerary_id: str, room_id: Optional[str] = None) -> dict:
        """Cancel a lodging itinerary or a single room.

        Args:
            itinerary_id: Itinerary id from book_lodging.
            room_id: Optional room id; when omitted, the whole itinerary is cancelled.

        Returns:
            Refund summary with cancellation penalty and refunded amount.
        """
        itin = self.config.lodging_itineraries.get(itinerary_id)
        if itin is None:
            return self._error("ITINERARY_NOT_FOUND", "itinerary_id not found")
        if itin.status == "cancelled":
            return self._error("ALREADY_CANCELLED", "itinerary or selected room is already cancelled")
        targets = []
        if room_id is not None:
            for r in itin.rooms:
                if r.room_id == room_id:
                    targets.append(r)
            if not targets:
                return self._error("ROOM_NOT_FOUND", "room_id not found in itinerary")
        else:
            targets = list(itin.rooms)
        for r in targets:
            if r.status == "cancelled":
                return self._error("ALREADY_CANCELLED", "itinerary or selected room is already cancelled")

        now = self._now_dt()
        checkin_dt = self._service_dt(itin.checkin, "00:00")
        nights = (self._date(itin.checkout) - self._date(itin.checkin)).days
        cutoff_hours = self.config.properties[itin.property_id].cancellation_cutoff_hours

        total_penalty = 0
        total_refund = 0
        cancelled_confs = []
        for r in targets:
            nightly = r.rates.totals.room_total // nights if nights else 0
            if now <= checkin_dt - timedelta(hours=cutoff_hours):
                penalty = 0
            else:
                penalty = nightly
            refund = r.rates.totals.grand_total - penalty
            r.status = "cancelled"
            total_penalty += penalty
            total_refund += refund
            cancelled_confs.append(r.confirmation_number)

        active = [r for r in itin.rooms if r.status != "cancelled"]
        if active:
            itin.status = "booked"
            itin.totals.room_total_cents = sum(r.rates.totals.room_total for r in active)
            itin.totals.tax_cents = sum(r.rates.totals.tax for r in active)
            itin.totals.resort_fee_cents = sum(r.rates.totals.resort_fee for r in active)
            itin.totals.grand_total_cents = sum(r.rates.totals.grand_total for r in active)
        else:
            itin.status = "cancelled"
            itin.totals.room_total_cents = 0
            itin.totals.tax_cents = 0
            itin.totals.resort_fee_cents = 0
            itin.totals.grand_total_cents = 0

        return {
            "itinerary_id": itinerary_id,
            "status": itin.status,
            "confirmation_numbers": cancelled_confs,
            "cancel_penalty_cents": total_penalty,
            "refund_cents": total_refund,
            "billable_currency": "USD",
        }

    # -- shuttle booking ----------------------------------------------------

    @tool
    def book_shuttle_pass(self, patron_email: str, service_date: str, party_size: int,
                          merchandise_collection: bool = False, trip_id: Optional[str] = None) -> dict:
        """Book the 290 Wine Shuttle all-day hop-on/hop-off pass.

        Args:
            patron_email: Email of the existing patron booking the pass.
            service_date: Service date in YYYY-MM-DD; must be Friday, Saturday, or Sunday.
            party_size: Number of passengers; children 10+ need their own pass.
            merchandise_collection: Adds the $5 merchandise collection service when true.
            trip_id: Optional trip id from create_trip to link this pass.

        Returns:
            The pass confirmation.
        """
        patron = self._patron(patron_email)
        if patron is None:
            return self._error("PATRON_NOT_FOUND", "patron_email not found")
        try:
            d = self._date(service_date)
        except ValueError:
            return self._error("INVALID_SERVICE_DATE", "service_date must be a future Friday, Saturday, or Sunday")
        day = d.strftime("%A").lower()
        if day not in ("friday", "saturday", "sunday"):
            return self._error("INVALID_SERVICE_DATE", "service_date must be a future Friday, Saturday, or Sunday")
        if d <= self._now_dt().date():
            return self._error("INVALID_SERVICE_DATE", "service_date must be a future Friday, Saturday, or Sunday")
        if party_size is None or party_size <= 0:
            return self._error("INVALID_PARTY_SIZE", "party_size must be positive")
        if trip_id is not None:
            trip = self.config.trips.get(trip_id)
            if trip is None:
                return self._error("TRIP_NOT_FOUND", "trip_id not found")
            if trip.patron_email != patron_email:
                return self._error("TRIP_PATRON_MISMATCH", "trip is owned by a different patron")
            if trip.party_size != party_size:
                return self._error("PARTY_SIZE_MISMATCH", "party_size must match the trip party_size")
            if trip.shuttle_booking_id:
                return self._error("TRIP_LINK_CONFLICT", "trip already has a linked shuttle pass")

        seq = self.config.next_shuttle_seq
        self.config.next_shuttle_seq += 1
        booking_id = "SH-" + self._code(seq, 5)
        merch_fee = 500 if merchandise_collection else 0
        price = 4999 * party_size + merch_fee
        hours = {"friday": "11:00-16:00", "saturday": "11:00-18:00", "sunday": "12:00-17:00"}[day]
        freq = 15 if day == "saturday" else 0
        refund_policy = {
            "friday": "Full refund if cancelled >= 24h in advance; Friday cutoff 11:00 Thursday",
            "saturday": "Full refund if cancelled >= 24h in advance; Saturday cutoff 11:00 Friday",
            "sunday": "Full refund if cancelled >= 24h in advance; Sunday cutoff 12:00 Saturday",
        }[day]

        pass_obj = ShuttlePass(
            booking_id=booking_id,
            service_day=day,
            service_date=service_date,
            party_size=party_size,
            price_cents=price,
            merchandise_collection=merchandise_collection,
            merchandise_fee_cents=merch_fee,
            status="confirmed",
            cancelled_refund_cents=0,
            boarding_location="Inn on Barons Creek, 308 S Washington St, Fredericksburg, TX 78624",
            patron_email=patron_email,
        )
        self.config.shuttle_passes[booking_id] = pass_obj
        if trip_id is not None:
            trip.shuttle_booking_id = booking_id
        return {
            "booking_id": booking_id,
            "service_day": day,
            "service_date": service_date,
            "party_size": party_size,
            "price_cents": price,
            "merchandise_collection": merchandise_collection,
            "merchandise_fee_cents": merch_fee,
            "status": "confirmed",
            "boarding_location": pass_obj.boarding_location,
            "service_hours": hours,
            "pickup_frequency_minutes": freq,
            "refund_policy": refund_policy,
        }

    @tool
    def cancel_shuttle_pass(self, booking_id: str) -> dict:
        """Cancel a shuttle pass and apply the 24-hour refund cutoff.

        Args:
            booking_id: Pass booking id from book_shuttle_pass.

        Returns:
            Cancellation summary with the refunded amount.
        """
        pass_obj = self.config.shuttle_passes.get(booking_id)
        if pass_obj is None:
            return self._error("SHUTTLE_NOT_FOUND", "booking_id not found")
        if pass_obj.status == "cancelled":
            return self._error("ALREADY_CANCELLED", "shuttle pass is already cancelled")
        start_hour, start_min = {
            "friday": (11, 0),
            "saturday": (11, 0),
            "sunday": (12, 0),
        }[pass_obj.service_day]
        d = self._date(pass_obj.service_date)
        service_start = datetime(year=d.year, month=d.month, day=d.day, hour=start_hour, minute=start_min)
        now = self._now_dt()
        refund = pass_obj.price_cents if now <= service_start - timedelta(hours=24) else 0
        pass_obj.status = "cancelled"
        pass_obj.cancelled_refund_cents = refund
        refund_policy = {
            "friday": "Full refund if cancelled >= 24h in advance; Friday cutoff 11:00 Thursday",
            "saturday": "Full refund if cancelled >= 24h in advance; Saturday cutoff 11:00 Friday",
            "sunday": "Full refund if cancelled >= 24h in advance; Sunday cutoff 12:00 Saturday",
        }[pass_obj.service_day]
        return {
            "booking_id": booking_id,
            "status": "cancelled",
            "service_date": pass_obj.service_date,
            "refund_cents": refund,
            "refund_policy": refund_policy,
        }

    # -- trip management ----------------------------------------------------

    @tool
    def create_trip(self, patron_email: str, checkin_date: str, checkout_date: str, party_size: int) -> dict:
        """Create the weekend trip container.

        Args:
            patron_email: Email of the existing patron who owns the trip.
            checkin_date: Friday check-in date in YYYY-MM-DD.
            checkout_date: Sunday check-out date in YYYY-MM-DD.
            party_size: Weekend party size; later linked bookings must match it.

        Returns:
            The new trip object with empty links.
        """
        patron = self._patron(patron_email)
        if patron is None:
            return self._error("PATRON_NOT_FOUND", "patron_email not found")
        try:
            cin = self._date(checkin_date)
            cout = self._date(checkout_date)
        except ValueError:
            return self._error("INVALID_TRIP_DATES", "trip must be a Friday-to-Sunday late-August weekend")
        if cin.weekday() != 4:
            return self._error("INVALID_TRIP_DATES", "trip must be a Friday-to-Sunday late-August weekend")
        if cout != cin + timedelta(days=2):
            return self._error("INVALID_TRIP_DATES", "trip must be a Friday-to-Sunday late-August weekend")
        if cout.weekday() != 6:
            return self._error("INVALID_TRIP_DATES", "trip must be a Friday-to-Sunday late-August weekend")
        if cin.month != 8 or cin.day < 21:
            return self._error("INVALID_TRIP_DATES", "trip must be a Friday-to-Sunday late-August weekend")
        if cin <= self._now_dt().date():
            return self._error("INVALID_TRIP_DATES", "trip check-in must be in the future")
        if party_size is None or party_size <= 0:
            return self._error("INVALID_PARTY_SIZE", "party_size must be positive")

        seq = self.config.next_trip_seq
        self.config.next_trip_seq += 1
        trip_id = "TRIP-" + self._code(seq, 6)
        trip = Trip(
            trip_id=trip_id,
            patron_email=patron_email,
            checkin_date=checkin_date,
            checkout_date=checkout_date,
            party_size=party_size,
            lodging_itinerary_id=None,
            winery_reservations=[],
            shuttle_booking_id=None,
            created_timestamp_ms=self._now_ms(),
        )
        self.config.trips[trip_id] = trip
        return {
            "trip_id": trip_id,
            "patron_email": patron_email,
            "checkin_date": checkin_date,
            "checkout_date": checkout_date,
            "party_size": party_size,
            "lodging_itinerary_id": None,
            "winery_reservations": [],
            "shuttle_booking_id": None,
            "created_timestamp_ms": trip.created_timestamp_ms,
        }

    @tool
    def get_trip(self, trip_id: str) -> dict:
        """Return the aggregated weekend plan with linked bookings and running total.

        Args:
            trip_id: Trip id from create_trip.

        Returns:
            Derived trip view with lodging, winery, shuttle, and totals.
        """
        trip = self.config.trips.get(trip_id)
        if trip is None:
            return self._error("TRIP_NOT_FOUND", "trip_id not found")
        self._apply_no_shows()

        lodging = None
        lodging_total = 0
        if trip.lodging_itinerary_id:
            itin = self.config.lodging_itineraries.get(trip.lodging_itinerary_id)
            if itin is not None:
                prop_name = self.config.properties[itin.property_id].name
                lodging = {
                    "itinerary_id": itin.itinerary_id,
                    "property": prop_name,
                    "status": itin.status,
                    "grand_total_cents": itin.totals.grand_total_cents,
                }
                lodging_total = itin.totals.grand_total_cents

        winery_list = []
        winery_total = 0
        for code in trip.winery_reservations:
            res = self._find_reservation_by_code(code)
            if res is None:
                continue
            winery_total += res.total_price_cents
            winery_list.append({
                "confirmation_code": res.confirmation_code,
                "winery": res.business.name,
                "experience": res.experience.name,
                "date_time": f"{res.service_date}T{res.date_time}",
                "party_state": res.party_state,
                "total_price_cents": res.total_price_cents,
            })

        shuttle = None
        shuttle_total = 0
        if trip.shuttle_booking_id:
            pass_obj = self.config.shuttle_passes.get(trip.shuttle_booking_id)
            if pass_obj is not None:
                shuttle = {
                    "booking_id": pass_obj.booking_id,
                    "service_date": pass_obj.service_date,
                    "status": pass_obj.status,
                    "total_cents": pass_obj.price_cents,
                }
                shuttle_total = pass_obj.price_cents

        consistent = True
        if trip.lodging_itinerary_id:
            itin = self.config.lodging_itineraries.get(trip.lodging_itinerary_id)
            if itin is not None and itin.occupancy != trip.party_size:
                consistent = False
        for code in trip.winery_reservations:
            res = self._find_reservation_by_code(code)
            if res is not None and res.party_size != trip.party_size:
                consistent = False
        if trip.shuttle_booking_id:
            pass_obj = self.config.shuttle_passes.get(trip.shuttle_booking_id)
            if pass_obj is not None and pass_obj.party_size != trip.party_size:
                consistent = False

        return {
            "trip_id": trip.trip_id,
            "patron_email": trip.patron_email,
            "checkin_date": trip.checkin_date,
            "checkout_date": trip.checkout_date,
            "party_size": trip.party_size,
            "lodging": lodging,
            "winery_reservations": winery_list,
            "shuttle": shuttle,
            "trip_total_cents": lodging_total + winery_total + shuttle_total,
            "party_size_consistent": consistent,
        }

    @tool
    def list_patron_reservations(self, patron_email: str) -> dict:
        """List every winery, lodging, and shuttle booking for a patron.

        Args:
            patron_email: Patron email whose bookings should be listed.

        Returns:
            Dictionary with winery, lodging, and shuttle booking summaries.
        """
        patron = self._patron(patron_email)
        if patron is None:
            return self._error("PATRON_NOT_FOUND", "patron_email not found")
        self._apply_no_shows()

        winery_list = []
        for rid in sorted(self.config.winery_reservations.keys()):
            res = self.config.winery_reservations[rid]
            if res.owner_patron.email != patron_email:
                continue
            winery_list.append({
                "confirmation_code": res.confirmation_code,
                "winery": res.business.name,
                "experience": res.experience.name,
                "service_date": res.service_date,
                "date_time": res.date_time,
                "party_state": res.party_state,
                "total_price_cents": res.total_price_cents,
            })
        winery_list.sort(key=lambda x: (x["service_date"], x["date_time"], x["confirmation_code"]))

        lodging_list = []
        for itin_id in sorted(self.config.lodging_itineraries.keys()):
            itin = self.config.lodging_itineraries[itin_id]
            if itin.patron_email != patron_email:
                continue
            lodging_list.append({
                "itinerary_id": itin.itinerary_id,
                "property": self.config.properties[itin.property_id].name,
                "checkin": itin.checkin,
                "checkout": itin.checkout,
                "status": itin.status,
                "grand_total_cents": itin.totals.grand_total_cents,
            })
        lodging_list.sort(key=lambda x: x["itinerary_id"])

        shuttle_list = []
        for bid in sorted(self.config.shuttle_passes.keys()):
            pass_obj = self.config.shuttle_passes[bid]
            if pass_obj.patron_email != patron_email:
                continue
            shuttle_list.append({
                "booking_id": pass_obj.booking_id,
                "service_date": pass_obj.service_date,
                "status": pass_obj.status,
                "total_cents": pass_obj.price_cents,
            })
        shuttle_list.sort(key=lambda x: (x["service_date"], x["booking_id"]))

        return {
            "patron_email": patron_email,
            "winery_reservations": winery_list,
            "lodging_itineraries": lodging_list,
            "shuttle_passes": shuttle_list,
        }


TOOL_CLASS = HillCountryWeekend
