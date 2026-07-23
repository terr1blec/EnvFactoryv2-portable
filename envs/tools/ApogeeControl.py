"""ApogeeControl — Orbital mechanics simulation environment.

A spacecraft in Earth orbit must reach a target orbit (radius, inclination)
within a fixed delta-v budget. Tools expose raw telemetry; the agent must
discover the position-dependent efficiency of burns.
"""

from __future__ import annotations

import math
from typing import Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ═══════════════════════════════════════════════════════════════════
# Database Schema – Pydantic v2 models
# ═══════════════════════════════════════════════════════════════════


class Spacecraft(BaseModel):
    """The single vehicle the agent controls."""

    apoapsis_radius: float = Field(
        default=6708.0,
        ge=6371.0,
        description="Radius of the farthest point from Earth centre (km). "
        "For a circular orbit equals periapsis_radius.",
    )
    periapsis_radius: float = Field(
        default=6708.0,
        ge=6471.0,
        description="Radius of the closest point to Earth centre (km). "
        "Must stay above safe_periapsis_limit (6471 km).",
    )
    inclination: float = Field(
        default=28.5,
        ge=0.0,
        le=180.0,
        description="Angle between the orbital plane and Earth's equatorial plane (deg).",
    )
    true_anomaly: float = Field(
        default=0.0,
        ge=0.0,
        le=360.0,
        description="Angular position along the orbit from periapsis (deg).",
    )
    delta_v_budget: float = Field(
        default=1160.0,
        ge=0.0,
        description="Remaining change-in-velocity budget (m/s). "
        "Decremented by each burn. Episode fails at 0.",
    )
    is_active: bool = Field(
        default=True,
        description="False when destroyed, budget exhausted, or mission accomplished.",
    )
    periapsis_warning: bool = Field(
        default=False,
        description="True when periapsis_radius < periapsis_warning_threshold (6521 km).",
    )


class MissionGoal(BaseModel):
    """The target orbit the agent must achieve."""

    target_radius: float = Field(
        default=8000.0,
        ge=6471.0,
        description="Desired orbital radius for the final circular orbit (km).",
    )
    target_inclination: float = Field(
        default=28.5,
        ge=0.0,
        le=180.0,
        description="Desired inclination for the final orbit (deg).",
    )
    radius_tolerance: float = Field(
        default=5.0,
        gt=0.0,
        description="Max allowed deviation of both apsides from target_radius (km).",
    )
    inclination_tolerance: float = Field(
        default=0.5,
        gt=0.0,
        description="Max allowed deviation of inclination from target_inclination (deg).",
    )


class SimulationConfig(BaseModel):
    """Per-episode simulation parameters."""

    central_body_mu: float = Field(
        default=3.986e5,
        gt=0.0,
        description="Standard gravitational parameter for Earth (km³/s²).",
    )
    earth_radius: float = Field(
        default=6371.0,
        gt=0.0,
        description="Earth equatorial radius (km).",
    )
    safe_periapsis_limit: float = Field(
        default=6471.0,
        ge=6371.0,
        description="Periapsis radius below which the spacecraft is destroyed (km). "
        "Corresponds to 100 km altitude.",
    )
    periapsis_warning_threshold: float = Field(
        default=6521.0,
        ge=6371.0,
        description="Periapsis radius below which periapsis_warning is set (km). "
        "Corresponds to 150 km altitude.",
    )
    total_calls_used: int = Field(
        default=0,
        ge=0,
        description="Cumulative tool calls made this episode.",
    )
    call_limit: int = Field(
        default=200,
        gt=0,
        description="Maximum tool calls before episode times out.",
    )


class ApogeeControlConfig(BaseModel):
    """Top-level scenario model holding the complete environment state."""

    spacecraft: Spacecraft = Field(
        default_factory=Spacecraft,
        description="The spacecraft state.",
    )
    mission_goal: MissionGoal = Field(
        default_factory=MissionGoal,
        description="The target orbit.",
    )
    sim: SimulationConfig = Field(
        default_factory=SimulationConfig,
        description="Simulation parameters.",
    )


DATABASE_SCHEMA = [Spacecraft, MissionGoal, SimulationConfig, ApogeeControlConfig]


# ═══════════════════════════════════════════════════════════════════
# Orbital mechanics helpers  (pure functions)
# ═══════════════════════════════════════════════════════════════════

