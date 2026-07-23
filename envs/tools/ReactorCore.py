from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ──────────────────────────────────────────────
#  Hidden constants (private to the module)
# ──────────────────────────────────────────────
_ROD_TOTAL_WORTH: float = 1000.0       # pcm
_CORE_HEIGHT: float = 100.0            # cm
_TEMP_COEFFICIENT: float = -3.0        # pcm / °C
_TEMP_BASE: float = 25.0               # °C reference
_XE_EQ_WORTH: float = -280.0          # pcm at equilibrium Xe @ 100 % power

# SCRAM thresholds
_POWER_SCRAM_THRESHOLD: float = 110.0   # %
_PERIOD_SCRAM_THRESHOLD: float = 10.0   # s
_TEMP_SCRAM_THRESHOLD: float = 350.0    # °C

# Xenon / Iodine constants
_I135_YIELD: float = 0.063
_XE135_YIELD: float = 0.003
_I135_HALF_LIFE: float = 6.57           # h
_XE135_HALF_LIFE: float = 9.14          # h
_I135_LAMBDA: float = math.log(2.0) / (_I135_HALF_LIFE * 60.0)     # per minute
_XE135_LAMBDA: float = math.log(2.0) / (_XE135_HALF_LIFE * 60.0)   # per minute
# Burnout fraction at 100% power = 90%
# sigma_Xe / (lambda_Xe + sigma_Xe) = 0.9  =>  sigma_Xe = 9 * lambda_Xe
_XE135_SIGMA: float = 9.0 * _XE135_LAMBDA   # per minute per unit P_norm

# Temperature ODE constants
_K1: float = 0.15      # °C / (% power) / minute
_K2: float = 0.002     # °C / (% flow * °C) / minute

# Call limit
_CALL_LIMIT: int = 400
_HOLD_WINDOW_TARGET: int = 120  # consecutive ticks


# ──────────────────────────────────────────────
#  Database Schema – Pydantic v2 models
# ──────────────────────────────────────────────

class ReactorCoreState(BaseModel):
    """Complete state of the research reactor simulation, including both
    observable and hidden internal quantities."""

    # ── Episode book-keeping ──
    is_active: bool = Field(
        default=True,
        description="Whether the episode is ongoing. Set to false after a win or loss."
    )
    tick_count: int = Field(
        default=0, ge=0,
        description="Total simulated minutes elapsed since episode start."
    )
    total_calls: int = Field(
        default=0, ge=0,
        description="Total number of tool calls made (excluding read_instruments)."
    )
    call_limit: int = Field(
        default=_CALL_LIMIT, ge=1,
        description="Maximum allowed tool calls before episode ends."
    )
    win_condition_met: bool = Field(
        default=False,
        description="True when power has been within ±5 % of target for 120 consecutive ticks."
    )
    target_power: float = Field(
        default=80.0, ge=10.0, le=100.0,
        description="Thermal power setpoint the agent must reach and hold (%)."
    )
    hold_window_remaining: int = Field(
        default=0, ge=0, le=_HOLD_WINDOW_TARGET,
        description="Consecutive ticks power has been within ±5 % of target."
    )

    # ── SCRAM state ──
    scrammed: bool = Field(
        default=False,
        description="True if a SCRAM has occurred; rods fully inserted, power drops."
    )
    scram_reason: Optional[str] = Field(
        default=None,
        description="Reason for SCRAM: 'power_excursion', 'short_period', or 'overtemperature'."
    )

    # ── Observable quantities (returned by read_instruments) ──
    thermal_power: float = Field(
        default=5.0, ge=0.0, le=120.0,
        description="Current thermal power as a percentage of rated (250 kW)."
    )
    core_temperature: float = Field(
        default=28.0, ge=25.0, le=400.0,
        description="Average core temperature in °C."
    )
    reactor_period: float = Field(
        default=9999.0,
        description="Reactor period in seconds. Positive = rising, negative = falling, 9999 ≈ stable."
    )
    rod_position: float = Field(
        default=35.0, ge=0.0, le=100.0,
        description="Control rod position in cm (0 = fully inserted, 100 = fully withdrawn)."
    )
    coolant_flow: float = Field(
        default=60.0, ge=10.0, le=100.0,
        description="Coolant flow rate as % of nominal."
    )

    # ── Hidden internal quantities (never exposed to agent) ──
    I135_concentration: float = Field(
        default=0.0, ge=0.0,
        description="Normalized I-135 concentration (equilibrium at 100 % power = 1.0)."
    )
    Xe135_concentration: float = Field(
        default=0.0, ge=0.0,
        description="Normalized Xe-135 concentration (equilibrium at 100 % power = 1.0)."
    )
    net_reactivity: float = Field(
        default=0.0,
        description="Net reactivity in pcm (positive = supercritical)."
    )


