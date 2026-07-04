
"""
ActivityBooking - Tours and Activities Marketplace Simulation
Simulates a Viator/GetYourGuide style marketplace for searching activities,
checking real-time availability, creating bookings with age-band pricing,
and managing cancellations with policy-based penalties.
"""

import uuid
import re
import copy
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any, Tuple
from collections import Counter

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool


# =========================================================================
# Database Schema
# =========================================================================

class Destination(BaseModel):
    """A destination/location where activities take place."""
    destination_code: str = Field(..., description="3-letter code e.g. PAR", pattern=r"^[A-Z]{3}$")
    name: str = Field(..., description="Display name like Paris")
    country_code: str = Field(..., description="ISO 3166-1 alpha-2", pattern=r"^[A-Z]{2}$")
    timezone: str = Field(..., description="IANA timezone")
    latitude: float = Field(..., description="Centre latitude", ge=-90, le=90)
    longitude: float = Field(..., description="Centre longitude", ge=-180, le=180)
    is_active: bool = Field(default=True, description="Whether searchable")


class Supplier(BaseModel):
    """A supplier/operator of activities."""
    supplier_code: str = Field(..., description="Pattern SUP\\d{4}", pattern=r"^SUP\d{4}$")
    name: str = Field(..., description="Company name")
    contact_email: Optional[str] = Field(default=None, description="Nullable")
    phone: Optional[str] = Field(default=None, description="Nullable")
    cancellation_notification_email: Optional[str] = Field(default=None, description="Nullable")
    is_active: bool = Field(default=True, description="Global activity flag")


class Activity(BaseModel):
    """A tour, activity, or experience that can be booked."""
    activity_code: str = Field(..., description="Unique 6-12 char code", min_length=6, max_length=12)
    supplier_code: str = Field(..., description="FK to Supplier")
    destination_code: str = Field(..., description="FK to Destination")
    name: str = Field(..., description="Public title")
    short_description: str = Field(default="", description="Teaser text")
    duration_minutes: int = Field(..., description="1-43200", ge=1, le=43200)
    pricing_type: str = Field(..., description="PER_PERSON or UNIT", pattern=r"^(PER_PERSON|UNIT)$")
    unit_type: Optional[str] = Field(default=None, description="Nullable; e.g. GROUP, BOAT")
    unit_capacity: Optional[int] = Field(default=None, description="Max travellers per unit for UNIT pricing", ge=1)
    min_travelers_per_booking: int = Field(..., description="1-999", ge=1, le=50)
    max_travelers_per_booking: int = Field(..., description="1-999", ge=1, le=50)
    requires_adult_for_booking: bool = Field(default=True, description="Whether adult/senior needed")
    confirmation_type: str = Field(..., description="INSTANT, MANUAL, or INSTANT_THEN_MANUAL",
                                   pattern=r"^(INSTANT|MANUAL|INSTANT_THEN_MANUAL)$")
    cancellation_policy_type: str = Field(..., description="STANDARD, CUSTOM, ALL_SALES_FINAL",
                                          pattern=r"^(STANDARD|CUSTOM|ALL_SALES_FINAL)$")
    cancel_if_bad_weather: bool = Field(default=False, description="Weather refund flag")
    cancel_if_insufficient_travelers: bool = Field(default=False, description="Low numbers refund flag")
    meeting_point: Optional[str] = Field(default=None, description="Nullable meeting location")
    is_active: bool = Field(default=True, description="Whether bookable")

    @field_validator('max_travelers_per_booking')
    @classmethod
    def validate_max_travellers(cls, v: int, info) -> int:
        if 'min_travelers_per_booking' in info.data and v < info.data['min_travelers_per_booking']:
            raise ValueError("max_travelers_per_booking must be >= min_travelers_per_booking")
        return v


class ProductOption(BaseModel):
    """A variant of an activity (e.g. language, time of day)."""
    option_code: str = Field(..., description="Unique code e.g. OPTENGLISH")
    activity_code: str = Field(..., description="FK to Activity")
    name: str = Field(..., description="Variant name")
    language: Optional[str] = Field(default=None, description="BCP 47 tag, nullable")
    default_option: bool = Field(default=False, description="Is default?")
    is_active: bool = Field(default=True, description="Sellable flag")


class TicketType(BaseModel):
    """Pricing tier for a specific age band within a product option."""
    ticket_type_id: str = Field(..., description="UUID")
    option_code: str = Field(..., description="FK to ProductOption")
    age_band: str = Field(..., description="ADULT, CHILD, etc.")
    start_age: int = Field(..., description="Inclusive min age", ge=0, le=120)
    end_age: int = Field(..., description="Inclusive max age", ge=0, le=120)
    price_cents: int = Field(..., description="Unit price in cents", ge=0)
    currency: str = Field(default="USD", description="ISO 4217")
    min_travelers_per_booking: int = Field(default=0, ge=0, description="Minimum pax from this band")
    max_travelers_per_booking: int = Field(default=999, ge=0, description="Maximum pax from this band")
    requires_adult_for_booking: bool = Field(default=False, description="Adult/senior required for band")

    @field_validator('end_age')
    @classmethod
    def end_ge_start(cls, v: int, info) -> int:
        if 'start_age' in info.data and v < info.data['start_age']:
            raise ValueError("end_age must be >= start_age")
        return v


