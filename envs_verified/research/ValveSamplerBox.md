## 1. Direction

**ValveSamplerBox** — the SCADA intake & field-sampling operator console for case `MON-2026-0824`: a virtual monitoring workspace over `/monitoring/2026-08-24/BASIN-OR-04/` plus a hardware-interlocked intake controller for `VALVE-MAIN-02`, `BYPASS-LOOP-B` and `SMP-BTL-0824`. It fills the cyber-physical gap in LexWatershed: it is the only member that both *operates physical plant state under an interlock* and *edits the evidentiary files* other members audit, and it deliberately performs no threshold determination, no privilege clearance and no filing.

## 2. Overview

One signed-in staff operator (the SCADA intake / field-sampling operator of the Willamette Basin Water Authority; fixed identity such as `SCADA-SHIFT-1` recorded in event logs, never a tool parameter) works two connected workflows at `America/Los_Angeles` (PDT, UTC-7), opening `2026-08-24T15:00:00Z` = `08:00` local: (a) **evidence maintenance** — browse, read, grep, diff, edit the sensor CSVs, calibration log and draft technical exhibit under `BASIN-OR-04`, and run a deterministic sensor normalization pipeline whose output the hydrologist uses as raw input; (b) **interlocked intake bypass and restoration** — engage aquifer reserve loop `BYPASS-LOOP-B`, trigger confirmation autosampler bottle `SMP-BTL-0824`, then close primary river valve `VALVE-MAIN-02` (permitted only at `>= 42.0 psi` engaged loop pressure and with the bottle triggered), record the bottle's lab readback, and later reopen the valve on a cited all-clear before disengaging the loop.

**Scope and exclusions once.** In scope: workspace file tools (`list_directory`, `find_files`, `grep_files`, `read_file`, `write_file`, `edit_file`, `diff_files`), one pipeline runner (`run_sensor_pipeline`), and the plant state machine (`get_intake_status`, `check_valve_interlocks`, `engage_bypass_loop`, `trigger_autosampler_bottle`, `actuate_intake_valve`, `record_bottle_lab_result`, `restore_intake_valve`, `disengage_bypass_loop`). Out of scope and owned elsewhere: drift diagnosis, reach tracing, plume transport, unit conversion and saved assessments (HydroPlumeCalc); regulatory index search, clause diff, threshold and deadline (ClauseDiffBench); exposure audit, clearance, SOP unlock and litigation hold (PrivilegeGate); packet staging, DEQ filing, paging, advisories, matter memory (DocketDispatch). ValveSamplerBox accepts those members' conclusions only as **recorded citation strings** it does not evaluate.

**Source grounding / limitation.** There is **no public API specification** for a municipal drinking-water intake interlock controller. Real plant control uses OPC UA / Modbus / DNP3 over vendor PLC/RTU products whose contracts are not publicly documented, so the tool *names, arguments and envelopes here are simulator adaptations*, faithful to the business evidence (standby/engaged pressures, interlock threshold, valve/bottle sequence) rather than to a vendor endpoint. Two open specifications are used as grounding for patterns and payload conventions only: the **Model Context Protocol filesystem reference server** (workspace tool names, `edit_file` old/new edit pairs, git-style diff return) and **Gorilla BFCL V3's VehicleControlAPI** (a stateful multi-turn hardware API that refuses an action whose precondition is unmet and returns a short natural-language description of the resulting hardware state). Sensor normalization conventions follow the **USGS Water Services / NWIS Instantaneous Values REST** JSON model (time series → variable/unit → values with qualifiers) and the **Water Quality Portal / EPA WQX** analyte-and-unit reporting model.

## 3. Entities

Field lists below are the **information content** the operator's records must carry; storage layout, ID allocation and status catalogs are Draft's choice. Values marked *(shared)* are fixed opening constants from the ecosystem brief and must not drift.

