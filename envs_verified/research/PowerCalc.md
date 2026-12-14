## 1. Direction

**PowerCalc** — the energy quantitative-analyst console for the GridFlex ecosystem: it owns cited interval series and versioned, unit-explicit energy calculations (BESS 4-hour trajectory, load statistics, unit conversion, DR settlement) that let the analyst convert the scheduled `DR-2026-0720-PEAK` event and ScadaBox telemetry reads into an auditable 18.008 MWh / USD outcome without granting permits, staging schedules or allocating quotas.

## 2. Overview

The operator is one signed-in energy quantitative analyst at Sunbelt CleanGrid & Compute Park (`CAMPUS-ATX-01`, feeder `FDR-ATX-12KV-02`, zone `ERCOT-SOUTH-AUSTIN`, America/Chicago CDT = UTC−5, opening instant `2026-07-20T14:00:00Z` = 09:00 local). Two connected workflows: (a) **plan** — read the cited event basis (18.20 MW baseline, 4.50 MW / 18.00 MWh commitment, 15:00–19:00 local), pull the cited battery SoC and flexible-load evidence, model `BESS-ATX-01` down to its 20.0% reserve, and compute the projected USD incentive and avoided peak cost; (b) **correct** — when an inverter thermal derate or a tenant SLA hold changes the inputs, recompute and supersede the calculation, leaving an immutable version chain that shows the lower delivered MWh and the `$95.00/MWh` shortfall position.

**Source basis and limitation.** PowerCalc is not a vendor product: no public API specification exists for it, and this run has no web access. Business semantics are grounded in documented, publicly known material: ERCOT Nodal Protocols (Load Resource participation, 15-minute Settlement Intervals, telemetry requirements — used only for the interval granularity and the "measured, not asserted" settlement posture), the OASIS **OpenADR 2.0b** profile (event/interval/signal semantics, `LOAD_DISPATCH`/`ELECTRICAL_LOAD` signal types, event status vocabulary — used only to describe the schedule shape the analyst consumes indirectly), **NIST SP 811 / ISO 80000** conversion factors (`1 kWh = 3 412.141633 BTU_IT`, temperature-difference rules), the Python `decimal` module documentation (IEEE 754-2008 decimal arithmetic, default 28-digit context, `ROUND_HALF_EVEN`), and the NIST/SEMATECH e-Handbook percentile definitions (linear interpolation, Hyndman–Fan type 7). The tariff numbers ($240.00/MWh peak, $180.00/MWh incentive, $95.00/MWh shortfall penalty), the BESS/flexible nameplate parameters and the 18.00 MWh committed quantity are **campus program fixtures fixed by the shared brief**, not ERCOT-published rates — Draft must not present them as ERCOT protocol values. Every tool, record and JSON envelope below is a **simulator-local adaptation**; verified upstream wire contracts (OpenADR payloads, GridOpsHub event records, ScadaBox file reads) are owned by those members and are only referenced here.

**Scope.** Event-cited interval series (append-only, with source file citation), asset/derate parameters, program terms, and versioned calculations with `Decimal`-exact arithmetic. **Excluded:** permits and interlocks (SwitchyardGate), file staging and telemetry files (ScadaBox), tenant quota allocation and announcements (FlexBroker), DR event lifecycle and digests (GridOpsHub), and any credential/login surface.

## 3. Entities

Decimal quantities are stored and returned as **canonical decimal strings** (plain notation, no exponent); instants are ISO-8601 UTC (`Z`) with a parallel local `-05:00` rendering; every numeric result carries an explicit `unit` code.