def _semi_major_axis(rp: float, ra: float) -> float:
    return (rp + ra) / 2.0


def _eccentricity(rp: float, ra: float) -> float:
    return (ra - rp) / (ra + rp)


def _velocity_at_radius(r: float, a: float, mu: float) -> float:
    """Vis-viva: v = sqrt(mu * (2/r - 1/a))."""
    return math.sqrt(mu * (2.0 / r - 1.0 / a))


def _radius_at_anomaly(a: float, e: float, nu: float) -> float:
    """Orbit radius at a given true anomaly (radians)."""
    return a * (1.0 - e * e) / (1.0 + e * math.cos(nu))


def _mean_motion(a: float, mu: float) -> float:
    """Mean motion n = sqrt(mu / a^3) (rad/s)."""
    return math.sqrt(mu / (a * a * a))


def _true_to_eccentric_anomaly(nu: float, e: float) -> float:
    """Convert true anomaly (rad) to eccentric anomaly (rad)."""
    if e < 1e-12:
        return nu
    return 2.0 * math.atan2(
        math.sqrt(1.0 - e) * math.sin(nu / 2.0),
        math.sqrt(1.0 + e) * math.cos(nu / 2.0),
    )


def _eccentric_to_true_anomaly(E: float, e: float) -> float:
    """Convert eccentric anomaly (rad) to true anomaly (rad)."""
    if e < 1e-12:
        return E
    return 2.0 * math.atan2(
        math.sqrt(1.0 + e) * math.sin(E / 2.0),
        math.sqrt(1.0 - e) * math.cos(E / 2.0),
    )


def _kepler_solve(M: float, e: float, tol: float = 1e-10, max_iter: int = 100) -> float:
    """Solve Kepler's equation M = E - e*sin(E) for E (all in rad). Newton's method."""
    E = M if e < 0.8 else math.pi
    for _ in range(max_iter):
        dE = (E - e * math.sin(E) - M) / (1.0 - e * math.cos(E))
        E -= dE
        if abs(dE) < tol:
            break
    return E


def _compute_apsides(a: float, e: float) -> Tuple[float, float]:
    """Return (periapsis_radius, apoapsis_radius)."""
    rp = a * (1.0 - e)
    ra = a * (1.0 + e)
    return rp, ra


def _velocity_components(
    a: float, e: float, nu: float, mu: float
) -> Tuple[float, float]:
    """Radial and transverse velocity components at true anomaly nu (rad).

    Returns (v_r, v_theta) in km/s.
    """
    h = math.sqrt(mu * a * (1.0 - e * e))  # specific angular momentum
    v_r = (mu / h) * e * math.sin(nu)
    v_theta = (mu / h) * (1.0 + e * math.cos(nu))
    return v_r, v_theta


def _from_velocity_components(
    r: float, v_r: float, v_theta: float, mu: float
) -> Tuple[float, float]:
    """Compute (a, e) from radius and velocity components at a known point.

    Returns (semi-major_axis, eccentricity).  If the orbit is parabolic
    (epsilon=0) returns a large positive a and e≈1.
    """
    v_sq = v_r * v_r + v_theta * v_theta
    epsilon = v_sq / 2.0 - mu / r  # specific orbital energy
    if abs(epsilon) < 1e-15:
        # Parabolic — return a large a and e just under 1
        return 1e12, 0.9999999999
    a = -mu / (2.0 * epsilon)
    h = r * v_theta
    e_sq = 1.0 - (h * h) / (mu * a)
    if e_sq < 0:
        e_sq = 0.0
    e = math.sqrt(e_sq)
    return a, e


# ═══════════════════════════════════════════════════════════════════
# Environment Class
# ═══════════════════════════════════════════════════════════════════


