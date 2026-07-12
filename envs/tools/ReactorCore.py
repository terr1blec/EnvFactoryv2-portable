import math
from typing import Optional, Dict, List, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Hidden constants (never exposed to the agent)
# ---------------------------------------------------------------------------
POWER_SCRAM_THRESHOLD = 110.0      # power above this -> trip
PERIOD_SCRAM_THRESHOLD = 10.0      # period at or below this -> trip (positive only)
TEMP_SCRAM_THRESHOLD = 350.0       # core temperature above this -> trip
TEMP_COEFFICIENT = -3.0            # pcm / °C (Doppler feedback)
XE_EQ_WORTH = -280.0               # pcm (equilibrium Xe-135 worth at 100% power)
I135_HALF_LIFE = 6.57              # hours
XE135_HALF_LIFE = 9.14             # hours
ROD_TOTAL_WORTH = 1000.0           # pcm (total rod worth 0 -> 100 cm)
CORE_HEIGHT = 100.0                # cm
GAMMA_I = 0.063                    # I-135 fission yield
GAMMA_XE = 0.003                   # Xe-135 direct fission yield
K1 = 0.15                          # heating rate per % power per minute
K2 = 0.002                         # cooling efficiency
T_POOL = 25.0                      # pool temperature °C
XE_BURN_FRACTION = 0.9             # fraction of Xe removal by burnout at 100% power

# Derived constants (per minute)
LAMBDA_I = math.log(2.0) / (I135_HALF_LIFE * 60.0)
LAMBDA_XE = math.log(2.0) / (XE135_HALF_LIFE * 60.0)
# At P_norm=1, burnout/(decay+burnout) = 0.9  =>  sigma = 9 * lambda_Xe
SIGMA_XE = (XE_BURN_FRACTION / (1.0 - XE_BURN_FRACTION)) * LAMBDA_XE


# ---------------------------------------------------------------------------
# Pydantic state model
# ---------------------------------------------------------------------------
class ReactorState(BaseModel):
    """Complete state of the reactor simulation, both observable and hidden."""

    # --- Observable fields (returned by read_instruments) ---
    thermal_power: float = Field(
        default=5.0, ge=0.0, le=120.0,
        description="Current thermal power as % of 250 kW rated."
    )
    core_temperature: float = Field(
        default=50.0, ge=20.0, le=400.0,
        description=(
            "Average core temperature in °C. "
            "Starts at 50 °C (warm from prior operation) to reduce initial thermal drift."
        )
    )
    reactor_period: float = Field(
        default=9999.0,
        description=(
            "Reactor period in seconds. Positive = rising power, "
            "negative = falling, 9999 ≈ stable critical."
        )
    )
    tick_count: int = Field(
        default=0, ge=0,
        description="Total simulated minutes elapsed since episode start."
    )
    rod_position: float = Field(
        default=24.0, ge=0.0, le=100.0,
        description=(
            "Control rod position in cm (0 = fully inserted, 100 = fully withdrawn). "
            "Initial value 24.0 cm gives net reactivity ≈ 0 pcm at 5% power, 50 °C, 0 Xe."
        )
    )
    coolant_flow: float = Field(
        default=60.0, ge=10.0, le=100.0,
        description="Coolant flow rate as % of nominal."
    )
    scrammed: bool = Field(
        default=False,
        description="True if a SCRAM has occurred."
    )
    target_power: float = Field(
        default=80.0, ge=10.0, le=100.0,
        description=(
            "Target thermal power % that must be held within ±5%% "
            "for 120 consecutive ticks to win."
        )
    )
    hold_window_remaining: int = Field(
        default=0, ge=0, le=120,
        description=(
            "Consecutive ticks power has been within ±5%% of target. "
            "Resets to 0 if power leaves the band."
        )
    )
    scram_reason: Optional[str] = Field(
        default=None,
        description="If scrammed, one of 'power_excursion', 'short_period', 'overtemperature'."
    )

    # --- Hidden internal state (serialised but excluded from model_dump) ---
    I135_concentration: float = Field(
        default=0.0, ge=0.0, le=2.0, exclude=True,
        description="Normalized I-135 concentration (equilibrium at 100% power = 1.0)."
    )
    Xe135_concentration: float = Field(
        default=0.0, ge=0.0, le=3.0, exclude=True,
        description="Normalized Xe-135 concentration (equilibrium at 100% power = 1.0)."
    )
    net_reactivity: float = Field(
        default=0.0, exclude=True,
        description="Net reactivity in pcm (sum of rod worth + Doppler + xenon)."
    )

    # --- Episode meta state (excluded from model_dump) ---
    is_active: bool = Field(
        default=True, exclude=True,
        description="False after a successful win or when the call budget is exhausted."
    )
    total_calls: int = Field(
        default=0, ge=0, exclude=True,
        description="Total tool calls made (tick + rod moves + coolant, but not read_instruments)."
    )
    call_limit: int = Field(
        default=400, exclude=True,
        description="Maximum allowed tool calls; exceeding this ends the episode as a loss."
    )
    win_condition_met: bool = Field(
        default=False, exclude=True,
        description="True when power has been within ±5% of target for 120 consecutive ticks."
    )
    tick_minutes: int = Field(
        default=1, exclude=True,
        description="Duration of one tick in simulated minutes (fixed at 1)."
    )


