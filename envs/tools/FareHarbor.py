"""
FareHarbor — Airline Fare Rule Discovery Environment

A travel domain environment where the agent plays a travel consultant searching for
flights within budget by reverse-engineering hidden fare rules (advance purchase,
minimum stay, day-of-week restrictions, blackout dates, hidden-city skiplag
opportunities) while managing depleting nested inventory and a limited call budget.
"""

import math
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
#  Pydantic v2 Models (Database Schema)
# ---------------------------------------------------------------------------

class EnvironmentState(BaseModel):
    """Global environment state tracking the simulation clock,
    call budget, and active status."""
    current_date: int = Field(default=1, ge=1, le=365,
                              description="Current simulated day of year (1-365). Advanced only by advance_date tool.")
    total_calls: int = Field(default=0, ge=0, le=200,
                             description="Total tool calls made so far.")
    call_limit: int = Field(default=200, ge=1, le=200,
                            description="Maximum calls before the episode ends as a loss (fixed at 200).")
    is_active: bool = Field(default=True,
                            description="True while the episode is ongoing. Set to false after a successful budget booking or when call limit is reached.")
    airline_code: str = Field(default="HA",
                              description="Three-letter airline code (Harbor Air).")
    booking_counter: int = Field(default=0, ge=0,
                                 description="Auto-incrementing counter for booking IDs.")
    itinerary_counter: int = Field(default=0, ge=0,
                                   description="Auto-incrementing counter for itinerary IDs.")


class ClientBrief(BaseModel):
    """The traveler's requirements received at episode start."""
    brief_id: str = Field(default="brief_01",
                          description="Unique identifier for the brief.")
    origin: str = Field(default="JFK",
                        description="IATA airport code of departure city.")
    destination: str = Field(default="LAX",
                             description="IATA airport code of arrival city.")
    preferred_departure_date: int = Field(default=42, ge=1, le=365,
                                          description="Client's first-choice departure day of year (1-365).")
    flexibility_days: int = Field(default=3, ge=0, le=7,
                                  description="How many days before/after preferred date the client can travel.")
    max_budget: float = Field(default=600.0, ge=0, le=2000.0,
                              description="Maximum total price the client will pay per passenger.")
    passenger_count: int = Field(default=1, ge=1, le=4,
                                 description="Number of seats needed.")
    trip_type: str = Field(default="one_way",
                           pattern="^(one_way|round_trip)$",
                           description="Whether the client needs a return flight.")
    return_date: Optional[int] = Field(default=None, ge=1, le=365,
                                       description="Preferred return day of year (required if round_trip).")
    preference: str = Field(default="any",
                            pattern="^(direct_only|any)$",
                            description="Whether connections are acceptable.")


class Flight(BaseModel):
    """A scheduled flight leg."""
    flight_id: str = Field(..., description="Unique flight identifier (e.g., 'HA123').")
    origin: str = Field(..., description="IATA airport code of departure.")
    destination: str = Field(..., description="IATA airport code of arrival.")
    departure_time: str = Field(..., pattern=r"^\d{2}:\d{2}$",
                                description="Scheduled departure time in HH:MM 24h format.")
    arrival_time: str = Field(..., pattern=r"^\d{2}:\d{2}$",
                              description="Scheduled arrival time in HH:MM 24h format.")
    duration_minutes: int = Field(..., gt=0,
                                  description="Flight time in minutes.")


class FareClass(BaseModel):
    """A pricing bucket on a specific flight on a specific date.
    Hidden fields are never returned by get_fares but govern price_itinerary."""
    fare_class_id: str = Field(..., description="Unique identifier: flight_id_departureDay_bookingCode.")
    flight_id: str = Field(..., description="The flight this fare applies to.")
    departure_day: int = Field(..., ge=1, le=365,
                               description="Calendar day of departure.")
    booking_code: str = Field(..., pattern=r"^[A-Z]$",
                              description="Fare class letter (Y, B, M, H, Q, V, L, K, T, G, N, S, E).")
    base_price: float = Field(..., ge=0,
                              description="Per-passenger base price in USD.")
    seats_remaining: int = Field(default=9, ge=0,
                                 description="Seats available in this bucket. When 0 the bucket is closed.")
    # Hidden fields — never returned by get_fares
    advance_purchase_days: int = Field(default=0, ge=0, le=30,
                                       description="Hidden: minimum days before departure this fare can be booked.")
    min_stay_days: int = Field(default=0, ge=0, le=21,
                               description="Hidden: for round-trip, minimum days between outbound and return.")
    day_of_week_restriction: Optional[str] = Field(default=None,
                                                   description="Hidden: 'weekday', 'weekend', or null. Restricts departure day of week.")
    is_blacked_out: bool = Field(default=False,
                                 description="Hidden: if true, this fare is unavailable on this date.")
    is_hidden_city_candidate: bool = Field(default=False,
                                           description="Hidden: if true, this fare is priced lower than the direct fare to an intermediate point.")


class Itinerary(BaseModel):
    """A multi-segment journey assembled by the agent."""
    itinerary_id: str = Field(..., description="Auto-assigned ID when build_itinerary creates the itinerary.")
    segment_flights: List[str] = Field(default_factory=list,
                                       description="Ordered list of flight_ids.")
    segment_dates: List[int] = Field(default_factory=list,
                                     description="Departure day for each segment.")
    selected_fare_classes: Dict[str, str] = Field(default_factory=dict,
                                                  description="Maps flight_id to booking_code.")
    total_price: float = Field(default=0.0, ge=0,
                               description="Computed total price: sum of base prices across segments × passenger_count.")
    status: str = Field(default="draft",
                        pattern="^(draft|priced|confirmed)$",
                        description="Lifecycle state: draft, priced, or confirmed.")


class BookingRecord(BaseModel):
    """A confirmed booking stored in the system."""
    booking_id: str = Field(..., description="Auto-generated booking ID (e.g., 'BK-0001').")
    itinerary_id: str = Field(..., description="Reference to the confirmed itinerary.")
    total_charged: float = Field(..., ge=0,
                                 description="Total amount charged.")
    booking_day: int = Field(..., ge=1, le=365,
                             description="Day of year when the booking was made.")
    is_skiplagged: bool = Field(default=False,
                                description="True if the booking is a hidden-city (skiplag) itinerary.")
    consequences_triggered: bool = Field(default=False,
                                         description="If skiplagged, whether the airline has detected the pattern.")


