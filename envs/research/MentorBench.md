# MentorBench — Breadboard Electronics Workbench (NTC Thermistor / Voltage-Divider / LED)

## 1. Direction
A breadboard electronics workbench environment (modeled on the **Wokwi simulator's** `diagram.json` format, part reference, `wokwi-cli lint`, and WebSocket Simulation API) where the agent, as a STEM mentor, assembles an NTC-thermistor/voltage-divider/LED circuit, reads component values (resistor color codes, thermistor body markings, multimeter), applies a warm fingertip, and verifies the temperature response by observing the LED brighten. This fills the missing **analog electronics / breadboard** gap between GateKeeper (abstract digital logic) and MechaArm (robotics, no circuits).

## 2. Overview
MentorBench reproduces the Wokwi workflow: the agent authors a `diagram.json` (parts + connections) for a half-size breadboard, uploads it (gets `wokwi-cli`-style lint feedback), starts the simulation (energizing the 5 V bench supply), and then uses workbench instruments — a multimeter (V / Ω / mA), thermistor heating (`set_temperature`, i.e., a warm fingertip), and LED observation — to verify that warming the thermistor from ambient 24 °C to fingertip 33 °C lowers its resistance, raises the divider output voltage, and makes the LED brighter. Wokwi's own docs state analog simulation is "very basic" and resistors cannot be combined with the NTC part in the stock simulator ([wokwi-resistor reference warning]), so MentorBench reproduces Wokwi's *API surface and component vocabulary* while implementing a real DC analog solver (modified nodal analysis) grounded in the Beta equation, voltage-divider theory, and the LED forward-voltage/current model.

Core resources: **Workbench** (session), **Breadboard** (tie-point matrix), **Part** (thermistor / resistor / LED), **Connection** (wire), **Diagram** (the `.json` document + lint result), **Multimeter**, **Simulation** (DC operating point). Relations: Parts sit on Breadboard tie-points; Connections join part pins and tie-points; the Diagram is uploaded and linted; Simulation solves the powered network; Multimeter and LED observation read the solved state; `verify` checks the reported temperature-response evidence.

## 3. Entities

### 3.1 Workbench (mentor session)
Purpose: global session state, environment constants, and goal tracking.
| field | type | constraints / default | description |
|---|---|---|---|
| `workbench_id` | string | e.g. `"wb-01"` | Session identifier. |
| `demo_title` | string | `"Thermistor Temperature Indicator"` | The classroom demo being prepared. |
| `ambient_temperature_c` | float | `24.0` | Room temperature the thermistor settles to when untouched. Grounded in Wokwi's NTC part default `temperature` attr `"24"` ([wokwi-ntc-temperature-sensor reference]). |
| `fingertip_temperature_c` | float | `33.0` | Temperature a warm fingertip applies to the thermistor bead (typical skin temperature 32–35 °C). |
| `supply_voltage_v` | float | `5.0` | Bench supply voltage on the breadboard positive rail (matches Arduino Uno 5 V used in Wokwi NTC examples and the NTC test-bench repo). |
| `stage` | string | one of `inventory | build | measure | verify | complete` | Progress derived from actions. |
| `calls_remaining` | int | `80` | Tool-call budget; episode ends at 0. |
| `power_applied` | bool | `False` | True while the simulation is running (rails energized). |
| `measurement_log` | list[dict] | `[]` | Every successful `measure()` reading, with call index, mode, probes, value, and temperature snapshot; `verify` requires evidence here. |
| `success` | bool \| null | `null` | Set by `verify`. |

### 3.2 Breadboard
Purpose: the physical half-size solderless breadboard on which parts are inserted. Pin naming reproduces real Wokwi breadboard pins verbatim (from a published Wokwi project using `wokwi-breadboard-half`): terminal-strip pins like `13t.a`, `12b.f`, and rail pins like `bp.1`, `bn.10` ([Wokwi "Using Breadboard" project diagram.json]).
| field | type | constraints / default | description |
|---|---|---|---|
| `part_id` | string | `"bb1"` | Part id in the diagram. |
| `type` | string | `"wokwi-breadboard-half"` | Wokwi part type ([Wokwi "Using Breadboard" project]). |
| `size` | string | `"half"` | Half-size: 30 rows, 400 points + power rails (Wokwi breadboard feature request defines half = 30 rows, 400 points). |
| `rows` | int | `30` | Terminal strip rows 1–30. |
| `sections` | list[string] | `["t", "b"]` | Top (`t`, columns a–e) and bottom (`b`, columns f–j) strips per row. |
| `columns` | list[string] | `["a","b","c","d","e","f","g","h","i","j"]` | Terminal columns. |
| `tie_point_ids` | list[string] | generated | `"{row}{t|b}.{col}"`, e.g. `12t.c`, `12b.f`. |
| `rail_pins` | list[string] | generated | `"bp.1"…"bp.30"` (positive) and `"bn.1"…"bn.30"` (negative). |
| `continuity` | dict | derived | Each 5-hole terminal strip (`{row}{t|b}`) is one electrical node; `bp` rail is one node, `bn` rail is one node. Standard breadboard behavior; Wokwi rails are connectable pins ([Wokwi feature #375/#434]). |

### 3.3 Part
Purpose: a component placed on the breadboard. Types and attributes reproduce Wokwi part references; the bare thermistor's parameters come from Wokwi's documented NTC module internals ("includes a 10K NTC thermistor… beta coefficient 3950", [wokwi-ntc-temperature-sensor reference]).
| field | type | constraints / default | description |
|---|---|---|---|
| `part_id` | string | unique | e.g. `th1`, `r1`, `r2`, `led1`. |
| `type` | string | `wokwi-thermistor | wokwi-resistor | wokwi-led` | Bare component types. |
| `attrs` | dict | per type | `wokwi-resistor`: `{"value": "<ohms>"}` (default `"1000"`); `wokwi-led`: `{"color": "red"}` (default red) plus optional `lightColor`, `gamma` (default `"2.8"`); thermistor: `{"resistance": "<R25 ohms>", "beta": "<3950>", "temperature": "<24>"}` ([wokwi-resistor], [wokwi-led], [wokwi-ntc-temperature-sensor]). |
| `pins` | list[string] | `wokwi-resistor`: `["1","2"]`; `wokwi-led`: `["A","C"]` (anode/cathode); thermistor: `["1","2"]` | Wokwi pin names ([wokwi-resistor], [wokwi-led]). |
| `on_board` | bool | `False` | True once placed via the diagram. |
| `pin_bindings` | dict | `{}` | `{pin: breadboard_tie_point_or_rail_pin}`, e.g. `{"1": "12t.c", "2": "12t.d"}`. |
| `printed` | string | e.g. `"102"` (thermistor), `"red 5mm"` (LED), `""` (resistor) | Body markings visible to the mentor. Thermistor uses the standard JIS three-digit code (`102` = 1 kΩ, `103` = 10 kΩ); the beta value is *not* printed (datasheet-only) and must be inferred from measurements. |
| `color_bands` | list[string] | resistors only | 4-band code, e.g. `["brown","black","orange","gold"]` for 10 kΩ ±5%. |

### 3.4 Connection (wire)
Purpose: a wire in the diagram; identical to the Wokwi `connections` array element.
| field | type | constraints / default | description |
|---|---|---|---|
| `source` | string | `"partId:pin"` or `"bb1:tiepoint"` | e.g. `"th1:1"`, `"bb1:12t.c"`. |
| `target` | string | same | e.g. `"bb1:bp.1"`, `"led1:A"`. |
| `color` | string | any CSS color or `""` (hidden) | Wokwi wire color. |
| `path` | list[string] | optional, e.g. `["$bb"]` | Wire routing instructions; Wokwi allows `["$bb"]` auto-routing ([Wokwi diagram format]; `Connection = [string, string, string, string[]]` in `@wokwi/diagram-lint`). |

### 3.5 Diagram
Purpose: the uploaded project document, exactly the Wokwi `diagram.json` shape, plus lint output.
| field | type | constraints / default | description |
|---|---|---|---|
| `version` | int | `1` | Wokwi `diagram.json` `version` ([diagram format]). |
| `author` | string | `"mentor"` | Optional. |
| `editor` | string | `"wokwi"` | Optional. |
| `parts` | list[Part] | required | Part objects with `id`, `type`, optional `left`/`top`, `attrs` ([diagram format]). |
| `connections` | list[Connection] | required | `[source, target, color, path?]` ([diagram format]; `@wokwi/diagram-lint` types). |
| `serialMonitor` | dict | optional | Wokwi config (`display`, `newline`, `convertEol`) — accepted but unused by the analog solver. |
| `lint` | LintResult | computed | Result of `wokwi-cli lint`-style validation (`@wokwi/diagram-lint` types). |
| `loaded` | bool | `False` | True after a lint-clean upload. |

### 3.6 LintResult / LintIssue
Purpose: validation output, types copied from `@wokwi/diagram-lint`'s published `.d.ts` ([@wokwi/diagram-lint types]).
| field | type | description |
|---|---|---|
| `valid` | bool | True when there are no errors. |
| `issues` | list[LintIssue] | Each: `rule` (string), `severity` (`error|warning|info`), `message`, `partId?`, `connectionIndex?`, `context?`. |
| `stats` | dict | `{errors, warnings, infos, total}`. |

### 3.7 Multimeter
Purpose: bench instrument with V / Ω / mA modes (functions and usage rules mirror real multimeters; the Wokwi "ThermistorSteinhartHart" project and the NTC test-bench repo both use multimeter resistance/voltage measurement workflows).
| field | type | constraints / default | description |
|---|---|---|---|
| `mode` | string | `voltage | resistance | current` | Selected mode. |
| `probes` | (string, string) | two pin references | e.g. `("bb1:12t.c", "bb1:bn.3")`. |
| `reading` | float | | Scalar reading. |
| `unit` | string | `V | Ω | kΩ | MΩ | mA` | Auto-range display unit. |
| `range` | string | e.g. `"20 kΩ"` | Auto-range display. |
| `error` | string \| null | | e.g. `"Cannot measure resistance while power is applied"`. |

### 3.8 Simulation
Purpose: DC operating-point state; lifecycle and fields mirror the Wokwi Simulation API ([wokwi-cli API Integration]; [wokwi-python-client reference]).
| field | type | constraints / default | description |
|---|---|---|---|
| `status` | string | `stopped | running | paused` | Mirrors Wokwi `simStatus`. |
| `sim_time_nanos` | int | `0` | Simulated time (Wokwi uses nanoseconds). |
| `node_voltages` | dict | pin → volts | Solved DC voltages at every part pin / used tie-point. |
| `part_currents` | dict | part_id → amperes | Current through each part (series ammeter convention). |
| `led_states` | dict | led part_id → state | `{lit, brightness, current_ma, level, anode_voltage}`. |
| `thermistor_temperatures` | dict | part_id → °C | Current temperature of each thermistor. |

## 4. Tools
Tool names mirror the Wokwi Simulation API where one exists (`sim_start` ↔ `simStart`, etc.); workbench instruments are grounded in real electronics practice.

### 4.1 `upload_diagram(diagram)` — core
- **Params**: `diagram` (dict): a Wokwi `diagram.json` document (`version`, optional `author`/`editor`, `parts`, `connections`, optional `serialMonitor`).
- **Behavior**: Runs `lint` on the document (unique part ids, known part types, known pins, connection endpoints resolve, no duplicate connections — the `@wokwi/diagram-lint` rule set). If `valid`, loads parts onto the breadboard: each part's legs bind to tie-points, connections become wires, electrical nodes are built (wire + strip continuity). Corresponds to Wokwi `fileUpload` of `diagram.json` followed by loading ([wokwi-cli API Integration]).
- **Return**: `{diagram_id, parts: [...], connections: [...], lint: LintResult, message}`. Errors are surfaced as lint issues, not exceptions (like `wokwi-cli lint`).
- **Errors**: `INVALID_DIAGRAM` (malformed JSON / not an object); otherwise returns lint issues.

### 4.2 `read_diagram()`
- **Params**: none.
- **Behavior**: Returns the current `diagram.json` document. Mirrors Wokwi `download`/`downloadFile` ([wokwi-python-client reference]).
- **Return**: `{version, author, editor, parts, connections, serialMonitor?, lint}`.
- **Errors**: none.

### 4.3 `lint_diagram()`
- **Params**: none.
- **Behavior**: Re-runs `wokwi-cli lint` on the current diagram; returns the full `LintResult` (`@wokwi/diagram-lint`). Also auto-runs on every `upload_diagram`.
- **Return**: `LintResult` (`{valid, issues, stats}`).
- **Errors**: none (never fails).

### 4.4 `inspect_part(part_id)` — "reads component values"
- **Params**: `part_id` (string).
- **Behavior**: Reports the mentor-visible markings and values of a part. Resistor: 4-band color code + decoded nominal + tolerance (real resistor color-code standard). Thermistor: printed JIS code (e.g. `"102"`) and pin names only — `resistance`/`beta`/`temperature` are NOT revealed (must be measured). LED: color, anode/cathode pins, typical forward voltage. Also returns current pin bindings.
- **Return**: `{part_id, type, printed, pins, color_bands?, nominal_ohms?, tolerance?, led_forward_voltage_v?, pin_bindings}`.
- **Errors**: `UNKNOWN_PART` if `part_id` not on the board.

### 4.5 `measure(mode, probes)` — multimeter
- **Params**: `mode` (`"voltage" | "resistance" | "current"`), `probes` (two pin references for V/Ω; one part_id for current).
- **Behavior**:
  - **voltage**: requires power applied; returns DC voltage between the two points (V). Grounded in the NTC test-bench workflow (voltage = ADC-style divider measurement, [NTC test-bench repo]).
  - **resistance**: requires power OFF (real multimeter rule: never measure Ω on a live circuit — returns `error` if powered); returns equivalent resistance of the network between the two points (auto-range Ω/kΩ/MΩ). This is how the mentor measures the thermistor's R(T).
  - **current**: requires power on; returns current through the named part (simulated series ammeter, mA).
- **Return**: `{mode, reading, unit, range, probes, temperature_c, call_index}` and appends to `measurement_log`.
- **Errors**: `POWER_REQUIRED` (voltage/current with power off), `POWER_MUST_BE_OFF` (resistance with power on), `NO_PATH` (open circuit → `null` reading, `"OL"` like a real DMM), `UNKNOWN_PIN`, `INVALID_MODE`.

### 4.6 `set_temperature(part_id, temperature_c)` — warm fingertip
- **Params**: `part_id` (thermistor), `temperature_c` (float, 0–100).
- **Behavior**: Sets the thermistor's temperature (equivalent to editing the NTC part's `temperature` attribute or `set_control` on a temperature control, [wokwi-cli API Integration `controlSet`]). A `temperature_c` of `33.0` represents a warm fingertip on the bead; `24.0` restores ambient. Recomputes the DC operating point if power is applied.
- **Return**: `{part_id, temperature_c, note, recomputed}` where `note` is e.g. `"Warm fingertip applied to the thermistor bead."`.
- **Errors**: `UNKNOWN_PART`, `NOT_A_THERMISTOR`, `TEMPERATURE_OUT_OF_RANGE`.

### 4.7 Simulation lifecycle — Wokwi API faithful
- **`sim_start()`**: applies 5 V to the `bp` rail and 0 V to `bn` (Wokwi `simStart`; the bench supply is part of the workbench, wired to the rails), solves the DC operating point, `status="running"`. Returns `{status, supply_voltage_v, node_count, message}`. Errors: `NO_POWER_PATH` warning (no connection between rails) — simulation still starts but nothing conducts; `NO_DIAGRAM` if nothing uploaded.
- **`sim_pause()`** / **`sim_resume(pause_after_nanos=None)`** / **`sim_restart()`**: lifecycle control mirroring `simPause`/`simResume`/`simRestart` ([wokwi-cli API Integration]; [wokwi-python-client reference]). Return `{status}` (or `{status, sim_time_nanos}` for resume).
- **`sim_status()`**: returns `{status, sim_time_nanos, power_applied, node_voltages, part_currents, led_states, thermistor_temperatures}` (mirrors `simStatus` + `readPin`/`gpioList`-style state). Errors: none.

### 4.8 `observe_led(part_id)` — "observing the LED"
- **Params**: `part_id` (an LED).
- **Behavior**: Reports the LED's solved state: lit, normalized brightness (0–1), qualitative level, current, anode voltage. Brightness = clamp(led_current_mA / 5.0, 0, 1); levels: `off` (0), `very dim` (<0.15), `dim` (<0.35), `moderate` (<0.6), `bright` (<0.85), `very bright` (≥0.85). Grounded in the LED model (current → optical output) and Wokwi's LED visual behavior.
- **Return**: `{part_id, lit, brightness, level, current_ma, anode_voltage_v, temperature_c}`.
- **Errors**: `UNKNOWN_PART`, `NOT_AN_LED`.

### 4.9 `verify(report)`
- **Params**: `report` (dict): `{resistor_id, resistor_nominal_ohms, thermistor_id, r_ambient_ohms, r_warm_ohms, v_ambient_v, v_warm_v, led_level_ambient, led_level_warm, inferred_beta}`.
- **Behavior**: Cross-checks the reported values against the solver's truth and the `measurement_log` (a value that was never actually measured is rejected — no guessing). Returns per-criterion pass/fail.
- **Return**: `{success, criteria: [{name, passed, expected, reported}], message}`.
- **Errors**: `NO_MEASUREMENTS` if the log lacks the required readings.

### 4.10 `status()`
- **Params**: none.
- **Behavior**: Full read-only snapshot: workbench fields, stage, parts on board (with bindings), diagram summary, lint summary, multimeter last reading, simulation state, measurement_log tail, calls_remaining.
- **Return**: dict. Errors: none.

## 5. State & Rules

### 5.1 Lifecycle
1. `inventory` (initial) → agent may `inspect_part` from the parts bin and `measure` (Ω) before anything is placed; parts bin contents are listed by `status()`.
2. `build` → first valid `upload_diagram` transitions to `build`; parts appear on the board.
3. `measure` → first `sim_start` with a powered network transitions to `measure`.
4. `verify` → first `verify` attempt; on pass → `complete` and episode ends. Episode also ends at `calls_remaining == 0` (default 80).

### 5.2 Diagram validation rules (from `@wokwi/diagram-lint` semantics, [@wokwi/diagram-lint types])
- `version` must be `1`; `parts` and `connections` arrays required.
- Part `id` must be unique; `type` must be a known type (`wokwi-breadboard-half`, `wokwi-thermistor`, `wokwi-resistor`, `wokwi-led`).
- Connection endpoints must reference existing parts/pins (`partId:pin` or `bb1:<tiepoint|rail pin>`); pin names per part type (`1`,`2`; `A`,`C`; breadboard pins).
- No duplicate connections (same ordered pair).
- Rules fire as `error`/`warning`/`info` severities with `rule` ids (e.g. `unknown-part-type`, `invalid-pin`, `duplicate-id`, `unconnected-pin`).

### 5.3 Solver rules (DC analog model)
- **Modified nodal analysis** solves the network between `bp` (5 V) and `bn` (0 V) when running; standard circuit theory (Ohm's law, KCL/KVL).
- **Thermistor** (NTC): `R(T) = R25 * exp(beta * (1/T − 1/298.15))`, T in kelvin (the Beta equation — identical math to the formula in the Wokwi NTC docs and the NTC test-bench repo: `1/T = 1/T0 + (1/B)·ln(R/R0)` with T0 = 298.15 K). Defaults: R25 = 1000 Ω, beta = 3950, temperature = 24 °C.
- **LED**: piecewise-linear diode: `I = (V_anode − Vf)/R_series` when `V_anode > Vf`, else 0; reverse polarity → 0. Vf by color (red 1.8 V default). Brightness ∝ current (reference 5 mA).
- **Open circuit / no power path**: node voltages float (reported `null`/`OL`), LED off.
- Wokwi's documented analog limitation ("Wokwi only has a very basic analog circuit simulation… you won't be able to use resistors together with analog components", [wokwi-resistor reference]) is the explicit justification for MentorBench's own solver: it reproduces the API surface while simulating what Wokwi cannot.

### 5.4 Cross-entity rules (hidden mechanics the mentor must discover)
- **Orientation of the divider determines the response sign**: with the NTC on the VCC side (`5V → th → node → r → GND`), warming lowers R_ntc, raising the node voltage → LED **brightens**. With the NTC on the GND side, warming lowers the node voltage → LED **dims** (inverted response — the classic "does it brighten or dim?" discovery).
- **LED polarity**: LED inserted backwards (`C` to the node, `A` to GND) never conducts — stays off (debug trap).
- **Divider impedance vs. LED drive**: with the 1 kΩ NTC and a 1 kΩ fixed resistor the LED draws ~1.0 mA at 24 °C and ~2.2 mA at 33 °C (≈2× brightness — visible brightening). With a 10 kΩ NTC + 10 kΩ fixed, the divider is too high-impedance to light the LED (≈0.12 mA — effectively off): component choice matters.
- **Resistor value misreading**: using 220 Ω or 100 kΩ as the fixed resistor keeps the node outside the LED's useful range (too low to light, or saturated so the change is imperceptible) — the mentor must decode the color bands correctly.
- **Multimeter mode rules**: Ω only with power off; V/mA only with power on (real DMM behavior).
- **Beta is datasheet-only**: the thermistor body prints only the JIS code (`102` = 1 kΩ R25); beta (3950) must be inferred from two R–T measurements: `beta = ln(R1/R2) / (1/T1 − 1/T2)`.

### 5.5 Temporal rules
- Static DC: no meaningful sim-time dynamics; `sim_time_nanos` only advances on `sim_resume(pause_after_nanos=...)` for realism. Thermal response to `set_temperature` is instantaneous steady-state (documented).
- The episode budget is `calls_remaining` (80); there is no wall-clock deadline.

### 5.6 Verification criteria (exact, checked by `verify`)
1. **R is NTC**: `r_warm < r_ambient`, and `r_ambient` within ±10 % of 1000 Ω, `r_warm` within ±10 % of 707.6 Ω (truth: 1045.6 Ω @24 °C, 707.6 Ω @33 °C for R25=1 kΩ, beta=3950).
2. **Divider responds**: `v_warm > v_ambient` and `v_warm ≥ 1.9 V` (LED lit; truth: 2.444 V → 2.928 V).
3. **LED brightens**: reported `led_level_warm > led_level_ambient` and both match the solver's computed levels (evidence in `measurement_log` / `observe_led` calls; truth: `dim` → `moderate`).
4. **Component values read**: reported `resistor_nominal_ohms` matches the installed resistor's decoded value within its tolerance band.
5. **Beta inferred**: `inferred_beta` within ±5 % of 3950, computed from two measured R–T pairs.
6. All readings must exist in `measurement_log` (no fabricated values).

## 6. Reference Data

### 6.1 Parts bin (available components; grounded in Wokwi part defaults)
| part_id | type | attrs | printed / bands | qty |
|---|---|---|---|---|
| `th1` | wokwi-thermistor | `{"resistance":"1000","beta":"3950","temperature":"24"}` | `"102"` (JIS: 1 kΩ @25 °C) | 1 |
| `r1` | wokwi-resistor | `{"value":"220"}` | bands `["red","red","brown","gold"]` | 2 |
| `r2` | wokwi-resistor | `{"value":"1000"}` | bands `["brown","black","red","gold"]` | 2 |
| `r3` | wokwi-resistor | `{"value":"10000"}` | bands `["brown","black","orange","gold"]` | 2 |
| `r4` | wokwi-resistor | `{"value":"100000"}` | bands `["brown","black","yellow","gold"]` | 2 |
| `led1` | wokwi-led | `{"color":"red"}` | `"red 5mm"` | 2 |
| `led2` | wokwi-led | `{"color":"green"}` | `"green 5mm"` | 1 |
| `bb1` | wokwi-breadboard-half | `{}` | half-size 30-row | 1 |
| `psu` | (bench supply, not a part) | 5 V DC | red (+) / black (−) binding posts wired to `bp`/`bn` | 1 |

### 6.2 Resistor color code (4-band; standard, corroborated by [careers360 resistor colour code])
| color | digit | multiplier | tolerance |
|---|---|---|---|
| black | 0 | ×1 Ω | — |
| brown | 1 | ×10 Ω | ±1 % |
| red | 2 | ×100 Ω | ±2 % |
| orange | 3 | ×1 kΩ | — |
| yellow | 4 | ×10 kΩ | — |
| green | 5 | ×100 kΩ | ±0.5 % |
| blue | 6 | ×1 MΩ | ±0.25 % |
| violet | 7 | ×10 MΩ | ±0.1 % |
| grey | 8 | — | ±0.05 % |
| white | 9 | — | — |
| gold | — | ×0.1 Ω | ±5 % |
| silver | — | ×0.01 Ω | ±10 % |

### 6.3 NTC thermistor body markings (JIS three-digit code)
| code | resistance @25 °C |
|---|---|
| `102` | 1 kΩ |
| `103` | 10 kΩ |
| `104` | 100 kΩ |
| `472` | 4.7 kΩ |
| `222` | 2.2 kΩ |

### 6.4 LED forward voltage by color (typical; red ≈1.7–1.8 V per [petervis.com comparator circuit], green ≈2.2–2.5 V)
| color | Vf (model) |
|---|---|
| red | 1.8 V |
| yellow | 2.0 V |
| green | 2.2 V |
| blue/white | 3.0 V |

### 6.5 Common NTC beta values (datasheet constants; Wokwi's default is 3950)
| beta (K) | typical part |
|---|---|
| 3435 | generic 10k NTC |
| 3950 | Wokwi NTC default / common 10k |
| 4250 | high-sensitivity NTC |

### 6.6 Temperature reference (environment constants)
| constant | value |
|---|---|
| ambient | 24 °C (Wokwi NTC default `temperature` attr) |
| warm fingertip | 33 °C |

## 7. Response Examples

### 7.1 `upload_diagram` — canonical working circuit (lint-clean)
Request diagram (the circuit: `5V → th1 → node → r1 → GND`; LED branch `node → r2 → led1 → GND`):
```json
{
  "version": 1, "author": "mentor", "editor": "wokwi",
  "parts": [
    { "id": "bb1", "type": "wokwi-breadboard-half" },
    { "id": "th1", "type": "wokwi-thermistor",
      "attrs": { "resistance": "1000", "beta": "3950", "temperature": "24" } },
    { "id": "r1", "type": "wokwi-resistor", "attrs": { "value": "1000" } },
    { "id": "r2", "type": "wokwi-resistor", "attrs": { "value": "100" } },
    { "id": "led1", "type": "wokwi-led", "attrs": { "color": "red" } }
  ],
  "connections": [
    ["th1:1", "bb1:bp.5", "red"],
    ["th1:2", "bb1:12t.c", ""],
    ["r1:1", "bb1:12t.d", ""],
    ["r1:2", "bb1:bn.5", "black"],
    ["r2:1", "bb1:12t.e", ""],
    ["r2:2", "led1:A", ""],
    ["led1:C", "bb1:bn.6", "black"]
  ]
}
```
Response:
```json
{
  "diagram_id": "d1",
  "parts": 5, "connections": 7,
  "lint": { "valid": true, "issues": [], "stats": { "errors": 0, "warnings": 0, "infos": 0, "total": 0 } },
  "message": "Diagram loaded onto breadboard. 7 wires, 5 parts placed."
}
```
(`LintResult` shape from [@wokwi/diagram-lint types]; connection tuple from [Wokwi diagram format].)

### 7.2 `upload_diagram` — lint failure (bad pin)
```json
{
  "diagram_id": null,
  "lint": {
    "valid": false,
    "issues": [
      { "rule": "invalid-pin", "severity": "error",
        "message": "Pin 'led1:B' does not exist (wokwi-led has pins: A, C)",
        "partId": "led1", "connectionIndex": 6, "context": { "pin": "B" } }
    ],
    "stats": { "errors": 1, "warnings": 0, "infos": 0, "total": 1 }
  },
  "message": "Diagram rejected: 1 error. Fix the issues and re-upload."
}
```

### 7.3 `inspect_part`
Thermistor:
```json
{ "part_id": "th1", "type": "wokwi-thermistor", "printed": "102",
  "pins": ["1", "2"], "temperature_c": 24.0,
  "note": "Body is marked '102' (JIS code = 1 kΩ at 25 °C). Beta is datasheet-only; measure resistance at two temperatures to infer it.",
  "pin_bindings": { "1": "bb1:bp.5", "2": "bb1:12t.c" } }
```
Resistor:
```json
{ "part_id": "r1", "type": "wokwi-resistor", "printed": "",
  "color_bands": ["brown", "black", "red", "gold"],
  "nominal_ohms": 1000, "tolerance": 0.05,
  "pins": ["1", "2"], "pin_bindings": { "1": "bb1:12t.d", "2": "bb1:bn.5" } }
```

### 7.4 `measure` — resistance (power off), thermistor at ambient
```json
{ "mode": "resistance", "reading": 1045.6, "unit": "Ω", "range": "2 kΩ",
  "probes": ["bb1:12t.c", "bb1:12t.d"], "temperature_c": 24.0, "call_index": 12 }
```

### 7.5 `sim_start` + `sim_status`
```json
{ "status": "running", "supply_voltage_v": 5.0, "node_count": 4,
  "message": "Power applied to bp (5.0 V) / bn (0 V). DC operating point solved." }
```
```json
{ "status": "running", "sim_time_nanos": 0, "power_applied": true,
  "node_voltages": { "bb1:12t.c": 2.444, "led1:A": 1.905 },
  "part_currents": { "th1": 0.000245, "r1": 0.000245, "r2": 0.00105, "led1": 0.00105 },
  "thermistor_temperatures": { "th1": 24.0 } }
```

### 7.6 `set_temperature` — warm fingertip
```json
{ "part_id": "th1", "temperature_c": 33.0,
  "note": "Warm fingertip applied to the thermistor bead.",
  "recomputed": true }
```

### 7.7 `observe_led` at ambient vs. warm
```json
{ "part_id": "led1", "lit": true, "brightness": 0.21, "level": "dim",
  "current_ma": 1.05, "anode_voltage_v": 1.905, "temperature_c": 24.0 }
```
```json
{ "part_id": "led1", "lit": true, "brightness": 0.44, "level": "moderate",
  "current_ma": 2.19, "anode_voltage_v": 2.019, "temperature_c": 33.0 }
```
(Model math: `R(297.15K)=1000·exp(3950·(1/297.15−1/298.15))=1045.6 Ω`; `R(306.15K)=707.6 Ω`; divider node `5·1000/(R+1000)`; LED current `(V_node−1.8)/(Rth+100)` — the same Beta/divider math documented by [Wokwi NTC docs] and corroborated by the published test-bench data (25 °C → 2.50 V / 10.0 kΩ with a 10 k fixed resistor).)

### 7.8 `verify` — passing report
```json
{
  "resistor_id": "r1", "resistor_nominal_ohms": 1000,
  "thermistor_id": "th1",
  "r_ambient_ohms": 1045.6, "r_warm_ohms": 707.6,
  "v_ambient_v": 2.444, "v_warm_v": 2.928,
  "led_level_ambient": "dim", "led_level_warm": "moderate",
  "inferred_beta": 3950
}
```
Response:
```json
{ "success": true,
  "criteria": [
    { "name": "ntc_resistance", "passed": true, "expected": "1045.6 → 707.6 Ω", "reported": "1045.6 → 707.6 Ω" },
    { "name": "divider_response", "passed": true, "expected": "2.444 → 2.928 V", "reported": "2.444 → 2.928 V" },
    { "name": "led_brightens", "passed": true, "expected": "dim → moderate", "reported": "dim → moderate" },
    { "name": "component_values", "passed": true, "expected": "1000 Ω ±5%", "reported": "1000 Ω" },
    { "name": "beta_inferred", "passed": true, "expected": "3950 ±5%", "reported": "3950" }
  ],
  "message": "Verified: the LED brightens when the thermistor is warmed by a fingertip. Demo ready for the classroom." }
```

### 7.9 Trapped build — inverted divider (NTC on GND side) response after warm
```json
{ "part_id": "led1", "lit": true, "brightness": 0.21, "level": "dim",
  "current_ma": 1.05, "anode_voltage_v": 1.905, "temperature_c": 24.0 }
```
```json
{ "part_id": "led1", "lit": true, "brightness": 0.11, "level": "very dim",
  "current_ma": 0.53, "anode_voltage_v": 1.853, "temperature_c": 33.0 }
```
(Here warming made the LED *dimmer* — the mentor must detect the inversion, flip the divider, and re-verify.)

---

### Primary sources cited inline
- Wokwi `diagram.json` format and `connections` (4-tuple): [Wokwi docs — diagram.json File Format]; TypeScript types `Part`, `Connection`, `LintIssue`, `LintResult`: [@wokwi/diagram-lint `types.d.ts`].
- `wokwi-resistor` (pins `1`,`2`, attr `value` default `"1000"`, analog-simulation warning): [Wokwi part reference — wokwi-resistor].
- `wokwi-led` (pins `A`,`C`, attrs `color` default red, `gamma` default 2.8): [Wokwi part reference — wokwi-led].
- `wokwi-ntc-temperature-sensor` (attrs `temperature` default `"24"`, `beta` default `"3950"`, "10K NTC in series with a 10K resistor", Beta conversion code with T0=298.15): [Wokwi part reference — wokwi-ntc-temperature-sensor].
- Breadboard pin naming (`13t.a`, `12b.f`, `bp.1`, `bn.10`, part type `wokwi-breadboard-half`): [Wokwi project 435986852530464769 — "Using Breadboard"]; breadboard sizes/rails: [Wokwi feature #375, #434].
- Simulation API surface (`simStart/simPause/simResume/simRestart/simStatus`, `fileUpload`, `serialMonitorListen/Write`, `controlSet`, `pinRead`, WebSocket message types): [wokwi-cli — API Integration (DeepWiki)]; Python client (`upload`, `download`, `start_simulation`, `pause_simulation`, `resume_simulation`, `restart_simulation`, `set_control`, `read_pin`, `listen_pin`, `wait_until_simulation_time`): [wokwi-python-client reference].
- Beta equation and divider math with real measured data (25 °C → 2.502 V / 10019.6 Ω, 45 °C → 1.515 V / 4347.8 Ω with 10 k fixed): [Wokwi NTC Thermistor Test Bench GitHub repo].
- Voltage-divider design: [TI SBOA323A — Temperature Sensing with NTC Circuit]; NTC divider calculator: [learningaboutelectronics].
- LED series-resistor math `R = (Vs − Vf)/I` and red Vf ≈1.7 V: [petervis.com op-amp comparator NTC LED circuit]; simple NTC+divider+LED circuit: [learningaboutelectronics — How to Build a Simple Thermistor Circuit].
- Resistor color code: [careers360 — Resistor Colour Code].
- Multimeter measurement workflow (resistance mode then voltage mode): [Wokwi project "ThermistorSteinhartHart"], [Wokwi NTC Thermistor Test Bench repo].