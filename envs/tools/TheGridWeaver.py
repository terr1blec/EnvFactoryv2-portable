"""
TheGridWeaver — A Power Grid Management Discovery Environment

A simulation environment for a small island power grid serving three load zones
connected by four transmission lines. The assistant operates as the system operator,
dispatching generators, managing the battery, and responding to events over 72 hourly timesteps.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator
from typing_extensions import Self

from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA — Pydantic v2 Models
# =============================================================================

class LoadZone(BaseModel):
    """A load zone (city) consuming power from the grid."""
    name: str = Field(..., description="Zone identifier: Northtown, Midcity, or Southport")
    base_demand: float = Field(default=0.0, ge=0, description="Hourly demand in MW following a daily pattern")
    actual_consumption: float = Field(default=0.0, ge=0, description="Actual consumption in MW (may be reduced by load shedding)")
    voltage_status: str = Field(default="normal", description="'normal', 'low', or 'critical'")
    shed_load_mw: float = Field(default=0.0, ge=0, description="MW of load shed at this zone this timestep")


class TransmissionLine(BaseModel):
    """A transmission line connecting two load zones."""
    name: str = Field(..., description="Line identifier (e.g., 'N-M Line')")
    from_zone: str = Field(..., description="Source load zone")
    to_zone: str = Field(..., description="Destination load zone")
    rated_capacity: float = Field(..., ge=30, le=120, description="Original maximum rated power flow in MW")
    current_flow: float = Field(default=0.0, description="Actual power flow in MW, positive from source to destination")
    loading_percent: float = Field(default=0.0, ge=0, description="current_flow / effective_capacity * 100")
    status: str = Field(default="in_service", description="'in_service', 'overloaded', or 'tripped'")
    effective_capacity: float = Field(default=0.0, ge=0, description="Current actual capacity (may be reduced by thermal fatigue) — hidden")
    thermal_fatigue: float = Field(default=0.0, ge=0, le=100, description="Accumulated fatigue points (0-100) — hidden")
    consecutive_overload_steps: int = Field(default=0, ge=0, description="Count of consecutive steps with loading >100% — hidden")
    degradation_applied: bool = Field(default=False, description="Whether effective_capacity has already been reduced once — hidden")
    tripped_at_step: Optional[int] = Field(default=None, description="Timestep when this line tripped (for cooldown tracking)")
    cascade_queued: bool = Field(default=False, description="Whether this line is queued to trip due to cascade")

    @model_validator(mode="after")
    def _init_effective_capacity(self) -> Self:
        """Set effective_capacity to rated_capacity if not already set."""
        if self.effective_capacity == 0.0:
            object.__setattr__(self, "effective_capacity", self.rated_capacity)
        return self


class Generator(BaseModel):
    """A power generator on the grid."""
    name: str = Field(..., description="Generator name (e.g., 'Coal Plant')")
    type: str = Field(..., description="Fuel type: 'coal', 'gas', 'hydro', 'solar'")
    status: str = Field(default="online", description="'online', 'offline', 'starting', 'tripped', 'oscillating'")
    current_output: float = Field(default=0.0, ge=0, description="Actual power output in MW")
    target_output: float = Field(default=0.0, ge=0, description="Last commanded output in MW")
    min_output: float = Field(default=0.0, ge=0, description="Minimum stable output in MW")
    max_output: float = Field(default=100.0, ge=0, description="Maximum rated output in MW")
    available_capacity: float = Field(default=100.0, ge=0, description="Current maximum output considering constraints")
    fuel_cost_per_mwh: float = Field(default=0.0, ge=0, description="Operating cost per MWh")
    co2_per_mwh: float = Field(default=0.0, ge=0, description="Tonnes CO2 per MWh")
    base_load_flag: bool = Field(default=False, description="True for baseload generators (coal)")
    ramp_rate: int = Field(default=0, ge=0, description="Max MW change per timestep — hidden")
    inertia_contribution: float = Field(default=0.0, ge=0, description="Inertia constant times rated capacity — hidden")
    oscillation_step: int = Field(default=0, description="Count of oscillation steps remaining (0 = not oscillating)")
    startup_steps_remaining: int = Field(default=0, description="Steps remaining in startup sequence")
    tripped_at_step: Optional[int] = Field(default=None, description="Timestep when generator tripped (for cooldown)")
    cloud_cover_effect: float = Field(default=1.0, ge=0.5, le=1.0, description="Multiplier on solar output (solar only) — hidden")


class BatteryStorage(BaseModel):
    """Battery energy storage system."""
    name: str = Field(default="Battery Storage", description="Component name")
    capacity_mwh: float = Field(default=50.0, ge=0, description="Nameplate energy capacity in MWh")
    effective_capacity_mwh: float = Field(default=50.0, ge=0, description="Current usable capacity (reduced by degradation) — hidden")
    current_energy_mwh: float = Field(default=25.0, ge=0, description="Current stored energy in MWh")
    state_of_charge: float = Field(default=50.0, ge=0, le=100, description="Percentage state of charge")
    max_charge_rate_mw: float = Field(default=20.0, ge=0, description="Max charging power in MW")
    max_discharge_rate_mw: float = Field(default=20.0, ge=0, description="Max discharging power in MW")
    cumulative_cycle_depth: float = Field(default=0.0, ge=0, description="Sum of absolute SOC changes — hidden")
    state_of_health: float = Field(default=1.0, ge=0.5, le=1.0, description="Multiplier on capacity (0.5-1.0) — hidden")
    charge_discharge_count: int = Field(default=0, ge=0, description="Count of timesteps with non-zero charge/discharge")
    current_power_mw: float = Field(default=0.0, description="Current charge/discharge power set by user (+ = discharge, - = charge)")


class EventEntry(BaseModel):
    """A single event log entry."""
    timestep: int = Field(..., ge=0, description="Timestep when event occurred")
    event_type: str = Field(..., description="Event type (e.g., 'line_trip', 'load_shed')")
    description: str = Field(..., description="Human-readable event description")


class GridState(BaseModel):
    """The top-level scenario model holding the complete simulation state."""
    timestep: int = Field(default=0, ge=0, le=71, description="Current simulation hour (0-71)")
    hour_of_day: int = Field(default=8, ge=0, le=23, description="Hour within current day (0-23)")
    day: int = Field(default=1, ge=1, le=3, description="Current day (1-3)")
    frequency: float = Field(default=50.0, ge=49.0, le=51.0, description="Grid frequency in Hz")
    total_demand: float = Field(default=0.0, ge=0, description="Sum of all load zone demands in MW")
    total_generation: float = Field(default=0.0, ge=0, description="Sum of all generator outputs plus battery net in MW")
    net_imbalance: float = Field(default=0.0, description="total_generation - total_demand in MW")
    score_total: int = Field(default=0, ge=0, le=1000, description="Cumulative score")
    reliability_score: int = Field(default=500, ge=0, le=500, description="Starts at 500, decremented by events")
    cost_score: int = Field(default=300, ge=0, le=300, description="Starts at 300, decremented by fuel cost")
    renewable_score: int = Field(default=0, ge=0, le=200, description="Increased by solar/battery during peak")
    cumulative_fuel_cost: float = Field(default=0.0, ge=0, description="Running total fuel cost for cost score calculation")
    grid_inertia: float = Field(default=0.0, ge=0, description="Sum of inertia contributions from online synchronous generators")
    load_zones: Dict[str, LoadZone] = Field(default={
        "Northtown": LoadZone(name="Northtown"),
        "Midcity": LoadZone(name="Midcity"),
        "Southport": LoadZone(name="Southport"),
    }, description="Load zones keyed by name")
    transmission_lines: Dict[str, TransmissionLine] = Field(default={
        "N-M Line": TransmissionLine(name="N-M Line", from_zone="Northtown", to_zone="Midcity", rated_capacity=90.0),
        "M-S Line": TransmissionLine(name="M-S Line", from_zone="Midcity", to_zone="Southport", rated_capacity=100.0),
        "S-N Line": TransmissionLine(name="S-N Line", from_zone="Southport", to_zone="Northtown", rated_capacity=80.0),
        "N-S Express": TransmissionLine(name="N-S Express", from_zone="Northtown", to_zone="Southport", rated_capacity=60.0),
    }, description="Transmission lines keyed by name")
    generators: Dict[str, Generator] = Field(default={
        "Coal Plant": Generator(
            name="Coal Plant", type="coal", current_output=50.0, target_output=50.0,
            min_output=30.0, max_output=150.0, available_capacity=150.0,
            fuel_cost_per_mwh=25.0, co2_per_mwh=0.9, base_load_flag=True,
            ramp_rate=30, inertia_contribution=300.0,
        ),
        "Gas Turbine": Generator(
            name="Gas Turbine", type="gas", current_output=20.0, target_output=20.0,
            min_output=10.0, max_output=80.0, available_capacity=80.0,
            fuel_cost_per_mwh=40.0, co2_per_mwh=0.4, base_load_flag=False,
            ramp_rate=50, inertia_contribution=100.0,
        ),
        "Hydro Dam": Generator(
            name="Hydro Dam", type="hydro", status="offline", current_output=0.0, target_output=0.0,
            min_output=5.0, max_output=100.0, available_capacity=100.0,
            fuel_cost_per_mwh=2.0, co2_per_mwh=0.0, base_load_flag=False,
            ramp_rate=80, inertia_contribution=200.0,
        ),
        "Solar Farm": Generator(
            name="Solar Farm", type="solar", status="online", current_output=0.0, target_output=0.0,
            min_output=0.0, max_output=60.0, available_capacity=60.0,
            fuel_cost_per_mwh=0.0, co2_per_mwh=0.0, base_load_flag=False,
            ramp_rate=0, inertia_contribution=0.0,
        ),
    }, description="Generators keyed by name")
    battery: BatteryStorage = Field(default=BatteryStorage(), description="Battery storage unit")
    event_log: List[EventEntry] = Field(default=[], description="Chronological event log")
    notes: List[str] = Field(default=[], description="Free-text notes recorded by the operator")
    # Solar forecast state
    solar_forecast: List[float] = Field(default=[], description="Hourly solar forecast for 72 timesteps — computed on init")
    demand_forecast: List[float] = Field(default=[], description="Hourly demand forecast for 72 timesteps — computed on init")
    actual_demand_history: List[float] = Field(default=[], description="Record of actual realized demand each past hour")
    actual_solar_history: List[float] = Field(default=[], description="Record of actual realized solar each past hour")
    daily_cloud_seed: int = Field(default=0, description="Seed offset for cloud cover variation per day")

    @model_validator(mode="after")
    def _compute_initial_state(self) -> Self:
        """Initialize computed fields if this is a fresh state (timestep 0)."""
        if self.timestep == 0 and len(self.demand_forecast) == 0:
            # Generate all forecasts
            demand_profile = {
                0: (45, 35, 50), 1: (40, 30, 45), 2: (35, 28, 40), 3: (35, 28, 38),
                4: (38, 30, 40), 5: (42, 35, 45), 6: (50, 42, 55), 7: (60, 50, 65),
                8: (72, 60, 78), 9: (80, 68, 85), 10: (85, 72, 90), 11: (88, 75, 92),
                12: (90, 78, 95), 13: (88, 75, 92), 14: (85, 72, 90), 15: (82, 70, 88),
                16: (80, 68, 85), 17: (82, 70, 88), 18: (88, 75, 92), 19: (92, 80, 98),
                20: (90, 78, 95), 21: (82, 70, 88), 22: (70, 58, 75), 23: (55, 45, 60),
            }
            # Solar forecast: max 60 MW, follows a bell curve shape
            solar_shape = {
                0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0,
                6: 10, 7: 25, 8: 40, 9: 50, 10: 55, 11: 58,
                12: 60, 13: 58, 14: 55, 15: 50, 16: 40, 17: 25,
                18: 10, 19: 0, 20: 0, 21: 0, 22: 0, 23: 0,
            }

            demand_forecast = []
            solar_forecast = []
            for t in range(72):
                h = (self.hour_of_day + t) % 24
                n, m, s = demand_profile[h]
                demand_forecast.append(float(n + m + s))
                solar_forecast.append(float(solar_shape[h]))

            object.__setattr__(self, "demand_forecast", demand_forecast)
            object.__setattr__(self, "solar_forecast", solar_forecast)

            # Set initial load zone demands
            h = self.hour_of_day
            n, m, s = demand_profile[h]
            for z_name, d in [("Northtown", n), ("Midcity", m), ("Southport", s)]:
                zone = self.load_zones[z_name]
                zone.base_demand = float(d)
                zone.actual_consumption = float(d)

            # Set initial solar output
            solar_gen = self.generators["Solar Farm"]
            solar_shape_hours = {
                6: 10, 7: 25, 8: 40, 9: 50, 10: 55, 11: 58,
                12: 60, 13: 58, 14: 55, 15: 50, 16: 40, 17: 25,
                18: 10,
            }
            solar_output = float(solar_shape_hours.get(h, 0))
            solar_gen.current_output = solar_output
            solar_gen.available_capacity = solar_output

            # Compute initial totals
            self._recompute_totals()
            self._update_inertia()
            self.score_total = self.reliability_score + self.cost_score + self.renewable_score

        return self

    def _recompute_totals(self) -> None:
        """Recompute total_demand, total_generation, net_imbalance."""
        total_demand = sum(z.actual_consumption for z in self.load_zones.values())
        total_gen = sum(g.current_output for g in self.generators.values())
        # Battery: discharge positive adds to generation, charging subtracts
        battery_net = self.battery.current_power_mw if self.battery.current_power_mw > 0 else 0.0
        # Charging reduces net generation (load increases)
        charging = -self.battery.current_power_mw if self.battery.current_power_mw < 0 else 0.0
        total_generation = total_gen + battery_net
        # Net generation after accounting for charging load
        net_gen_for_balance = total_generation - charging
        net_imbalance = net_gen_for_balance - total_demand

        self.total_demand = total_demand
        self.total_generation = total_generation
        self.net_imbalance = net_imbalance

    def _update_inertia(self) -> None:
        """Recalculate total system inertia from online synchronous generators."""
        total_inertia = 0.0
        for g in self.generators.values():
            if g.status == "online" and g.type != "solar":
                total_inertia += g.inertia_contribution
        self.grid_inertia = total_inertia


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class TheGridWeaver:
    """Power grid management simulation environment.

    The assistant operates a small island grid with four generators, one battery,
    three load zones, and four transmission lines over 72 hourly timesteps.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GridState(**config)

    # -------------------------------------------------------------------------
    # HELPERS
    # -------------------------------------------------------------------------

    @staticmethod
    def _demand_profile_for_hour(h: int) -> tuple:
        """Return (Northtown, Midcity, Southport) demand for given hour 0-23."""
        profile = {
            0: (45, 35, 50), 1: (40, 30, 45), 2: (35, 28, 40), 3: (35, 28, 38),
            4: (38, 30, 40), 5: (42, 35, 45), 6: (50, 42, 55), 7: (60, 50, 65),
            8: (72, 60, 78), 9: (80, 68, 85), 10: (85, 72, 90), 11: (88, 75, 92),
            12: (90, 78, 95), 13: (88, 75, 92), 14: (85, 72, 90), 15: (82, 70, 88),
            16: (80, 68, 85), 17: (82, 70, 88), 18: (88, 75, 92), 19: (92, 80, 98),
            20: (90, 78, 95), 21: (82, 70, 88), 22: (70, 58, 75), 23: (55, 45, 60),
        }
        return profile[h % 24]

    @staticmethod
    def _solar_shape_for_hour(h: int) -> float:
        """Return base solar output (MW) for a given hour 0-23 (clear sky)."""
        shape = {
            0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0,
            6: 10, 7: 25, 8: 40, 9: 50, 10: 55, 11: 58,
            12: 60, 13: 58, 14: 55, 15: 50, 16: 40, 17: 25,
            18: 10, 19: 0, 20: 0, 21: 0, 22: 0, 23: 0,
        }
        return float(shape.get(h % 24, 0))

    def _get_cloud_effect(self, hour: int, day: int) -> float:
        """Return cloud cover multiplier for solar at given hour and day.

        Hours 10-15: 1.0 (clear)
        Hours 6-9 and 16-19: 0.75-0.85, varying by day
        Others: N/A (no solar)
        """
        if 10 <= hour <= 15:
            return 1.0
        elif (6 <= hour <= 9) or (16 <= hour <= 19):
            # Deterministic variation per day: 0.75 + (day * 7 + hour) % 11 * 0.01
            rng = (day * 7 + hour * 3) % 11
            return 0.75 + rng * 0.01  # 0.75 to 0.85
        else:
            return 1.0  # Not used (no solar)

    def _add_event(self, event_type: str, description: str) -> None:
        """Add an entry to the event log."""
        entry = EventEntry(
            timestep=self.config.timestep,
            event_type=event_type,
            description=description,
        )
        self.config.event_log.append(entry)

    def _log_frequency_excursion(self, delta_f: float, imbalance: float, inertia: float) -> None:
        """Log a frequency excursion if |delta_f| > 0.2 Hz."""
        if abs(delta_f) > 0.2:
            self._add_event(
                "frequency_excursion",
                f"Frequency deviation of {delta_f:+.2f} Hz (imbalance: {imbalance:+.1f} MW, inertia: {inertia:.0f} MW·s)"
            )
            self.config.reliability_score = max(0, self.config.reliability_score - 20)

    def _perform_load_shedding(self, deficit_mw: float) -> None:
        """Perform automatic under-frequency load shedding.

        If frequency < 49.5 Hz, shed 5% of total demand per 0.1 Hz below 49.5.
        """
        freq = self.config.frequency
        if freq >= 49.5:
            return

        # Shed proportion: 5% per 0.1 Hz below 49.5
        deficit_hz = 49.5 - freq
        shed_fraction = min(deficit_hz / 0.1 * 0.05, 0.5)  # Cap at 50%
        total_demand = self.config.total_demand
        shed_total = total_demand * shed_fraction

        if shed_total <= 0:
            return

        # Distribute proportionally
        zone_names = sorted(self.config.load_zones.keys())
        total_base = sum(self.config.load_zones[z].base_demand for z in zone_names)
        actual_shed = 0.0
        for z_name in zone_names:
            zone = self.config.load_zones[z_name]
            if total_base > 0:
                zone_shed = zone.base_demand / total_base * shed_total
            else:
                zone_shed = 0.0
            zone.shed_load_mw = zone_shed
            zone.actual_consumption = max(0, zone.actual_consumption - zone_shed)
            zone.voltage_status = "low" if zone_shed > 0 else zone.voltage_status
            actual_shed += zone_shed

        self._add_event(
            "load_shed",
            f"{actual_shed:.1f} MW load shed across all zones (frequency {freq:.1f} Hz)"
        )
        self.config.reliability_score = max(0, self.config.reliability_score - 100)
        self._recompute_totals()

    def _check_generator_trip_protection(self) -> None:
        """If frequency < 49.0 Hz, trip the generator with highest imbalance contribution."""
        if self.config.frequency >= 49.0:
            return

        # Find the generator with highest |current_output - target_output|
        worst_gen = None
        worst_diff = -1.0
        for g in self.config.generators.values():
            if g.status == "online":
                diff = abs(g.current_output - g.target_output)
                if diff > worst_diff:
                    worst_diff = diff
                    worst_gen = g

        if worst_gen is not None:
            worst_gen.status = "tripped"
            worst_gen.current_output = 0.0
            worst_gen.target_output = 0.0
            worst_gen.tripped_at_step = self.config.timestep
            self._add_event(
                "generator_trip",
                f"{worst_gen.name} tripped by under-frequency protection ({self.config.frequency:.1f} Hz)"
            )
            self.config.reliability_score = max(0, self.config.reliability_score - 30)
            self._update_inertia()

    def _compute_power_flow(self) -> None:
        """Compute power flow on transmission lines based on zone net positions.

        Uses a simplified DC power flow on the ring network.
        """
        zone_names = ["Northtown", "Midcity", "Southport"]
        zones = self.config.load_zones

        # Net injection at each zone (positive = generation excess)
        # Generation at zones: Coal at Northtown, Gas at Midcity, Hydro at Southport, Solar at Southport
        gen_by_zone = {
            "Northtown": self.config.generators["Coal Plant"].current_output,
            "Midcity": self.config.generators["Gas Turbine"].current_output,
            "Southport": (self.config.generators["Hydro Dam"].current_output +
                          self.config.generators["Solar Farm"].current_output),
        }

        # Battery: located at Midcity
        battery_power = self.config.battery.current_power_mw
        if battery_power > 0:
            gen_by_zone["Midcity"] += battery_power  # discharge adds to generation
        elif battery_power < 0:
            # charging subtracts from available generation
            gen_by_zone["Midcity"] -= abs(battery_power)

        # Net injection = generation - demand
        net_injection = {}
        for z in zone_names:
            net_injection[z] = gen_by_zone[z] - zones[z].actual_consumption

        # Simplified flow model: solve for flows on 4 lines in ring
        # Lines: N-M, M-S, S-N (ring), N-S Express (direct)
        # Using a DC approximation: flow ~ (theta_from - theta_to) / X
        # For simplicity, use proportional distribution

        lines = self.config.transmission_lines
        # Filter to in-service lines
        active_lines = {n: l for n, l in lines.items() if l.status == "in_service"}

        if not active_lines:
            # All lines tripped — no flow possible
            for l in lines.values():
                l.current_flow = 0.0
                l.loading_percent = 0.0
            return

        # Simplified: distribute net injections via shortest paths
        # N-M: Northtown -> Midcity (share of N surplus, M deficit)
        # M-S: Midcity -> Southport
        # S-N: Southport -> Northtown
        # N-S Express: Northtown -> Southport

        north_surplus = max(net_injection["Northtown"], 0)
        north_deficit = max(-net_injection["Northtown"], 0)
        mid_surplus = max(net_injection["Midcity"], 0)
        mid_deficit = max(-net_injection["Midcity"], 0)
        south_surplus = max(net_injection["Southport"], 0)
        south_deficit = max(-net_injection["Southport"], 0)

        # Clear flows
        for l in lines.values():
            l.current_flow = 0.0

        # Distribute flows based on active lines
        # N-M carries flow from Northtown to Midcity
        if "N-M Line" in active_lines:
            nm_flow = north_surplus - north_deficit * 0.5  # Simple proportional
            # Also carry some south flow onwards
            nm_flow = max(-active_lines["N-M Line"].effective_capacity,
                          min(active_lines["N-M Line"].effective_capacity, nm_flow))
            active_lines["N-M Line"].current_flow = nm_flow

        if "M-S Line" in active_lines:
            ms_flow = mid_surplus - mid_deficit * 0.5 + (active_lines.get("N-M Line", lines["N-M Line"]).current_flow * 0.3 if "N-M Line" in active_lines else 0)
            ms_flow = max(-active_lines["M-S Line"].effective_capacity,
                          min(active_lines["M-S Line"].effective_capacity, ms_flow))
            active_lines["M-S Line"].current_flow = ms_flow

        if "S-N Line" in active_lines:
            sn_flow = -south_surplus + south_deficit * 0.5
            # Also carries onward from M-S
            if "M-S Line" in active_lines:
                sn_flow += active_lines["M-S Line"].current_flow * 0.3
            sn_flow = max(-active_lines["S-N Line"].effective_capacity,
                          min(active_lines["S-N Line"].effective_capacity, sn_flow))
            active_lines["S-N Line"].current_flow = sn_flow

        if "N-S Express" in active_lines:
            # Direct path North -> South
            ns_flow = north_surplus * 0.3 - south_deficit * 0.3
            ns_flow = max(-active_lines["N-S Express"].effective_capacity,
                          min(active_lines["N-S Express"].effective_capacity, ns_flow))
            active_lines["N-S Express"].current_flow = ns_flow

        # Update loading percentages
        for l in lines.values():
            if l.status == "in_service" and l.effective_capacity > 0:
                l.loading_percent = abs(l.current_flow) / l.effective_capacity * 100
            elif l.status == "tripped":
                l.current_flow = 0.0
                l.loading_percent = 0.0

    def _check_line_overloads_and_fatigue(self) -> list:
        """Check each in-service line for overloads, thermal fatigue, and tripping.

        Returns a list of lines that tripped this step (for cascade check).
        """
        just_tripped = []
        lines = self.config.transmission_lines

        for l_name, line in lines.items():
            if line.status != "in_service":
                continue

            loading = line.loading_percent

            # Thermal fatigue accumulation (hidden)
            if loading > 90:
                fatigue_increase = 2.0 + (loading - 90) * 0.2
                line.thermal_fatigue = min(100, line.thermal_fatigue + fatigue_increase)

                # Check for degradation
                if line.thermal_fatigue >= 100 and not line.degradation_applied:
                    old_eff = line.effective_capacity
                    line.effective_capacity = line.rated_capacity * 0.9
                    line.degradation_applied = True
                    self._add_event(
                        "line_degradation",
                        f"{l_name} effective capacity degraded from {old_eff:.1f} to {line.effective_capacity:.1f} MW (thermal fatigue)"
                    )
                    # Recalculate loading
                    if line.effective_capacity > 0:
                        line.loading_percent = abs(line.current_flow) / line.effective_capacity * 100

            # Consecutive overload tracking
            if loading > 100:
                line.consecutive_overload_steps += 1
                if line.consecutive_overload_steps >= 2:
                    # Trip the line
                    line.status = "tripped"
                    line.current_flow = 0.0
                    line.loading_percent = 0.0
                    line.tripped_at_step = self.config.timestep
                    just_tripped.append(l_name)
                    self._add_event(
                        "line_trip",
                        f"{l_name} tripped due to sustained overload ({loading:.1f}% for 2 steps)"
                    )
                    self.config.reliability_score = max(0, self.config.reliability_score - 50)
            else:
                line.consecutive_overload_steps = 0

        return just_tripped

    def _perform_cascade_check(self, tripped_lines: list) -> None:
        """After a line trips, check if any remaining line exceeds 95% loading and queue it.

        The cascade trips happen on the *next* step.
        """
        if not tripped_lines:
            return

        # Recompute flows after trip
        self._compute_power_flow()

        # Check remaining lines
        for l_name, line in self.config.transmission_lines.items():
            if line.status == "in_service" and line.loading_percent > 95:
                line.cascade_queued = True
                self._add_event(
                    "cascade_trip",
                    f"Cascade: {l_name} at {line.loading_percent:.0f}% loading following {tripped_lines[0]} trip"
                )

    def _execute_cascade_trips(self) -> None:
        """Execute any queued cascade trips from the previous step."""
        for l_name, line in self.config.transmission_lines.items():
            if line.cascade_queued and line.status == "in_service":
                line.status = "tripped"
                line.current_flow = 0.0
                line.loading_percent = 0.0
                line.tripped_at_step = self.config.timestep
                line.cascade_queued = False
                self._add_event(
                    "line_trip",
                    f"{l_name} tripped due to cascade overload (post-redistribution loading)"
                )
                self.config.reliability_score = max(0, self.config.reliability_score - 50)

    def _update_scores(self) -> None:
        """Update scores based on current step outcomes.

        Renewable score: solar > 0 during peak (hours 17-21) -> +1 per 10 MWh
        Battery discharging during peak -> +2 per 10 MWh discharged
        """
        h = self.config.hour_of_day
        is_peak = 17 <= h <= 21

        if is_peak:
            solar = self.config.generators["Solar Farm"].current_output
            if solar > 0:
                renewable_gain = int(solar / 10)
                self.config.renewable_score = min(200, self.config.renewable_score + renewable_gain)

            battery_power = self.config.battery.current_power_mw
            if battery_power > 0:  # Discharging
                battery_gain = int(battery_power / 10 * 2)
                self.config.renewable_score = min(200, self.config.renewable_score + battery_gain)

        # Cost score: cumulative fuel cost
        cost_penalty = int(self.config.cumulative_fuel_cost / 10)
        self.config.cost_score = max(0, 300 - cost_penalty)

        # Total score
        self.config.score_total = (
            self.config.reliability_score +
            self.config.cost_score +
            self.config.renewable_score
        )

    def _recompute_totals(self) -> None:
        """Recompute total_demand, total_generation, net_imbalance."""
        self.config._recompute_totals()

    def _update_inertia(self) -> None:
        """Recalculate total system inertia."""
        self.config._update_inertia()

    def _advance_one_step(self) -> dict:
        """Advance the simulation by a single hour.

        Returns a dict describing significant events during this step.
        """
        c = self.config

        if c.timestep >= 71:
            return {"message": f"Simulation complete. Final score: {c.score_total}"}

        # 1. Execute cascade trips queued from previous step
        self._execute_cascade_trips()

        # 2. Advance timestep
        c.timestep += 1
        c.hour_of_day = (c.hour_of_day + 1) % 24
        if c.hour_of_day == 0:
            c.day += 1
            c.daily_cloud_seed += 1

        h = c.hour_of_day

        # 3. Update load zone demands
        profile = self._demand_profile_for_hour(h)
        zone_names = ["Northtown", "Midcity", "Southport"]
        for z_name, demand in zip(zone_names, profile):
            zone = c.load_zones[z_name]
            zone.base_demand = float(demand)
            # Restore consumption (may be reduced later by shedding)
            zone.actual_consumption = float(demand)
            zone.shed_load_mw = 0.0
            # Reset voltage status
            zone.voltage_status = "normal"

        # 4. Update solar output
        solar_gen = c.generators["Solar Farm"]
        if solar_gen.status == "online" or solar_gen.status == "starting":
            forecast_solar = self._solar_shape_for_hour(h)
            cloud_effect = self._get_cloud_effect(h, c.day)
            actual_solar = forecast_solar * cloud_effect
            solar_gen.current_output = actual_solar
            solar_gen.available_capacity = actual_solar
            solar_gen.target_output = actual_solar
        else:
            solar_gen.current_output = 0.0
            solar_gen.available_capacity = 0.0
            solar_gen.target_output = 0.0
        c.actual_solar_history.append(solar_gen.current_output)

        # 5. Generator ramp (for non-solar generators)
        for g_name, g in c.generators.items():
            if g.type == "solar":
                continue

            if g.status == "starting":
                g.startup_steps_remaining -= 1
                if g.startup_steps_remaining <= 0:
                    g.status = "online"
                    g.current_output = g.min_output
                    g.target_output = max(g.target_output, g.min_output)
                continue

            if g.status == "offline" or g.status == "tripped":
                continue

            if g.status == "oscillating":
                # Oscillation pattern
                if g.oscillation_step == 1:
                    g.current_output = g.target_output * 1.15
                    g.oscillation_step = 2
                elif g.oscillation_step == 2:
                    g.current_output = g.target_output * 0.85
                    g.oscillation_step = 0
                    g.status = "online"
                continue

            if g.status == "online":
                # Ramp toward target
                target = g.target_output
                current = g.current_output
                diff = target - current
                ramp = g.ramp_rate
                if abs(diff) <= ramp:
                    g.current_output = target
                else:
                    g.current_output = current + (ramp if diff > 0 else -ramp)

        # 6. Battery update
        bat = c.battery
        power = bat.current_power_mw
        if power != 0:
            if power > 0:  # Discharge
                energy_taken = min(power, bat.max_discharge_rate_mw, bat.current_energy_mwh)
                bat.current_energy_mwh = max(0, bat.current_energy_mwh - energy_taken)
            else:  # Charge
                energy_added = min(-power, bat.max_charge_rate_mw,
                                   bat.effective_capacity_mwh - bat.current_energy_mwh)
                bat.current_energy_mwh = min(bat.effective_capacity_mwh,
                                             bat.current_energy_mwh + energy_added)
                power = -energy_added  # actual charging power

            bat.charge_discharge_count += 1

        # Update SOC
        old_soc = bat.state_of_charge
        if bat.effective_capacity_mwh > 0:
            bat.state_of_charge = bat.current_energy_mwh / bat.effective_capacity_mwh * 100
        else:
            bat.state_of_charge = 0.0

        # Cumulative cycle depth (hidden degradation)
        soc_change = abs(bat.state_of_charge - old_soc)
        bat.cumulative_cycle_depth += soc_change

        # Check battery degradation
        if bat.cumulative_cycle_depth > 200:
            excess_depth = bat.cumulative_cycle_depth - 200
            degradation_units = excess_depth // 10
            new_soh = max(0.5, 1.0 - degradation_units * 0.02)
            if new_soh < bat.state_of_health:
                old_eff = bat.effective_capacity_mwh
                bat.state_of_health = new_soh
                bat.effective_capacity_mwh = bat.capacity_mwh * bat.state_of_health
                self._add_event(
                    "battery_degradation",
                    f"Battery effective capacity reduced to {bat.effective_capacity_mwh:.1f} MWh (state of health {bat.state_of_health:.2f})"
                )

        # 7. Compute totals and power flow
        self._recompute_totals()
        self._compute_power_flow()

        # 8. Frequency computation
        total_generation_for_balance = sum(
            g.current_output for g in c.generators.values()
        )
        if bat.current_power_mw > 0:
            total_generation_for_balance += bat.current_power_mw
        elif bat.current_power_mw < 0:
            total_generation_for_balance -= abs(bat.current_power_mw)

        imbalance = total_generation_for_balance - c.total_demand
        c.net_imbalance = imbalance

        self._update_inertia()
        inertia = c.grid_inertia

        if inertia > 0:
            delta_f = imbalance / inertia * 0.5
        else:
            # No inertia -> extreme sensitivity
            delta_f = imbalance * 0.1

        c.frequency = max(49.0, min(51.0, 50.0 + delta_f))

        # Log frequency excursion
        self._log_frequency_excursion(delta_f, imbalance, inertia)

        # 9. Under-frequency load shedding
        if c.frequency < 49.5:
            self._perform_load_shedding(abs(imbalance))

        # 10. Generator trip protection
        if c.frequency < 49.0:
            self._check_generator_trip_protection()

        # 11. Line overload and fatigue check
        just_tripped = self._check_line_overloads_and_fatigue()

        # 12. Cascade check if any line just tripped
        if just_tripped:
            self._perform_cascade_check(just_tripped)

        # 13. Track fuel cost
        for g in c.generators.values():
            if g.status == "online" and g.type != "solar":
                fuel_cost = g.current_output * g.fuel_cost_per_mwh
                c.cumulative_fuel_cost += fuel_cost
            elif g.status == "online" and g.type == "solar":
                # Solar has 0 fuel cost
                pass

        # 14. Update scores
        self._update_scores()

        # 15. Record actual demand history
        c.actual_demand_history.append(c.total_demand)

        events_summary = []
        # Gather significant events from this step
        recent_events = c.event_log[-20:] if len(c.event_log) > 20 else c.event_log
        step_events = [e for e in recent_events if e.timestep == c.timestep]
        for ev in step_events:
            events_summary.append(f"[{ev.event_type}] {ev.description}")

        return {
            "timestep": c.timestep,
            "hour": c.hour_of_day,
            "day": c.day,
            "frequency": round(c.frequency, 3),
            "total_demand": round(c.total_demand, 1),
            "total_generation": round(c.total_generation, 1),
            "net_imbalance": round(c.net_imbalance, 1),
            "score": c.score_total,
            "events": events_summary,
        }

    # -------------------------------------------------------------------------
    # TOOLS
    # -------------------------------------------------------------------------

    @tool
    def get_grid_status(self) -> dict:
        """Return an overview of the current grid state.

        Returns:
            Dictionary with grid-level metrics, load zone details,
            transmission line statuses, generator statuses, and battery status.
        """
        c = self.config

        zones_info = {}
        for z_name, z in sorted(c.load_zones.items()):
            z_info = {
                "name": z.name,
                "voltage_status": z.voltage_status,
                "actual_consumption": round(z.actual_consumption, 1),
            }
            if z.shed_load_mw > 0:
                z_info["shed_load_mw"] = round(z.shed_load_mw, 1)
            zones_info[z_name] = z_info

        lines_info = {}
        for l_name, l in sorted(c.transmission_lines.items()):
            lines_info[l_name] = {
                "name": l.name,
                "loading_percent": round(l.loading_percent, 1),
                "status": l.status,
            }

        gens_info = {}
        for g_name, g in sorted(c.generators.items()):
            gens_info[g_name] = {
                "name": g.name,
                "type": g.type,
                "status": g.status,
                "current_output": round(g.current_output, 1),
                "target_output": round(g.target_output, 1),
            }

        return {
            "timestep": c.timestep,
            "hour_of_day": c.hour_of_day,
            "day": c.day,
            "frequency": round(c.frequency, 3),
            "total_demand": round(c.total_demand, 1),
            "total_generation": round(c.total_generation, 1),
            "net_imbalance": round(c.net_imbalance, 1),
            "score_total": c.score_total,
            "reliability_score": c.reliability_score,
            "cost_score": c.cost_score,
            "renewable_score": c.renewable_score,
            "load_zones": zones_info,
            "transmission_lines": lines_info,
            "generators": gens_info,
            "battery": {
                "state_of_charge": round(c.battery.state_of_charge, 1),
                "current_energy_mwh": round(c.battery.current_energy_mwh, 1),
                "charge_discharge_count": c.battery.charge_discharge_count,
            },
        }

    @tool
    def get_generator_details(self, generator_name: str) -> dict:
        """Return detailed visible information about a specific generator.

        Args:
            generator_name: Name of the generator to inspect.

        Returns:
            Dictionary with generator fields including a qualitative ramp hint.
        """
        g = self.config.generators.get(generator_name)
        if g is None:
            return "Unknown generator"

        # Qualitative ramp hint
        if g.type == "solar":
            ramp_hint = "output is weather-dependent"
        elif g.type == "coal":
            ramp_hint = "changes gradually"
        elif g.type in ("gas", "hydro"):
            ramp_hint = "responds nimbly"
        else:
            ramp_hint = "unknown"

        # Cloud cover hint for solar
        extra = {}
        if g.type == "solar":
            h = self.config.hour_of_day
            if 6 <= h <= 9 or 16 <= h <= 19:
                extra["sky_condition"] = "partly cloudy (reduced output expected)"
            elif 10 <= h <= 15:
                extra["sky_condition"] = "clear skies"

        return {
            "name": g.name,
            "type": g.type,
            "status": g.status,
            "current_output": round(g.current_output, 1),
            "target_output": round(g.target_output, 1),
            "min_output": g.min_output,
            "max_output": g.max_output,
            "available_capacity": round(g.available_capacity, 1),
            "fuel_cost_per_mwh": g.fuel_cost_per_mwh,
            "co2_per_mwh": g.co2_per_mwh,
            "base_load_flag": g.base_load_flag,
            "ramp_hint": ramp_hint,
            **extra,
        }

    @tool
    def get_line_details(self, line_name: str) -> dict:
        """Return visible details about a specific transmission line.

        Args:
            line_name: Name of the transmission line to inspect.

        Returns:
            Dictionary with line details. Does NOT include effective_capacity or thermal_fatigue.
        """
        line = self.config.transmission_lines.get(line_name)
        if line is None:
            return "Unknown transmission line"

        return {
            "name": line.name,
            "from_zone": line.from_zone,
            "to_zone": line.to_zone,
            "rated_capacity": line.rated_capacity,
            "current_flow": round(line.current_flow, 1),
            "loading_percent": round(line.loading_percent, 1),
            "status": line.status,
            "consecutive_overload_steps": line.consecutive_overload_steps,
        }

    @tool
    def get_forecast(self, type: str, horizon: int = 24) -> dict:
        """Return forecast data for demand and/or solar.

        Args:
            type: 'demand', 'solar', or 'both'.
            horizon: Number of forecast hours to return (1-24).

        Returns:
            Dictionary with requested forecast arrays.
        """
        if type not in ("demand", "solar", "both"):
            return "Unknown forecast type"

        horizon = max(1, min(24, horizon))
        c = self.config
        start = c.timestep
        result = {}

        if type in ("demand", "both"):
            demand_fc = []
            for i in range(horizon):
                idx = start + i
                if idx < len(c.demand_forecast):
                    demand_fc.append(c.demand_forecast[idx])
                else:
                    demand_fc.append(0.0)
            result["demand_forecast"] = demand_fc

        if type in ("solar", "both"):
            solar_fc = []
            for i in range(horizon):
                idx = start + i
                if idx < len(c.solar_forecast):
                    solar_fc.append(c.solar_forecast[idx])
                else:
                    solar_fc.append(0.0)
            result["solar_forecast"] = solar_fc

        return result

    @tool
    def set_generator_output(self, generator_name: str, target_mw: float) -> str:
        """Set the target output for a dispatchable generator.

        Args:
            generator_name: Name of the generator.
            target_mw: Desired output in MW.

        Returns:
            Confirmation or error message.
        """
        g = self.config.generators.get(generator_name)
        if g is None:
            return "Unknown generator"

        if g.type == "solar":
            return "Solar output is not dispatchable; output is determined by irradiance."

        if g.status == "tripped":
            return "Cannot set output on a tripped generator"
        if g.status == "starting":
            return "Cannot set output on a generator that is starting up"

        if target_mw < g.min_output or target_mw > g.max_output or target_mw > g.available_capacity:
            return "Target outside operating range"

        # Check if ramp rate would be exceeded -> oscillation
        diff = abs(target_mw - g.current_output)
        if diff > g.ramp_rate and g.ramp_rate > 0:
            g.status = "oscillating"
            g.oscillation_step = 1
            self._add_event(
                "generator_oscillation",
                f"{g.name} oscillating: ramp target {target_mw:.0f} MW exceeded {g.ramp_rate} MW/step limit"
            )

        g.target_output = target_mw
        return f"{generator_name} target set to {target_mw:.1f} MW"

    @tool
    def start_generator(self, generator_name: str) -> str:
        """Start a generator, initiating its startup sequence.

        Args:
            generator_name: Name of the generator to start.

        Returns:
            Confirmation or error message.
        """
        g = self.config.generators.get(generator_name)
        if g is None:
            return "Unknown generator"

        if g.status == "online":
            return f"{generator_name} is already online"
        if g.status == "tripped":
            return f"{generator_name} is tripped and must be reset first"

        if g.type == "solar":
            h = self.config.hour_of_day
            solar_shape = self._solar_shape_for_hour(h)
            if solar_shape <= 0:
                return "Cannot start solar farm at night"
            g.status = "online"
            g.current_output = 0.0
            g.target_output = 0.0
            return f"{generator_name} started (online immediately)"

        if g.type == "coal":
            g.status = "starting"
            g.startup_steps_remaining = 2
            return f"{generator_name} starting (will be online in 2 steps)"

        if g.type == "gas":
            g.status = "starting"
            g.startup_steps_remaining = 1
            return f"{generator_name} starting (will be online in 1 step)"

        if g.type == "hydro":
            g.status = "online"
            g.current_output = g.min_output
            g.target_output = g.min_output
            return f"{generator_name} started (online immediately)"

        return f"Cannot start {generator_name}: unknown type"

    @tool
    def stop_generator(self, generator_name: str) -> str:
        """Stop a generator, setting it offline immediately.

        Args:
            generator_name: Name of the generator to stop.

        Returns:
            Confirmation or error message.
        """
        g = self.config.generators.get(generator_name)
        if g is None:
            return "Unknown generator"

        if g.status == "offline":
            return f"{generator_name} is already offline"
        if g.status == "tripped":
            return f"Cannot stop {generator_name}: generator is tripped"

        g.status = "offline"
        g.current_output = 0.0
        g.target_output = 0.0
        self._update_inertia()
        return f"{generator_name} stopped"

    @tool
    def set_battery(self, power_mw: float) -> str:
        """Set the battery charge/discharge power.

        Args:
            power_mw: Power in MW. Positive = discharge, negative = charge.
                     Must be between -20 and +20.

        Returns:
            Confirmation or error message.
        """
        bat = self.config.battery

        if abs(power_mw) > bat.max_charge_rate_mw and power_mw < 0:
            return f"Charging rate {abs(power_mw):.1f} MW exceeds max charge rate {bat.max_charge_rate_mw:.1f} MW"
        if power_mw > bat.max_discharge_rate_mw:
            return f"Discharging rate {power_mw:.1f} MW exceeds max discharge rate {bat.max_discharge_rate_mw:.1f} MW"

        # Check SOC limits
        if power_mw > 0:  # Discharge
            if bat.current_energy_mwh <= 0:
                return "Cannot discharge: battery is empty"
        elif power_mw < 0:  # Charge
            if bat.current_energy_mwh >= bat.effective_capacity_mwh:
                return "Cannot charge: battery is full"

        bat.current_power_mw = power_mw
        return f"Battery set to {'discharge' if power_mw > 0 else 'charge'} at {abs(power_mw):.1f} MW"

    @tool
    def advance_time(self, steps: int = 1) -> dict:
        """Advance the simulation by one or more hours.

        This is the core physics tick. Each step updates loads, solar,
        generators, battery, power flow, line loading, frequency, and scores.

        Args:
            steps: Number of hours to advance (1-6).

        Returns:
            Dictionary with an events summary and updated key metrics.
        """
        if self.config.timestep >= 71:
            return {"message": f"Simulation complete. Final score: {self.config.score_total}"}

        steps = max(1, min(6, steps))
        all_events = []

        for _ in range(steps):
            result = self._advance_one_step()
            if "message" in result:
                return result
            if result.get("events"):
                all_events.extend(result["events"])

        c = self.config
        return {
            "timestep": c.timestep,
            "hour_of_day": c.hour_of_day,
            "day": c.day,
            "frequency": round(c.frequency, 3),
            "total_demand": round(c.total_demand, 1),
            "total_generation": round(c.total_generation, 1),
            "net_imbalance": round(c.net_imbalance, 1),
            "score_total": c.score_total,
            "events_summary": all_events,
        }

    @tool
    def get_event_log(self, count: int = 20) -> list:
        """Return the most recent event log entries.

        Args:
            count: Number of most recent events to retrieve (1-50).

        Returns:
            List of event entries, each with timestep, event_type, description.
        """
        count = max(1, min(50, count))
        recent = self.config.event_log[-count:] if len(self.config.event_log) > count else self.config.event_log
        return [
            {"timestep": e.timestep, "event_type": e.event_type, "description": e.description}
            for e in recent
        ]

    @tool
    def get_grid_inertia(self) -> dict:
        """Return the current total system inertia and per-generator contributions.

        Returns:
            Dictionary with total inertia and list of generator contributions.
        """
        self._update_inertia()
        contributions = []
        for g_name, g in sorted(self.config.generators.items()):
            if g.status == "online" and g.type != "solar":
                contributions.append({
                    "name": g.name,
                    "type": g.type,
                    "inertia_contribution": g.inertia_contribution,
                    "status": g.status,
                })
            elif g.status == "online" and g.type == "solar":
                contributions.append({
                    "name": g.name,
                    "type": g.type,
                    "inertia_contribution": 0.0,
                    "status": g.status,
                })

        return {
            "total_inertia": self.config.grid_inertia,
            "generator_contributions": contributions,
        }

    @tool
    def reset_protection(self, component_type: str, component_name: str) -> str:
        """Reset a tripped component back to service after a 2-step cooldown.

        Args:
            component_type: 'line' or 'generator'.
            component_name: Name of the component to reset.

        Returns:
            Confirmation or error message with cooldown info.
        """
        if component_type == "line":
            comp = self.config.transmission_lines.get(component_name)
            if comp is None:
                return "Unknown transmission line"
            if comp.status != "tripped":
                return f"{component_name} is not tripped"
            if comp.tripped_at_step is not None:
                steps_since_trip = self.config.timestep - comp.tripped_at_step
                if steps_since_trip < 2:
                    remaining = 2 - steps_since_trip
                    return f"Protection reset requires {remaining} more step(s) of cooldown."
            comp.status = "in_service"
            comp.current_flow = 0.0
            comp.loading_percent = 0.0
            comp.consecutive_overload_steps = 0
            comp.tripped_at_step = None
            self._add_event("line_restored", f"{component_name} restored to service after cooldown")
            return f"{component_name} reset and restored to service"

        elif component_type == "generator":
            comp = self.config.generators.get(component_name)
            if comp is None:
                return "Unknown generator"
            if comp.status != "tripped":
                return f"{component_name} is not tripped"
            if comp.tripped_at_step is not None:
                steps_since_trip = self.config.timestep - comp.tripped_at_step
                if steps_since_trip < 2:
                    remaining = 2 - steps_since_trip
                    return f"Protection reset requires {remaining} more step(s) of cooldown."
            comp.status = "starting"
            comp.tripped_at_step = None
            if comp.type == "coal":
                comp.startup_steps_remaining = 2
            elif comp.type == "gas":
                comp.startup_steps_remaining = 1
            elif comp.type == "hydro":
                comp.status = "online"
                comp.current_output = comp.min_output
                comp.target_output = comp.min_output
            return f"{component_name} reset and starting"

        else:
            return "Invalid component type. Use 'line' or 'generator'."

    @tool
    def run_what_if(self, action_plan: list, horizon: int = 6) -> dict:
        """Clone the current state and run a proposed action sequence for testing.

        Args:
            action_plan: List of dicts, each with 'action' (tool name) and 'params' (dict).
            horizon: Number of steps to simulate (1-12).

        Returns:
            Dictionary with narrative summary and end-state metrics.
        """
        horizon = max(1, min(12, horizon))

        # Clone the current state
        clone_config = self.config.model_dump()
        clone = TheGridWeaver(clone_config)

        # Execute the action plan
        action_map = {
            "set_generator_output": clone.set_generator_output,
            "start_generator": clone.start_generator,
            "stop_generator": clone.stop_generator,
            "set_battery": clone.set_battery,
            "reset_protection": clone.reset_protection,
        }

        for i, step_action in enumerate(action_plan):
            action_name = step_action.get("action", "")
            params = step_action.get("params", {})

            if action_name not in action_map:
                return {
                    "error": f"Action {i}: Unknown action '{action_name}'",
                    "action_index": i,
                }

            try:
                result = action_map[action_name](**params)
                if isinstance(result, str) and result.startswith("Cannot") or "refused" in result.lower() or "outside" in result.lower() or "not dispatchable" in result.lower():
                    return {
                        "error": f"Action {i} ({action_name}): {result}",
                        "action_index": i,
                    }
            except Exception as e:
                return {
                    "error": f"Action {i} ({action_name}): {str(e)}",
                    "action_index": i,
                }

        # Advance time
        all_events = []
        for _ in range(horizon):
            if clone.config.timestep >= 71:
                break
            result = clone._advance_one_step()
            if "message" in result:
                break
            if result.get("events"):
                all_events.extend(result["events"])

        c = clone.config
        return {
            "simulated_timesteps": horizon,
            "end_state": {
                "timestep": c.timestep,
                "hour_of_day": c.hour_of_day,
                "day": c.day,
                "frequency": round(c.frequency, 3),
                "total_demand": round(c.total_demand, 1),
                "total_generation": round(c.total_generation, 1),
                "net_imbalance": round(c.net_imbalance, 1),
                "score_total": c.score_total,
            },
            "events_summary": all_events,
        }

    @tool
    def record_note(self, note_text: str) -> str:
        """Record a free-text note for reference.

        Args:
            note_text: The note content.

        Returns:
            Confirmation string.
        """
        self.config.notes.append(note_text)
        return "Note recorded."


# Required module-level attributes
DATABASE_SCHEMA = [LoadZone, TransmissionLine, Generator, BatteryStorage, EventEntry, GridState]
TOOL_CLASS = TheGridWeaver