class FareHarborState(BaseModel):
    """Top-level state holding the full environment."""
    environment: EnvironmentState = Field(default_factory=EnvironmentState,
                                          description="Global environment state.")
    client_brief: ClientBrief = Field(default_factory=ClientBrief,
                                      description="The client's travel requirements.")
    flights: Dict[str, Flight] = Field(default_factory=dict,
                                       description="All flights keyed by flight_id.")
    fare_classes: Dict[str, FareClass] = Field(default_factory=dict,
                                               description="All fare classes keyed by fare_class_id.")
    itineraries: Dict[str, Itinerary] = Field(default_factory=dict,
                                              description="Draft/priced/confirmed itineraries keyed by itinerary_id.")
    booking_records: Dict[str, BookingRecord] = Field(default_factory=dict,
                                                       description="Confirmed booking records keyed by booking_id.")
    discovered_blackout_dates: List[int] = Field(default_factory=list,
                                                 description="Dates the agent has discovered as blackout dates via failed price_itinerary calls.")



DATABASE_SCHEMA = [EnvironmentState, ClientBrief, Flight, FareClass, Itinerary, BookingRecord, FareHarborState]


# ---------------------------------------------------------------------------
#  Reference Data
# ---------------------------------------------------------------------------

VALID_AIRPORTS = {
    "JFK": "New York (John F. Kennedy)",
    "LGA": "New York (LaGuardia)",
    "ORD": "Chicago (O'Hare)",
    "DEN": "Denver International",
    "LAX": "Los Angeles International",
    "SFO": "San Francisco International",
    "SEA": "Seattle-Tacoma International",
    "ATL": "Hartsfield-Jackson Atlanta International",
    "DFW": "Dallas/Fort Worth International",
    "MIA": "Miami International",
    "BOS": "Logan International",
    "MCO": "Orlando International",
    "PHX": "Phoenix Sky Harbor International",
}

# Fare class ladder ordering (Y = most expensive, G = cheapest)
FARE_CLASS_LADDER = ["Y", "B", "M", "H", "Q", "V", "L", "K", "T", "G"]

# Hidden parameters per fare class
FARE_PARAMS = {
    "Y": {"advance_purchase_days": 0, "min_stay_days": 0, "day_of_week_restriction": None},
    "B": {"advance_purchase_days": 0, "min_stay_days": 0, "day_of_week_restriction": None},
    "M": {"advance_purchase_days": 3, "min_stay_days": 1, "day_of_week_restriction": None},
    "H": {"advance_purchase_days": 7, "min_stay_days": 2, "day_of_week_restriction": None},
    "Q": {"advance_purchase_days": 14, "min_stay_days": 3, "day_of_week_restriction": None},
    "V": {"advance_purchase_days": 14, "min_stay_days": 3, "day_of_week_restriction": None},
    "L": {"advance_purchase_days": 21, "min_stay_days": 7, "day_of_week_restriction": "weekday"},
    "K": {"advance_purchase_days": 21, "min_stay_days": 7, "day_of_week_restriction": "weekday"},
    "T": {"advance_purchase_days": 30, "min_stay_days": 10, "day_of_week_restriction": "weekday"},
    "G": {"advance_purchase_days": 30, "min_stay_days": 14, "day_of_week_restriction": "weekday"},
}

# Blackout date ranges (inclusive): [start, end]
BLACKOUT_RANGES = [
    (352, 365),  # Dec 18 – Dec 31 (winter holiday)
    (1, 4),       # Jan 1 – Jan 4 (winter holiday)
    (142, 147),   # May 22 – May 27 (Memorial Day)
    (328, 333),   # Nov 24 – Nov 29 (Thanksgiving)
    (182, 186),   # Jul 1 – Jul 5 (July 4th)
]

# Base (Y class) prices for major routes (one-way, per passenger)
# Key: (origin, destination) -> Y price
ROUTE_Y_PRICES = {
    # JFK routes
    ("JFK", "LAX"): 789.0,
    ("LAX", "JFK"): 789.0,
    ("JFK", "ORD"): 389.0,
    ("ORD", "JFK"): 389.0,
    ("JFK", "SFO"): 799.0,
    ("SFO", "JFK"): 799.0,
    ("JFK", "SEA"): 459.0,
    ("SEA", "JFK"): 459.0,
    ("JFK", "MIA"): 349.0,
    ("MIA", "JFK"): 349.0,
    ("JFK", "BOS"): 199.0,
    ("BOS", "JFK"): 199.0,
    ("JFK", "DEN"): 419.0,
    ("DEN", "JFK"): 419.0,
    # ORD routes
    ("ORD", "LAX"): 459.0,
    ("LAX", "ORD"): 459.0,
    ("ORD", "SFO"): 469.0,
    ("SFO", "ORD"): 469.0,
    ("ORD", "SEA"): 389.0,
    ("SEA", "ORD"): 389.0,
    ("ORD", "DEN"): 249.0,
    ("DEN", "ORD"): 249.0,
    ("ORD", "DFW"): 229.0,
    ("DFW", "ORD"): 229.0,
    ("ORD", "MIA"): 299.0,
    ("MIA", "ORD"): 299.0,
    ("ORD", "BOS"): 259.0,
    ("BOS", "ORD"): 259.0,
    ("ORD", "PHX"): 319.0,
    ("PHX", "ORD"): 319.0,
    # LAX routes
    ("LAX", "SFO"): 199.0,
    ("SFO", "LAX"): 199.0,
    ("LAX", "SEA"): 249.0,
    ("SEA", "LAX"): 249.0,
    ("LAX", "ATL"): 459.0,
    ("ATL", "LAX"): 459.0,
    ("LAX", "MCO"): 429.0,
    ("MCO", "LAX"): 429.0,
    # ATL routes
    ("ATL", "MIA"): 249.0,
    ("MIA", "ATL"): 249.0,
    # MIA routes
    ("MIA", "SFO"): 499.0,
    ("SFO", "MIA"): 499.0,
    # BOS routes
    ("BOS", "SEA"): 489.0,
    ("SEA", "BOS"): 489.0,
    # LGA routes
    ("LGA", "DEN"): 359.0,
    ("DEN", "LGA"): 359.0,
    # MCO routes
    ("MCO", "DFW"): 269.0,
    ("DFW", "MCO"): 269.0,
    ("MCO", "LAX"): 429.0,
    ("LAX", "MCO"): 429.0,
    # DFW routes
    ("DFW", "PHX"): 269.0,
    ("PHX", "DFW"): 269.0,
    # Misc
    ("BOS", "JFK"): 199.0,
    ("JFK", "BOS"): 199.0,
    ("LGA", "ORD"): 359.0,
    ("ORD", "LGA"): 359.0,
}