### 3.1 `dr_case_reference` — cited event context (read-only mirror; lifecycle owned by GridOpsHub)
- `event_id` string, `DR-2026-0720-PEAK`
- `campus_id` `CAMPUS-ATX-01`; `feeder_id` `FDR-ATX-12KV-02`; `grid_zone` `ERCOT-SOUTH-AUSTIN`
- `window_start_local` `2026-07-20T15:00:00-05:00`; `window_end_local` `2026-07-20T19:00:00-05:00`; `window_start_utc` `2026-07-20T20:00:00Z`; `window_end_utc` `2026-07-21T00:00:00Z`; `duration_hours` `4.0`
- `baseline_load_mw` `18.20`; `target_curtailment_mw` `4.50`; `target_energy_mwh` `18.00`
- `source_owner` `GridOpsHub`; `citation_note` (free text)
- Fixed by the shared facts, so this is seed/reference data, not a produced artifact; PowerCalc cannot open, close or reopen an event. Draft may instead require an explicit registration call, but the seeded reference is preferred (it is a schedule, not a dispatch, permit or calculation).

### 3.2 `interval_series` — calculation input series (append-only)
- `series_id`, `revision` int (monotonic), `name`
- `kind` ∈ {`load_mw`, `solar_mw`, `bess_soc_pct`, `bess_power_mw`, `flex_load_mw`, `curtailment_mw`}
- `subject_id` (asset or point: `CAMPUS-ATX-01`, `BESS-ATX-01`, `GPU-POOL-B`, `DEPOT-EV-01`)
- `unit` ∈ {`W`, `kW`, `MW`, `Wh`, `kWh`, `MWh`, `percent`} — must be dimension-compatible with `kind` (e.g. `bess_soc_pct` ⇒ `percent`)
- `interval_minutes` ∈ {1, 5, 15} (ERCOT settlement interval is 15 minutes, giving 16 intervals in the 4-hour window; Nodal Protocols §19 settlement intervals — fixture uses 15)
- `start_utc`, `end_utc` (exclusive), `interval_count`, `expected_interval_count`, `gap_count`, `coverage_complete` bool
- `intervals[]`: `{ts_utc, value (decimal string), quality ∈ {good, estimated, missing, derated}}`; `missing` intervals carry `value: null`
- `event_id` (nullable), `source` ∈ {`fixture`, `telemetry_read`}, `source_path` (e.g. `/telemetry/2026-07-20/CAMPUS-ATX-01/ami/campus-load-15min.jsonl`), `source_read_at`, `recorded_at`, `notes`
- Revisions are immutable: a new read creates `revision + 1`; calculations cite `(series_id, revision)` so a late correction never retroactively changes a saved result.

### 3.3 `asset_parameters` — program asset basis (reference)
- `asset_id`, `asset_kind` ∈ {`bess`, `curtailable_load`}
- BESS fields: `nameplate_energy_mwh`, `opening_soc_pct`, `opening_energy_mwh`, `reserve_soc_pct`, `reserve_energy_mwh`, `max_discharge_mw`, `delivered_efficiency_pct`
- Curtailable-load fields: `curtailable_mw`, `quota_owner` (`FlexBroker`), `sla_hold` bool
- `availability` ∈ {`available`, `derated`, `offline`}; `effective_window_utc`; `source_ref`
- Seeded: `BESS-ATX-01` 8.00 MWh / 78.0% = 6.24 MWh / 20.0% = 1.60 MWh / 2.00 MW / 95.0%; `GPU-POOL-B` 1.80 MW; `DEPOT-EV-01` 1.10 MW; `HVAC-ZONE-WEST` 0.50 MW. Capacity *mirror* only — quota authority stays in FlexBroker.

### 3.4 `asset_derate` — restrictive evidence on an asset
- `derate_id`, `asset_id`, `observed_at`, `effective_start_utc`, `effective_end_utc` (nullable = open-ended)
- `restricted_max_discharge_mw` (nullable), `restricted_delivered_efficiency_pct` (nullable), `restricted_available_mwh` (nullable), `restricted_curtailable_mw` (nullable)
- `evidence_source` `ScadaBox`, `evidence_path` (e.g. `/telemetry/2026-07-20/CAMPUS-ATX-01/inverters/BESS-ATX-01-thermal.log`), `evidence_excerpt`
- `status` ∈ {`active`, `withdrawn`}, `withdrawn_reason`
- Multiple overlapping active derates are all retained; computation applies the **most restrictive** value per attribute and lists the applied derate ids in the result.