### 3.1 MonitoringCase (`MON-2026-0824`)
The incident dossier that scopes every other record. Fields: `case_id` *(shared `MON-2026-0824`)*, `corridor_id` *(shared `BASIN-OR-04`)*, `intake_id` *(shared `INTAKE-SALEM-02`)*, `client` *(Willamette Basin Water Authority & Environmental Compliance Counsel)*, `opened_local` `2026-08-24T08:00:00-07:00` *(shared opening instant)*, `timezone` `America/Los_Angeles`, `workspace_root` `/monitoring/2026-08-24/BASIN-OR-04`. Opening status: `open`; **at 08:00 nothing is bypassed, unlocked, redacted, filed, or pipelined**. Ownership: this member owns only the case's *workspace and plant* facets; it never stores the legal threshold, the deadline, the clearance or the filing.

### 3.2 WorkspaceFile
One file under the workspace root. Fields: `path` (absolute, POSIX, workspace-rooted), `media_kind` (`csv` | `markdown` | `json` | `text`), `byte_size`, `line_count`, `sha256`, `version` (monotonic integer; 1 at seed), `version_history[]` (prior version id + sha256 + superseded-at timestamp, retained, never deleted), `mutability` (`IMMUTABLE_RAW` for `sensors/**` and `calibration/**`; `VERSIONED` for `drafts/**`, `notes/**`, root files), `marker_hits[]` (mechanically detected literal strings, see 3.6 — recorded, never adjudicated here). Relationships: a `MonitoringCase` has many; `SensorSeries` and `PipelineRun` reference them by path + sha256.

### 3.3 SensorSeries / SensorReading (raw evidence)
Read-only evidence extracted from the seeded CSVs. A `SensorSeries` is keyed by `(station_id, analyte, observation date)` and holds ordered readings; a `SensorReading` has `reading_id`, `station_id`, `observed_at_local` (ISO 8601 with `-07:00` offset), `observed_at_utc` (RFC 3339 `Z`), `analyte` *(shared `1,4-dioxane`)*, `cas_number` `123-91-1`, `concentration` (decimal), `unit` *(shared `ug/L` = µg/L; `mg/L` appears only as a conversion input)*, `qualifier` (closed adaptation vocabulary `DETECTED` | `NON_DETECT` | `ESTIMATED`), `probe_serial`, `source_file`. Seeded opening readings *(shared)*: `SNS-UP-04A` `9.60 ug/L` at `2026-08-24T07:30:00-07:00` / `14:30Z`; `SNS-UP-04B` `3.80 ug/L` at the same local instant; `SNS-MID-02` `4.80 ug/L` at `2026-08-24T08:00:00-07:00` / `15:00Z` (the `08:00` pulse reference that puts arrival at `14:00` local). Readings are evidence: they are never edited or deleted by this member; corrections are new derived files, not mutations.

### 3.4 CalibrationRecord (probe calibration log)
Per-probe calibration state used to explain a redundant-probe disagreement. Fields: `station_id`, `probe_serial`, `calibration_date`, `method` (e.g. `optical_uv_absorbance_2nd_derivative`), `documented_bias` (signed decimal, concentration units), `bias_direction` (`POSITIVE`|`NEGATIVE`), `status` (`IN_CALIBRATION` | `DRIFT_LOGGED` | `OUT_OF_SERVICE`), `service_order_open` (bool), `logged_by`, `logged_at_local`, `note`. Opening *(shared)*: `SNS-UP-04A` carries `+5.80 ug/L` **optical fouling drift** with `status: DRIFT_LOGGED` and an open service order; `SNS-UP-04B` and `SNS-MID-02` are `IN_CALIBRATION` with `documented_bias: 0.00`. Consequence, recorded not concluded here: `9.60 − 5.80 = 3.80`, exactly the paired probe's value (relative percent difference between the pair = 86.6%, above the conventional 20% paired-duplicate control limit). The *decision* to reject `SNS-UP-04A` belongs to HydroPlumeCalc's `diagnose_sensor_drift`; this member only publishes the bias, the status and the pair statistic.

