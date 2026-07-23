"""Power Grid Management Environment.

A simulation where an agent manages a regional power grid through
15-minute dispatch intervals, balancing generation, transmission constraints,
and demand.
"""

from pydantic import BaseModel, Field
from typing import Dict, List

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class TransmissionLine(BaseModel):
    """A transmission line connecting two buses with a static rating."""
    id: str = Field(..., description="Unique line identifier (e.g. 'LINE-NC')")
    rating_mva: float = Field(..., ge=0, description="Static thermal rating in MVA")
    status: str = Field(default="active", pattern=r"^(active|outaged)$",
                        description="Operational status")
    flow_mw: float = Field(default=0.0, description="Current power flow in MW")


class Generator(BaseModel):
    """A dispatchable or non-dispatchable generator."""
    id: str = Field(..., description="Generator identifier")
    gen_type: str = Field(..., description="Type: nuclear/coal/gas/hydro/solar/wind")
    capacity_mw: float = Field(..., ge=0, description="Maximum output in MW")
    min_output_mw: float = Field(..., ge=0, description="Minimum stable output in MW")
    current_output_mw: float = Field(default=0.0, ge=0,
                                     description="Current dispatch level in MW")
    status: str = Field(default="active", pattern=r"^(active|shutdown)$",
                        description="Commitment status")
    min_up_time: int = Field(default=0, ge=0, exclude=True,
                             description="Minimum intervals to stay on after start")
    min_down_time: int = Field(default=0, ge=0, exclude=True,
                               description="Minimum intervals to stay off after shutdown")
    up_time: int = Field(default=0, ge=0,
                         description="Consecutive intervals active")
    down_time: int = Field(default=0, ge=0,
                           description="Consecutive intervals offline")
    ramp_rate_mw_per_interval: float = Field(default=999.0, ge=0, exclude=True,
                                             description="Max MW change per 15-min interval")


class Battery(BaseModel):
    """A battery energy storage system."""
    id: str = Field(..., description="Battery identifier")
    capacity_mwh: float = Field(..., ge=0, description="Energy capacity in MWh")
    current_charge_mwh: float = Field(default=0.0, ge=0,
                                      description="Current stored energy")
    max_charge_rate_mw: float = Field(..., ge=0,
                                      description="Maximum charge power in MW")
    max_discharge_rate_mw: float = Field(..., ge=0,
                                         description="Maximum discharge power in MW")
    efficiency: float = Field(default=0.85, ge=0, le=1, exclude=True,
                              description="Round-trip efficiency")


class Load(BaseModel):
    """A demand center drawing power from the grid."""
    id: str = Field(..., description="Load identifier (e.g. 'CITY-1')")
    base_load_mw: float = Field(..., ge=0, description="Peak / nominal load in MW")
    current_load_mw: float = Field(default=0.0, ge=0,
                                   description="Current draw in MW")


class GridState(BaseModel):
    """Top-level model: the complete power-grid simulation state."""
    current_time: str = Field(default="00:00",
                              description="Current clock time (HH:MM, 24-hour)")
    current_interval: int = Field(default=1, ge=1,
                                  description="Current 15-min interval number")
    max_intervals: int = Field(default=24, ge=1,
                               description="Intervals to survive for win (reduced for verifiability)")
    grid_stable: bool = Field(default=True,
                              description="Whether the grid is currently stable")
    collapsed: bool = Field(default=False,
                            description="Whether the grid has collapsed (game over)")
    intervals_survived: int = Field(default=0, ge=0,
                                    description="Consecutive intervals survived")

    # Infrastructure
    lines: Dict[str, TransmissionLine] = Field(
        default={},
        description="Transmission lines keyed by line ID"
    )
    generators: Dict[str, Generator] = Field(
        default={},
        description="Generators keyed by generator ID"
    )
    batteries: Dict[str, Battery] = Field(
        default={},
        description="Battery storage units keyed by ID"
    )
    loads: Dict[str, Load] = Field(
        default={},
        description="Load centers keyed by load ID"
    )

    # Reference / auxiliary data
    ambient_temp_c: float = Field(default=15.0,
                                  description="Current ambient temperature in Celsius")
    wind_speed_mps: float = Field(default=3.0,
                                  description="Current wind speed in m/s")

    # Hourly load profile multipliers (fraction of base load per hour 0-23)
    load_profile: Dict[int, float] = Field(
        default={
            0: 0.55, 1: 0.50, 2: 0.48, 3: 0.46, 4: 0.45, 5: 0.50,
            6: 0.60, 7: 0.72, 8: 0.82, 9: 0.90, 10: 0.95, 11: 0.98,
            12: 1.00, 13: 0.99, 14: 0.97, 15: 0.96, 16: 0.97, 17: 1.00,
            18: 0.98, 19: 0.95, 20: 0.90, 21: 0.85, 22: 0.75, 23: 0.65
        },
        description="Load multiplier by hour of day (fraction of base load)"
    )

    # Overload tracking: consecutive intervals each active line is over 100% rating
    overload_counters: Dict[str, int] = Field(
        default={},
        description="Consecutive overloaded intervals per line"
    )
    tripped_lines: List[str] = Field(
        default=[],
        description="Lines that have tripped due to overload during the current interval"
    )

    # Dynamic rating temperature factor coefficients for each line
    # formula: factor = A + B * temp + C * wind
    line_temp_coeffs: Dict[str, Dict[str, float]] = Field(
        default={
            "LINE-NC": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-CS": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-CI": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-SI": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-NI": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-N1": {"A": 0.95, "B": 0.005, "C": 0.02},
            "LINE-N2": {"A": 0.95, "B": 0.005, "C": 0.02},
        },
        description="Temperature-factor coefficients per line: factor = A + B*T + C*wind",
        exclude=True
    )


