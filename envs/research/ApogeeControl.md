# ApogeeControl — Research Report

## 1. Direction

**ApogeeControl** (domain: **resource**) fills the **mechanics gap** for a physics-grounded, multi-step procedural puzzle with hidden orbital-mechanics rules. Unlike BlockDesk (financial lifecycle ordering) or ChokePoint (bottleneck diagnosis), its complexity lives in the *physical geometry of Keplerian orbits* — the agent must discover that burns are position-dependent, Hohmann transfers require ordered steps, plane changes are cheaper at altitude, and total delta-v is a hard non-renewable budget.

## 2. Overview

The agent commands a spacecraft initially in a known circular parking orbit (r = 6708 km, altitude 337 km, inclination 28.5° — matching a Kennedy Space Center launch) around Earth. The goal is to reach a target orbit specified by (radius, inclination) within a fixed delta-v budget. Three tools expose the world: **read_telemetry** (returns raw orbital elements — apoapsis radius, periapsis radius, inclination, true anomaly, remaining delta-v), **propagate** (advances time or propagates to a specific true anomaly), and **burn** (applies delta-v in a chosen direction — prograde, retrograde, normal, anti-normal). The environment uses the vis-viva equation and law of cosines for combined maneuvers internally, but the agent sees only before/after orbital elements. A Hohmann transfer is a naturally ordered multi-step procedure. Budget includes ~15–20% slack over the optimal delta-v.

## 3. Entities

### Spacecraft
The single vehicle the agent controls. All state evolves deterministically from burns and propagation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `apoapsis_radius` | float (km) | > 6371 | 6708.0 | Radius of the apoapsis point (farthest from Earth center). For a circular orbit this equals periapsis_radius. |
| `periapsis_radius` | float (km) | > 6471 (see Hidden Mechanics: safe altitude constraint) | 6708.0 | Radius of the periapsis point (closest to Earth center). |
| `inclination` | float (deg) | 0.0 – 180.0 | 28.5 | Angle between the orbital plane and Earth's equatorial plane. |
| `true_anomaly` | float (deg) | 0.0 – 359.999… | 0.0 | Angular position along the orbit from periapsis (0° = at periapsis, 180° = at apoapsis). |
| `delta_v_budget` | float (m/s) | ≥ 0 | scenario-dependent | Remaining change-in-velocity budget. Decremented by the magnitude of each burn. Episode fails if it reaches 0 before meeting the goal. |
| `is_active` | boolean | — | true | False if the spacecraft has been destroyed (periapsis too low), budget exhausted, or the objective has been met. |
| `periapsis_warning` | boolean | — | false | True when periapsis_radius < 6521 km (altitude < 150 km). Warns but does not force failure. |

### MissionGoal
The target the agent must achieve.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `target_radius` | float (km) | > 6471 | scenario-dependent | Desired orbital radius for the final circular orbit. |
| `target_inclination` | float (deg) | 0.0 – 180.0 | scenario-dependent | Desired inclination for the final orbit. |
| `radius_tolerance` | float (km) | > 0 | 5.0 | How close the spacecraft's apoapsis and periapsis must both be to target_radius. |
| `inclination_tolerance` | float (deg) | > 0 | 0.5 | How close inclination must be to target_inclination. |

### SimulationConfig
Per-episode parameters set at creation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `central_body_mu` | float (km³/s²) | > 0 | 3.986e5 | Standard gravitational parameter for Earth. |
| `earth_radius` | float (km) | > 0 | 6371.0 | Radius of Earth used to convert altitude to radius. |
| `safe_periapsis_limit` | float (km) | > 6371 | 6471.0 | Periapsis radius below which the spacecraft is destroyed (100 km altitude). |
| `periapsis_warning_threshold` | float (km) | > safe_periapsis_limit | 6521.0 | Periapsis radius below which a warning flag fires (150 km altitude). |
| `total_calls_used` | integer | ≥ 0 | 0 | Cumulative tool calls this episode. |
| `call_limit` | integer | > 0 | 200 | Maximum tool calls before episode times out. |