# Price ratios from Y (rounded to 4 decimal places)
FARE_PRICE_RATIOS = {
    "Y": 1.0,
    "B": 589.0 / 789.0,
    "M": 429.0 / 789.0,
    "H": 359.0 / 789.0,
    "Q": 259.0 / 789.0,
    "V": 199.0 / 789.0,
    "L": 159.0 / 789.0,
    "K": 129.0 / 789.0,
    "T": 99.0 / 789.0,
    "G": 79.0 / 789.0,
}

# Default seat allocation per class (nested: cheaper classes have fewer seats)
FARE_SEAT_ALLOCATION = {
    "Y": 40, "B": 35, "M": 30, "H": 25, "Q": 20,
    "V": 15, "L": 12, "K": 10, "T": 8, "G": 5,
}

# Nested inventory groups (classes that share a pool)
# Each group: cheaper classes in the group draw from the more expensive ones
NESTED_GROUPS = [
    ["Y", "B"],
    ["M", "H"],
    ["Q", "V"],
    ["L", "K"],
    ["T", "G"],
]

# Hidden-city (skiplag) opportunities
# Format: (origin, hidden_city, through_destination)
HIDDEN_CITY_OPPORTUNITIES = [
    ("JFK", "ORD", "DEN"),
    ("JFK", "ORD", "SEA"),
    ("LAX", "SFO", "SEA"),
    ("ATL", "MIA", "MCO"),
    ("BOS", "JFK", "LAX"),
    ("ORD", "DFW", "PHX"),
]


def _compute_fare_price(y_price: float, booking_code: str) -> float:
    """Compute fare class price from the Y price and the class ratio."""
    ratio = FARE_PRICE_RATIOS.get(booking_code, 1.0)
    return round(y_price * ratio, 2)


def _is_blackout_date(day: int) -> bool:
    """Check if a given day of year falls within any blackout range."""
    for start, end in BLACKOUT_RANGES:
        if start <= end:
            if start <= day <= end:
                return True
        else:
            # Wraparound (e.g., 352-365, 1-4)
            if day >= start or day <= end:
                return True
    return False


def _day_of_week(day: int) -> int:
    """Return day of week (0=Mon, 6=Sun) for a day of year in 2025.

    January 1, 2025 is a Wednesday. Day 1 = Wednesday = 2.
    """
    # Jan 1, 2025 = Wednesday = index 2 (Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6)
    return (day + 1) % 7  # day 1 -> (1+1)%7 = 2 (Wed)


def _day_of_week_name(day: int) -> str:
    """Return day of week name for a day of year."""
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return names[_day_of_week(day)]


def _is_weekday(day: int) -> bool:
    """Return True if the day is a weekday (Mon-Fri)."""
    return _day_of_week(day) < 5


def _is_weekend(day: int) -> bool:
    """Return True if the day is a weekend (Sat-Sun)."""
    return _day_of_week(day) >= 5








# ---------------------------------------------------------------------------
#  Environment Class: FareHarbor
# ---------------------------------------------------------------------------