DATABASE_SCHEMA = [
    TransmissionLine, Generator, Battery, Load, GridState
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PowerGrid:
    """Regional power grid management environment.

    The agent dispatches generation, manages transmission constraints,
    and keeps the grid stable through a series of 15-minute intervals.
    Win condition: survive `max_intervals` intervals without grid collapse.
    """

    def __init__(self, config: dict):
        """Initialize environment from config dict; all state in self.config."""
        self.config = GridState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _hour_from_interval(self, interval: int) -> int:
        """Map an interval (1-based) to an hour of day (0-23)."""
        return ((interval - 1) * 15 // 60) % 24

    def _time_str_from_interval(self, interval: int) -> str:
        """Format interval 1-24 to HH:MM time string."""
        total_minutes = (interval - 1) * 15
        h = (total_minutes // 60) % 24
        m = total_minutes % 60
        return f"{h:02d}:{m:02d}"

    def _dynamic_rating(self, line_id: str) -> float:
        """Compute the dynamic thermal rating for a line based on weather."""
        line = self.config.lines[line_id]
        coeffs = self.config.line_temp_coeffs.get(line_id, {"A": 1.0, "B": 0.0, "C": 0.0})
        temp_factor = (
            coeffs["A"]
            + coeffs["B"] * self.config.ambient_temp_c
            + coeffs["C"] * self.config.wind_speed_mps
        )
        temp_factor = max(0.5, min(1.5, temp_factor))  # clamp
        return line.rating_mva * temp_factor

    def _total_generation(self) -> float:
        """Sum of current output from all active generators."""
        return sum(
            g.current_output_mw
            for g in self.config.generators.values()
            if g.status == "active"
        )

    def _total_demand(self) -> float:
        """Sum of current load on all loads."""
        return sum(ld.current_load_mw for ld in self.config.loads.values())

    def _compute_loads(self) -> None:
        """Set current load on each load based on hour-of-day profile."""
        hour = self._hour_from_interval(self.config.current_interval)
        mult = self.config.load_profile.get(hour, 0.5)
        for ld in self.config.loads.values():
            ld.current_load_mw = ld.base_load_mw * mult

    def _run_power_flow(self) -> Dict[str, float]:
        """Simple DC power flow approximation returning line flows in MW.

        Returns dict of {line_id: flow_mw}.
        """
        total_gen = self._total_generation()
        total_demand = self._total_demand()

        # If generation can't cover demand, we have a problem
        if total_gen < total_demand * 0.99:
            return {}  # will be caught by stability check

        # Simple proportional dispatch: lines carry flow proportional to
        # their rating relative to total rating of active lines.
        active_lines = {
            lid: ln for lid, ln in self.config.lines.items()
            if ln.status == "active"
        }
        if not active_lines:
            return {}

        total_rating = sum(self._dynamic_rating(lid) for lid in active_lines)

        flows = {}
        for lid, ln in active_lines.items():
            rating = self._dynamic_rating(lid)
            if total_rating > 0:
                share = rating / total_rating
            else:
                share = 1.0 / len(active_lines)
            flow = share * total_demand
            ln.flow_mw = flow
            flows[lid] = flow

        return flows

    def _process_overloads(self, flows: Dict[str, float]) -> Dict[str, list]:
        """Process line overloads: increment counters, trip lines when thresholds exceeded.

        Returns dict with 'tripped' (list of trip-event dicts) and
        'warnings' (list of warning-event dicts).
        """
        events: Dict[str, list] = {"tripped": [], "warnings": []}

        if not flows:
            return events

        # Reset tripped_lines for this interval
        self.config.tripped_lines = []

        to_trip = []
        for lid in list(self.config.lines.keys()):
            ln = self.config.lines[lid]
            if ln.status != "active":
                continue
            if lid not in flows:
                continue
            flow = flows[lid]
            rating = self._dynamic_rating(lid)
            loading = flow / rating if rating > 0 else 999.0

            if loading >= 1.30:
                # Instant trip at 130%+
                to_trip.append(lid)
                events["tripped"].append({
                    "line": lid, "reason": "instant_130pct",
                    "loading": round(loading, 3)
                })
            elif loading >= 1.00:
                # Increment overload counter
                counter = self.config.overload_counters.get(lid, 0) + 1
                self.config.overload_counters[lid] = counter
                events["warnings"].append({
                    "line": lid, "loading": round(loading, 3),
                    "counter": counter
                })
                if counter >= 3:
                    to_trip.append(lid)
                    events["tripped"].append({
                        "line": lid, "reason": "3_interval_overload",
                        "loading": round(loading, 3), "counter": counter
                    })
            else:
                # Not overloaded — reset counter
                self.config.overload_counters[lid] = 0

        # Execute trips
        for lid in to_trip:
            ln = self.config.lines[lid]
            ln.status = "outaged"
            ln.flow_mw = 0.0
            self.config.tripped_lines.append(lid)

        return events

    def _check_cascade(self) -> bool:
        """After trips, re-run power flow and check for cascade (>120% loading).

        Returns True if cascade collapse detected.
        """
        active = {
            lid: ln for lid, ln in self.config.lines.items()
            if ln.status == "active"
        }
        if not active:
            return True  # No active lines left = collapse

        new_flows = self._run_power_flow()
        if not new_flows:
            return True  # Insufficient generation after trip

        for lid, flow in new_flows.items():
            rating = self._dynamic_rating(lid)
            if rating > 0 and flow / rating > 1.20:
                return True  # Cascade overload on remaining line

        return False

    def _spinning_reserve(self) -> dict:
        """Calculate spinning reserve and return a qualitative adequacy band.

        Band: 'adequate' (reserve >= threshold),
              'marginal' (50% threshold <= reserve < threshold),
              'deficient' (reserve < 50% threshold).
        Threshold = max(largest_gen, 0.03 * total_load).
        """
        total_active_capacity = sum(
            g.capacity_mw
            for g in self.config.generators.values()
            if g.status == "active"
        )
        total_gen = self._total_generation()
        total_load = self._total_demand()
        reserve = total_active_capacity - total_gen

        largest_gen = max(
            (g.capacity_mw
             for g in self.config.generators.values()
             if g.status == "active"),
            default=0.0
        )
        threshold = max(largest_gen, 0.03 * total_load)

        if reserve >= threshold:
            band = "adequate"
        elif reserve >= threshold * 0.5:
            band = "marginal"
        else:
            band = "deficient"

        return {
            "reserve_mw": round(reserve, 1),
            "threshold": round(threshold, 1),
            "band": band
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def advance_interval(self) -> dict:
        """Advance the simulation by one 15-minute interval.

        Computes new loads, runs power flow, processes overloads
        (130% instant trip, 3-interval overload timer, cascade check),
        and checks spinning reserve adequacy.

        Returns:
            Dict with interval info and whether the grid survived.
        """
        if self.config.collapsed:
            return {
                "collapsed": True,
                "message": "Grid has already collapsed. No further advancement possible."
            }

        interval = self.config.current_interval

        # Check win condition reached
        if interval > self.config.max_intervals:
            return {
                "won": True,
                "message": f"Grid survived all {self.config.max_intervals} intervals!"
            }

        # Update time
        self.config.current_time = self._time_str_from_interval(interval)

        # Compute loads for this interval
        self._compute_loads()

        # Update weather (slight diurnal variation)
        hour = self._hour_from_interval(interval)
        self.config.ambient_temp_c = 10.0 + 5.0 * abs(hour - 12) / 12.0  # colder at night
        self.config.wind_speed_mps = 2.0 + 2.0 * (hour / 24.0)

        # Run power flow
        flows = self._run_power_flow()

        # Check generation adequacy first
        total_gen = self._total_generation()
        total_demand = self._total_demand()

        if total_gen < total_demand * 0.99:
            self.config.grid_stable = False
            self.config.collapsed = True
            return {
                "collapsed": True,
                "interval": interval,
                "time": self.config.current_time,
                "message": (
                    f"Grid collapsed at interval {interval}! "
                    f"Insufficient generation ({total_gen:.1f} MW) to meet demand ({total_demand:.1f} MW)."
                )
            }

        if not flows:
            self.config.grid_stable = False
            self.config.collapsed = True
            return {
                "collapsed": True,
                "interval": interval,
                "time": self.config.current_time,
                "message": f"Grid collapsed at interval {interval}! Power flow failed (no active lines)."
            }

        # Process overloads (130% instant trip, 3-interval timer)
        overload_events = self._process_overloads(flows)

        # If lines tripped, check for cascade
        cascade = False
        if self.config.tripped_lines:
            cascade = self._check_cascade()

        if cascade:
            self.config.grid_stable = False
            self.config.collapsed = True
            return {
                "collapsed": True,
                "interval": interval,
                "time": self.config.current_time,
                "tripped_lines": list(self.config.tripped_lines),
                "message": (
                    f"Grid collapsed at interval {interval}! "
                    f"Cascade after lines tripped: {self.config.tripped_lines}."
                )
            }

        # Check spinning reserve
        reserve_info = self._spinning_reserve()

        # Survived this interval — update generator timing
        for gen in self.config.generators.values():
            if gen.status == "active":
                gen.up_time += 1
                gen.down_time = 0
            elif gen.status == "shutdown":
                gen.down_time += 1
                gen.up_time = 0

        self.config.intervals_survived = interval
        self.config.current_interval = interval + 1
        self.config.grid_stable = True

        # Build response
        result = {
            "interval": interval,
            "time": self.config.current_time,
            "next_interval": interval + 1,
            "total_demand_mw": round(total_demand, 1),
            "total_generation_mw": round(total_gen, 1),
            "reserve_band": reserve_info["band"],
        }

        # Log reserve deficiency event
        if reserve_info["band"] == "deficient":
            result["reserve_event"] = "RESERVE DEFICIENCY: spinning reserve is below 50% of required threshold"
        elif reserve_info["band"] == "marginal":
            result["reserve_event"] = "RESERVE MARGINAL: spinning reserve is below required threshold"
        else:
            result["reserve_event"] = "RESERVE ADEQUATE: spinning reserve meets requirements"

        if overload_events["warnings"]:
            result["overload_warnings"] = overload_events["warnings"]
        if overload_events["tripped"]:
            result["tripped_lines"] = overload_events["tripped"]

        # Check win
        if interval >= self.config.max_intervals:
            result["won"] = True
            result["message"] = f"Grid survived all {self.config.max_intervals} intervals!"
            return result

        result["message"] = f"Interval {interval} stable. Advancing to interval {interval + 1}."
        return result

    @tool
    def dispatch(self, generator_id: str, output_mw: float) -> dict:
        """Set a generator's output level, clamped by ramp-rate limits.

        Args:
            generator_id: The generator to dispatch.
            output_mw: Desired output in MW. Must be between min_output_mw
                       and capacity_mw, and generator must be active.

        Returns:
            Dict confirming the actual (possibly clamped) dispatch level.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        if gen.status != "active":
            return {"error": f"Generator '{generator_id}' is not active (status={gen.status})."}

        if output_mw < gen.min_output_mw:
            return {"error": f"Output {output_mw} MW below minimum {gen.min_output_mw} MW."}

        if output_mw > gen.capacity_mw:
            return {"error": f"Output {output_mw} MW exceeds capacity {gen.capacity_mw} MW."}

        # Ramp-rate clamping
        current = gen.current_output_mw
        delta = output_mw - current
        max_delta = gen.ramp_rate_mw_per_interval
        clamped = False

        if abs(delta) > max_delta:
            clamped = True
            if delta > 0:
                output_mw = current + max_delta
            else:
                output_mw = current - max_delta
            # Re-check min/max after clamping
            if output_mw < gen.min_output_mw:
                output_mw = gen.min_output_mw
                clamped = True
            if output_mw > gen.capacity_mw:
                output_mw = gen.capacity_mw
                clamped = True

        gen.current_output_mw = output_mw

        result = {
            "generator_id": generator_id,
            "output_mw": output_mw,
            "message": f"{generator_id} dispatched to {output_mw} MW."
        }
        if clamped:
            result["clamped"] = True
            result["message"] += f" (clamped by ramp rate limit, actual delta={output_mw - current:.1f} MW)"

        return result

    @tool
    def commit_generator(self, generator_id: str) -> dict:
        """Start up (commit) a generator that is currently shut down.

        Respects min_down_time constraints.

        Args:
            generator_id: The generator to start.

        Returns:
            Dict confirming start or explaining constraint violation.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        if gen.status == "active":
            return {"error": f"Generator '{generator_id}' is already active."}

        if gen.down_time < gen.min_down_time:
            remaining = gen.min_down_time - gen.down_time
            return {
                "error": f"Generator '{generator_id}' cannot be started yet; "
                         f"{remaining} more interval(s) of cooldown required."
            }

        gen.status = "active"
        gen.up_time = 0
        gen.down_time = 0
        gen.current_output_mw = gen.min_output_mw

        return {
            "generator_id": generator_id,
            "output_mw": gen.current_output_mw,
            "message": f"{generator_id} started. Output set to minimum {gen.min_output_mw} MW."
        }

    @tool
    def shutdown_generator(self, generator_id: str) -> dict:
        """Shut down an active generator.

        Respects min_up_time constraints.

        Args:
            generator_id: The generator to shut down.

        Returns:
            Dict confirming shutdown or explaining constraint violation.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        if gen.status != "active":
            return {"error": f"Generator '{generator_id}' is not active."}

        if gen.up_time < gen.min_up_time:
            remaining = gen.min_up_time - gen.up_time
            return {
                "error": f"Generator '{generator_id}' cannot be shut down yet; "
                         f"{remaining} more interval(s) of minimum run time remaining."
            }

        gen.status = "shutdown"
        gen.up_time = 0
        gen.down_time = 0
        gen.current_output_mw = 0.0

        return {
            "generator_id": generator_id,
            "message": f"{generator_id} shut down."
        }

    @tool
    def emergency_shed_load(self, load_id: str, shed_mw: float) -> dict:
        """Shed (curtail) a portion of load at a load center.

        Args:
            load_id: The load center to curtail.
            shed_mw: Amount of load to shed in MW.

        Returns:
            Dict confirming the load reduction.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if load_id not in self.config.loads:
            return {"error": f"Load '{load_id}' not found."}

        ld = self.config.loads[load_id]

        if shed_mw < 0:
            return {"error": "Cannot shed negative load."}

        if shed_mw > ld.current_load_mw:
            shed_mw = ld.current_load_mw  # shed all

        ld.current_load_mw -= shed_mw

        return {
            "load_id": load_id,
            "shed_mw": shed_mw,
            "remaining_load_mw": ld.current_load_mw,
            "message": f"Shed {shed_mw} MW at {load_id}."
        }

    @tool
    def switch_line(self, line_id: str, target_status: str) -> dict:
        """Switch a transmission line in or out of service.

        Args:
            line_id: The line to operate.
            target_status: 'active' or 'outaged'.

        Returns:
            Dict confirming the new line status.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if line_id not in self.config.lines:
            return {"error": f"Line '{line_id}' not found."}

        if target_status not in ("active", "outaged"):
            return {"error": "target_status must be 'active' or 'outaged'."}

        line = self.config.lines[line_id]

        if line.status == target_status:
            return {
                "line_id": line_id,
                "status": target_status,
                "message": f"{line_id} is already {target_status}."
            }

        line.status = target_status
        line.flow_mw = 0.0

        return {
            "line_id": line_id,
            "status": target_status,
            "message": f"{line_id} switched to {target_status}."
        }

    @tool
    def charge_battery(self, battery_id: str, power_mw: float) -> dict:
        """Charge a battery at a given power level.

        Args:
            battery_id: The battery to charge.
            power_mw: Charge power in MW (must be <= max_charge_rate_mw).

        Returns:
            Dict confirming the charge operation.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if battery_id not in self.config.batteries:
            return {"error": f"Battery '{battery_id}' not found."}

        bat = self.config.batteries[battery_id]

        if power_mw < 0:
            return {"error": "Charge power must be non-negative."}

        if power_mw > bat.max_charge_rate_mw:
            return {"error": f"Charge power {power_mw} exceeds max rate {bat.max_charge_rate_mw} MW."}

        energy_added = power_mw * 0.25 * bat.efficiency  # 15 min = 0.25 h
        max_possible = bat.capacity_mwh - bat.current_charge_mwh
        if energy_added > max_possible:
            energy_added = max_possible
            power_mw = energy_added / (0.25 * bat.efficiency) if bat.efficiency > 0 else 0.0

        bat.current_charge_mwh += energy_added

        return {
            "battery_id": battery_id,
            "charge_mw": round(power_mw, 2),
            "charge_mwh_added": round(energy_added, 2),
            "current_charge_mwh": round(bat.current_charge_mwh, 2),
            "message": f"Charged {battery_id} with {power_mw:.1f} MW."
        }

    @tool
    def discharge_battery(self, battery_id: str, power_mw: float) -> dict:
        """Discharge a battery at a given power level.

        Args:
            battery_id: The battery to discharge.
            power_mw: Discharge power in MW (must be <= max_discharge_rate_mw).

        Returns:
            Dict confirming the discharge operation.
        """
        if self.config.collapsed:
            return {"error": "Grid has collapsed. No operations possible."}

        if battery_id not in self.config.batteries:
            return {"error": f"Battery '{battery_id}' not found."}

        bat = self.config.batteries[battery_id]

        if power_mw < 0:
            return {"error": "Discharge power must be non-negative."}

        if power_mw > bat.max_discharge_rate_mw:
            return {
                "error": f"Discharge power {power_mw} exceeds max rate "
                         f"{bat.max_discharge_rate_mw} MW."
            }

        energy_removed = power_mw * 0.25 / bat.efficiency  # 15 min = 0.25 h, round-trip loss on discharge
        if energy_removed > bat.current_charge_mwh:
            energy_removed = bat.current_charge_mwh
            power_mw = energy_removed * bat.efficiency / 0.25

        bat.current_charge_mwh -= energy_removed

        return {
            "battery_id": battery_id,
            "discharge_mw": round(power_mw, 2),
            "discharge_mwh_removed": round(energy_removed, 2),
            "current_charge_mwh": round(bat.current_charge_mwh, 2),
            "message": f"Discharged {battery_id} with {power_mw:.1f} MW."
        }

    @tool
    def get_status(self) -> dict:
        """Get a summary of the current grid status.

        Returns:
            Dict with grid state information.
        """
        reserve_info = self._spinning_reserve()
        return {
            "time": self.config.current_time,
            "interval": self.config.current_interval,
            "max_intervals": self.config.max_intervals,
            "collapsed": self.config.collapsed,
            "grid_stable": self.config.grid_stable,
            "intervals_survived": self.config.intervals_survived,
            "total_demand_mw": round(self._total_demand(), 1),
            "total_generation_mw": round(self._total_generation(), 1),
            "reserve_band": reserve_info["band"],
            "ambient_temp_c": self.config.ambient_temp_c,
            "wind_speed_mps": self.config.wind_speed_mps,
            "active_lines": [
                {"id": lid, "rating_mva": ln.rating_mva, "flow_mw": round(ln.flow_mw, 1),
                 "overload_count": self.config.overload_counters.get(lid, 0)}
                for lid, ln in sorted(self.config.lines.items())
                if ln.status == "active"
            ],
            "outaged_lines": [
                {"id": lid, "rating_mva": ln.rating_mva}
                for lid, ln in sorted(self.config.lines.items())
                if ln.status == "outaged"
            ],
            "generators": [
                {"id": gid, "type": g.gen_type, "output_mw": g.current_output_mw,
                 "capacity_mw": g.capacity_mw, "status": g.status}
                for gid, g in sorted(self.config.generators.items())
            ],
            "loads": [
                {"id": lid, "current_load_mw": ld.current_load_mw,
                 "base_load_mw": ld.base_load_mw}
                for lid, ld in sorted(self.config.loads.items())
            ],
            "batteries": [
                {"id": bid, "charge_mwh": round(b.current_charge_mwh, 1),
                 "capacity_mwh": b.capacity_mwh}
                for bid, b in sorted(self.config.batteries.items())
            ],
        }


TOOL_CLASS = PowerGrid