DATABASE_SCHEMA = [ReactorState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class ReactorCore:
    """Research reactor control-room simulation environment.

    The agent must raise thermal power from 5% to a target (default 80%) and
    hold it there for 120 consecutive ticks while managing hidden reactivity
    feedbacks and avoiding a SCRAM.
    """

    def __init__(self, config: dict) -> None:
        """Initialise the environment; ALL state lives in self.config."""
        self.config = ReactorState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _rod_worth_pcm(position: float) -> float:
        """Total integrated rod worth (pcm) at a given withdrawal position [0, 100] cm.

        Uses analytical S-curve from perturbation theory:
          ρ(p) = (total / 2π) * (2πp/H - sin(2πp/H))
        """
        p_norm = position / CORE_HEIGHT
        arg = 2.0 * math.pi * p_norm
        return (ROD_TOTAL_WORTH / (2.0 * math.pi)) * (arg - math.sin(arg))

    def _doppler_feedback(self, temperature: float) -> float:
        """Doppler (fuel temperature) reactivity feedback in pcm."""
        return TEMP_COEFFICIENT * (temperature - T_POOL)

    def _xenon_feedback(self, xe_conc: float) -> float:
        """Xenon-135 reactivity feedback in pcm."""
        return XE_EQ_WORTH * xe_conc

    def _compute_net_reactivity(self) -> float:
        """Compute net reactivity from current state."""
        rw = self._rod_worth_pcm(self.config.rod_position)
        dopp = self._doppler_feedback(self.config.core_temperature)
        xenon = self._xenon_feedback(self.config.Xe135_concentration)
        return rw + dopp + xenon

    @staticmethod
    def _reactivity_to_period(rho: float) -> float:
        """Map net reactivity (pcm) to reactor period (seconds)."""
        if rho <= -100.0:
            return -300.0
        elif rho < -10.0:
            # -100 → -300,  -10 → -1200  (linear interpolation)
            frac = (rho + 100.0) / 90.0  # 0 at -100, 1 at -10
            return -300.0 + frac * (-1200.0 + 300.0)
        elif rho <= 10.0:
            return 9999.0
        elif rho < 100.0:
            # +10 → 1200,  +100 → 150
            frac = (rho - 10.0) / 90.0
            return 1200.0 - frac * (1200.0 - 150.0)
        elif rho < 300.0:
            # +100 → 150,  +300 → 30
            frac = (rho - 100.0) / 200.0
            return 150.0 - frac * (150.0 - 30.0)
        elif rho < 500.0:
            # +300 → 30,  +500 → 10
            frac = (rho - 300.0) / 200.0
            return 30.0 - frac * (30.0 - 10.0)
        else:
            # +500 → 10, asymptotically approaches 0
            return 10.0 * math.exp(-(rho - 500.0) / 500.0)

    def _check_scram(self) -> Optional[str]:
        """Check SCRAM conditions; returns reason string or None.

        Only a *positive* reactor period (power rising) that is ≤ the threshold
        triggers a short-period SCRAM.  A negative period means power is falling
        (the reactor is safely shutting down) and must NOT trip.
        """
        if 0 < self.config.reactor_period <= PERIOD_SCRAM_THRESHOLD:
            return "short_period"
        if self.config.thermal_power > POWER_SCRAM_THRESHOLD:
            return "power_excursion"
        if self.config.core_temperature > TEMP_SCRAM_THRESHOLD:
            return "overtemperature"
        return None

    def _simulate_one_minute(self, period: float) -> None:
        """Advance the simulation by one minute (power, temperature, xenon)."""
        cfg = self.config
        p = cfg.thermal_power
        t = cfg.core_temperature

        # --- Power update (skip if scrammed) ---
        if not cfg.scrammed and period != 0.0:
            if period > 0.0:
                p_new = p * math.exp(60.0 / period)
            else:
                p_new = p * math.exp(-60.0 / abs(period))
            cfg.thermal_power = max(0.0, min(120.0, p_new))

        # --- Temperature update (skip if scrammed) ---
        if not cfg.scrammed:
            dt_dt = K1 * cfg.thermal_power - K2 * cfg.coolant_flow * (t - T_POOL)
            t_new = t + dt_dt
            cfg.core_temperature = max(25.0, min(400.0, t_new))

        # --- I-135 / Xe-135 update (always, even after SCRAM) ---
        p_norm = cfg.thermal_power / 100.0
        i = cfg.I135_concentration
        xe = cfg.Xe135_concentration

        di_dt = GAMMA_I * p_norm - LAMBDA_I * i
        dxe_dt = (
            LAMBDA_I * i
            + GAMMA_XE * p_norm
            - LAMBDA_XE * xe
            - SIGMA_XE * p_norm * xe
        )

        cfg.I135_concentration = max(0.0, min(2.0, i + di_dt))
        cfg.Xe135_concentration = max(0.0, min(3.0, xe + dxe_dt))

        # --- Recompute net reactivity and period for next minute ---
        cfg.net_reactivity = self._compute_net_reactivity()
        cfg.reactor_period = self._reactivity_to_period(cfg.net_reactivity)

    def _enact_scram(self, reason: str) -> None:
        """Execute a SCRAM trip."""
        cfg = self.config
        cfg.scrammed = True
        cfg.scram_reason = reason
        cfg.rod_position = 0.0
        cfg.thermal_power = max(7.0, cfg.thermal_power * 0.3)

        # Recompute reactivity and period after scram
        cfg.net_reactivity = self._compute_net_reactivity()
        cfg.reactor_period = self._reactivity_to_period(cfg.net_reactivity)

    def _check_win_condition(self, minutes_advanced: int) -> None:
        """Check if power is within ±5% of target and update hold window.

        Args:
            minutes_advanced: Number of simulated minutes advanced in this tick.
                The hold window is incremented by this amount when power is in band.
        """
        cfg = self.config
        if cfg.scrammed:
            cfg.hold_window_remaining = 0
            return
        power = cfg.thermal_power
        target = cfg.target_power
        if abs(power - target) / target <= 0.05:
            cfg.hold_window_remaining += minutes_advanced
        else:
            cfg.hold_window_remaining = 0

        if cfg.hold_window_remaining >= 120:
            cfg.win_condition_met = True
            cfg.is_active = False

    def _check_call_budget(self) -> bool:
        """Check if call budget is exhausted; returns True if episode should end."""
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return True
        return False

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def withdraw_rod(self, cm: float) -> dict:
        """Move the control rod upward by a specified number of centimetres.

        This is a **provisional action** – its effect on power, temperature,
        and period only materialises after a subsequent ``tick`` call.

        Args:
            cm: Centimetres to withdraw the rod (0.1–10.0).

        Returns:
            A dict with a message string, current tick count, and rod position.
        """
        # Active check — return literals only, no self.config access
        if not self.config.is_active:
            return {"message": "Episode is not active.", "tick_count": 0, "rod_position": 0.0}

        # Parameter validation
        if cm < 0.1 or cm > 10.0:
            return {"message": "Invalid withdrawal distance. Must be between 0.1 and 10.0 cm.",
                    "tick_count": 0, "rod_position": 0.0}

        # Apply movement
        new_pos = self.config.rod_position + cm
        clamped = False
        if new_pos > 100.0:
            new_pos = 100.0
            clamped = True
        self.config.rod_position = new_pos

        if clamped:
            msg = "Rod at mechanical limit (fully withdrawn, 100.0 cm)."
        else:
            msg = f"Rod withdrawn to {new_pos:.1f} cm."

        self.config.total_calls += 1
        self._check_call_budget()

        return {"message": msg,
                "tick_count": self.config.tick_count,
                "rod_position": self.config.rod_position}

    @tool
    def insert_rod(self, cm: float) -> dict:
        """Move the control rod downward by a specified number of centimetres.

        Provisional – effects show after the next ``tick`` call.

        Args:
            cm: Centimetres to insert the rod (0.1–10.0).

        Returns:
            A dict with a message string, current tick count, and rod position.
        """
        # Active check — return literals only, no self.config access
        if not self.config.is_active:
            return {"message": "Episode is not active.", "tick_count": 0, "rod_position": 0.0}

        if cm < 0.1 or cm > 10.0:
            return {"message": "Invalid insertion distance. Must be between 0.1 and 10.0 cm.",
                    "tick_count": 0, "rod_position": 0.0}

        # Apply movement
        new_pos = self.config.rod_position - cm
        clamped = False
        if new_pos < 0.0:
            new_pos = 0.0
            clamped = True
        self.config.rod_position = new_pos

        if clamped:
            msg = "Rod at mechanical limit (fully inserted, 0.0 cm)."
        else:
            msg = f"Rod inserted to {new_pos:.1f} cm."

        self.config.total_calls += 1
        self._check_call_budget()

        return {"message": msg,
                "tick_count": self.config.tick_count,
                "rod_position": self.config.rod_position}

    @tool
    def adjust_coolant_flow(self, rate: float) -> dict:
        """Set the coolant flow rate as a percentage of nominal.

        Higher flow extracts heat faster from the core. The effect on
        core temperature only manifests after subsequent ``tick`` calls.

        Args:
            rate: Target coolant flow as % of nominal (10–100).

        Returns:
            A dict with a confirmation message.
        """
        if not self.config.is_active:
            return {"message": "Episode is not active."}

        if rate < 10.0 or rate > 100.0:
            return {"message": "Invalid flow rate. Must be between 10% and 100%."}

        self.config.coolant_flow = rate
        self.config.total_calls += 1
        self._check_call_budget()

        return {"message": f"Coolant flow set to {rate:.0f}%."}

    @tool
    def read_instruments(self) -> dict:
        """Return a snapshot of all observable state from the last completed tick.

        This call does **not** advance time and does **not** count against the
        call budget. Always succeeds.

        Returns:
            A dict with thermal_power, core_temperature, reactor_period,
            tick_count, rod_position, coolant_flow, scrammed, target_power,
            hold_window_remaining, and scram_reason.
        """
        cfg = self.config
        return {
            "thermal_power": cfg.thermal_power,
            "core_temperature": cfg.core_temperature,
            "reactor_period": cfg.reactor_period,
            "tick_count": cfg.tick_count,
            "rod_position": cfg.rod_position,
            "coolant_flow": cfg.coolant_flow,
            "scrammed": cfg.scrammed,
            "target_power": cfg.target_power,
            "hold_window_remaining": cfg.hold_window_remaining,
            "scram_reason": cfg.scram_reason,
        }

    @tool
    def reset_scram(self) -> dict:
        """Reset the SCRAM interlock and withdraw the rod to a safe startup position.

        After a SCRAM, the rod is fully inserted and power is at decay heat level.
        This tool clears the SCRAM state and fission-product poisons, moves the rod
        to 24.0 cm (a safe startup position), and re-enables the win-condition path.
        It does **not** change power or temperature — the reactor must still be
        brought to target power through subsequent control actions and ticks.

        Returns:
            A dict confirming the reset.
        """
        if not self.config.is_active:
            return {"message": "Episode is not active."}

        if not self.config.scrammed:
            return {"message": "Reactor is not SCRAMmed — no reset needed."}

        self.config.scrammed = False
        self.config.scram_reason = None
        self.config.rod_position = 24.0
        # Clear fission-product poisons to give a clean recovery slate
        self.config.I135_concentration = 0.0
        self.config.Xe135_concentration = 0.0

        # Recompute reactivity and period after the reset
        self.config.net_reactivity = self._compute_net_reactivity()
        self.config.reactor_period = self._reactivity_to_period(self.config.net_reactivity)

        self.config.total_calls += 1
        self._check_call_budget()

        return {
            "message": "SCRAM interlock reset. Rod withdrawn to 24.0 cm, xenon cleared.",
            "rod_position": self.config.rod_position,
            "scrammed": self.config.scrammed,
            "reactor_period": self.config.reactor_period,
        }

    @tool
    def tick(self, minutes: int = 1) -> dict:
        """Advance the simulation by a given number of simulated minutes.

        This is the **mandatory engine** that evolves the simulation:
        computes net reactivity, reactor period, checks for SCRAM conditions,
        updates thermal power, core temperature, and xenon concentrations,
        and checks the win condition.

        Args:
            minutes: Number of simulated minutes to advance (1–60). Default 1.

        Returns:
            A summary dict with the new state after the tick.
        """
        if not self.config.is_active:
            return {"message": "Episode is not active."}

        if minutes < 1 or minutes > 60:
            return {"message": "Invalid time interval. Must be between 1 and 60 minutes."}

        cfg = self.config

        # Step 1 — Compute net reactivity from current state
        cfg.net_reactivity = self._compute_net_reactivity()

        # Step 2 — Map reactivity to period
        cfg.reactor_period = self._reactivity_to_period(cfg.net_reactivity)

        # Step 3 — SCRAM check (based on pre-tick state)
        scram_reason = self._check_scram()
        if scram_reason is not None:
            self._enact_scram(scram_reason)

        # Step 4–6 — Simulate each minute (power, temperature, I/Xe)
        for _ in range(minutes):
            self._simulate_one_minute(cfg.reactor_period)

        # Step 7 — Check hold window and win condition (increment by minutes_advanced)
        self._check_win_condition(minutes)

        # Step 8 — Update counters
        cfg.tick_count += minutes
        cfg.total_calls += 1
        self._check_call_budget()

        return {
            "tick_count": cfg.tick_count,
            "thermal_power": cfg.thermal_power,
            "core_temperature": cfg.core_temperature,
            "reactor_period": cfg.reactor_period,
            "rod_position": cfg.rod_position,
            "scrammed": cfg.scrammed,
            "scram_reason": cfg.scram_reason,
            "hold_window_remaining": cfg.hold_window_remaining,
            "minutes_advanced": minutes,
        }


TOOL_CLASS = ReactorCore


# ---------------------------------------------------------------------------
# Win-achievable demonstration
# ---------------------------------------------------------------------------
def test_win_achievable() -> bool:
    """Demonstrate that the win condition is reachable from a fresh start
    within the 400-call budget.

    Strategy:
      1.  Gradual rod withdrawal (2cm→1cm→0.5cm as differential worth
          increases) with 5-minute ticks.
      2.  Set coolant flow to 80 % to keep equilibrium temperature ~100 °C.
      3.  Once power is in the 70-85 % range, switch to fine 0.3 cm
          corrections with 3-minute ticks, letting the system settle.
      4.  Hold at 80 % with 1-minute ticks for 120 consecutive minutes.

    Key enablers:
      - Negative-period SCRAM fix (only positive periods ≤ 10 s trip).
      - Initial temperature 50 °C reduces total Doppler drift.
      - Initial rod 24 cm gives net ≈ 0 at 50 °C.
    """
    env = ReactorCore({})

    # ------------------------------------------------------------------
    # Phase 1 — Approach
    # ------------------------------------------------------------------
    # From 24 cm (net≈0, stable) to target ~44 cm (equilibrium at 80 % power).
    # Differential worth rises from ~4 to ~10 pcm/cm, so we reduce step size.
    steps = [
        (2.0, 5),   # 24→26
        (2.0, 5),   # 26→28
        (1.0, 5),   # 28→29
        (1.0, 5),   # 29→30
        (1.0, 5),   # 30→31
        (1.0, 5),   # 31→32
        (1.0, 5),   # 32→33
        (1.0, 5),   # 33→34
        (1.0, 5),   # 34→35
        (1.0, 5),   # 35→36
        (1.0, 5),   # 36→37
        (1.0, 5),   # 37→38
        (1.0, 5),   # 38→39
        (1.0, 5),   # 39→40
        (0.5, 5),   # 40→40.5
        (0.5, 5),   # 40.5→41
        (0.5, 5),   # 41→41.5
        (0.5, 5),   # 41.5→42
        (0.5, 5),   # 42→42.5
        (0.5, 5),   # 42.5→43
        (0.5, 5),   # 43→43.5
        (0.5, 5),   # 43.5→44
    ]

    for w_cm, t_min in steps:
        env.withdraw_rod(cm=w_cm)
        r = env.tick(minutes=t_min)
        if r.get("scrammed"):
            return False

    # Set coolant flow to 80 % for a gentler temperature equilibrium
    env.adjust_coolant_flow(rate=80.0)
    env.tick(minutes=5)

    # ------------------------------------------------------------------
    # Phase 2 — Fine-tune into the band
    # ------------------------------------------------------------------
    for _ in range(50):
        instr = env.read_instruments()
        p = instr["thermal_power"]
        period = instr["reactor_period"]

        if 76.0 <= p <= 84.0:
            env.tick(minutes=1)
        elif p < 76.0:
            env.withdraw_rod(cm=0.3 if period > 30 else 0.2)
            env.tick(minutes=3)
        else:
            env.insert_rod(cm=0.2)
            env.tick(minutes=3)

        if env.config.win_condition_met:
            return True
        if not env.config.is_active:
            return env.config.win_condition_met

    # ------------------------------------------------------------------
    # Phase 3 — Hold
    # ------------------------------------------------------------------
    for _ in range(300):
        instr = env.read_instruments()
        p = instr["thermal_power"]

        if p < 75.0:
            env.withdraw_rod(cm=0.2)
        elif p > 85.0:
            env.insert_rod(cm=0.2)

        env.tick(minutes=1)

        if env.config.win_condition_met:
            return True
        if not env.config.is_active:
            return env.config.win_condition_met

    return env.config.win_condition_met