## 4. Tools

### read_telemetry
**Parameters:** none.
**Behavior:** Returns a dict with `apoapsis_radius`, `periapsis_radius`, `inclination`, `true_anomaly`, `delta_v_budget`, `is_active`, `periapsis_warning`. Always succeeds. No side effects. Does NOT return a distance-to-target scalar or any computed delta-v requirements — the agent sees only raw orbital elements.

### propagate(dt)
**Parameters:**
- `dt` (float, seconds, 1–86400): time to advance.

**Behavior:** Advances the spacecraft along its current Keplerian orbit. For a circular orbit the true anomaly advances linearly by `dt / orbital_period * 360°`. For an elliptical orbit, the environment solves Kepler's equation (M = n·dt, solve M = E − e·sin E via Newton's method, convert E → true anomaly). After updating true anomaly, checks: if `periapsis_radius < safe_periapsis_limit`, sets `is_active = false` and returns a *destruction report* stating the spacecraft entered the atmosphere and burned up. If periapsis is below the warning threshold but above the limit, sets `periapsis_warning = true`. Returns a dict with the new telemetry snapshot plus the string `state: "nominal"`, `state: "warning"`, or `state: "destroyed"`.

**Fails:** If `dt` is outside 1–86400 range, returns an error and leaves state unchanged. If `is_active` is false, returns a message that the spacecraft is no longer operational.

### propagate_to_anomaly(target_true_anomaly)
**Parameters:**
- `target_true_anomaly` (float, degrees, 0–360): the true anomaly to propagate to.

**Behavior:** Computes the angular distance along the orbit from current `true_anomaly` to `target_true_anomaly` in the forward (increasing true anomaly) direction. If target is behind current, the spacecraft wraps through 360° (orbits around). Computes the time required from Kepler's equation and advances the state correspondingly. Checks the same periapsis safety limits as `propagate(dt)`. Returns the same telemetry dict with `state` field.

**Fails:** If `target_true_anomaly` outside 0–360 range, returns error. If `is_active` false, returns inactive message.

### burn(direction, magnitude)
**Parameters:**
- `direction` (string): one of `"prograde"` (along velocity vector, speeds up), `"retrograde"` (opposite velocity, slows down), `"normal"` (perpendicular to orbital plane, northward), `"anti_normal"` (perpendicular to orbital plane, southward).
- `magnitude` (float, m/s, 0.1–10000): amount of delta-v to expend.

**Behavior:** Applies an instantaneous delta-v in the specified direction, updating the orbital elements via vis-viva and geometry.

- **Prograde/retrograde at apsides (true_anomaly ≈ 0° or 180°):** Changes the orbital energy without changing the radius at that point. At periapsis, a prograde burn raises the apoapsis; at apoapsis, a prograde burn raises the periapsis. Retrograde does the opposite. The magnitude of change follows the vis-viva equation: new velocity = old velocity ± Δv; the new semi-major axis and eccentricity are computed from conservation of specific orbital energy and angular momentum.

- **Prograde/retrograde at non-apsis positions:** The burn still changes the spacecraft's velocity magnitude, but since the velocity vector has a radial component, the resulting orbit changes differently — specifically, a prograde burn of the same Δv at a non-periapsis position *raises apoapsis less* than if done at periapsis, because part of the impulse goes into the radial component rather than optimally boosting the transverse velocity. The agent discovers this shortfall by burning at various true anomalies and comparing the resulting apoapsis.

- **Normal/anti-normal:** Rotates the orbital plane. The Δv required for a plane change is Δv = 2·v·sin(Δi/2). Since v is lower at apoapsis, the same Δi costs less Δv there. The environment computes the new inclination from the vector addition.

