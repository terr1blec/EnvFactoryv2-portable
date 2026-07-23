"""
ChokePoint — A five-station serial production line simulation enforcing
Goldratt's Five Focusing Steps as a discoverable improvement loop.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_STATIONS = ["cutting", "welding", "painting", "assembly", "qa"]

# Five hidden capacity profiles; index chosen by reset()
STATION_PROFILES = [
    {"cutting": 100, "welding": 50, "painting": 80, "assembly": 60, "qa": 70},   # A — Welding bottleneck
    {"cutting": 110, "welding": 55, "painting": 85, "assembly": 65, "qa": 75},   # B — Welding bottleneck
    {"cutting": 95,  "welding": 60, "painting": 90, "assembly": 55, "qa": 80},   # C — Assembly bottleneck
    {"cutting": 120, "welding": 65, "painting": 70, "assembly": 60, "qa": 85},   # D — Assembly bottleneck
    {"cutting": 90,  "welding": 55, "painting": 100, "assembly": 70, "qa": 65},  # E — QA bottleneck
]

PROFILE_TARGETS = [72, 76, 70, 74, 70]

WIP_CAP = 500
ELEVATION_COST = 30
ELEVATION_INCREMENT = 25
MAX_ELEVATIONS = 3
INITIAL_BUDGET = 120
MIN_RELEASE_RATE = 10
MAX_RELEASE_RATE = 200
MAX_SHIFTS_PER_CALL = 5

# ---------------------------------------------------------------------------
# Pydantic v2 schema
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A single station on the production line."""
    station_id: str = Field(..., description="One of the five station names")
    capacity: int = Field(..., ge=0, description="Hidden processing capacity per shift (never returned)")
    base_capacity: int = Field(..., ge=0, description="Original capacity before any elevations")
    elevation_count: int = Field(default=0, ge=0, le=MAX_ELEVATIONS,
                                 description="How many times this station has been elevated")
    queue_in: int = Field(default=0, ge=0, description="Units in upstream buffer (observable)")
    queue_out: int = Field(default=0, ge=0, description="Units in downstream buffer (observable; same as next station's queue_in)")
    idle_time: float = Field(default=0.0, ge=0.0, le=1.0,
                             description="Fraction of most recent shift spent idle (starved of input)")
    starve_time: float = Field(default=0.0, ge=0.0, le=1.0,
                               description="Fraction of most recent shift spent blocked (downstream buffer full)")
    units_processed: int = Field(default=0, ge=0,
                                 description="Units processed in the most recent shift")
    processing_pattern: List[int] = Field(default=[],
                                          description="Rolling history of units_processed over last 5 shifts")


class ProductionLine(BaseModel):
    """Singleton holding the global production-line state."""
    cycle: int = Field(default=0, ge=0, description="Number of completed shifts")
    shift_throughput: int = Field(default=0, ge=0,
                                  description="Finished units from QA in the most recent shift")
    cumulative_throughput: int = Field(default=0, ge=0,
                                       description="Total finished units across all completed shifts")
    total_wip: int = Field(default=0, ge=0, description="Sum of units in all inter-station buffers")
    wip_cap: int = Field(default=WIP_CAP, ge=0,
                         description="Hidden cap on total WIP; spoilage accrues when exceeded (never returned)")
    spoilage_cost: int = Field(default=0, ge=0,
                               description="Cumulative spoilage cost from exceeding wip_cap")
    budget: int = Field(default=INITIAL_BUDGET, ge=0,
                        description="Remaining capital budget for elevation and spoilage")
    release_rate: int = Field(default=50, ge=MIN_RELEASE_RATE, le=MAX_RELEASE_RATE,
                              description="Units released into Cutting per shift")
    target_throughput: int = Field(default=72, ge=0,
                                   description="Hidden per-episode throughput target (never returned)")
    target_met: bool = Field(default=False,
                             description="True when running avg over last 3 shifts >= target")
    consecutive_met: int = Field(default=0, ge=0, le=3,
                                 description="Consecutive shifts meeting throughput target")
    last_diagnosis_shift: int = Field(default=-1,
                                      description="Cycle when run_diagnosis was last called")
    last_diagnosis_result: Optional[str] = Field(default=None,
                                                 description="Station flagged by most recent diagnosis, or null")
    # Rolling window for throughput averaging
    throughput_window: List[int] = Field(default=[], description="Last 3 shift_throughput values")
    # Profile-seed counter for deterministic reset cycling
    profile_seed: int = Field(default=0, ge=0, description="Incremented on reset to select next profile")


