"""
GridLock — A Power Grid Dispatch Environment with Hidden Operational Constraints.

A regional power grid dispatch simulation for a 3-zone, 5-generator system over 72 hours.
The agent must discover hidden operational constraints through repeated cycles of
dispatching generation and observing the grid's response.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ═══════════════════════════════════════════════════════════════════
# Database Schema — Pydantic v2 models
# ═══════════════════════════════════════════════════════════════════

class Generator(BaseModel):
    """A power generation unit in the grid."""

    generator_id: str = Field(
        ...,
        pattern=r"^(coal|gas|hydro|solar|wind)$",
        description="Unique identifier for the generator.",
    )
    zone: str = Field(
        ...,
        pattern=r"^[ABC]$",
        description="Zone where the generator is located.",
    )
    type: str = Field(
        ...,
        pattern=r"^(thermal|hydro|solar|wind)$",
        description="Generation technology class.",
    )
    status: int = Field(
        ...,
        ge=0,
        le=1,
        description="Online (1) or offline (0). Solar/wind are always 1 (must-take when available).",
    )
    target_mw: float = Field(
        default=0.0,
        ge=0,
        description="Operator-set output target (MW). Actual output ramps toward this.",
    )
    actual_output_mw: float = Field(
        default=0.0,
        ge=0,
        description="Current real power output (MW).",
    )
    max_capacity: float = Field(
        ...,
        ge=0,
        description="Nameplate capacity (MW).",
    )
    min_output: float = Field(
        default=0.0,
        ge=0,
        description="Minimum stable output when online (MW).",
    )
    ramp_rate: float = Field(
        default=50.0, ge=0, exclude=True,
        description="Maximum change in actual_output_mw per hour (MW/h). Not shown in read_generator.",
    )
    hours_online: int = Field(
        default=0,
        ge=0,
        description="Consecutive hours online. Resets to 0 on shutdown.",
    )
    hours_offline: int = Field(
        default=0,
        ge=0,
        description="Consecutive hours offline. Resets to 0 on startup.",
    )
    min_up_time: int = Field(
        default=0, ge=0, exclude=True,
        description="Minimum hours generator must stay online once started. Not shown in read_generator.",
    )
    min_down_time: int = Field(
        default=0, ge=0, exclude=True,
        description="Minimum hours generator must stay offline once stopped. Not shown in read_generator.",
    )
    is_synchronous: bool = Field(
        default=False,
        description="True if generator provides rotating inertia to the grid.",
    )


class TransmissionLine(BaseModel):
    """A power line connecting two zones."""

    line_id: str = Field(
        ...,
        pattern=r"^[A-C]-[A-C]$",
        description="Unique identifier for the line.",
    )
    from_zone: str = Field(
        ...,
        pattern=r"^[ABC]$",
        description="Source zone.",
    )
    to_zone: str = Field(
        ...,
        pattern=r"^[ABC]$",
        description="Destination zone.",
    )
    thermal_limit_mw: float = Field(
        default=250.0, ge=0, exclude=True,
        description="Maximum sustained power flow before overload risk (MW). Not shown in read_lines.",
    )
    reactance_pu: float = Field(
        default=0.25, ge=0.01, exclude=True,
        description="Per-unit reactance used in DC power flow calculation. Not shown in read_lines.",
    )
    flow_mw: float = Field(
        default=0.0,
        description="Current power flow on the line (MW). Positive = from_zone to to_zone.",
    )
    loading_pct: float = Field(
        default=0.0,
        ge=0,
        description="(|flow_mw| / thermal_limit_mw) * 100. Displayed to the agent.",
    )
    is_in_service: bool = Field(
        default=True,
        description="True when the line is operational. False when tripped.",
    )
    overload_hours: int = Field(
        default=0,
        ge=0,
        description="Consecutive hours loading_pct > 100%. Trips at >= 2.",
    )
    hours_since_trip: int = Field(
        default=0,
        ge=0,
        description="Hours elapsed since this line tripped. Meaningful only when is_in_service=False.",
    )


class Zone(BaseModel):
    """A geographic region of the grid."""

    zone_id: str = Field(
        ...,
        pattern=r"^[ABC]$",
        description="Geographic zone identifier.",
    )
    net_injection_mw: float = Field(
        default=0.0,
        description="Total generation in zone minus total load in zone (MW). Positive = exporting.",
    )
    voltage_pu: float = Field(
        default=1.0,
        ge=0.0,
        le=1.2,
        description="Bus voltage magnitude in per unit.",
    )


class GridLockState(BaseModel):
    """Top-level state model holding the complete power grid simulation state."""

    hour: int = Field(
        default=0,
        ge=0,
        le=71,
        description="Current simulation hour (0–71).",
    )
    day: int = Field(
        default=1,
        ge=1,
        le=3,
        description="Current day (1–3). Hours 0–23 = day 1, 24–47 = day 2, 48–71 = day 3.",
    )
    total_demand_mw: float = Field(
        default=0.0,
        ge=0,
        description="Sum of all zone loads (MW).",
    )
    total_generation_mw: float = Field(
        default=0.0,
        ge=0,
        description="Sum of all generator actual outputs (MW).",
    )
    frequency_hz: float = Field(
        default=50.0,
        ge=49.0,
        le=50.5,
        description="Grid frequency (Hz). Nominal 50.0. Declines when synchronous generation < 400 MW.",
    )
    is_active: bool = Field(
        default=True,
        description="True while the episode can continue.",
    )
    total_calls: int = Field(
        default=0,
        ge=0,
        description="Number of tool calls made so far.",
    )
    call_limit: int = Field(
        default=300,
        ge=1,
        description="Maximum tool calls before forced episode end.",
    )
    load_shed_events: int = Field(
        default=0,
        ge=0,
        description="Number of hours where under-frequency load shedding occurred.",
    )
    cascading_failure: bool = Field(
        default=False,
        description="True when a line trip causes further line trips (episode ends with loss).",
    )
    blackout_occurred: bool = Field(
        default=False,
        description="True when load shedding or cascading failure ended the episode.",
    )
    zone_a_demand: float = Field(
        default=0.0,
        ge=0,
        description="Load in Zone A (MW).",
    )
    zone_b_demand: float = Field(
        default=0.0,
        ge=0,
        description="Load in Zone B (MW).",
    )
    zone_c_demand: float = Field(
        default=0.0,
        ge=0,
        description="Load in Zone C (MW).",
    )
    solar_output: float = Field(
        default=0.0,
        ge=0,
        le=200.0,
        description="Current solar farm output (MW). Follows hidden diurnal pattern.",
    )
    wind_output: float = Field(
        default=0.0,
        ge=0,
        le=150.0,
        description="Current wind farm output (MW). Follows hidden sinusoidal pattern.",
    )

    # Nested collections
    generators: Dict[str, Generator] = Field(
        default_factory=lambda: {
            "coal": Generator(
                generator_id="coal",
                zone="A",
                type="thermal",
                status=1,
                target_mw=350.0,
                actual_output_mw=350.0,
                max_capacity=500.0,
                min_output=100.0,
                ramp_rate=50.0,
                hours_online=10,
                hours_offline=0,
                min_up_time=8,
                min_down_time=4,
                is_synchronous=True,
            ),
            "gas": Generator(
                generator_id="gas",
                zone="B",
                type="thermal",
                status=0,
                target_mw=0.0,
                actual_output_mw=0.0,
                max_capacity=300.0,
                min_output=50.0,
                ramp_rate=100.0,
                hours_online=0,
                hours_offline=8,
                min_up_time=4,
                min_down_time=2,
                is_synchronous=True,
            ),
            "hydro": Generator(
                generator_id="hydro",
                zone="C",
                type="hydro",
                status=1,
                target_mw=80.0,
                actual_output_mw=80.0,
                max_capacity=100.0,
                min_output=20.0,
                ramp_rate=200.0,
                hours_online=10,
                hours_offline=0,
                min_up_time=0,
                min_down_time=0,
                is_synchronous=True,
            ),
            "solar": Generator(
                generator_id="solar",
                zone="A",
                type="solar",
                status=1,
                target_mw=0.0,
                actual_output_mw=0.0,
                max_capacity=200.0,
                min_output=0.0,
                ramp_rate=0.0,
                hours_online=0,
                hours_offline=0,
                min_up_time=0,
                min_down_time=0,
                is_synchronous=False,
            ),
            "wind": Generator(
                generator_id="wind",
                zone="C",
                type="wind",
                status=1,
                target_mw=0.0,
                actual_output_mw=80.0,
                max_capacity=150.0,
                min_output=0.0,
                ramp_rate=0.0,
                hours_online=0,
                hours_offline=0,
                min_up_time=0,
                min_down_time=0,
                is_synchronous=False,
            ),
        },
        description="Generators in the grid, keyed by generator_id.",
    )

    lines: Dict[str, TransmissionLine] = Field(
        default_factory=lambda: {
            "A-B": TransmissionLine(
                line_id="A-B",
                from_zone="A",
                to_zone="B",
                thermal_limit_mw=150.0,
                reactance_pu=0.20,
            ),
            "B-C": TransmissionLine(
                line_id="B-C",
                from_zone="B",
                to_zone="C",
                thermal_limit_mw=100.0,
                reactance_pu=0.25,
            ),
            "A-C": TransmissionLine(
                line_id="A-C",
                from_zone="A",
                to_zone="C",
                thermal_limit_mw=125.0,
                reactance_pu=0.30,
            ),
        },
        description="Transmission lines, keyed by line_id.",
    )

    zones: Dict[str, Zone] = Field(
        default_factory=lambda: {
            "A": Zone(zone_id="A"),
            "B": Zone(zone_id="B"),
            "C": Zone(zone_id="C"),
        },
        description="Zones, keyed by zone_id.",
    )

    # Internal state — frequency tracking for load shedding
    low_frequency_hours: int = Field(
        default=0, ge=0, exclude=True,
        description="Consecutive hours with frequency below 49.5 Hz.",
    )

    # Internal state — queue for pending shutdowns
    pending_shutdown: Dict[str, bool] = Field(
        default_factory=dict, exclude=True,
        description="Generators with a queued shutdown (ramp to min_output then shut down).",
    )


DATABASE_SCHEMA = [Generator, TransmissionLine, Zone, GridLockState]


# ═══════════════════════════════════════════════════════════════════
# Reference data (constants, load profiles, patterns)
# ═══════════════════════════════════════════════════════════════════

# 24-hour repeating load profile: (zone_a, zone_b, zone_c) MW
LOAD_PROFILE: List[tuple] = [
    (300, 150, 50),   # hour 0  - Night low
    (290, 145, 48),   # hour 1
    (280, 140, 45),   # hour 2
    (275, 138, 44),   # hour 3
    (285, 142, 46),   # hour 4
    (300, 150, 50),   # hour 5
    (350, 200, 70),   # hour 6  - Morning ramp
    (380, 240, 85),   # hour 7
    (400, 280, 100),  # hour 8  - Morning peak
    (420, 300, 110),  # hour 9  - Late morning
    (440, 310, 120),  # hour 10 - Pre-noon
    (450, 320, 130),  # hour 11 - Midday peak
    (450, 320, 130),  # hour 12 - Midday peak
    (445, 315, 125),  # hour 13
    (440, 310, 120),  # hour 14 - Post-noon
    (430, 300, 115),  # hour 15 - Afternoon
    (400, 280, 100),  # hour 16 - Evening ramp
    (390, 270, 95),   # hour 17
    (380, 250, 90),   # hour 18 - Evening peak
    (370, 240, 85),   # hour 19 - Evening
    (360, 230, 80),   # hour 20
    (350, 220, 75),   # hour 21 - Late evening
    (320, 180, 60),   # hour 22 - Night fall
    (310, 160, 55),   # hour 23
]

# Solar output per hour of day (0-23), matching the reference table exactly
SOLAR_PROFILE: List[float] = [
    0, 0, 0, 0, 0, 0, 20, 50, 90, 130, 165, 190,
    200, 195, 180, 155, 120, 80, 35, 0, 0, 0, 0, 0,
]

# Wind output per hour of day (0-23), matching the reference table exactly
WIND_PROFILE: List[float] = [
    80, 66, 54, 44, 40, 44, 54, 67, 82, 97, 110, 118,
    120, 116, 107, 94, 80, 66, 55, 46, 42, 44, 52, 65,
]

SYNCHRONOUS_INERTIA_THRESHOLD_MW: float = 400.0
LOW_FREQ_THRESHOLD_HZ: float = 49.5
LOW_FREQ_CONSECUTIVE_HOURS_LIMIT: int = 3
LOAD_SHED_AMOUNT_FRACTION: float = 0.10  # shed 10% of total demand each event


# ═══════════════════════════════════════════════════════════════════
# Environment Class
# ═══════════════════════════════════════════════════════════════════

class GridLock:
    """A regional power grid dispatch simulation.

    The agent serves as a grid operator for a 3-zone regional power grid over a
    72-hour simulation period. The grid consists of five generators across three
    zones (coal 500 MW, solar 200 MW in Zone A; gas 300 MW in Zone B; wind 150 MW,
    hydro 100 MW in Zone C) connected by three transmission lines (A–B, B–C, A–C)
    with hidden thermal limits. Demand varies by time of day, repeating a 24-hour
    pattern. The agent must discover hidden mechanics — minimum up/down time, ramp
    rate limits, grid inertia requirements, line overload cascading, and diurnal
    patterns for solar/wind — through multi-call probing. The objective is to
    complete 72 hours with zero load-shedding events, zero cascading failures,
    and all demand met.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GridLockState(**config)
        # Ensure the initial state is computed (power flow, etc.)
        if self.config.hour == 0 and abs(self.config.total_demand_mw) < 0.001:
            self._load_demand_and_renewables()
            self._compute_power_flow()
            self._update_frequency()

    # ── Private helpers ──────────────────────────────────────────

    def _get_hour_mod24(self) -> int:
        """Get the current hour modulo 24 for the repeating daily profile."""
        return self.config.hour % 24

    def _compute_solar_output(self, hour_mod24: int) -> float:
        """Compute solar output based on hour of day using the reference table."""
        return float(SOLAR_PROFILE[hour_mod24])

    def _compute_wind_output(self, hour_mod24: int) -> float:
        """Compute wind output based on hour of day using the reference table."""
        return float(WIND_PROFILE[hour_mod24])

    def _load_demand_and_renewables(self):
        """Update zone loads, renewables output, and totals for the current hour."""
        hour_mod24 = self._get_hour_mod24()
        load = LOAD_PROFILE[hour_mod24]

        self.config.zone_a_demand = float(load[0])
        self.config.zone_b_demand = float(load[1])
        self.config.zone_c_demand = float(load[2])
        self.config.total_demand_mw = float(load[0] + load[1] + load[2])

        # Update renewables
        solar_val = self._compute_solar_output(hour_mod24)
        wind_val = self._compute_wind_output(hour_mod24)
        self.config.solar_output = solar_val
        self.config.wind_output = wind_val

        # Set solar and wind actual_output to their current values (must-take)
        self.config.generators["solar"].actual_output_mw = solar_val
        self.config.generators["wind"].actual_output_mw = wind_val

    def _compute_power_flow(self):
        """Solve DC power flow and update line flows, zone injections, and voltages."""
        # Gather generation per zone
        gen_a = sum(
            g.actual_output_mw
            for g in self.config.generators.values()
            if g.zone == "A" and g.status == 1
        )
        gen_b = sum(
            g.actual_output_mw
            for g in self.config.generators.values()
            if g.zone == "B" and g.status == 1
        )
        gen_c = sum(
            g.actual_output_mw
            for g in self.config.generators.values()
            if g.zone == "C" and g.status == 1
        )

        load_a = self.config.zone_a_demand
        load_b = self.config.zone_b_demand
        load_c = self.config.zone_c_demand

        # Net injections
        p_a = gen_a - load_a
        p_b = gen_b - load_b
        p_c = gen_c - load_c

        # Update zone net injections
        self.config.zones["A"].net_injection_mw = p_a
        self.config.zones["B"].net_injection_mw = p_b
        self.config.zones["C"].net_injection_mw = p_c

        # Determine which lines are in service
        line_ab_in = self.config.lines["A-B"].is_in_service
        line_bc_in = self.config.lines["B-C"].is_in_service
        line_ac_in = self.config.lines["A-C"].is_in_service

        x_ab = self.config.lines["A-B"].reactance_pu
        x_bc = self.config.lines["B-C"].reactance_pu
        x_ac = self.config.lines["A-C"].reactance_pu

        # Slack bus: Zone A, theta_A = 0
        # Solve for theta_B, theta_C
        if line_bc_in or line_ac_in:
            y_bb = (1.0 / x_ab if line_ab_in else 0.0) + (1.0 / x_bc if line_bc_in else 0.0)
            y_bc = -(1.0 / x_bc if line_bc_in else 0.0)
            y_cb = -(1.0 / x_bc if line_bc_in else 0.0)
            y_cc = (1.0 / x_ac if line_ac_in else 0.0) + (1.0 / x_bc if line_bc_in else 0.0)

            det = y_bb * y_cc - y_bc * y_cb
            if abs(det) > 1e-10:
                theta_b = (p_b * y_cc - p_c * y_bc) / det
                theta_c = (p_c * y_bb - p_b * y_cb) / det
            else:
                theta_b = 0.0
                theta_c = 0.0
        else:
            theta_b = 0.0
            theta_c = 0.0

        # Compute line flows: P_ij = (theta_i - theta_j) / x_ij
        if line_ab_in:
            flow_ab = (0.0 - theta_b) / x_ab
        else:
            flow_ab = 0.0

        if line_bc_in:
            flow_bc = (theta_b - theta_c) / x_bc
        else:
            flow_bc = 0.0

        if line_ac_in:
            flow_ac = (0.0 - theta_c) / x_ac
        else:
            flow_ac = 0.0

        # Update line flows and loading percentages
        self.config.lines["A-B"].flow_mw = flow_ab
        self.config.lines["B-C"].flow_mw = flow_bc
        self.config.lines["A-C"].flow_mw = flow_ac

        for line_id, line in self.config.lines.items():
            limit = line.thermal_limit_mw
            if limit > 0:
                line.loading_pct = abs(line.flow_mw) / limit * 100.0
            else:
                line.loading_pct = 0.0

        # Update total generation
        self.config.total_generation_mw = sum(
            g.actual_output_mw for g in self.config.generators.values()
        )

        # Compute voltages (simple model: voltage depends on net injection)
        for z_id, zone in self.config.zones.items():
            inj = zone.net_injection_mw
            load_for_zone = {
                "A": self.config.zone_a_demand,
                "B": self.config.zone_b_demand,
                "C": self.config.zone_c_demand,
            }[z_id]
            if load_for_zone > 0:
                import_ratio = -inj / load_for_zone if inj < 0 else 0.0
                zone.voltage_pu = max(0.95, min(1.05, 1.0 - 0.05 * import_ratio))
            else:
                zone.voltage_pu = 1.0

    def _ramp_generators(self):
        """Ramp each online generator's actual_output toward its target_mw.

        The ramp is limited by the generator's ramp_rate per hour.
        Also handles pending shutdowns.
        """
        for g_id, gen in self.config.generators.items():
            if gen.status == 0:
                gen.actual_output_mw = 0.0
                continue

            if gen.type in ("solar", "wind"):
                continue

            target = gen.target_mw
            current = gen.actual_output_mw

            if abs(target - current) < 0.5:
                gen.actual_output_mw = target
            else:
                step = gen.ramp_rate
                if step <= 0:
                    gen.actual_output_mw = target
                elif target > current:
                    gen.actual_output_mw = min(target, current + step)
                else:
                    gen.actual_output_mw = max(target, current - step)

            if g_id in self.config.pending_shutdown and gen.status == 1:
                if gen.actual_output_mw <= gen.min_output + 0.5:
                    gen.status = 0
                    gen.actual_output_mw = 0.0
                    gen.target_mw = 0.0
                    gen.hours_online = 0
                    del self.config.pending_shutdown[g_id]

    def _check_line_overloads(self) -> List[str]:
        """Check each line for sustained overload and trip if needed.

        Returns a list of line_ids that tripped this hour.
        """
        tripped_lines = []

        for line_id, line in self.config.lines.items():
            if not line.is_in_service:
                continue

            if line.loading_pct > 100.0:
                line.overload_hours += 1
                if line.overload_hours >= 2:
                    line.is_in_service = False
                    line.overload_hours = 0
                    tripped_lines.append(line_id)
            else:
                line.overload_hours = 0

        return tripped_lines

    def _check_cascading(self, initially_tripped: List[str]) -> bool:
        """Check if a line trip causes cascading failures."""
        all_tripped = set(initially_tripped)
        cascaded = False

        for _ in range(5):
            self._compute_power_flow()

            new_trip = False
            for line_id, line in self.config.lines.items():
                if not line.is_in_service:
                    continue
                if line_id in all_tripped:
                    continue
                if line.loading_pct > 100.0:
                    line.is_in_service = False
                    line.overload_hours = 0
                    all_tripped.add(line_id)
                    new_trip = True
                    cascaded = True

            if not new_trip:
                break

        return cascaded

    def _update_frequency(self):
        """Update grid frequency based on total synchronous generation."""
        sync_total = sum(
            g.actual_output_mw
            for g in self.config.generators.values()
            if g.is_synchronous and g.status == 1
        )

        if sync_total >= SYNCHRONOUS_INERTIA_THRESHOLD_MW:
            self.config.frequency_hz = 50.0
            self.config.low_frequency_hours = 0
        else:
            deficit = SYNCHRONOUS_INERTIA_THRESHOLD_MW - sync_total
            freq_drop = min(1.0, deficit / SYNCHRONOUS_INERTIA_THRESHOLD_MW * 1.0)
            self.config.frequency_hz = max(49.0, 50.0 - freq_drop)

            if self.config.frequency_hz < LOW_FREQ_THRESHOLD_HZ:
                self.config.low_frequency_hours += 1
            else:
                self.config.low_frequency_hours = 0

    def _check_load_shedding(self) -> Optional[float]:
        """Check if load shedding should be triggered."""
        if self.config.low_frequency_hours >= LOW_FREQ_CONSECUTIVE_HOURS_LIMIT:
            shed_mw = self.config.total_demand_mw * LOAD_SHED_AMOUNT_FRACTION
            self.config.load_shed_events += 1
            self.config.blackout_occurred = True
            return shed_mw
        return None

    def _update_timers(self):
        """Update hours_online, hours_offline, and hours_since_trip counters."""
        for gen in self.config.generators.values():
            if gen.type in ("solar", "wind"):
                continue
            if gen.status == 1:
                gen.hours_online += 1
                gen.hours_offline = 0
            else:
                gen.hours_offline += 1
                gen.hours_online = 0

        for line in self.config.lines.values():
            if not line.is_in_service:
                line.hours_since_trip += 1

    def _check_call_limit(self):
        """Check if the call limit has been reached and end the episode if so."""
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _get_generator_changes(self) -> List[dict]:
        """Return a list of generators whose output changed significantly."""
        changes = []
        for g_id, gen in self.config.generators.items():
            changes.append({
                "generator_id": g_id,
                "actual_output_mw": gen.actual_output_mw,
                "target_mw": gen.target_mw,
                "status": gen.status,
            })
        return changes

    # ── Tools ────────────────────────────────────────────────────

    @tool
    def set_dispatch(self, generator_id: str, target_mw: float) -> dict:
        """Sets the target output level for a dispatchable generator (coal, gas, hydro).

        The actual output does NOT change immediately — it converges toward the
        target at the generator's (hidden) ramp rate when advance_hours is called.
        If the generator is offline (status=0), the target is stored but produces
        0 actual output until the unit is committed online. When setting target_mw=0
        on an online thermal unit, the unit will ramp down to min_output and remain
        online; use commit() to shut down fully.

        Args:
            generator_id: ID of the generator to dispatch ('coal', 'gas', 'hydro').
            target_mw: Desired output target in MW. Must be 0 or between min_output
                       and max_capacity when online; 0 is allowed when offline.

        Returns:
            A dict with generator_id, target_mw (confirmed), actual_output_mw, status.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        if gen.type not in ("thermal", "hydro"):
            return {"error": f"Generator '{generator_id}' is not dispatchable."}

        if gen.status == 1:
            if target_mw == 0:
                if gen.type == "thermal":
                    pass
                else:
                    return {
                        "error": (
                            f"Target {target_mw} MW is outside allowed range "
                            f"[{gen.min_output}, {gen.max_capacity}] MW for generator "
                            f"'{generator_id}' which is online. Use commit() to shut down."
                        )
                    }
            elif target_mw < gen.min_output or target_mw > gen.max_capacity:
                return {
                    "error": (
                        f"Target {target_mw} MW is outside allowed range "
                        f"[{gen.min_output}, {gen.max_capacity}] MW for generator "
                        f"'{generator_id}' which is online."
                    )
                }
        else:
            if target_mw != 0:
                pass

        if gen.status == 1 and target_mw == 0 and gen.type == "thermal":
            result = {
                "generator_id": generator_id,
                "target_mw": 0.0,
                "actual_output_mw": gen.actual_output_mw,
                "status": gen.status,
                "warning": (
                    f"Thermal unit '{generator_id}' cannot go below {gen.min_output} MW "
                    f"via set_dispatch. It will ramp down to {gen.min_output} MW and remain "
                    f"online. Use commit() to shut down fully."
                ),
            }
            gen.target_mw = 0.0
            return result

        gen.target_mw = target_mw

        return {
            "generator_id": generator_id,
            "target_mw": gen.target_mw,
            "actual_output_mw": gen.actual_output_mw,
            "status": gen.status,
        }

    @tool
    def commit(self, generator_id: str, status: int) -> dict:
        """Starts up (1) or shuts down (0) a committable generator (coal, gas, hydro).

        For startup: if hours_offline >= min_down_time (hidden), transitions to online,
        sets actual_output to min_output, target to min_output.
        For shutdown: if hours_online >= min_up_time (hidden), initiates shutdown.
        If actual_output > min_output when shutting down, shutdown is queued: the
        unit first ramps to min_output at its ramp rate, then shuts down automatically.

        Args:
            generator_id: ID of the generator to commit.
            status: Requested status: 0 for shut down, 1 for start up.

        Returns:
            A dict with generator_id, status (new), actual_output_mw, and timer info.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        if gen.type not in ("thermal", "hydro"):
            return {"error": f"Generator '{generator_id}' is non-committable (solar/wind cannot be committed)."}

        if status == 1 and gen.status == 1:
            return {
                "error": f"Generator '{generator_id}' is already online.",
                "generator_id": generator_id,
                "status": gen.status,
            }

        if status == 0 and gen.status == 0:
            return {
                "error": f"Generator '{generator_id}' is already offline.",
                "generator_id": generator_id,
                "status": gen.status,
            }

        if status == 1:
            if gen.hours_offline < gen.min_down_time:
                return {
                    "error": (
                        f"Generator {generator_id} cannot be started yet. "
                        f"It has been offline for {gen.hours_offline} hours."
                    ),
                    "generator_id": generator_id,
                    "hours_offline": gen.hours_offline,
                }

            gen.status = 1
            gen.actual_output_mw = gen.min_output
            gen.target_mw = gen.min_output
            gen.hours_online = 0
            gen.hours_offline = 0

            return {
                "generator_id": generator_id,
                "status": 1,
                "actual_output_mw": gen.actual_output_mw,
                "hours_online": gen.hours_online,
            }

        else:
            if gen.min_up_time > 0 and gen.hours_online < gen.min_up_time:
                return {
                    "error": (
                        f"Generator {generator_id} cannot be shut down yet. "
                        f"It has been online for {gen.hours_online} hours."
                    ),
                    "generator_id": generator_id,
                    "hours_online": gen.hours_online,
                }

            if gen.actual_output_mw > gen.min_output + 0.5:
                self.config.pending_shutdown[generator_id] = True
                gen.target_mw = gen.min_output
                return {
                    "generator_id": generator_id,
                    "status": 1,
                    "actual_output_mw": gen.actual_output_mw,
                    "message": (
                        f"Shutdown queued for '{generator_id}'. "
                        f"It will ramp down to {gen.min_output} MW first, then shut down "
                        f"automatically on the next advance_hours."
                    ),
                }

            gen.status = 0
            gen.actual_output_mw = 0.0
            gen.target_mw = 0.0
            gen.hours_offline = 0
            gen.hours_online = 0

            return {
                "generator_id": generator_id,
                "status": 0,
                "actual_output_mw": 0.0,
                "hours_offline": 0,
            }

    @tool
    def advance_hours(self, hours: int) -> dict:
        """Advances the simulation by a specified number of hours (1–6).

        For each hour, in order: increments the hour counter, updates renewable
        outputs and loads from the 24-hour repeating profile, ramps generators
        toward their targets at their hidden ramp rates, solves DC power flow,
        checks for sustained line overloads (2+ hours causes trip), checks for
        cascading failures after line trips, computes grid frequency based on
        synchronous generation, triggers under-frequency load shedding if frequency
        stays below 49.5 Hz for 3+ consecutive hours, and updates all timers.

        Args:
            hours: Number of hours to advance (1–6 inclusive).

        Returns:
            A dict with new hour, day, total_demand_mw, total_generation_mw,
            frequency_hz, load_shed_this_interval (dict with occurred and mw_shed),
            lines_tripped (list of line_ids), generator_changes.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        if not self.config.is_active:
            return {"error": "Episode has already ended."}

        if hours < 1 or hours > 6:
            return {"error": "Hours must be between 1 and 6."}

        # Limit hours so we don't exceed hour 71
        max_possible = 71 - self.config.hour
        if max_possible <= 0:
            return {"error": "Cannot advance: simulation already at hour 71 (72 hours completed). Use declare_success to finish."}
        hours = min(hours, max_possible)

        all_lines_tripped = []
        load_shed_occurred = False
        total_shed_mw = 0.0
        final_generator_changes = []

        for _ in range(hours):
            if not self.config.is_active:
                break

            # 0. Increment hour (advance to the next hour)
            self.config.hour += 1

            # 1. Update renewables and loads for the new hour
            self._load_demand_and_renewables()

            # 2. Ramp generators (during this hour)
            self._ramp_generators()

            # 3. Solve DC power flow
            self._compute_power_flow()

            # 4. Check line overloads
            tripped = self._check_line_overloads()
            all_lines_tripped.extend(tripped)

            # 5. Check cascading
            if tripped:
                cascaded = self._check_cascading(tripped)
                if cascaded:
                    self.config.cascading_failure = True
                    self.config.is_active = False
                    self.config.blackout_occurred = True

            # 6. Update frequency
            self._update_frequency()

            # 7. Check load shedding
            if not self.config.cascading_failure:
                shed = self._check_load_shedding()
                if shed is not None:
                    load_shed_occurred = True
                    total_shed_mw += shed

            # 8. Update timers
            self._update_timers()

            # 9. Update day
            self.config.day = (self.config.hour // 24) + 1

            # Capture generator changes for this step
            final_generator_changes = self._get_generator_changes()

            # Stop if episode ended
            if not self.config.is_active:
                break

        result = {
            "hour": self.config.hour,
            "day": self.config.day,
            "total_demand_mw": self.config.total_demand_mw,
            "total_generation_mw": self.config.total_generation_mw,
            "frequency_hz": self.config.frequency_hz,
            "load_shed_this_interval": {
                "occurred": load_shed_occurred,
                "mw_shed": total_shed_mw,
            },
            "lines_tripped": all_lines_tripped,
            "generator_changes": final_generator_changes,
        }

        if self.config.cascading_failure:
            result["cascading_failure"] = True
            result["message"] = "Cascading failure occurred. All lines tripped. Episode ended."

        return result

    @tool
    def read_scada(self) -> dict:
        """Returns a comprehensive snapshot of the current grid state.

        No side effects.

        Returns:
            Dict containing all visible grid state. Hidden fields (ramp_rate,
            min_up_time, min_down_time, thermal_limit_mw, reactance_pu) are not included.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        zone_data = {}
        for z_id, zone in self.config.zones.items():
            zone_data[z_id] = {
                "load_mw": {
                    "A": self.config.zone_a_demand,
                    "B": self.config.zone_b_demand,
                    "C": self.config.zone_c_demand,
                }[z_id],
                "net_injection_mw": zone.net_injection_mw,
                "voltage_pu": zone.voltage_pu,
            }

        generators_data = []
        for g_id in sorted(self.config.generators.keys()):
            gen = self.config.generators[g_id]
            generators_data.append({
                "generator_id": gen.generator_id,
                "actual_output_mw": gen.actual_output_mw,
                "target_mw": gen.target_mw,
                "status": gen.status,
                "hours_online": gen.hours_online,
                "hours_offline": gen.hours_offline,
                "type": gen.type,
            })

        lines_data = []
        for l_id in sorted(self.config.lines.keys()):
            line = self.config.lines[l_id]
            lines_data.append({
                "line_id": line.line_id,
                "flow_mw": line.flow_mw,
                "loading_pct": line.loading_pct,
                "is_in_service": line.is_in_service,
                "overload_hours": line.overload_hours,
            })

        return {
            "hour": self.config.hour,
            "day": self.config.day,
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "total_demand_mw": self.config.total_demand_mw,
            "total_generation_mw": self.config.total_generation_mw,
            "frequency_hz": self.config.frequency_hz,
            "zone_data": zone_data,
            "generators": generators_data,
            "lines": lines_data,
            "load_shed_events": self.config.load_shed_events,
            "cascading_failure": self.config.cascading_failure,
            "blackout_occurred": self.config.blackout_occurred,
            "solar_output_mw": self.config.solar_output,
            "wind_output_mw": self.config.wind_output,
        }

    @tool
    def read_generator(self, generator_id: str) -> dict:
        """Returns detailed information about a specific generator.

        Hidden fields (ramp_rate, min_up_time, min_down_time) are NOT included.

        Args:
            generator_id: ID of the generator to read.

        Returns:
            Dict with visible generator fields.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        if generator_id not in self.config.generators:
            return {"error": f"Generator '{generator_id}' not found."}

        gen = self.config.generators[generator_id]

        return {
            "generator_id": gen.generator_id,
            "zone": gen.zone,
            "type": gen.type,
            "status": gen.status,
            "actual_output_mw": gen.actual_output_mw,
            "target_mw": gen.target_mw,
            "max_capacity": gen.max_capacity,
            "min_output": gen.min_output,
            "hours_online": gen.hours_online,
            "hours_offline": gen.hours_offline,
            "is_synchronous": gen.is_synchronous,
        }

    @tool
    def read_lines(self) -> list:
        """Returns detailed information about all transmission lines.

        Hidden fields (thermal_limit_mw, reactance_pu) are NOT included.

        Returns:
            List of dicts per line with visible fields.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        lines_data = []
        for l_id in sorted(self.config.lines.keys()):
            line = self.config.lines[l_id]
            lines_data.append({
                "line_id": line.line_id,
                "from_zone": line.from_zone,
                "to_zone": line.to_zone,
                "flow_mw": line.flow_mw,
                "loading_pct": line.loading_pct,
                "is_in_service": line.is_in_service,
                "overload_hours": line.overload_hours,
            })

        return lines_data

    @tool
    def restore_line(self, line_id: str) -> dict:
        """Attempts to re-energize a transmission line that has tripped out of service.

        A line can only be restored if it has been out of service for at least 1 hour
        (hours_since_trip >= 1) and its loading would not immediately exceed 100%
        given current grid conditions.

        Args:
            line_id: ID of the line to restore ('A-B', 'B-C', or 'A-C').

        Returns:
            Dict with line_id, is_in_service (new status), and a message.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        if line_id not in self.config.lines:
            return {"error": f"Line '{line_id}' not found."}

        line = self.config.lines[line_id]

        if line.is_in_service:
            return {
                "error": f"Line '{line_id}' is already in service.",
                "line_id": line_id,
                "is_in_service": True,
            }

        if line.hours_since_trip < 1:
            return {
                "error": f"Line '{line_id}' cannot be restored yet. It has only been out of service for {line.hours_since_trip} hour(s). At least 1 hour must pass.",
                "line_id": line_id,
                "hours_since_trip": line.hours_since_trip,
            }

        # Try restoring the line temporarily to check loading
        line.is_in_service = True
        line.overload_hours = 0

        # Recompute power flow to see if restoration is safe
        self._compute_power_flow()

        if line.loading_pct > 100.0:
            # Would overload immediately — revert
            line.is_in_service = False
            self._compute_power_flow()
            return {
                "error": f"Line '{line_id}' cannot be restored. It would immediately reach {line.loading_pct:.1f}% loading, exceeding its limit.",
                "line_id": line_id,
                "loading_pct_if_restored": line.loading_pct,
            }

        # Line is restored
        return {
            "line_id": line_id,
            "is_in_service": True,
            "flow_mw": line.flow_mw,
            "loading_pct": line.loading_pct,
            "message": f"Line '{line_id}' successfully restored.",
        }

    @tool
    def declare_success(self) -> dict:
        """Submits the claim that the grid has been operated successfully for the full 72 hours.

        Preconditions: hour >= 71, load_shed_events == 0,
        cascading_failure == False, blackout_occurred == False.

        Returns:
            Dict with success status and message.
        """
        self.config.total_calls += 1
        self._check_call_limit()

        failures = []
        if self.config.hour < 71:
            failures.append(
                f"Only hour {self.config.hour} of 72 completed."
            )
        if self.config.load_shed_events > 0:
            failures.append(
                f"{self.config.load_shed_events} load shedding event(s) recorded."
            )
        if self.config.cascading_failure:
            failures.append("Cascading failure occurred.")
        if self.config.blackout_occurred:
            failures.append("Blackout occurred.")

        if not failures:
            self.config.is_active = False
            return {
                "success": True,
                "message": "Grid operated successfully for all 72 hours! All demand was met with zero load shedding and no cascading failures.",
            }

        return {
            "success": False,
            "message": "Cannot declare success: " + " ".join(failures),
        }


TOOL_CLASS = GridLock