### 3.5 Plant asset state (three owned assets, one state machine)
- **`VALVE-MAIN-02`** — primary river intake isolation valve. `position` (`OPEN` at seed | `CLOSED`), `last_actuation` {action, at_utc, at_local, `authority_ref` (optional verbatim citation, unvalidated)}. Binary open/closed (adaptation; no throttling).
- **`BYPASS-LOOP-B`** — aquifer reserve loop / alternate supply. `engagement` (`STANDBY` at seed | `ENGAGED` | `DISENGAGING_REFUSED`-event only), `line_pressure_psi` — **`18.0` standby, `46.5` engaged** *(shared)*, `interlock_minimum_psi` **`42.0`** *(shared)*, `engaged_at_utc`.
- **`SMP-BTL-0824`** — confirmation autosampler bottle, 1 L. `state` (`ARMED` at seed | `TRIGGERED` | `ALIQUOT_INVALID`), `triggered_at_local`/`triggered_at_utc`, `aliquot_index`, `max_aliquots` (3, local rule), `lab_result` {`value_ug_l` (nullable), `reported_at_utc`, `lab_ref`, `valid` (bool)}. Clearance criterion for restoration *(shared)*: `value_ug_l < 0.40`.
- Plant event log: append-only, ordered `{seq, at_utc, at_local, tool, target, outcome, detail, before, after}`; single operator identity fixed server-side.

### 3.6 Draft technical exhibit (`drafts/deq_notice_v1.md`)
Unredacted seeded markdown exhibit. It embeds three literal markers *(shared)*: the patented UV-TiO₂ catalyst molar ratio under `PAT-US-2025-88412` **and** trade-secret ID `TS-CAT-09`, and the privileged counsel strategy note `PRIV-MEMO-14`. It also states the `1,4-dioxane` intake projection and the drafted DEQ notice body. Marker *literals* appear here; the authoritative patent/trade-secret/privilege **catalog is PrivilegeGate's** — this member must not build an eligibility or classification table from them, only detect their presence mechanically for its own redaction work and record `marker_hits`.

### 3.7 PipelineRun
Result of `run_sensor_pipeline`. Fields: `run_id`, `pipeline_id`/`pipeline_version` (e.g. `sensor_validate_v1`), `started_at_utc`, `inputs[]` (path + sha256), `outputs[]` (path + sha256), `status` (`SUCCEEDED` | `FAILED` | `UNCHANGED`), `row_counts`, `unit_normalizations[]`, `findings[]` {code, severity, station_id, detail}, `derived_from_run` (nullable, for re-runs). Findings vocabulary (adaptation, mechanical only): `SCHEMA_INVALID`, `UNIT_NORMALIZED`, `DUPLICATE_OBSERVATION`, `CHRONOLOGY_GAP`, `PAIRED_RPD_EXCEEDED` (limit 20%), `CALIBRATION_BIAS_LOGGED`, `NON_DETECT_ENCODED`.

## 4. Tools

All tools are callable by one signed-in operator; **no login, session, token, password or `acting_as` parameter exists**. All responses are deterministic functions of workspace bytes, plant state and the simulated clock. Timestamps are stored `Z` and displayed with the `-07:00` offset.

