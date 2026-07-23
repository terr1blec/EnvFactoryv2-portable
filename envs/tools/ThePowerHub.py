"""
ThePowerHub — A Smart Building Energy Management Environment.

The agent manages a residential smart building's energy systems over a 7-day
simulation (168 hourly timesteps) to minimize total cost while discovering
hidden utility rate structures, battery degradation, thermal dynamics, and
EV owner satisfaction mechanics.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Pre-computed reference data
# ---------------------------------------------------------------------------

# Cloud cover % per (day-1, hour) — shape (7, 24)
_CLOUD_COVER: List[List[int]] = [
    # Day 1 (Mon)
    [10]*5 + [10,15,20,30,40,50,60,70,80,85,80,70,60,50,40,30,20] + [20,20],
    # Day 2 (Tue)
    [15]*5 + [15,10,10,10,15,20,25,30,35,30,25,20,20,15,10,10,10] + [10]*2,
    # Day 3 (Wed)
    [5]*5  + [5,5,5,10,10,10,10,10,10,10,10,5,5,5,5,5,5] + [5]*2,
    # Day 4 (Thu)
    [60]*5 + [60,65,70,75,80,85,90,95,95,90,85,80,75,70,65,60,60] + [60]*2,
    # Day 5 (Fri)
    [70]*5 + [65,60,55,50,45,40,35,30,25,30,40,50,60,70,75,70,60] + [60]*2,
    # Day 6 (Sat)
    [20]*5 + [15,10,5,5,5,5,5,5,5,5,10,10,10,10,10,10,15,20] + [20]*2,
    # Day 7 (Sun)
    [10]*5 + [10,10,15,20,25,30,30,25,20,15,10,10,10,10,10,10,10] + [10]*2,
]

def _cloud_condition(cover: int) -> str:
    if cover <= 20:
        return "clear"
    if cover <= 60:
        return "partly_cloudy"
    return "overcast"

# Temperature min/max per day (index 0 = Day 1)
_TEMP_MIN_MAX: List[tuple] = [
    (20, 34),   # Day 1 Mon
    (22, 37),   # Day 2 Tue
    (21, 36),   # Day 3 Wed
    (22, 33),   # Day 4 Thu
    (19, 32),   # Day 5 Fri
    (18, 34),   # Day 6 Sat
    (17, 33),   # Day 7 Sun
]

def _outdoor_temp(day_idx: int, hour: int) -> float:
    """Compute outdoor temperature following the sine-curve pattern."""
    tmin, tmax = _TEMP_MIN_MAX[day_idx]
    if 6 <= hour <= 20:
        val = (tmax + tmin) / 2.0 + (tmax - tmin) / 2.0 * math.sin(math.pi * (hour - 8) / 10.0)
        return round(val, 1)
    if hour < 6:
        prev_tmin = _TEMP_MIN_MAX[day_idx - 1][0] if day_idx > 0 else 20.0
        frac = hour / 6.0
        val = prev_tmin + (tmin - prev_tmin) * frac
        return round(val, 1)
    # hour > 20
    next_tmin = _TEMP_MIN_MAX[day_idx + 1][0] if day_idx < 6 else 17.0
    hour_20_val = (tmax + tmin) / 2.0 + (tmax - tmin) / 2.0 * math.sin(math.pi * (20 - 8) / 10.0)
    frac = (hour - 20) / 4.0
    val = hour_20_val + (next_tmin - hour_20_val) * min(frac, 1.0)
    return round(val, 1)

# EV daily schedule: (departure_hour, arrival_hour, consumption_kwh, arrival_soc_pct)
_EV_SCHEDULE: List[tuple] = [
    ( 8, 18, 25, 58),   # Day 1 Mon
    ( 8, 18, 30, 50),   # Day 2 Tue
    ( 8, 18, 15, 75),   # Day 3 Wed
    ( 8, 18, 35, 42),   # Day 4 Thu
    ( 8, 18, 20, 67),   # Day 5 Fri
    (10, 15, 10, 83),   # Day 6 Sat
    (10, 14,  5, 92),   # Day 7 Sun
]

def _is_weekend(day: int) -> bool:
    return day in (6, 7)

def _baseload_kw(hour: int, day: int) -> float:
    """Baseload following occupancy pattern."""
    if _is_weekend(day):
        if 8 <= hour <= 23:
            return 0.4 + (hour % 3) * 0.1   # 0.4–0.6 deterministic
        return 0.15 + (hour % 2) * 0.05      # 0.15–0.2
    # Weekday
    if (7 <= hour <= 9) or (18 <= hour <= 23):
        return 0.5 + (hour % 3) * 0.1        # 0.5–0.7
    return 0.15 + (hour % 2) * 0.05          # 0.15–0.2

# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 Models
# ---------------------------------------------------------------------------

class BuildingState(BaseModel):
    """Physical building with thermal properties."""
    indoor_temperature: float = Field(default=20.0, ge=10.0, le=35.0,
                                      description="Indoor air temperature °C")
    outdoor_temperature: float = Field(default=25.0, ge=-10.0, le=40.0,
                                       description="Outdoor air temperature °C")
    hvac_mode: str = Field(default="off",
                           description="HVAC mode: off/heat/cool")
    hvac_setpoint: float = Field(default=21.0, ge=16.0, le=28.0,
                                 description="Target temperature °C")
    hvac_running: bool = Field(default=False,
                               description="Whether HVAC compressor is active")
    hvac_power_kw: float = Field(default=0.0, ge=0.0, le=4.5,
                                 description="HVAC power draw this hour kW")
    thermal_resistance: float = Field(default=0.15, ge=0.0,
                                      description="Building envelope thermal resistance °C/kW")
    thermal_capacitance: float = Field(default=2.5, ge=0.0,
                                       description="Building thermal mass kWh/°C")
    baseload_kw: float = Field(default=0.3, ge=0.0, le=2.0,
                               description="Hourly baseload from lights and electronics")

    @field_validator("hvac_mode")
    @classmethod
    def _validate_hvac_mode(cls, v: str) -> str:
        allowed = {"off", "heat", "cool"}
        if v not in allowed:
            raise ValueError(f"hvac_mode must be one of {allowed}")
        return v


class SolarState(BaseModel):
    """Rooftop photovoltaic system."""
    capacity_kw: float = Field(default=6.0, ge=0.0, description="Peak rated capacity kW")
    generation_kw: float = Field(default=0.0, ge=0.0, le=6.0,
                                 description="Actual power output this hour kW")
    total_kwh_generated: float = Field(default=0.0, ge=0.0,
                                       description="Cumulative energy produced kWh")
    panel_tilt: int = Field(default=30, description="Panel tilt angle degrees")
    panel_azimuth: int = Field(default=180, description="Panel azimuth (180=south)")


class BatteryState(BaseModel):
    """Lithium-ion energy storage system."""
    nominal_capacity_kwh: float = Field(default=13.5, ge=0.0,
                                        description="Original capacity when new kWh")
    current_capacity_kwh: float = Field(default=13.5, ge=8.0, le=13.5,
                                        description="Current usable capacity after degradation kWh")
    state_of_charge: float = Field(default=0.5, ge=0.0, le=1.0,
                                   description="Fraction of current capacity")
    charge_power_kw: float = Field(default=0.0, ge=-5.0, le=5.0,
                                   description="Charge (positive) or discharge (negative) power kW")
    total_cycles: float = Field(default=0.0, ge=0.0,
                                description="Cumulative equivalent full cycles")
    degradation_factor: float = Field(default=1.0, ge=0.6, le=1.0,
                                      description="Capacity multiplier")
    round_trip_efficiency: float = Field(default=0.90, ge=0.0, le=1.0,
                                         description="Round-trip efficiency")
    max_charge_rate: float = Field(default=5.0, ge=0.0,
                                   description="Max charge power kW")
    max_discharge_rate: float = Field(default=5.0, ge=0.0,
                                      description="Max discharge power kW")



class HVACState(BaseModel):
    """Air-source heat pump."""
    type: str = Field(default="heat_pump", description="HVAC type")
    rated_power_kw: float = Field(default=4.5, ge=0.0,
                                  description="Compressor rated electrical input kW")
    runtime_hours: int = Field(default=0, ge=0,
                               description="Continuous runtime hours (hidden)")
    min_off_timer: int = Field(default=0, ge=0,
                               description="Hours remaining in compressor protection")
    cop_heating: float = Field(default=3.5, ge=1.5, le=5.0,
                               description="Coefficient of Performance heating mode")
    cop_cooling: float = Field(default=3.5, ge=1.5, le=4.5,
                               description="Coefficient of Performance cooling mode")

    def _compute_cop_heating(self, outdoor_temp: float, base_cop: float) -> float:
        """COP = 0.094*T_out + 4.34, clipped [1.5, 5.0], degraded by runtime."""
        raw = 0.094 * outdoor_temp + 4.34
        raw = max(1.5, min(5.0, raw))
        degradation = (self.runtime_hours // 100) * 0.1
        degradation = min(degradation, 1.0)
        return round(raw - degradation, 2)

    def _compute_cop_cooling(self, outdoor_temp: float) -> float:
        """Cooling COP, temperature-dependent, clipped [1.5, 4.5]."""
        raw = 5.0 - 0.05 * outdoor_temp  # lower COP when hotter outside
        raw = max(1.5, min(4.5, raw))
        degradation = (self.runtime_hours // 100) * 0.1
        degradation = min(degradation, 1.0)
        return round(raw - degradation, 2)


class EVState(BaseModel):
    """Electric vehicle charger."""
    connected: bool = Field(default=True, description="Whether EV is plugged in")
    charge_power_kw: float = Field(default=0.0, ge=0.0, le=7.2,
                                   description="Charge power kW")
    battery_size_kwh: float = Field(default=60.0, ge=0.0,
                                    description="EV battery capacity kWh")
    ev_soc: float = Field(default=1.0, ge=0.0, le=1.0,
                          description="EV state of charge (fraction)")
    target_soc: float = Field(default=1.0, ge=0.0, le=1.0,
                              description="Target SOC")
    # Hidden
    charging_efficiency_high: float = Field(default=0.85, ge=0.0, le=1.0,
                                            description="Efficiency at 7.2 kW")
    charging_efficiency_low: float = Field(default=0.92, ge=0.0, le=1.0,
                                           description="Efficiency at 3.6 kW")


class GridState(BaseModel):
    """Grid connection."""
    import_kwh: float = Field(default=0.0, ge=0.0, description="Cumulative energy imported kWh")
    export_kwh: float = Field(default=0.0, ge=0.0, description="Cumulative energy exported kWh")
    net_cost: float = Field(default=0.0, description="Cumulative net cost $")
    current_hour: int = Field(default=0, ge=0, le=23, description="Current hour of day")
    current_day: int = Field(default=1, ge=1, le=7, description="Current simulation day")
    season: str = Field(default="summer", description="Season: summer or winter")

    @field_validator("season")
    @classmethod
    def _validate_season(cls, v: str) -> str:
        if v not in ("summer", "winter"):
            raise ValueError("season must be 'summer' or 'winter'")
        return v


class UtilityRates(BaseModel):
    """Time-of-use tariff structure (hidden from agent)."""
    peak_hours_start: int = Field(default=16, ge=0, le=23)
    peak_hours_end: int = Field(default=21, ge=0, le=23)
    peak_rate_per_kwh: float = Field(default=0.52, ge=0.0)
    offpeak_rate_per_kwh: float = Field(default=0.40, ge=0.0)
    export_credit_rate: float = Field(default=0.35, ge=0.0)
    demand_charge_per_kw: float = Field(default=15.00, ge=0.0)


class WeatherState(BaseModel):
    """Current weather."""
    condition: str = Field(default="clear", description="Sky condition")
    temperature: float = Field(default=25.0, ge=-10.0, le=40.0,
                               description="Outdoor temperature °C")
    cloud_cover_pct: int = Field(default=10, ge=0, le=100,
                                 description="Cloud cover percentage")


class MeterRecord(BaseModel):
    """Single hourly meter record."""
    day: int = Field(..., ge=1, le=7)
    hour: int = Field(..., ge=0, le=23)
    import_kwh: float = Field(default=0.0, ge=0.0)
    export_kwh: float = Field(default=0.0, ge=0.0)
    net_import_kwh: float = Field(default=0.0)
    cost: float = Field(default=0.0)
    solar_gen: float = Field(default=0.0, ge=0.0)
    hvac_kwh: float = Field(default=0.0, ge=0.0)
    battery_kwh: float = Field(default=0.0)
    ev_kwh: float = Field(default=0.0, ge=0.0)
    baseload_kwh: float = Field(default=0.0, ge=0.0)
    indoor_temp: float = Field(default=20.0)
    outdoor_temp: float = Field(default=25.0)
    rate_per_kwh: float = Field(default=0.0)
    period_label: str = Field(default="off-peak")


class NotesLog(BaseModel):
    """Free-text note."""
    day: int = Field(..., ge=1, le=7)
    hour: int = Field(..., ge=0, le=23)
    text: str = Field(default="")


# =========================================================================
# Main Model (complete state)
# =========================================================================

class PowerHub(BaseModel):
    """Top-level model holding the complete environment state."""
    building: BuildingState = Field(default=BuildingState())
    solar: SolarState = Field(default=SolarState())
    battery: BatteryState = Field(default=BatteryState())
    hvac: HVACState = Field(default=HVACState())
    ev: EVState = Field(default=EVState())
    grid: GridState = Field(default=GridState())
    rates: UtilityRates = Field(default=UtilityRates())
    weather: WeatherState = Field(default=WeatherState())
    meter_log: List[MeterRecord] = Field(default=[], description="Hourly meter records")
    notes: List[NotesLog] = Field(default=[], description="Free-text notes")

    # PowerHub (root) fields
    total_cost: float = Field(default=0.0, description="Cumulative net cost $")
    demand_peak_kw: float = Field(default=0.0, ge=0.0,
                                  description="Highest hourly net import kW")
    ev_owner_satisfaction: float = Field(default=1.0, ge=0.0, le=1.0,
                                         description="EV owner satisfaction 0-1")
    operations_count: int = Field(default=0, ge=0,
                                  description="State-changing operations performed")
    simulation_ended: bool = Field(default=False,
                                   description="Whether the simulation has completed")

    # Appliance daily usage tracker
    appliances_used_today: Dict[str, bool] = Field(
        default={"dishwasher": False, "washing_machine": False,
                 "dryer": False, "water_heater": False},
        description="Which appliances have been run today"
    )

    # Appliance fixed energy consumptions
    appliance_energy: Dict[str, float] = Field(
        default={"dishwasher": 1.5, "washing_machine": 0.8,
                 "dryer": 2.5, "water_heater": 3.0}
    )
    # Transient scheduling (consumed each step)
    scheduled_appliance_kwh: float = Field(default=0.0, ge=0.0)
    # Battery degradation tracking
    battery_dod_accum: float = Field(default=0.0, ge=0.0)
    # HVAC compressor protection tracking
    hvac_was_running: bool = Field(default=False)
    # Critical peak tracking
    critical_peak_active: bool = Field(default=False)

    @model_validator(mode="after")
    def _sync_initial_state(self) -> "PowerHub":
        """Synchronize derived fields after construction."""
        # Pre-compute weather for hour 0
        self._update_weather_for_hour()
        # Sync outdoor temp to building
        self.building.outdoor_temperature = self.weather.temperature
        return self

    def _update_weather_for_hour(self) -> None:
        """Set weather state for the current hour from pre-computed data."""
        day_idx = self.grid.current_day - 1
        hour = self.grid.current_hour
        cover = _CLOUD_COVER[day_idx][hour]
        self.weather.cloud_cover_pct = cover
        self.weather.condition = _cloud_condition(cover)
        self.weather.temperature = _outdoor_temp(day_idx, hour)
        self.building.outdoor_temperature = self.weather.temperature

    def _get_rate_info(self) -> tuple:
        """Return (period_label, rate_per_kwh, is_peak) for the current hour."""
        hour = self.grid.current_hour
        day = self.grid.current_day
        rates = self.rates

        # Check critical peak
        is_critical = self.critical_peak_active

        is_peak = rates.peak_hours_start <= hour < rates.peak_hours_end

        if is_critical and is_peak:
            rate = rates.peak_rate_per_kwh * 2.0
            label = "critical_peak"
        elif is_peak:
            rate = rates.peak_rate_per_kwh
            label = "peak"
        else:
            rate = rates.offpeak_rate_per_kwh
            label = "off-peak"
        return label, rate, is_peak

    def _compute_solar_generation(self) -> float:
        """Compute solar generation for current hour."""
        day_idx = self.grid.current_day - 1
        hour = self.grid.current_hour
        cover = _CLOUD_COVER[day_idx][hour]

        # Solar angle factor: sin(pi*(h-6)/14) for h in 6..20, 0 elsewhere
        if 6 <= hour <= 20:
            angle_factor = math.sin(math.pi * (hour - 6) / 14.0)
        else:
            angle_factor = 0.0

        # Cloud factor
        if cover <= 20:  # clear
            cloud_factor = 1.0
        elif cover <= 60:  # partly cloudy
            cloud_factor = 0.7 - 0.3 * (cover - 20) / 40.0
        else:  # overcast
            cloud_factor = 0.3 - 0.2 * (cover - 60) / 40.0

        generation = self.solar.capacity_kw * angle_factor * cloud_factor
        return round(max(0.0, generation), 3)

    def _effective_ev_charging_efficiency(self) -> float:
        """Return charging efficiency based on charge rate."""
        power = self.ev.charge_power_kw
        if power <= 0:
            return 1.0
        # Interpolate between low-rate (3.6kW, 92%) and high-rate (7.2kW, 85%)
        if power <= 3.6:
            return 0.92
        if power >= 7.2:
            return 0.85
        frac = (power - 3.6) / (7.2 - 3.6)
        return 0.92 - frac * (0.92 - 0.85)

    def _step_hour(self, verbose: bool = True) -> Dict[str, Any]:
        """Advance the simulation by exactly one hour.

        Returns a dict of summary values for this hour.
        """
        day = self.grid.current_day
        hour = self.grid.current_hour
        day_idx = day - 1

        # --- 1. Weather update ---
        self._update_weather_for_hour()
        outdoor = self.weather.temperature
        condition = self.weather.condition

        # --- 2. Critical peak check ---
        is_weekday = not _is_weekend(day)
        temp_threshold = 35.0
        # Check if critical peak should be active this hour
        peak_range = self.rates.peak_hours_start <= hour < self.rates.peak_hours_end
        self.critical_peak_active = (
            peak_range and
            is_weekday and
            outdoor > temp_threshold
        )

        # --- 3. Solar generation ---
        gen = self._compute_solar_generation()
        self.solar.generation_kw = gen
        self.solar.total_kwh_generated += gen

        # --- 4. Baseload ---
        base = _baseload_kw(hour, day)
        self.building.baseload_kw = base

        # --- 5. EV connection/disconnection ---
        ev_sched = _EV_SCHEDULE[day_idx]
        dep_hour, arr_hour, consumption_kwh, arr_soc_pct = ev_sched

        # At departure hour: EV disconnects, check satisfaction
        if hour == dep_hour and self.ev.connected:
            self.ev.connected = False
            self._ev_last_departure_soc = self.ev.ev_soc
            if self.ev.ev_soc < 0.80:
                self.ev_owner_satisfaction = round(
                    max(0.0, self.ev_owner_satisfaction - 0.2), 2
                )

        # At arrival hour: EV connects with arrival SOC
        if hour == arr_hour and not self.ev.connected:
            self.ev.connected = True
            self.ev.ev_soc = arr_soc_pct / 100.0
            self.ev.charge_power_kw = 0.0  # Reset charge power on arrival

        # --- 6. HVAC computation ---
        hvac = self.hvac
        building = self.building
        hvac_on = False
        hvac_power_val = 0.0

        # Compressor protection countdown
        if hvac.min_off_timer > 0:
            hvac.min_off_timer -= 1

        if building.hvac_mode == "off":
            hvac.runtime_hours = 0  # Reset continuous runtime
            hvac_on = False
        else:
            # Check if setpoint differs from indoor by >1°C
            diff = building.hvac_setpoint - building.indoor_temperature
            if building.hvac_mode == "heat" and diff > 1.0:
                hvac_on = True
            elif building.hvac_mode == "cool" and diff < -1.0:
                hvac_on = True
            else:
                hvac_on = False

        building.hvac_running = hvac_on

        if hvac_on:
            # Compute COP
            if building.hvac_mode == "heat":
                cop = hvac._compute_cop_heating(outdoor, hvac.cop_heating)
            else:
                cop = hvac._compute_cop_cooling(outdoor)

            # Power drawn = rated / COP
            hvac_power_val = hvac.rated_power_kw / cop if cop > 0 else hvac.rated_power_kw
            # Thermal power added/removed = rated_power * COP
            thermal_power = hvac.rated_power_kw * cop

            # Update temperature
            r = building.thermal_resistance
            c = building.thermal_capacitance
            dt = 1.0  # 1 hour

            # Heat flow = thermal_power for heating, -thermal_power for cooling
            if building.hvac_mode == "heat":
                t_settle = outdoor + thermal_power * r
            else:  # cool
                t_settle = outdoor - thermal_power * r

            # RC time constant
            tau = r * c if r * c > 0.01 else 0.01
            new_temp = t_settle + (building.indoor_temperature - t_settle) * math.exp(-dt / tau)
            building.indoor_temperature = round(max(10.0, min(35.0, new_temp)), 2)
            building.hvac_power_kw = round(hvac_power_val, 3)

            # Increment runtime
            hvac.runtime_hours += 1
        else:
            # HVAC off — natural drift toward outdoor temperature
            r = building.thermal_resistance
            c = building.thermal_capacitance
            dt = 1.0
            tau = r * c if r * c > 0.01 else 0.01
            new_temp = outdoor + (building.indoor_temperature - outdoor) * math.exp(-dt / tau)
            building.indoor_temperature = round(max(10.0, min(35.0, new_temp)), 2)
            building.hvac_power_kw = 0.0

            # Reset runtime if HVAC was running and now off
            if self.hvac_was_running:
                hvac.runtime_hours = 0

        self.hvac_was_running = hvac_on

        # --- 7. Battery update ---
        batt = self.battery
        charge_power = batt.charge_power_kw

        # Track depth of discharge for degradation
        if charge_power < 0:
            discharge_kwh = abs(charge_power)
            dod = discharge_kwh / batt.current_capacity_kwh
            self.battery_dod_accum += dod

        # Check for half-cycle completion (switching from discharge to charge or idle)
        if charge_power >= 0 and self.battery_dod_accum > 0:
            dod_pct = self.battery_dod_accum * 100.0
            degradation = 0.00005 * (dod_pct ** 1.5)
            batt.total_cycles += self.battery_dod_accum * 0.5
            batt.degradation_factor = round(max(0.6, batt.degradation_factor - degradation), 6)
            batt.current_capacity_kwh = round(
                max(8.0, batt.nominal_capacity_kwh * batt.degradation_factor), 2
            )
            self.battery_dod_accum = 0.0

        # Battery SOC update
        if charge_power > 0:
            energy_stored = charge_power * math.sqrt(batt.round_trip_efficiency)
            batt_soc_kwh = batt.state_of_charge * batt.current_capacity_kwh
            new_soc_kwh = min(batt.current_capacity_kwh, batt_soc_kwh + energy_stored)
            new_soc = min(new_soc_kwh / batt.current_capacity_kwh, 0.95)
            batt.state_of_charge = round(new_soc, 4)
        elif charge_power < 0:
            energy_out = abs(charge_power)
            batt_soc_kwh = batt.state_of_charge * batt.current_capacity_kwh
            energy_from_batt = energy_out / math.sqrt(batt.round_trip_efficiency)
            new_soc_kwh = max(0.0, batt_soc_kwh - energy_from_batt)
            new_soc = max(new_soc_kwh / batt.current_capacity_kwh, 0.05)
            batt.state_of_charge = round(new_soc, 4)

        net_battery_kwh = charge_power

        # --- 8. EV charging ---
        ev_kwh = 0.0
        if self.ev.connected and self.ev.charge_power_kw > 0:
            ev_charge_rate = self.ev.charge_power_kw
            efficiency = self._effective_ev_charging_efficiency()
            # Energy drawn from grid/solar
            energy_drawn = ev_charge_rate
            # Energy actually stored in EV
            energy_stored_in_ev = energy_drawn * efficiency
            ev_soc_kwh = self.ev.ev_soc * self.ev.battery_size_kwh
            new_ev_soc_kwh = min(self.ev.battery_size_kwh, ev_soc_kwh + energy_stored_in_ev)
            new_ev_soc = new_ev_soc_kwh / self.ev.battery_size_kwh
            self.ev.ev_soc = round(new_ev_soc, 4)
            ev_kwh = energy_drawn

        # --- 9. Appliances ---
        appliance_kwh = self.scheduled_appliance_kwh
        self.scheduled_appliance_kwh = 0.0  # Reset for next hour

        # --- 10. Net grid load ---
        # charge_power: positive=load (charging), negative=supply (discharging)
        net_load = base + hvac_power_val + charge_power + ev_kwh + appliance_kwh - gen

        net_load = round(net_load, 3)

        import_kwh = 0.0
        export_kwh = 0.0
        if net_load > 0:
            import_kwh = round(net_load, 3)
        else:
            export_kwh = round(-net_load, 3)

        # --- 11. Cost computation ---
        period_label, rate, _ = self._get_rate_info()
        period_label_display = period_label

        import_cost = import_kwh * rate
        export_credit = export_kwh * self.rates.export_credit_rate
        hour_cost = round(import_cost - export_credit, 4)

        # --- 12. Track peak demand ---
        net_import = import_kwh - export_kwh
        if net_import > self.demand_peak_kw:
            self.demand_peak_kw = round(net_import, 3)

        # --- 13. Cumulative totals ---
        self.grid.import_kwh += import_kwh
        self.grid.export_kwh += export_kwh
        self.grid.net_cost += hour_cost
        self.total_cost = round(self.grid.net_cost, 2)

        # --- 14. Record meter log ---
        record = MeterRecord(
            day=day,
            hour=hour,
            import_kwh=import_kwh,
            export_kwh=export_kwh,
            net_import_kwh=round(net_import, 3),
            cost=round(hour_cost, 4),
            solar_gen=gen,
            hvac_kwh=round(hvac_power_val, 3),
            battery_kwh=round(net_battery_kwh, 3) if abs(net_battery_kwh) > 0.001 else 0.0,
            ev_kwh=round(ev_kwh, 3),
            baseload_kwh=round(base, 3),
            indoor_temp=building.indoor_temperature,
            outdoor_temp=outdoor,
            rate_per_kwh=rate,
            period_label=period_label_display,
        )
        self.meter_log.append(record)

        # --- 15. Advance time ---
        old_hour = self.grid.current_hour
        self.grid.current_hour = (self.grid.current_hour + 1) % 24
        if self.grid.current_hour == 0:
            self.grid.current_day += 1
            # Reset appliance tracking for new day
            self.appliances_used_today = {
                "dishwasher": False, "washing_machine": False,
                "dryer": False, "water_heater": False
            }

        # Check if simulation ended
        if self.grid.current_day > 7:
            self.simulation_ended = True

        # --- 16. Build summary ---
        summary_parts = []
        summary_parts.append(
            f"Advanced to Day {day}, Hour {hour:02d}:00. "
            f"Outdoor: {outdoor}°C, {condition}. "
            f"Indoor: {building.indoor_temperature}°C (HVAC: {building.hvac_mode}/{building.hvac_running}). "
            f"Solar: {gen:.3f} kW. "
            f"Battery: {batt.state_of_charge*100:.0f}% {'charging' if charge_power > 0 else 'discharging' if charge_power < 0 else 'idle'}. "
            f"Net import: {import_kwh:.3f} kWh at ${rate:.2f}/kWh = ${hour_cost:.2f}. "
            f"EV connected: {'yes' if self.ev.connected else 'no'} at {self.ev.ev_soc*100:.0f}%. "
            f"Running cost: ${self.total_cost:.2f} cumulative."
        )

        if self.critical_peak_active and peak_range:
            alert = (
                f"⚠️ UTILITY ALERT: Critical peak pricing in effect from "
                f"{self.rates.peak_hours_start}:00-{self.rates.peak_hours_end}:00! "
                f"Rate: ${rate:.2f}/kWh."
            )
            summary_parts.append(alert)

        result = {
            "day": day,
            "hour": hour,
            "indoor_temp": building.indoor_temperature,
            "outdoor_temp": outdoor,
            "hvac_mode": building.hvac_mode,
            "hvac_running": building.hvac_running,
            "solar_gen": gen,
            "battery_soc": batt.state_of_charge,
            "import_kwh": import_kwh,
            "export_kwh": export_kwh,
            "cost": hour_cost,
            "period": period_label_display,
            "rate": rate,
            "ev_connected": self.ev.connected,
            "ev_soc": self.ev.ev_soc,
            "summary": " ".join(summary_parts),
            "critical_peak": self.critical_peak_active and peak_range,
        }
        return result

    def model_dump(self, **kwargs) -> Dict[str, Any]:
        """Override to ensure complete serialization."""
        return super().model_dump(**kwargs)


DATABASE_SCHEMA = [
    BuildingState, SolarState, BatteryState, HVACState, EVState,
    GridState, UtilityRates, WeatherState, MeterRecord, NotesLog,
    PowerHub,
]

# =========================================================================
# Environment Class
# =========================================================================

class ThePowerHub:
    """Smart building energy management environment.

    The agent manages solar, battery, HVAC, EV charging, and appliances
    over 7 days to minimize total cost while discovering hidden mechanics.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Ensure default fields are present for empty config
        merged = dict(config)
        self.config = PowerHub(**merged)
        # Sync initial weather
        self.config._update_weather_for_hour()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _increment_ops(self) -> None:
        self.config.operations_count += 1

    # ------------------------------------------------------------------
    # Read-only tools
    # ------------------------------------------------------------------

    @tool
    def get_building_status(self) -> dict:
        """Return current building status information.

        Returns:
            Dictionary with indoor_temperature, hvac_mode, hvac_setpoint,
            hvac_running, current_hour, current_day, and season.
        """
        c = self.config
        return {
            "indoor_temperature": c.building.indoor_temperature,
            "hvac_mode": c.building.hvac_mode,
            "hvac_setpoint": c.building.hvac_setpoint,
            "hvac_running": c.building.hvac_running,
            "current_hour": c.grid.current_hour,
            "current_day": c.grid.current_day,
            "season": c.grid.season,
        }

    @tool
    def get_meter_reading(self) -> dict:
        """Return current meter reading and cumulative data.

        Returns:
            Dictionary with hourly readings (last 24h), running_total_cost,
            and demand_peak_kw.
        """
        c = self.config
        recent = c.meter_log[-24:] if len(c.meter_log) > 0 else []
        readings = []
        for rec in recent:
            readings.append({
                "day": rec.day,
                "hour": rec.hour,
                "import_kwh": rec.import_kwh,
                "export_kwh": rec.export_kwh,
                "net_import_kwh": rec.net_import_kwh,
                "cost": rec.cost,
            })
        return {
            "hourly_readings": readings,
            "running_total_cost": round(c.total_cost, 2),
            "demand_peak_kw": c.demand_peak_kw,
        }

    @tool
    def get_solar_generation(self) -> dict:
        """Return current solar generation information.

        Returns:
            Dictionary with generation_kw, total_kwh_generated,
            and a qualitative sky condition assessment.
        """
        c = self.config
        cond = c.weather.condition
        if cond == "clear":
            assessment = "The sun is bright (clear)"
        elif cond == "partly_cloudy":
            assessment = "Clouds are passing (partly cloudy)"
        else:
            assessment = "The sky is grey (overcast)"
        return {
            "generation_kw": c.solar.generation_kw,
            "total_kwh_generated": round(c.solar.total_kwh_generated, 2),
            "sky_condition": assessment,
        }

    @tool
    def get_battery_status(self) -> dict:
        """Return current battery status.

        Returns:
            Dictionary with state_of_charge (%), charge_power_kw,
            capacity label, and cumulative cycles estimate.
        """
        c = self.config
        batt = c.battery
        soc_pct = round(batt.state_of_charge * 100.0, 1)
        capacity_label = f"{batt.current_capacity_kwh:.1f}/{batt.nominal_capacity_kwh:.1f} kWh"
        cycles = int(batt.total_cycles)
        return {
            "state_of_charge": soc_pct,
            "charge_power_kw": batt.charge_power_kw,
            "capacity": capacity_label,
            "cumulative_cycles": cycles,
        }

    @tool
    def get_weather(self) -> dict:
        """Return current weather and a 6-hour forecast.

        Returns:
            Dictionary with outdoor_temperature, condition, and forecast list.
        """
        c = self.config
        forecast = []
        day_idx = c.grid.current_day - 1
        hour = c.grid.current_hour
        for i in range(1, 7):
            f_day = day_idx
            f_hour = hour + i
            if f_hour >= 24:
                f_hour -= 24
                f_day += 1
            if f_day >= 7:
                break
            cover = _CLOUD_COVER[f_day][f_hour]
            temp = _outdoor_temp(f_day, f_hour)
            forecast.append({
                "hour": (hour + i) % 24,
                "temperature": temp,
                "condition": _cloud_condition(cover),
            })
        return {
            "outdoor_temperature": c.weather.temperature,
            "condition": c.weather.condition,
            "forecast": forecast,
        }

    @tool
    def get_ev_status(self) -> dict:
        """Return current EV status.

        Returns:
            Dictionary with connected, ev_soc (%), target departure hour,
            and charging power if set.
        """
        c = self.config
        day_idx = c.grid.current_day - 1
        if 0 <= day_idx < len(_EV_SCHEDULE):
            dep_hour = _EV_SCHEDULE[day_idx][0]
            target_departure = dep_hour
        else:
            target_departure = 8
        return {
            "connected": c.ev.connected,
            "ev_soc": round(c.ev.ev_soc * 100.0, 1),
            "target_departure_hour": target_departure,
            "charging_power_kw": c.ev.charge_power_kw,
        }

    @tool
    def inspect_component(self, component: str) -> dict:
        """Inspect a component's visible specification.

        Args:
            component: One of 'solar', 'battery', 'hvac', 'ev_charger',
                       'grid', 'building'.

        Returns:
            Dictionary with visible fields of the specified component.
        """
        c = self.config
        if component == "solar":
            return {
                "type": "photovoltaic",
                "capacity_kw": c.solar.capacity_kw,
                "panel_tilt": c.solar.panel_tilt,
                "panel_azimuth": c.solar.panel_azimuth,
            }
        elif component == "battery":
            return {
                "type": "lithium_ion",
                "nominal_capacity_kwh": c.battery.nominal_capacity_kwh,
                "max_charge_rate_kw": c.battery.max_charge_rate,
                "max_discharge_rate_kw": c.battery.max_discharge_rate,
                "round_trip_efficiency": c.battery.round_trip_efficiency,
            }
        elif component == "hvac":
            return {
                "type": c.hvac.type,
                "rated_power_kw": c.hvac.rated_power_kw,
                "note": "Heat pump COP varies with outdoor temperature — "
                        "expect best performance above 10°C.",
            }
        elif component == "ev_charger":
            return {
                "type": "level_2_charger",
                "max_power_kw": 7.2,
                "battery_size_kwh": c.ev.battery_size_kwh,
            }
        elif component == "grid":
            return {
                "type": "utility_connection",
                "import_kwh": round(c.grid.import_kwh, 2),
                "export_kwh": round(c.grid.export_kwh, 2),
            }
        elif component == "building":
            return {
                "type": "residential",
                "note": "The building has moderate insulation. "
                        "Thermal mass is typical for a modern home.",
            }
        else:
            return {"error": f"Unknown component: {component}"}

    @tool
    def get_rate_info(self) -> dict:
        """Return current rate period information.

        Returns:
            Dictionary with period label and current per-kWh rate.
        """
        c = self.config
        label, rate, _ = c._get_rate_info()
        return {
            "period": label,
            "rate_per_kwh": rate,
        }

    @tool
    def get_meter_history(self, hours: int = 24) -> list:
        """Return the last N hours of meter readings.

        Args:
            hours: Number of hours of history to retrieve (1-168). Default 24.

        Returns:
            List of hourly records with detailed data.
        """
        c = self.config
        n = max(1, min(168, hours))
        recent = c.meter_log[-n:] if len(c.meter_log) > 0 else []
        result = []
        for rec in recent:
            result.append({
                "day": rec.day,
                "hour": rec.hour,
                "import_kwh": rec.import_kwh,
                "export_kwh": rec.export_kwh,
                "net_import_kwh": rec.net_import_kwh,
                "cost": rec.cost,
                "solar_gen": rec.solar_gen,
                "hvac_kwh": rec.hvac_kwh,
                "battery_kwh": rec.battery_kwh,
                "ev_kwh": rec.ev_kwh,
                "baseload_kwh": rec.baseload_kwh,
                "indoor_temp": rec.indoor_temp,
                "outdoor_temp": rec.outdoor_temp,
                "rate_per_kwh": rec.rate_per_kwh,
                "period": rec.period_label,
            })
        return result

    @tool
    def get_final_score(self) -> dict:
        """Return final score and breakdown. Only available after simulation ends.

        Returns:
            Dictionary with energy_cost, demand_charge, ev_satisfaction_penalty,
            and final_score. Returns an error if simulation has not ended.
        """
        if not self.config.simulation_ended:
            return {"error": "Simulation has not ended yet. Continue advancing time to Day 7, Hour 23."}

        c = self.config
        energy_cost = c.total_cost
        demand_charge = c.demand_peak_kw * c.rates.demand_charge_per_kw
        sat_mult = max(0.5, c.ev_owner_satisfaction)
        ev_penalty_pct = round((1.0 - sat_mult) * 100.0, 1)
        final_score = -(energy_cost + demand_charge) * sat_mult

        return {
            "energy_cost": round(energy_cost, 2),
            "demand_charge": round(demand_charge, 2),
            "ev_satisfaction_penalty": f"{ev_penalty_pct}%",
            "final_score": round(final_score, 2),
        }

    # ------------------------------------------------------------------
    # State-changing tools
    # ------------------------------------------------------------------

    @tool
    def set_thermostat(self, mode: str, setpoint: float) -> dict:
        """Set the HVAC thermostat mode and target temperature.

        The effect applies during the next advance_time step. If the HVAC was
        running and is turned off, a compressor protection timer starts: if
        the agent attempts to turn the HVAC back on within 1 hour, the command
        is refused.

        Args:
            mode: HVAC mode — 'off', 'heat', or 'cool'.
            setpoint: Target temperature in °C (16.0–28.0).

        Returns:
            Dictionary confirming the new settings or a refusal message.
        """
        c = self.config
        allowed_modes = {"off", "heat", "cool"}
        if mode not in allowed_modes:
            return {"error": f"Invalid mode '{mode}'. Must be one of {allowed_modes}."}
        if setpoint < 16.0 or setpoint > 28.0:
            return {"error": f"Setpoint {setpoint}°C out of range. Must be 16.0–28.0."}

        # Compressor protection: if HVAC was running and we're trying to turn
        # it back on within the protection window
        if mode != "off" and c.hvac.min_off_timer > 0:
            return {
                "error": "Compressor protection: heat pump cannot restart so soon. "
                         "Please wait until next hour."
            }

        old_mode = c.building.hvac_mode
        was_running = c.building.hvac_running

        # If turning off, set protection timer
        if mode == "off" and old_mode != "off" and was_running:
            c.hvac.min_off_timer = 1  # Must wait 1 hour

        c.building.hvac_mode = mode
        c.building.hvac_setpoint = setpoint
        self._increment_ops()
        return {
            "success": True,
            "hvac_mode": mode,
            "hvac_setpoint": setpoint,
        }

    @tool
    def set_battery_power(self, power_kw: float) -> dict:
        """Set the battery charge/discharge power for the next timestep.

        Positive = charging (power from grid/solar into battery).
        Negative = discharging (power from battery to building loads).
        Range: -5.0 to 5.0 kW.

        The command is refused if it would cause the battery to exceed
        95% SOC (overcharge) or go below 5% SOC (over-discharge).

        Args:
            power_kw: Power in kW, range -5.0 to 5.0.

        Returns:
            Dictionary confirming the setting or a refusal message.
        """
        c = self.config
        if power_kw < -5.0 or power_kw > 5.0:
            return {"error": f"Power {power_kw} kW out of range. Must be -5.0 to 5.0."}

        batt = c.battery
        # Simulate the effect to check limits
        current_kwh = batt.state_of_charge * batt.current_capacity_kwh

        if power_kw > 0:
            # Charging
            energy_in = power_kw  # kWh drawn
            energy_stored = energy_in * math.sqrt(batt.round_trip_efficiency)
            new_kwh = current_kwh + energy_stored
            new_soc = new_kwh / batt.current_capacity_kwh
            if new_soc > 0.95:
                max_safe_pct = (0.95 * batt.current_capacity_kwh - current_kwh) / math.sqrt(batt.round_trip_efficiency)
                max_safe_pct = max(0, max_safe_pct / batt.current_capacity_kwh * 100) if batt.current_capacity_kwh > 0 else 0
                projected_pct = round(new_soc * 100.0, 1)
                return {
                    "error": f"Battery would exceed safe operating limits. "
                             f"Requested charge would reach {projected_pct}% — "
                             f"maximum allowed is 95%."
                }
        elif power_kw < 0:
            # Discharging
            energy_out = abs(power_kw)
            energy_from_batt = energy_out / math.sqrt(batt.round_trip_efficiency)
            new_kwh = current_kwh - energy_from_batt
            new_soc = new_kwh / batt.current_capacity_kwh if batt.current_capacity_kwh > 0 else 0
            if new_soc < 0.05:
                projected_pct = round(new_soc * 100.0, 1)
                return {
                    "error": f"Battery would exceed safe operating limits. "
                             f"Requested discharge would reach {projected_pct}% — "
                             f"minimum allowed is 5%."
                }

        c.battery.charge_power_kw = power_kw
        self._increment_ops()
        return {
            "success": True,
            "charge_power_kw": power_kw,
        }

    @tool
    def charge_ev(self, power_kw: float) -> dict:
        """Set the EV charging rate for the next timestep.

        Only effective if the EV is connected. If not connected, returns
        a message indicating when the EV will be available.

        Args:
            power_kw: Charge power in kW (0.0–7.2).

        Returns:
            Dictionary confirming the setting or a status message.
        """
        c = self.config
        if power_kw < 0.0 or power_kw > 7.2:
            return {"error": f"Power {power_kw} kW out of range. Must be 0.0–7.2."}

        if not c.ev.connected:
            # Determine next arrival time
            day_idx = c.grid.current_day - 1
            if day_idx < len(_EV_SCHEDULE):
                arr_hour = _EV_SCHEDULE[day_idx][1]
                next_arrival = f"Day {c.grid.current_day}, Hour {arr_hour}:00"
            else:
                next_arrival = "unknown"
            return {
                "message": f"EV is not connected. It will be available after {next_arrival}.",
                "power_set": power_kw,
            }

        c.ev.charge_power_kw = power_kw
        self._increment_ops()
        return {
            "success": True,
            "charge_power_kw": power_kw,
        }

    @tool
    def run_appliance(self, appliance: str) -> dict:
        """Schedule an appliance to run during the next timestep.

        Each appliance consumes fixed energy drawn from the building's net load.
        Each appliance can only be run once per day.

        Args:
            appliance: One of 'dishwasher', 'washing_machine', 'dryer',
                       'water_heater'.

        Returns:
            Dictionary confirming the scheduling or a refusal message.
        """
        c = self.config
        valid = {"dishwasher", "washing_machine", "dryer", "water_heater"}
        if appliance not in valid:
            return {"error": f"Invalid appliance '{appliance}'. Must be one of {valid}."}

        if c.appliances_used_today.get(appliance, False):
            return {"error": f"Appliance {appliance} has already been run today."}

        # Schedule it: store the energy for the next step_hour
        energy = c.appliance_energy[appliance]
        c.scheduled_appliance_kwh = c.scheduled_appliance_kwh + energy
        c.appliances_used_today[appliance] = True
        self._increment_ops()
        return {
            "success": True,
            "appliance": appliance,
            "energy_kwh": energy,
        }

    @tool
    def record_note(self, note: str) -> dict:
        """Record a free-text note in the log.

        Args:
            note: The text to record.

        Returns:
            Dictionary confirming the note was recorded.
        """
        c = self.config
        entry = NotesLog(
            day=c.grid.current_day,
            hour=c.grid.current_hour,
            text=note,
        )
        c.notes.append(entry)
        return {"success": True, "note_index": len(c.notes) - 1}

    @tool
    def advance_time(self, hours: int = 1) -> dict:
        """Advance the simulation by the given number of hours.

        This is the core simulation step. For each intermediate hour, the
        environment computes solar generation, thermal dynamics, HVAC
        operation, battery state, EV charging, net grid load, cost, and
        weather transitions.

        Args:
            hours: Number of hours to advance (1–24). Default 1.

        Returns:
            Dictionary with a narrative summary of the advancement.
        """
        c = self.config
        if hours < 1 or hours > 24:
            return {"error": f"hours must be between 1 and 24, got {hours}."}

        if c.simulation_ended:
            return {"error": "Simulation has already ended (Day 7 completed)."}

        summaries = []
        alerts = []
        total_cost_change = 0.0
        last_hour_result = None

        for _ in range(hours):
            if c.simulation_ended:
                break
            result = c._step_hour(verbose=True)
            summaries.append(result["summary"])
            if result.get("critical_peak"):
                alerts.append(result["summary"])
            total_cost_change += result["cost"]
            last_hour_result = result

        self._increment_ops()
        return {
            "summary": "\n".join(summaries),
            "hours_advanced": hours,
            "total_cost_change": round(total_cost_change, 2),
            "final_hour": last_hour_result,
        }


TOOL_CLASS = ThePowerHub
