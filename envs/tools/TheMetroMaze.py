from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool
import random

# =============================================================================
# DATABASE SCHEMA — Pydantic v2 Models
# =============================================================================

class Station(BaseModel):
    """A network node where passengers board and alight."""
    station_id: str = Field(..., description="Internal ID like 'S-01'")
    name: str = Field(..., description="Visible name like 'Central Plaza'")
    zone: str = Field(..., description="Zone: downtown, midtown, uptown, suburb")
    lines_served: List[str] = Field(default_factory=list, exclude=True, description="HIDDEN: Which lines stop here")
    position_on_line: Dict[str, int] = Field(default_factory=dict, exclude=True, description="HIDDEN: Maps line_name to order index")
    is_transfer_station: bool = Field(default=False, exclude=True, description="HIDDEN: True if >=2 lines serve this station")
    passengers_waiting: int = Field(default=0, ge=0, description="Visible count of waiting passengers")
    waiting_passenger_destinations: Dict[str, int] = Field(default_factory=dict, description="Maps destination station name to count")
    overcrowded: bool = Field(default=False, exclude=True, description="HIDDEN: True when passengers_waiting >= 12")
    passenger_satisfaction: float = Field(default=1.0, ge=0.0, le=1.0, exclude=True, description="HIDDEN: Decays each step")
    cumulative_passengers_generated: int = Field(default=0, ge=0, description="Visible statistic")


class Line(BaseModel):
    """A subway route through stations."""
    name: str = Field(..., description="Line color: Red, Blue, Green")
    stations_in_order: List[str] = Field(default_factory=list, exclude=True, description="HIDDEN until >=1 successful trip")
    has_express_variant: bool = Field(default=False, exclude=True, description="HIDDEN: Exactly one line is True")
    express_skip_stations: List[str] = Field(default_factory=list, exclude=True, description="HIDDEN: Stations express bypasses")
    base_headway: int = Field(default=8, exclude=True, description="HIDDEN: Red=8, Blue=10, Green=12")
    peak_headway_modifier: float = Field(default=0.6, exclude=True, description="HIDDEN: 0.6 shortens headway during peaks")
    shared_track_segments: List[dict] = Field(default_factory=list, exclude=True, description="HIDDEN: Shared track segments")
    total_trips_completed: int = Field(default=0, ge=0, description="Visible count")
    route_mapped: bool = Field(default=False, exclude=True, description="Internal: whether route has been revealed")


class Train(BaseModel):
    """A physical train on a line."""
    train_id: str = Field(..., description="Unique ID like 'T-01'")
    assigned_line: str = Field(..., description="Line name it belongs to")
    capacity: int = Field(default=60, description="Fixed at 60 passengers")
    passengers_aboard: int = Field(default=0, ge=0, description="Current load")
    current_station: Optional[str] = Field(default=None, description="Station ID where stopped, null if in transit")
    trip_count: int = Field(default=0, ge=0, description="Trips completed")
    wear_level: float = Field(default=0.0, ge=0.0, le=1.0, exclude=True, description="HIDDEN: 0.0-1.0, +0.04 per trip")
    breakdown_count: int = Field(default=0, ge=0, exclude=True, description="HIDDEN: Number of breakdowns")
    is_in_maintenance: bool = Field(default=False, description="True when sent for maintenance")
    trips_since_maintenance: int = Field(default=0, ge=0, description="Visible")
    performance_rating: str = Field(default="excellent", description="Visible qualitative rating")
    affected_by_delay: bool = Field(default=False, exclude=True, description="HIDDEN: Whether +20% penalty applies next trip")


class MetroSystem(BaseModel):
    """Top-level simulation container for Asteria Metro."""
    system_id: str = Field(default="Asteria Metro", description="Fixed identifier")
    time_period: str = Field(default="early_morning", description="Current time period")
    time_counter: int = Field(default=0, ge=0, description="Steps elapsed in current period (0-9)")
    period_advance_count: int = Field(default=0, ge=0, description="Total times period has advanced")
    stations: List[Station] = Field(default_factory=list, description="All stations")
    lines: List[Line] = Field(default_factory=list, description="All lines")
    trains: List[Train] = Field(default_factory=list, description="All train entities")
    total_passengers_served: int = Field(default=0, ge=0, description="Cumulative delivered passengers")
    overall_system_score: str = Field(default="stable", description="Qualitative composite")
    notes: List[str] = Field(default_factory=list, description="Free-text notes recorded by assistant")
    maintenance_timers: Dict[str, int] = Field(default_factory=dict, exclude=True, description="Remaining steps for each train in maintenance")
    station_name_index: Dict[str, str] = Field(default_factory=dict, exclude=True, description="Maps station name -> station_id")
    next_train_number: int = Field(default=4, exclude=True, description="Counter for new train IDs")


DATABASE_SCHEMA = [Station, Line, Train, MetroSystem]

# =============================================================================
# REFERENCE DATA
# =============================================================================