### 3.5 `program_terms` — versioned settlement terms (reference)
- `terms_id`, `version`, `effective_from`, `currency` `USD`, `grid_zone`
- `peak_retail_usd_per_mwh` `240.00`; `dr_incentive_usd_per_mwh` `180.00`; `shortfall_penalty_usd_per_mwh` `95.00`; `committed_energy_mwh` `18.00`; `settlement_interval_minutes` `15`
- `source_note` states campus retail tariff + DR program terms (fixture), not ERCOT-published prices. Calculations pin `(terms_id, version)`.

### 3.6 `energy_calculation` — logical, versioned calculation head
- `calculation_id`, `calculation_kind` ∈ {`formula`, `load_statistics`, `bess_dispatch`, `unit_conversion`, `dr_settlement`}
- `title`, `event_id` (required for `bess_dispatch` and `dr_settlement`)
- `status` ∈ {`active`, `superseded`, `voided`} (derived from the current version)
- `current_version` int, `version_count`, `created_at`, `updated_at`, `created_by` (display name of the single signed-in analyst)

### 3.7 `calculation_version` — immutable version body
- `calculation_id` + `version` int (composite); `status` ∈ {`active`, `superseded`, `voided`}
- `inputs`: kind-specific — series citations `{series_id, revision, source_path}`, scalar parameters with units as decimal strings, `terms_version`, `derate_ids[]`
- `results`: kind-specific, every quantity `{value, unit}`; money in `USD` quantized to `0.01`
- `basis` ∈ {`projected`, `measured`}; `evidence[]`: `{evidence_kind ∈ {event_reference, telemetry_file, derate_log, program_terms, calculation}, ref, cited_at}`
- `supersedes_version` (nullable), `superseded_by_version` (nullable), `change_reason` (required on supersede), `void_reason` (required on void), `content_hash`, `derivation_id`, `created_at`

## 4. Tools

Fifteen operator tools. Compute tools are **pure evaluations** that return results plus a `derivation_id` echoing the exact inputs/results/hash; `save_energy_calculation` accepts only a `derivation_id` produced in this environment, so hand-typed results cannot be persisted (simulator policy, chosen to keep the version chain traceable). No login/session/token/acting-as parameters anywhere.

**Discovery**
1. `get_case_basis` — returns the cited `dr_case_reference`, the pinned `program_terms` version, `asset_parameters` rows for the event's campus/feeder, `asset_derate` records whose effective window intersects the event window, and the list of existing series revisions for the event. Default scope: `DR-2026-0720-PEAK` at `2026-07-20T14:00:00Z`. Refuses an unknown `event_id`. This is the entry point that lets the analyst identify the same case GridOpsHub opened.
2. `search_interval_series` — filters by `kind`, `subject_id`, `event_id`, window overlap, `source`; returns series metadata (no interval bodies), newest revision first.
3. `get_interval_series` — `series_id`, optional `revision` (default latest), optional `from_utc`/`to_utc` slice, optional `limit`; returns intervals plus `coverage_complete`, `gap_count`, `duplicate_timestamp` flag. A requested revision is returned verbatim even if a newer one exists (traceability).
4. `list_energy_calculations` — filters by `event_id`, `calculation_kind`, `status`; returns head records with `current_version`.
5. `get_energy_calculation` — full version chain (all versions, statuses, `supersedes_version` links, `change_reason`, void reasons, results, evidence) so the alternate path's prior and revised positions are both readable. Refuses unknown id.

**Evidence intake (from ScadaBox)**
6. `record_telemetry_read` — creates a new immutable `interval_series` revision from a cited file read: `kind`, `subject_id`, `unit`, `interval_minutes`, `start_utc`, `intervals[]`, `source_path`, `source_read_at`, `event_id`, `evidence_excerpt`. Refusals: unknown `subject_id`; unit incompatible with `kind`; interval grid not aligned to `interval_minutes` from `start_utc`; duplicate timestamps; window outside the event's campus/feeder scope; `source_path` not under `/telemetry/2026-07-20/CAMPUS-ATX-01/`. Missing intervals are accepted only as explicit `quality: missing` gaps and are reported, never silently interpolated.
7. `record_asset_derate` — records `asset_derate` from inverter/manifest evidence: `asset_id`, effective window, one or more `restricted_*` attributes, `evidence_path`, `evidence_excerpt`. Refusals: no restricting attribute supplied; negative or zero restricted values; effective window entirely outside the event window; asset unknown or already `offline`. Warning (not refusal) when the derate does not bind the current plan. Withdrawal is a separate recorded status change with a reason; the original record is kept.

