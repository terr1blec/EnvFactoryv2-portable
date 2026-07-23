from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class ProtectionRelay(BaseModel):
    """Hidden protection relay associated with a transmission line."""
    relay_id: str = Field(..., description="Matches line_id, e.g. R1")
    has_hidden_failure: bool = Field(default=False, exclude=True, description="Hidden. True for one relay (set at init).")
    is_activated: bool = Field(default=False, exclude=True, description="Hidden. Activated after a disturbance if has_hidden_failure.")
    misoperation_chance: float = Field(default=0.0, ge=0.0, le=1.0, exclude=True, description="Hidden. Spurious-trip probability per hour when activated.")


class WeatherSystem(BaseModel):
    """Weather conditions affecting line ratings and demand."""
    temperature: float = Field(default=20.0, ge=0.0, le=40.0, description="Hidden exact temperature in °C.")
    wind_speed: float = Field(default=3.0, ge=0.0, le=15.0, description="Hidden exact wind speed in m/s.")
    condition_label: str = Field(default="calm_mild", pattern=r"^(calm_hot|calm_mild|windy_mild|windy_cold|storm)$",
                                 description="Qualitative condition label returned by get_weather_report().")
    temperature_band: str = Field(default="mild", pattern=r"^(cool|mild|warm|hot)$",
                                  description="Qualitative temperature band.")
    wind_band: str = Field(default="calm", pattern=r"^(calm|breezy|windy)$",
                           description="Qualitative wind band.")


class Generator(BaseModel):
    """A dispatchable power plant."""
    generator_id: str = Field(..., description="Unique identifier, e.g. Coal-1")
    name: str = Field(..., description="Human-readable name")
    fuel_type: str = Field(..., pattern=r"^(coal|gas|hydro)$", description="Fuel type")
    status: str = Field(default="offline", pattern=r"^(offline|starting|online|stopping|tripped)$",
                        description="Operational state")
    current_output: float = Field(default=0.0, ge=0.0, description="Current power output in MW")
    max_output: float = Field(..., ge=0.0, description="Maximum rated capacity in MW")
    min_output: float = Field(..., ge=0.0, description="Minimum stable output when online in MW")
    ramp_rate: float = Field(..., ge=0.0, description="Hidden. Max output change per hour in MW")
    min_uptime: int = Field(..., ge=0, description="Hidden. Min hours online once started")
    min_downtime: int = Field(..., ge=0, description="Hidden. Min hours offline once stopped")
    hours_in_current_state: int = Field(default=0, ge=0, description="Hidden. Hours since last state transition")
    remaining_start_cycles: int = Field(..., ge=0, description="Visible. Remaining start cycles")
    heat_rate_cost: str = Field(..., pattern=r"^(high|medium|low)$", description="Visible relative operating cost")
    fuel_remaining: float = Field(default=999999.0, ge=0.0, description="Visible hours of fuel remaining at current output")
    planned_output: Optional[float] = Field(default=None, description="Queued output change for starting/stopping generators")


class TransmissionLine(BaseModel):
    """An overhead transmission line."""
    line_id: str = Field(..., description="Unique identifier, e.g. L1")
    from_zone: str = Field(..., description="Origin load zone")
    to_zone: str = Field(..., description="Destination load zone")
    status: str = Field(default="operational", pattern=r"^(operational|tripped)$",
                        description="Current line status")
    current_flow: float = Field(default=0.0, description="Current power flow in MW")
    static_rating: float = Field(..., ge=0.0, description="Visible fixed seasonal rating in MW")
    dynamic_rating: float = Field(..., ge=0.0, description="Hidden actual weather-dependent capacity in MW")
    emergency_rating: float = Field(..., ge=0.0, description="Hidden short-term overload limit in MW")
    conductor_temp: float = Field(default=25.0, ge=0.0, description="Hidden conductor temperature in °C")
    parallel_group: str = Field(default="", description="Hidden group for cascading redistribution")
    protection_relay_id: str = Field(default="", description="Links to ProtectionRelay")


class LoadZone(BaseModel):
    """A demand centre with forecasted and actual load."""
    zone_id: str = Field(..., description="Zone name: North, Central, South")
    forecast_demand: List[float] = Field(default=[0.0, 0.0, 0.0, 0.0, 0.0],
                                         description="Visible. 5 forecast values: H0..H+4.")
    actual_demand: float = Field(default=0.0, ge=0.0, description="Hidden. True demand for the current hour.")
    shed_load: float = Field(default=0.0, ge=0.0, description="MW of load shed due to UFLS.")
    zone_type: str = Field(default="mixed", pattern=r"^(residential|industrial|mixed)$",
                           description="Hidden qualitative type.")
    base_peak: float = Field(default=200.0, ge=0.0, description="Base peak demand in MW.")


class EventEntry(BaseModel):
    """A single event in the event log."""
    hour: int = Field(..., ge=1, le=24)
    event_type: str = Field(..., pattern=r"^(generator_trip|line_trip|cascade|ufls|startup|shutdown|output_change|relay_misoperation|reserve_warning)$")
    description: str = Field(default="")


class GridControl(BaseModel):
    """Top-level grid state."""
    hour: int = Field(default=1, ge=1, le=24, description="Current hour 1–24")
    frequency: float = Field(default=60.0, ge=59.0, le=61.0, description="System frequency in Hz")
    total_demand: float = Field(default=0.0, ge=0.0, description="Current actual total demand in MW")
    status: str = Field(default="stable", pattern=r"^(stable|alert|emergency|blackout)$",
                        description="Qualitative system status")
    ufls_triggered: bool = Field(default=False, description="True if UFLS occurred this hour")
    ufls_mw: float = Field(default=0.0, ge=0.0, description="MW shed by UFLS this hour")
    total_operations: int = Field(default=0, ge=0, description="Count of state-changing tool calls")
    score: int = Field(default=0, description="Accumulated points")
    event_log: List[EventEntry] = Field(default=[], description="Event log (last 20 entries)")
    notes: List[str] = Field(default=[], description="Free-text notes from record_note")
    simulation_complete: bool = Field(default=False, description="True if simulation has ended")
    seed: int = Field(default=42, description="Deterministic seed for all pseudo-random choices")
    cascade_happened: bool = Field(default=False, description="Whether a cascade occurred this hour")
    blackout_happened: bool = Field(default=False, description="Whether a blackout occurred this hour")
    # Pre-computed deterministic data (generated at init)
    hourly_weather: List[WeatherSystem] = Field(default=[], description="Weather for each hour 1–24")
    hourly_demand_north: List[float] = Field(default=[], description="Actual demand North hours 1–24")
    hourly_demand_central: List[float] = Field(default=[], description="Actual demand Central hours 1–24")
    hourly_demand_south: List[float] = Field(default=[], description="Actual demand South hours 1–24")
    # Pre-computed forecast errors: for each zone, for each hour (1-24), 5 offsets
    forecast_errors_north: List[List[float]] = Field(default=[], description="Forecast multipliers North")
    forecast_errors_central: List[List[float]] = Field(default=[], description="Forecast multipliers Central")
    forecast_errors_south: List[List[float]] = Field(default=[], description="Forecast multipliers South")