STATION_REFERENCE = [
    {"station_id": "S-01", "name": "Central Plaza", "zone": "downtown",
     "lines_served": ["Red", "Blue"], "position_on_line": {"Red": 1, "Blue": 2}, "is_transfer_station": True},
    {"station_id": "S-02", "name": "Riverside", "zone": "midtown",
     "lines_served": ["Red", "Blue"], "position_on_line": {"Red": 2, "Blue": 3}, "is_transfer_station": True},
    {"station_id": "S-03", "name": "Northgate", "zone": "uptown",
     "lines_served": ["Red"], "position_on_line": {"Red": 3}, "is_transfer_station": False},
    {"station_id": "S-04", "name": "University", "zone": "uptown",
     "lines_served": ["Red"], "position_on_line": {"Red": 4}, "is_transfer_station": False},
    {"station_id": "S-05", "name": "Seaport", "zone": "downtown",
     "lines_served": ["Blue", "Green"], "position_on_line": {"Blue": 1, "Green": 2}, "is_transfer_station": True},
    {"station_id": "S-06", "name": "West End", "zone": "suburb",
     "lines_served": ["Blue", "Green"], "position_on_line": {"Blue": 4, "Green": 3}, "is_transfer_station": True},
    {"station_id": "S-07", "name": "Park Heights", "zone": "midtown",
     "lines_served": ["Green"], "position_on_line": {"Green": 1}, "is_transfer_station": False},
]

LINE_REFERENCE = [
    {
        "name": "Red",
        "stations_in_order": ["Central Plaza", "Riverside", "Northgate", "University"],
        "has_express_variant": False,
        "express_skip_stations": [],
        "base_headway": 8,
        "shared_track_segments": [{"line_a": "Red", "line_b": "Blue", "stations": ["Central Plaza", "Riverside"]}]
    },
    {
        "name": "Blue",
        "stations_in_order": ["Seaport", "Central Plaza", "Riverside", "West End"],
        "has_express_variant": True,
        "express_skip_stations": ["Central Plaza"],
        "base_headway": 10,
        "shared_track_segments": [{"line_a": "Red", "line_b": "Blue", "stations": ["Central Plaza", "Riverside"]}]
    },
    {
        "name": "Green",
        "stations_in_order": ["Park Heights", "Seaport", "West End"],
        "has_express_variant": False,
        "express_skip_stations": [],
        "base_headway": 12,
        "shared_track_segments": []
    },
]

INITIAL_TRAINS = [
    {"train_id": "T-01", "assigned_line": "Red"},
    {"train_id": "T-02", "assigned_line": "Blue"},
    {"train_id": "T-03", "assigned_line": "Green"},
]

# Zone passenger generation rates (base per step)
ZONE_BASE_RATE = {
    "downtown": 3,
    "midtown": 2,
    "uptown": 2,
    "suburb": 1,
}

# Destination preference matrix: origin_zone -> {dest_zone: percentage}
DEST_PREFERENCE = {
    "downtown": {"downtown": 0.0, "midtown": 0.5, "uptown": 0.3, "suburb": 0.2},
    "midtown":  {"downtown": 0.45, "midtown": 0.0, "uptown": 0.3, "suburb": 0.25},
    "uptown":   {"downtown": 0.4, "midtown": 0.35, "uptown": 0.0, "suburb": 0.25},
    "suburb":   {"downtown": 0.55, "midtown": 0.3, "uptown": 0.15, "suburb": 0.0},
}

PERIOD_CYCLE = ["early_morning", "morning_peak", "midday", "evening_peak", "late_evening"]