**Quantitative computations**
8. `evaluate_energy_formula` — Decimal safe-AST evaluation: `expression` (≤ 512 chars), `variables` map name → decimal **string**, optional `variables` units map, optional `output_unit`, `precision` (default 28 significant digits). Grammar: decimal literals, `+ - * / **`, parentheses, unary minus, and whitelisted functions `abs, min, max, sqrt, round`. Refusals: any name not in `variables` (reported as `undefined_variables[]`), attribute access, subscripts, comprehensions, lambdas, comparisons, `nan`/`inf`/hex/exponent literals, float-typed inputs, division by zero, exponent that is not an integer or `|exponent| > 12`, nesting depth > 32, dimension-inconsistent addition/subtraction when variable units are declared. Result: `value` (plain decimal string), `unit`, `variables_used[]`, and dimension inference for `*` and `/` only (e.g. `MW × h ⇒ MWh`). Verified arithmetic used in this case: `(6.24 - 1.60) * 0.95 = 4.408` MWh; `4.408 / 4.0 = 1.102` MW.
9. `compute_load_statistics` — `series_id` (or inline `intervals[]` + `unit` + `interval_minutes`), optional window slice, `percentile_method` fixed to linear interpolation (Hyndman–Fan type 7), `gap_policy` ∈ {`refuse` (default), `report`}. Returns `interval_count`, `coverage_complete`, `mean_mw`, `peak_mw` + `peak_ts_utc`, `min_mw`, `p95_mw`, `load_factor` (mean ÷ peak, dimensionless, ≤ 1; standard utility definition), `total_energy_mwh` (Σ value × Δt). Refusals: empty series, duplicate timestamps, mixed units, gaps under `refuse`, `peak_mw = 0` (load factor undefined), negative load intervals flagged as `quality` violations.
10. `compute_bess_dispatch` — `asset_id`, `duration_hours` (default 4.0 from the cited event), optional `opening_soc_pct`/`opening_energy_mwh` or a `series_id` of kind `bess_soc_pct`, optional `requested_dispatch_mw`, optional `event_id` (enables `residual_*` outputs). Applies active derates (most restrictive). Returns: `opening_energy_mwh`, `reserve_energy_mwh`, `soc_depletion_mwh` (= delivered ÷ efficiency), `delivered_mwh`, `average_mw`, `ending_soc_pct`, `ending_energy_mwh`, `limiting_factor` ∈ {`energy_limited`, `power_limited`}, `max_discharge_mw_effective`, `reserve_floor_respected` bool, `applied_derate_ids[]`, and with `event_id`: `residual_energy_to_target_mwh`, `residual_average_mw`. Refusals: opening SoC at or below reserve (nothing deliverable), efficiency outside `(0, 100]`, `duration_hours ≤ 0`, `requested_dispatch_mw > max_discharge_mw`, and an explicit opening SoC that contradicts the cited `bess_soc_pct` series by more than 0.1 percentage points (the evidence governs; correction means superseding, not overriding).
11. `convert_energy_units` — `value` (decimal string), `from_unit`, `to_unit`, optional `temperature_kind` ∈ {`absolute`, `delta`}. Supported: power `W/kW/MW/GW` (10³ steps); energy `Wh/kWh/MWh/GWh` (10³ steps) and `BTU` with `1 kWh = 3 412.141633 BTU_IT` (`1 BTU_IT = 1 055.05585262 J`; NIST SP 811); temperature `C/F/K` where `absolute` applies the offset (`°F = °C × 9/5 + 32`) and `delta` applies the scale only (`Δ°F = Δ°C × 1.8`). Refusals: cross-dimension requests (power↔energy) with a message directing the caller to `power × duration`; temperature conversion without `temperature_kind`; unknown or mixed unit codes. Result echoes both units and the exact factor used.
12. `calculate_dr_settlement` — `event_id`, `delivered_mwh` (decimal string, typically the plan total) plus its `basis` ∈ {`projected`, `measured`}, optional `terms_version` (default pinned current), optional `bess_derivation_id`/`series_id` citations. Returns `committed_energy_mwh` 18.00, `delivered_mwh`, `settled_mwh` (= min(delivered, committed) — the commitment is the compensated quantity), `uncompensated_overdelivery_mwh`, `shortfall_mwh`, `incentive_usd`, `avoided_peak_cost_usd`, `shortfall_penalty_usd`, `net_usd`, `performance_pct`, `all_terms_met` bool. Refusals: `delivered_mwh` negative; missing/unknown `event_id`; `basis: measured` without a cited complete-coverage series spanning the full 20:00Z–00:00Z window.