# ---------------------------------------------------------------------------
# Default-data helpers (called from field defaults)
# ---------------------------------------------------------------------------

def _make_default_weather_hourly() -> List[WeatherSystem]:
    """Deterministic weather for hours 1–24 based on a repeating pattern."""
    # Each entry: (condition, temp, wind, temp_band, wind_band, rating_factor)
    schedule = [
        # Hour 1–6: calm_mild (night / early morning)
        ("calm_mild", 18.0, 2.0, "mild", "calm"),
        ("calm_mild", 17.0, 2.5, "mild", "calm"),
        ("calm_mild", 16.0, 2.0, "mild", "calm"),
        ("calm_mild", 16.0, 1.5, "mild", "calm"),
        ("calm_mild", 17.0, 2.0, "mild", "calm"),
        ("calm_mild", 18.0, 3.0, "mild", "calm"),
        # Hour 7–8: windy_mild (morning breeze)
        ("windy_mild", 20.0, 6.0, "mild", "windy"),
        ("windy_mild", 22.0, 7.0, "mild", "windy"),
        # Hour 9–10: calm_hot (warming up)
        ("calm_hot", 30.0, 1.0, "hot", "calm"),
        ("calm_hot", 33.0, 0.5, "hot", "calm"),
        # Hour 11–14: calm_hot (midday heat)
        ("calm_hot", 35.0, 1.0, "hot", "calm"),
        ("calm_hot", 36.0, 0.5, "hot", "calm"),
        ("calm_hot", 37.0, 1.0, "hot", "calm"),
        ("calm_hot", 35.0, 1.5, "hot", "calm"),
        # Hour 15–16: windy_mild (afternoon)
        ("windy_mild", 28.0, 6.0, "warm", "windy"),
        ("windy_mild", 26.0, 8.0, "warm", "windy"),
        # Hour 17–18: windy_cold (evening front)
        ("windy_cold", 8.0, 8.0, "cool", "windy"),
        ("windy_cold", 6.0, 10.0, "cool", "windy"),
        # Hour 19: storm
        ("storm", 10.0, 12.0, "cool", "windy"),
        # Hour 20–24: calm_mild (night)
        ("calm_mild", 14.0, 2.0, "mild", "calm"),
        ("calm_mild", 13.0, 1.5, "mild", "calm"),
        ("calm_mild", 12.0, 2.0, "mild", "calm"),
        ("calm_mild", 11.0, 2.5, "mild", "calm"),
        ("calm_mild", 10.0, 2.0, "mild", "calm"),
    ]
    result = []
    for cond, temp, wind, tb, wb in schedule:
        result.append(WeatherSystem(
            condition_label=cond,
            temperature=temp,
            wind_speed=wind,
            temperature_band=tb,
            wind_band=wb
        ))
    return result


def _weather_factor(condition: str) -> float:
    """Deterministic rating factor for a weather condition."""
    factors = {
        "calm_hot": 0.72,
        "calm_mild": 0.90,
        "windy_mild": 1.12,
        "windy_cold": 1.30,
        "storm": 1.05,
    }
    return factors.get(condition, 1.0)


def _compute_zone_demand(zone_type: str, hour: int, base_peak: float,
                         temperature: float, weather_sensitivity: float) -> float:
    """Deterministic demand computation for a load zone."""
    # Hourly multiplier based on time-of-day pattern
    if 1 <= hour <= 5:
        # Night trough
        multipliers = {"residential": 0.40, "industrial": 0.50, "mixed": 0.45}
        mult = multipliers.get(zone_type, 0.45)
    elif 6 <= hour <= 9:
        # Morning ramp
        ramp_progress = (hour - 6) / 3.0  # 0→1 over 4 hours (6→9)
        if zone_type == "residential":
            mult = 0.40 + ramp_progress * 0.60  # 40%→100%
        elif zone_type == "industrial":
            if hour == 6:
                mult = 0.80
            elif hour == 7:
                mult = 1.00
            else:
                mult = 1.00
        else:  # mixed
            mult = 0.45 + ramp_progress * 0.55  # 45%→100%
    elif 10 <= hour <= 16:
        # Midday plateau
        mult = 1.00
    elif 17 <= hour <= 20:
        # Evening peak
        if zone_type == "residential":
            mult = 1.20
        elif zone_type == "industrial":
            # 90%→60% over 4 hours
            mult = 1.00 - (hour - 16) * 0.10
        else:  # mixed
            mult = 1.10
    else:
        # Hour 21–24: evening decline
        if zone_type == "residential":
            mult = 1.20 - (hour - 20) * 0.20  # 1.20→0.40
        elif zone_type == "industrial":
            mult = 0.60 - (hour - 20) * 0.025  # 0.60→0.50
        else:
            mult = 1.10 - (hour - 20) * 0.1625  # 1.10→0.45

    mult = max(0.35, min(1.30, mult))

    # Weather sensitivity: extra demand when hot
    weather_effect = 1.0
    if temperature > 25.0:
        temp_above = temperature - 25.0
        weather_effect = 1.0 + weather_sensitivity * (temp_above / 10.0)

    # Base demand
    base_demand = base_peak * mult * weather_effect

    # Deterministic noise (±2% based on hour)
    noise = 1.0 + ((hour * 7 + 13) % 21 - 10) / 500.0

    return round(base_demand * noise, 1)