PERIOD_MULTIPLIER = {
    "early_morning": 1.0,
    "morning_peak": 2.5,
    "midday": 1.0,
    "evening_peak": 2.5,
    "late_evening": 0.5,
}


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class TheMetroMaze:
    """Asteria Metro — hidden subway network discovery and management simulation."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build from config; missing fields get defaults
        self.config = MetroSystem(**config)

        # If first-run (no stations), populate with reference data
        if not self.config.stations:
            self._init_reference_data()
        else:
            # On replay, hidden fields are excluded from model_dump(),
            # so re-hydrate them from reference data
            self._rehydrate_hidden_data()

        # Build lookup index
        self._rebuild_index()

    def _init_reference_data(self):
        """Populate stations, lines, and trains from reference data."""
        self.config.stations = [Station(**s) for s in STATION_REFERENCE]
        self.config.lines = [Line(**l) for l in LINE_REFERENCE]
        for t in INITIAL_TRAINS:
            line_name = t["assigned_line"]
            line = self._get_line(line_name)
            first_station_name = line.stations_in_order[0]
            first_station_id = self._station_name_to_id(first_station_name)
            self.config.trains.append(Train(
                train_id=t["train_id"],
                assigned_line=line_name,
                current_station=first_station_id,
            ))

    def _rehydrate_hidden_data(self):
        """Re-hydrate hidden fields from reference data after replay.

        On replay, hidden fields (exclude=True) are absent from model_dump(),
        so they come back as defaults. This method fills them from reference
        data when they are at default values.
        """
        # Re-hydrate stations
        ref_by_id = {s["station_id"]: s for s in STATION_REFERENCE}
        for st in self.config.stations:
            ref = ref_by_id.get(st.station_id)
            if ref:
                if not st.lines_served:
                    st.lines_served = list(ref["lines_served"])
                if not st.position_on_line:
                    st.position_on_line = dict(ref["position_on_line"])
                if not st.is_transfer_station and ref.get("is_transfer_station"):
                    st.is_transfer_station = ref["is_transfer_station"]

        # Re-hydrate lines
        ref_by_name = {l["name"]: l for l in LINE_REFERENCE}
        for ln in self.config.lines:
            ref = ref_by_name.get(ln.name)
            if ref:
                if not ln.stations_in_order:
                    ln.stations_in_order = list(ref["stations_in_order"])
                if not ln.has_express_variant and ref.get("has_express_variant"):
                    ln.has_express_variant = ref["has_express_variant"]
                if not ln.express_skip_stations:
                    ln.express_skip_stations = list(ref.get("express_skip_stations", []))
                if ln.base_headway == 8 and ref.get("base_headway", 8) != 8:
                    ln.base_headway = ref["base_headway"]
                # shared_track_segments may be empty on first replay
                if not ln.shared_track_segments:
                    ln.shared_track_segments = list(ref.get("shared_track_segments", []))

    def _rebuild_index(self):
        """Rebuild the station name -> ID lookup."""
        idx = {}
        for s in self.config.stations:
            idx[s.name] = s.station_id
        self.config.station_name_index = idx

    # ---- Helper methods ----

    def _station_by_id(self, station_id: str) -> Optional[Station]:
        for s in self.config.stations:
            if s.station_id == station_id:
                return s
        return None

    def _station_by_name(self, name: str) -> Optional[Station]:
        sid = self.config.station_name_index.get(name)
        if sid:
            return self._station_by_id(sid)
        return None

    def _station_name_to_id(self, name: str) -> str:
        return self.config.station_name_index.get(name, "")

    def _get_line(self, name: str) -> Optional[Line]:
        for l in self.config.lines:
            if l.name == name:
                return l
        return None

    def _get_train(self, train_id: str) -> Optional[Train]:
        for t in self.config.trains:
            if t.train_id == train_id:
                return t
        return None

    def _update_performance_rating(self, train: Train):
        """Derive performance_rating from wear_level."""
        w = train.wear_level
        if w < 0.15:
            train.performance_rating = "excellent"
        elif w < 0.3:
            train.performance_rating = "good"
        elif w < 0.5:
            train.performance_rating = "fair"
        elif w < 0.7:
            train.performance_rating = "poor"
        else:
            train.performance_rating = "critical"

    def _wear_condition(self, wear: float) -> str:
        if wear < 0.15:
            return "low"
        elif wear < 0.5:
            return "moderate"
        elif wear < 0.7:
            return "significant"
        else:
            return "critical"

    def _get_period_multiplier(self) -> float:
        return PERIOD_MULTIPLIER.get(self.config.time_period, 1.0)

    def _get_segment_time(self, line: Line) -> float:
        """Base travel time per segment (between consecutive stations) on this line.

        Uses the line's base_headway divided by number of segments.
        During peak periods, applies the peak_headway_modifier.
        """
        num_segments = max(1, len(line.stations_in_order) - 1)
        base = line.base_headway / num_segments
        if self._is_peak():
            base *= line.peak_headway_modifier
        return base

    def _get_wear_time_multiplier(self, wear: float) -> float:
        """Extra time factor due to wear level."""
        if wear >= 0.6:
            return 1.35
        elif wear >= 0.3:
            return 1.15
        return 1.0

    def _is_peak(self) -> bool:
        return self.config.time_period in ("morning_peak", "evening_peak")

    def _choose_destination_station(self, origin_station: Station, rng: random.Random) -> str:
        """Pick a destination station for a generated passenger based on preference matrix."""
        origin_zone = origin_station.zone
        prefs = DEST_PREFERENCE.get(origin_zone, {})
        # Pick destination zone
        zones = list(prefs.keys())
        weights = [prefs[z] for z in zones]
        # Filter out zones with zero weight
        valid_zones = [(z, prefs[z]) for z in zones if prefs[z] > 0]
        if not valid_zones:
            return origin_station.name
        total_weight = sum(w for _, w in valid_zones)
        r = rng.random() * total_weight
        cumul = 0.0
        chosen_zone = valid_zones[0][0]
        for zone, weight in valid_zones:
            cumul += weight
            if r <= cumul:
                chosen_zone = zone
                break

        # Pick a random station in that zone (excluding origin station)
        candidates = [s.name for s in self.config.stations
                      if s.zone == chosen_zone and s.name != origin_station.name]
        if not candidates:
            # Fallback: any other station
            candidates = [s.name for s in self.config.stations if s.name != origin_station.name]
        if not candidates:
            return origin_station.name
        return rng.choice(candidates)

    def _check_fleet_unlock(self):
        """After a line reaches 20 cumulative trips, unlock a second train (max 2 per line, max 6 total)."""
        train_count = len(self.config.trains)
        if train_count >= 6:
            return
        for line in self.config.lines:
            trains_on_line = [t for t in self.config.trains if t.assigned_line == line.name]
            if len(trains_on_line) >= 2:
                continue
            if line.total_trips_completed >= 20:
                # Unlock a new train for this line
                new_num = self.config.next_train_number
                self.config.next_train_number += 1
                new_id = f"T-{new_num:02d}"
                first_station_name = line.stations_in_order[0]
                first_station_id = self._station_name_to_id(first_station_name)
                self.config.trains.append(Train(
                    train_id=new_id,
                    assigned_line=line.name,
                    current_station=first_station_id,
                ))

    def _compute_overall_system_score(self):
        """Update overall_system_score based on average satisfaction and passengers served."""
        stations = self.config.stations
        if not stations:
            self.config.overall_system_score = "critical"
            return
        avg_sat = sum(s.passenger_satisfaction for s in stations) / len(stations)
        pax = self.config.total_passengers_served
        if avg_sat < 0.3:
            self.config.overall_system_score = "critical"
        elif avg_sat < 0.5:
            self.config.overall_system_score = "struggling"
        elif avg_sat < 0.7:
            self.config.overall_system_score = "stable"
        elif avg_sat < 0.85 or pax < 50:
            self.config.overall_system_score = "efficient"
        else:
            self.config.overall_system_score = "thriving"

    def _run_trip_simulation(self, train: Train, line: Line, direction: str, is_express: bool) -> dict:
        """Simulate a train trip and return a trip report.

        Returns a dictionary with the trip report fields.
        """
        # Determine the route: stations in travel order
        if not line.stations_in_order:
            return {"error": "Route not mapped."}

        ordered_stations = list(line.stations_in_order)
        if direction == "reverse":
            ordered_stations.reverse()

        # Determine which stations are skipped (express only)
        skip_names = set()
        if is_express and line.has_express_variant:
            skip_names = set(line.express_skip_stations)

        # Build the list of stops
        route_stops = [s for s in ordered_stations if s not in skip_names]

        # Build full route with skip indicators
        full_route = []
        for s in ordered_stations:
            is_skipped = s in skip_names
            full_route.append((s, is_skipped))

        # Count segments: from first stop to last stop, each consecutive pair = 1 segment
        # Segments are between consecutive stations in the route (not skipping intermediate)
        first_stop_idx = None
        last_stop_idx = None
        for i, (sname, skipped) in enumerate(full_route):
            if not skipped:
                if first_stop_idx is None:
                    first_stop_idx = i
                last_stop_idx = i

        if first_stop_idx is None or last_stop_idx is None or first_stop_idx == last_stop_idx:
            # Only one stop or none
            segment_count = 0
        else:
            segment_count = 0
            for i in range(first_stop_idx, last_stop_idx):
                segment_count += 1  # each pair of consecutive stations is a segment

        base_segment_time = self._get_segment_time(line)
        wear_mult = self._get_wear_time_multiplier(train.wear_level)
        delay_mult = 1.2 if train.affected_by_delay else 1.0

        total_travel_time = segment_count * base_segment_time * wear_mult * delay_mult

        # Clear the delay flag after use
        train.affected_by_delay = False

        # --- Passenger simulation ---
        boarding_events = {}
        alighting_events = {}
        passengers_delivered = 0

        # Build a set of stations the train will stop at (for passenger alighting)
        stop_set = set(route_stops)

        # Passengers aboard (simulate); we track which passengers are aboard by destination
        aboard_by_dest: Dict[str, int] = {}

        # Start with current passengers already aboard
        # We'll distribute current passengers_aboard arbitrarily (they are from previous runs)
        # For simplicity, we just carry them forward - they can alight at destinations along the way
        initial_aboard = train.passengers_aboard
        # We don't know their destinations, so we'll have them alight at any stop (as a simplification)
        # Actually, let's just keep it simple - assume they alight at the first few stops

        for stop_name in route_stops:
            station = self._station_by_name(stop_name)
            if station is None:
                continue

            # Passengers alight at this stop
            alight_count = 0
            # Check if any aboard passengers have this destination
            if stop_name in aboard_by_dest:
                alight_count = aboard_by_dest.pop(stop_name)
                passengers_delivered += alight_count
            # Also let some initial_aboard passengers alight (distribute them)
            if initial_aboard > 0:
                # Alight 1 per stop from initial load
                alighting_now = min(initial_aboard, 3)
                initial_aboard -= alighting_now
                alight_count += alighting_now
                passengers_delivered += alighting_now

            alighting_events[stop_name] = alight_count

            # Passengers board at this stop
            # Get waiting passengers whose destination is along the remaining route
            remaining_stops = route_stops[route_stops.index(stop_name):]  # includes this stop (already alighted)
            future_stops = set(route_stops[route_stops.index(stop_name) + 1:])

            waiting_dests = station.waiting_passenger_destinations
            board_count = 0
            # We'll board up to capacity, prioritizing passengers whose destination is reachable
            available_seats = train.capacity - (sum(aboard_by_dest.values()) + initial_aboard)

            # Sort destinations deterministically
            dest_names = sorted(waiting_dests.keys())
            for dest_name in dest_names:
                if available_seats <= 0:
                    break
                count_at_dest = waiting_dests[dest_name]
                if dest_name in future_stops:
                    boarding = min(count_at_dest, available_seats)
                    if boarding > 0:
                        board_count += boarding
                        aboard_by_dest[dest_name] = aboard_by_dest.get(dest_name, 0) + boarding
                        waiting_dests[dest_name] -= boarding
                        if waiting_dests[dest_name] <= 0:
                            del waiting_dests[dest_name]
                        available_seats -= boarding

            boarding_events[stop_name] = board_count

        # Update station's passengers_waiting (total remaining)
        for stop_name in route_stops:
            station = self._station_by_name(stop_name)
            if station is None:
                continue
            station.passengers_waiting = sum(station.waiting_passenger_destinations.values())
            station.overcrowded = station.passengers_waiting >= 12

        # Update train state
        train.passengers_aboard = sum(aboard_by_dest.values()) + initial_aboard
        # Set current_station to last stop
        if route_stops:
            last_stop_name = route_stops[-1]
            last_stop_id = self._station_name_to_id(last_stop_name)
            train.current_station = last_stop_id

        # Increment trip counters
        train.trip_count += 1
        train.trips_since_maintenance += 1
        train.wear_level = min(1.0, train.wear_level + 0.04)
        self._update_performance_rating(train)

        line.total_trips_completed += 1
        self.config.total_passengers_served += passengers_delivered

        # Mark route as mapped
        line.route_mapped = True

        # Check for fleet unlock
        self._check_fleet_unlock()

        # Check for breakdown
        breakdown = False
        if train.wear_level >= 0.8:
            rng = random.Random(f"breakdown_{train.train_id}_{train.trip_count}")
            if rng.random() < 0.25:
                breakdown = True
                train.is_in_maintenance = True
                train.breakdown_count += 1
                train.current_station = None
                # Set maintenance timer (3 steps)
                self.config.maintenance_timers[train.train_id] = 3

        # Build report
        route_visited_names = []
        for sname in ordered_stations:
            if sname not in skip_names:
                route_visited_names.append(sname)

        skipped_names = list(skip_names) if skip_names else []

        if breakdown:
            return {
                "train_id": train.train_id,
                "route_visited": route_visited_names,
                "stations_skipped": skipped_names,
                "boarding_events": boarding_events,
                "alighting_events": alighting_events,
                "total_travel_time": int(total_travel_time),
                "passengers_delivered": passengers_delivered,
                "wear_condition": self._wear_condition(train.wear_level),
                "breakdown": True,
            }
        else:
            return {
                "train_id": train.train_id,
                "route_visited": route_visited_names,
                "stations_skipped": skipped_names,
                "boarding_events": boarding_events,
                "alighting_events": alighting_events,
                "total_travel_time": int(total_travel_time),
                "passengers_delivered": passengers_delivered,
                "wear_condition": self._wear_condition(train.wear_level),
            }

    # =========================================================================
    # TOOLS
    # =========================================================================

    @tool
    def get_system_status(self) -> dict:
        """Return current system status with basic information.

        Returns:
            Dictionary with time_period, time_counter, total_passengers_served,
            overall_system_score, stations list, lines list, and trains list.
        """
        stations_info = []
        for s in self.config.stations:
            stations_info.append({
                "id": s.station_id,
                "name": s.name,
                "passengers_waiting": s.passengers_waiting,
            })

        lines_info = []
        for l in self.config.lines:
            lines_info.append({
                "name": l.name,
                "total_trips_completed": l.total_trips_completed,
            })

        trains_info = []
        for t in self.config.trains:
            trains_info.append({
                "id": t.train_id,
                "assigned_line": t.assigned_line,
                "current_station": t.current_station,
                "passengers_aboard": t.passengers_aboard,
                "trips_since_maintenance": t.trips_since_maintenance,
                "is_in_maintenance": t.is_in_maintenance,
                "performance_rating": t.performance_rating,
            })

        return {
            "time_period": self.config.time_period,
            "time_counter": self.config.time_counter,
            "total_passengers_served": self.config.total_passengers_served,
            "overall_system_score": self.config.overall_system_score,
            "stations": stations_info,
            "lines": lines_info,
            "trains": trains_info,
        }

    @tool
    def inspect_station(self, station_id: str) -> dict:
        """Get visible information about a station.

        Args:
            station_id: Station ID such as 'S-01'.

        Returns:
            Dictionary with name, zone, passengers_waiting,
            waiting_passenger_destinations, cumulative_passengers_generated,
            and overcrowded status.
            Returns 'Unknown station.' if station not found.
        """
        station = self._station_by_id(station_id)
        if station is None:
            return {"error": "Unknown station."}

        return {
            "name": station.name,
            "zone": station.zone,
            "passengers_waiting": station.passengers_waiting,
            "waiting_passenger_destinations": dict(station.waiting_passenger_destinations),
            "cumulative_passengers_generated": station.cumulative_passengers_generated,
            "overcrowded": station.overcrowded,
        }

    @tool
    def inspect_line(self, line_name: str) -> dict:
        """Get information about a subway line.

        Args:
            line_name: One of 'Red', 'Blue', 'Green'.

        Returns:
            If route not yet mapped: message indicating line exists but unmapped.
            If mapped: name, stations_in_order, total_trips_completed.
            Returns 'Unknown line.' if line not found.
        """
        line = self._get_line(line_name)
        if line is None:
            return {"error": "Unknown line."}

        if not line.route_mapped:
            return {
                "message": f"Line {line_name} exists but its route has not yet been mapped. "
                           f"Dispatch a train on this line to discover stations."
            }

        return {
            "name": line.name,
            "stations_in_order": list(line.stations_in_order),
            "total_trips_completed": line.total_trips_completed,
        }

    @tool
    def inspect_train(self, train_id: str) -> dict:
        """Get visible information about a train.

        Args:
            train_id: Train ID such as 'T-01'.

        Returns:
            Dictionary with assigned_line, current_station, passengers_aboard,
            trips_since_maintenance, is_in_maintenance, performance_rating.
            Returns 'Unknown train.' if train not found.
        """
        train = self._get_train(train_id)
        if train is None:
            return {"error": "Unknown train."}

        return {
            "assigned_line": train.assigned_line,
            "current_station": train.current_station,
            "passengers_aboard": train.passengers_aboard,
            "trips_since_maintenance": train.trips_since_maintenance,
            "is_in_maintenance": train.is_in_maintenance,
            "performance_rating": train.performance_rating,
        }

    @tool
    def dispatch_train(self, line_name: str, direction: str) -> dict:
        """Dispatch a train on the given line making all local stops.

        Args:
            line_name: Line name to dispatch on ('Red', 'Blue', 'Green').
            direction: 'forward' or 'reverse' relative to the hidden station ordering.

        Returns:
            Trip report with route_visited, boarding/alighting events, travel time,
            passengers delivered, wear condition. Or error message.
        """
        line = self._get_line(line_name)
        if line is None:
            return {"error": f"Unknown line: {line_name}."}

        if direction not in ("forward", "reverse"):
            return {"error": "Direction must be 'forward' or 'reverse'."}

        # Find an available train
        available = [t for t in self.config.trains
                     if t.assigned_line == line_name
                     and not t.is_in_maintenance
                     and t.current_station is not None]

        if not available:
            return {
                "error": f"No available train on the {line_name} line. "
                         f"Wait for a train to complete its trip or perform maintenance."
            }

        # Pick the one with fewest trips since maintenance
        available.sort(key=lambda t: t.trips_since_maintenance)
        train = available[0]

        report = self._run_trip_simulation(train, line, direction, is_express=False)

        if report.get("breakdown"):
            return {
                "message": f"Train {train.train_id} broke down between stations. "
                           f"It has been towed to the depot and must be sent for maintenance "
                           f"before it can run again."
            }

        return {
            "train_id": report["train_id"],
            "route_visited": report["route_visited"],
            "stations_skipped": report["stations_skipped"],
            "boarding_events": report["boarding_events"],
            "alighting_events": report["alighting_events"],
            "total_travel_time": report["total_travel_time"],
            "passengers_delivered": report["passengers_delivered"],
            "wear_condition": report["wear_condition"],
        }

    @tool
    def dispatch_express(self, line_name: str, direction: str) -> dict:
        """Dispatch an express train on the given line, skipping express-skip stations.

        Args:
            line_name: Line name to dispatch on ('Red', 'Blue', 'Green').
            direction: 'forward' or 'reverse'.

        Returns:
            Trip report with stations_skipped populated, or message if line has no express.
        """
        line = self._get_line(line_name)
        if line is None:
            return {"error": f"Unknown line: {line_name}."}

        if not line.has_express_variant:
            return {"message": "This line does not appear to have express service."}

        if direction not in ("forward", "reverse"):
            return {"error": "Direction must be 'forward' or 'reverse'."}

        # Find an available train
        available = [t for t in self.config.trains
                     if t.assigned_line == line_name
                     and not t.is_in_maintenance
                     and t.current_station is not None]

        if not available:
            return {
                "error": f"No available train on the {line_name} line. "
                         f"Wait for a train to complete its trip or perform maintenance."
            }

        available.sort(key=lambda t: t.trips_since_maintenance)
        train = available[0]

        report = self._run_trip_simulation(train, line, direction, is_express=True)

        if report.get("breakdown"):
            return {
                "message": f"Train {train.train_id} broke down between stations. "
                           f"It has been towed to the depot and must be sent for maintenance "
                           f"before it can run again."
            }

        return {
            "train_id": report["train_id"],
            "route_visited": report["route_visited"],
            "stations_skipped": report["stations_skipped"],
            "boarding_events": report["boarding_events"],
            "alighting_events": report["alighting_events"],
            "total_travel_time": report["total_travel_time"],
            "passengers_delivered": report["passengers_delivered"],
            "wear_condition": report["wear_condition"],
        }

    @tool
    def schedule_maintenance(self, train_id: str) -> dict:
        """Send a train for maintenance.

        Args:
            train_id: Train ID to send for maintenance.

        Returns:
            Message confirming maintenance scheduling.
        """
        train = self._get_train(train_id)
        if train is None:
            return {"error": "Unknown train."}

        if train.is_in_maintenance:
            return {"message": f"Train {train_id} is already in maintenance."}

        train.is_in_maintenance = True
        train.current_station = None
        self.config.maintenance_timers[train_id] = 3

        return {"message": f"Train {train_id} sent for maintenance. Will be ready in 3 time periods."}

    @tool
    def check_travel_time(self, origin: str, destination: str, line_name: str) -> dict:
        """Check estimated travel time between two stations on a line.

        Args:
            origin: Origin station name.
            destination: Destination station name.
            line_name: Line name.

        Returns:
            Estimated travel time in minutes, or an error message.
        """
        line = self._get_line(line_name)
        if line is None:
            return {"error": "Unknown line."}

        if not line.route_mapped:
            return {"error": "Cannot estimate — the line's route is not yet fully mapped."}

        if origin not in line.stations_in_order or destination not in line.stations_in_order:
            return {"error": "These stations are not both served by this line."}

        origin_idx = line.stations_in_order.index(origin)
        dest_idx = line.stations_in_order.index(destination)
        segments = abs(dest_idx - origin_idx)

        base_time = self._get_segment_time(line)
        estimated_time = int(segments * base_time)

        return {"estimated_travel_time": estimated_time}

    @tool
    def check_merge_points(self) -> dict:
        """Check known shared/transfer stations discovered so far.

        Returns:
            Message listing known shared stations.
        """
        # Determine known transfer stations using the stored is_transfer_station field
        # and only include those whose serving lines have been mapped
        known_transfers = []
        for s in self.config.stations:
            if s.is_transfer_station:
                # Verify at least two mapped lines serve this station
                serving_mapped = [l.name for l in self.config.lines
                                  if l.route_mapped and s.name in l.stations_in_order]
                if len(serving_mapped) >= 2:
                    known_transfers.append(s.name)

        if known_transfers:
            return {
                "message": f"Known shared stations: {known_transfers}. "
                           f"No other merge points have been discovered yet."
            }
        else:
            return {"message": "No merge points have been discovered yet."}

    @tool
    def advance_time(self, steps: int = 1) -> dict:
        """Advance the simulation by a number of time steps.

        Args:
            steps: Number of steps to advance (1-5). Default 1.

        Returns:
            Narrative describing what happened.
        """
        steps = max(1, min(5, steps))

        total_new_passengers = 0
        maintenance_completed = []
        maintenance_remaining = 0
        elevated_wait_stations = 0

        for _ in range(steps):
            # 1. Increment time counter
            self.config.time_counter += 1
            if self.config.time_counter >= 10:
                self.config.time_counter = 0
                self.config.period_advance_count += 1
                period_idx = self.config.period_advance_count % len(PERIOD_CYCLE)
                self.config.time_period = PERIOD_CYCLE[period_idx]

            # 2. Generate passengers
            period_mult = self._get_period_multiplier()
            for station in self.config.stations:
                base_rate = ZONE_BASE_RATE.get(station.zone, 1)
                new_pax = max(0, int(base_rate * period_mult))
                if new_pax > 0:
                    # Generate passengers with destinations
                    rng = random.Random(f"gen_{station.station_id}_{self.config.period_advance_count}_{self.config.time_counter}")
                    generated = 0
                    for _ in range(new_pax):
                        dest = self._choose_destination_station(station, rng)
                        station.waiting_passenger_destinations[dest] = \
                            station.waiting_passenger_destinations.get(dest, 0) + 1
                        generated += 1
                    station.passengers_waiting = sum(station.waiting_passenger_destinations.values())
                    station.cumulative_passengers_generated += generated
                    station.overcrowded = station.passengers_waiting >= 12
                    total_new_passengers += generated

            # 3. Decrement maintenance timers
            completed_trains = []
            for train_id in list(self.config.maintenance_timers.keys()):
                self.config.maintenance_timers[train_id] -= 1
                if self.config.maintenance_timers[train_id] <= 0:
                    completed_trains.append(train_id)
                    del self.config.maintenance_timers[train_id]
                    # Reset the train
                    train = self._get_train(train_id)
                    if train:
                        train.is_in_maintenance = False
                        train.wear_level = 0.0
                        train.trips_since_maintenance = 0
                        train.performance_rating = "excellent"
                        train.affected_by_delay = False
                        # Place it at its line's first station
                        line = self._get_line(train.assigned_line)
                        if line and line.stations_in_order:
                            first_station_name = line.stations_in_order[0]
                            train.current_station = self._station_name_to_id(first_station_name)
                        maintenance_completed.append(train_id)
            maintenance_remaining = len(self.config.maintenance_timers)

            # 4. Decay passenger satisfaction
            for station in self.config.stations:
                if station.passengers_waiting > 0:
                    # Satisfaction decays proportionally to waiting passengers
                    decay = 0.02 * min(1.0, station.passengers_waiting / 10.0)
                    station.passenger_satisfaction = max(0.0, station.passenger_satisfaction - decay)
                if station.overcrowded:
                    station.passenger_satisfaction = max(0.0, station.passenger_satisfaction - 0.1)

            # 5. Propagate delays from shared track segments
            # Check if any train on a shared segment has poor/critical performance
            for line in self.config.lines:
                for seg in line.shared_track_segments:
                    # Find lines involved
                    line_a_name = seg["line_a"]
                    line_b_name = seg["line_b"]
                    # Check trains on either line
                    poor_trains_a = [t for t in self.config.trains
                                     if t.assigned_line == line_a_name
                                     and not t.is_in_maintenance
                                     and t.performance_rating in ("poor", "critical")]
                    poor_trains_b = [t for t in self.config.trains
                                     if t.assigned_line == line_b_name
                                     and not t.is_in_maintenance
                                     and t.performance_rating in ("poor", "critical")]
                    # If there are poor trains on one line, mark the other line's trains
                    if poor_trains_a:
                        for t in self.config.trains:
                            if t.assigned_line == line_b_name and not t.is_in_maintenance:
                                t.affected_by_delay = True
                    if poor_trains_b:
                        for t in self.config.trains:
                            if t.assigned_line == line_a_name and not t.is_in_maintenance:
                                t.affected_by_delay = True

            # 6. Count elevated wait stations
            elevated_wait_stations = sum(1 for s in self.config.stations if s.passengers_waiting >= 12)

        # Update overall system score
        self._compute_overall_system_score()

        # Build narrative
        narrative = (
            f"Time advances to {self.config.time_period}, step {self.config.time_counter}. "
            f"{total_new_passengers} new passengers appeared. "
            f"{sum(s.passengers_waiting for s in self.config.stations)} passengers waiting. "
            f"Maintenance: {len(maintenance_completed)} completed, {maintenance_remaining} remaining. "
            f"{elevated_wait_stations} stations with elevated wait times."
        )

        return {"message": narrative}

    @tool
    def get_system_report(self) -> dict:
        """Get a detailed system report with satisfaction and alerts.

        Returns:
            Dictionary with overall_system_score, station satisfaction labels,
            trains in maintenance, lines' trip counts, and alerts.
        """
        station_satisfactions = []
        alerts = []

        for s in self.config.stations:
            sat = s.passenger_satisfaction
            if sat >= 0.7:
                label = "satisfied"
            elif sat >= 0.5:
                label = "neutral"
            elif sat >= 0.3:
                label = "impatient"
            else:
                label = "angry"
                alerts.append(f"Passenger complaints at {s.name}")

            station_satisfactions.append({
                "name": s.name,
                "satisfaction_label": label,
            })

        trains_in_maint = sum(1 for t in self.config.trains if t.is_in_maintenance)

        lines_info = []
        for l in self.config.lines:
            lines_info.append({
                "name": l.name,
                "total_trips_completed": l.total_trips_completed,
            })

        # Check for delay propagation alerts
        for l in self.config.lines:
            for seg in l.shared_track_segments:
                line_a_name = seg["line_a"]
                line_b_name = seg["line_b"]
                poor_a = any(t.assigned_line == line_a_name and not t.is_in_maintenance
                             and t.performance_rating in ("poor", "critical")
                             for t in self.config.trains)
                poor_b = any(t.assigned_line == line_b_name and not t.is_in_maintenance
                             and t.performance_rating in ("poor", "critical")
                             for t in self.config.trains)
                if poor_a or poor_b:
                    for station_name in seg["stations"]:
                        alert_msg = f"Merge point congestion at {station_name}"
                        if alert_msg not in alerts:
                            alerts.append(alert_msg)

        return {
            "overall_system_score": self.config.overall_system_score,
            "stations": station_satisfactions,
            "trains_in_maintenance": trains_in_maint,
            "lines": lines_info,
            "alerts": alerts,
        }

    @tool
    def record_note(self, note_text: str) -> dict:
        """Record a free-text note.

        Args:
            note_text: Text to record.

        Returns:
            Confirmation message.
        """
        self.config.notes.append(note_text)
        return {"message": "Note recorded."}


TOOL_CLASS = TheMetroMaze