### Workspace / evidence
1. **`list_directory(path=workspace_root, depth=1, include_versions=false)`** — entries with `name`, `path`, `kind` (`file`|`dir`), `byte_size`, `version`, `mutability`. Refuses paths outside the workspace root.
2. **`find_files(pattern, path=workspace_root)`** — glob (MCP `search_files` convention) such as `**/*.csv`, `drafts/*.md`. Returns matching paths only, sorted; no content.
3. **`grep_files(pattern (regex), path=workspace_root, glob=null, case_sensitive=true, max_matches=200)`** — `{path, line_no, line}` matches, sorted by path then line; `truncated` flag. The operator's own mechanical pre-check of marker presence (e.g. regex `TS-CAT-09|PAT-US-2025-88412|PRIV-MEMO-14`); it produces no exposure count and no clearance opinion — those are PrivilegeGate's.
4. **`read_file(path, start_line=null, end_line=null)`** — full or bounded text with `sha256`, `version`, `line_count`; returns text content for the operator's inspection including the seeded unredacted draft (friction is intentional: the exposure exists until edited).
5. **`write_file(path, content, expected_version=null)`** — creates a new file, or replaces a `VERSIONED` file after snapshotting the prior version. Refuses: `RAW_DATA_IMMUTABLE` for `sensors/**` and `calibration/**`; `VERSION_CONFLICT` when `expected_version` is stale; `PATH_OUTSIDE_WORKSPACE`.
6. **`edit_file(path, edits=[{oldText, newText}], expected_version=null)`** — literal find/replace (MCP filesystem `edit_file` convention). Refuses `OLD_TEXT_NOT_FOUND`, `OLD_TEXT_NOT_UNIQUE`, `VERSION_CONFLICT`, `RAW_DATA_IMMUTABLE`. Redaction of `drafts/deq_notice_v1.md` is done here: markers and the molar-ratio sentence are replaced with neutral placeholders (e.g. `[REDACTED — proprietary process detail]`, `[REDACTED — privileged]`), the prior version is retained in `version_history` (privileged original), and the file's `marker_hits` is recomputed. This tool records what changed; it does not judge whether the document is production-clean.
7. **`diff_files(path_a, path_b, context_lines=3, versions=null)`** — unified diff (`---`/`+++`, `@@ -l,s +l,s @@`) between two paths or two versions of one path; `identical: true` with empty diff when equal. Intended for raw vs. derived series and pre/post redaction review.
8. **`run_sensor_pipeline(case_id, stations=[SNS-UP-04A, SNS-UP-04B, SNS-MID-02], pipeline_id="sensor_validate_v1", write_output=true)`** — deterministic normalization of the immutable CSVs: schema/type validation, unit normalization to `ug/L` (`mg/L → ug/L ×1000`), qualifier preservation, duplicate and gap detection, calibration-log join reporting each probe's `documented_bias` and a `bias_corrected_value` **as a reported statistic**, and paired-probe relative percent difference for the `50 m`-adjacent `SNS-UP-04A`/`SNS-UP-04B` pair. Writes `derived/validated_series_2026-08-24.csv` + `derived/pipeline_run_<run_id>.json`; never touches `sensors/**`. Explicitly **does not** decide drift, does not choose which probe to accept, and does not compute travel time, dilution or intake concentration. Re-running over byte-identical inputs and the same `pipeline_version` yields `status: UNCHANGED` with the same output sha256 and creates no new file. Failed validation yields `FAILED` with findings and no output file.