**Persistence and correction**
13. `save_energy_calculation` — persists a new `energy_calculation` at version 1 from a `derivation_id`: `calculation_kind` must match the derivation's tool; `title`, `event_id` (required for `bess_dispatch`/`dr_settlement`), `basis`, `notes`. Records `terms_version`, series revisions and derate ids from the derivation. Refusals: unknown/expired `derivation_id`, results differing from the derivation, missing event citation for event-scoped kinds, empty title.
14. `supersede_energy_calculation` — `calculation_id`, `expected_version`, `derivation_id`, `change_reason` (≥ 10 chars). Creates version *n+1* with the new derivation, marks version *n* `superseded` with `superseded_by_version = n+1`, keeps its content byte-identical. Refusals: `expected_version ≠ current_version` (stale/concurrent), calculation `voided`, new content identical to the current version (no-op correction), missing reason.
15. `void_energy_calculation` — `calculation_id`, `expected_version`, `void_reason` (≥ 10 chars). Marks the current version `voided`; the head becomes `voided` and terminal (no further supersede/void). Returns a `downstream_citations_notice` naming any permits, staged schedules or quotas that this environment was told cited the voided version — PowerCalc cannot retract them.

## 5. State & Rules

**Event basis (fixed).** `DR-2026-0720-PEAK`: 15:00–19:00 local on 2026-07-20 = 20:00Z–00:00Z, 4.0 hours, baseline 18.20 MW, commitment 4.50 MW / 18.00 MWh, feeder `FDR-ATX-12KV-02`. `4.50 MW × 4.0 h = 18.00 MWh`. America/Chicago is CDT (UTC−5) on this date; no DST transition occurs in the window, so local↔UTC conversion is constant at +5 h. Scheduling the event does not create any calculation: at `2026-07-20T14:00:00Z` there are zero saved calculations, zero derates and zero staged/permitted/announced artifacts.

**BESS physics (the core rule set).** Reserve floor is 20.0% of 8.00 MWh = 1.60 MWh. SoC depletion available = 6.24 − 1.60 = **4.64 MWh**. Delivered energy at 95.0% delivered-discharge efficiency = 4.64 × 0.95 = **4.408 MWh**; average delivered power over 4.0 h = **1.102 MW**, below the 2.00 MW continuous limit, so the plan is **energy_limited** (2.00 MW × 4 h = 8.00 MWh ≫ 4.408 MWh). Ending SoC is exactly 20.0% (1.60 MWh). Direction of the efficiency term is consequential and must not be inverted: targets expressed as *delivered* MWh deplete SoC by `delivered ÷ 0.95`. Active derates substitute restrictive values (`min` for MW/energy, `min` for efficiency) and are recorded in the result; they never enter as negative values.

**Portfolio position.** Residual energy to the 18.00 MWh commitment = 18.00 − 4.408 = **13.592 MWh**, i.e. **3.398 MW** average over 4.0 h from flexible campus resources. Seeded flexible capacity `GPU-POOL-B` 1.80 MW + `DEPOT-EV-01` 1.10 MW + `HVAC-ZONE-WEST` 0.50 MW = 3.40 MW ⇒ 13.60 MWh; combined plan = **18.008 MWh**, an **0.008 MWh (8 kWh)** margin. PowerCalc computes this position only; the actual quota split across pools is FlexBroker's decision.

