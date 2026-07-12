"""
ApogeeControl — A spacecraft orbital-mechanics environment.

The agent commands a spacecraft in a circular parking orbit (r=6708 km, i=28.5°)
and must reach a target orbit within a fixed delta-v budget. The agent discovers
that efficient maneuvers require ordered sequences (Hohmann transfers) and that
plane changes are cheaper at apoapsis.
"""

from pydantic import BaseModel, Field
from typing import Dict, Optional
import math

from src.utils.decorator import tool


# ============================================================
# Database Schema — Pydantic v2 models
# ============================================================

class Spacecraft(BaseModel):
    """The spacecraft's current orbital state."""
    apoapsis_radius: float = Field(
        default=6708.0, ge=6371.0,
        description="Radius of the apoapsis point in km (farthest from Earth center)"
    )
    periapsis_radius: float = Field(
        default=6708.0, ge=6471.0,
        description="Radius of the periapsis point in km (closest to Earth center)"
    )
    inclination: float = Field(
        default=28.5, ge=0.0, le=180.0,
        description="Orbital inclination in degrees"
    )
    true_anomaly: float = Field(
        default=0.0, ge=0.0, lt=360.0,
        description="Angular position along the orbit from periapsis in degrees"
    )
    delta_v_budget: float = Field(
        default=1160.0, ge=0.0,
        description="Remaining delta-v budget in m/s"
    )
    is_active: bool = Field(
        default=True,
        description="Whether the spacecraft is still operational"
    )
    periapsis_warning: bool = Field(
        default=False,
        description="True when periapsis_radius < 6521 km (altitude < 150 km)"
    )


class MissionGoal(BaseModel):
    """The target orbit the agent must achieve."""
    target_radius: float = Field(
        default=8000.0, ge=6471.0,
        description="Desired orbital radius for the final circular orbit in km"
    )
    target_inclination: float = Field(
        default=28.5, ge=0.0, le=180.0,
        description="Desired inclination for the final orbit in degrees"
    )
    radius_tolerance: float = Field(
        default=5.0, gt=0.0,
        description="How close apoapsis and periapsis must both be to target_radius in km"
    )
    inclination_tolerance: float = Field(
        default=0.5, gt=0.0,
        description="How close inclination must be to target_inclination in degrees"
    )


class SimulationConfig(BaseModel):
    """Physical constants and simulation limits."""
    central_body_mu: float = Field(
        default=3.986e5, gt=0.0,
        description="Standard gravitational parameter for Earth in km^3/s^2"
    )
    safe_periapsis_limit: float = Field(
        default=6471.0, ge=6371.0,
        description="Periapsis radius below which the spacecraft is destroyed (100 km altitude)"
    )
    periapsis_warning_threshold: float = Field(
        default=6521.0, ge=6471.0,
        description=(
            "Periapsis radius below which a warning flag fires (150 km altitude)"
        )
    )
    drag_coefficient: float = Field(
        default=0.001,
        ge=0.0,
        description="Atmospheric drag coefficient (m/s per second at safe_periapsis_limit)"
    )
    total_calls_used: int = Field(
        default=0, ge=0,
        description="Cumulative tool calls this episode"
    )
    call_limit: int = Field(
        default=200, gt=0,
        description="Maximum tool calls before episode times out"
    )


class ApogeeControlConfig(BaseModel):
    """Top-level configuration holding the full simulation state.

    An empty dict produces a valid default state (Scenario 1: LEO-to-LEO raise).
    """
    spacecraft: Spacecraft = Field(
        default_factory=Spacecraft,
        description="Current spacecraft state"
    )
    mission_goal: MissionGoal = Field(
        default_factory=MissionGoal,
        description="Mission target orbit"
    )
    simulation: SimulationConfig = Field(
        default_factory=SimulationConfig,
        description="Simulation configuration"
    )


DATABASE_SCHEMA = [
    Spacecraft,
    MissionGoal,
    SimulationConfig,
    ApogeeControlConfig,
]


# ============================================================
# Environment Class
# ============================================================