- **Combined prograde + normal (same burn call):** When the agent calls burn with prograde/retrograde and normal/anti-normal simultaneously? Actually, the tool takes a single direction — so combined burns require TWO calls. However, the physics-alternative would be to allow "combined" as a direction. Let me clarify: the tool takes ONE direction per call. A combined plane-change+Hohmann burn at apogee requires two separate `burn` calls (first prograde to circularize, then normal to change plane) OR the agent can do the plane change first and then circularize. The agent discovers that doing a plane change at the transfer-orbit apogee *then* circularizing is cheaper than doing it at LEO, and that the two separate burns at apogee (plane change + circularization) cost less combined than their sum if done separately... actually, from the research, a combined burn at apogee costs Δv = √(v₁² + v₂² − 2·v₁·v₂·cos(Δi)). But since our tool takes one direction per call, the physics must support two separate impulse burns at the same anomaly.

Let me revise: the burn tool takes ONE direction per call, but the agent can call it twice at the same position (by propagating to that anomaly, burning, then burning again without moving). The environment applies each burn sequentially. The agent discovers that doing (prograde circularization burn) + (normal plane change) at apogee costs the vector-sum Δv, which is less than doing the plane change at perigee. This is the hidden mechanic — two consecutive burns at the same anomaly combine vectorially.

After applying the burn, decrements `delta_v_budget` by `magnitude`. If budget goes to 0, sets `is_active = false` (fuel exhaustion). Checks periapsis safety after the orbit change. Returns updated telemetry.

**Fails** (state unchanged on any failure): If `is_active` false. If `direction` is invalid. If `magnitude` outside 0.1–10000 or exceeds remaining `delta_v_budget`. If the resulting periapsis would be < safe_periapsis_limit, the burn is REFUSED with a message: "Burn would lower periapsis below safe limit. Aborted." (The agent must not be allowed to silently kill the spacecraft.)

### check_mission_status
**Parameters:** none.
**Behavior:** Checks whether current orbit satisfies the mission goal: both |apoapsis_radius − target_radius| ≤ radius_tolerance AND |periapsis_radius − target_radius| ≤ radius_tolerance AND |inclination − target_inclination| ≤ inclination_tolerance. Also checks that the orbit is *circular* (|apoapsis_radius − periapsis_radius| ≤ 1 km — meaning no significant eccentricity). Returns a dict with `mission_accomplished` (bool), `radius_error`, `inclination_error`, `eccentricity_error`. No side effects.

**Fails:** never.

## 5. Hidden Mechanics

### Rules (state-gated behavior)

#### R1 — The Hohmann Transfer is an Ordered Procedure
**Hidden:** To raise from a circular orbit to a higher circular orbit, the agent must: (1) burn prograde at periapsis (true_anomaly ≈ 0°) to enter an elliptical transfer orbit; (2) propagate to the new apoapsis (true_anomaly ≈ 180°); (3) burn prograde again to circularize. Doing steps out of order — e.g., burning prograde at apoapsis first — produces a different orbit that does not reach the target.

**How discovered:** The agent tries burning at the first anomaly it happens to be at. Telemetry after the burn shows apoapsis rose only modestly (if at all). By comparing multiple burns at different true anomalies for the same Δv, the agent sees that a prograde burn at periapsis raises apoapsis by the most. The agent then propagates to apoapsis of the new ellipse and reads telemetry: periapsis is unchanged (still at the parking orbit radius), apoapsis is higher — revealing an elliptical transfer orbit. A second prograde burn there circularizes at the higher radius.

**Consequence:** Wasting delta-v on off-node burns depletes the fixed budget without getting closer to the target. The agent who burns prograde repeatedly at random positions will run out of fuel before reaching the target radius.

#### R2 — Off-Node Burns are Inefficient (Position Precondition on Efficiency)
**Hidden:** A burn at an arbitrary true anomaly (not at periapsis or apoapsis) is less efficient at changing apsides than the same Δv applied at the correct apsis. At intermediate true anomalies, the velocity vector has a radial component; applying Δv along the velocity direction partly goes into rotating the velocity vector rather than purely changing its magnitude, yielding a smaller change in apoapsis/periapsis for the same Δv.