**Settlement valuation (program terms, fixture).** With `settled_mwh = min(delivered, 18.00)`:
- main path: delivered 18.008 → settled 18.00 → incentive `18.00 × $180.00 = $3,240.00`, avoided peak cost `18.00 × $240.00 = $4,320.00`, shortfall 0, penalty `$0.00`, net **$7,560.00**, over-delivery 0.008 MWh uncompensated — matching the shared expected values exactly.
- derate path (example: inverter thermal log restricts `BESS-ATX-01` to 0.90 MW): delivered = 0.90 × 4 = 3.60 MWh (SoC depletion 3.789 MWh, still above reserve), total 17.20 MWh → incentive `$3,096.00`, avoided `$4,128.00`, shortfall `0.80` MWh, penalty `0.80 × $95.00 = $76.00`, net `$7,148.00`.
- SLA-hold path (example: `GPU-POOL-B` curtailable capacity cut to 0.60 MW): total 4.408 + (0.60 + 1.10 + 0.50) × 4 = 13.208 MWh, shortfall 4.792 MWh, penalty `$455.24`.
Capping at the committed quantity is a campus program-term choice required for consistency with the shared expected values; ERCOT performance settlement proper pays on measured performance, so this cap **must be labeled a fixture rule, not ERCOT practice**, and `delivered_mwh` plus `uncompensated_overdelivery_mwh` are always reported alongside. Money is computed in exact `Decimal` and quantized to `0.01` with `ROUND_HALF_UP` only at output; intermediate context precision is 28 digits with `ROUND_HALF_EVEN` (Python `decimal` documentation). A `projected` settlement is a planning estimate and must be labeled as such; `measured` requires cited complete-coverage interval data for the whole 20:00Z–00:00Z window (missing intervals are never interpolated for settlement).

**Temporal and evidence rules.** Series are append-only with monotonic revisions; a calculation cites `(series_id, revision)` and `(terms_id, version)`, so a later revision or rate change never mutates a saved result. At 09:00 local no series may cover the future dispatch window; anything about 15:00–19:00 is a projection until measured intervals arrive after 00:00Z. Interval grids must align to their `interval_minutes`; duplicates are refused; gaps are recorded, never filled. A caller-supplied opening SoC that contradicts a cited `bess_soc_pct` series by more than 0.1 pp is refused — evidence governs assertions.

**Version lifecycle.** `active → superseded → (never reactivated)`; `active → voided` is terminal. Only the current `active` version may be superseded or voided, guarded by `expected_version` to defeat concurrent overwrites. Superseded versions keep byte-identical content and results (`content_hash`), and their `superseded_by_version` link makes the alternate path readable as a chain. Supersession requires a substantive change and a reason; voiding requires a reason and yields a `downstream_citations_notice` instead of pretending downstream artifacts were retracted.

**Correction coverage.** Covered: wrong opening SoC, wrong efficiency or nameplate, wrong duration or window (e.g. a 15:00–18:00 miscopy), wrong target/baseline, unit mistakes (kW entered as MW — the conversion tool exists and results always carry units), a mistakenly cited series revision, a derate observed after saving, and a mistakenly voided/superseded record (recoverable only by saving a new calculation that cites the surviving evidence and the voided id, since void is terminal). Not covered by PowerCalc: too-late telemetry arriving after a permit or quota was issued must be raised with SwitchyardGate/FlexBroker — PowerCalc only recomputes and supersedes.

**Operating guidelines (4, for Draft to surface as tool/policy text).**
1. *Cite, never authorize.* Every saved calculation names the event citation, the series revisions/file paths, derate logs and the pinned terms version it relies on. Results are advisory inputs to SwitchyardGate and FlexBroker; PowerCalc never grants permits, stages files, allocates quotas or announces anything.
2. *Explicit units, exact decimals.* No bare numbers: every input and output carries a unit code, values cross the wire as decimal strings, and power↔energy conversion is explicit (`× duration`), never implied.
3. *Immutable history, correction by supersession.* Saved versions are never edited; corrections create version *n+1* with a reason and a preserved parent. Void is terminal and reported, not hidden.
4. *Report the gap, don't smooth it.* When derate or SLA evidence lowers delivered energy, the superseded calculation must state the shortfall MWh, the `$95.00/MWh` penalty and the unmet commitment rather than restating the 18.00 MWh target as met.