class ApogeeControl:
    """Orbital mechanics simulation of a spacecraft around Earth.

    The agent must achieve a target orbit (radius, inclination) within a
    fixed delta-v budget by executing burns and orbital manoeuvres.
    """

    def __init__(self, config: dict):
        self.config = ApogeeControlConfig(**config)
        self._mu = self.config.sim.central_body_mu

    # ── helpers ──────────────────────────────────────────────────

    def _inc_call(self) -> None:
        self.config.sim.total_calls_used += 1

    def _check_call_limit(self) -> bool:
        """Return True if call limit exceeded (deactivate)."""
        if self.config.sim.total_calls_used > self.config.sim.call_limit:
            sc = self.config.spacecraft
            if sc.is_active:
                sc.is_active = False
            return True
        return False

    def _update_warning(self) -> None:
        sc = self.config.spacecraft
        sc.periapsis_warning = (
            sc.periapsis_radius < self.config.sim.periapsis_warning_threshold
        )

    def _check_safety(self) -> Optional[dict]:
        """Check periapsis safety after an orbit change.

        Returns a destruction dict if the spacecraft is destroyed, else None.
        """
        sc = self.config.spacecraft
        if sc.periapsis_radius < self.config.sim.safe_periapsis_limit:
            sc.is_active = False
            return {
                "state": "destroyed",
                "message": "Periapsis too low — spacecraft entered the atmosphere and burned up.",
            }
        self._update_warning()
        return None

    def _telemetry_dict(self, state: str = "nominal") -> dict:
        sc = self.config.spacecraft
        return {
            "apoapsis_radius": round(sc.apoapsis_radius, 4),
            "periapsis_radius": round(sc.periapsis_radius, 4),
            "inclination": round(sc.inclination, 4),
            "true_anomaly": round(sc.true_anomaly, 4),
            "delta_v_budget": round(sc.delta_v_budget, 4),
            "is_active": sc.is_active,
            "periapsis_warning": sc.periapsis_warning,
            "state": state,
        }

    def _propagate_by_time(self, dt: float) -> dict:
        """Core propagation logic — advance true anomaly by dt seconds."""
        sc = self.config.spacecraft
        mu = self._mu
        rp = sc.periapsis_radius
        ra = sc.apoapsis_radius
        a = _semi_major_axis(rp, ra)
        e = _eccentricity(rp, ra)
        nu_deg = sc.true_anomaly
        nu = math.radians(nu_deg)

        if e < 1e-12:
            # Circular orbit — linear advance
            n = _mean_motion(a, mu)  # rad/s
            nu_new = nu + n * dt
        else:
            # Elliptical — Kepler's equation
            E0 = _true_to_eccentric_anomaly(nu, e)
            M0 = E0 - e * math.sin(E0)
            n = _mean_motion(a, mu)
            M = M0 + n * dt
            E = _kepler_solve(M, e)
            nu_new = _eccentric_to_true_anomaly(E, e)

        # Wrap to [0, 2π)
        nu_new = nu_new % (2.0 * math.pi)
        sc.true_anomaly = math.degrees(nu_new)

        # Safety checks
        destruction = self._check_safety()
        if destruction:
            return self._telemetry_dict("destroyed") | destruction

        if sc.periapsis_warning:
            return self._telemetry_dict("warning")
        return self._telemetry_dict("nominal")

    # ── tools ─────────────────────────────────────────────────────

    @tool
    def read_telemetry(self) -> dict:
        """Return current spacecraft telemetry.

        Returns:
            Dictionary with apoapsis_radius, periapsis_radius, inclination,
            true_anomaly, delta_v_budget, is_active, periapsis_warning.
            Always succeeds, no side effects.
        """
        self._inc_call()
        if self._check_call_limit():
            return self._telemetry_dict("destroyed") | {"message": "Call limit exceeded."}
        sc = self.config.spacecraft
        return self._telemetry_dict(
            "destroyed" if not sc.is_active
            else "warning" if sc.periapsis_warning
            else "nominal"
        )

    @tool
    def propagate(self, dt: int) -> dict:
        """Advance the spacecraft along its current orbit by dt seconds.

        Args:
            dt: Time to propagate (seconds, 1–86400).

        Returns:
            Telemetry dict with state field ("nominal", "warning", or
            "destroyed").  If the spacecraft is destroyed the dict also
            contains a 'message' field.
        """
        sc = self.config.spacecraft
        if not sc.is_active:
            return {
                **self._telemetry_dict("destroyed"),
                "message": "Spacecraft is no longer operational.",
            }

        if not (1 <= dt <= 86400):
            return {"error": "dt must be between 1 and 86400 seconds."}

        self._inc_call()
        if self._check_call_limit():
            return self._telemetry_dict("destroyed") | {"message": "Call limit exceeded."}

        return self._propagate_by_time(float(dt))

    @tool
    def propagate_to_anomaly(self, target_true_anomaly: float) -> dict:
        """Propagate forward to a specific true anomaly.

        Args:
            target_true_anomaly: True anomaly to reach (degrees, 0–360).

        Returns:
            Telemetry dict with state field.
        """
        sc = self.config.spacecraft
        if not sc.is_active:
            return {
                **self._telemetry_dict("destroyed"),
                "message": "Spacecraft is no longer operational.",
            }

        if not (0.0 <= target_true_anomaly <= 360.0):
            return {"error": "target_true_anomaly must be between 0 and 360 degrees."}

        self._inc_call()
        if self._check_call_limit():
            return self._telemetry_dict("destroyed") | {"message": "Call limit exceeded."}

        mu = self._mu
        rp = sc.periapsis_radius
        ra = sc.apoapsis_radius
        a = _semi_major_axis(rp, ra)
        e = _eccentricity(rp, ra)
        nu_current = math.radians(sc.true_anomaly)
        nu_target = math.radians(target_true_anomaly)

        # Angular distance forward (wrapping through 360°)
        delta_nu = (nu_target - nu_current) % (2.0 * math.pi)

        if e < 1e-12:
            # Circular — time = delta_nu / n
            n = _mean_motion(a, mu)
            dt = delta_nu / n
        else:
            # Elliptical — Kepler
            E_current = _true_to_eccentric_anomaly(nu_current, e)
            M_current = E_current - e * math.sin(E_current)

            E_target = _true_to_eccentric_anomaly(nu_target, e)
            M_target = E_target - e * math.sin(E_target)

            # Forward mean-motion difference (wrap)
            dM = (M_target - M_current) % (2.0 * math.pi)
            n = _mean_motion(a, mu)
            dt = dM / n

        # Advance by dt
        return self._propagate_by_time(dt)

    @tool
    def burn(self, direction: str, magnitude: float) -> dict:
        """Apply an instantaneous delta-v in a chosen direction.

        Args:
            direction: One of "prograde", "retrograde", "normal",
                       "anti_normal".
            magnitude: Delta-v magnitude (m/s, 0.1–10000).

        Returns:
            Telemetry dict after the burn.  If the burn is refused the
            dict contains an 'error' field and state is unchanged.
        """
        sc = self.config.spacecraft
        if not sc.is_active:
            return {
                **self._telemetry_dict("destroyed"),
                "message": "Spacecraft is no longer operational.",
            }

        valid_directions = {"prograde", "retrograde", "normal", "anti_normal"}
        if direction not in valid_directions:
            return {"error": f"Invalid direction '{direction}'. "
                    f"Must be one of {sorted(valid_directions)}."}

        if not (0.1 <= magnitude <= 10000.0):
            return {"error": "magnitude must be between 0.1 and 10000 m/s."}

        if magnitude > sc.delta_v_budget:
            return {"error": f"Insufficient delta-v budget. "
                    f"Remaining: {sc.delta_v_budget:.1f} m/s, "
                    f"required: {magnitude:.1f} m/s."}

        self._inc_call()
        if self._check_call_limit():
            return self._telemetry_dict("destroyed") | {"message": "Call limit exceeded."}

        mu = self._mu
        rp = sc.periapsis_radius
        ra = sc.apoapsis_radius
        a = _semi_major_axis(rp, ra)
        e = _eccentricity(rp, ra)
        nu = math.radians(sc.true_anomaly)
        r = _radius_at_anomaly(a, e, nu)

        dv = magnitude / 1000.0  # convert m/s → km/s

        # Get current velocity components
        v_r, v_theta = _velocity_components(a, e, nu, mu)
        v = math.sqrt(v_r * v_r + v_theta * v_theta)

        if direction in ("prograde", "retrograde"):
            # Burn along the velocity vector
            sign = 1.0 if direction == "prograde" else -1.0
            # Unit vector along velocity
            if v > 1e-12:
                u_r = v_r / v
                u_t = v_theta / v
            else:
                u_r, u_t = 0.0, 1.0

            dv_r = sign * dv * u_r
            dv_t = sign * dv * u_t

            v_r_new = v_r + dv_r
            v_theta_new = v_theta + dv_t

            a_new, e_new = _from_velocity_components(r, v_r_new, v_theta_new, mu)
            if a_new <= 0 or e_new >= 1.0:
                return {"error": "Burn would make the orbit unbound (parabolic/hyperbolic). Aborted."}
            rp_new, ra_new = _compute_apsides(a_new, e_new)

        else:  # normal or anti_normal
            # Plane change: Δi = 2*arcsin(Δv / (2*v))  if v > 0
            # The new velocity magnitude changes because we add a normal component
            if v < 1e-12:
                return {"error": "Cannot perform plane change at zero velocity."}

            sign = 1.0 if direction == "normal" else -1.0

            # Add dv in the normal direction (perpendicular to orbital plane)
            # New velocity magnitude
            # Inclination change from adding dv normal to the orbital plane.
            # The new 3D velocity is (v_r, v_theta, dv); the angle between
            # the old in-plane velocity and the new velocity is arctan(dv/v).
            delta_i = math.atan2(dv, v)
            i_new = sc.inclination + sign * math.degrees(delta_i)
            # Clamp to [0, 180]
            i_new = max(0.0, min(180.0, i_new))

            # The velocity gains a normal component dv, changing the total
            # specific orbital energy and the angular momentum magnitude.
            h_new = r * math.sqrt(v_theta * v_theta + dv * dv)
            v_sq_new = v_r * v_r + v_theta * v_theta + dv * dv
            epsilon = v_sq_new / 2.0 - mu / r
            a_new = -mu / (2.0 * epsilon)
            e_sq = 1.0 - (h_new * h_new) / (mu * a_new)
            if e_sq < 0:
                e_sq = 0.0
            e_new = math.sqrt(e_sq)
            if a_new <= 0 or e_new >= 1.0:
                return {"error": "Burn would make the orbit unbound (parabolic/hyperbolic). Aborted."}
            rp_new, ra_new = _compute_apsides(a_new, e_new)

        # ~~ Safety check: refuse if periapsis would drop below limit ~~
        if rp_new < self.config.sim.safe_periapsis_limit:
            return {
                "error": "Burn would lower periapsis below safe limit. Aborted.",
            }

        # Apply the burn
        sc.delta_v_budget -= magnitude
        if sc.delta_v_budget <= 1e-9:
            sc.delta_v_budget = 0.0
            sc.is_active = False

        sc.periapsis_radius = rp_new
        sc.apoapsis_radius = ra_new
        if direction in ("normal", "anti_normal"):
            sc.inclination = i_new

        # True anomaly stays the same (instantaneous burn at this position)
        self._update_warning()

        if not sc.is_active and sc.delta_v_budget <= 0:
            return self._telemetry_dict("destroyed") | {
                "message": "Delta-v budget exhausted."
            }

        state = "warning" if sc.periapsis_warning else "nominal"
        return self._telemetry_dict(state)

    @tool
    def check_mission_status(self) -> dict:
        """Check whether the current orbit meets the mission goal.

        The orbit must be circular (|apoapsis - periapsis| ≤ 1 km) and
        both apsides must be within radius_tolerance of target_radius,
        and inclination within inclination_tolerance.

        Returns:
            Dictionary with mission_accomplished (bool), radius_error,
            inclination_error, eccentricity_error. No side effects.
        """
        self._inc_call()
        if self._check_call_limit():
            return {
                "mission_accomplished": False,
                "radius_error": -1.0,
                "inclination_error": -1.0,
                "eccentricity_error": -1.0,
                "message": "Call limit exceeded.",
            }

        sc = self.config.spacecraft
        goal = self.config.mission_goal

        if not sc.is_active:
            return {
                "mission_accomplished": False,
                "radius_error": -1.0,
                "inclination_error": -1.0,
                "eccentricity_error": -1.0,
                "message": "Spacecraft is no longer operational.",
            }

        radius_error = max(
            abs(sc.apoapsis_radius - goal.target_radius),
            abs(sc.periapsis_radius - goal.target_radius),
        )
        inclination_error = abs(sc.inclination - goal.target_inclination)
        eccentricity_error = abs(sc.apoapsis_radius - sc.periapsis_radius)

        mission_accomplished = (
            radius_error <= goal.radius_tolerance
            and inclination_error <= goal.inclination_tolerance
            and eccentricity_error <= 1.0
        )

        if mission_accomplished:
            sc.is_active = False

        return {
            "mission_accomplished": mission_accomplished,
            "radius_error": round(radius_error, 4),
            "inclination_error": round(inclination_error, 4),
            "eccentricity_error": round(eccentricity_error, 4),
        }


TOOL_CLASS = ApogeeControl