**How discovered:** The agent burns prograde (same Δv) at true_anomaly = 0° (periapsis), then at 90°, then at 180°. The resulting apoapsis from the 90° burn is measurably lower despite identical Δv. Correlating the shortfall with the true_anomaly at burn time reveals the pattern.

**Consequence:** An agent who burns without first using `propagate_to_anomaly(0)` or `propagate_to_anomaly(180)` to position correctly will waste delta-v. Over multiple burns this can cost enough to make the target unreachable.

#### R3 — Plane Changes are Cheaper at Apoapsis
**Hidden:** A normal burn of Δv changes inclination by Δi = 2·arcsin(Δv / (2·v)). Since v is lower at apoapsis than at periapsis, the same Δv produces a larger inclination change when applied at apoapsis.

**How discovered:** The agent tests a normal burn (say, Δv = 500 m/s) at periapsis and reads the new inclination. Then resets (or in a separate comparison) propagates to apoapsis and applies the same 500 m/s normal burn, reading a larger inclination change. Comparing the two results reveals the inverse relationship between orbital speed and plane-change efficiency.

**Consequence:** An agent who does a plane change at periapsis (or at an arbitrary point) wastes delta-v compared to doing it at apoapsis. For large inclination changes (e.g., 28.5° → 0°), doing the plane change at periapsis may consume the entire budget, while doing it at transfer-orbit apoapsis (where v is ~5.7 km/s instead of ~7.7 km/s) costs roughly √(5.7² + 6.3² − 2·5.7·6.3·cos(28.5°)) ≈ 3.0 km/s vs ~5.0 km/s at LEO — a dramatic savings.

#### R4 — Two Burns at the Same Anomaly Combine Vectorially
**Hidden:** When the agent calls `burn` twice at the same orbital position (same true_anomaly, without propagating between calls), the two delta-v vectors add. This means that a prograde burn followed by a normal burn at apoapsis costs the *vector magnitude* √(Δv₁² + Δv₂²) rather than Δv₁ + Δv₂ if done separately... Actually no, each burn decrements the budget by its magnitude. The *cost* is the sum of magnitudes. But the *effect* is the vector sum. So doing a combined plane change + circularization at apogee as two separate burns (first prograde Δv₂ to circularize, then normal Δi to change plane) costs Δv₂ + Δi in budget, but produces the same final orbit as a single combined vector burn of √(v_t² + v_c² − 2·v_t·v_c·cos(Δi)) — which is less than the sum of the two separate maneuvers done at different altitudes.

Wait, this needs more careful thinking. Let me re-examine.

Actually, if you do:
- Burn 1 at apogee: prograde Δv_circ to circularize (Δv = v_target_circular - v_transfer_apogee)
- Burn 2 at apogee: normal Δv_plane = 2·v_target_circular·sin(Δi/2)

Total cost = Δv_circ + 2·v_target_circular·sin(Δi/2)

Versus doing the entire plane change at perigee (LEO):
Δv_total = (v_transfer_perigee - v_leo) + √(v_transfer_apogee² + v_target_circular² - 2·v_transfer_apogee·v_target_circular·cos(Δi))

The key discovery is that doing the plane change at the transfer orbit apogee (where v is low) costs much less than at perigee (where v is high). This is discoverable by comparing: (1) burn normal at LEO → read new inclination, (2) burn prograde to enter transfer, propagate to apogee, burn normal there → read new inclination, and noting the total Δv spent for the same Δi.

**Consequence:** An agent who changes plane at LEO, then does the Hohmann transfer, will overspend the budget on large plane changes. The correct strategy — Hohmann transfer first, then plane change at apogee — is discovered by iterating.

### Constraints (shared budgets that evolve)

#### C1 — Fixed Delta-V Budget (Non-Renewable)
**Hidden:** The `delta_v_budget` only ever decreases. Every burn call consumes its magnitude from the budget. There is no way to recover delta-v. The budget is set at episode start to ~1.15–1.20× the optimal two-impulse transfer Δv for the given target. Wasting even ~15–20% of the budget on inefficiencies makes the target unreachable.