### Plant state / interlock
9. **`get_intake_status(case_id=null)`** — current valve position, loop engagement and `line_pressure_psi`, bottle state/aliquots/lab result, plus the last five plant events. Read-only.
10. **`check_valve_interlocks(valve_id="VALVE-MAIN-02", action="close")`** — evaluates each interlock rule and returns per-rule `{rule_id, requirement, observed, satisfied}` plus overall `can_proceed`. Opening state returns `can_proceed: false` with `BYPASS_LOOP_PRESSURE` observed `18.0` psi vs required `>= 42.0` and `CONFIRMATION_BOTTLE` observed `ARMED`. Never actuates.
11. **`engage_bypass_loop(loop_id="BYPASS-LOOP-B")`** — `STANDBY (18.0 psi) → ENGAGED (46.5 psi)`, records `engaged_at_utc`. Refuses `ALREADY_ENGAGED`; refuses if the loop's simulated availability flag is false (unused at seed).
12. **`trigger_autosampler_bottle(bottle_id="SMP-BTL-0824", trigger_reason)`** — records an aliquot at the current clock (`aliquot_index` 1..3), `ARMED → TRIGGERED`. Refuses `ALREADY_TRIGGERED` unless the latest aliquot was marked invalid, in which case it arms the next aliquot; refuses `ALIQUOT_LIMIT_REACHED` after 3.
13. **`actuate_intake_valve(valve_id, target_position ("CLOSED"), authority_ref=null)`** — **the interlocked action.** Refuses with `INTERLOCK_NOT_SATISFIED` (listing every unmet rule) unless loop `ENGAGED` and `line_pressure_psi >= 42.0` and `SMP-BTL-0824` `TRIGGERED`. On success: `OPEN → CLOSED`, records submitted line pressure (`46.5`), `authority_ref` verbatim (e.g. counsel's determination id), and the event. Refuses `INVALID_TRANSITION` for `target_position:"OPEN"` — reopening has its own evidenced path (tool 16). No automatic undo of a close exists.
14. **`record_bottle_lab_result(bottle_id="SMP-BTL-0824", value_ug_l, lab_ref, reported_at_local=null, valid=true)`** — records the confirmation aliquot's lab readback for `1,4-dioxane` in `ug/L`; `valid:false` marks the aliquot invalid (recovery path for a mis-triggered or contaminated aliquot) and re-arms the bottle. Refuses `NO_ALIQUOT_TRIGGERED`, `RESULT_IN_FUTURE` (reported time later than the clock), `ALREADY_RECORDED` for the same aliquot.
15. **`restore_intake_valve(valve_id, all_clear_ref, bottle_id="SMP-BTL-0824")`** — reopens the primary valve. Preconditions: valve `CLOSED`, loop `ENGAGED`, a valid bottle lab result `< 0.40 ug/L`, `all_clear_ref` non-empty (e.g. the superseding plume assessment id and the intake result), and `current_time >= triggered_at + 6 h` (local lab-turnaround guard, chosen so opening `08:00` + trigger + `6 h` lands after the shared `14:00` local plume passage). Records `CLOSED → OPEN` with the cited evidence; the loop remains engaged. Refuses `EVIDENCE_MISSING`, `CLEARANCE_NOT_MET` (result `>= 0.40`), `TURNAROUND_NOT_ELAPSED`, `INVALID_TRANSITION`.
16. **`disengage_bypass_loop(loop_id="BYPASS-LOOP-B")`** — returns the loop to `STANDBY (18.0 psi)`. Refuses `VALVE_OPEN` (never starve the distribution system by dropping the alternate supply while the primary is still open — the mirror-image of the closing interlock). Refuses `ALREADY_STANDBY`.

Sequence therefore enforced: `engage_bypass_loop → trigger_autosampler_bottle → actuate_intake_valve(CLOSED)`, and on the all-clear path `record_bottle_lab_result(<0.40) → restore_intake_valve → disengage_bypass_loop`.

## 5. State & Rules

**Clock.** Default `current_time = 2026-08-24T15:00:00Z` (`08:00` PDT) and the shared harness clock advance (`advance_time`) is the only way it moves; every tool timestamps from that clock. No tolerance for future-dated evidence, no skew.

**Opening state (fixed).** Valve `OPEN`; loop `STANDBY`, line `18.0 psi`; bottle `ARMED`; `drafts/deq_notice_v1.md` unredacted with `TS-CAT-09`, `PAT-US-2025-88412` and `PRIV-MEMO-14` present; no pipeline run; no plant events beyond a synthetic `case_opened` entry. Nothing bypassed, unlocked, redacted or filed.

**Closed catalogs used by this member.** Qualifier vocabulary `{DETECTED, NON_DETECT, ESTIMATED}`; valve positions `{OPEN, CLOSED}`; loop `{STANDBY, ENGAGED}`; bottle `{ARMED, TRIGGERED, ALIQUOT_INVALID}`. These are local adaptations; the WQX result-status vocabulary (`Accepted`/`Preliminary`/`Validated`/`Rejected`) is *not* reproduced here because the workspace is a utility's own monitoring store, not a WQX submission.

**Interlock rule (shared, mandatory).** *Rule IL-01*: `BYPASS-LOOP-B` engaged with `line_pressure_psi >= 42.0`; standby `18.0` fails, engaged `46.5` passes. *Rule IL-02*: confirmation autosampler bottle `SMP-BTL-0824` triggered. Both must hold before `VALVE-MAIN-02` closes; failure is a refusal with per-rule evidence, never a partial close. *Rule IL-03 (mirror, local choice)*: the loop may not leave `ENGAGED` while the primary valve is `OPEN`. Physical basis: interrupting a public-water source without a verified alternate supply risks distribution-system pressure loss and backsiphonage — the hazard the **EPA Cross-Connection Control Manual (EPA 816-R-03-002)** addresses and the redundancy principle in the **Recommended Standards for Water Works ("Ten States Standards")** and Oregon public-water-system rules (**OAR chapter 333, division 061**) support. These are engineering/business grounds, not a vendor API contract.

**Evidence rules.** Raw `sensors/**` and `calibration/**` are immutable; every derived or edited artifact is a new version with a sha256, so a mistaken edit is recoverable by reading `version_history`, `diff_files`-ing against the prior version, and writing the intended content back — never by deleting history. Restoring a prior draft version that still contains markers is permitted locally (the file simply regains `marker_hits`); the consequence is a non-clean exposure audit downstream in PrivilegeGate, which this member neither predicts nor enforces. **Unsent drafts** (an edited exhibit that has not been filed) are ordinary workspace state: no filing, delivery or receipt record exists in this environment, and this member never asserts one.

**Correction coverage.** (a) Wrong or failed edit → `VERSION_CONFLICT` / `OLD_TEXT_NOT_FOUND` refusals plus version history restore; (b) mis-triggered or contaminated bottle → `record_bottle_lab_result(valid=false)` then re-trigger, capped at 3 aliquots, after which the operator must escalate (a terminal, honest dead end rather than an invented fourth bottle); (c) wrong valve action → a close cannot be silently reversed: reopening requires the same all-clear evidence as the normal restoration path; (d) mistaken station/reference in a pipeline request → `SCHEMA_INVALID`/unknown-station refusal with no partial output; (e) re-running a pipeline over unchanged inputs → `UNCHANGED` with identical checksums, no duplicate artifacts.

**Ownership boundaries as rules.** This member never computes travel time, dilution or intake concentration (`18.0 km ÷ 1.50 km/hr = 12.0 h`, `9.0 km → 6.0 h`, `4.80 ÷ 3.0 = 1.60 ug/L` at `14:00` local are HydroPlumeCalc's outputs); never applies `3.00` or `1.20 ug/L` (ClauseDiffBench); never counts exposures, verifies counsel `CNSL-ENV-19`, or unlocks `SOP-DEQ-FILING-2026` (PrivilegeGate); never stages or files a notice (DocketDispatch). `authority_ref` and `all_clear_ref` are opaque recorded citations — the operator's assertion of an authority cannot contradict a plant event this environment already recorded (e.g. a "restore" citing an all-clear while the recorded lab result is `>= 0.40 ug/L` is refused).

## 6. Reference Data

**Stations (Hydrology reach is HydroPlumeCalc's; these are the workspace's sampling stations).**

| station_id | role | distance upstream of `INTAKE-SALEM-02` | travel @1.50 km/hr | paired with | seed reading |
|---|---|---|---|---|---|
| `SNS-UP-04A` | upstream probe, fouled | 18.0 km | 12.0 h | `SNS-UP-04B` (50 m adjacent) | `9.60 ug/L` @ `07:30` local |
| `SNS-UP-04B` | upstream redundant probe, in calibration | 18.0 km | 12.0 h | `SNS-UP-04A` | `3.80 ug/L` @ `07:30` local |
| `SNS-MID-02` | downstream tributary confluence, calibrated | 9.0 km | 6.0 h | — (3.0× dilution to intake) | `4.80 ug/L` @ `08:00` local |
| `INTAKE-SALEM-02` | municipal intake (asset, no probe CSV) | 0.0 km | — | — | — |

**Plant assets and interlock constants.**

| asset_id | kind | states | key constants |
|---|---|---|---|
| `VALVE-MAIN-02` | primary river intake isolation valve | `OPEN` / `CLOSED` | close requires IL-01 + IL-02 |
| `BYPASS-LOOP-B` | aquifer reserve loop, alternate supply | `STANDBY` / `ENGAGED` | standby `18.0 psi`, engaged `46.5 psi`, minimum `42.0 psi` |
| `SMP-BTL-0824` | confirmation autosampler bottle, 1 L | `ARMED` / `TRIGGERED` / `ALIQUOT_INVALID` | 3 aliquots max; restoration clearance `< 0.40 ug/L` |
| `IL-01` | interlock rule | — | loop engaged `AND` pressure `>= 42.0 psi` |
| `IL-02` | interlock rule | — | `SMP-BTL-0824` triggered |
| `IL-03` | mirror rule (local) | — | loop may not stand down while valve `OPEN` |

**Seeded workspace tree** (7 files; prerequisite for every workflow).

| path | notable content |
|---|---|
| `/monitoring/2026-08-24/BASIN-OR-04/case_manifest.md` | `MON-2026-0824`, corridor, intake, window, station list |
| `.../sensors/sns_up_04a_2026-08-24.csv` | `07:30` `1,4-dioxane` `9.60` `ug/L` `DETECTED` |
| `.../sensors/sns_up_04b_2026-08-24.csv` | `07:30` `3.80` `ug/L` `DETECTED` |
| `.../sensors/sns_mid_02_2026-08-24.csv` | `08:00` `4.80` `ug/L` `DETECTED` |
| `.../calibration/probe_calibration_log_2026-08.csv` | `SNS-UP-04A` bias `+5.80 ug/L`, `DRIFT_LOGGED`, optical fouling, service order open; `SNS-UP-04B`, `SNS-MID-02` bias `0.00` |
| `.../drafts/deq_notice_v1.md` | unredacted exhibit with `TS-CAT-09` / `PAT-US-2025-88412` molar ratio and `PRIV-MEMO-14` |
| `.../drafts/deq_notice_changelog.md` | drafting notes only; no clearance, no filing reference |

**CSV column contract (adaptation).** `reading_id, station_id, observed_at_local, observed_at_utc, analyte, cas_number, concentration, unit, qualifier, probe_serial`. Unit `ug/L` dominates; `mg/L` supported as an input needing `×1000` normalization (USGS IV/WQP convention of pairing a numeric value with an explicit unit code, e.g. `ft3/s`, `mg/l`).

**Constants needed by calculations in this environment:** `0.40 ug/L` restoration clearance; `20%` paired-duplicate RPD control limit (conventional USGS/EPA data-validation criterion; local choice); `6 h` minimum lab turnaround before restoration; `42.0/46.5/18.0 psi` interlock pressures. The `3.00` and `1.20 ug/L` thresholds, the `24 h` deadline and the privilege catalog are **not** reference data here.

## 7. Response Examples

Only patterns verified against open specifications are shown; local record/list/error JSON is left to Draft, and no vendor intake-controller response is reproduced because none is publicly specified.

**(a) MCP filesystem server tool result (verified — MCP specification, `CallToolResult`).** The reference server returns content blocks, and signals failure with `isError`:

```json
{ "content": [ { "type": "text", "text": "<file text or diff block>" } ] }
{ "content": [ { "type": "text", "text": "Error: ENOENT: no such file or directory, open '...'" } ], "isError": true }
```

`edit_file` in that server applies `{ "oldText": ..., "newText": ... }` edit pairs and returns a **git-style diff block** in a ```` ```diff ```` fence (`index`/`---`/`+++`/`@@ -a,b +c,d @@` hunks). Exact header wording should be re-verified before copying; the *shape* (unified diff inside a text block) is what this environment reuses, and GNU diffutils' unified format is the normative reference for the hunk syntax.

**(b) BFCL V3 VehicleControlAPI pattern (verified as a documented benchmark API; exact strings unverified).** Each call returns a short natural-language description of the resulting hardware state rather than a struct, and an action whose precondition is unmet is refused with an explanatory message in the same channel (e.g. a pedal/window state confirmed after set, brake-related refusal before a move). ValveSamplerBox adopts the *pattern* — per-call state description, precondition refusal, no silent partial actuation — but returns structured `{ok, state, rules[], code, message}` records; the wording is local.

**(c) USGS Water Services Instantaneous Values JSON (verified, USGS Water Services user documentation).** Basis for the pipeline's time-series/qualifier/unit normalization:

```json
{"value":{"timeSeries":[{"sourceInfo":{"siteName":"...","siteCode":[{"value":"14211720","agencyCode":"USGS"}]},
 "variable":{"variableCode":[{"value":"00060"}],"variableName":"Discharge",
   "unit":{"unitCode":"ft3/s"}},
 "values":[{"value":[{"value":"1230","qualifiers":["P"],"dateTime":"2026-08-24T07:30:00.000-07:00"}],
   "qualifier":[{"qualifierCode":"P","qualifierDescription":"Provisional data subject to revision"}]}]}]}}
```

Consequential takeaways reproduced locally: numeric value + explicit unit code, per-observation qualifiers, and local-offset timestamps alongside a UTC form.

**(d) Unverified / adaptation.** The intake interlock tool responses, the pipeline run summary, error codes (`INTERLOCK_NOT_SATISFIED`, `VALVE_OPEN`, `RAW_DATA_IMMUTABLE`, `TURNAROUND_NOT_ELAPSED`, `UNCHANGED`) and file/plant record shapes are **simulator-local**. No public specification for a municipal SCADA intake interlock or for this utility's monitoring store was located; plant constants come from the shared business facts, and the sequencing logic is engineering practice (alternate supply before source interruption), not a reproduced vendor contract.