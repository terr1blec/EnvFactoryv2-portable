# ReactorCore — Research Reactor Simulation

## 1. Direction

A research reactor control-room simulation (domain: energy) that fills the **mechanics gap**: a world whose hidden rules (negative temperature coefficient, xenon-135 poisoning, S-curve rod worth) span **many ticks** and couple earlier actions to delayed consequences the agent must infer through trial-and-error probing, not from any manual.

## 2. Overview

ReactorCore places the agent in the role of a licensed operator starting up a small (250 kWth) pool-type research reactor (modelled on a TRIGA Mark II). The agent controls a single regulating control rod (`withdraw_rod`, `insert_rod`), a coolant-loop flow regulator (`adjust_coolant_flow`), and advances simulation time via a mandatory `tick` call. A `read_instruments` call returns only three observable quantities: **thermal power (%)**, **core temperature (°C)**, and **reactor period (s)**. No tool returns reactivity, xenon concentration, or rod worth numerically — those are hidden. The goal is to raise thermal power from an initial 5% to a target setpoint (e.g. 80 ± 5%) and **hold it there for 120 consecutive ticks** (equivalent to 2 hours of simulated time) without a SCRAM (automatic trip). The core's hidden internal state tracks control-rod position, reactivity balance (rod worth + Doppler feedback + xenon poisoning), I-135 and Xe-135 concentrations, and the SCRAM interlock thresholds.

Every rod movement is a **provisional action**: its true effect on power only settles after one or more `tick` calls. The agent must *act → tick → read* — never read the same call's result. This makes the environment fundamentally about delayed discovery.

## 3. Entities

### 3.1 `ReactorCoreState`

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `is_active` | bool | — | `true` | `false` after a successful win or a terminal SCRAM |
| `tick_count` | int | ≥ 0 | 0 | Total simulated minutes elapsed since episode start |
| `total_calls` | int | ≥ 0 | 0 | Total tool calls made (tick + all others) |
| `call_limit` | int | fixed per episode | 400 | Call budget; exceeding it ends the episode as a loss |
| `win_condition_met` | bool | — | `false` | Set `true` when power has remained within ±5% of target for 120 consecutive ticks |
| `target_power` | float | 10–100 | 80.0 | Thermal power setpoint the agent must reach and hold (%) |
| `hold_window_remaining` | int | 0–120 | 0 | Consecutive ticks power has been within ±5% of target; resets to 0 if power leaves the band |
| `scrammed` | bool | — | `false` | `true` if a SCRAM has occurred; the episode continues but recovery will be extremely difficult |
| `scram_reason` | str or null | — | `null` | If `scrammed`, one of `"power_excursion"` (power > 110%), `"short_period"` (period ≤ 10 s), `"overtemperature"` (core temp > 350 °C) |
| `tick_minutes` | int | fixed | 1 | Duration of one tick in simulated minutes (1 min = 1 tick) |

### 3.2 `ReactorCore` (hidden internal state — never exposed to the agent)

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `rod_position` | float | 0–100 | 35.0 | Control rod position in cm: 0 = fully inserted, 100 = fully withdrawn |
| `thermal_power` | float | 0–120 | 5.0 | Current thermal power (% of rated 250 kW) |
| `core_temperature` | float | 20–400 | 28.0 | Average core temperature (°C) |
| `reactor_period` | float | — | 9999.0 | Current reactor period in seconds (positive = rising power, negative = falling). Stable critical = 9999 (≈ infinite) |
| `coolant_flow` | float | 10–100 | 60.0 | Coolant flow rate (% of nominal). Higher flow removes more heat |
| `I135_concentration` | float | 0–2.0 | 0.0 | Normalized I-135 concentration (equilibrium at 100% power = 1.0) |
| `Xe135_concentration` | float | 0–3.0 | 0.0 | Normalized Xe-135 concentration (equilibrium at 100% power = 1.0) |
| `net_reactivity` | float | — | 0.0 | Net reactivity in pcm (positive = supercritical, negative = subcritical). Sum of rod_worth + Doppler_feedback + xenon_feedback |
| `rod_worth_pcm` | float | 0–1000 | calculated | Reactivity contribution of the control rod at its current position (pcm) |

### 3.3 `SCRAMThresholds` (hidden constants — never exposed)