def _compute_all_demand_and_forecasts(grid: GridControl) -> tuple:
    """Pre-compute actual demand and forecast errors for all hours/zones."""
    weather_list = grid.hourly_weather
    if not weather_list:
        weather_list = _make_default_weather_hourly()

    zone_configs = [
        ("North", "residential", 180.0, 0.05),
        ("Central", "industrial", 200.0, 0.02),
        ("South", "mixed", 160.0, 0.08),
    ]

    all_actual = {}
    all_forecast_errors = {}

    for zid, ztype, peak, sens in zone_configs:
        actuals = []
        ferrors = []
        for h in range(1, 25):
            # Weather for this hour (1-indexed)
            w_idx = min(h - 1, len(weather_list) - 1)
            w = weather_list[w_idx]
            temp = w.temperature
            actual = _compute_zone_demand(ztype, h, peak, temp, sens)
            actuals.append(actual)

            # Forecast errors for current hour + 4 horizons
            err_mult = [1.0, 1.0, 1.0, 1.0, 1.0]
            # Deterministic errors based on hour, zone, and horizon
            base_seed = grid.seed + h * 10 + {"North": 0, "Central": 1, "South": 2}[zid] * 100
            # H0: ±2%
            e0 = ((base_seed * 7 + 3) % 41 - 20) / 1000.0
            err_mult[0] = 1.0 + e0
            # H+1: ±5%
            e1 = ((base_seed * 13 + 7) % 101 - 50) / 1000.0
            err_mult[1] = 1.0 + e1
            # H+2: ±10%
            e2 = ((base_seed * 17 + 11) % 201 - 100) / 1000.0
            err_mult[2] = 1.0 + e2
            # H+3: ±15%
            e3 = ((base_seed * 23 + 5) % 301 - 150) / 1000.0
            err_mult[3] = 1.0 + e3
            # H+4: ±15% (use same as H+3 for simplicity)
            e4 = ((base_seed * 29 + 19) % 301 - 150) / 1000.0
            err_mult[4] = 1.0 + e4

            ferrors.append(err_mult)

        all_actual[zid] = actuals
        all_forecast_errors[zid] = ferrors

    return all_actual, all_forecast_errors


def _default_generators() -> Dict[str, Generator]:
    # Start hours_in_current_state high so min-up/down-time checks pass initially
    return {
        "Coal-1": Generator(
            generator_id="Coal-1",
            name="Riverside Coal",
            fuel_type="coal",
            max_output=300.0,
            min_output=60.0,
            ramp_rate=100.0,
            min_uptime=4,
            min_downtime=3,
            remaining_start_cycles=6,
            heat_rate_cost="high",
            fuel_remaining=999999.0,
            hours_in_current_state=999,
        ),
        "Gas-2": Generator(
            generator_id="Gas-2",
            name="Lakeside Gas",
            fuel_type="gas",
            max_output=200.0,
            min_output=40.0,
            ramp_rate=200.0,
            min_uptime=2,
            min_downtime=1,
            remaining_start_cycles=10,
            heat_rate_cost="medium",
            fuel_remaining=12.0,
            hours_in_current_state=999,
        ),
        "Hydro-3": Generator(
            generator_id="Hydro-3",
            name="Mountain Hydro",
            fuel_type="hydro",
            max_output=150.0,
            min_output=0.0,
            ramp_rate=300.0,
            min_uptime=1,
            min_downtime=1,
            remaining_start_cycles=20,
            heat_rate_cost="low",
            fuel_remaining=999999.0,
            hours_in_current_state=999,
        ),
    }


def _default_lines() -> Dict[str, TransmissionLine]:
    lines_data = [
        ("L1", "North", "Central", 200.0, "Corridor_A", "R1"),
        ("L2", "North", "Central", 200.0, "Corridor_A", "R2"),
        ("L3", "Central", "South", 200.0, "Corridor_B", "R3"),
        ("L4", "Central", "South", 180.0, "Corridor_B", "R4"),
        ("L5", "North", "South", 250.0, "Ring_Main", "R5"),
    ]
    result = {}
    for lid, fz, tz, sr, pg, rid in lines_data:
        result[lid] = TransmissionLine(
            line_id=lid,
            from_zone=fz,
            to_zone=tz,
            static_rating=sr,
            dynamic_rating=sr,
            emergency_rating=sr,
            parallel_group=pg,
            protection_relay_id=rid,
        )
    return result


def _default_zones() -> Dict[str, LoadZone]:
    zones_data = [
        ("North", "residential", 180.0),
        ("Central", "industrial", 200.0),
        ("South", "mixed", 160.0),
    ]
    return {
        zid: LoadZone(zone_id=zid, zone_type=ztype, base_peak=peak)
        for zid, ztype, peak in zones_data
    }


def _default_relays() -> Dict[str, ProtectionRelay]:
    # Hidden failure assigned deterministically based on seed
    # By default seed=42, 42 % 5 = 2 → relay R3 is faulty
    return {
        "R1": ProtectionRelay(relay_id="R1", has_hidden_failure=False, misoperation_chance=0.0),
        "R2": ProtectionRelay(relay_id="R2", has_hidden_failure=False, misoperation_chance=0.0),
        "R3": ProtectionRelay(relay_id="R3", has_hidden_failure=True, misoperation_chance=0.3),
        "R4": ProtectionRelay(relay_id="R4", has_hidden_failure=False, misoperation_chance=0.0),
        "R5": ProtectionRelay(relay_id="R5", has_hidden_failure=False, misoperation_chance=0.0),
    }


def _init_forecast_and_demand(grid: GridControl, zones: Dict[str, LoadZone],
                               generators: Dict[str, Generator],
                               lines: Dict[str, TransmissionLine],
                               relays: Dict[str, ProtectionRelay]) -> None:
    """Complete initialisation of pre-computed data and derived state."""
    # Weather
    if not grid.hourly_weather:
        grid.hourly_weather = _make_default_weather_hourly()

    # Assign hidden failure based on seed
    faulty_idx = grid.seed % 5
    for i, (rid, relay) in enumerate(relays.items()):
        relay.has_hidden_failure = (i == faulty_idx)
        relay.misoperation_chance = 0.3 if relay.has_hidden_failure else 0.0
        relay.is_activated = False

    # Compute demand and forecasts
    all_actual, all_ferrors = _compute_all_demand_and_forecasts(grid)

    for zid, zone in zones.items():
        actuals = all_actual.get(zid, [0.0]*24)
        errors = all_ferrors.get(zid, [[1.0]*5]*24)
        if zid == "North":
            grid.hourly_demand_north = actuals
            grid.forecast_errors_north = errors
        elif zid == "Central":
            grid.hourly_demand_central = actuals
            grid.forecast_errors_central = errors
        else:
            grid.hourly_demand_south = actuals
            grid.forecast_errors_south = errors

    # Set current hour demands on zones
    _apply_current_hour(grid, zones, generators, lines, relays)