class ApogeeControl:
    """Orbital-mechanics environment for spacecraft manoeuvring.

    The agent controls a spacecraft initially in a circular parking orbit
    (r=6708 km, i=28.5°) around Earth. Tools allow reading telemetry,
    propagating the orbit, and applying burns. The goal is to reach a target
    orbit within a fixed delta-v budget.
    """

    # Six reference scenarios mapped by scenario number.
    # Each entry supplies mission_goal and delta_v_budget.
    SCENARIOS: Dict[int, dict] = {
        1: {
            "target_radius": 8000.0,
            "target_inclination": 28.5,
            "budget": 1160.0,
        },
        2: {
            "target_radius": 10000.0,
            "target_inclination": 28.5,
            "budget": 1620.0,
        },
        3: {
            "target_radius": 15000.0,
            "target_inclination": 28.5,
            "budget": 2900.0,
        },
        4: {
            "target_radius": 8000.0,
            "target_inclination": 15.0,
            "budget": 2150.0,
        },
        5: {
            "target_radius": 10000.0,
            "target_inclination": 10.0,
            "budget": 3250.0,
        },
        6: {
            "target_radius": 12000.0,
            "target_inclination": 0.0,
            "budget": 4420.0,
        },
    }

    def __init__(self, config: dict):
        """Initialise the environment.

        If the config dict contains a ``scenario`` key (integer 1-6), the
        corresponding predefined target and budget are loaded, with any
        explicitly provided fields taking precedence over the scenario defaults.

        All mutable state lives in ``self.config`` (an ``ApogeeControlConfig``
        instance).
        """
        cfg = dict(config)
        scenario_id = cfg.pop("scenario", None)
        if scenario_id is not None:
            s = self.SCENARIOS[scenario_id]
            # Build spacecraft defaults with scenario budget
            sc_default = Spacecraft(delta_v_budget=s["budget"])
            # Build mission_goal from scenario
            mg_default = MissionGoal(
                target_radius=s["target_radius"],
                target_inclination=s["target_inclination"],
            )
            # Merge user-supplied overrides
            sc_overrides = cfg.pop("spacecraft", {})
            mg_overrides = cfg.pop("mission_goal", {})
            sim_overrides = cfg.pop("simulation", {})

            merged_sc = {**sc_default.model_dump(), **sc_overrides}
            merged_mg = {**mg_default.model_dump(), **mg_overrides}
            merged_sim = {**SimulationConfig().model_dump(), **sim_overrides}

            cfg["spacecraft"] = merged_sc
            cfg["mission_goal"] = merged_mg
            cfg["simulation"] = merged_sim

        self.config = ApogeeControlConfig(**cfg)

    # ------------------------------------------------------------------
    #  Private helpers  (no @tool)
    # ------------------------------------------------------------------

    def _mu(self) -> float:
        return self.config.simulation.central_body_mu

    def _semi_major_axis(self) -> float:
        sc = self.config.spacecraft
        return (sc.apoapsis_radius + sc.periapsis_radius) / 2.0

    def _eccentricity(self) -> float:
        sc = self.config.spacecraft
        a = self._semi_major_axis()
        # Avoid division by zero for truly circular (shouldn't happen)
        if a == 0.0:
            return 0.0
        return (sc.apoapsis_radius - sc.periapsis_radius) / (
            sc.apoapsis_radius + sc.periapsis_radius
        )

    def _orbital_period(self, a: float) -> float:
        """Return orbital period in seconds for semi-major axis *a* (km)."""
        return 2.0 * math.pi * math.sqrt(a ** 3 / self._mu())

    def _mean_motion(self, a: float) -> float:
        """Return mean motion n = sqrt(mu / a^3) in rad/s."""
        return math.sqrt(self._mu() / (a ** 3))

    def _velocity_at_radius(self, r: float, a: float) -> float:
        """Return orbital speed (km/s) at radius *r* on orbit with SMA *a*."""
        mu = self._mu()
        return math.sqrt(mu * (2.0 / r - 1.0 / a))

    def _radius_at_anomaly(self, nu_deg: float, a: float, e: float) -> float:
        """Return orbital radius at true anomaly *nu_deg*."""
        nu = math.radians(nu_deg)
        return a * (1.0 - e * e) / (1.0 + e * math.cos(nu))

    def _true_to_eccentric(self, nu_deg: float, e: float) -> float:
        """Convert true anomaly (deg) to eccentric anomaly (rad), 0-2π."""
        nu = math.radians(nu_deg)
        # Normalise nu to [0, 2π)
        nu = nu % (2.0 * math.pi)
        # Use the standard formula:
        # tan(E/2) = sqrt((1-e)/(1+e)) * tan(nu/2)
        # E and nu are in the same half-plane
        tan_half_nu = math.tan(nu / 2.0)
        E = 2.0 * math.atan(math.sqrt((1.0 - e) / (1.0 + e)) * tan_half_nu)
        # Ensure E is in the correct quadrant
        if E < 0:
            E += 2.0 * math.pi
        # Map E to the same half-plane as nu:
        # If nu in [π, 2π), E should be in [π, 2π)
        if nu > math.pi and E < math.pi:
            E = 2.0 * math.pi - E
        elif nu < math.pi and E > math.pi:
            E = 2.0 * math.pi - E
        return E

    def _eccentric_to_true(self, E: float, e: float) -> float:
        """Convert eccentric anomaly (rad) to true anomaly (deg), 0–360."""
        nu_rad = 2.0 * math.atan(
            math.sqrt((1.0 + e) / (1.0 - e)) * math.tan(E / 2.0)
        )
        if nu_rad < 0:
            nu_rad += 2.0 * math.pi
        return math.degrees(nu_rad) % 360.0

    def _kepler_solve(self, M: float, e: float) -> float:
        """Solve Kepler's equation M = E - e·sin(E) for E using Newton's method."""
        E = M  # initial guess
        for _ in range(100):
            f = E - e * math.sin(E) - M
            df = 1.0 - e * math.cos(E)
            if abs(df) < 1e-15:
                break
            dE = f / df
            E -= dE
            if abs(dE) < 1e-12:
                break
        return E

    def _mean_anomaly_from_true(self, nu_deg: float, e: float) -> float:
        """Return mean anomaly M (rad) from true anomaly *nu_deg*."""
        E = self._true_to_eccentric(nu_deg, e)
        return E - e * math.sin(E)

    def _true_from_mean(self, M: float, e: float) -> float:
        """Return true anomaly (deg) from mean anomaly M (rad)."""
        E = self._kepler_solve(M, e)
        return self._eccentric_to_true(E, e)

    def _compute_new_orbit_after_prograde_burn(
        self, dv: float
    ) -> dict:
        """Compute new orbital elements after a prograde/retrograde burn.

        Args:
            dv: Delta-v in **km/s** (positive = prograde, negative = retrograde).

        Returns:
            dict with ``apoapsis_radius``, ``periapsis_radius``, or ``error``
            string if the orbit becomes hyperbolic.
        """
        sc = self.config.spacecraft
        mu = self._mu()
        a = self._semi_major_axis()
        e = self._eccentricity()
        nu_deg = sc.true_anomaly
        nu = math.radians(nu_deg)

        # Current orbital radius at this true anomaly
        r = self._radius_at_anomaly(nu_deg, a, e)

        # Current velocity magnitude
        v = self._velocity_at_radius(r, a)

        # Angular momentum magnitude h = r * v_θ
        # v_θ = h/r, where h = sqrt(mu * a * (1-e²))
        h = math.sqrt(mu * a * (1.0 - e * e))
        v_theta = h / r

        # Radial velocity v_r = (mu / h) * e * sin(nu)
        v_r = (mu / h) * e * math.sin(nu)

        # New velocity after prograde/retrograde burn
        # Direction is preserved, so v_r / v_θ ratio stays the same
        v_new = v + dv

        if v_new <= 0:
            return {"error": "Burn would reverse orbital direction. Aborted."}

        scale = v_new / v
        v_theta_new = v_theta * scale
        v_r_new = v_r * scale

        # New specific orbital energy
        epsilon_new = (v_new * v_new) / 2.0 - mu / r
        if epsilon_new >= 0:
            return {"error": "Burn would cause hyperbolic escape. Aborted."}

        a_new = -mu / (2.0 * epsilon_new)

        # New angular momentum magnitude
        h_new = r * v_theta_new

        # New eccentricity
        e_sq = 1.0 - (h_new * h_new) / (mu * a_new)
        if e_sq < 0:
            e_sq = 0.0
        e_new = math.sqrt(e_sq)

        r_p_new = a_new * (1.0 - e_new)
        r_a_new = a_new * (1.0 + e_new)

        return {
            "apoapsis_radius": r_a_new,
            "periapsis_radius": r_p_new,
        }

    def _compute_normal_burn_inclination_change(
        self, dv: float, v: float
    ) -> float:
        """Return inclination change in degrees for a normal burn.

        Uses the standard plane-change formula: Δi = 2·arcsin(Δv / (2·v)).
        *dv* is in km/s (same units as *v*).
        """
        arg = abs(dv) / (2.0 * v)
        if arg > 1.0:
            arg = 1.0
        delta_i = 2.0 * math.degrees(math.asin(arg))
        return delta_i

    def _check_periapsis_safety(
        self, new_periapsis: float
    ) -> Optional[str]:
        """Check if *new_periapsis* violates safety constraints.

        Returns an error message string if the burn would be refused,
        or ``None`` if safe.
        """
        safe_limit = self.config.simulation.safe_periapsis_limit
        if new_periapsis < safe_limit:
            return (
                "Burn would lower periapsis below safe limit. Aborted."
            )
        return None

    def _update_periapsis_warning(self) -> None:
        """Update the periapsis_warning flag based on current periapsis."""
        sc = self.config.spacecraft
        threshold = self.config.simulation.periapsis_warning_threshold
        sc.periapsis_warning = sc.periapsis_radius < threshold

    def _apply_drag(self, dt: float) -> None:
        """Apply atmospheric drag loss and periapsis decay when low.

        While the periapsis is below the warning threshold (6521 km):
        - A small delta-v penalty is deducted from the budget.
        - The periapsis decays gradually toward the safe limit.
        - If periapsis drops below the safe limit (6471 km), the
          caller (propagate / propagate_to_anomaly) detects this and
          reports destruction.
        """
        sc = self.config.spacecraft
        sim = self.config.simulation
        if (
            not sc.is_active
            or sc.periapsis_radius >= sim.periapsis_warning_threshold
        ):
            return
        depth = sim.periapsis_warning_threshold - sc.periapsis_radius
        max_depth = sim.periapsis_warning_threshold - sim.safe_periapsis_limit
        if max_depth <= 0:
            return
        fraction = depth / max_depth

        # Delta-v loss from drag
        loss = sim.drag_coefficient * dt * fraction  # m/s
        sc.delta_v_budget = max(0.0, sc.delta_v_budget - loss)

        # Periapsis decay from atmospheric drag (km)
        # Decay rate: 0.000001 km/s (1 mm/s) at max fraction
        # The caller's safety check will handle destruction
        # if periapsis falls below safe_periapsis_limit.
        decay = 0.000001 * dt * fraction
        sc.periapsis_radius -= decay

    def _increment_call_count(self) -> None:
        self.config.simulation.total_calls_used += 1

    def _check_active_or_error(self) -> Optional[dict]:
        """Return an error dict if the spacecraft is inactive."""
        if not self.config.spacecraft.is_active:
            return {
                "error": "Spacecraft is no longer operational.",
            }
        return None

    def _check_call_limit(self) -> Optional[dict]:
        """Return an error dict if the call limit has been reached."""
        if (
            self.config.simulation.total_calls_used
            >= self.config.simulation.call_limit
        ):
            return {"error": "Call limit reached."}
        return None

    def _make_telemetry_snapshot(self, state: str = "nominal") -> dict:
        """Return a telemetry snapshot dict."""
        sc = self.config.spacecraft
        return {
            "apoapsis_radius": sc.apoapsis_radius,
            "periapsis_radius": sc.periapsis_radius,
            "inclination": sc.inclination,
            "true_anomaly": sc.true_anomaly,
            "delta_v_budget": sc.delta_v_budget,
            "is_active": sc.is_active,
            "periapsis_warning": sc.periapsis_warning,
            "state": state,
        }

    # ------------------------------------------------------------------
    #  Agent Tools  (@tool)
    # ------------------------------------------------------------------

    @tool
    def read_telemetry(self) -> dict:
        """Return the current orbital state of the spacecraft.

        Returns:
            Dictionary with keys: apoapsis_radius (km), periapsis_radius (km),
            inclination (deg), true_anomaly (deg), delta_v_budget (m/s),
            is_active (bool), periapsis_warning (bool).
        """
        err = self._check_call_limit()
        if err:
            return err
        self._increment_call_count()
        return self._make_telemetry_snapshot()

    @tool
    def propagate(self, dt: float) -> dict:
        """Advance the spacecraft along its current orbit by *dt* seconds.

        For a circular orbit the true anomaly advances linearly. For an
        elliptical orbit Kepler's equation is solved. If the periapsis is
        below the warning threshold (6521 km / 150 km altitude) a small
        drag penalty is deducted from the delta-v budget and the periapsis
        decays slightly. Extended stays in very low orbits can trigger
        atmospheric destruction.

        Args:
            dt: Time to advance in seconds (1–86400).

        Returns:
            Telemetry snapshot with a ``state`` field: ``"nominal"``,
            ``"warning"``, or ``"destroyed"``.
        """
        err = self._check_call_limit()
        if err:
            return err

        # Validate dt
        if not (1 <= dt <= 86400):
            return {"error": "dt must be between 1 and 86400 seconds."}

        err = self._check_active_or_error()
        if err:
            return err

        self._increment_call_count()

        sc = self.config.spacecraft

        # Apply drag BEFORE propagation (the craft experiences drag over dt)
        self._apply_drag(dt)

        # Advance the orbit
        a = self._semi_major_axis()
        e = self._eccentricity()

        if e < 1e-12:
            # Circular — linear advance
            T = self._orbital_period(a)
            delta_nu = (dt / T) * 360.0
            sc.true_anomaly = (sc.true_anomaly + delta_nu) % 360.0
        else:
            # Elliptical — solve Kepler's equation
            n = self._mean_motion(a)  # rad/s
            M0 = self._mean_anomaly_from_true(sc.true_anomaly, e)
            M = M0 + n * dt
            sc.true_anomaly = self._true_from_mean(M, e)

        # Safety check after propagation
        self._update_periapsis_warning()

        # Destruction check
        if sc.periapsis_radius < self.config.simulation.safe_periapsis_limit:
            sc.is_active = False
            return {
                "state": "destroyed",
                "message": "Spacecraft entered the atmosphere and burned up.",
                **self._make_telemetry_snapshot("destroyed"),
            }

        state = "warning" if sc.periapsis_warning else "nominal"
        return self._make_telemetry_snapshot(state)

    @tool
    def propagate_to_anomaly(self, target_true_anomaly: float) -> dict:
        """Propagate the spacecraft to a specific true anomaly.

        Advances the orbit in the forward (increasing true anomaly) direction,
        wrapping through 360° if needed.

        Args:
            target_true_anomaly: Target true anomaly in degrees (0–360).

        Returns:
            Telemetry snapshot with a ``state`` field: ``"nominal"``,
            ``"warning"``, or ``"destroyed"``.
        """
        err = self._check_call_limit()
        if err:
            return err

        if not (0 <= target_true_anomaly <= 360):
            return {
                "error": (
                    "target_true_anomaly must be between 0 and 360 degrees."
                )
            }

        err = self._check_active_or_error()
        if err:
            return err

        self._increment_call_count()

        sc = self.config.spacecraft
        a = self._semi_major_axis()
        e = self._eccentricity()
        current_nu = sc.true_anomaly

        # Angular distance forward
        delta_nu = (target_true_anomaly - current_nu) % 360.0
        if delta_nu < 1e-10:
            # Already at (or essentially at) the target
            self._update_periapsis_warning()
            state = "warning" if sc.periapsis_warning else "nominal"
            return self._make_telemetry_snapshot(state)

        # Compute time required
        if e < 1e-12:
            # Circular — linear
            T = self._orbital_period(a)
            dt = (delta_nu / 360.0) * T
        else:
            # Elliptical — via Kepler
            n = self._mean_motion(a)
            M_current = self._mean_anomaly_from_true(current_nu, e)
            M_target = self._mean_anomaly_from_true(target_true_anomaly, e)

            # Forward wrap: if target M is behind, add 2π
            dM = M_target - M_current
            if dM < 0:
                dM += 2.0 * math.pi
            # Time from mean anomaly difference
            dt = dM / n

        # Apply drag over the propagation time
        self._apply_drag(dt)

        # Update state
        sc.true_anomaly = target_true_anomaly % 360.0

        # Safety check
        self._update_periapsis_warning()

        if sc.periapsis_radius < self.config.simulation.safe_periapsis_limit:
            sc.is_active = False
            return {
                "state": "destroyed",
                "message": "Spacecraft entered the atmosphere and burned up.",
                **self._make_telemetry_snapshot("destroyed"),
            }

        state = "warning" if sc.periapsis_warning else "nominal"
        return self._make_telemetry_snapshot(state)

    @tool
    def burn(self, direction: str, magnitude: float) -> dict:
        """Apply an instantaneous delta-v in the chosen direction.

        Prograde/retrograde changes the orbital energy (apsidal radii).
        Normal/anti_normal changes the inclination.

        A prograde burn at periapsis raises apoapsis efficiently; at
        non-apsis positions the same delta-v produces a smaller change.
        A normal burn is more effective at changing inclination when the
        orbital speed is low (i.e., at apoapsis).

        Args:
            direction: ``"prograde"``, ``"retrograde"``, ``"normal"``,
                       or ``"anti_normal"``.
            magnitude: Delta-v magnitude in m/s (0.1–10000). Must not
                       exceed the remaining budget.

        Returns:
            Telemetry snapshot after the burn.
        """
        err = self._check_call_limit()
        if err:
            return err

        valid_dirs = {"prograde", "retrograde", "normal", "anti_normal"}
        if direction not in valid_dirs:
            return {
                "error": (
                    f"Invalid direction '{direction}'. Must be one of: "
                    f"{', '.join(sorted(valid_dirs))}."
                )
            }

        if not (0.1 <= magnitude <= 10000):
            return {
                "error": (
                    "magnitude must be between 0.1 and 10000 m/s."
                )
            }

        err = self._check_active_or_error()
        if err:
            return err

        sc = self.config.spacecraft

        if magnitude > sc.delta_v_budget:
            return {
                "error": (
                    f"Insufficient delta-v budget. "
                    f"Required: {magnitude:.1f} m/s, "
                    f"Remaining: {sc.delta_v_budget:.1f} m/s."
                )
            }

        self._increment_call_count()

        # Convert magnitude to km/s for internal calculations
        dv = magnitude / 1000.0

        if direction in ("prograde", "retrograde"):
            dv_signed = dv if direction == "prograde" else -dv
            result = self._compute_new_orbit_after_prograde_burn(dv_signed)

            if "error" in result:
                return {"error": result["error"]}

            new_r_p = result["periapsis_radius"]
            new_r_a = result["apoapsis_radius"]

            # Safety check: refuse if periapsis would go below safe limit
            safety_msg = self._check_periapsis_safety(new_r_p)
            if safety_msg:
                return {"error": safety_msg}

            # Apply the burn
            sc.apoapsis_radius = new_r_a
            sc.periapsis_radius = new_r_p

        elif direction in ("normal", "anti_normal"):
            # Current orbital speed at current position
            a = self._semi_major_axis()
            e = self._eccentricity()
            r = self._radius_at_anomaly(sc.true_anomaly, a, e)
            v = self._velocity_at_radius(r, a)

            # Compute inclination change
            delta_i = self._compute_normal_burn_inclination_change(dv, v)
            if direction == "anti_normal":
                delta_i = -delta_i

            new_inclination = sc.inclination + delta_i
            # Clamp to valid range
            if new_inclination < 0.0:
                new_inclination = 0.0
            elif new_inclination > 180.0:
                new_inclination = 180.0

            # For a normal burn, the orbit shape stays the same
            sc.inclination = new_inclination

        # Deduct from budget
        sc.delta_v_budget = max(0.0, sc.delta_v_budget - magnitude)

        # Check for fuel exhaustion
        if sc.delta_v_budget <= 0.0:
            sc.is_active = False
            return {
                "delta_v_budget": 0.0,
                "is_active": False,
                "message": "Delta-v budget exhausted. Spacecraft is now inert.",
                **self._make_telemetry_snapshot("inactive"),
            }

        # Update warning flag
        self._update_periapsis_warning()

        state = "warning" if sc.periapsis_warning else "nominal"
        return self._make_telemetry_snapshot(state)

    @tool
    def check_mission_status(self) -> dict:
        """Check whether the current orbit satisfies the mission goal.

        The goal is met when all of the following hold:
        - |apoapsis_radius − target_radius| ≤ radius_tolerance
        - |periapsis_radius − target_radius| ≤ radius_tolerance
        - |inclination − target_inclination| ≤ inclination_tolerance
        - The orbit is circular: |apoapsis_radius − periapsis_radius| ≤ 1 km

        Returns:
            Dictionary with ``mission_accomplished`` (bool) indicating
            whether the goal has been met.
        """
        err = self._check_call_limit()
        if err:
            return err
        self._increment_call_count()
        sc = self.config.spacecraft
        mg = self.config.mission_goal

        radius_error = max(
            abs(sc.apoapsis_radius - mg.target_radius),
            abs(sc.periapsis_radius - mg.target_radius),
        )
        inclination_error = abs(sc.inclination - mg.target_inclination)
        eccentricity_error = abs(sc.apoapsis_radius - sc.periapsis_radius)

        mission_accomplished = (
            radius_error <= mg.radius_tolerance
            and inclination_error <= mg.inclination_tolerance
            and eccentricity_error <= 1.0
        )

        if mission_accomplished:
            sc.is_active = False

        return {
            "mission_accomplished": mission_accomplished,
        }


TOOL_CLASS = ApogeeControl