| Constant | Value | Description |
|---|---|---|
| `POWER_SCRAM_THRESHOLD` | 110% | Power above this → trip |
| `PERIOD_SCRAM_THRESHOLD` | 10 s | Period at or below this → trip (power rising too fast) |
| `TEMP_SCRAM_THRESHOLD` | 350 °C | Core temperature above this → trip |
| `TEMP_COEFFICIENT` | −3.0 pcm/°C | Doppler (fuel temperature) coefficient of reactivity |
| `XE_EQ_WORTH` | −280 pcm | Reactivity worth of equilibrium Xe-135 at 100% power |
| `I135_HALF_LIFE` | 6.57 h | Half-life of I-135 (source: Wikipedia, Xenon-135) |
| `XE135_HALF_LIFE` | 9.14 h | Half-life of Xe-135 (source: Wikipedia, Xenon-135) |
| `XE135_BURN_RATE_FACTOR` | 90% | Fraction of Xe-135 removed by neutron burnout at 100% power (balance by decay) — grounded in CANDU Fundamentals (canteach.candu.org/20040720.pdf) |
| `ROD_TOTAL_WORTH` | 1000 pcm | Total reactivity worth of rod from fully inserted to fully withdrawn |
| `CORE_HEIGHT` | 100 cm | Active core height for S-curve calculation |

## 4. Tools

### 4.1 `withdraw_rod(cm)`

**Parameters:** `cm` (float, 0.1–10.0, default none). Centimeters to withdraw the regulating rod.

**Behavior:** The rod drive motor moves the rod upward by `cm`. The new position is clamped at 100 cm (fully withdrawn). The environment records the *intended new position* but does **not** recompute power, temperature, or period. This is a **provisional action** — the effects only appear after the next `tick`. Increments `total_calls`.

**Returns:** A message of the form `"Rod withdrawn to {new_position:.1f} cm."` plus current tick_count and rod_position.

**Failure conditions:**
- If `cm` is outside [0.1, 10.0]: returns `"Invalid withdrawal distance. Must be between 0.1 and 10.0 cm."` State unchanged.
- If the reactor is scrammed (`scrammed == true`): returns `"Cannot move rod: reactor is SCRAMmed. Reset interlock before operation."` State unchanged.
- If `rod_position + cm > 100`: the rod is positioned to 100.0 cm but a warning is returned: `"Rod at mechanical limit (fully withdrawn, 100.0 cm)."` State updated to 100.0.
- If episode is inactive: returns `"Episode is not active."`

### 4.2 `insert_rod(cm)`

**Parameters:** `cm` (float, 0.1–10.0, default none). Centimeters to insert the regulating rod.

**Behavior:** Same as `withdraw_rod` but moves the rod downward. Clamped at 0 cm (fully inserted). Provisional — effects show after next `tick`.

**Returns:** Same format as `withdraw_rod`.