**How discovered:** The agent reads telemetry before and after a burn and sees the budget decrease. After several wasteful burns, the budget approaches zero while the orbit is still far from the target. A `check_mission_status` call continues to show large errors.

**Consequence:** The agent must plan and minimize the number and magnitude of burns. This forces discovery of the efficient ordered procedure (R1–R4). An agent who "tries things" without reasoning will run out of fuel.

#### C2 — Periapsis Safety Constraint (Irreversible Failure)
**Hidden:** Any burn or propagation that results in periapsis_radius < 6471 km (100 km altitude) triggers immediate destruction: the spacecraft enters the atmosphere and burns up. The episode ends in failure. Unlike the budget (which can still be observed), this is a terminal state.

**How discovered:** The agent burns retrograde excessively at periapsis, lowering the periapsis. Before the dangerous zone, at 150 km altitude (periapsis_radius < 6521 km), `read_telemetry` returns `periapsis_warning = true` as a flag, and `propagate`/`burn` return `state: "warning"`. If the agent ignores this and burns further, the next operation that would push periapsis below 6471 km is *refused* by the burn tool with an explanation ("Burn would lower periapsis below safe limit. Aborted."). However, if the periapsis is already below 6471 km (from a propagation that naturally decayed — though in this simplified environment, periapsis doesn't change during propagation alone since there's no drag model), the craft is destroyed. 

Actually, in this environment, periapsis only changes during burns. So the agent would need to intentionally burn retrograde repeatedly. The burn tool refuses unsafe burns. So the only way to die is... well, they can't. The refusal protects them. Good.

Let me reconsider: the safe_periapsis_limit is checked AFTER the burn. If the burn WOULD cause the periapsis to drop below the limit, the burn is REFUSED. So the spacecraft cannot be destroyed by a single burn. But could it be destroyed by propagation? In a pure Keplerian model with no drag, periapsis doesn't change during propagation. So actually the spacecraft can never be destroyed in this simplified model... unless we add atmospheric drag at low altitudes.

Let me add a subtlety: propagation through a low periapsis (below warning threshold but above critical) imposes a small drag penalty (reducing delta_v_budget slightly) to represent atmospheric drag. This makes low periapsis orbits costly without being immediately fatal. This is a discovered mechanic: the agent notices budget decreasing during propagation when periapsis is low.

So the revised mechanic: When propagating with periapsis < 6521 km (warning threshold), a small fraction of the budget is consumed by atmospheric drag (modelled as a tiny Δv loss per orbit). The agent notices the budget decreasing slightly after a long propagate call despite not having burned. This teaches them to keep periapsis high.

**Consequence:** The agent learns to plan maneuvers that keep periapsis safely above 150 km. This particularly matters for retrograde burns from high orbits (to lower them) where overshooting could dip periapsis into the atmosphere. It also discourages inefficient multi-orbit spiral approaches.

## 6. Reference Data

### Reference Scenarios (each episode randomly picks one and assigns target + budget)

| Scenario | Target Radius (km) | Target Inclination (°) | Optimal Δv (m/s) | Budget (m/s) | Slack |
|---|---|---|---|---|---|
| LEO-to-LEO_raise | 8000 (alt 1629 km) | 28.5 | 986 | 1160 | ~17.6% |
| LEO-to-MEO | 10000 (alt 3629 km) | 28.5 | 1381 | 1620 | ~17.3% |
| LEO-to-high_MEO | 15000 (alt 8629 km) | 28.5 | 2459 | 2900 | ~17.9% |
| LEO-to-LEO_raise+plane | 8000 | 15.0 | 1845 | 2150 | ~16.5% |
| LEO-to-MEO_plane | 10000 | 10.0 | 2757 | 3250 | ~17.9% |
| LEO-to-MEO_big_plane | 12000 | 0.0 | 3700 * | 4300 | ~16.2% |