## 6. Reference Data

**Program terms** (`program_terms` v1, effective 2026-07-01, USD, `ERCOT-SOUTH-AUSTIN`) — needed by `calculate_dr_settlement` and by plan validation:

| term | value | unit |
|---|---|---|
| `peak_retail_usd_per_mwh` | 240.00 | USD/MWh ($0.240/kWh) |
| `dr_incentive_usd_per_mwh` | 180.00 | USD/MWh |
| `shortfall_penalty_usd_per_mwh` | 95.00 | USD/MWh |
| `committed_energy_mwh` | 18.00 | MWh |
| `settlement_interval_minutes` | 15 | minutes |

**Assets** (`asset_parameters`) — needed by `compute_bess_dispatch` and flexible-pool planning; quotas remain FlexBroker's:

| asset_id | kind | key limits |
|---|---|---|
| `BESS-ATX-01` | bess | 8.00 MWh nameplate; SoC 78.0% = 6.24 MWh; reserve 20.0% = 1.60 MWh; 2.00 MW max discharge; 95.0% delivered efficiency |
| `GPU-POOL-B` | curtailable_load | 1.80 MW deferrable AI training batch load |
| `DEPOT-EV-01` | curtailable_load | 1.10 MW fleet charger bank |
| `HVAC-ZONE-WEST` | curtailable_load | 0.50 MW (FlexBroker-held) |

**Unit catalog** — needed by `convert_energy_units` and unit checking: `W/kW/MW/GW` (×10³ steps); `Wh/kWh/MWh/GWh` (×10³ steps); `BTU` with `1 kWh = 3 412.141633 BTU_IT`; `C/F/K` with absolute vs delta semantics (NIST SP 811, ISO 80000).

**Seed series** (representative only; do not treat as a closed catalog) — needed so statistics and SoC modelling are reachable at 09:00: `SERIES-CAMPUS-LOAD-20260719` (96 × 15-min net load MW, 2026-07-19 local day, complete; illustrative mean 17.86 MW, peak 19.42 MW at 16:45 local, load factor 0.92); `SERIES-CAMPUS-LOAD-20260720-AM` (36 × 15-min intervals 00:00–09:00 local, complete); `SERIES-BESS-ATX-01-SOC-20260720-AM` (`bess_soc_pct`, 15-min, last value 78.0% at 09:00 local, source `/telemetry/2026-07-20/CAMPUS-ATX-01/bess/BESS-ATX-01-soc.jsonl`); `SERIES-FLEX-MANIFEST-20260720` (`flex_load_mw` for `GPU-POOL-B` and `DEPOT-EV-01`, source `/telemetry/2026-07-20/CAMPUS-ATX-01/flex/*-manifest.jsonl`). **No series covers 20:00Z–00:00Z at opening** — that window is projection-only until measured data arrives. Static fixture series may be seeded; every `telemetry_read` series must arrive through `record_telemetry_read` with a real ScadaBox path.

## 7. Response Examples

No verified source response shapes exist for PowerCalc: it is a simulator-local analytics service with no public vendor API specification, and this run had no web access. Draft therefore owns all local request/response envelopes, list pagination, error codes and record JSON, subject to the conventions fixed above: decimal strings for quantities, `{value, unit}` pairs on every result, ISO-8601 UTC instants with parallel `-05:00` local renderings, `derivation_id` handoff between compute and save, and `expected_version` on supersede/void. Upstream wire contracts (GridOpsHub event records, ScadaBox file reads, SwitchyardGate permit limits, FlexBroker quota totals) belong to those members and are referenced here only by identifier and cited file path — PowerCalc must not restate or reshape them. Established business facts that any local envelope must carry are the arithmetic and USD figures in §5; those are business results, not vendor payloads.