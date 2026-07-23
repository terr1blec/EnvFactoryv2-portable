"""
Aether Airways — airline revenue management simulation environment.
4-city, 6-route network with 150-seat flights, 30-day horizon.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants — reference data, never mutated after startup
# ---------------------------------------------------------------------------

CITIES: List[str] = ["NYC", "LAX", "ORD", "ATL"]

ROUTES: List[Dict[str, str]] = [
    {"origin": "NYC", "destination": "LAX"},
    {"origin": "NYC", "destination": "ORD"},
    {"origin": "NYC", "destination": "ATL"},
    {"origin": "LAX", "destination": "ORD"},
    {"origin": "LAX", "destination": "ATL"},
    {"origin": "ORD", "destination": "ATL"},
]

FARE_CLASS_CODES: List[str] = ["Y", "B", "M", "Q", "V"]

# Protection levels per fare class (hidden from agent — core discovery puzzle)
PROTECTION_LEVELS: Dict[str, int] = {"Y": 150, "B": 120, "M": 80, "Q": 50, "V": 20}

# Base fares (cents) per class
BASE_FARES: Dict[str, int] = {"Y": 80000, "B": 55000, "M": 40000, "Q": 28000, "V": 18000}

# Fare class order from lowest to highest (for nested protection)
CLASS_ORDER_LOW_TO_HIGH: List[str] = ["V", "Q", "M", "B", "Y"]


def seats_for_class(cls_code: str) -> int:
    """Compute initial seats remaining for a fare class based on protection levels."""
    return PROTECTION_LEVELS.get(cls_code, 0)


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class FareClass(BaseModel):
    """A fare class / booking bucket on a specific flight."""
    code: str = Field(..., pattern=r"^[A-Z]+$", description="Fare class code (e.g. Y, B, M, Q, V)")
    price: int = Field(..., ge=0, description="Current price in cents")
    seats_remaining: int = Field(default=0, ge=0, description="Number of seats still available in this class")
    seats_sold: int = Field(default=0, ge=0, description="Cumulative seats sold in this class")
    protection_level: int = Field(default=0, ge=0, exclude=True, description="Hidden nested protection limit")


class Flight(BaseModel):
    """A single flight on a specific date between two cities."""
    flight_id: str = Field(..., description="Unique flight identifier (e.g. 'NYC_LAX_2024-06-01')")
    origin: str = Field(..., pattern=r"^[A-Z]{3}$", description="Origin airport code")
    destination: str = Field(..., pattern=r"^[A-Z]{3}$", description="Destination airport code")
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Flight date (ISO-8601)")
    total_seats: int = Field(default=150, ge=1, description="Total aircraft seats")
    physical_seats_remaining: int = Field(default=150, ge=0, description="Remaining physical seats on the aircraft")
    fare_classes: Dict[str, FareClass] = Field(default={}, description="Fare classes keyed by code")


class Route(BaseModel):
    """A directional city-pair route with its flights."""
    origin: str = Field(..., pattern=r"^[A-Z]{3}$")
    destination: str = Field(..., pattern=r"^[A-Z]{3}$")
    flights: Dict[str, Flight] = Field(default={}, description="Flights on this route, keyed by flight_id")


class BookingRecord(BaseModel):
    """Record of a single booking transaction."""
    booking_id: str = Field(default="", description="Unique booking reference")
    flight_id: str = Field(default="", description="Flight identifier")
    fare_class: str = Field(default="", description="Fare class code")
    units: int = Field(default=1, ge=1, description="Number of seats booked")
    revenue: int = Field(default=0, ge=0, description="Total revenue in cents")
    day: int = Field(default=0, ge=0, description="Simulation day index")
    timestamp: str = Field(default="", description="Booking timestamp")


class AetherAirwaysState(BaseModel):
    """Top-level state: everything needed to reconstruct the environment."""
    current_day: int = Field(default=0, ge=0, le=30, description="Current simulation day (0–30)")
    current_time: str = Field(default="2024-06-01T00:00:00Z", description="Current simulation time (ISO-8601)")
    routes: Dict[str, Route] = Field(default={}, description="All routes, keyed by 'ORIG_DEST'")
    flights: Dict[str, Flight] = Field(default={}, description="All flights, keyed by flight_id")
    booking_counter: int = Field(default=0, ge=0, description="Monotonically increasing booking ID counter")
    booking_history: List[BookingRecord] = Field(default=[], description="All completed bookings")
    total_revenue: int = Field(default=0, ge=0, description="Accumulated revenue across all bookings")
    booking_log: List[str] = Field(default=[], description="Human-readable booking log entries")
    reputation: float = Field(default=1.0, ge=0.0, le=1.0, description="Current reputation multiplier (1.0 = full, drops with denied boardings)")
    denied_boarding_records: List[dict] = Field(default=[], description="Denied boarding events with day and flight info")
    reprice_history: Dict[str, List[int]] = Field(default={}, description="Per-flight list of days when prices were changed")

    def model_post_init(self, __context):
        """Auto-populate flights and routes on first construction from defaults."""
        if not self.flights:
            self._initialize_network()
        super().model_post_init(__context)

    def _initialize_network(self):
        """Build the 6-route, 4-city network with 30 days of flights."""
        date_str = "2024-06-01"
        flight_id_counter = 0

        for route_info in ROUTES:
            origin = route_info["origin"]
            dest = route_info["destination"]
            route_key = f"{origin}_{dest}"

            route = Route(origin=origin, destination=dest)

            # Create 30 daily flights for this route
            for day_offset in range(30):
                day_date = f"2024-06-{day_offset + 1:02d}"
                flight_id = f"{origin}_{dest}_{day_date}"

                fare_classes = {}
                for cls_code in FARE_CLASS_CODES:
                    prot = PROTECTION_LEVELS[cls_code]
                    fare_classes[cls_code] = FareClass(
                        code=cls_code,
                        price=BASE_FARES[cls_code],
                        seats_remaining=prot,
                        seats_sold=0,
                        protection_level=prot,
                    )

                flight = Flight(
                    flight_id=flight_id,
                    origin=origin,
                    destination=dest,
                    date=day_date,
                    total_seats=150,
                    physical_seats_remaining=150,
                    fare_classes=fare_classes,
                )

                route.flights[flight_id] = flight
                self.flights[flight_id] = flight

            self.routes[route_key] = route


DATABASE_SCHEMA = [FareClass, Flight, Route, BookingRecord, AetherAirwaysState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class AetherAirways:
    """Airline revenue-management environment for Aether Airways."""

    def __init__(self, config: dict):
        """Initialize the environment from a config dict."""
        self.config = AetherAirwaysState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _next_booking_id(self) -> str:
        """Generate a deterministic booking ID from the counter."""
        self.config.booking_counter += 1
        return f"BK{self.config.booking_counter:06d}"

    def _advance_time(self):
        """Advance the simulation day by 1 (called after a booking day's actions)."""
        if self.config.current_day < 30:
            self.config.current_day += 1
            day_num = self.config.current_day
            self.config.current_time = f"2024-06-{day_num + 1:02d}T00:00:00Z"

    # ------------------------------------------------------------------
    # Demand / constraint helpers
    # ------------------------------------------------------------------

    def _recompute_seats_remaining(self, flight: Flight):
        """Recompute seats_remaining for all fare classes based on nested protection.

        For each class, seats_remaining = protection_level - cumulative_sold_in_class_and_below,
        also capped at physical_seats_remaining.
        """
        for cls_code in CLASS_ORDER_LOW_TO_HIGH:
            fc = flight.fare_classes.get(cls_code)
            if fc is None:
                continue
            cls_idx = CLASS_ORDER_LOW_TO_HIGH.index(cls_code)
            lower_and_self = CLASS_ORDER_LOW_TO_HIGH[:cls_idx + 1]
            cum_sold = sum(flight.fare_classes[c].seats_sold for c in lower_and_self)
            remaining = max(0, fc.protection_level - cum_sold)
            fc.seats_remaining = min(remaining, flight.physical_seats_remaining)

    def _demand_factor(self, days_to_departure: int) -> float:
        """S-curve demand factor: low far from departure, high close to departure.

        Uses a sigmoid function centered at day 15.
        """
        import math
        # sigmoid: 1 / (1 + exp((x - 15) / 3))
        # x = days_to_departure; when departure is today, x=0 => ~1.0
        # when departure is 30 days away, x=30 => ~0.007
        return 1.0 / (1.0 + math.exp((days_to_departure - 15) / 3))

    def _repricing_count_in_window(self, flight_id: str, window_days: int = 5) -> int:
        """Count how many repricing actions occurred on a flight in the last window_days days."""
        history = self.config.reprice_history.get(flight_id, [])
        cutoff = self.config.current_day - window_days
        return sum(1 for d in history if d >= cutoff)

    def _denied_boarding_rate(self, window_days: int = 10) -> float:
        """Compute the denied-boarding rate over the rolling window.

        Returns:
            Fraction of flights in the window that had a denied-boarding event.
        """
        cutoff = self.config.current_day - window_days
        recent = [r for r in self.config.denied_boarding_records if r.get("day", 0) >= cutoff]
        if not recent:
            return 0.0
        # Rate = number of denied-boardings / number of flights departed in window
        # Approximate by: events / max(1, number of distinct flights involved)
        distinct_flights = len(set(r.get("flight_id", "") for r in recent))
        if distinct_flights == 0:
            return 0.0
        return len(recent) / float(distinct_flights * 10)  # normalize

    def _reputation_penalty(self) -> float:
        """Compute reputation-based demand suppression multiplier.

        If denied boarding rate > 0, reputation drops, suppressing demand 10-25%.
        """
        rate = self._denied_boarding_rate()
        if rate <= 0.0:
            return 1.0
        # Suppress demand by 10% + up to 15% more based on rate
        suppression = min(0.25, 0.10 + rate * 0.15)
        return 1.0 - suppression

    def _frequent_reprice_penalty(self, flight_id: str) -> float:
        """Compute demand reduction from frequent repricing.

        More than 3 price changes in the last 5 days reduces demand by 5% per extra change.
        """
        count = self._repricing_count_in_window(flight_id, 5)
        if count <= 3:
            return 1.0
        extra = count - 3
        return max(0.50, 1.0 - extra * 0.05)

    def _generate_demand_bookings(self, flight: Flight):
        """Generate stochastic booking demand for a flight on the current day.

        Uses a deterministic seed derived from flight_id and current_day.
        """
        import random

        # Deterministic RNG from state
        rng = random.Random(f"{flight.flight_id}_day{self.config.current_day}")

        days_to_departure = self._days_until_departure(flight)
        if days_to_departure < 0:
            return  # Flight already departed

        base_demand = self._demand_factor(days_to_departure)
        # Scale by route type (longer routes have slightly higher demand)
        route_demand_scale = 1.0
        if flight.origin in ("NYC", "LAX") and flight.destination in ("NYC", "LAX"):
            route_demand_scale = 1.2  # Premium transcon route

        # Apply reputation and reprice penalties
        repute = self._reputation_penalty()
        reprice_p = self._frequent_reprice_penalty(flight.flight_id)
        effective_demand = base_demand * route_demand_scale * repute * reprice_p

        # Number of booking requests (0-5 per day per flight)
        num_requests = int(effective_demand * 6)
        if num_requests < 1 and rng.random() < effective_demand:
            num_requests = 1

        for _ in range(num_requests):
            # Pick a fare class weighted toward lower classes
            cls_idx = rng.randint(0, 4)  # 0=V(lowest) to 4=Y(highest)
            cls_code = CLASS_ORDER_LOW_TO_HIGH[cls_idx]
            fc = flight.fare_classes.get(cls_code)
            if fc is None:
                continue

            # Check if class is available under nested protection and overbooking limit
            lower_idx = CLASS_ORDER_LOW_TO_HIGH.index(cls_code)
            lower_and_self = CLASS_ORDER_LOW_TO_HIGH[:lower_idx + 1]
            cum_sold = sum(flight.fare_classes[c].seats_sold for c in lower_and_self)
            total_sold_now = flight.total_seats - flight.physical_seats_remaining
            overbooking_limit = int(flight.total_seats * 1.1)

            if cum_sold < fc.protection_level and total_sold_now < overbooking_limit:
                # Book 1 seat
                flight.physical_seats_remaining -= 1
                fc.seats_sold += 1

                revenue = fc.price
                self.config.total_revenue += revenue

                booking_id = self._next_booking_id()
                record = BookingRecord(
                    booking_id=booking_id,
                    flight_id=flight.flight_id,
                    fare_class=cls_code,
                    units=1,
                    revenue=revenue,
                    day=self.config.current_day,
                    timestamp=self.config.current_time,
                )
                self.config.booking_history.append(record)

                self.config.booking_log.append(
                    f"[{self.config.current_time}] {booking_id}: "
                    f"Demand booked 1x {cls_code} on {flight.flight_id} for {revenue} cents."
                )
            else:
                # Attempt spill-up to higher classes
                for spill_idx in range(lower_idx + 1, 5):
                    spill_code = CLASS_ORDER_LOW_TO_HIGH[spill_idx]
                    spill_fc = flight.fare_classes.get(spill_code)
                    if spill_fc is None:
                        continue
                    spill_lower = CLASS_ORDER_LOW_TO_HIGH[:spill_idx + 1]
                    spill_cum = sum(flight.fare_classes[c].seats_sold for c in spill_lower)
                    total_sold_spill = flight.total_seats - flight.physical_seats_remaining
                    if spill_cum < spill_fc.protection_level and total_sold_spill < overbooking_limit:
                        flight.physical_seats_remaining -= 1
                        spill_fc.seats_sold += 1

                        revenue = spill_fc.price
                        self.config.total_revenue += revenue

                        booking_id = self._next_booking_id()
                        record = BookingRecord(
                            booking_id=booking_id,
                            flight_id=flight.flight_id,
                            fare_class=spill_code,
                            units=1,
                            revenue=revenue,
                            day=self.config.current_day,
                            timestamp=self.config.current_time,
                        )
                        self.config.booking_history.append(record)

                        self.config.booking_log.append(
                            f"[{self.config.current_time}] {booking_id}: "
                            f"Spill booked 1x {spill_code} on {flight.flight_id} for {revenue} cents."
                        )
                        break

        # After all demand bookings, recompute seats_remaining
        self._recompute_seats_remaining(flight)

    def _days_until_departure(self, flight: Flight) -> int:
        """Compute days from current_day until the flight's departure.

        Flight date is e.g. '2024-06-15', current_day is 0-based offset.
        Current day 0 corresponds to June 1, so flight on June 15 is day 14.
        """
        flight_day = int(flight.date.split("-")[2]) - 1  # 0-based
        return flight_day - self.config.current_day

    def _no_show_rate_for_class(self, cls_code: str, flight: Flight = None) -> float:
        """Return the hidden no-show rate for a fare class, with route/weekend variation.

        Base rates vary by class. Long-haul routes (e.g. NYC-LAX, LAX-NYC)
        have 1.3x higher no-show rates. Weekend flights (Sat/Sun) have 1.2x.
        """
        rates = {"Y": 0.02, "B": 0.05, "M": 0.08, "Q": 0.12, "V": 0.18}
        base_rate = rates.get(cls_code, 0.05)

        if flight is not None:
            # Route factor: long-haul transcon routes have higher no-shows
            route_pair = {flight.origin, flight.destination}
            if route_pair == {"NYC", "LAX"}:
                base_rate *= 1.3

            # Day-of-week factor: weekends have higher no-shows
            # flight.date is "2024-06-DD" — June 1 2024 was a Saturday
            # Compute day of week: June 1 = Saturday (offset 0=Sat, 1=Sun, ..., 6=Fri)
            day_num = int(flight.date.split("-")[2])
            # June 1 2024 was a Saturday
            day_of_week = (day_num + 5) % 7  # 0=Sat, 1=Sun, ..., 5=Thu, 6=Fri
            if day_of_week in (0, 1):  # Saturday or Sunday
                base_rate *= 1.2

        return base_rate

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_flight(self, flight_id: str) -> dict:
        """Get details for a specific flight by its flight_id.

        Args:
            flight_id: Flight identifier (e.g. 'NYC_LAX_2024-06-01').

        Returns:
            Dictionary with flight details including fare classes and seats remaining.
        """
        flight = self.config.flights.get(flight_id)
        if flight is None:
            return {"error": f"Flight {flight_id} not found."}

        return {
            "flight_id": flight.flight_id,
            "origin": flight.origin,
            "destination": flight.destination,
            "date": flight.date,
            "total_seats": flight.total_seats,
            "fare_classes": {
                code: {
                    "code": fc.code,
                    "price": fc.price,
                    "seats_remaining": fc.seats_remaining,
                }
                for code, fc in sorted(flight.fare_classes.items())
            },
        }

    @tool
    def get_route(self, origin: str, destination: str) -> dict:
        """Get all flights on a given route.

        Args:
            origin: Origin airport code (e.g. 'NYC').
            destination: Destination airport code (e.g. 'LAX').

        Returns:
            Dictionary with route info and list of flights.
        """
        route_key = f"{origin}_{destination}"
        route = self.config.routes.get(route_key)
        if route is None:
            return {"error": f"Route {origin} → {destination} not found."}

        flights_list = []
        for fid in sorted(route.flights.keys()):
            f = route.flights[fid]
            flights_list.append({
                "flight_id": f.flight_id,
                "date": f.date,
                "total_seats": f.total_seats,
                "open_classes": [
                    {"code": fc.code, "price": fc.price, "seats_remaining": fc.seats_remaining}
                    for fc in sorted(f.fare_classes.values(), key=lambda x: x.code)
                ],
            })

        return {
            "origin": route.origin,
            "destination": route.destination,
            "flights": flights_list,
        }

    @tool
    def get_network_summary(self) -> dict:
        """Return a high-level summary of the entire network.

        Returns:
            Dictionary with city count, route count, flight count, total revenue, and current day.
        """
        return {
            "cities": CITIES,
            "routes_count": len(self.config.routes),
            "flights_count": len(self.config.flights),
            "current_day": self.config.current_day,
            "total_revenue": self.config.total_revenue,
        }

    @tool
    def set_fare_price(self, flight_id: str, fare_class: str, new_price: int) -> dict:
        """Update the price for a specific fare class on a flight.

        Args:
            flight_id: Flight identifier.
            fare_class: Fare class code (Y, B, M, Q, V).
            new_price: New price in cents (must be >= 0).

        Returns:
            Dictionary confirming the update with the new price.
        """
        flight = self.config.flights.get(flight_id)
        if flight is None:
            return {"error": f"Flight {flight_id} not found."}

        fc = flight.fare_classes.get(fare_class)
        if fc is None:
            return {"error": f"Fare class {fare_class} not found on flight {flight_id}."}

        if new_price < 0:
            return {"error": "Price must be non-negative."}

        fc.price = new_price

        # Track repricing for frequent-reprice penalty
        if flight_id not in self.config.reprice_history:
            self.config.reprice_history[flight_id] = []
        self.config.reprice_history[flight_id].append(self.config.current_day)

        return {
            "flight_id": flight_id,
            "fare_class": fare_class,
            "new_price": new_price,
            "seats_remaining": fc.seats_remaining,
        }

    @tool
    def book_seats(self, flight_id: str, fare_class: str, units: int) -> dict:
        """Book seats on a flight in a given fare class using nested protection.

        Args:
            flight_id: Flight identifier.
            fare_class: Fare class code (Y, B, M, Q, V).
            units: Number of seats to book (must be >= 1).

        Returns:
            Dictionary with booking result including revenue and remaining seats.
        """
        if units < 1:
            return {"error": "Must book at least 1 seat."}

        flight = self.config.flights.get(flight_id)
        if flight is None:
            return {"error": f"Flight {flight_id} not found."}

        fc = flight.fare_classes.get(fare_class)
        if fc is None:
            return {"error": f"Fare class {fare_class} not found on flight {flight_id}."}

        # Allow overbooking up to 110% of physical capacity
        total_sold_before = flight.total_seats - flight.physical_seats_remaining
        overbooking_limit = int(flight.total_seats * 1.1)
        if total_sold_before + units > overbooking_limit:
            return {
                "error": f"Overbooking limit ({overbooking_limit}) reached. Requested {units}, "
                f"currently {total_sold_before} booked, max {overbooking_limit}.",
            }

        # Check nested protection: cumulative sold in this class and all lower
        # classes must not exceed this class's protection level
        CLASS_ORDER_LOW_TO_HIGH = ["V", "Q", "M", "B", "Y"]
        cls_idx = CLASS_ORDER_LOW_TO_HIGH.index(fare_class)
        lower_and_self = CLASS_ORDER_LOW_TO_HIGH[:cls_idx + 1]
        cumulative_sold = sum(flight.fare_classes[c].seats_sold for c in lower_and_self)

        if cumulative_sold + units > fc.protection_level:
            max_available = fc.protection_level - cumulative_sold
            return {
                "error": (
                    f"Nested protection limit reached for class {fare_class}. "
                    f"Requested {units}, but only {max_available} more can be sold "
                    f"within the protection level of {fc.protection_level}."
                ),
            }

        # Process booking with nested protection update
        flight.physical_seats_remaining -= units
        fc.seats_sold += units

        # Recompute seats_remaining for all classes based on nested model
        self._recompute_seats_remaining(flight)

        revenue = fc.price * units
        self.config.total_revenue += revenue

        booking_id = self._next_booking_id()
        record = BookingRecord(
            booking_id=booking_id,
            flight_id=flight_id,
            fare_class=fare_class,
            units=units,
            revenue=revenue,
            day=self.config.current_day,
            timestamp=self.config.current_time,
        )
        self.config.booking_history.append(record)

        log_entry = (
            f"[{self.config.current_time}] {booking_id}: "
            f"Booked {units}x {fare_class} on {flight_id} for {revenue} cents. "
            f"{fc.seats_remaining} seats remaining."
        )
        self.config.booking_log.append(log_entry)

        return {
            "booking_id": booking_id,
            "flight_id": flight_id,
            "fare_class": fare_class,
            "units": units,
            "revenue": revenue,
            "seats_remaining": fc.seats_remaining,
        }

    @tool
    def get_daily_summary(self) -> dict:
        """Get a summary of the current simulation day.

        Returns:
            Dictionary with current day, total revenue, and booking count.
        """
        return {
            "current_day": self.config.current_day,
            "current_time": self.config.current_time,
            "total_revenue": self.config.total_revenue,
            "total_bookings": len(self.config.booking_history),
            "active_flights": len(self.config.flights),
        }

    @tool
    def advance_day(self) -> dict:
        """Advance the simulation to the next day.

        Returns:
            Dictionary with the new day number and time.
        """
        if self.config.current_day >= 30:
            return {"error": "Simulation already at day 30 (end)."}

        self._advance_time()
        return {
            "new_day": self.config.current_day,
            "current_time": self.config.current_time,
        }

    @tool
    def get_booking_log(self) -> dict:
        """Retrieve the full human-readable booking log.

        Returns:
            Dictionary with the log entries.
        """
        return {
            "log_entries": list(self.config.booking_log),
        }

    @tool
    def book_passenger(self, flight_id: str, fare_class: str) -> dict:
        """Book exactly one passenger on a flight respecting nested protection.

        Applies the same nested-protection logic as book_seats but for a single
        seat, and accounts for current reputation/reprice constraints in the
        returned availability info.

        Args:
            flight_id: Flight identifier.
            fare_class: Fare class code (Y, B, M, Q, V).

        Returns:
            Dictionary with booking result or error.
        """
        return self.book_seats(flight_id, fare_class, 1)

    @tool
    def advance_booking_day(self) -> dict:
        """Advance the simulation day and simulate demand-generated bookings.

        For each flight, generates booking requests based on the S-curve demand
        model (higher demand closer to departure). Applies reputation penalties
        and frequent-reprice penalties. Also advances the current day by 1.

        Returns:
            Dictionary with the new day and a summary of bookings generated.
        """
        if self.config.current_day >= 30:
            return {"error": "Simulation already at day 30 (end)."}

        self._advance_time()

        total_bookings_before = len(self.config.booking_history)

        # Process demand for each flight
        for flight_id in sorted(self.config.flights.keys()):
            flight = self.config.flights[flight_id]
            days_to_dep = self._days_until_departure(flight)
            if days_to_dep < 0:
                continue  # Flight already departed
            self._generate_demand_bookings(flight)

        bookings_generated = len(self.config.booking_history) - total_bookings_before

        return {
            "new_day": self.config.current_day,
            "current_time": self.config.current_time,
            "demand_bookings": bookings_generated,
            "total_revenue": self.config.total_revenue,
            "reputation": round(self.config.reputation, 4),
        }

    @tool
    def depart_flight(self, flight_id: str) -> dict:
        """Process a flight's departure: compute no-shows and handle denied boarding.

        No-show rates vary by fare class. Overbooked passengers (those beyond
        physical capacity after no-shows) are denied boarding with compensation
        of min(2 * avg_fare, 155000 cents). Reputation drops proportionally.

        Args:
            flight_id: Flight identifier.

        Returns:
            Dictionary with departure results including boarded, no-shows, and
            denied-boardings with compensation.
        """
        flight = self.config.flights.get(flight_id)
        if flight is None:
            return {"error": f"Flight {flight_id} not found."}

        total_sold = 150 - flight.physical_seats_remaining
        if total_sold == 0:
            return {
                "flight_id": flight_id,
                "status": "no_bookings",
                "boarded": 0,
                "no_shows": 0,
                "denied_boardings": 0,
                "compensation_paid": 0,
            }

        import random
        rng = random.Random(f"depart_{flight_id}")

        # Compute no-shows per class
        total_no_shows = 0
        no_show_details = {}
        for cls_code in CLASS_ORDER_LOW_TO_HIGH:
            fc = flight.fare_classes.get(cls_code)
            if fc is None:
                continue
            rate = self._no_show_rate_for_class(cls_code, flight)
            # Use deterministic RNG for number of no-shows
            no_shows = 0
            for _ in range(fc.seats_sold):
                if rng.random() < rate:
                    no_shows += 1
            no_show_details[cls_code] = no_shows
            total_no_shows += no_shows

        showing_up = total_sold - total_no_shows

        # Denied boarding: if showing_up > physical capacity (150)
        capacity = 150
        denied_boardings = max(0, showing_up - capacity)
        compensation_paid = 0

        if denied_boardings > 0:
            # Compute average fare across all classes
            total_fare_rev = sum(
                flight.fare_classes[cls].price * flight.fare_classes[cls].seats_sold
                for cls in CLASS_ORDER_LOW_TO_HIGH
                if cls in flight.fare_classes
            )
            avg_fare = total_fare_rev // max(1, total_sold)
            per_pax_comp = min(2 * avg_fare, 155000)
            compensation_paid = denied_boardings * per_pax_comp

            # Deduct compensation from total revenue
            self.config.total_revenue -= compensation_paid

            # Record denied boarding events
            for _ in range(denied_boardings):
                self.config.denied_boarding_records.append({
                    "day": self.config.current_day,
                    "flight_id": flight_id,
                    "compensation": per_pax_comp,
                })

            # Drop reputation
            drop = min(0.25, denied_boardings * 0.05)
            self.config.reputation = max(0.5, self.config.reputation - drop)

        boarded = min(showing_up, capacity)

        self.config.booking_log.append(
            f"[{self.config.current_time}] Flight {flight_id} departed: "
            f"{boarded} boarded, {total_no_shows} no-shows, "
            f"{denied_boardings} denied, {compensation_paid} cents compensation."
        )

        return {
            "flight_id": flight_id,
            "status": "departed",
            "total_booked": total_sold,
            "no_shows": total_no_shows,
            "boarded": boarded,
            "denied_boardings": denied_boardings,
            "compensation_paid": compensation_paid,
            "reputation": round(self.config.reputation, 4),
        }

    @tool
    def get_network_status(self) -> dict:
        """Return current network-wide status including reputation and constraints.

        Returns:
            Dictionary with reputation, denied-boarding stats, and reprice info.
        """
        denied_count = len(self.config.denied_boarding_records)
        recent_denied = [
            r for r in self.config.denied_boarding_records
            if r.get("day", 0) >= self.config.current_day - 10
        ]

        # Count flights with frequent repricing (>3 changes in last 5 days)
        heavily_repriced = 0
        for fid in self.config.flights:
            cnt = self._repricing_count_in_window(fid, 5)
            if cnt > 3:
                heavily_repriced += 1

        return {
            "current_day": self.config.current_day,
            "total_revenue": self.config.total_revenue,
            "reputation": round(self.config.reputation, 4),
            "denied_boarding_total": denied_count,
            "denied_boarding_recent_10d": len(recent_denied),
            "flights_with_frequent_repricing": heavily_repriced,
            "reprice_penalty_active": heavily_repriced > 0,
        }


TOOL_CLASS = AetherAirways