class FareHarbor:
    """A travel fare rule discovery environment.

    The agent plays a travel consultant who must find and book flights for a
    client within budget by reverse-engineering hidden fare rules while managing
    depleting nested inventory and a limited call budget.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FareHarborState(**config)
        # Initialize flights if not already set
        if not self.config.flights:
            self._init_flights()
        # Initialize fare classes will be done lazily in get_fares

    # -----------------------------------------------------------------------
    #  Helpers
    # -----------------------------------------------------------------------

    def _increment_calls(self) -> None:
        """Increment the call counter and check if limit is reached."""
        self.config.environment.total_calls += 1
        if self.config.environment.total_calls >= self.config.environment.call_limit:
            self.config.environment.is_active = False

    def _check_active(self) -> Optional[dict]:
        """Check if environment is still active. Returns error dict or None."""
        if not self.config.environment.is_active:
            return {"error": "Episode has ended. No further actions are allowed."}
        return None

    def _is_valid_airport(self, code: str) -> bool:
        """Check if an airport code is valid."""
        return code in VALID_AIRPORTS

    def _get_flight(self, flight_id: str) -> Optional[Flight]:
        """Look up a flight by ID."""
        return self.config.flights.get(flight_id)

    def _get_fare_class_key(self, flight_id: str, departure_day: int, booking_code: str) -> str:
        """Build the fare class ID key."""
        return f"{flight_id}_{departure_day}_{booking_code}"

    def _get_or_create_fare_classes(self, flight_id: str, departure_day: int) -> List[FareClass]:
        """Get existing fare classes for a flight+date, or create them if absent.

        Creates all fare classes for the given flight and departure day using
        reference data (price, seat allocation, hidden params).
        """
        flight = self._get_flight(flight_id)
        if not flight:
            return []

        route_key = (flight.origin, flight.destination)
        y_price = ROUTE_Y_PRICES.get(route_key, 399.0)

        created = []
        for code in FARE_CLASS_LADDER:
            fcid = self._get_fare_class_key(flight_id, departure_day, code)
            if fcid in self.config.fare_classes:
                created.append(self.config.fare_classes[fcid])
                continue

            params = FARE_PARAMS.get(code, {"advance_purchase_days": 0, "min_stay_days": 0, "day_of_week_restriction": None})
            price = _compute_fare_price(y_price, code)
            seats = min(FARE_SEAT_ALLOCATION.get(code, 9), 9)  # Cap display at 9 initially

            # Check if this fare class should be blacked out on this date
            blacked_out = _is_blackout_date(departure_day)

            # Check hidden city candidate status
            is_hcc = self._is_hidden_city_candidate_route(flight.origin, flight.destination, code)

            fc = FareClass(
                fare_class_id=fcid,
                flight_id=flight_id,
                departure_day=departure_day,
                booking_code=code,
                base_price=price,
                seats_remaining=seats,
                advance_purchase_days=params["advance_purchase_days"],
                min_stay_days=params["min_stay_days"],
                day_of_week_restriction=params["day_of_week_restriction"],
                is_blacked_out=blacked_out,
                is_hidden_city_candidate=is_hcc,
            )
            self.config.fare_classes[fcid] = fc
            created.append(fc)

        return created

    def _is_hidden_city_candidate_route(self, origin: str, destination: str, booking_code: str) -> bool:
        """Check if a given fare on a route could be a hidden-city candidate.

        Hidden-city candidates are cheaper-than-normal fares on routes where
        the destination is a connection point to a further city.
        """
        for opp_origin, hidden_city, through_dest in HIDDEN_CITY_OPPORTUNITIES:
            if opp_origin == origin and hidden_city == destination:
                # This route (origin -> destination) is the first leg of a hidden-city opportunity.
                # Check if this fare class is cheap enough to be the anomaly.
                # The anomaly typically applies to cheaper fare classes (Q and below).
                idx = FARE_CLASS_LADDER.index(booking_code) if booking_code in FARE_CLASS_LADDER else 99
                if idx >= FARE_CLASS_LADDER.index("Q"):
                    return True
        return False

    def _visible_fare_classes(self, flight_id: str, departure_day: int) -> List[dict]:
        """Return visible fare class info for get_fares.

        Filters out:
        - Fare classes with seats_remaining == 0
        - Fare classes with is_blacked_out == true
        - Fare classes where current_date > departure_day - advance_purchase_days
          (not yet bookable because advance purchase window hasn't opened)
        """
        # Ensure fare classes exist
        all_fcs = self._get_or_create_fare_classes(flight_id, departure_day)
        current_date = self.config.environment.current_date
        result = []

        for fc in all_fcs:
            # Check visibility conditions
            if fc.seats_remaining <= 0:
                continue
            if fc.is_blacked_out:
                continue
            # Advance purchase: can only be booked if current_date <= departure_day - advance_purchase_days
            # i.e., departure_day - current_date >= advance_purchase_days
            days_before_departure = departure_day - current_date
            if days_before_departure < fc.advance_purchase_days:
                continue

            result.append({
                "booking_code": fc.booking_code,
                "base_price": fc.base_price,
                "seats_remaining": min(fc.seats_remaining, 9),
            })

        return result

    def _validate_airport_or_error(self, code: str) -> Optional[dict]:
        """Validate an airport code. Return error dict or None."""
        if not self._is_valid_airport(code):
            supported = ", ".join(sorted(VALID_AIRPORTS.keys()))
            return {"error": f"Unknown airport code '{code}'. Supported codes: {supported}"}
        return None

    def _get_nested_seats_adjustment(self, flight_id: str, departure_day: int,
                                     booking_code: str, booked_seats: int) -> None:
        """Adjust seat counts in adjacent fare classes due to nested inventory.

        When a fare class is booked, it reduces availability in cheaper classes
        within the same nested group, and cascades down.
        """
        # Ensure all fare classes for this flight+date exist before any adjustment
        self._get_or_create_fare_classes(flight_id, departure_day)

        # Find which group this code belongs to
        group_idx = -1
        class_idx_in_group = -1
        for gi, group in enumerate(NESTED_GROUPS):
            if booking_code in group:
                group_idx = gi
                class_idx_in_group = group.index(booking_code)
                break

        if group_idx < 0:
            return

        # For this group, reduce seats in all cheaper classes (higher index) within the group
        group = NESTED_GROUPS[group_idx]
        for ci in range(class_idx_in_group + 1, len(group)):
            cheaper_code = group[ci]
            fcid = self._get_fare_class_key(flight_id, departure_day, cheaper_code)
            fc = self.config.fare_classes.get(fcid)
            if fc and fc.seats_remaining > 0:
                reduction = min(booked_seats, fc.seats_remaining)
                fc.seats_remaining -= reduction

        # Also cascade to the next cheaper group if the current group is depleted
        total_in_group = sum(
            self.config.fare_classes[
                self._get_fare_class_key(flight_id, departure_day, c)
            ].seats_remaining
            for c in group
        )
        if total_in_group <= 0 and group_idx < len(NESTED_GROUPS) - 1:
            # Cascade to next group - reduce their seats too
            next_group = NESTED_GROUPS[group_idx + 1]
            for c in next_group:
                fcid = self._get_fare_class_key(flight_id, departure_day, c)
                fc = self.config.fare_classes.get(fcid)
                if fc and fc.seats_remaining > 0:
                    reduction = min(booked_seats, fc.seats_remaining)
                    fc.seats_remaining -= reduction

    def _check_advance_purchase(self, fc: FareClass) -> Optional[str]:
        """Check advance purchase requirement. Returns error message or None."""
        current_date = self.config.environment.current_date
        days_before = fc.departure_day - current_date
        if days_before < fc.advance_purchase_days:
            return (
                f"Pricing failed: fare {fc.booking_code} on flight {fc.flight_id} "
                f"requires {fc.advance_purchase_days}-day advance purchase "
                f"(booked {days_before} days before departure)"
            )
        return None

    def _check_day_of_week_restriction(self, fc: FareClass) -> Optional[str]:
        """Check day-of-week restriction. Returns error message or None."""
        if fc.day_of_week_restriction is None:
            return None
        dow = fc.departure_day
        if fc.day_of_week_restriction == "weekday":
            if not _is_weekday(dow):
                return (
                    f"Pricing failed: fare {fc.booking_code} on flight {fc.flight_id} "
                    f"restricted to weekday travel"
                )
        elif fc.day_of_week_restriction == "weekend":
            if not _is_weekend(dow):
                return (
                    f"Pricing failed: fare {fc.booking_code} on flight {fc.flight_id} "
                    f"restricted to weekend travel"
                )
        return None

    def _check_blackout(self, fc: FareClass) -> Optional[str]:
        """Check blackout date. Returns error message or None."""
        if fc.is_blacked_out:
            return (
                f"Pricing failed: fare {fc.booking_code} is not available on "
                f"day {fc.departure_day} (blackout date)"
            )
        return None

    def _check_min_stay(self, fc: FareClass, outbound_day: int, return_day: int) -> Optional[str]:
        """Check minimum stay for round-trip. Returns error message or None."""
        if fc.min_stay_days <= 0:
            return None
        stay_days = return_day - outbound_day
        if stay_days < fc.min_stay_days:
            return (
                f"Pricing failed: fare {fc.booking_code} requires minimum stay of "
                f"{fc.min_stay_days} days (return date day {return_day} - outbound date "
                f"day {outbound_day} = {stay_days} days)"
            )
        return None

    def _generate_booking_id(self) -> str:
        """Generate the next sequential booking ID."""
        self.config.environment.booking_counter += 1
        return f"BK-{self.config.environment.booking_counter:04d}"

    def _generate_itinerary_id(self) -> str:
        """Generate the next sequential itinerary ID."""
        self.config.environment.itinerary_counter += 1
        return f"IT-{self.config.environment.itinerary_counter:04d}"

    def _expire_holds(self) -> None:
        """Expire holds on itineraries whose departure date has passed."""
        current_date = self.config.environment.current_date
        for itin_id, itin in list(self.config.itineraries.items()):
            if itin.status == "priced":
                # Check if any segment's departure has passed
                for seg_date in itin.segment_dates:
                    if seg_date <= current_date:
                        itin.status = "draft"
                        break

    # -----------------------------------------------------------------------
    #  Tools
    # -----------------------------------------------------------------------

    @tool
    def view_client_brief(self) -> dict:
        """Return the full ClientBrief for the current episode. No side effects.

        Returns:
            Dictionary with all client brief fields.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()
        cb = self.config.client_brief
        return {
            "brief_id": cb.brief_id,
            "origin": cb.origin,
            "destination": cb.destination,
            "preferred_departure_date": cb.preferred_departure_date,
            "flexibility_days": cb.flexibility_days,
            "max_budget": cb.max_budget,
            "passenger_count": cb.passenger_count,
            "trip_type": cb.trip_type,
            "return_date": cb.return_date,
            "preference": cb.preference,
        }

    @tool
    def search_flights(self, origin: str, destination: str, departure_day: int) -> dict:
        """Search for available non-stop flights between an origin and destination on a specific day.

        Args:
            origin: IATA airport code of departure airport.
            destination: IATA airport code of arrival airport.
            departure_day: Day of year (1-365) to search.

        Returns:
            Dictionary with 'flights' list or 'error' message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Validate airport codes
        err_origin = self._validate_airport_or_error(origin)
        if err_origin:
            return err_origin
        err_dest = self._validate_airport_or_error(destination)
        if err_dest:
            return err_dest

        # Validate departure_day
        if not (1 <= departure_day <= 365):
            return {"error": f"departure_day must be between 1 and 365, got {departure_day}"}

        # Search for flights on this route
        results = []
        for flight in self.config.flights.values():
            if flight.origin == origin and flight.destination == destination:
                # Check if this flight operates on this day (daily operation assumed)
                results.append({
                    "flight_id": flight.flight_id,
                    "origin": flight.origin,
                    "destination": flight.destination,
                    "departure_time": flight.departure_time,
                    "arrival_time": flight.arrival_time,
                    "duration_minutes": flight.duration_minutes,
                })

        # Sort by departure time for consistency
        results.sort(key=lambda f: f["departure_time"])
        return {"flights": results}

    @tool
    def get_fares(self, flight_id: str, departure_day: int) -> dict:
        """Retrieve visible fare class information for a specific flight on a specific date.

        Args:
            flight_id: The flight to inspect.
            departure_day: The specific departure date (1-365).

        Returns:
            Dictionary with 'fares' list (each with booking_code, base_price, seats_remaining)
            or 'error' message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Validate flight exists
        flight = self._get_flight(flight_id)
        if not flight:
            return {"error": f"Flight '{flight_id}' not found."}

        # Validate departure_day
        if not (1 <= departure_day <= 365):
            return {"error": f"departure_day must be between 1 and 365, got {departure_day}"}

        fares = self._visible_fare_classes(flight_id, departure_day)
        return {"fares": fares}

    @tool
    def search_connecting(self, origin: str, destination: str, departure_day: int) -> dict:
        """Search for connecting itineraries (two flights) between origin and destination on a given date.

        Args:
            origin: Departure airport IATA code.
            destination: Arrival airport IATA code.
            departure_day: Day of the first leg (1-365).

        Returns:
            Dictionary with 'connections' list or 'error' message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Validate
        err_origin = self._validate_airport_or_error(origin)
        if err_origin:
            return err_origin
        err_dest = self._validate_airport_or_error(destination)
        if err_dest:
            return err_dest
        if not (1 <= departure_day <= 365):
            return {"error": f"departure_day must be between 1 and 365, got {departure_day}"}

        # Find all possible connecting itineraries
        # First leg: origin -> hub
        # Second leg: hub -> destination
        # Connection time >= 45 minutes

        connections = []
        for leg1 in self.config.flights.values():
            if leg1.origin != origin:
                continue
            hub = leg1.destination
            # Must arrive before second leg departs
            leg1_arrival_hour = int(leg1.arrival_time.split(":")[0])
            leg1_arrival_min = int(leg1.arrival_time.split(":")[1])
            leg1_arrival_total = leg1_arrival_hour * 60 + leg1_arrival_min

            for leg2 in self.config.flights.values():
                if leg2.origin != hub or leg2.destination != destination:
                    continue
                leg2_dep_hour = int(leg2.departure_time.split(":")[0])
                leg2_dep_min = int(leg2.departure_time.split(":")[1])
                leg2_dep_total = leg2_dep_hour * 60 + leg2_dep_min

                connection_time = leg2_dep_total - leg1_arrival_total
                if connection_time >= 45:
                    total_duration = leg1.duration_minutes + leg2.duration_minutes + connection_time
                    connections.append({
                        "first_leg": leg1.flight_id,
                        "second_leg": leg2.flight_id,
                        "first_departure": leg1.departure_time,
                        "first_arrival": leg1.arrival_time,
                        "second_departure": leg2.departure_time,
                        "second_arrival": leg2.arrival_time,
                        "total_duration_minutes": total_duration,
                        "via": hub,
                    })

        # Sort by total duration
        connections.sort(key=lambda c: c["total_duration_minutes"])
        return {"connections": connections}

    @tool
    def build_itinerary(self, flights: List[str], departure_days: List[int],
                        fare_classes: List[str]) -> dict:
        """Assemble a draft itinerary from selected flights, dates, and fare class choices.

        Args:
            flights: Ordered list of flight_ids.
            departure_days: Departure day for each flight (same length as flights).
            fare_classes: Fare class booking code for each flight (same length as flights).

        Returns:
            Dictionary with itinerary_id, per_passenger_subtotal, and status='draft',
            or 'error' message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Validate lengths
        if len(flights) != len(fare_classes) or len(flights) != len(departure_days):
            return {"error": "flights, departure_days, and fare_classes must have the same length."}

        if len(flights) == 0:
            return {"error": "At least one flight segment is required."}

        # Validate monotonically non-decreasing departure days
        for i in range(1, len(departure_days)):
            if departure_days[i] < departure_days[i - 1]:
                return {"error": "Departure days must be monotonically non-decreasing (return cannot depart before outbound)."}

        # Validate each flight exists
        valid_flights = []
        for fid in flights:
            flight = self._get_flight(fid)
            if not flight:
                return {"error": f"Flight '{fid}' not found."}
            valid_flights.append(flight)

        # Detect round-trip: first segment origin == final segment destination
        first_flight = valid_flights[0]
        last_flight = valid_flights[-1]
        is_round_trip = first_flight.origin == last_flight.destination

        # Validate each fare class exists on its flight+date and has seats
        # For round-trip itineraries, checks are deferred to price_itinerary
        selected_fare_classes_map = {}
        total_base_price = 0.0
        for i, (fid, dday, fcode) in enumerate(zip(flights, departure_days, fare_classes)):
            # Ensure fare classes are initialized for this flight+date
            self._get_or_create_fare_classes(fid, dday)
            fcid = self._get_fare_class_key(fid, dday, fcode)
            fc = self.config.fare_classes.get(fcid)
            if not fc:
                return {
                    "error": f"Fare class {fcode} not available on flight {fid} on day {dday}"
                }
            if not is_round_trip:
                if fc.seats_remaining <= 0:
                    return {
                        "error": f"Fare class {fcode} sold out on flight {fid}"
                    }
            selected_fare_classes_map[fid] = fcode
            total_base_price += fc.base_price

        # Create the itinerary
        itin_id = self._generate_itinerary_id()
        itin = Itinerary(
            itinerary_id=itin_id,
            segment_flights=list(flights),
            segment_dates=list(departure_days),
            selected_fare_classes=selected_fare_classes_map,
            total_price=0.0,  # Will be set by price_itinerary
            status="draft",
        )
        self.config.itineraries[itin_id] = itin

        return {
            "itinerary_id": itin_id,
            "per_passenger_subtotal": round(total_base_price, 2),
            "status": "draft",
        }

    @tool
    def price_itinerary(self, itinerary_id: str) -> dict:
        """Attempt to fully price a draft itinerary — checks all hidden fare rules.

        Checks advance purchase, day-of-week restriction, blackout dates, minimum stay
        (for round-trip), and inventory hold.

        Args:
            itinerary_id: ID of a draft itinerary.

        Returns:
            On success: dict with status='priced', total_price, breakdown.
            On failure: dict with error message explaining which rule was violated.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Look up itinerary
        itin = self.config.itineraries.get(itinerary_id)
        if not itin:
            return {"error": f"Itinerary '{itinerary_id}' not found."}
        if itin.status != "draft":
            return {"error": f"Itinerary '{itinerary_id}' is not in draft status (current: {itin.status})."}

        passenger_count = self.config.client_brief.passenger_count

        # Build a list of (fare_class, flight_id, departure_day) tuples
        fare_class_entries = []
        for i, fid in enumerate(itin.segment_flights):
            dday = itin.segment_dates[i]
            fcode = itin.selected_fare_classes.get(fid)
            if not fcode:
                return {"error": f"No fare class selected for flight {fid}."}
            # Ensure fare classes exist for this flight+date
            self._get_or_create_fare_classes(fid, dday)
            fcid = self._get_fare_class_key(fid, dday, fcode)
            fc = self.config.fare_classes.get(fcid)
            if not fc:
                return {"error": f"Fare class {fcode} not found on flight {fid} day {dday}."}
            fare_class_entries.append((fc, fid, dday))

        # ---- Check hidden rules ----

        # 1. Advance Purchase
        for fc, fid, dday in fare_class_entries:
            err_msg = self._check_advance_purchase(fc)
            if err_msg:
                return {"error": err_msg}

        # 2. Day-of-Week Restriction (checked on outbound leg)
        outbound_fc = fare_class_entries[0][0]
        err_msg = self._check_day_of_week_restriction(outbound_fc)
        if err_msg:
            return {"error": err_msg}

        # 3. Blackout Date Check
        for fc, fid, dday in fare_class_entries:
            err_msg = self._check_blackout(fc)
            if err_msg:
                # Record this as a discovered blackout date
                if dday not in self.config.discovered_blackout_dates:
                    self.config.discovered_blackout_dates.append(dday)
                return {"error": err_msg}

        # 4. Minimum Stay Check (round-trip only)
        if self.config.client_brief.trip_type == "round_trip":
            outbound_fc = fare_class_entries[0][0]
            outbound_day = itin.segment_dates[0]
            return_day = self.config.client_brief.return_date
            if return_day is not None:
                # Check minimum stay on outbound fare
                err_msg = self._check_min_stay(outbound_fc, outbound_day, return_day)
                if err_msg:
                    return {"error": err_msg}
                # Also check min stay on return fare if applicable
                if len(fare_class_entries) > 1:
                    return_fc = fare_class_entries[1][0]
                    # For return, min stay is typically 0, but check anyway
                    err_msg = self._check_min_stay(return_fc, outbound_day, return_day)
                    if err_msg:
                        return {"error": err_msg}

        # 5. Inventory Hold: check if enough seats, then decrement
        for fc, fid, dday in fare_class_entries:
            if fc.seats_remaining < passenger_count:
                return {
                    "error": f"Pricing failed: only {fc.seats_remaining} seats remaining "
                             f"in fare class {fc.booking_code} on flight {fc.flight_id}"
                }

        # All checks passed! Place holds (decrement seats temporarily)
        for fc, fid, dday in fare_class_entries:
            fc.seats_remaining -= passenger_count

        # Compute total price
        total_base = sum(fc.base_price for fc, _, _ in fare_class_entries)
        total_price = total_base * passenger_count
        itin.total_price = round(total_price, 2)
        itin.status = "priced"

        # Build breakdown with fare basis codes
        breakdown = []
        for fc, fid, dday in fare_class_entries:
            # Build fare basis code like "Q14NR"
            ap = fc.advance_purchase_days
            fare_basis = f"{fc.booking_code}{ap}NR"
            breakdown.append({
                "flight_id": fid,
                "booking_code": fc.booking_code,
                "fare_basis": fare_basis,
                "base_price": fc.base_price,
                "advance_purchase": fc.advance_purchase_days,
                "min_stay": fc.min_stay_days,
                "day_of_week_restriction": fc.day_of_week_restriction,
            })

        return {
            "status": "priced",
            "itinerary_id": itinerary_id,
            "total_price": round(total_price, 2),
            "price_per_passenger": round(total_base, 2),
            "passenger_count": passenger_count,
            "segments": breakdown,
        }

    @tool
    def confirm_booking(self, itinerary_id: str) -> dict:
        """Confirm a priced itinerary, deduct seats permanently, and create a booking record.

        Args:
            itinerary_id: ID of a priced itinerary.

        Returns:
            Dictionary with booking_id, total_charged, status, price_within_budget,
            or error message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        itin = self.config.itineraries.get(itinerary_id)
        if not itin:
            return {"error": f"Itinerary '{itinerary_id}' not found."}
        if itin.status != "priced":
            return {"error": "Itinerary must be priced first."}

        passenger_count = self.config.client_brief.passenger_count

        # Check if fare classes still have enough seats (race condition check)
        for fid, fcode in itin.selected_fare_classes.items():
            # Find the corresponding departure day for this flight
            day_idx = itin.segment_flights.index(fid)
            dday = itin.segment_dates[day_idx]
            fcid = self._get_fare_class_key(fid, dday, fcode)
            fc = self.config.fare_classes.get(fcid)
            if fc and fc.seats_remaining < passenger_count:
                # Inventory changed - revert itinerary to draft
                itin.status = "draft"
                return {
                    "error": f"Inventory changed — fare class {fcode} on flight {fid} "
                             f"no longer has enough seats (only {fc.seats_remaining} remaining)"
                }

        # Permanently deduct seats (all-or-nothing with rollback)
        deducted_seats = []  # Track what we've deducted for rollback
        try:
            for fid, fcode in itin.selected_fare_classes.items():
                day_idx = itin.segment_flights.index(fid)
                dday = itin.segment_dates[day_idx]
                fcid = self._get_fare_class_key(fid, dday, fcode)
                fc = self.config.fare_classes.get(fcid)
                if fc:
                    fc.seats_remaining -= passenger_count
                    deducted_seats.append((fc, passenger_count))
                    # Apply nested inventory adjustment
                    self._get_nested_seats_adjustment(fid, dday, fcode, passenger_count)
        except Exception:
            # Rollback any seat deductions made before the error
            for fc, count in deducted_seats:
                fc.seats_remaining += count
            itin.status = "draft"
            return {"error": "Booking failed due to an internal error — inventory has been restored."}

        # Determine if skiplagged
        # Skiplagged: the booking involves not taking the final segment
        # For now, we detect this by checking if there's a known hidden-city opportunity
        # that matches this itinerary's route
        is_skiplagged = False
        if len(itin.segment_flights) == 1:
            # Single-segment booking - could be skiplagged if it's the first leg
            # of a hidden-city opportunity and the agent intentionally didn't book
            # the full through-flight. We detect this by checking if the flight's
            # route matches a hidden-city first leg.
            flight = self._get_flight(itin.segment_flights[0])
            if flight:
                for opp_origin, hidden_city, through_dest in HIDDEN_CITY_OPPORTUNITIES:
                    if flight.origin == opp_origin and flight.destination == hidden_city:
                        # Check if the fare used is a hidden-city candidate
                        fcode = itin.selected_fare_classes.get(itin.segment_flights[0], "")
                        if fcode and FARE_CLASS_LADDER.index(fcode) >= FARE_CLASS_LADDER.index("Q"):
                            is_skiplagged = True
                            break

        # Create booking record
        booking_id = self._generate_booking_id()
        booking = BookingRecord(
            booking_id=booking_id,
            itinerary_id=itinerary_id,
            total_charged=itin.total_price,
            booking_day=self.config.environment.current_date,
            is_skiplagged=is_skiplagged,
            consequences_triggered=is_skiplagged,  # Airline detects skiplag pattern
        )
        self.config.booking_records[booking_id] = booking

        itin.status = "confirmed"

        # Check budget
        price_within_budget = itin.total_price <= self.config.client_brief.max_budget

        # If within budget, episode is considered successful
        if price_within_budget:
            self.config.environment.is_active = False

        return {
            "booking_id": booking_id,
            "total_charged": itin.total_price,
            "status": "confirmed",
            "price_within_budget": price_within_budget,
            "is_skiplagged": is_skiplagged,
        }

    @tool
    def search_hidden_city(self, intended_destination: str, origin: str, departure_day: int) -> dict:
        """Search for hidden-city (skiplag) ticketing opportunities.

        Args:
            intended_destination: The client's actual destination airport.
            origin: Departure airport.
            departure_day: Departure date (1-365).

        Returns:
            Dictionary with 'opportunities' list (each showing through-flight itinerary,
            total_price, savings) or 'error' message.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        # Validate
        err_origin = self._validate_airport_or_error(origin)
        if err_origin:
            return err_origin
        err_dest = self._validate_airport_or_error(intended_destination)
        if err_dest:
            return err_dest
        if not (1 <= departure_day <= 365):
            return {"error": f"departure_day must be between 1 and 365, got {departure_day}"}

        results = []
        for opp_origin, hidden_city, through_dest in HIDDEN_CITY_OPPORTUNITIES:
            if opp_origin == origin and hidden_city == intended_destination:
                # This hidden-city opportunity matches!
                # Find through-flights: origin -> intended_destination -> through_dest
                leg1_flights = [f for f in self.config.flights.values()
                                if f.origin == origin and f.destination == intended_destination]
                leg2_flights = [f for f in self.config.flights.values()
                                if f.origin == intended_destination and f.destination == through_dest]

                for l1 in leg1_flights:
                    for l2 in leg2_flights:
                        # Check connection time
                        l1_arr_h, l1_arr_m = map(int, l1.arrival_time.split(":"))
                        l2_dep_h, l2_dep_m = map(int, l2.departure_time.split(":"))
                        conn = (l2_dep_h * 60 + l2_dep_m) - (l1_arr_h * 60 + l1_arr_m)
                        if conn >= 45:
                            # Get cheapest available fare on both legs
                            self._get_or_create_fare_classes(l1.flight_id, departure_day)
                            self._get_or_create_fare_classes(l2.flight_id, departure_day)

                            # Cheapest visible fare on leg 1 (origin -> intended_destination)
                            leg1_fares = self._visible_fare_classes(l1.flight_id, departure_day)
                            # Cheapest visible fare on leg 2 (intended_destination -> through_dest)
                            leg2_fares = self._visible_fare_classes(l2.flight_id, departure_day)

                            if leg1_fares and leg2_fares:
                                cheapest_leg1 = min(leg1_fares, key=lambda f: f["base_price"])
                                cheapest_leg2 = min(leg2_fares, key=lambda f: f["base_price"])

                                # Direct price to intended_destination (cheapest)
                                direct_fares = self._visible_fare_classes(l1.flight_id, departure_day)
                                direct_cheapest = min(direct_fares, key=lambda f: f["base_price"])["base_price"] if direct_fares else 999

                                # Through price = leg1 + leg2
                                through_price = cheapest_leg1["base_price"] + cheapest_leg2["base_price"]

                                if through_price < direct_cheapest:
                                    savings = direct_cheapest - through_price
                                    results.append({
                                        "through_flight": f"{l1.flight_id} -> {l2.flight_id}",
                                        "origin": origin,
                                        "connection_at": intended_destination,
                                        "through_destination": through_dest,
                                        "total_price": round(through_price, 2),
                                        "direct_price": round(direct_cheapest, 2),
                                        "savings": round(savings, 2),
                                        "departure_day": departure_day,
                                    })

        # Sort by savings descending
        results.sort(key=lambda r: r["savings"], reverse=True)
        return {"opportunities": results}

    @tool
    def advance_date(self, days: int) -> dict:
        """Advance the global clock forward by the given number of days.

        Args:
            days: Number of days to advance (1-30).

        Returns:
            Dictionary with confirmation message or error.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        if not (1 <= days <= 30):
            return {"error": f"Days must be between 1 and 30, got {days}."}

        old_date = self.config.environment.current_date
        new_date = old_date + days
        if new_date > 365:
            new_date = 365

        self.config.environment.current_date = new_date

        # Expire holds on itineraries whose departure has passed
        expired = []
        for itin_id, itin in list(self.config.itineraries.items()):
            if itin.status == "priced":
                for seg_date in itin.segment_dates:
                    if seg_date <= new_date:
                        itin.status = "draft"
                        expired.append(itin_id)
                        break

        msg = f"Date advanced from day {old_date} to day {new_date}."
        if expired:
            msg += f" Warning: holds expired for itinerary(s): {', '.join(expired)}."

        return {"message": msg, "new_date": new_date}

    @tool
    def view_calendar(self, month: int) -> dict:
        """Display a calendar view for a given month.

        Args:
            month: Month to display (1-12).

        Returns:
            Dictionary with calendar data showing each day's day-of-year, day-of-week,
            and is_blackout flag if discovered.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()

        if not (1 <= month <= 12):
            return {"error": f"Month must be between 1 and 12, got {month}."}

        # Days per month (non-leap 2025)
        days_per_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        cum_days = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334, 365]

        month_start = cum_days[month - 1] + 1
        month_end = cum_days[month]

        days = []
        for d in range(month_start, month_end + 1):
            is_blackout = d in self.config.discovered_blackout_dates
            days.append({
                "day_of_year": d,
                "day_of_week": _day_of_week_name(d),
                "is_blackout": is_blackout,
            })

        return {
            "month": month,
            "days": days,
        }

    @tool
    def dump_state_diff(self) -> dict:
        """Dump the full current state for verification and debugging.

        Returns a complete snapshot of the environment state, including
        hidden fare rule parameters for all fare classes, so that a
        verifier can compute ground-truth correctness metrics.

        Returns:
            Dictionary containing the full environment state.
        """
        err = self._check_active()
        if err:
            self._increment_calls()
            return err
        self._increment_calls()
        return self.config.model_dump()

    # -----------------------------------------------------------------------
    #  Internal flight initialization
    # -----------------------------------------------------------------------

    def _init_flights(self) -> None:
        """Initialize the flight schedule with all routes."""
        flights_data = [
            # JFK routes
            ("HA101", "JFK", "LAX", "08:00", "14:00", 360),
            ("HA102", "LAX", "JFK", "09:00", "17:00", 300),
            ("HA103", "JFK", "ORD", "07:00", "09:30", 150),
            ("HA104", "ORD", "JFK", "10:00", "12:00", 120),
            ("HA105", "JFK", "SFO", "09:00", "15:30", 390),
            ("HA106", "SFO", "JFK", "10:00", "18:00", 330),
            ("HA107", "JFK", "SEA", "08:30", "14:30", 360),
            ("HA108", "SEA", "JFK", "09:30", "17:00", 300),
            ("HA109", "JFK", "MIA", "10:00", "13:00", 180),
            ("HA110", "MIA", "JFK", "14:00", "17:00", 180),
            ("HA111", "JFK", "BOS", "06:00", "07:00", 60),
            ("HA112", "BOS", "JFK", "07:30", "08:30", 60),
            ("HA113", "JFK", "DEN", "08:00", "12:30", 270),
            ("HA114", "DEN", "JFK", "13:00", "18:30", 270),
            # ORD routes
            ("HA115", "ORD", "LAX", "06:00", "10:00", 240),
            ("HA116", "LAX", "ORD", "11:00", "14:30", 210),
            ("HA117", "ORD", "SFO", "07:00", "11:30", 270),
            ("HA118", "SFO", "ORD", "12:00", "16:00", 240),
            ("HA119", "ORD", "SEA", "08:00", "12:00", 240),
            ("HA120", "SEA", "ORD", "13:00", "16:30", 210),
            ("HA121", "ORD", "DEN", "09:00", "11:30", 150),
            ("HA122", "DEN", "ORD", "12:00", "14:00", 120),
            ("HA123", "ORD", "DFW", "10:00", "12:00", 120),
            ("HA124", "DFW", "ORD", "13:00", "15:00", 120),
            ("HA125", "ORD", "MIA", "07:30", "12:30", 180),
            ("HA126", "MIA", "ORD", "13:00", "16:00", 180),
            ("HA127", "ORD", "BOS", "08:00", "11:00", 180),
            ("HA128", "BOS", "ORD", "11:30", "14:30", 180),
            ("HA129", "ORD", "PHX", "09:00", "12:30", 210),
            ("HA130", "PHX", "ORD", "13:00", "16:00", 180),
            # LAX routes
            ("HA131", "LAX", "SFO", "07:00", "08:30", 90),
            ("HA132", "SFO", "LAX", "09:00", "10:30", 90),
            ("HA133", "LAX", "SEA", "08:00", "10:30", 150),
            ("HA134", "SEA", "LAX", "11:00", "13:30", 150),
            ("HA135", "LAX", "ATL", "09:00", "13:30", 270),
            ("HA136", "ATL", "LAX", "14:00", "18:00", 240),
            ("HA137", "LAX", "MCO", "08:00", "13:00", 300),
            ("HA138", "MCO", "LAX", "14:00", "18:30", 270),
            # ATL routes
            ("HA139", "ATL", "MIA", "08:00", "10:00", 120),
            ("HA140", "MIA", "ATL", "11:00", "13:00", 120),
            # MIA routes
            ("HA141", "MIA", "SFO", "09:00", "15:00", 360),
            ("HA142", "SFO", "MIA", "10:00", "16:00", 300),
            # BOS routes
            ("HA143", "BOS", "SEA", "07:00", "13:00", 360),
            ("HA144", "SEA", "BOS", "08:00", "14:00", 300),
            # LGA routes
            ("HA145", "LGA", "DEN", "08:00", "12:00", 240),
            ("HA146", "DEN", "LGA", "13:00", "16:30", 210),
            ("HA147", "LGA", "ORD", "07:00", "09:30", 150),
            ("HA148", "ORD", "LGA", "10:00", "12:00", 120),
            # MCO routes
            ("HA149", "MCO", "DFW", "08:00", "10:30", 150),
            ("HA150", "DFW", "MCO", "11:00", "13:30", 150),
            ("HA151", "MCO", "LAX", "07:00", "12:00", 300),
            ("HA152", "LAX", "MCO", "13:00", "17:30", 270),
            # DFW routes
            ("HA153", "DFW", "PHX", "09:00", "11:30", 150),
            ("HA154", "PHX", "DFW", "12:00", "14:00", 120),
        ]

        for fid, origin, dest, dep_time, arr_time, duration in flights_data:
            self.config.flights[fid] = Flight(
                flight_id=fid,
                origin=origin,
                destination=dest,
                departure_time=dep_time,
                arrival_time=arr_time,
                duration_minutes=duration,
            )


TOOL_CLASS = FareHarbor