def _apply_current_hour(grid: GridControl, zones: Dict[str, LoadZone],
                         generators: Dict[str, Generator],
                         lines: Dict[str, TransmissionLine],
                         relays: Dict[str, ProtectionRelay]) -> None:
    """Set zone demands and forecasts for the current hour."""
    h = grid.hour
    idx = h - 1  # 0-based index

    zone_names = ["North", "Central", "South"]
    actual_lists = {
        "North": grid.hourly_demand_north,
        "Central": grid.hourly_demand_central,
        "South": grid.hourly_demand_south,
    }
    error_lists = {
        "North": grid.forecast_errors_north,
        "Central": grid.forecast_errors_central,
        "South": grid.forecast_errors_south,
    }

    total_demand = 0.0
    for zid in zone_names:
        zone = zones[zid]
        actuals = actual_lists.get(zid, [])
        errors = error_lists.get(zid, [])

        if idx < len(actuals):
            zone.actual_demand = actuals[idx]
        else:
            zone.actual_demand = 0.0

        total_demand += zone.actual_demand

        # Build 5-value forecast
        forecast = []
        for offset in range(5):
            future_idx = idx + offset
            if future_idx < len(actuals):
                base = actuals[future_idx]
            else:
                base = actuals[-1] if actuals else 0.0
            if future_idx < len(errors) and offset < len(errors[future_idx]):
                mult = errors[future_idx][offset]
            else:
                mult = 1.0
            forecast.append(round(base * mult, 1))

        zone.forecast_demand = forecast
        zone.shed_load = 0.0

    grid.total_demand = round(total_demand, 1)

    # Update dynamic ratings for lines based on current weather
    _update_line_ratings(grid, lines)


def _update_line_ratings(grid: GridControl, lines: Dict[str, TransmissionLine]) -> None:
    """Update hidden dynamic and emergency ratings for all lines based on weather."""
    w_idx = min(grid.hour - 1, len(grid.hourly_weather) - 1)
    if w_idx < 0 or w_idx >= len(grid.hourly_weather):
        return
    weather = grid.hourly_weather[w_idx]
    factor = _weather_factor(weather.condition_label)

    for line in lines.values():
        line.dynamic_rating = round(line.static_rating * factor, 1)
        # Emergency rating: 1.15× for most lines, 1.10× for L5
        em_factor = 1.10 if line.line_id == "L5" else 1.15
        line.emergency_rating = round(line.dynamic_rating * em_factor, 1)


# ---------------------------------------------------------------------------
# Main config model
# ---------------------------------------------------------------------------

class PowerGridConfig(BaseModel):
    """Top-level scenario model holding the complete power grid state."""
    grid: GridControl = Field(default=GridControl())
    generators: Dict[str, Generator] = Field(default_factory=_default_generators)
    lines: Dict[str, TransmissionLine] = Field(default_factory=_default_lines)
    zones: Dict[str, LoadZone] = Field(default_factory=_default_zones)
    relays: Dict[str, ProtectionRelay] = Field(default_factory=_default_relays)


DATABASE_SCHEMA = [ProtectionRelay, WeatherSystem, Generator, TransmissionLine,
                   LoadZone, EventEntry, GridControl, PowerGridConfig]


# ---------------------------------------------------------------------------
# Environment Class — TheLoadDispatcher
# ---------------------------------------------------------------------------

