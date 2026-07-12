from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Station capacity profiles (selected deterministically by profile_index)
# ---------------------------------------------------------------------------
PROFILES = [
    {"cutting": 100, "welding": 50, "painting": 80, "assembly": 60, "qa": 70, "target": 72},
    {"cutting": 110, "welding": 55, "painting": 85, "assembly": 65, "qa": 75, "target": 76},
    {"cutting": 95,  "welding": 60, "painting": 90, "assembly": 55, "qa": 80, "target": 70},
    {"cutting": 120, "welding": 65, "painting": 70, "assembly": 60, "qa": 85, "target": 74},
    {"cutting": 90,  "welding": 55, "painting": 100, "assembly": 70, "qa": 65, "target": 70},
]

STATION_NAMES = ["cutting", "welding", "painting", "assembly", "qa"]
WIP_CAP = 500          # hidden
ELEVATION_COST = 30
ELEVATION_INCREMENT = 25
MAX_ELEVATIONS_PER_STATION = 3
INITIAL_BUDGET = 120

# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Station(BaseModel):
    """A single station on the production line.

    Capacity fields are excluded from model_dump() so the agent cannot read them.
    They are reconstructed on load from profile_index + elevation_count.
    """
    station_id: str = Field(..., pattern=r"^(cutting|welding|painting|assembly|qa)$",
                            description="Unique station identifier")
    capacity: Optional[int] = Field(default=None, exclude=True,
                                    description="Hidden processing capacity, never returned directly")

    elevation_count: int = Field(default=0, ge=0, le=3,
                                 description="Number of times this station has been elevated")
    queue_in: int = Field(default=0, ge=0,
                          description="Units waiting in the buffer immediately upstream")
    queue_out: int = Field(default=0, ge=0,
                           description="Units waiting in the buffer immediately downstream")
    idle_time: float = Field(default=0.0, ge=0.0, le=1.0,
                             description="Fraction of the most recent shift this station spent idle (no input)")
    starve_time: float = Field(default=0.0, ge=0.0, le=1.0,
                               description="Fraction of the most recent shift this station spent starved (blocked downstream)")
    units_processed: int = Field(default=0, ge=0,
                                 description="Units processed in the most recent shift")
    processing_pattern: List[int] = Field(default=[],
                                          description="Rolling history of units_processed over last 5 shifts (internal)")


class DiagnosisRecord(BaseModel):
    """A single diagnosis event."""
    diagnosis_id: int = Field(..., ge=0, description="Auto-incrementing diagnosis ID")
    shift: int = Field(..., ge=0, description="Cycle at which this diagnosis was made")
    flagged_station: str = Field(..., pattern=r"^(cutting|welding|painting|assembly|qa)$",
                                 description="Station identified as the likely bottleneck")
    confidence: str = Field(..., pattern=r"^(low|medium|high)$",
                            description="How clear the bottleneck signal was")
    bottleneck_signature: dict = Field(default={},
                                       description="WIP and idle-time patterns that triggered the flag")


class ProductionLine(BaseModel):
    """Top-level scenario model holding the full production-line state."""
    # -- counters --
    cycle: int = Field(default=0, ge=0,
                       description="Number of completed shifts (incremented by run_shift)")
    shift_throughput: int = Field(default=0, ge=0,
                                  description="Finished units that cleared QA in the most recent shift")
    cumulative_throughput: int = Field(default=0, ge=0,
                                       description="Total finished units across all completed shifts")
    total_wip: int = Field(default=0, ge=0,
                           description="Sum of all units currently in all inter-station buffers")

    # -- budget / spoilage --
    spoilage_cost: int = Field(default=0, ge=0,
                               description="Cumulative spoilage cost incurred so far")
    budget: int = Field(default=INITIAL_BUDGET, ge=0,
                        description="Remaining capital budget for elevation and spoilage")

    # -- release / target --
    release_rate: int = Field(default=50, ge=10, le=200,
                              description="Units released into Cutting per shift")
    target_throughput: int = Field(default=72, ge=1,
                                   description="Sustained throughput target (over 3 consecutive shifts)")
    target_met: bool = Field(default=False,
                             description="True when running average over last 3 shifts >= target_throughput")
    consecutive_met: int = Field(default=0, ge=0, le=3,
                                 description="Count of consecutive shifts meeting the target")

    # -- diagnosis state --
    last_diagnosis_shift: int = Field(default=-1, ge=-1,
                                      description="Cycle when run_diagnosis was last called (-1 = never)")
    last_diagnosis_result: Optional[str] = Field(default=None,
                                                  description="Station flagged by the most recent diagnosis, or null")
    diagnosis_counter: int = Field(default=0, ge=0,
                                   description="Auto-increment counter for diagnosis IDs")
    diagnosis_history: List[DiagnosisRecord] = Field(default=[],
                                                     description="Append-only log of all diagnosis calls")

    # -- stations --
    stations: Dict[str, Station] = Field(default={},
                                         description="Five station models keyed by station_id")

    # -- internal (profile selection) --
    profile_index: int = Field(default=0, ge=0,
                               description="Index into PROFILES used on init / reset")

    # -- rolling throughput for target check --
    recent_throughputs: List[int] = Field(default=[],
                                          description="Last 3 shift_throughput values for target check")