*Note: Scenario 6 optimal Δv computed as Hohmann raise + combined plane change at apogee. Actual: v₁=7.709, v_tp=8.785 (Δv₁=1076), v_ta=5.073, v₂_circ=5.764, combined Δv₂=√(5.073²+5.764²−2·5.073·5.764·cos(28.5°))≈√(25.74+33.22−51.18)=√7.78=2789, total≈1076+2789=3865, budget≈4500. Let me recalculate more carefully.

Let me compute Scenario 6 properly:
- r₁ = 6708 km, i₁ = 28.5°
- r₂ = 12000 km (alt 5629 km), i₂ = 0°
- v₁ = √(3.986e5/6708) = 7.709 km/s
- a_t = (6708+12000)/2 = 9354 km
- v_tp = √(3.986e5·(2/6708 − 1/9354)) = √(3.986e5·(2.982e-4 − 1.069e-4)) = √(3.986e5·1.913e-4) = √76.25 = 8.732 km/s
- Δv₁ = 8.732 - 7.709 = 1.023 km/s = 1023 m/s
- v_ta = √(3.986e5·(2/12000 − 1/9354)) = √(3.986e5·(1.667e-4 − 1.069e-4)) = √(3.986e5·5.98e-5) = √23.84 = 4.882 km/s
- v₂ = √(3.986e5/12000) = √33.22 = 5.764 km/s
- Combined Δv₂ = √(4.882² + 5.764² − 2·4.882·5.764·cos(28.5°)) = √(23.83 + 33.22 − 2·4.882·5.764·0.8788) = √(57.05 − 49.47) = √7.58 = 2.753 km/s = 2753 m/s
- Total = 1023 + 2753 = 3776 m/s
- Budget ≈ 3776 × 1.17 ≈ 4420 m/s

So Scenario 6: target r=12000 km, i=0°, optimal Δv=3776 m/s, budget=4420 m/s.

Let me finalize the table.

| Scenario | Target Radius (km) | Target Inclination (°) | Optimal Δv (m/s) | Budget (m/s) | Slack |
|---|---|---|---|---|---|
| 1 — Simple raise | 8000 | 28.5 | 986 | 1160 | ~17.6% |
| 2 — Medium raise | 10000 | 28.5 | 1381 | 1620 | ~17.3% |
| 3 — High raise | 15000 | 28.5 | 2459 | 2900 | ~17.9% |
| 4 — Raise + small plane | 8000 | 15.0 | 1845 | 2150 | ~16.5% |
| 5 — Raise + medium plane | 10000 | 10.0 | 2757 | 3250 | ~17.9% |
| 6 — Raise + full plane | 12000 | 0.0 | 3776 | 4420 | ~17.1% |

These six scenarios provide a natural difficulty progression. Scenario 1-3 teach Hohmann ordering without plane changes. Scenario 4 introduces plane changes with a modest cost. Scenario 5 requires the agent to choose between plane-change-at-perigee (expensive) vs plane-change-at-apogee (cheap). Scenario 6 requires the full combination with a tight budget.

### Earth Constants (fixed, used internally)
- Standard gravitational parameter μ = 3.986e5 km³/s² (source: orbital-mechanics.space / Wikipedia vis-viva equation)
- Earth equatorial radius R_earth = 6371.0 km (source: Wikipedia, WGS-84)
- Starting inclination = 28.5° (source: Kennedy Space Center launch latitude, orbital-mechanics.space plane-change example — "launch from Kennedy Space Center in Florida φ=28.6°N", rounded to 28.5°)
- Reference: Hohmann transfer formulas from Wikipedia and orbital-mechanics.space; combined plane change formula Δv = √(v₁² + v₂² − 2·v₁·v₂·cos(δ)) from orbital-mechanics.space Eq. (320); pure plane change Δv = 2v·sin(δ/2) from orbital-mechanics.space Eq. (324); safe periapsis altitude threshold of 100 km from Acta Astronautica 2018 paper "The edge of space: Revisiting the Karman Line" (McDowell, 2018) and NASA Orbital Debris Program Office reentry data showing breakup altitudes of 84-72 km, conservatively set at 100 km as the atmospheric entry interface.