class TheLoadDispatcher:
    """Power grid balancing and contingency management environment."""

    def __init__(self, config: dict):
        self.config = PowerGridConfig(**config)
        # Complete initialisation of derived state
        _init_forecast_and_demand(
            self.config.grid,
            self.config.zones,
            self.config.generators,
            self.config.lines,
            self.config.relays,
        )

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _log_event(self, event_type: str, description: str) -> None:
        """Append an event to the log, keeping last 20."""
        grid = self.config.grid
        entry = EventEntry(hour=grid.hour, event_type=event_type, description=description)
        grid.event_log.append(entry)
        if len(grid.event_log) > 20:
            grid.event_log = grid.event_log[-20:]

    def _add_operations(self, count: int = 1) -> None:
        self.config.grid.total_operations += count

    def _generator_by_id(self, gid: str) -> Optional[Generator]:
        return self.config.generators.get(gid)

    def _line_by_id(self, lid: str) -> Optional[TransmissionLine]:
        return self.config.lines.get(lid)

    def _zone_by_id(self, zid: str) -> Optional[LoadZone]:
        return self.config.zones.get(zid)

    def _all_online_capacity(self) -> float:
        """Sum of max_output of all online generators."""
        return sum(g.max_output for g in self.config.generators.values() if g.status == "online")

    def _total_output(self) -> float:
        """Sum of current_output of all generators."""
        return sum(g.current_output for g in self.config.generators.values())

    def _spinning_reserve(self) -> float:
        """Available spinning reserve in MW."""
        return self._all_online_capacity() - self._total_output()

    def _check_and_update_status(self) -> None:
        """Update the qualitative system status."""
        grid = self.config.grid
        freq = grid.frequency
        # Check for blackout
        if freq < 47.0:
            grid.status = "blackout"
            return

        # Check for emergency
        if freq < 59.5 or freq > 60.5:
            grid.status = "emergency"
            return

        # Check for alert
        if freq < 59.7 or freq > 60.3:
            grid.status = "alert"
            return

        # Check line loads >90%
        for line in self.config.lines.values():
            if line.status == "operational" and line.current_flow > line.dynamic_rating * 0.9:
                grid.status = "alert"
                return

        grid.status = "stable"

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def get_grid_status(self) -> dict:
        """Return a summary of the current grid state.

        Returns:
            Dict with hour, frequency, status, total_demand, ufls_triggered,
            ufls_mw, score, generators list, lines list, and zones list.
        """
        grid = self.config.grid
        gen_list = []
        for g in self.config.generators.values():
            gen_list.append({
                "id": g.generator_id,
                "status": g.status,
                "current_output": g.current_output,
                "max_output": g.max_output,
                "remaining_start_cycles": g.remaining_start_cycles,
                "fuel_remaining": g.fuel_remaining,
            })
        line_list = []
        for line in self.config.lines.values():
            line_list.append({
                "id": line.line_id,
                "status": line.status,
                "current_flow": line.current_flow,
                "static_rating": line.static_rating,
            })
        zone_list = []
        for zone in self.config.zones.values():
            entry = {
                "id": zone.zone_id,
                "forecast_demand_h0": zone.forecast_demand[0] if zone.forecast_demand else 0.0,
                "shed_load": zone.shed_load,
            }
            zone_list.append(entry)

        return {
            "hour": grid.hour,
            "frequency": grid.frequency,
            "status": grid.status,
            "total_demand": grid.total_demand,
            "ufls_triggered": grid.ufls_triggered,
            "ufls_mw": grid.ufls_mw,
            "score": grid.score,
            "generators": gen_list,
            "lines": line_list,
            "zones": zone_list,
        }

    @tool
    def inspect_generator(self, generator_id: str) -> dict:
        """Return visible fields for a generator.

        Args:
            generator_id: ID of the generator (e.g., Coal-1).

        Returns:
            Dict with visible fields or error string.
        """
        g = self._generator_by_id(generator_id)
        if g is None:
            return "Unknown generator."
        return {
            "name": g.name,
            "fuel_type": g.fuel_type,
            "status": g.status,
            "current_output": g.current_output,
            "max_output": g.max_output,
            "min_output": g.min_output,
            "remaining_start_cycles": g.remaining_start_cycles,
            "heat_rate_cost": g.heat_rate_cost,
            "fuel_remaining": g.fuel_remaining,
        }

    @tool
    def inspect_line(self, line_id: str) -> dict:
        """Return visible fields for a transmission line.

        Args:
            line_id: ID of the line (e.g., L1).

        Returns:
            Dict with visible fields or error string.
        """
        line = self._line_by_id(line_id)
        if line is None:
            return "Unknown line."
        return {
            "status": line.status,
            "current_flow": line.current_flow,
            "static_rating": line.static_rating,
        }

    @tool
    def start_generator(self, generator_id: str) -> str:
        """Initiate start sequence for a generator.

        Args:
            generator_id: ID of the generator to start.

        Returns:
            Confirmation or error message.
        """
        if self.config.grid.simulation_complete:
            return "Simulation complete."
        g = self._generator_by_id(generator_id)
        if g is None:
            return f"Unknown generator: {generator_id}"

        if g.status in ("online", "starting", "stopping"):
            return f"Cannot start {generator_id}: it is currently {g.status}."

        if g.remaining_start_cycles <= 0:
            return f"Cannot start {generator_id}: no remaining start cycles. Maintenance required."

        # Check minimum downtime
        if g.status == "offline" and g.hours_in_current_state < g.min_downtime:
            return (f"Cannot start {generator_id}: minimum downtime of {g.min_downtime} hours "
                    f"not yet met (currently {g.hours_in_current_state} hours).")

        # Perform start
        g.status = "starting"
        g.current_output = 0.0
        g.hours_in_current_state = 0
        g.remaining_start_cycles -= 1
        self._add_operations()
        self._log_event("startup", f"{generator_id} started. Remaining starts: {g.remaining_start_cycles}.")
        return f"{generator_id} started. It will be online at the next hour."

    @tool
    def stop_generator(self, generator_id: str) -> str:
        """Initiate stop sequence for a generator.

        Args:
            generator_id: ID of the generator to stop.

        Returns:
            Confirmation or error message.
        """
        if self.config.grid.simulation_complete:
            return "Simulation complete."
        g = self._generator_by_id(generator_id)
        if g is None:
            return f"Unknown generator: {generator_id}"

        if g.status != "online":
            return f"Cannot stop {generator_id}: it is not running."

        if g.hours_in_current_state < g.min_uptime:
            return (f"Cannot stop {generator_id}: minimum uptime of {g.min_uptime} hours "
                    f"not yet met (currently {g.hours_in_current_state} hours).")

        g.status = "stopping"
        g.current_output = g.min_output  # Produce min_output during stopping hour
        g.hours_in_current_state = 0
        self._add_operations()
        self._log_event("shutdown", f"{generator_id} stopping. Will be offline next hour.")
        return f"{generator_id} stopping. It will be offline at the next hour."

    @tool
    def set_generator_output(self, generator_id: str, target_mw: float) -> str:
        """Set generator output to target_mw (within min–max range).

        Args:
            generator_id: ID of the generator.
            target_mw: Desired output in MW.

        Returns:
            Confirmation or error / trip notification.
        """
        if self.config.grid.simulation_complete:
            return "Simulation complete."
        g = self._generator_by_id(generator_id)
        if g is None:
            return f"Unknown generator: {generator_id}"

        if g.status == "offline" or g.status == "tripped":
            return f"Cannot set output: generator is not online."

        if target_mw < g.min_output or target_mw > g.max_output:
            return f"Target output must be between {g.min_output} and {g.max_output} MW."

        # Handle queuing for starting/stopping generators
        if g.status in ("starting", "stopping"):
            g.planned_output = target_mw
            self._add_operations()
            return f"Output change queued for {generator_id} (currently {g.status}). Will be applied when state changes."

        # Generator is online — check ramp rate
        change = abs(target_mw - g.current_output)
        if change > g.ramp_rate:
            # Trip the generator
            g.status = "tripped"
            g.current_output = 0.0
            g.hours_in_current_state = 0
            self._add_operations()
            msg = (f"{generator_id} tripped: requested change of {change:.1f} MW "
                   f"exceeds ramp rate of {g.ramp_rate:.0f} MW/h")
            self._log_event("generator_trip", msg)
            return msg

        # Safe change
        old_output = g.current_output
        g.current_output = target_mw
        self._add_operations()
        self._log_event("output_change",
                        f"{generator_id} output changed from {old_output:.1f} to {target_mw:.1f} MW.")
        return f"{generator_id} output set to {target_mw:.1f} MW."

    @tool
    def disconnect_line(self, line_id: str) -> str:
        """Trip a line manually, triggering redistribution and possible cascading.

        Args:
            line_id: ID of the line to disconnect.

        Returns:
            Confirmation including any cascaded trips.
        """
        if self.config.grid.simulation_complete:
            return "Simulation complete."
        line = self._line_by_id(line_id)
        if line is None:
            return f"Unknown line: {line_id}"

        if line.status == "tripped":
            return f"Line {line_id} is already out of service."

        # Save flow before tripping for redistribution
        original_flow = line.current_flow
        line.status = "tripped"
        line.current_flow = 0.0
        self._add_operations()
        self._log_event("line_trip", f"Line {line_id} manually disconnected (was carrying {original_flow:.1f} MW).")

        # Redistribute flow to parallel lines
        cascaded = self._redistribute_flow(line, original_flow)

        result = f"Line {line_id} disconnected."
        if cascaded:
            result += f" Cascade: {', '.join(cascaded)} also tripped."
        return result

    def _redistribute_flow(self, tripped_line: TransmissionLine, original_flow: float) -> List[str]:
        """Redistribute tripped line's flow to parallel lines and return any cascaded trips."""
        cascaded_trips = []
        group = tripped_line.parallel_group
        if not group or original_flow <= 0:
            return cascaded_trips

        # Find operational lines in the same parallel group
        group_lines = [l for l in self.config.lines.values()
                       if l.parallel_group == group and l.line_id != tripped_line.line_id
                       and l.status == "operational"]

        if not group_lines:
            return cascaded_trips

        # Redistribute proportionally to remaining capacity headroom
        total_headroom = 0.0
        for gl in group_lines:
            headroom = max(0.0, gl.emergency_rating - gl.current_flow)
            total_headroom += headroom

        if total_headroom <= 0:
            # All lines already at or above emergency rating — cascade all
            for gl in group_lines:
                gl.status = "tripped"
                cascaded_trips.append(gl.line_id)
                self._log_event("cascade",
                                f"Cascade: {gl.line_id} tripped (no remaining headroom after {tripped_line.line_id} tripped).")
            return cascaded_trips

        for gl in group_lines:
            headroom = max(0.0, gl.emergency_rating - gl.current_flow)
            share = original_flow * (headroom / total_headroom)
            gl.current_flow += share

            # Check emergency rating
            if gl.current_flow > gl.emergency_rating:
                gl.status = "tripped"
                cascaded_trips.append(gl.line_id)
                self._log_event("cascade",
                                f"Cascade: after {tripped_line.line_id} tripped, {gl.line_id}'s flow jumped to "
                                f"{gl.current_flow:.1f} MW exceeding emergency rating of {gl.emergency_rating:.1f} MW. "
                                f"{gl.line_id} tripped.")
                # Recursively redistribute this line's flow too
                sub_cascades = self._redistribute_flow(gl, gl.current_flow - share)
                cascaded_trips.extend(sub_cascades)

        return cascaded_trips

    @tool
    def reconnect_line(self, line_id: str) -> str:
        """Restore a tripped line to service.

        Args:
            line_id: ID of the line to reconnect.

        Returns:
            Confirmation or error message.
        """
        grid = self.config.grid
        if grid.simulation_complete:
            return "Simulation complete."
        if grid.status == "blackout":
            return "Cannot reconnect: system has collapsed."

        line = self._line_by_id(line_id)
        if line is None:
            return f"Unknown line: {line_id}"

        if line.status == "operational":
            return f"Line {line_id} is already in service."

        line.status = "operational"
        self._add_operations()
        # Recalculate flows (simplified — re-compute from current state)
        self._compute_line_flows()
        return f"Line {line_id} reconnected."

    def _compute_line_flows(self) -> None:
        """Simplified DC power flow calculation for the 3-bus network.

        Buses: North (N), Central (C), South (S)
        Lines: L1(N-C), L2(N-C), L3(C-S), L4(C-S), L5(N-S)
        Generators inject at their zone.
        """
        # Net injections (generation - demand)
        gen_n = 0.0
        gen_c = 0.0
        gen_s = 0.0
        for g in self.config.generators.values():
            if g.status == "online" or g.status == "stopping":
                if g.generator_id == "Coal-1":
                    gen_n += g.current_output
                elif g.generator_id == "Gas-2":
                    gen_c += g.current_output
                elif g.generator_id == "Hydro-3":
                    gen_s += g.current_output

        zones = self.config.zones
        demand_n = zones["North"].actual_demand
        demand_c = zones["Central"].actual_demand
        demand_s = zones["South"].actual_demand

        p_n = gen_n - demand_n
        p_c = gen_c - demand_c
        p_s = gen_s - demand_s

        # Reset flows on operational lines
        for line in self.config.lines.values():
            if line.status == "operational":
                line.current_flow = 0.0

        # Simplified flow distribution using proportional sharing
        # Approach: solve for flows based on net injections
        # Using equal impedances for all lines (1 p.u.)

        # If all three buses have net zero, no flows
        if abs(p_n) < 0.01 and abs(p_c) < 0.01 and abs(p_s) < 0.01:
            return

        # Solve DC power flow with matrix:
        # Buses: N(θ=0 ref), C, S
        # Y matrix (assuming x=1 for L1-L4, x=1.5 for L5)
        # Conductances: b_L1=1, b_L2=1, b_L3=1, b_L4=1, b_L5=1/1.5

        b = 1.0  # susceptance for L1-L4
        b5 = 1.0 / 1.5  # susceptance for L5

        # Y matrix (2x2 for buses C, S with N as reference)
        # Y_CC = b_L1 + b_L2 + b_L3 + b_L4 = 4b
        # Y_CS = Y_SC = -(b_L3 + b_L4) = -2b
        # Y_SS = b_L3 + b_L4 + b_L5 = 2b + b5

        y11 = 4.0 * b  # Y_CC
        y12 = -2.0 * b  # Y_CS
        y21 = -2.0 * b  # Y_SC
        y22 = 2.0 * b + b5  # Y_SS

        det = y11 * y22 - y12 * y21
        if abs(det) < 1e-10:
            return

        # Power injections at C and S (p_c and p_s)
        # p_c = y11 * θ_c + y12 * θ_s
        # p_s = y21 * θ_c + y22 * θ_s
        theta_c = (p_c * y22 - p_s * y12) / det
        theta_s = (p_s * y11 - p_c * y21) / det
        theta_n = 0.0

        # Flow on each line: P_ij = b_ij * (θ_i - θ_j)
        # L1: N-C
        # L2: N-C
        # L3: C-S
        # L4: C-S
        # L5: N-S
        for line in self.config.lines.values():
            if line.status != "operational":
                continue
            if line.line_id in ("L1", "L2"):
                flow = b * (theta_n - theta_c)
            elif line.line_id in ("L3", "L4"):
                flow = b * (theta_c - theta_s)
            elif line.line_id == "L5":
                flow = b5 * (theta_n - theta_s)
            else:
                flow = 0.0
            line.current_flow = round(flow, 1)

    @tool
    def request_demand_forecast(self) -> dict:
        """Return demand forecast for all zones.

        Returns:
            Dict mapping zone_id to list of 5 forecast values (H0..H+4).
        """
        result = {}
        for zid, zone in self.config.zones.items():
            result[zid] = zone.forecast_demand
        return result

    @tool
    def get_weather_report(self) -> dict:
        """Return qualitative weather information.

        Returns:
            Dict with condition_label, temperature_band, wind_band.
        """
        w_idx = min(self.config.grid.hour - 1, len(self.config.grid.hourly_weather) - 1)
        w_idx = max(0, w_idx)
        w = self.config.grid.hourly_weather[w_idx]
        return {
            "condition_label": w.condition_label,
            "temperature_band": w.temperature_band,
            "wind_band": w.wind_band,
        }

    @tool
    def advance_hour(self) -> str:
        """Advance time by one hour, computing all system dynamics.

        Returns:
            Narrative summary of events during the hour.
        """
        grid = self.config.grid
        if grid.simulation_complete or grid.hour > 24:
            return "Simulation complete."

        if grid.status == "blackout":
            grid.simulation_complete = True
            return "System is in blackout. Simulation cannot continue."

        events = []
        grid.ufls_triggered = False
        grid.ufls_mw = 0.0
        grid.cascade_happened = False
        grid.blackout_happened = False

        h = grid.hour  # The hour we are about to process

        # ---- Step 1: Increment hours_in_current_state and consume fuel ----
        for g in self.config.generators.values():
            if g.status == "online":
                g.hours_in_current_state += 1
                # Consume fuel for gas generator (1 hour per hour of operation)
                if g.fuel_type == "gas" and g.fuel_remaining > 0:
                    g.fuel_remaining = max(0.0, g.fuel_remaining - 1.0)
                    # Trip generator if fuel exhausted
                    if g.fuel_remaining <= 0:
                        g.status = "tripped"
                        g.current_output = 0.0
                        self._log_event("generator_trip",
                                        f"{g.generator_id} tripped: fuel exhausted.")
            elif g.status == "offline":
                g.hours_in_current_state += 1
            # starting/stopping/tripped: do not increment hours (they are in transition)

        # ---- Step 2: Demand for hour h (already set by init or previous advance_hour) ----
        total_demand = grid.total_demand

        # ---- Step 3: Supply-demand balance ----
        total_gen = self._total_output()
        delta_p = total_gen - total_demand

        # Update frequency
        new_freq = 60.0 + delta_p / 1000.0
        new_freq = max(59.0, min(61.0, new_freq))
        grid.frequency = round(new_freq, 3)

        # ---- Step 4: UFLS check ----
        if grid.frequency < 59.5:
            grid.ufls_triggered = True
            shed_amount = min(total_demand * 0.1, (60.0 - grid.frequency) * total_demand / 10.0)
            shed_amount = round(max(0, shed_amount), 1)
            grid.ufls_mw = shed_amount

            # Find zone with highest demand to shed
            max_zone = max(self.config.zones.values(), key=lambda z: z.actual_demand)
            max_zone.shed_load += shed_amount

            # Adjust frequency post-shed (simplified)
            grid.frequency = round(min(60.0, grid.frequency + shed_amount / 1000.0), 3)
            self._log_event("ufls",
                            f"UFLS: frequency {grid.frequency:.3f} Hz, demand {total_demand:.1f} MW. "
                            f"Shed {shed_amount:.1f} MW in {max_zone.zone_id} zone.")

        # Check spinning reserve
        reserve = self._spinning_reserve()
        required_reserve = total_demand * 0.15
        if reserve < required_reserve:
            self._log_event("reserve_warning",
                            f"Insufficient spinning reserve: required {required_reserve:.1f} MW, "
                            f"available {reserve:.1f} MW.")
            grid.score -= 5

        # ---- Step 5: Line flow calculation ----
        self._compute_line_flows()

        # ---- Step 6: Line thermal check (using weather for hour h) ----
        w_idx = min(h - 1, len(grid.hourly_weather) - 1)
        w_idx = max(0, w_idx)
        weather = grid.hourly_weather[w_idx]

        for line in self.config.lines.values():
            if line.status != "operational":
                continue

            ambient = weather.temperature
            wind = max(0.5, weather.wind_speed)
            # Quadratic loading model: temp rise ∝ (flow/rating)², cooled by wind
            # At 100% loading with 1 m/s wind, base_rise ≈ 50°C
            loading_ratio = line.current_flow / line.static_rating
            base_rise = 50.0
            wind_cooling = max(0.5, wind ** 0.5)
            temp_rise = (loading_ratio ** 2) * base_rise / wind_cooling
            line.conductor_temp = round(ambient + temp_rise, 1)

            tripped = False
            trip_reason = ""

            if line.conductor_temp > 100.0:
                tripped = True
                trip_reason = f"conductor temperature {line.conductor_temp:.1f}°C exceeds 100°C"
            elif line.current_flow > line.emergency_rating:
                tripped = True
                trip_reason = (f"flow {line.current_flow:.1f} MW exceeds emergency rating "
                               f"{line.emergency_rating:.1f} MW")

            if tripped:
                original_flow = line.current_flow
                line.status = "tripped"
                line.current_flow = 0.0
                self._log_event("line_trip",
                                f"Line {line.line_id} tripped: {trip_reason} "
                                f"(flow {original_flow:.1f} MW, dynamic_rating {line.dynamic_rating:.1f} MW).")

                # ---- Step 7: Cascading check ----
                cascaded = self._redistribute_flow(line, original_flow)
                if cascaded:
                    grid.cascade_happened = True

        # ---- Step 8: Hidden failure check ----
        disturbance_occurred = False
        for entry in grid.event_log:
            if entry.hour == h and entry.event_type in ("line_trip", "generator_trip", "cascade"):
                disturbance_occurred = True
                break

        if abs(grid.frequency - 60.0) > 0.3:
            disturbance_occurred = True

        for relay in self.config.relays.values():
            if relay.has_hidden_failure and disturbance_occurred and not relay.is_activated:
                relay.is_activated = True

            if relay.is_activated and relay.misoperation_chance > 0:
                rng_seed = grid.seed + h * 100 + int(relay.relay_id[1]) * 10
                rand_val = ((rng_seed * 7 + 3) % 1000) / 1000.0
                if rand_val < relay.misoperation_chance:
                    for line in self.config.lines.values():
                        if line.protection_relay_id == relay.relay_id and line.status == "operational":
                            original_flow = line.current_flow
                            line.status = "tripped"
                            line.current_flow = 0.0
                            self._log_event("relay_misoperation",
                                            f"Protection relay {relay.relay_id} activated: "
                                            f"spurious trip on line {line.line_id}.")
                            cascaded = self._redistribute_flow(line, original_flow)
                            if cascaded:
                                grid.cascade_happened = True
                            break

        # ---- Step 9: Score update ----
        if grid.status == "blackout":
            grid.score -= 100
            grid.blackout_happened = True
        elif grid.cascade_happened:
            grid.score -= 50
        elif grid.ufls_triggered:
            grid.score += 5
        else:
            grid.score += 10

        # Penalty for line trips logged this hour
        for entry in grid.event_log:
            if entry.hour == h and entry.event_type == "line_trip":
                grid.score -= 10

        # ---- Check for blackout condition ----
        if grid.frequency < 47.0 and grid.status != "blackout":
            grid.status = "blackout"
            grid.score -= 100
            grid.blackout_happened = True

        # Update status
        self._check_and_update_status()

        # ---- Generator state transitions (after hour h processing) ----
        for g in self.config.generators.values():
            if g.status == "starting":
                g.status = "online"
                planned = g.planned_output
                g.current_output = planned if planned is not None and planned >= g.min_output else g.min_output
                g.current_output = max(g.min_output, min(g.max_output, g.current_output))
                g.hours_in_current_state = 0  # Reset; will be incremented next hour
                g.planned_output = None
                events.append(f"{g.generator_id} is now online at {g.current_output:.1f} MW.")
            elif g.status == "stopping":
                g.status = "offline"
                g.current_output = 0.0
                g.hours_in_current_state = 0
                g.planned_output = None
                events.append(f"{g.generator_id} is now offline.")

        # ---- Step 10: Advance hour and set up next hour ----
        grid.hour += 1
        new_hour = grid.hour

        # Set up demand and forecasts for the new hour
        _apply_current_hour(grid, self.config.zones, self.config.generators,
                            self.config.lines, self.config.relays)

        # Check simulation end
        if grid.hour > 24:
            grid.simulation_complete = True

        # Build narrative
        lines_tripped = [e for e in grid.event_log if e.hour == h and e.event_type == "line_trip"]
        cascades = [e for e in grid.event_log if e.hour == h and e.event_type == "cascade"]
        ufls_events = [e for e in grid.event_log if e.hour == h and e.event_type == "ufls"]
        relay_events = [e for e in grid.event_log if e.hour == h and e.event_type == "relay_misoperation"]

        narrative = f"Hour {h}: Demand {total_demand:.1f} MW. "
        narrative += f"Generation {total_gen:.1f} MW. "
        narrative += f"Frequency {grid.frequency:.3f} Hz. "

        if ufls_events:
            narrative += f"UFLS activated: {grid.ufls_mw:.1f} MW shed. "
        if lines_tripped:
            narrative += f"{len(lines_tripped)} line(s) tripped. "
        if cascades:
            narrative += f"Cascade occurred. "
        if relay_events:
            narrative += f"Relay misoperation detected. "

        if grid.status == "stable":
            narrative += "System stable."
        elif grid.status == "alert":
            narrative += "System in alert state."
        elif grid.status == "emergency":
            narrative += "System in emergency state."
        elif grid.status == "blackout":
            narrative += "BLACKOUT! System has collapsed."

        if grid.hour > 24:
            narrative += " Simulation complete."

        return narrative

    @tool
    def get_event_log(self) -> list:
        """Return the last 20 events from the event log.

        Returns:
            List of event dicts with hour, type, description.
        """
        return [
            {"hour": e.hour, "type": e.event_type, "description": e.description}
            for e in self.config.grid.event_log
        ]

    @tool
    def run_contingency_analysis(self) -> list:
        """Run N-1 contingency analysis using static_rating (not dynamic_rating).

        Returns:
            List of (element, result, details) tuples.
        """
        results = []
        # Deep-copy current line states (save everything)
        saved = {}
        for lid, line in self.config.lines.items():
            saved[lid] = {
                "status": line.status,
                "current_flow": line.current_flow,
            }

        # Test each operational line
        for lid, line in self.config.lines.items():
            if line.status != "operational":
                continue

            # Simulate loss of this line
            original_flow = line.current_flow
            line.status = "tripped"
            line.current_flow = 0.0

            # Redistribute to parallel lines
            group = line.parallel_group
            remaining = [l for l in self.config.lines.values()
                         if l.parallel_group == group and l.line_id != lid
                         and l.status == "operational"]

            max_loading = 0.0
            max_line = ""
            if remaining:
                # Split flow proportionally among remaining lines
                share = original_flow / len(remaining)
                for other in remaining:
                    other.current_flow += share
                    loading = other.current_flow / other.static_rating
                    if loading > max_loading:
                        max_loading = loading
                        max_line = other.line_id

            if max_loading > 1.15:
                result = "insecure"
                details = f"{max_line} would exceed emergency rating ({max_loading*100:.0f}% of static)"
            elif max_loading > 1.0:
                result = "at_risk"
                details = f"{max_line} would be at {max_loading*100:.0f}% of static rating"
            else:
                result = "secure"
                details = "All elements within limits"

            results.append((lid, result, details))

            # Restore ALL lines to saved state before next contingency
            for llid, state in saved.items():
                saved_line = self.config.lines[llid]
                saved_line.status = state["status"]
                saved_line.current_flow = state["current_flow"]

        return results

    @tool
    def record_note(self, note_text: str) -> str:
        """Record a free-text note.

        Args:
            note_text: Text to record.

        Returns:
            Confirmation string.
        """
        self.config.grid.notes.append(note_text)
        return "Note recorded."


TOOL_CLASS = TheLoadDispatcher