DATABASE_SCHEMA = [Station, DiagnosisRecord, ProductionLine]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ChokePoint:
    """A serial production line simulation enforcing Goldratt's Five Focusing Steps."""

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        if not config:
            config = {}
        if "profile_index" not in config:
            config["profile_index"] = 0
        self.config = ProductionLine(**config)
        # Rebuild capacities if they were excluded from serialisation
        self._ensure_capacities()

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _ensure_capacities(self) -> None:
        """Ensure all stations have valid capacity values.

        Three cases:
        1. Stations dict is empty — initialise from profile_index.
        2. Stations exist but capacity is None (restored from model_dump)
           — rebuild capacities from profile_index + elevation_count.
        3. Stations exist with capacity already set — no action.
        """
        stations = self.config.stations
        if not stations:
            self._init_from_profile(self.config.profile_index)
            return

        first = next(iter(stations.values())) if stations else None
        if first is not None and first.capacity is not None:
            return  # Already populated (normal initialisation)

        # Rebuild capacities from profile, applying any accumulated elevations
        profile = PROFILES[self.config.profile_index % len(PROFILES)]
        for name in STATION_NAMES:
            stn = stations[name]
            base = profile[name]
            stn.capacity = base + stn.elevation_count * ELEVATION_INCREMENT
            if stn.capacity > 200:
                stn.capacity = 200

    def _init_from_profile(self, idx: int) -> None:
        """Set station capacities and target from the profile at given index."""
        profile = PROFILES[idx % len(PROFILES)]
        stations = {}
        for name in STATION_NAMES:
            cap = profile[name]
            stations[name] = Station(
                station_id=name,
                capacity=cap,
                elevation_count=0,
                queue_in=0,
                queue_out=0,
                idle_time=0.0,
                starve_time=0.0,
                units_processed=0,
                processing_pattern=[],
            )
        self.config.stations = stations
        self.config.target_throughput = profile["target"]
        self.config.recent_throughputs = []

    def _reset_state(self, profile_index: int) -> None:
        """Reset all mutable fields while keeping config structure.
        Called by reset() to start a fresh episode."""
        profile = PROFILES[profile_index % len(PROFILES)]
        stations = {}
        for name in STATION_NAMES:
            cap = profile[name]
            stations[name] = Station(
                station_id=name,
                capacity=cap,
                elevation_count=0,
                queue_in=0,
                queue_out=0,
                idle_time=0.0,
                starve_time=0.0,
                units_processed=0,
                processing_pattern=[],
            )
        self.config.stations = stations
        self.config.cycle = 0
        self.config.shift_throughput = 0
        self.config.cumulative_throughput = 0
        self.config.total_wip = 0
        self.config.spoilage_cost = 0
        self.config.budget = INITIAL_BUDGET
        self.config.release_rate = 50
        self.config.target_throughput = profile["target"]
        self.config.target_met = False
        self.config.consecutive_met = 0
        self.config.last_diagnosis_shift = -1
        self.config.last_diagnosis_result = None
        self.config.diagnosis_counter = 0
        self.config.diagnosis_history = []
        self.config.recent_throughputs = []
        self.config.profile_index = profile_index

    def _get_capacity(self, station_id: str) -> int:
        """Return the current (effective) capacity of a station."""
        return self.config.stations[station_id].capacity

    def _compute_spoilage(self, wip_value: int) -> int:
        """Compute spoilage cost when total_wip exceeds the hidden cap."""
        if wip_value > WIP_CAP:
            return (wip_value - WIP_CAP) * 2
        return 0

    def _check_target(self) -> None:
        """Update target_met and consecutive_met based on recent throughputs."""
        recent = self.config.recent_throughputs
        target = self.config.target_throughput
        if len(recent) >= 3:
            # Check the last 3
            last3 = recent[-3:]
            if all(t >= target for t in last3):
                self.config.consecutive_met = 3
                self.config.target_met = True
            else:
                # Count consecutive from the end
                count = 0
                for t in reversed(recent):
                    if t >= target:
                        count += 1
                    else:
                        break
                self.config.consecutive_met = min(count, 3)
                self.config.target_met = (self.config.consecutive_met >= 3)
        elif len(recent) > 0:
            # Less than 3 shifts - check what we have
            count = 0
            for t in reversed(recent):
                if t >= target:
                    count += 1
                else:
                    break
            self.config.consecutive_met = min(count, 3)
            self.config.target_met = (self.config.consecutive_met >= 3)
        else:
            self.config.consecutive_met = 0
            self.config.target_met = False

    def _compute_starve_time(self, idx: int, processed: List[int]) -> float:
        """Compute starve_time (blocked downstream) for station at index idx.
        Processed list is in STATION_NAMES order after completing the shift."""
        if idx >= len(STATION_NAMES) - 1:
            return 0.0  # QA has no downstream
        my_processed = processed[idx]
        next_processed = processed[idx + 1]
        if my_processed > 0 and next_processed < my_processed:
            return round((my_processed - next_processed) / my_processed, 4)
        return 0.0

    def _run_single_shift(self) -> None:
        """Simulate one shift of material flow through all five stations."""
        stations = self.config.stations
        names = STATION_NAMES

        # Step 1: Release raw material into Cutting's input buffer
        release = self.config.release_rate
        stations["cutting"].queue_in += release

        # Step 2: Process each station in order
        processed = []
        for i, name in enumerate(names):
            station = stations[name]
            cap = station.capacity
            avail = station.queue_in
            proc = min(cap, avail)
            station.queue_in -= proc
            # Pass output to next station (except QA)
            if i < len(names) - 1:
                next_name = names[i + 1]
                stations[next_name].queue_in += proc
            # Record units processed
            station.units_processed = proc
            processed.append(proc)
            # Compute idle_time
            if cap > 0:
                station.idle_time = round(1.0 - (proc / cap), 4)
            else:
                station.idle_time = 0.0

        # Step 3: Compute starve_time for each station (needs all processed values)
        for i, name in enumerate(names):
            stations[name].starve_time = self._compute_starve_time(i, processed)

        # Step 4: Update processing_pattern rolling history
        for name in names:
            pat = stations[name].processing_pattern
            pat.append(stations[name].units_processed)
            if len(pat) > 5:
                pat.pop(0)

        # Step 5: Update station-level queue_out to reflect post-process buffer positions
        for i, name in enumerate(names):
            stn = stations[name]
            # queue_out = next station's queue_in (for convenience)
            if i < len(names) - 1:
                next_name = names[i + 1]
                stn.queue_out = stations[next_name].queue_in
            else:
                stn.queue_out = 0

        # Step 6: Compute total_wip
        total_wip = sum(stations[name].queue_in for name in names)
        self.config.total_wip = total_wip

        # Step 6: Compute spoilage and deduct from budget
        spoilage = self._compute_spoilage(total_wip)
        self.config.spoilage_cost += spoilage
        self.config.budget = max(0, self.config.budget - spoilage)

        # Step 7: Record shift throughput (QA's output)
        qa_processed = stations["qa"].units_processed

        # Step 7b: Throughput-based budget recovery (revenue from units sold)
        revenue = qa_processed
        self.config.budget += revenue
        self.config.shift_throughput = qa_processed
        self.config.cumulative_throughput += qa_processed

        # Step 8: Update cycle count
        self.config.cycle += 1

        # Step 9: Update recent throughputs and check target
        self.config.recent_throughputs.append(qa_processed)
        if len(self.config.recent_throughputs) > 5:
            self.config.recent_throughputs = self.config.recent_throughputs[-5:]
        self._check_target()

    # -----------------------------------------------------------------------
    # Diagnosis helpers (bottleneck detection)
    # -----------------------------------------------------------------------

    def _compute_bottleneck_scores(self) -> Dict[str, float]:
        """Score each station as a bottleneck candidate.

        Uses capacity utilisation as the primary signal: the station running closest
        to its capacity limit while downstream stations show starvation is the
        bottleneck. Queue depth is normalised by capacity so that a large queue at
        a high-capacity station does not drown out a moderate queue at a
        low-capacity station.

        Returns dict of station -> score (higher = more likely bottleneck).
        """
        stations = self.config.stations
        names = STATION_NAMES
        scores = {}

        for i, name in enumerate(names):
            stn = stations[name]
            cap = stn.capacity
            proc = stn.units_processed

            # Prevent division by zero
            cap_safe = max(cap, 1)

            # 1. Capacity utilisation (0-1): how hard the station worked this shift
            #    A station processing at 100% of its capacity is a bottleneck candidate.
            utilisation = proc / cap_safe
            util_score = utilisation * 3.0

            # 2. idle_time: low idle means the station was working continuously
            idle_score = (1.0 - stn.idle_time) * 2.0

            # 3. Relative queue depth: queue_in normalised by capacity
            #    A queue of 50 at a station with capacity 50 is critical;
            #    a queue of 50 at a station with capacity 200 is minor.
            rel_queue = min(stn.queue_in / cap_safe, 3.0)
            queue_score = rel_queue * 1.0

            # 4. Downstream starvation: if stations after this one are idle,
            #    this station is constricting the flow.
            downstream_score = 0.0
            for j in range(i + 1, len(names)):
                ds = stations[names[j]]
                if ds.idle_time > 0.15:
                    downstream_score += 0.8
                # If downstream utilisation is substantially below 70% while
                # this station is working at >90%, this station is the constraint.
                ds_util = ds.units_processed / max(ds.capacity, 1)
                if ds_util < 0.70 and utilisation > 0.90:
                    downstream_score += 1.0

            # 5. Starve-time penalty: a station with high starve_time is blocked
            #    by a downstream constraint — it is NOT the bottleneck itself.
            starve_penalty = stn.starve_time * 1.5

            # 6. Upstream blockage: if upstream stations have starve_time > 0,
            #    this station is blocking them (bottleneck signal).
            upstream_blocked_score = 0.0
            for j in range(0, i):
                us = stations[names[j]]
                if us.starve_time > 0.0:
                    upstream_blocked_score += 0.5

            score = (
                util_score
                + idle_score
                + queue_score
                + downstream_score
                - starve_penalty
                + upstream_blocked_score
            )
            scores[name] = round(score, 4)

        return scores

    def _build_bottleneck_signature(self, flagged: str, scores: Dict[str, float]) -> dict:
        """Build a descriptive bottleneck signature for the diagnosis result."""
        stations = self.config.stations
        names = STATION_NAMES
        idx = names.index(flagged)

        # Queue growth estimate
        stn = stations[flagged]
        queue_growth = "+0 per shift avg"
        if len(stn.processing_pattern) >= 2:
            # Rough: compare queue_in over time... we don't track queue_in historically,
            # so use processing pattern as proxy
            if len(stn.processing_pattern) >= 3:
                growth = "+{:.0f} per shift avg".format(stn.queue_in / max(len(stn.processing_pattern), 1))
                queue_growth = growth

        # Downstream stations showing starvation
        downstream_starved = []
        for j in range(idx + 1, len(names)):
            if stations[names[j]].idle_time > 0.1:
                downstream_starved.append(names[j])

        # Upstream stations blocked (starve_time > 0)
        upstream_blocked = []
        for j in range(0, idx):
            if stations[names[j]].starve_time > 0.0:
                upstream_blocked.append(names[j])

        return {
            "queue_growth_front": queue_growth,
            "idle_fraction": stn.idle_time,
            "starve_fraction": stn.starve_time,
            "downstream_starved": downstream_starved,
            "upstream_blocked": upstream_blocked,
        }

    def _determine_confidence(self) -> str:
        """Determine diagnosis confidence based on available shift data."""
        min_shifts = min(
            len(self.config.stations[n].processing_pattern)
            for n in STATION_NAMES
        )
        if min_shifts < 2:
            return "low"
        elif min_shifts < 3:
            return "medium"
        else:
            return "high"

    # -----------------------------------------------------------------------
    # Agent tools
    # -----------------------------------------------------------------------

    @tool
    def run_shift(self, count: int = 1) -> dict:
        """Advance the production line by count shifts (1-5).

        Each shift simulates material flow: release_rate units enter Cutting,
        each station processes up to its capacity, shift_throughput equals QA's output.
        If total_wip exceeds a hidden cap, spoilage cost accrues and reduces budget.

        Args:
            count: Number of shifts to run (1-5).

        Returns:
            Summary of cycle, throughputs, WIP, spoilage, and target progress.
        """
        if not isinstance(count, int) or count < 1 or count > 5:
            return {"error": "count must be between 1 and 5"}

        if self.config.budget <= 0 and not self.config.target_met:
            return {"error": "Budget exhausted — cannot run further shifts."}

        actual_shifts = 0
        for _ in range(count):
            if self.config.budget <= 0 and not self.config.target_met:
                # Stop early if budget exhausted mid-batch
                break
            self._run_single_shift()
            actual_shifts += 1

        return {
            "cycle": self.config.cycle,
            "shifts_run": actual_shifts,
            "shift_throughput": self.config.shift_throughput,
            "cumulative_throughput": self.config.cumulative_throughput,
            "total_wip": self.config.total_wip,
            "spoilage_cost": self.config.spoilage_cost,
            "budget_remaining": self.config.budget,
            "consecutive_target_shifts": self.config.consecutive_met,
            "target_met": self.config.target_met,
        }

    @tool
    def read_wip(self) -> dict:
        """Return a per-station snapshot of queue depths, idle/starve times, and units processed.

        Args: None.

        Returns:
            Per-station data and summary from the most recently completed shift.
        """
        stations = self.config.stations
        station_data = {}
        for name in STATION_NAMES:
            stn = stations[name]
            station_data[name] = {
                "queue_in": stn.queue_in,
                "queue_out": stn.queue_out,
                "idle_time": stn.idle_time,
                "starve_time": stn.starve_time,
                "units_processed": stn.units_processed,
            }
        return {
            "cycle": self.config.cycle,
            "stations": station_data,
            "total_wip": self.config.total_wip,
            "shift_throughput": self.config.shift_throughput,
        }

    @tool
    def run_diagnosis(self) -> dict:
        """Analyse production data to flag the most likely bottleneck station.

        Requires at least one shift run; with 2+ shifts confidence improves,
        with 3+ shifts confidence is high. If no shift has been run yet, returns an error.
        If no new shift since last diagnosis, returns the previous result (stale).

        Args: None.

        Returns:
            Flagged station, confidence, and bottleneck signature.
        """
        if self.config.cycle == 0:
            return {"error": "Cannot diagnose — run at least one shift first."}

        # If no new shift since last diagnosis, return stale result
        if self.config.last_diagnosis_shift == self.config.cycle and self.config.last_diagnosis_result is not None:
            # Return previous diagnosis result from history
            prev = None
            if self.config.diagnosis_history:
                prev = self.config.diagnosis_history[-1]
            return {
                "cycle": self.config.cycle,
                "analysis_shift_range": list(range(
                    max(1, self.config.cycle - 4),
                    self.config.cycle + 1
                )),
                "flagged_station": self.config.last_diagnosis_result,
                "confidence": prev.confidence if prev else self._determine_confidence(),
                "bottleneck_signature": prev.bottleneck_signature if prev else {},
                "note": "No new shifts since last diagnosis — result is stale.",
            }

        # Compute scores
        scores = self._compute_bottleneck_scores()
        # Sort by score descending, break ties by station order
        sorted_stations = sorted(scores.items(), key=lambda x: (-x[1], self.config.stations[x[0]].capacity))
        flagged = sorted_stations[0][0]

        confidence = self._determine_confidence()
        signature = self._build_bottleneck_signature(flagged, scores)

        # Record the diagnosis
        self.config.diagnosis_counter += 1
        diag_id = self.config.diagnosis_counter
        record = DiagnosisRecord(
            diagnosis_id=diag_id,
            shift=self.config.cycle,
            flagged_station=flagged,
            confidence=confidence,
            bottleneck_signature=signature,
        )
        self.config.diagnosis_history.append(record)
        self.config.last_diagnosis_shift = self.config.cycle
        self.config.last_diagnosis_result = flagged

        shift_range = list(range(
            max(1, self.config.cycle - min(len(self.config.stations["cutting"].processing_pattern), 5) + 1),
            self.config.cycle + 1
        ))

        return {
            "cycle": self.config.cycle,
            "analysis_shift_range": shift_range,
            "flagged_station": flagged,
            "confidence": confidence,
            "bottleneck_signature": signature,
        }

    @tool
    def elevate_station(self, station_id: str) -> dict:
        """Spend 30 budget to increase the hidden capacity of a station by 25 units/shift.

        Preconditions:
        - The station must have been flagged by the most recent run_diagnosis
          at the current cycle (stale diagnosis refused).
        - The station must not already be elevated 3 times.
        - Budget must be at least 30.

        Args:
            station_id: One of cutting, welding, painting, assembly, qa.

        Returns:
            Station name, elevation count, budget remaining, message.
        """
        # Validate station_id
        if station_id not in STATION_NAMES:
            return {"error": f"Invalid station_id '{station_id}'. Must be one of: {', '.join(STATION_NAMES)}."}

        # Check diagnosis exists
        if self.config.last_diagnosis_result is None:
            return {"error": "No diagnosis data available. Run run_diagnosis after a shift to identify the bottleneck before elevating."}

        # Check diagnosis is not stale
        if self.config.last_diagnosis_shift < self.config.cycle:
            return {"error": "Diagnosis data is stale. Run run_diagnosis again after the most recent shift."}

        # Check the flagged station matches
        if self.config.last_diagnosis_result != station_id:
            return {
                "error": (
                    f"Elevation of {station_id} refused. The most recent diagnosis "
                    f"flagged {self.config.last_diagnosis_result} as the constraint. "
                    "Only the diagnosed constraint may be elevated."
                )
            }

        # Check budget
        if self.config.budget < ELEVATION_COST:
            return {"error": f"Insufficient budget ({self.config.budget}) — elevation costs {ELEVATION_COST}."}

        # Check max elevations
        stn = self.config.stations[station_id]
        if stn.elevation_count >= MAX_ELEVATIONS_PER_STATION:
            return {"error": f"{station_id} has already been elevated {MAX_ELEVATIONS_PER_STATION} times and cannot be further upgraded."}

        # Perform elevation
        stn.elevation_count += 1
        stn.capacity += ELEVATION_INCREMENT
        self.config.budget -= ELEVATION_COST

        return {
            "station": station_id,
            "elevation_count": stn.elevation_count,
            "new_capacity_estimate": None,
            "budget_remaining": self.config.budget,
            "message": f"{station_id.capitalize()} capacity increased. Run shifts to see the effect.",
        }

    @tool
    def set_release_rate(self, rate: int) -> dict:
        """Set the release rate for future shifts (10-200).

        Args:
            rate: Units to release into Cutting per shift (10-200).

        Returns:
            New release rate and confirmation message.
        """
        if not isinstance(rate, int) or rate < 10 or rate > 200:
            return {"error": "Release rate must be between 10 and 200."}

        self.config.release_rate = rate
        return {
            "release_rate": rate,
            "message": f"Release rate set to {rate} units/shift.",
        }

    @tool
    def get_financials(self) -> dict:
        """Return budget, spoilage costs, throughput summary, and target progress.

        Args: None.

        Returns:
            Financial and throughput summary.
        """
        total_shifts = self.config.cycle
        avg_throughput = 0.0
        if total_shifts > 0:
            avg_throughput = round(self.config.cumulative_throughput / total_shifts, 1)

        return {
            "budget_remaining": self.config.budget,
            "budget_spent_on_elevations": sum(
                stn.elevation_count * ELEVATION_COST
                for stn in self.config.stations.values()
            ),
            "spoilage_cost": self.config.spoilage_cost,
            "cumulative_throughput": self.config.cumulative_throughput,
            "total_shifts_run": total_shifts,
            "avg_throughput_per_shift": avg_throughput,
            "target_throughput": self.config.target_throughput,
            "consecutive_target_shifts": self.config.consecutive_met,
        }

    @tool
    def reset(self) -> dict:
        """Reset the environment with a fresh profile (deterministic cycling through profiles).

        Args: None.

        Returns:
            Confirmation with new target throughput and initial budget.
        """
        next_idx = (self.config.profile_index + 1) % len(PROFILES)
        self._reset_state(next_idx)
        return {
            "status": "reset complete",
            "new_target_throughput": self.config.target_throughput,
            "initial_budget": INITIAL_BUDGET,
        }


TOOL_CLASS = ChokePoint