class AvailabilitySlot(BaseModel):
    """A specific date/time slot with capacity information."""
    slot_id: str = Field(..., description="UUID")
    option_code: str = Field(..., description="FK to ProductOption")
    local_date: str = Field(..., description="YYYY-MM-DD", pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(..., description="HH:MM format", pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., description="HH:MM format", pattern=r"^\d{2}:\d{2}$")
    total_capacity: int = Field(..., description="Total spots", ge=0)
    remaining_capacity: int = Field(..., description="Spots left", ge=0)
    status: str = Field(..., description="AVAILABLE, FREESALE, SOLD_OUT, etc.",
                        pattern=r"^(AVAILABLE|FREESALE|SOLD_OUT|LIMITED)$")
    utc_cutoff_at: Optional[str] = Field(default=None, description="ISO 8601 cutoff, nullable")


class ActivityOffer(BaseModel):
    """A priced offering for a specific slot with ticket breakdown."""
    offer_id: str = Field(..., description="UUID")
    activity_code: str = Field(..., description="FK to Activity")
    option_code: str = Field(..., description="FK to ProductOption")
    slot_id: str = Field(..., description="FK to AvailabilitySlot")
    ticket_breakdown: List[dict] = Field(default_factory=list, description="List of dicts with ticket_type_id, quantity, unit_price_cents")
    total_price_cents: int = Field(..., description="Sum of ticket subtotals", ge=0)
    total_tax_cents: int = Field(default=0, description="Taxes and fees", ge=0)
    total_gross_cents: int = Field(..., description="Total + tax", ge=0)
    currency: str = Field(default="USD", description="ISO 4217")
    extra_charges_cents: int = Field(default=0, description="Pay-in-destination", ge=0)
    cancellation_policy_summary: dict = Field(default_factory=dict, description="Policy tiers info")
    expires_at: str = Field(..., description="ISO 8601 offer expiry")
    offer_token: str = Field(..., description="Opaque token for booking")
    hold_count: int = Field(default=0, description="Number of times held (max 3)")
    hold_id: Optional[str] = Field(default=None, description="Active hold ID if any")
    hold_expires_at: Optional[str] = Field(default=None, description="ISO 8601 hold expiry time, nullable")


class Traveller(BaseModel):
    """An individual traveller on a booking."""
    traveller_id: str = Field(..., description="UUID")
    booking_id: str = Field(..., description="FK to Booking")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Surname")
    age: int = Field(..., description="0-120", ge=0, le=120)
    ticket_type_id: str = Field(..., description="FK to TicketType")
    passport_number: Optional[str] = Field(default=None, description="Nullable")
    nationality: Optional[str] = Field(default=None, description="ISO alpha-2, nullable")
    contact_email: Optional[str] = Field(default=None, description="For CLC, nullable")
    contact_phone: Optional[str] = Field(default=None, description="Nullable")


class Booking(BaseModel):
    """A confirmed or pending booking for an activity."""
    booking_id: str = Field(..., description="UUID")
    booking_reference: str = Field(..., description="Public ref BR-XXXXXXXXX")
    status: str = Field(..., description="PENDING, ON_HOLD, CONFIRMED, CANCELLED, REDEEMED, EXPIRED, FAILED",
                        pattern=r"^(PENDING|ON_HOLD|CONFIRMED|CANCELLED|REDEEMED|EXPIRED|FAILED)$")
    activity_code: str = Field(..., description="FK to Activity")
    option_code: str = Field(..., description="FK to ProductOption")
    slot_id: str = Field(..., description="FK to AvailabilitySlot")
    offer_token: str = Field(..., description="Token used at creation")
    supplier_reference: Optional[str] = Field(default=None, description="Nullable supplier confirmation code")
    total_price_cents: int = Field(..., description="Final total paid", ge=0)
    currency: str = Field(default="USD", description="ISO 4217")
    contact_full_name: str = Field(..., description="Primary contact name")
    contact_email: str = Field(..., description="Primary contact email")
    contact_phone: Optional[str] = Field(default=None, description="Nullable")
    special_requirements: Optional[str] = Field(default=None, description="Nullable, max 2000 chars")
    cancellation_reason: Optional[str] = Field(default=None, description="Nullable")
    refund_amount_cents: Optional[int] = Field(default=None, description="Nullable")
    voucher_qr_code: Optional[str] = Field(default=None, description="Nullable")
    voucher_document_url: Optional[str] = Field(default=None, description="Nullable")
    created_at: str = Field(..., description="ISO 8601")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 when cancelled")

    @field_validator('special_requirements')
    @classmethod
    def validate_special_requirements(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v) > 2000:
            raise ValueError("special_requirements max 2000 characters")
        return v


class CancellationPolicyTier(BaseModel):
    """A tier of a custom cancellation policy."""
    tier_id: str = Field(..., description="UUID")
    activity_code: str = Field(..., description="FK to Activity")
    from_days_before: Optional[int] = Field(default=None, description="Nullable tier start", ge=0)
    to_days_before: Optional[int] = Field(default=None, description="Nullable tier end", ge=0)
    refund_percent: float = Field(..., description="0-100", ge=0, le=100)


class CancellationQuote(BaseModel):
    """A temporary quote for cancellation refund/penalty."""
    quote_id: str = Field(..., description="UUID")
    booking_id: str = Field(..., description="FK to Booking")
    refund_amount_cents: int = Field(..., description="Estimated refund", ge=0)
    penalty_amount_cents: int = Field(..., description="Fee deducted", ge=0)
    tier_applied: str = Field(..., description="Description of policy tier")
    expires_at: str = Field(..., description="ISO 8601 (15 min validity)")


class TagHierarchy(BaseModel):
    """Hierarchical tags for filtering."""
    categories: Dict[str, List[str]] = Field(default_factory=lambda: {
        "activity_type": ["sightseeing", "adventure", "food_drink", "cultural", "water_sports",
                          "wildlife", "nightlife", "shopping", "wellness", "workshop"],
        "duration": ["half_day", "full_day", "multi_day", "evening"],
        "difficulty": ["easy", "moderate", "challenging"],
        "special_feature": ["family_friendly", "wheelchair_accessible", "private", "small_group",
                            "skip_the_line", "includes_meals", "hotel_pickup", "eco_friendly"]
    })


class ActivityBookingScenario(BaseModel):
    """Top-level scenario model holding the complete ActivityBooking state."""
    current_time: str = Field(default="2024-06-01T08:00:00Z", description="Current time as ISO-8601 string")
    destinations: Dict[str, Destination] = Field(default_factory=dict, description="Destinations keyed by code")
    suppliers: Dict[str, Supplier] = Field(default_factory=dict, description="Suppliers keyed by code")
    activities: Dict[str, Activity] = Field(default_factory=dict, description="Activities keyed by code")
    product_options: Dict[str, ProductOption] = Field(default_factory=dict, description="Product options keyed by code")
    ticket_types: Dict[str, TicketType] = Field(default_factory=dict, description="Ticket types keyed by ID")
    availability_slots: Dict[str, AvailabilitySlot] = Field(default_factory=dict, description="Availability slots keyed by slot_id")
    activity_offers: Dict[str, ActivityOffer] = Field(default_factory=dict, description="Active offers keyed by offer_id")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings keyed by booking_id")
    travellers: Dict[str, Traveller] = Field(default_factory=dict, description="Travellers keyed by traveller_id")
    cancellation_policy_tiers: Dict[str, CancellationPolicyTier] = Field(default_factory=dict, description="Policy tiers keyed by tier_id")
    cancellation_quotes: Dict[str, CancellationQuote] = Field(default_factory=dict, description="Cancellation quotes keyed by quote_id")
    tags: TagHierarchy = Field(default_factory=TagHierarchy, description="Category/feature tags")
    activity_tags: Dict[str, List[str]] = Field(default_factory=dict, description="Tags per activity code")
    activity_ratings: Dict[str, float] = Field(default_factory=dict, description="Activity ratings 1.0-5.0")
    cancellation_reasons: List[str] = Field(default_factory=lambda: [
        "CHANGE_OF_PLANS", "WEATHER_CONCERNS", "HEALTH_ISSUES",
        "SCHEDULE_CONFLICT", "BETTER_PRICE_FOUND", "FAMILY_EMERGENCY",
        "TRANSPORTATION_ISSUES", "BOOKING_ERROR", "DISSATISFACTION",
        "OTHER"
    ], description="Valid cancellation reason codes")
    booking_reference_counter: int = Field(default=1, description="Counter for generating booking references")
    max_booking_advance_days: int = Field(default=365, description="Max days in advance for booking")
    min_advance_hours: int = Field(default=1, description="Min hours before start to book")
    price_tolerance_percent: float = Field(default=2.0, description="Allowed price increase tolerance %")


DATABASE_SCHEMA = [
    Destination, Supplier, Activity, ProductOption, TicketType,
    AvailabilitySlot, ActivityOffer, Traveller, Booking,
    CancellationPolicyTier, CancellationQuote, TagHierarchy,
    ActivityBookingScenario
]


# =========================================================================
# Environment Class
# =========================================================================

class ActivityBooking:
    """Simulates a tours and activities marketplace (Viator/GetYourGuide)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ActivityBookingScenario(**config)

    # ------------------------------------------------------------------
    # Helper Methods
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        """Parse current_time to a datetime object."""
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _generate_uuid(self) -> str:
        return str(uuid.uuid4())

    def _generate_booking_reference(self) -> str:
        ref_num = str(self.config.booking_reference_counter).zfill(9)
        self.config.booking_reference_counter += 1
        return f"BR-{ref_num}"

    def _find_activity(self, activity_code: str) -> Activity:
        activity = self.config.activities.get(activity_code)
        if not activity:
            raise ValueError(f"Activity {activity_code} not found")
        return activity

    def _find_option(self, option_code: str) -> ProductOption:
        option = self.config.product_options.get(option_code)
        if not option:
            raise ValueError(f"Product option {option_code} not found")
        return option

    def _find_slot(self, slot_id: str) -> AvailabilitySlot:
        slot = self.config.availability_slots.get(slot_id)
        if not slot:
            raise ValueError(f"Availability slot {slot_id} not found")
        return slot

    def _find_booking_by_ref(self, ref: str) -> Booking:
        for b in self.config.bookings.values():
            if b.booking_reference == ref or b.booking_id == ref:
                return b
        raise ValueError(f"Booking not found: {ref}")

    def _find_ticket_type(self, ticket_type_id: str) -> TicketType:
        tt = self.config.ticket_types.get(ticket_type_id)
        if not tt:
            raise ValueError(f"Ticket type {ticket_type_id} not found")
        return tt

    def _get_age_band(self, age: int) -> str:
        """Determine age band string from age."""
        if age <= 2:
            return "INFANT"
        elif age <= 11:
            return "CHILD"
        elif age <= 17:
            return "YOUTH"
        elif age <= 64:
            return "ADULT"
        else:
            return "SENIOR"

    def _get_ticket_types_for_option(self, option_code: str) -> List[TicketType]:
        return [tt for tt in self.config.ticket_types.values() if tt.option_code == option_code]

    def _get_ticket_type_for_age_band(self, option_code: str, age_band: str) -> Optional[TicketType]:
        for tt in self._get_ticket_types_for_option(option_code):
            if tt.age_band == age_band:
                return tt
        return None

    def _calculate_refund(self, booking: Booking, current_time: datetime) -> Tuple[int, int, str]:
        """Calculate refund amount and penalty based on policy.

        Returns:
            Tuple of (refund_amount_cents, penalty_amount_cents, tier_description)
        """
        activity = self._find_activity(booking.activity_code)
        slot = self._find_slot(booking.slot_id)

        # Parse the activity start datetime
        start_dt = datetime.strptime(f"{slot.local_date} {slot.start_time}", "%Y-%m-%d %H:%M")

        # Calculate days before start
        days_before = (start_dt - current_time.replace(tzinfo=None)).total_seconds() / 86400.0

        # Check if already started
        if days_before < 0:
            return (0, booking.total_price_cents, "After start time - no refund")

        policy = activity.cancellation_policy_type
        total = booking.total_price_cents

        if policy == "STANDARD":
            if days_before >= 1.0:  # 24 hours
                return (total, 0, "Full refund (>=24h before start)")
            else:
                return (0, total, "No refund (<24h before start)")

        elif policy == "CUSTOM":
            # Find matching tier
            tiers = [t for t in self.config.cancellation_policy_tiers.values()
                     if t.activity_code == activity.activity_code]
            best_refund = 0
            best_tier_desc = "No matching tier - no refund"
            for tier in tiers:
                from_d = tier.from_days_before if tier.from_days_before is not None else 0
                to_d = tier.to_days_before if tier.to_days_before is not None else 99999
                if from_d <= days_before <= to_d:
                    refund_pct = tier.refund_percent / 100.0
                    refund_val = int(total * refund_pct)
                    if refund_val > best_refund:
                        best_refund = refund_val
                        best_tier_desc = f"Custom tier: {refund_pct*100:.0f}% refund"
            penalty = total - best_refund
            return (best_refund, penalty, best_tier_desc)

        elif policy == "ALL_SALES_FINAL":
            # Check if special conditions apply
            if activity.cancel_if_bad_weather or activity.cancel_if_insufficient_travelers:
                return (total, 0, "Full refund (special condition)")
            return (0, total, "All sales final - no refund")

        return (0, total, "Unknown policy")

    def _check_cutoff(self, slot: AvailabilitySlot) -> bool:
        """Check if the slot's cutoff time has passed. Returns True if booking is allowed."""
        if not slot.utc_cutoff_at:
            return True
        cutoff = datetime.fromisoformat(slot.utc_cutoff_at.replace("Z", "+00:00"))
        return self._now() < cutoff

    def _validate_min_advance_hours(self, slot: AvailabilitySlot) -> None:
        """Check that the booking is made at least min_advance_hours before the start time."""
        start_dt = datetime.strptime(f"{slot.local_date} {slot.start_time}", "%Y-%m-%d %H:%M")
        now = self._now()
        hours_before = (start_dt - now.replace(tzinfo=None)).total_seconds() / 3600.0
        if hours_before < self.config.min_advance_hours:
            raise ValueError(
                f"Bookings must be made at least {self.config.min_advance_hours} hour(s) before start. "
                f"Only {hours_before:.1f} hours until start."
            )

    def _validate_traveller_ages_for_ticket(self, travellers: List[dict], option_code: str) -> None:
        """Validate each traveller's age matches the ticket type's age range."""
        for trav in travellers:
            age_band = trav.get("age_band", self._get_age_band(trav["age"]))
            ticket_type = self._get_ticket_type_for_age_band(option_code, age_band)
            if not ticket_type:
                raise ValueError(f"No ticket type found for age band '{age_band}' in option '{option_code}'")

            if not (ticket_type.start_age <= trav["age"] <= ticket_type.end_age):
                raise ValueError(
                    f"Traveller age {trav['age']} does not match ticket type '{age_band}' "
                    f"(ages {ticket_type.start_age}-{ticket_type.end_age})"
                )

    def _validate_passenger_mix(self, travellers: List[dict], activity: Activity) -> None:
        """Validate passenger mix rules for the activity."""
        total = len(travellers)
        if total < activity.min_travelers_per_booking:
            raise ValueError(
                f"Minimum travellers per booking: {activity.min_travelers_per_booking}, got {total}"
            )
        if total > activity.max_travelers_per_booking:
            raise ValueError(
                f"Maximum travellers per booking: {activity.max_travelers_per_booking}, got {total}"
            )
        if total > 50:
            raise ValueError("Total travellers cannot exceed 50")

        if activity.requires_adult_for_booking:
            has_adult = any(
                trav.get("age_band", self._get_age_band(trav["age"])) in ("ADULT", "SENIOR")
                for trav in travellers
            )
            if not has_adult:
                raise ValueError("This booking requires at least one ADULT or SENIOR traveller")

    def _validate_offer_not_expired(self, offer: ActivityOffer) -> None:
        """Check if the offer has expired."""
        expires = datetime.fromisoformat(offer.expires_at.replace("Z", "+00:00"))
        if self._now() >= expires:
            raise ValueError("Offer has expired")

    def _generate_voucher(self) -> Tuple[str, str]:
        """Generate voucher QR code and document URL."""
        token = self._generate_uuid()
        qr = f"QR-{token[:8].upper()}"
        url = f"https://voucher.activitybooking.com/v/{token}"
        return qr, url

    def _count_traveller_bookings_for_slot(self, slot_id: str) -> int:
        """Count total travellers booked into a slot across all non-cancelled bookings."""
        total = 0
        for booking in self.config.bookings.values():
            if booking.slot_id == slot_id and booking.status not in ("CANCELLED", "EXPIRED", "FAILED"):
                for trav in self.config.travellers.values():
                    if trav.booking_id == booking.booking_id:
                        total += 1
        return total

    def _get_remaining_capacity(self, slot: AvailabilitySlot) -> int:
        """Calculate actual remaining capacity."""
        booked = self._count_traveller_bookings_for_slot(slot.slot_id)
        return slot.total_capacity - booked

    def _check_duplicate_traveller(self, travellers: List[dict], slot_id: str) -> None:
        """Check that no traveller is already booked into the same slot via another booking."""
        for trav in travellers:
            first = trav["first_name"]
            last = trav["last_name"]
            passport = trav.get("passport_number")
            for existing_traveller in self.config.travellers.values():
                existing_booking = self.config.bookings.get(existing_traveller.booking_id)
                if not existing_booking:
                    continue
                if existing_booking.slot_id != slot_id:
                    continue
                if existing_booking.status in ("CANCELLED", "EXPIRED", "FAILED"):
                    continue
                # Match by passport_number if available, otherwise by name
                if passport and existing_traveller.passport_number == passport:
                    raise ValueError(
                        f"Traveller {first} {last} (passport {passport}) is already "
                        f"booked into this slot (booking {existing_booking.booking_reference})"
                    )
                if (existing_traveller.first_name == first and
                        existing_traveller.last_name == last and
                        not passport and not existing_traveller.passport_number):
                    # Only raise if both lack passport info and names match exactly
                    raise ValueError(
                        f"Traveller {first} {last} is already booked into this slot "
                        f"(booking {existing_booking.booking_reference})"
                    )

    def _calculate_units_needed(self, total_travellers: int, activity: Activity) -> int:
        """Calculate how many units are needed for UNIT-priced activities."""
        if activity.pricing_type != "UNIT":
            return total_travellers  # PER_PERSON: one unit == one person
        unit_cap = activity.unit_capacity if activity.unit_capacity else activity.max_travelers_per_booking
        if unit_cap <= 0:
            return total_travellers
        # Each unit can hold up to unit_cap travellers
        return (total_travellers + unit_cap - 1) // unit_cap

    # ------------------------------------------------------------------
    # Tool Methods
    # ------------------------------------------------------------------

    @tool
    def list_destinations(self, country_code: Optional[str] = None,
                          search: Optional[str] = None) -> list:
        """Returns all active destinations, optionally filtered by country or name search.

        Args:
            country_code: ISO alpha-2 filter.
            search: Name search term.

        Returns:
            List of matching destination dicts.
        """
        results = []
        for d in self.config.destinations.values():
            if not d.is_active:
                continue
            if country_code and d.country_code != country_code:
                continue
            if search and search.lower() not in d.name.lower():
                continue
            results.append(d.model_dump())
        return results

    @tool
    def get_tags(self) -> dict:
        """Returns the hierarchical list of category and feature tags used for filtering.

        Args:
            None.

        Returns:
            Dict of tag categories and their options.
        """
        return self.config.tags.model_dump()

    @tool
    def search_activities(self, destination_code: Optional[str] = None,
                          check_in: Optional[str] = None,
                          check_out: Optional[str] = None,
                          travellers: Optional[dict] = None,
                          activity_codes: Optional[list] = None,
                          tags: Optional[list] = None,
                          min_rating: Optional[float] = None,
                          max_price_cents: Optional[int] = None,
                          duration_min: Optional[int] = None,
                          duration_max: Optional[int] = None,
                          confirmation_type: Optional[str] = None,
                          sort_by: str = "PRICE",
                          sort_order: str = "ASCENDING",
                          currency: str = "USD",
                          max_results: int = 20) -> list:
        """Searches for bookable activities at a destination.

        Args:
            destination_code: 3-letter destination code.
            check_in: Start date YYYY-MM-DD.
            check_out: End date (optional).
            travellers: Dict of {adults, children, infants, seniors, youths}.
            activity_codes: Filter to specific activities.
            tags: Filter by category tags.
            min_rating: Minimum rating 1.0-5.0.
            max_price_cents: Maximum total price.
            duration_min: Minimum duration in minutes.
            duration_max: Maximum duration in minutes.
            confirmation_type: INSTANT, MANUAL, or null.
            sort_by: PRICE, RATING, DURATION.
            sort_order: ASCENDING, DESCENDING.
            currency: ISO 4217.
            max_results: 1-50.

        Returns:
            List of activity summaries with from-prices.
        """
        max_results = max(1, min(50, max_results))
        results = []

        for act in self.config.activities.values():
            if not act.is_active:
                continue
            if destination_code and act.destination_code != destination_code:
                continue
            if activity_codes and act.activity_code not in activity_codes:
                continue
            if duration_min and act.duration_minutes < duration_min:
                continue
            if duration_max and act.duration_minutes > duration_max:
                continue
            if confirmation_type and act.confirmation_type != confirmation_type:
                continue
            if min_rating:
                rating = self.config.activity_ratings.get(act.activity_code, 0)
                if rating < min_rating:
                    continue

            # Check tag overlap
            if tags:
                act_tags = self.config.activity_tags.get(act.activity_code, [])
                if not any(t in act_tags for t in tags):
                    continue

            # Find cheapest price from ticket types across active options
            min_price = None
            for opt in self.config.product_options.values():
                if opt.activity_code != act.activity_code or not opt.is_active:
                    continue
                for tt in self.config.ticket_types.values():
                    if tt.option_code != opt.option_code:
                        continue
                    if min_price is None or tt.price_cents < min_price:
                        min_price = tt.price_cents

            if max_price_cents is not None and min_price is not None and min_price > max_price_cents:
                continue

            rating = self.config.activity_ratings.get(act.activity_code, 0)
            summary = {
                "activity_code": act.activity_code,
                "name": act.name,
                "destination_code": act.destination_code,
                "duration_minutes": act.duration_minutes,
                "pricing_type": act.pricing_type,
                "confirmation_type": act.confirmation_type,
                "cancellation_policy_type": act.cancellation_policy_type,
                "min_travelers_per_booking": act.min_travelers_per_booking,
                "max_travelers_per_booking": act.max_travelers_per_booking,
                "from_price_cents": min_price,
                "currency": currency,
                "rating": rating,
                "short_description": act.short_description,
                "tags": self.config.activity_tags.get(act.activity_code, []),
            }
            results.append(summary)

        # Sort
        reverse = sort_order == "DESCENDING"
        if sort_by == "PRICE":
            results.sort(key=lambda x: x["from_price_cents"] if x["from_price_cents"] is not None else 999999, reverse=reverse)
        elif sort_by == "RATING":
            results.sort(key=lambda x: x["rating"], reverse=reverse)
        elif sort_by == "DURATION":
            results.sort(key=lambda x: x["duration_minutes"], reverse=reverse)

        return results[:max_results]

    @tool
    def get_activity_details(self, activity_code: str, locale: str = "en") -> dict:
        """Returns full details for a single activity including all product options,
        ticket types per option, cancellation policy tiers, etc.

        Args:
            activity_code: Activity identifier.
            locale: Language for descriptions.

        Returns:
            Full activity details dict.
        """
        activity = self._find_activity(activity_code)
        if not activity.is_active:
            raise ValueError(f"Activity {activity_code} is not active")

        # Get product options
        options = []
        for opt in self.config.product_options.values():
            if opt.activity_code == activity_code:
                ticket_types = []
                for tt in self.config.ticket_types.values():
                    if tt.option_code == opt.option_code:
                        ticket_types.append(tt.model_dump())
                opt_data = opt.model_dump()
                opt_data["ticket_types"] = ticket_types
                options.append(opt_data)

        # Get cancellation policy tiers
        policy_tiers = []
        for tier in self.config.cancellation_policy_tiers.values():
            if tier.activity_code == activity_code:
                policy_tiers.append(tier.model_dump())

        # Get supplier info
        supplier = self.config.suppliers.get(activity.supplier_code)

        return {
            "activity": activity.model_dump(),
            "supplier": supplier.model_dump() if supplier else None,
            "product_options": options,
            "cancellation_policy_tiers": policy_tiers,
            "tags": self.config.activity_tags.get(activity_code, []),
            "rating": self.config.activity_ratings.get(activity_code, 0),
        }

    @tool
    def check_availability(self, activity_code: str, option_code: str,
                           local_date: str, travellers: list,
                           currency: str = "USD") -> list:
        """Real-time availability and pricing for a specific activity, option, date,
        and passenger mix. Returns one or more ActivityOffer objects.

        Args:
            activity_code: Activity code.
            option_code: Product option code.
            local_date: YYYY-MM-DD.
            travellers: [{age_band, quantity}] e.g. [{age_band: 'ADULT', quantity: 2}].
            currency: ISO 4217.

        Returns:
            List of ActivityOffer dicts.
        """
        activity = self._find_activity(activity_code)
        option = self._find_option(option_code)

        if not activity.is_active:
            raise ValueError(f"Activity {activity_code} is not active")
        if not option.is_active:
            raise ValueError(f"Option {option_code} is not active")

        # Validate date is not too far in advance
        now = self._now()
        try:
            check_date = datetime.strptime(local_date, "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"Invalid date format: {local_date}")

        days_ahead = (check_date - now.replace(tzinfo=None)).total_seconds() / 86400.0
        if days_ahead > self.config.max_booking_advance_days:
            raise ValueError(f"Cannot book more than {self.config.max_booking_advance_days} days in advance")
        if days_ahead < -1:
            raise ValueError("Cannot book in the past")

        # Calculate total travellers
        total_travellers = sum(t.get("quantity", 0) for t in travellers)
        if total_travellers > activity.max_travelers_per_booking:
            raise ValueError(f"Total travellers {total_travellers} exceeds max {activity.max_travelers_per_booking}")
        if total_travellers < activity.min_travelers_per_booking:
            raise ValueError(f"Total travellers {total_travellers} is less than min {activity.min_travelers_per_booking}")
        if total_travellers > 50:
            raise ValueError("Total travellers cannot exceed 50")

        # Check adult requirement
        if activity.requires_adult_for_booking:
            has_adult = any(t.get("age_band") in ("ADULT", "SENIOR") for t in travellers)
            if not has_adult:
                raise ValueError("This activity requires at least one ADULT or SENIOR traveller")

        # UNIT pricing validation
        if activity.pricing_type == "UNIT":
            unit_cap = activity.unit_capacity if activity.unit_capacity else activity.max_travelers_per_booking
            units_needed = self._calculate_units_needed(total_travellers, activity)
            if units_needed > 1:
                raise ValueError(
                    f"Tour requires {units_needed} units for {total_travellers} travellers "
                    f"(max {unit_cap} per unit). Please create separate bookings per unit."
                )

        # Find matching slots
        slots = []
        for slot in self.config.availability_slots.values():
            if slot.option_code == option_code and slot.local_date == local_date:
                if slot.status == "SOLD_OUT":
                    continue
                actual_remaining = self._get_remaining_capacity(slot)
                # For UNIT pricing, check capacity against units needed (which is 1 for single unit)
                capacity_needed = total_travellers if activity.pricing_type == "PER_PERSON" else 1
                if actual_remaining < capacity_needed and slot.status != "FREESALE":
                    continue
                if slot.utc_cutoff_at:
                    cutoff = datetime.fromisoformat(slot.utc_cutoff_at.replace("Z", "+00:00"))
                    if now >= cutoff:
                        continue
                # Check minimum advance hours
                try:
                    self._validate_min_advance_hours(slot)
                except ValueError:
                    continue
                slots.append(slot)

        if not slots:
            return []

        # Get ticket types for this option
        ticket_types = self._get_ticket_types_for_option(option_code)
        if not ticket_types:
            raise ValueError(f"No ticket types configured for option {option_code}")

        # Build offers
        offers = []
        for slot in slots:
            ticket_breakdown = []
            total_price = 0

            for traveller_group in travellers:
                age_band = traveller_group.get("age_band")
                quantity = traveller_group.get("quantity", 0)
                if quantity <= 0:
                    continue

                tt = self._get_ticket_type_for_age_band(option_code, age_band)
                if not tt:
                    raise ValueError(f"No ticket type for age band '{age_band}' in option '{option_code}'")

                # Check per-ticket-type max travellers
                if quantity > tt.max_travelers_per_booking:
                    raise ValueError(
                        f"Quantity {quantity} for age band '{age_band}' exceeds max {tt.max_travelers_per_booking}"
                    )

                unit_price = tt.price_cents
                if activity.pricing_type == "UNIT":
                    # For UNIT pricing, the ticket price is per unit, quantity is number of units
                    # Each unit covers up to unit_capacity travellers
                    pass

                breakdown_item = {
                    "ticket_type_id": tt.ticket_type_id,
                    "age_band": age_band,
                    "quantity": quantity,
                    "unit_price_cents": unit_price,
                    "subtotal_cents": quantity * unit_price,
                }
                ticket_breakdown.append(breakdown_item)
                total_price += quantity * unit_price

            tax = int(total_price * 0.05)  # 5% tax
            gross = total_price + tax

            # Build policy summary
            policy_tiers = [
                t.model_dump() for t in self.config.cancellation_policy_tiers.values()
                if t.activity_code == activity_code
            ]

            offer = ActivityOffer(
                offer_id=self._generate_uuid(),
                activity_code=activity_code,
                option_code=option_code,
                slot_id=slot.slot_id,
                ticket_breakdown=ticket_breakdown,
                total_price_cents=total_price,
                total_tax_cents=tax,
                total_gross_cents=gross,
                currency=currency,
                extra_charges_cents=0,
                cancellation_policy_summary={
                    "policy_type": activity.cancellation_policy_type,
                    "tiers": policy_tiers,
                    "cancel_if_bad_weather": activity.cancel_if_bad_weather,
                    "cancel_if_insufficient_travelers": activity.cancel_if_insufficient_travelers,
                },
                expires_at=(now + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                offer_token=self._generate_uuid(),
            )
            self.config.activity_offers[offer.offer_id] = offer
            offers.append(offer.model_dump())

        return offers

    @tool
    def hold_availability(self, offer_id: str, expiration_minutes: int = 15) -> dict:
        """Temporarily holds an offer's availability and price for up to 30 minutes.

        Args:
            offer_id: Offer to hold.
            expiration_minutes: Minutes to hold (max 30).

        Returns:
            Dict with hold_id and expiration info.
        """
        offer = self.config.activity_offers.get(offer_id)
        if not offer:
            raise ValueError(f"Offer {offer_id} not found")

        # Check if already held max times
        if offer.hold_count >= 3:
            raise ValueError("Offer has been held the maximum of 3 times")

        expiration_minutes = max(1, min(30, expiration_minutes))
        now = self._now()
        expires_at = now + timedelta(minutes=expiration_minutes)

        offer.hold_count += 1
        hold_id = self._generate_uuid()
        offer.hold_id = hold_id
        offer.hold_expires_at = expires_at.strftime("%Y-%m-%dT%H:%M:%SZ")

        return {
            "hold_id": hold_id,
            "offer_id": offer_id,
            "expires_at": offer.hold_expires_at,
            "hold_count": offer.hold_count,
        }

    @tool
    def create_booking(self, offer_id: str, travellers: list,
                       contact: dict, special_requirements: Optional[str] = None,
                       hold_id: Optional[str] = None) -> dict:
        """Confirms a booking from a valid offer.

        Args:
            offer_id: Valid non-expired offer.
            travellers: [{first_name, last_name, age, age_band, passport_number?, nationality?, email?, phone?}].
            contact: {full_name, email, phone?}.
            special_requirements: Max 2000 chars.
            hold_id: If coming from hold.

        Returns:
            Full Booking dict with voucher for instant confirmation.
        """
        offer = self.config.activity_offers.get(offer_id)
        if not offer:
            raise ValueError(f"Offer {offer_id} not found")

        # Validate offer not expired
        self._validate_offer_not_expired(offer)

        # Validate hold if required
        if hold_id:
            if offer.hold_id != hold_id:
                raise ValueError(f"Hold ID {hold_id} does not match offer's hold")
            # Check hold expiry
            if offer.hold_expires_at:
                hold_expiry = datetime.fromisoformat(offer.hold_expires_at.replace("Z", "+00:00"))
                if self._now() >= hold_expiry:
                    raise ValueError("Hold has expired")

        activity = self._find_activity(offer.activity_code)
        option = self._find_option(offer.option_code)
        slot = self._find_slot(offer.slot_id)

        # Check cutoff
        if not self._check_cutoff(slot):
            raise ValueError("Booking cannot be made: cutoff time has passed")

        # Check minimum advance hours
        self._validate_min_advance_hours(slot)

        # Validate passenger mix
        self._validate_passenger_mix(travellers, activity)

        # Validate traveller ages against ticket types
        self._validate_traveller_ages_for_ticket(travellers, offer.option_code)

        # Check capacity
        actual_remaining = self._get_remaining_capacity(slot)
        if actual_remaining < len(travellers):
            raise ValueError(f"Insufficient remaining capacity. Need {len(travellers)}, have {actual_remaining}")

        # Check for duplicate travellers in the same slot
        self._check_duplicate_traveller(travellers, offer.slot_id)

        # Price tolerance check - recalculate current price
        current_total = 0
        for trav in travellers:
            age_band = trav.get("age_band", self._get_age_band(trav["age"]))
            tt = self._get_ticket_type_for_age_band(offer.option_code, age_band)
            if not tt:
                raise ValueError(f"No ticket type for age band '{age_band}'")
            current_total += tt.price_cents

        # Rubric 11: Only reject if the price INCREASED beyond tolerance
        if offer.total_price_cents > 0 and current_total > offer.total_price_cents:
            price_increase_pct = (current_total - offer.total_price_cents) / offer.total_price_cents * 100
            if price_increase_pct > self.config.price_tolerance_percent:
                raise ValueError(
                    f"Price has increased by {price_increase_pct:.2f}% which exceeds "
                    f"the allowed tolerance of {self.config.price_tolerance_percent}%"
                )

        # Rubric 27: Validate per-ticket-type max travellers per booking
        age_band_counts = Counter(
            trav.get("age_band", self._get_age_band(trav["age"])) for trav in travellers
        )
        for age_band, count in age_band_counts.items():
            tt = self._get_ticket_type_for_age_band(offer.option_code, age_band)
            if tt and count > tt.max_travelers_per_booking:
                raise ValueError(
                    f"Quantity {count} for age band '{age_band}' exceeds max "
                    f"{tt.max_travelers_per_booking} per booking"
                )

        # UNIT pricing: validate number of units
        if activity.pricing_type == "UNIT":
            unit_cap = activity.unit_capacity if activity.unit_capacity else activity.max_travelers_per_booking
            units_needed = self._calculate_units_needed(len(travellers), activity)
            if units_needed > 1:
                raise ValueError(
                    f"Tour requires {units_needed} units for {len(travellers)} travellers. "
                    f"Please create separate bookings per unit (max {unit_cap} per unit)."
                )

        # Create booking
        now = self._now()
        booking_id = self._generate_uuid()
        ref = self._generate_booking_reference()

        # Determine status based on confirmation type
        if activity.confirmation_type == "INSTANT":
            status = "CONFIRMED"
        elif activity.confirmation_type == "MANUAL":
            status = "PENDING"
        else:  # INSTANT_THEN_MANUAL
            status = "CONFIRMED"

        booking = Booking(
            booking_id=booking_id,
            booking_reference=ref,
            status=status,
            activity_code=offer.activity_code,
            option_code=offer.option_code,
            slot_id=offer.slot_id,
            offer_token=offer.offer_token,
            total_price_cents=current_total if current_total > 0 else offer.total_price_cents,
            currency=offer.currency,
            contact_full_name=contact["full_name"],
            contact_email=contact["email"],
            contact_phone=contact.get("phone"),
            special_requirements=special_requirements,
            created_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

        # Generate voucher for instant confirmation
        if status == "CONFIRMED":
            qr, url = self._generate_voucher()
            booking.voucher_qr_code = qr
            booking.voucher_document_url = url

        self.config.bookings[booking_id] = booking

        # Create travellers
        for trav in travellers:
            age_band = trav.get("age_band", self._get_age_band(trav["age"]))
            tt = self._get_ticket_type_for_age_band(offer.option_code, age_band)

            traveller = Traveller(
                traveller_id=self._generate_uuid(),
                booking_id=booking_id,
                first_name=trav["first_name"],
                last_name=trav["last_name"],
                age=trav["age"],
                ticket_type_id=tt.ticket_type_id if tt else "",
                passport_number=trav.get("passport_number"),
                nationality=trav.get("nationality"),
                contact_email=trav.get("email"),
                contact_phone=trav.get("phone"),
            )
            self.config.travellers[traveller.traveller_id] = traveller

        return booking.model_dump()

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Retrieves full booking details including travellers, voucher, status history.

        Args:
            booking_reference: Reference code (BR-XXXXXXXXX) or UUID.

        Returns:
            Full booking details dict.
        """
        booking = self._find_booking_by_ref(booking_reference)

        # Get travellers for this booking
        booking_travellers = [
            t.model_dump() for t in self.config.travellers.values()
            if t.booking_id == booking.booking_id
        ]

        result = booking.model_dump()
        result["travellers"] = booking_travellers
        return result

    @tool
    def list_bookings(self, status: Optional[str] = None,
                      destination_code: Optional[str] = None,
                      activity_code: Optional[str] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None,
                      travel_date_from: Optional[str] = None,
                      travel_date_to: Optional[str] = None,
                      limit: int = 20, offset: int = 0) -> list:
        """List bookings with optional filters.

        Args:
            status: Filter by status.
            destination_code: Filter by destination.
            activity_code: Filter by activity.
            date_from: Created after YYYY-MM-DD.
            date_to: Created before YYYY-MM-DD.
            travel_date_from: Travel date from.
            travel_date_to: Travel date to.
            limit: 1-100.
            offset: Pagination offset.

        Returns:
            List of booking summaries.
        """
        limit = max(1, min(100, limit))
        results = []

        for booking in self.config.bookings.values():
            if status and booking.status != status:
                continue
            if activity_code and booking.activity_code != activity_code:
                continue
            if destination_code:
                act = self.config.activities.get(booking.activity_code)
                if act and act.destination_code != destination_code:
                    continue

            created = booking.created_at[:10]  # YYYY-MM-DD
            if date_from and created < date_from:
                continue
            if date_to and created > date_to:
                continue

            # Travel date filter
            if travel_date_from or travel_date_to:
                slot = self.config.availability_slots.get(booking.slot_id)
                if slot:
                    trav_date = slot.local_date
                    if travel_date_from and trav_date < travel_date_from:
                        continue
                    if travel_date_to and trav_date > travel_date_to:
                        continue

            results.append({
                "booking_id": booking.booking_id,
                "booking_reference": booking.booking_reference,
                "status": booking.status,
                "activity_code": booking.activity_code,
                "option_code": booking.option_code,
                "total_price_cents": booking.total_price_cents,
                "currency": booking.currency,
                "contact_full_name": booking.contact_full_name,
                "created_at": booking.created_at,
                "slot_id": booking.slot_id,
            })

        # Sort by created_at descending
        results.sort(key=lambda x: x["created_at"], reverse=True)
        return results[offset:offset + limit]

    @tool
    def get_cancellation_quote(self, booking_reference: str) -> dict:
        """Calculates cancellation penalty and refund based on activity's cancellation policy.

        Args:
            booking_reference: Booking to check.

        Returns:
            CancellationQuote dict.
        """
        booking = self._find_booking_by_ref(booking_reference)

        if booking.status in ("CANCELLED", "EXPIRED", "FAILED"):
            raise ValueError(f"Booking is already in status {booking.status}")

        # Check if the activity has already started
        slot = self._find_slot(booking.slot_id)
        start_dt = datetime.strptime(f"{slot.local_date} {slot.start_time}", "%Y-%m-%d %H:%M")
        now = self._now()
        if now.replace(tzinfo=None) > start_dt:
            raise ValueError("Cannot cancel after activity start time. Please contact support.")

        refund, penalty, tier_desc = self._calculate_refund(booking, now)

        quote = CancellationQuote(
            quote_id=self._generate_uuid(),
            booking_id=booking.booking_id,
            refund_amount_cents=refund,
            penalty_amount_cents=penalty,
            tier_applied=tier_desc,
            expires_at=(now + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.config.cancellation_quotes[quote.quote_id] = quote
        return quote.model_dump()

    @tool
    def get_cancellation_reasons(self) -> list:
        """Returns the list of valid cancellation reason codes.

        Args:
            None.

        Returns:
            List of reason code strings.
        """
        return self.config.cancellation_reasons

    @tool
    def cancel_booking(self, booking_reference: str, quote_id: str,
                       reason_code: str, confirm: bool = False) -> dict:
        """Cancels a booking using a valid quote and reason code.

        Args:
            booking_reference: Booking to cancel.
            quote_id: Valid non-expired quote.
            reason_code: From get_cancellation_reasons.
            confirm: Must be true.

        Returns:
            Updated booking dict.
        """
        if not confirm:
            raise ValueError("Parameter 'confirm' must be True to proceed with cancellation")

        # Validate reason code
        if reason_code not in self.config.cancellation_reasons:
            raise ValueError(f"Invalid reason code: {reason_code}. Use get_cancellation_reasons() to get valid codes.")

        booking = self._find_booking_by_ref(booking_reference)

        if booking.status in ("CANCELLED", "EXPIRED", "FAILED"):
            raise ValueError(f"Booking is already in status {booking.status}")

        # Validate quote
        quote = self.config.cancellation_quotes.get(quote_id)
        if not quote:
            raise ValueError(f"Cancellation quote {quote_id} not found")
        if quote.booking_id != booking.booking_id:
            raise ValueError("Quote does not match this booking")

        # Check quote expiry
        expires = datetime.fromisoformat(quote.expires_at.replace("Z", "+00:00"))
        if self._now() >= expires:
            raise ValueError("Cancellation quote has expired")

        # Process cancellation
        now = self._now()
        booking.status = "CANCELLED"
        booking.cancellation_reason = reason_code
        booking.refund_amount_cents = quote.refund_amount_cents
        booking.cancelled_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        return booking.model_dump()

    @tool
    def supplier_cancel_booking(self, booking_reference: str, supplier_code: str) -> dict:
        """Allows a supplier to cancel a confirmed booking, resulting in a full refund.

        Args:
            booking_reference: Booking to cancel.
            supplier_code: Supplier code (SUPxxxx) performing the cancellation.

        Returns:
            Updated booking dict with full refund.
        """
        # Validate supplier exists
        supplier = self.config.suppliers.get(supplier_code)
        if not supplier:
            raise ValueError(f"Supplier {supplier_code} not found")
        if not supplier.is_active:
            raise ValueError(f"Supplier {supplier_code} is not active")

        booking = self._find_booking_by_ref(booking_reference)

        if booking.status not in ("CONFIRMED", "PENDING"):
            raise ValueError(f"Booking must be CONFIRMED or PENDING to be cancelled by supplier, current status: {booking.status}")

        # Validate supplier is associated with the booking's activity
        activity = self._find_activity(booking.activity_code)
        if activity.supplier_code != supplier_code:
            raise ValueError(
                f"Supplier {supplier_code} is not associated with activity {booking.activity_code} "
                f"(supplier: {activity.supplier_code})"
            )

        # Cancel with full refund
        now = self._now()
        booking.status = "CANCELLED"
        booking.cancellation_reason = "SUPPLIER_CANCELLATION"
        booking.refund_amount_cents = booking.total_price_cents
        booking.cancelled_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        return booking.model_dump()

    @tool
    def modify_booking(self, booking_reference: str, mode: str = "SIMULATION",
                       new_option_code: Optional[str] = None,
                       new_local_date: Optional[str] = None,
                       new_start_time: Optional[str] = None,
                       traveller_changes: Optional[list] = None,
                       new_special_requirements: Optional[str] = None) -> dict:
        """Allows date/time or option changes for bookings >=24h before start.

        Args:
            booking_reference: Existing booking.
            mode: SIMULATION or UPDATE.
            new_option_code: Change to different option.
            new_local_date: Change date YYYY-MM-DD.
            new_start_time: Change time HH:MM.
            traveller_changes: Updated traveller details.
            new_special_requirements: Max 2000 chars.

        Returns:
            Modification result dict.
        """
        booking = self._find_booking_by_ref(booking_reference)

        if booking.status != "CONFIRMED":
            raise ValueError(f"Booking must be CONFIRMED to modify, current status: {booking.status}")

        # Check if >=24h before start
        slot = self._find_slot(booking.slot_id)
        start_dt = datetime.strptime(f"{slot.local_date} {slot.start_time}", "%Y-%m-%d %H:%M")
        now = self._now()
        hours_before = (start_dt - now.replace(tzinfo=None)).total_seconds() / 3600.0
        if hours_before < 24:
            raise ValueError("Modifications require at least 24 hours before activity start")

        # Check if non-refundable (All Sales Final)
        activity = self._find_activity(booking.activity_code)
        if activity.cancellation_policy_type == "ALL_SALES_FINAL":
            raise ValueError("Non-refundable bookings cannot be modified")

        if mode == "SIMULATION":
            new_total = booking.total_price_cents
            price_delta = 0
            message = "SIMULATION: No changes to price"

            return {
                "mode": "SIMULATION",
                "booking_reference": booking_reference,
                "current_total_cents": booking.total_price_cents,
                "new_total_cents": new_total,
                "price_delta_cents": price_delta,
                "message": message,
                "currency": booking.currency,
            }

        elif mode == "UPDATE":
            if new_local_date:
                for s in self.config.availability_slots.values():
                    if s.option_code == (new_option_code or booking.option_code) and s.local_date == new_local_date:
                        if new_start_time:
                            if s.start_time == new_start_time:
                                booking.slot_id = s.slot_id
                                break
                        else:
                            booking.slot_id = s.slot_id
                            break

            if new_option_code:
                booking.option_code = new_option_code

            if new_special_requirements is not None:
                if len(new_special_requirements) > 2000:
                    raise ValueError("special_requirements max 2000 characters")
                booking.special_requirements = new_special_requirements

            return {
                "mode": "UPDATE",
                "booking_reference": booking_reference,
                "status": booking.status,
                "updated_fields": {
                    "slot_id": booking.slot_id,
                    "option_code": booking.option_code,
                },
                "message": "Booking modified successfully",
            }

        else:
            raise ValueError(f"Invalid mode: {mode}. Use SIMULATION or UPDATE.")

    @tool
    def get_supplier_confirmation(self, booking_reference: str) -> dict:
        """Polls the current supplier confirmation state for MANUAL-confirmation bookings.

        Args:
            booking_reference: Booking reference.

        Returns:
            Dict with status and supplier reference.
        """
        booking = self._find_booking_by_ref(booking_reference)

        if booking.status not in ("PENDING", "CONFIRMED"):
            return {
                "booking_reference": booking_reference,
                "status": booking.status,
                "supplier_reference": booking.supplier_reference,
                "message": f"Booking is in status {booking.status}, not awaiting supplier confirmation",
            }

        activity = self._find_activity(booking.activity_code)
        if activity.confirmation_type not in ("MANUAL", "INSTANT_THEN_MANUAL"):
            return {
                "booking_reference": booking_reference,
                "status": "NOT_APPLICABLE",
                "message": "Booking does not require manual supplier confirmation",
            }

        if booking.status == "PENDING":
            created = datetime.fromisoformat(booking.created_at.replace("Z", "+00:00"))
            now = self._now()
            hours_passed = (now - created).total_seconds() / 3600.0

            if hours_passed >= 48:
                booking.status = "EXPIRED"
                return {
                    "booking_reference": booking_reference,
                    "status": "EXPIRED",
                    "supplier_reference": None,
                    "message": "Booking expired after 48 hours without supplier confirmation",
                }

            return {
                "booking_reference": booking_reference,
                "status": "PENDING",
                "supplier_reference": None,
                "message": "Awaiting supplier confirmation",
            }

        return {
            "booking_reference": booking_reference,
            "status": booking.status,
            "supplier_reference": booking.supplier_reference,
            "message": "Booking is confirmed",
        }


TOOL_CLASS = ActivityBooking