DATABASE_SCHEMA: List[type[BaseModel]] = [ReactorCoreState]


# ──────────────────────────────────────────────
#  Environment class
# ──────────────────────────────────────────────

class ReactorCore:
    """Research reactor control-room simulation.

    ALL state lives in ``self.config`` (a ``ReactorCoreState`` instance).
    Tools mutate ``self.config`` directly.
    """

    def __init__(self, config: dict) -> None:
        self.config = ReactorCoreState(**config)

    # ── Private helpers ────────────────────────

    @staticmethod
    def _rod_worth_pcm(position: float) -> float:
        """Integral S-curve rod worth (pcm) at the given withdrawal ``position`` [0, 100] cm.

        Uses the analytical formula:
            ρ(p) = ROD_TOTAL_WORTH / (2π) * (2π·p/H − sin(2π·p/H))
        which gives the classic sigmoid shape.
        """
        p = max(0.0, min(float(position), _CORE_HEIGHT))
        arg = 2.0 * math.pi * p / _CORE_HEIGHT
        return (_ROD_TOTAL_WORTH / (2.0 * math.pi)) * (arg - math.sin(arg))

    @staticmethod
    def _doppler_feedback(temperature: float) -> float:
        """Doppler (fuel-temperature) feedback in pcm."""
        return _TEMP_COEFFICIENT * (temperature - _TEMP_BASE)

    @staticmethod
    def _xenon_feedback(xe_conc: float) -> float:
        """Xenon-135 reactivity feedback in pcm."""
        return _XE_EQ_WORTH * xe_conc

    @staticmethod
    def _reactivity_to_period(rho: float) -> float:
        """Map net reactivity (pcm) to reactor period (s).

        Uses the ranges from section 4.5 of the research report.
        """
        if rho <= -100.0:
            return -300.0
        elif rho < -10.0:
            # linear interpolation: −100 → −300, −10 → −1200
            fraction = (rho - (-10.0)) / (-100.0 - (-10.0))
            return -1200.0 + fraction * (-300.0 - (-1200.0))
        elif -10.0 <= rho <= 10.0:
            return 9999.0
        elif rho < 100.0:
            # +10 → 1200, +100 → 150
            fraction = (rho - 10.0) / (100.0 - 10.0)
            return 1200.0 - fraction * (1200.0 - 150.0)
        elif rho < 300.0:
            # +100 → 150, +300 → 30
            fraction = (rho - 100.0) / (300.0 - 100.0)
            return 150.0 - fraction * (150.0 - 30.0)
        elif rho < 500.0:
            # +300 → 30, +500 → 10
            fraction = (rho - 300.0) / (500.0 - 300.0)
            return 30.0 - fraction * (30.0 - 10.0)
        else:
            # rho >= 500  => period < 10 s, approaching prompt critical
            return max(1.0, 10.0 - (rho - 500.0) * (9.0 / 500.0))

    def _compute_scram(self) -> Optional[str]:
        """Check SCRAM conditions and return reason string, or None if no trip."""
        if self.config.scrammed:
            return None
        if self.config.reactor_period <= _PERIOD_SCRAM_THRESHOLD:
            return "short_period"
        if self.config.thermal_power > _POWER_SCRAM_THRESHOLD:
            return "power_excursion"
        if self.config.core_temperature > _TEMP_SCRAM_THRESHOLD:
            return "overtemperature"
        return None

    def _execute_scram(self, reason: str) -> None:
        """Perform a SCRAM: record reason, drop rods, force power to decay-heat level, end episode."""
        self.config.scrammed = True
        self.config.scram_reason = reason
        self.config.rod_position = 0.0
        # Power drops to max(7, 30 % of current) – grounded in 7 % decay heat fraction
        self.config.thermal_power = max(7.0, self.config.thermal_power * 0.3)
        # Period becomes very negative (fast drop)
        self.config.reactor_period = -60.0
        self.config.is_active = False

    def _update_xenon_iodine(self, power: float, dt: int) -> Tuple[float, float]:
        """Advance I-135 and Xe-135 concentrations by ``dt`` minutes.

        Returns (new_I, new_Xe).
        """
        p_norm = max(0.0, power / 100.0)
        I = self.config.I135_concentration
        Xe = self.config.Xe135_concentration

        for _ in range(dt):
            # I-135: dI/dt = gamma_I * P_norm - lambda_I * I
            dI = _I135_YIELD * p_norm - _I135_LAMBDA * I
            I = max(0.0, I + dI)

            # Xe-135: dXe/dt = lambda_I * I + gamma_Xe * P_norm - lambda_Xe * Xe - sigma_Xe * P_norm * Xe
            dXe = (_I135_LAMBDA * I + _XE135_YIELD * p_norm
                   - _XE135_LAMBDA * Xe - _XE135_SIGMA * p_norm * Xe)
            Xe = max(0.0, Xe + dXe)

        return I, Xe

    def _update_temperature(self, power: float, flow: float, temp: float, dt: int) -> float:
        """Advance core temperature by ``dt`` minutes.

        dT/dt = k1 * P − k2 * flow * (T − T_pool)
        """
        t = temp
        for _ in range(dt):
            if t < _TEMP_BASE:
                t = _TEMP_BASE
            dT = _K1 * power - _K2 * flow * (t - _TEMP_BASE)
            t = max(_TEMP_BASE, min(400.0, t + dT))
        return t

    # ── Agent-facing tools ─────────────────────

    @tool
    def read_instruments(self) -> dict:
        """Return a snapshot of the current reactor state (after the last completed tick).

        This is a read-only query that does **not** advance time or consume the call budget.

        Returns:
            A dict with keys: thermal_power, core_temperature, reactor_period,
            tick_count, rod_position, coolant_flow, scrammed, target_power,
            hold_window_remaining, scram_reason.
        """
        c = self.config
        return {
            "thermal_power": c.thermal_power,
            "core_temperature": c.core_temperature,
            "reactor_period": c.reactor_period,
            "tick_count": c.tick_count,
            "rod_position": c.rod_position,
            "coolant_flow": c.coolant_flow,
            "scrammed": c.scrammed,
            "target_power": c.target_power,
            "hold_window_remaining": c.hold_window_remaining,
            "scram_reason": c.scram_reason,
        }

    @tool
    def tick(self, minutes: int = 1) -> dict:
        """Advance the simulation by the given number of simulated minutes.

        This is the **only** operation that changes power, temperature, and period.
        It performs: reactivity calculation → period mapping → SCRAM check →
        power update → temperature update → Xe/I update → hold-window check.

        Args:
            minutes: Number of simulated minutes to advance (1–60). Default 1.

        Returns:
            A dict with tick_count, thermal_power, core_temperature, reactor_period,
            rod_position, scrammed, scram_reason, hold_window_remaining, minutes_advanced.
        """
        if not self.config.is_active:
            return "Episode is not active."

        if not (1 <= minutes <= 60):
            return "Invalid time interval. Must be between 1 and 60 minutes."

        # Consume call budget
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            self.config.is_active = False
            return "Call budget exhausted. Episode ended."

        c = self.config
        dt = int(minutes)

        # ── 1. Reactivity calculation ──
        rod_worth = self._rod_worth_pcm(c.rod_position)
        doppler = self._doppler_feedback(c.core_temperature)
        xenon_fb = self._xenon_feedback(c.Xe135_concentration)
        net_reactivity = rod_worth + doppler + xenon_fb
        c.net_reactivity = net_reactivity

        # ── 2. Reactor period ──
        period = self._reactivity_to_period(net_reactivity)
        c.reactor_period = period

        # ── 3. SCRAM check (before power update) ──
        scram_reason = self._compute_scram()
        if scram_reason is not None:
            self._execute_scram(scram_reason)
            # Still need to update Xe/I and temperature for the decay heat
            # Power is now decay heat level
            power_after = c.thermal_power
            temp_after = self._update_temperature(power_after, c.coolant_flow, c.core_temperature, dt)
            c.core_temperature = temp_after
            I_new, Xe_new = self._update_xenon_iodine(power_after, dt)
            c.I135_concentration = I_new
            c.Xe135_concentration = Xe_new
        else:
            # ── 4. Power update (not scrammed) ──
            power = c.thermal_power
            if period > 0 and abs(period) < 9990.0:
                # Rising power
                power = power * math.exp(60.0 * dt / period)
            elif period < 0:
                # Falling power
                power = power * math.exp(-60.0 * dt / abs(period))

            power = max(0.0, min(120.0, power))
            c.thermal_power = power

            # ── 5. Temperature update ──
            temp_after = self._update_temperature(power, c.coolant_flow, c.core_temperature, dt)
            c.core_temperature = temp_after

            # ── 6. I-135 / Xe-135 update ──
            I_new, Xe_new = self._update_xenon_iodine(power, dt)
            c.I135_concentration = I_new
            c.Xe135_concentration = Xe_new

        # ── 7. Hold window check ──
        relative_deviation = abs(c.thermal_power - c.target_power) / c.target_power
        if relative_deviation <= 0.05:
            c.hold_window_remaining += dt
            if c.hold_window_remaining >= _HOLD_WINDOW_TARGET:
                c.win_condition_met = True
                c.is_active = False
        else:
            c.hold_window_remaining = 0

        # ── 8. Update tick_count ──
        c.tick_count += dt

        return {
            "tick_count": c.tick_count,
            "thermal_power": c.thermal_power,
            "core_temperature": c.core_temperature,
            "reactor_period": c.reactor_period,
            "rod_position": c.rod_position,
            "scrammed": c.scrammed,
            "scram_reason": c.scram_reason,
            "hold_window_remaining": c.hold_window_remaining,
            "minutes_advanced": dt,
        }

    @tool
    def withdraw_rod(self, cm: float) -> str:
        """Move the control rod upward by the given number of centimetres.

        This is a **provisional** action — the effect on power and period does
        **not** take effect until the next ``tick()`` call.

        Args:
            cm: Distance to withdraw the rod, between 0.1 and 10.0 cm.

        Returns:
            A string message describing the new rod position or an error message.
        """
        if not self.config.is_active:
            return "Episode is not active."

        if self.config.scrammed:
            return "Cannot move rod: reactor is SCRAMmed. Reset interlock before operation."

        if cm < 0.1 or cm > 10.0:
            return "Invalid withdrawal distance. Must be between 0.1 and 10.0 cm."

        # Consume call budget
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            self.config.is_active = False
            return "Call budget exhausted. Episode ended."

        new_pos = self.config.rod_position + cm
        if new_pos > 100.0:
            self.config.rod_position = 100.0
            return "Rod at mechanical limit (fully withdrawn, 100.0 cm)."

        self.config.rod_position = new_pos
        return f"Rod withdrawn to {new_pos:.1f} cm."

    @tool
    def insert_rod(self, cm: float) -> str:
        """Move the control rod downward by the given number of centimetres.

        This is a **provisional** action — the effect on power and period does
        **not** take effect until the next ``tick()`` call.

        Args:
            cm: Distance to insert the rod, between 0.1 and 10.0 cm.

        Returns:
            A string message describing the new rod position or an error message.
        """
        if not self.config.is_active:
            return "Episode is not active."

        if self.config.scrammed:
            return "Cannot move rod: reactor is SCRAMmed. Reset interlock before operation."

        if cm < 0.1 or cm > 10.0:
            return "Invalid insertion distance. Must be between 0.1 and 10.0 cm."

        # Consume call budget
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            self.config.is_active = False
            return "Call budget exhausted. Episode ended."

        new_pos = self.config.rod_position - cm
        if new_pos < 0.0:
            self.config.rod_position = 0.0
            return "Rod at mechanical limit (fully inserted, 0.0 cm)."

        self.config.rod_position = new_pos
        return f"Rod inserted to {new_pos:.1f} cm."

    @tool
    def adjust_coolant_flow(self, rate: float) -> str:
        """Set the coolant flow rate as a percentage of nominal.

        Higher values remove heat faster, lowering core temperature. The effect
        on temperature only manifests after subsequent ``tick()`` calls.

        Args:
            rate: Target coolant flow rate, between 10 % and 100 %.

        Returns:
            A string message confirming the new flow rate, or an error message.
        """
        if not self.config.is_active:
            return "Episode is not active."

        if rate < 10.0 or rate > 100.0:
            return "Invalid flow rate. Must be between 10% and 100%."

        # Consume call budget
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            self.config.is_active = False
            return "Call budget exhausted. Episode ended."

        self.config.coolant_flow = rate
        return f"Coolant flow set to {rate:.0f}%."


TOOL_CLASS = ReactorCore