class ChokePointState(BaseModel):
    """Complete state of the ChokePoint environment."""
    line: ProductionLine = Field(default_factory=ProductionLine,
                                 description="Global production-line state")
    stations: Dict[str, Station] = Field(
        default_factory=lambda: {
            sid: Station(station_id=sid, capacity=0, base_capacity=0)
            for sid in VALID_STATIONS
        },
        description="Five stations keyed by station_id"
    )


DATABASE_SCHEMA = [Station, ProductionLine, ChokePointState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ChokePoint:
    """Five-station serial production line (Cutting→Welding→Painting→Assembly→QA).

    The agent must discover and elevate the system bottleneck through the
    Theory of Constraints improvement cycle while managing WIP and budget.
    """

    def __init__(self, config: dict):
        self.config = ChokePointState(**config)
        # If no profile has been loaded (all capacities are 0), set up defaults
        if all(s.capacity == 0 for s in self.config.stations.values()):
            self._load_profile(0)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_profile(self, index: int):
        """Set station capacities from a profile without resetting run state."""
        profile = STATION_PROFILES[index % len(STATION_PROFILES)]
        target = PROFILE_TARGETS[index % len(PROFILE_TARGETS)]
        line = self.config.line
        line.target_throughput = target
        for sid, cap in profile.items():
            station = self.config.stations[sid]
            station.capacity = cap
            station.base_capacity = cap
            station.elevation_count = 0
            station.queue_in = 0
            station.queue_out = 0
            station.idle_time = 0.0
            station.starve_time = 0.0
            station.units_processed = 0
            station.processing_pattern = []
        line.profile_seed = index

    def _simulate_shift(self):
        """Run one shift of the production line.

        Mutates self.config in place.
        """
        line = self.config.line
        stations_list = [self.config.stations[sid] for sid in VALID_STATIONS]

        # 1. Release raw material into Cutting's input buffer
        stations_list[0].queue_in += line.release_rate

        # 2. Process each station in order
        for i, station in enumerate(stations_list):
            available = station.queue_in
            can_process = min(station.capacity, available)
            station.units_processed = can_process
            station.queue_in -= can_process

            # Send output downstream (or to finished goods for QA)
            if i < 4:
                stations_list[i + 1].queue_in += can_process
                station.queue_out = stations_list[i + 1].queue_in
            else:
                # QA — finished goods
                line.shift_throughput = can_process
                line.cumulative_throughput += can_process
                station.queue_out = 0

            # Compute idle_time and starve_time
            if station.capacity > 0:
                station.idle_time = round(1.0 - (can_process / station.capacity), 4)
                # Clamp to [0.0, 1.0]
                station.idle_time = max(0.0, min(1.0, station.idle_time))
            else:
                station.idle_time = 1.0

            # Starve_time (blocked) — only for non-QA stations
            if i < 4:
                next_units = stations_list[i + 1].units_processed
                if can_process > 0 and next_units < can_process:
                    station.starve_time = round((can_process - next_units) / can_process, 4)
                    station.starve_time = max(0.0, min(1.0, station.starve_time))
                else:
                    station.starve_time = 0.0
            else:
                station.starve_time = 0.0

            # Update processing pattern (rolling window of 5)
            station.processing_pattern.append(can_process)
            if len(station.processing_pattern) > 5:
                station.processing_pattern.pop(0)

        # 3. Update total_wip (sum of all queue_in values)
        line.total_wip = sum(s.queue_in for s in stations_list)

        # 4. Check spoilage
        if line.total_wip > line.wip_cap:
            excess = line.total_wip - line.wip_cap
            spoilage = excess * 2
            line.spoilage_cost += spoilage
            line.budget = max(0, line.budget - spoilage)

        # 5. Update throughput window and consecutive target checks
        window = line.throughput_window
        window.append(line.shift_throughput)
        if len(window) > 3:
            window.pop(0)

        if len(window) >= 3:
            recent_avg = sum(window[-3:]) / 3.0
            if recent_avg >= line.target_throughput:
                line.target_met = True
            else:
                line.target_met = False

        if line.shift_throughput >= line.target_throughput:
            line.consecutive_met += 1
            if line.consecutive_met > 3:
                line.consecutive_met = 3
        else:
            line.consecutive_met = 0

        # 6. Increment cycle
        line.cycle += 1

        # 7. Update queue_out for each station (align with next station's queue_in)
        for i, station in enumerate(stations_list):
            if i < 4:
                station.queue_out = stations_list[i + 1].queue_in
            else:
                station.queue_out = 0

    def _compute_diagnosis(self) -> tuple:
        """Run bottleneck-detection heuristics; return (flagged_station, confidence, signature)."""
        line = self.config.line
        stations = [self.config.stations[sid] for sid in VALID_STATIONS]
        scores: Dict[str, float] = {}
        cycle = line.cycle

        if cycle == 0:
            return None, "error", {}

        # Score each station
        for i, station in enumerate(stations):
            sid = station.station_id
            score = 0.0

            # --- Pattern 3: Working continuously with backlog (strongest signal) ---
            if station.idle_time < 0.05 and station.queue_in > 50:
                score += 4.0
            elif station.idle_time < 0.10 and station.queue_in > 30:
                score += 3.0
            elif station.idle_time < 0.15 and station.queue_in > 20:
                score += 1.5
            elif station.idle_time < 0.20:
                score += 0.5

            # --- Pattern 2: Downstream station shows idle ---
            if i < 4:
                next_s = stations[i + 1]
                if next_s.idle_time > 0.15:
                    score += 2.0
                if next_s.starve_time > 0.10:
                    score += 1.0

            # --- Pattern 4: Spare capacity — eliminate ---
            if station.idle_time > 0.2 and station.starve_time > 0.2:
                score -= 3.0

            # --- Queue-growth trend (only with 2+ shifts of data) ---
            if cycle >= 2 and len(station.processing_pattern) >= 2:
                # If the station consistently processes at/near capacity and queue_in grows
                recent = station.processing_pattern[-2:]
                if recent[1] >= station.capacity * 0.95 and station.queue_in > recent[0]:
                    score += 1.5  # Running flat-out with growing backlog

            # --- Upstream blocking evidence ---
            if i > 0:
                prev_s = stations[i - 1]
                if prev_s.starve_time > 0.10:
                    score += 0.5  # Upstream is blocked → this station may be bottleneck

            scores[sid] = score

        # Determine highest-scoring candidate
        max_score = max(scores.values())
        candidates = [s for s, sc in scores.items() if sc == max_score]

        # Tie-break: lowest idle_time, then highest queue_in
        def tie_key(sid):
            s = self.config.stations[sid]
            return (s.idle_time, -s.queue_in)
        candidates.sort(key=tie_key)
        flagged = candidates[0]

        # Confidence based on data quantity (cycle)
        if cycle == 1:
            confidence = "low"
        elif cycle == 2:
            confidence = "medium"
        else:
            confidence = "high"

        # Build bottleneck signature
        flagged_s = self.config.stations[flagged]
        flagged_idx = VALID_STATIONS.index(flagged)
        downstream_starved = []
        for j in range(flagged_idx + 1, 5):
            if stations[j].idle_time > 0.15:
                downstream_starved.append(VALID_STATIONS[j])
        upstream_blocked = []
        for j in range(0, flagged_idx):
            if stations[j].starve_time > 0.10:
                upstream_blocked.append(VALID_STATIONS[j])

        signature = {
            "queue_growth_front": f"+{flagged_s.queue_in} per shift avg",
            "idle_fraction": flagged_s.idle_time,
            "starve_fraction": flagged_s.starve_time,
            "downstream_starved": downstream_starved,
            "upstream_blocked": upstream_blocked
        }

        return flagged, confidence, signature

    # ------------------------------------------------------------------
    # Agent-facing tools
    # ------------------------------------------------------------------

    @tool
    def run_shift(self, count: int = 1) -> dict:
        """Advance the production line by 1 to 5 shifts.

        Each shift simulates material flow: release_rate units enter Cutting,
        each station processes up to its capacity, and finished units exit QA.
        If total WIP exceeds the hidden cap, spoilage costs reduce budget.

        Args:
            count: Number of shifts to run consecutively (1–5). Default 1.

        Returns:
            Dict with cycle, shifts_run, shift_throughput, cumulative_throughput,
            total_wip, spoilage_cost, budget_remaining, consecutive_target_shifts, target_met.
        """
        if count < 1 or count > MAX_SHIFTS_PER_CALL:
            return {"error": f"count must be between 1 and {MAX_SHIFTS_PER_CALL}"}

        line = self.config.line
        if line.budget <= 0 and not line.target_met:
            return {"error": "Budget exhausted — cannot run further shifts."}

        shifts_run = 0
        for _ in range(count):
            if line.budget <= 0 and not line.target_met:
                break
            self._simulate_shift()
            shifts_run += 1

        return {
            "cycle": line.cycle,
            "shifts_run": shifts_run,
            "shift_throughput": line.shift_throughput,
            "cumulative_throughput": line.cumulative_throughput,
            "total_wip": line.total_wip,
            "spoilage_cost": line.spoilage_cost,
            "budget_remaining": line.budget,
            "consecutive_target_shifts": line.consecutive_met,
            "target_met": line.target_met
        }

    @tool
    def read_wip(self) -> dict:
        """Return a per-station snapshot from the most recently completed shift.

        Returns queue_in, queue_out, idle_time, starve_time, and units_processed
        for each station, plus aggregate totals.

        Args:
            None.

        Returns:
            Dict with cycle, stations dict, total_wip, shift_throughput.
        """
        line = self.config.line
        stations_data = {}
        for sid in VALID_STATIONS:
            s = self.config.stations[sid]
            stations_data[sid] = {
                "queue_in": s.queue_in,
                "queue_out": s.queue_out,
                "idle_time": s.idle_time,
                "starve_time": s.starve_time,
                "units_processed": s.units_processed
            }
        return {
            "cycle": line.cycle,
            "stations": stations_data,
            "total_wip": line.total_wip,
            "shift_throughput": line.shift_throughput
        }

    @tool
    def run_diagnosis(self) -> dict:
        """Analyse production data to identify the bottleneck station.

        Uses Roser et al. bottleneck-walk heuristics on queue growth, idle
        time, and starve time patterns. Requires at least 1 shift to have been
        run.

        Args:
            None.

        Returns:
            Dict with cycle, analysis_shift_range, flagged_station, confidence,
            and bottleneck_signature.
        """
        line = self.config.line
        if line.cycle == 0:
            return {"error": "Cannot diagnose — run at least one shift first."}

        flagged, confidence, signature = self._compute_diagnosis()

        if flagged is None:
            return {"error": "Cannot diagnose — run at least one shift first."}

        # Update diagnosis tracking
        line.last_diagnosis_shift = line.cycle
        line.last_diagnosis_result = flagged

        # Analysis range
        start = max(1, line.cycle - 2)
        analysis_range = list(range(start, line.cycle + 1))

        return {
            "cycle": line.cycle,
            "analysis_shift_range": analysis_range,
            "flagged_station": flagged,
            "confidence": confidence,
            "bottleneck_signature": signature
        }

    @tool
    def elevate_station(self, station_id: str) -> dict:
        """Spend budget to increase a station's hidden capacity by +25 units/shift.

        Preconditions:
        - station_id must be valid.
        - A diagnosis must have been run (last_diagnosis_result is not null).
        - The station must match the most recent diagnosis flag.
        - No additional shifts may have been run since the diagnosis.
        - Budget >= 30.
        - Station has been elevated fewer than 3 times.

        Args:
            station_id: One of 'cutting', 'welding', 'painting', 'assembly', 'qa'.

        Returns:
            Dict with station, elevation_count, budget_remaining, message.
            On failure returns an error dict with state unchanged.
        """
        line = self.config.line

        if station_id not in VALID_STATIONS:
            return {"error": f"Invalid station '{station_id}'. Must be one of {VALID_STATIONS}."}

        if line.last_diagnosis_result is None:
            return {
                "error": "No diagnosis data available. Run run_diagnosis after a shift "
                         "to identify the bottleneck before elevating."
            }

        if line.last_diagnosis_result != station_id:
            return {
                "error": f"Elevation of {station_id} refused. The most recent diagnosis "
                         f"flagged {line.last_diagnosis_result} as the constraint. Only "
                         "the diagnosed constraint may be elevated."
            }

        if line.last_diagnosis_shift < line.cycle:
            return {
                "error": "Diagnosis data is stale. Run run_diagnosis again after the "
                         "most recent shift."
            }

        if line.budget < ELEVATION_COST:
            return {
                "error": f"Insufficient budget ({line.budget}) — elevation costs {ELEVATION_COST}."
            }

        station = self.config.stations[station_id]
        if station.elevation_count >= MAX_ELEVATIONS:
            return {
                "error": f"{station_id} has already been elevated {MAX_ELEVATIONS} times "
                         "and cannot be further upgraded."
            }

        # Perform elevation
        station.capacity += ELEVATION_INCREMENT
        station.elevation_count += 1
        line.budget -= ELEVATION_COST

        return {
            "station": station_id,
            "elevation_count": station.elevation_count,
            "new_capacity_estimate": None,
            "budget_remaining": line.budget,
            "message": f"{station_id.capitalize()} capacity increased. Run shifts to see the effect."
        }

    @tool
    def set_release_rate(self, rate: int) -> dict:
        """Set the number of units released into Cutting per shift.

        Args:
            rate: Units per shift (10–200).

        Returns:
            Dict with the new release_rate and a confirmation message.
        """
        if rate < MIN_RELEASE_RATE or rate > MAX_RELEASE_RATE:
            return {
                "error": f"Release rate must be between {MIN_RELEASE_RATE} and {MAX_RELEASE_RATE}."
            }
        self.config.line.release_rate = rate
        return {
            "release_rate": rate,
            "message": f"Release rate set to {rate} units/shift."
        }

    @tool
    def get_financials(self) -> dict:
        """Return current budget, spoilage costs, and throughput summary.

        Args:
            None.

        Returns:
            Dict with budget_remaining, budget_spent_on_elevations, spoilage_cost,
            cumulative_throughput, total_shifts_run, avg_throughput_per_shift,
            target_throughput, consecutive_target_shifts.
        """
        line = self.config.line
        total_elevation_spend = sum(
            s.elevation_count * ELEVATION_COST
            for s in self.config.stations.values()
        )
        avg_tp = round(line.cumulative_throughput / max(1, line.cycle), 1)
        return {
            "budget_remaining": line.budget,
            "budget_spent_on_elevations": total_elevation_spend,
            "spoilage_cost": line.spoilage_cost,
            "cumulative_throughput": line.cumulative_throughput,
            "total_shifts_run": line.cycle,
            "avg_throughput_per_shift": avg_tp,
            "target_throughput": line.target_throughput,
            "consecutive_target_shifts": line.consecutive_met
        }

    @tool
    def reset(self) -> dict:
        """Reset the environment to its initial state with a new capacity profile.

        Cycles through the available station-capacity profiles deterministically.

        Args:
            None.

        Returns:
            Dict with status, new_target_throughput, initial_budget.
        """
        # Determine next profile index
        next_seed = self.config.line.profile_seed + 1
        profile_idx = next_seed % len(STATION_PROFILES)

        # Reset line state
        self.config.line = ProductionLine()
        # Reset stations data (zero everything)
        for sid in VALID_STATIONS:
            self.config.stations[sid] = Station(station_id=sid, capacity=0, base_capacity=0)

        # Load the new profile
        self._load_profile(profile_idx)

        return {
            "status": "reset complete",
            "new_target_throughput": self.config.line.target_throughput,
            "initial_budget": INITIAL_BUDGET
        }


TOOL_CLASS = ChokePoint