**Failure conditions:** Same as `withdraw_rod` with minimum bound (can't go below 0 cm).

### 4.3 `adjust_coolant_flow(rate)`

**Parameters:** `rate` (float, 10.0–100.0, default none). Target coolant flow as % of nominal.

**Behavior:** Sets the coolant flow rate for heat removal. Higher values extract heat faster from the core, lowering temperature. Lower values cause temperature to rise more at a given power. The effect is **immediate for the heat-transfer coefficient** but only manifests in changed temperature after subsequent `tick` calls. Does **not** change rod position or power directly.

**Returns:** `"Coolant flow set to {rate:.0f}%."`

**Failure conditions:**
- If rate is outside [10, 100]: returns `"Invalid flow rate. Must be between 10% and 100%."` State unchanged.
- If episode inactive: returns `"Episode is not active."`

### 4.4 `read_instruments()`

**Parameters:** None.

**Behavior:** Returns a snapshot of the three observable quantities from the most recent completed tick. **This call does not advance time.** Returns the state as it was *after the last tick*, or the initial state if no tick has occurred yet.

**Returns:** A dict:
```
{
  "thermal_power": 5.0,
  "core_temperature": 28.0,
  "reactor_period": 9999,
  "tick_count": 0,
  "rod_position": 35.0,
  "coolant_flow": 60,
  "scrammed": false,
  "target_power": 80.0,
  "hold_window_remaining": 0,
  "scram_reason": null
}
```

The `reactor_period` value is the key diagnostic: a **positive** period means power is rising, a **negative** period means power is falling, and a **shortening** positive period (approaching 10 s) warns of an imminent SCRAM.

**Failure conditions:** None — always succeeds. Does not increment `total_calls` (it's a read-only query).

### 4.5 `tick(minutes)`

**Parameters:** `minutes` (int, 1–60, default 1). Number of simulated minutes to advance.

**Behavior:** This is the **mandatory engine that evolves the simulation**. It does ALL of the following in order:

1. **Reactivity calculation:** Compute `net_reactivity` = `rod_worth_pcm(p)` + `doppler_feedback(T)` + `xenon_feedback(Xe)` where:
   - `rod_worth_pcm(p)` = S-curve integral worth at position `p` (see Hidden Mechanics §5.1)
   - `doppler_feedback(T)` = `TEMP_COEFFICIENT × (T − T_base)` where T_base = 25 °C
   - `xenon_feedback(Xe)` = `−280 × Xe_concentration` (pcm)

2. **Reactor period from reactivity:** Using a simplified inhour-like mapping:
   - If `net_reactivity` ≤ −100 pcm: period = −300 s (power decays slowly)
   - If −100 < `net_reactivity` < −10: period = −1200 s to −300 s (interpolated)
   - If −10 ≤ `net_reactivity` ≤ +10: period = 9999 s (effectively critical/stable)
   - If +10 < `net_reactivity` < +100: period = 1200 s down to 150 s (slow rise)
   - If +100 ≤ `net_reactivity` < +300: period = 150 s down to 30 s
   - If +300 ≤ `net_reactivity` < +500: period = 30 s down to 10 s
   - If +500 ≤ `net_reactivity`: period < 10 s (approaching prompt critical — very dangerous)

3. **SCRAM check:** If `reactor_period ≤ 10` OR `thermal_power > 110` OR `core_temperature > 350`, the reactor SCRAMs:
   - Set `scrammed = true`, record `scram_reason`
   - Force `rod_position = 0` (rods fully insert)
   - Power drops to `max(7, thermal_power × 0.3)` (prompt drop + decay heat; grounded in the ~7% decay heat fraction from NRC training material: nrc.gov/docs/ML0230/ML023020604.pdf)
   - The episode continues — recovery is possible but extremely challenging

4. **Power update (if not scrammed):** For each simulated minute `Δt`:
   - If period > 0: `P_new = P × exp(60 × Δt / period)`
   - If period < 0: `P_new = P × exp(−60 × Δt / |period|)`
   - Clamp power to [0, 120]%

5. **Temperature update (if not scrammed):** For each simulated minute:
   - `dT/dt = k1 × P − k2 × coolant_flow × (T − T_pool)`
   - Where `k1 = 0.15` (heating rate per % power per minute), `k2 = 0.002` (cooling efficiency), `T_pool = 25 °C`
   - `T_new = T + dT/dt × Δt`, clamped to [25, 400]

6. **I-135 / Xe-135 update (for each simulated minute):** Solves Bateman equations with 1-minute timestep:
   - `dI/dt = γ_I × P_norm − λ_I × I` where `γ_I = 0.063` (fission yield per fission for I-135, from Wikipedia), `λ_I = ln(2)/6.57 h`, `P_norm = P/100`
   - `dXe/dt = λ_I × I + γ_Xe × P_norm − λ_Xe × Xe − σ_Xe × P_norm × Xe` where `γ_Xe = 0.003` (direct Xe yield), `λ_Xe = ln(2)/9.14 h`, and `σ_Xe` (burnout rate) is set so that at P_norm=1, burnout accounts for 90% of Xe removal (from CANDU Fundamentals: canteach.candu.org/Content%20Library/20040720.pdf)

7. **Hold window check:** If `|P − target_power| / target_power ≤ 0.05`, increment `hold_window_remaining` by `Δt`. Otherwise reset to 0. If `hold_window_remaining ≥ 120`, set `win_condition_met = true` and `is_active = false`.

8. **Update tick_count** by `Δt` and **increment total_calls** by 1.

**Returns:** A summary dict:
```
{
  "tick_count": <new>,
  "thermal_power": <new>,
  "core_temperature": <new>,
  "reactor_period": <new>,
  "rod_position": <new>,
  "scrammed": <bool>,
  "scram_reason": <str or null>,
  "hold_window_remaining": <int>,
  "minutes_advanced": <int>
}
```

**Failure conditions:**
- If `minutes` not in [1, 60]: returns `"Invalid time interval. Must be between 1 and 60 minutes."` State unchanged.
- If episode inactive: returns `"Episode is not active."`

## 5. Hidden Mechanics

All rules below span **multiple tick calls** and live in persistent state. The agent must form hypotheses by acting, ticking, and reading — never reading a result in the same call.

### 5.1 Rules

#### R1 — S-Curve Rod Worth (Differential Worth is Position-Dependent)

**What is hidden:** The agent does not know that the regulating rod's reactivity contribution per cm is **not linear**. Moving the rod 1 cm near the fully-inserted position (0–20 cm) adds almost no reactivity; 1 cm near the core centre (40–60 cm) adds much more; 1 cm near fully-withdrawn (80–100 cm) adds almost no reactivity again. This is the classic S-curve from perturbation theory: dρ/dz ∝ sin²(πz/H) (source: DOE Handbook h1019v2, "Integral and Differential Control Rod Worth", nuclearpowertraining.tpub.com).

**How it is discovered:** The agent withdraws the rod by a fixed amount (e.g. 5 cm) from the current position, calls `tick(1)`, and observes the change in `reactor_period` and `thermal_power`. Doing this when the rod is at 15 cm gives a much smaller power rise than doing it at 45 cm for the same 5 cm withdrawal. Repeating the probe at different starting positions reveals the nonlinear pattern.

**Consequence:** An agent that treats the rod as a "gas pedal" (linear) will massively overshoot when withdrawing mid-band (a small motion causes a large power surge and risks a short-period SCRAM), and will be frustrated when moving the rod near the ends has almost no effect. The agent must learn to make smaller moves mid-band and larger moves near the ends. This makes the approach to target power a delicate orchestration.

#### R2 — Negative Temperature Coefficient (Doppler Feedback) Erases the Same Rod Setting

**What is hidden:** The core has a negative temperature coefficient of reactivity (−3 pcm/°C). As the core heats up (because power is high), negative reactivity is automatically inserted — the same rod position that gave rising power when the core was cold will give falling or stable power once the core is hot. The agent cannot simply pull rods to a position and expect that position to hold forever.

**How it is discovered:** The agent withdraws rods to bring power from 5% to 50%. After several ticks, temperature rises from 28 °C to, say, 80 °C. The agent checks `read_instruments` and notices power is sagging below 50% or the period has gone negative even though the rod hasn't moved. The agent then withdraws further to compensate. Later, when trying to stabilize at 80%, the agent finds that as temperature reaches 150+ °C, the Doppler feedback has inserted enough negative reactivity to require the rod to be substantially more withdrawn than the "naive" position would suggest.

**Consequence:** An agent that reacts only to the *last* reading will oscillate: withdraw → power rises → temperature rises → reactivity drops → power falls → withdraw more → overshoot → power too high → insert → power drops → temperature drops → reactivity rises → power overshoots upward. The agent must learn to withdraw *anticipating* the coming temperature rise, then let the system settle. This is the classic control challenge of a reactor with negative feedback.

#### R3 — Xenon-135 Build-Up After Power Reduction (The Iodine Pit)

**What is hidden:** After any power *reduction*, Xe-135 concentration does not drop — it *rises* for many hours. This is because I-135 (half-life 6.57 h) continues decaying to Xe-135 even as fission production of new I-135 falls, and the lower neutron flux burns off less Xe-135. The Xe peak occurs ~11 h after the power reduction and can reach ~2.5× the equilibrium level (source: Wikipedia "Iodine pit"; CANDU Fundamentals §20.4, canteach.candu.org/20040720.pdf). The effect is that a power reduction made now (e.g. inserting rods to lower from 80% to 60%) creates a growing "poison" burden that peaks hours later — demanding *further rod withdrawal* to compensate.

**How it is discovered:** The agent, having reached near-target power, decides to make a small downward adjustment by inserting the rod 3 cm. Power drops from 82% to 75%. The agent ticks forward 10–20 minutes and sees power continuing to sag to 70%, then 65%, even though the rod has not moved. Puzzled, the agent withdraws to compensate. The agent gets power back to 80%, but then over the next 30–60 minutes of ticking, as Xe reaches its peak, power starts surging because the agent withdrew too much — the Xe is now burning off faster. The agent experiences the "poison pit" as a delayed sag that must be answered with a temporary withdrawal, followed by a later re-insertion when the Xe peak passes.

**Consequence:** This couples an earlier call (the insertion that reduced power) to a consequence many ticks later. The agent cannot treat rod moves as having only immediate effects. To discover the Xe mechanism, the agent must lower power, then tick repeatedly while watching power continue to sag — a multi-step probe across many tool calls. Downstream, the agent must learn to manage power reductions with a "preemptive" extra withdrawal planned for the coming Xe rise.

#### R4 — Reactor Period Shortening Telegraphs an Approaching SCRAM

**What is hidden:** A SCRAM (automatic trip) triggers when the reactor period falls to ≤ 10 seconds. The period is a leading indicator — it shortens *before* power becomes dangerously high. When the period drops below ~30 s, the reactor is rising very rapidly and the agent has only seconds (in simulated time) to react.

**How it is discovered:** The agent makes a mid-band rod withdrawal of 5 cm. On the next tick, `read_instruments` shows period = 45 s (power rising fast). The agent, thinking this is fine, does another 3 cm withdrawal. The next tick shows period = 18 s. A third withdrawal would likely cause a SCRAM. Alternatively, the agent can learn by deliberately withdrawing aggressively until a SCRAM occurs, noting the period value that preceded it.

**Consequence:** The period reading is the agent's *only* warning of impending danger. Ignoring a shortening period (e.g. period ≤ 30 s) and continuing to withdraw rods is a recipe for SCRAM. The agent learns to pause and let the system stabilize when period falls below ~30 s before making further moves. After a SCRAM, the rods are fully inserted, power drops to ~7% (decay heat), and Xe builds massively over the following hours — recovery requires re-inserting rods very gradually and managing the Xe transient, which can take dozens of ticks.

### 5.2 Constraints

#### C1 — Call Budget (400 total calls)

Every tool call (tick, rod move, coolant adjust) consumes from a shared budget of 400. `read_instruments` is free and does not count. The budget requires the agent to be efficient — it cannot brute-force by taking tiny 1-minute ticks forever. A typical successful run needs ~150–250 calls, leaving ~150–250 margin for mistakes and exploration.

**How it interacts with other mechanics:** A SCRAM recovery can burn 50–100 calls by itself (slowly ticking forward while Xe builds and decays). Over-aggressive exploration (too many short ticks) wastes the budget.

#### C2 — Rod Range Limits (0–100 cm)

The rod cannot be withdrawn beyond 100 cm (fully out) or inserted below 0 cm (fully in). At the extremes, the S-curve makes rod movement nearly worthless (dρ/dz ≈ 0), so an agent that bottoms out the rod cannot add or remove reactivity regardless of how many calls it spends. This interacts with the Xe constraint: if Xe has poisoned the core and the rod is already at 100 cm, the agent has no more positive reactivity available and is stuck.

#### C3 — Temperature Bounds (25–400 °C)

Core temperature cannot go below pool temperature (25 °C) or above 400 °C (fuel damage threshold). At high power with low coolant flow, temperature rises rapidly. An agent that sets coolant flow too low and power too high will hit the overtemperature SCRAM. An agent that sets coolant flow very high can cool the core faster, reducing the Doppler feedback and making the rod more effective — this is itself a discovery (coolant flow can be used as a coarse reactivity control).

#### C4 — Coolant Flow Range (10–100%)

Flow cannot go below 10% (minimum pump speed / natural convection) or above 100% (maximum pump capacity). At very low flow (10%), heat removal is minimal and the core heats rapidly — this can be used deliberately to raise temperature (reducing reactivity via Doppler) but risks SCRAM if power is high. At high flow (100%), the core cools quickly, reducing Doppler feedback and requiring less rod withdrawal for a given power — but the pump power consumption is a fixed operating cost (not tracked, but limits realism).

## 6. Reference Data

### 6.1 Initial Conditions (per-episode)

| Parameter | Value | Notes |
|---|---|---|
| Initial thermal power | 5.0% | Subcritical multiplication regime |
| Initial rod position | 35.0 cm | Chosen so net reactivity ≈ 0 at 5% power, 28 °C, 0 Xe |
| Initial core temperature | 28.0 °C | Slightly above pool temp after recent shutdown |
| Initial I-135 concentration | 0.0 | Assumes reactor has been shutdown for >3 days |
| Initial Xe-135 concentration | 0.0 | Same — all Xe has decayed |
| Initial coolant flow | 60% | Moderate flow |
| Initial period | 9999 s | Stable (critical) |
| Target power | 80.0% | Primary scenario; can be varied for difficulty |
| Hold window | 120 ticks (2 h) | ±5% band around target |
| Call budget | 400 | Generous for a careful operator |

### 6.2 SCRAM Setpoints (hidden constants)

| Trip Parameter | Threshold | Basis |
|---|---|---|
| High power trip | > 110% | Conservative margin above 100% (NRC reactor trip standards: nrc.gov/docs/ML1122/ML11223A301.pdf) |
| Short period trip | ≤ 10 s | Standard research reactor minimum period (Georgia Tech TRIGA procedure: "minimum period during startup shall be 20 seconds" — 10 s is the hard trip) |
| Overtemperature trip | > 350 °C | Below fuel/clad damage threshold; TRIGA fuel limit is 550 °C (GA documentation) |

### 6.3 Reactivity Parameters (hidden constants)

| Parameter | Value | Source |
|---|---|---|
| Total rod worth | 1000 pcm | Equivalent to ~1.4 $ for β_eff = 0.007; typical for a TRIGA regulating rod (IAEA TRIGA calibration protocols: nucleus.iaea.org) |
| Temperature (Doppler) coefficient | −3 pcm/°C | Within the −2 to −5 pcm/°C range typical for TRIGA U-ZrH fuel (GA TRIGA Characteristics: nuclear-twins.tacc.utexas.edu) |
| Equilibrium Xe worth at 100% | −280 pcm | Comparable to CANDU's 28 mk but scaled for lower flux (small research reactor; CANDU Fundamentals: canteach.candu.org/20040720.pdf) |
| I-135 fission yield | 6.3% | Wikipedia "Iodine pit" |
| Xe-135 direct fission yield | 0.3% | Wikipedia "Xenon-135" |
| I-135 half-life | 6.57 h | Wikipedia |
| Xe-135 half-life | 9.14 h | Wikipedia |
| Xe peak after shutdown | ~11 h | Wikipedia "Iodine pit" — the model replicates this via the Bateman equations |
| Xe burnout fraction at 100% power | 90% | CANDU Fundamentals §20.2: "neutron absorption accounts for about 90% of Xe-135 loss" |

### 6.4 Scenario Variations (for future difficulty scaling)

| Variation | Target Power | Initial Rod Pos | Initial Xe | Notes |
|---|---|---|---|---|
| Easy | 50% | 45 cm | 0.0 | Less Doppler feedback, lower power |
| Standard | 80% | 35 cm | 0.0 | The primary scenario |
| Hard | 80% | 30 cm | 0.5 | Pre-existing Xe poison from prior run |
| Xenon Recovery | 50% | 25 cm | 2.0 | Reactor was at high power, scrammed, Xe is peaking |

## Implementation Notes for the Code Agent

- **Rod worth function:** Implement `rod_worth(p)` using the analytical integral S-curve: `ρ(p) = (ROD_TOTAL_WORTH / (2*π)) * (2*π*p/CORE_HEIGHT - sin(2*π*p/CORE_HEIGHT))` where `p` is withdrawal in cm [0, CORE_HEIGHT]. Differential worth `dρ/dp = ROD_TOTAL_WORTH/CORE_HEIGHT * sin²(π*p/CORE_HEIGHT)`. This gives the classic sigmoid shape (grounded in DOE-HDBK-1019/2-93, "Integral and Differential Control Rod Worth").

- **Xe/I dynamics:** Use the standard Bateman point equations with one-minute sub-stepping, not instantaneous jumps. The 90% burnout fraction at full power means `σ_Xe = (0.9/0.1) * λ_Xe / P_norm` so that at equilibrium P_norm=1, burnout rate = 9× decay rate.

- **Period mapping:** Do NOT expose the reactivity value directly. Map net_reactivity to period using the ranges in §4.5. The period is a *qualitative* indicator that the agent must learn to interpret.

- **SCRAM recovery:** After a SCRAM, rods are at 0 cm, power at ~7% (decay heat). The agent must insert the rod... wait... the rod is already at 0. The agent must WITHDRAW the rod to overcome the massive Xe poison that builds over the next hours. But withdrawing too fast causes another SCRAM (the period shortens immediately). This is deliberately punishing.

- **The win condition checker** runs at the END of each `tick`, after all state updates. If power has been within ±5% for 120 *consecutive* minutes, the agent wins.