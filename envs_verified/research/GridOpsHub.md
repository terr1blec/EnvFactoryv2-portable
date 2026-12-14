## 1. Direction

`GridOpsHub` — the grid operations lead's console for one ERCOT/OpenADR peak demand-response case at Sunbelt CleanGrid & Compute Park (Austin, TX). It fills the "who owns the event record, the procedure authority and the auditable completion artifact" gap in `GridFlex`: a searchable ERCOT/OpenADR/BESS procedure corpus plus a feeder/DER topology graph, a numbered DR-event lifecycle with versioned draft dispatch plans, and append-only, version-superseding shift digests. Nothing in it grants permission, moves money, stages files or sets tenant quotas.

## 2. Overview

One signed-in grid operations lead works `DR-2026-0720-PEAK` (2026-07-20 15:00–19:00 America/Chicago = 20:00Z–00:00Z, 4.0 h; baseline 18.20 MW; committed curtailment 4.50 MW = 18.00 MWh; feeder `FDR-ATX-12KV-02`; campus `CAMPUS-ATX-01`). Two connected workflows: (a) **SOP/topology research → dispatch plan**: the lead searches the seeded procedure corpus and the feeder/DER graph, then records a versioned draft plan whose resource list must respect locally declared topology limits; (b) **shift memory → event digest**: the lead appends dispatch entries as evidence arrives from the other four consoles, then compiles an append-only digest version that cites the PowerCalc calculation, SwitchyardGate permit, ScadaBox staged schedule and FlexBroker quota/advisory, and finally closes the event (or reopens it when evidence changes).

**Verification status.** OpenADR semantics below are grounded in the OpenADR Alliance *OpenADR 2.0b Profile Specification* (2015; also published as IEC 62746-10-1). Grid-rule semantics are grounded in the ERCOT Nodal Protocols (current revision; Section 6 Ancillary Services — Emergency Response Service and Controllable Load Resource provisions — and 15-minute Settlement Intervals/Settlement Point Prices), ERCOT's Four Coincident Peak (4CP) transmission-allocation practice, and NERC standards PER-003-2 (Operating Personnel Credentials), FAC-008 (Facility Ratings) and IEEE 1547-2018 / UL 9540 / NFPA 855 for DER and storage. **There is no verified vendor REST/OpenAPI contract for `GridOpsHub`**: it is a fresh, simulator-local console, so no vendor endpoints are asserted; the OpenADR XML in §7 is a standard payload shape, not a GridOpsHub response. Exact ERCOT section numbering, DR baseline formulas and any ERCOT incentive value are **not** verified here and must stay simulator-local or clearly attributed as scenario values (the $180.00/MWh incentive, $95.00/MWh shortfall penalty and $240.00/MWh peak retail tariff are set by the shared brief, not by a cited tariff sheet).

**Fixed opening constants (must appear verbatim in `facts`).** Place: Sunbelt CleanGrid & Compute Park, Austin, Texas, USA; IANA `America/Chicago` (CDT, UTC−5); opening instant `2026-07-20T14:00:00Z` = 09:00 local; currency USD; grid zone `ERCOT-SOUTH-AUSTIN`; campus `CAMPUS-ATX-01`; `DR-2026-0720-PEAK` 2026-07-20 15:00–19:00 local (`20:00Z`–`00:00Z`), 4.0 h, baseline 18.20 MW, target 4.50 MW = 18.00 MWh, feeder `FDR-ATX-12KV-02`; `BESS-ATX-01` 8.00 MWh nameplate, opening SoC 78.0% = 6.24 MWh, reserve floor 20.0% = 1.60 MWh, max continuous discharge 2.00 MW, delivered efficiency 95.0%; `GPU-POOL-B` 1.80 MW, `DEPOT-EV-01` 1.10 MW, `HVAC-ZONE-WEST` 0.50 MW curtailable; `OPR-GRID-311` NERC-certified field switching engineer; peak retail tariff $240.00/MWh ($0.240/kWh), ERCOT DR performance incentive $180.00/MWh, shortfall penalty $95.00/MWh below 18.00 MWh; telemetry root `/telemetry/2026-07-20/CAMPUS-ATX-01/`. At 09:00 nothing is dispatched, permitted, staged, calculated or announced.

**Exclusions (state once).** No settlement/unit/BESS-physics math, no money totals computed locally, no permit issuance or interlock decision, no telemetry file editing, no tenant quota allocation, no paging/messaging, no external ERCOT/OpenADR connectivity, no login/session/token surface.

**Opening-state decision.** The brief and the observable outcomes both list "the opened event" among artifacts absent at 09:00, so seed **no** DR-event record: the lead creates `DR-2026-0720-PEAK` via `open_dr_event` using the scheduled-event constants. Seed instead the immutable procedure corpus and the topology graph (guidance requires ≥12 procedures and a multi-asset graph). If Draft prefers a read-only inbound "scheduled event notice", it must carry no `OPENED` status, no plan and no digest.

## 3. Entities

**GridProcedure** — immutable seeded document, the authority record the lead cites. Fields: `procedure_id` (e.g. `SOP-BESS-010`), `title`, `source_family` ∈ {`ERCOT_NODAL_PROTOCOLS`, `OPENADR_2_0B`, `NERC_STANDARD`, `LOCAL_SOP`, `RETAIL_TARIFF`, `MARKET_PROCEDURE`}, `revision` (string), `effective_date` (date), `citation` (free text naming document/section, e.g. "OpenADR 2.0b Profile Specification, eventDescriptor/modificationNumber"), `clause_refs` (string[]), `applies_to_node_types` (subset of the node-type enum), `tags` (string[]), `body_text` (searchable prose, 400–3000 chars), `related_procedure_ids`. Purpose: encodes reserve floor, telemetry evidence, permit-before-staging ordering, digest versioning and tariff/settlement definitions so search results can be quoted with a revision. Corpus content is simulator-local prose grounded in the named standards; it is not a reproduction of ERCOT or OpenADR text.

**GridNode** — one vertex of the feeder/DER topology graph. Fields: `node_id`, `name`, `node_type` ∈ {`SUBSTATION`, `FEEDER`, `TRANSFORMER`, `SWITCH`, `RELAY`, `BESS`, `SOLAR_INVERTER`, `LOAD`, `METER`}, `parent_id` (nullable at the substation root), `feeder_id` (nullable for `SUBSTATION`), `campus_id` (nullable), `voltage_kv` (decimal, nullable), `rating_mva` (decimal, nullable — basis: NERC FAC-008 facility-rating methodology), `ampacity_a` (int, nullable), `nameplate_mwh` / `max_continuous_discharge_mw` / `reserve_floor_pct` / `round_trip_efficiency_pct` (BESS only, nullable), `curtailable_mw` (LOAD only, nullable), `quota_owner` (free label, e.g. `CAMPUS-RESOURCE-BROKER`), `switching_state` ∈ {`IN_SERVICE`, `OPEN`, `DERATED`, `ISOLATED`} (default `IN_SERVICE`; simulator choice), `summary` (short searchable text), `tags`. Edges: `relation_type` ∈ {`FEEDS`, `SERVED_BY`, `SECTIONALIZES`, `PROTECTED_BY`, `MEASURES`}. GridOpsHub's copies of nameplate/limit attributes are topology reference values used for local validation only; live SoC and delivered energy belong to ScadaBox/PowerCalc.

**DemandResponseEvent** — the numbered case record owned by GridOpsHub. Fields: `event_id` (`DR-2026-0720-PEAK`), `campus_id`, `feeder_id`, `grid_zone`, `baseline_mw` (18.20), `target_mw` (4.50), `target_mwh` (18.00), `duration_hours` (4.0), `window_start_utc` (`2026-07-20T20:00:00Z`), `window_end_utc` (`2026-07-21T00:00:00Z`), local display `"15:00-19:00 CDT"`, `priority` (int, default 1; lower is more urgent per OpenADR `eventDescriptor.priority`), `opt_type` ∈ {`optIn`,`optOut`} (default `optIn`), `external_event_ref` {`source` e.g. `OPENADR_2_0B`, `external_event_id`, `modification_number` (int, 0 at receipt)}, `status`, `opened_at`, `closed_at` (nullable), `reopen_count` (int, default 0), `closeout` {`delivered_mwh`, `outcome` ∈ {`TARGET_MET`,`SHORTFALL`,`CANCELLED`}, `notes`} (nullable), `notes`.

**DispatchPlan** — versioned plan, one version per `record_dispatch_plan` call. Fields: `plan_id`, `event_id`, `version` (1-based), `allocations` [{`node_id`, `mw` (decimal, ≤3 dp), `hours` (decimal, ≤3 dp), `mwh` (= mw×hours, 3 dp)}], `total_planned_mwh` (3 dp), `target_mwh`, `gap_mwh` (= target − total; positive = shortfall, negative = surplus), `basis_refs` {`calculation` {`record_id`,`version`} nullable, `permit` {`record_id`,`valid_from_utc`,`valid_to_utc`} nullable, `telemetry_paths` (string[])}, `warnings` (string[], e.g. `PERMIT_NOT_CITED`, `CALCULATION_NOT_CITED`), `summary`, `status` ∈ {`RECORDED`,`SUPERSEDED`}, `supersedes_plan_version` (nullable), `created_at`. Cross-console references are *citations only*: GridOpsHub cannot verify that a PowerCalc/SwitchyardGate/ScadaBox/FlexBroker record exists or says what the caller claims.

**DispatchEntry** — shift context memory, append-only. Fields: `entry_id` (e.g. `SHIFT-2026-07-20-0001`), `seq` (int per local shift date), `shift_date` (local `2026-07-20`), `event_id` (nullable), `entry_type` ∈ {`OBSERVATION`,`DECISION`,`HANDOFF`,`EVIDENCE`,`STATUS_CHANGE`}, `text` (1–2000 chars), `citations` [{`system` ∈ {`GridOpsHub`,`PowerCalc`,`SwitchyardGate`,`ScadaBox`,`FlexBroker`}, `record_id`, `version` (nullable), `path` (nullable, for telemetry files)}], `created_at`.

**EventDigest** — the observable completion artifact; append-only, version-superseding. Fields: `digest_id` (`DR-2026-0720-PEAK-DIGEST-V1`), `event_id`, `version` (1-based), `status` ∈ {`COMPILED`,`SUPERSEDED`,`STALE`}, `compiled_at`, `summary`, `event_facts_echo` (event_id, campus, feeder, window UTC+local, baseline/target MW and MWh), `plan_ref` {`version`, `total_planned_mwh`, `gap_mwh`, `warnings`}, `cited_records` [{`system`, `record_id`, `version`, `purpose` ∈ {`CALCULATION`,`PERMIT`,`STAGED_SCHEDULE`,`QUOTA_ALLOCATION`,`ADVISORY`,`TELEMETRY_FILE`,`OTHER`}}], `quoted_financials` {`incentive_usd`,`avoided_peak_cost_usd`,`shortfall_penalty_usd`,`source_calculation_version`} nullable — quoted from the cited PowerCalc version, never computed here, `shortfall_position` {`planned_delivered_mwh`,`gap_mwh`,`shortfall_declared` (bool)}, `supersedes_digest_id` (nullable). On the main path the digest cites the PowerCalc version showing 18.008 MWh planned vs 18.00 MWh target, the SwitchyardGate permit for `OPR-GRID-311`, the ScadaBox staged schedule, the FlexBroker allocation and advisory, and quotes $3,240.00 incentive / $4,320.00 avoided peak cost / no shortfall.

## 4. Tools (14)

**Search / read the corpus**
1. `search_grid_procedures` — genuine BM25 ranking (k1=1.5, b=0.75) over lowercased alphanumeric tokens (drop length-1 tokens) with field weights title ×2.0, tags ×1.5, body ×1.0; ties broken by `procedure_id` ascending. Inputs: `query` (required, 1–400 chars, non-empty after trim), `limit` (1–25, default 5), optional filters `source_family`, `tag`, `node_type` (matches `applies_to_node_types`). Returns ranked summaries with `score` (4 dp), `matched_terms`, `clause_refs`, `snippet` (≤240 chars). Refuses empty query and unknown `source_family` (listing allowed values); zero matches returns an empty list with `total_matched: 0`, not an error.
2. `get_grid_procedure` — read one document by `procedure_id` (full `body_text`, `citation`, `revision`, `effective_date`, `related_procedure_ids`); refuses unknown id.
3. `search_grid_nodes` — hybrid retrieval: BM25 over `name`/`summary`/`tags` plus a large exact-match boost when a query token equals a `node_id` or `feeder_id`; optional filters `node_type`, `feeder_id`; `limit` 1–25 default 5. Returns node summaries including the applicable local limit (`max_continuous_discharge_mw` or `curtailable_mw`).
4. `get_grid_node` — full node attributes plus incident edges and direct children; refuses unknown `node_id`.
5. `get_feeder_relations` — graph traversal from `node_id`; `direction` ∈ {`upstream`,`downstream`,`both`} default `downstream`; `depth` 1–6 default 3; optional `relation_types` filter. Returns ordered `upstream_path` to the substation, `edges`, `nodes` with traversal depth, `truncated`, and topology aggregates `downstream_curtailable_mw` / `downstream_nameplate_mwh` / `downstream_max_discharge_mw` (sums of declared node attributes — bookkeeping, not analytics). Cycle-safe; refuses unknown node or out-of-range depth.

**Event lifecycle**
6. `open_dr_event` — creates the numbered event from the scheduled-event constants: `event_id`, `campus_id`, `feeder_id`, `window_start_utc`, `window_end_utc`, `baseline_mw`, `target_mw`, optional `target_mwh` (derived `target_mw × duration_hours`, 3 dp — `4.50 × 4.0 = 18.00`), `duration_hours` (derived from window), `priority` (default 1), `opt_type` (default `optIn`), `external_event_ref`, `notes`. Validates: window end > start, ISO-8601 with `Z`/offset accepted and stored as UTC, `feeder_id` exists locally as a `FEEDER` and its `campus_id` matches, `|target_mw × duration_hours − target_mwh| ≤ 0.05` MWh (simulator consistency check), duplicate `event_id` refused (including closed events). Effect: status `OPENED`, `opened_at` = current_time, zero plans/digests/entries.
7. `get_dr_event` — event facts, status, current plan pointer (version, total planned MWh, gap, status, warnings), latest digest pointer (version, status, compiled_at), dispatch-entry count.
8. `record_dispatch_plan` — `event_id`, `allocations` (non-empty `[{node_id, mw>0, hours>0 default event duration}]`), `summary` (10–2000 chars), optional `basis_refs`, `supersedes_plan_version`. Validations: event status must be `OPENED`/`PLAN_RECORDED`/`REOPENED` (refused when `CLOSED`); every `node_id` must exist as a controllable node type (`BESS`, `SOLAR_INVERTER`, `LOAD`, `SWITCH`); `mw` must not exceed that node's local limit attribute (e.g. `BESS-ATX-01` ≤ 2.00 MW, `GPU-POOL-B` ≤ 1.80 MW, `DEPOT-EV-01` ≤ 1.10 MW, `HVAC-ZONE-WEST` ≤ 0.50 MW) — refusal names the limit; `hours ≤ duration_hours`; duplicate `node_id` refused. Effects: new plan version, previous `RECORDED` plan → `SUPERSEDED` (retained), `total_planned_mwh`, `gap_mwh`, `warnings` for uncited permit/calculation (the step-1 draft legitimately has neither), event → `PLAN_RECORDED`, any existing digest → `STALE`. It must **not** compute settlement values, energy trajectories or reserve-floor compliance; those refusals/omissions belong to PowerCalc.
9. `close_dr_event` — `event_id`, optional `delivered_mwh`, `outcome` (derived: `delivered_mwh ≥ target_mwh` → `TARGET_MET` else `SHORTFALL`), `notes`. Preconditions: a `RECORDED` plan exists and a digest exists with status `COMPILED` (not `SUPERSEDED`/`STALE`); refusal lists what is missing. Effect: status `CLOSED`, `closed_at`, closeout record.
10. `reopen_dr_event` — `event_id`, `reason` (10–1000 chars), optional `triggering_ref`. Requires `CLOSED`; effect: status `REOPENED`, `reopen_count` + 1, all prior digest and plan versions retained and readable; the next compile produces `version + 1`. This is the supported correction path for derates, amended quotas and superseded advisories.

**Shift memory and digest**
11. `append_dispatch_entry` — `text` (1–2000 chars), `entry_type`, optional `event_id` (must exist locally), optional `citations` (validated `system` catalog above). Effect: monotonic `seq` for the local `shift_date` of `current_time` (`2026-07-20`), returns the entry. Refuses empty text, unknown event, unknown citation system. Entries are never edited or deleted.
12. `list_dispatch_entries` — filters `shift_date` (default current local date), `event_id`, `entry_type`; `limit` 1–100 default 25; returns entries ordered by `seq` ascending plus `total`.
13. `compile_event_digest` — `event_id`, `cited_records`, `summary` (20–4000 chars), optional `quoted_financials`, optional `shortfall_position`. Requires a `RECORDED` plan, event not `CLOSED`, and at least one cited record for each of the roles `CALCULATION`, `PERMIT`, `STAGED_SCHEDULE`, `QUOTA_ALLOCATION`, `ADVISORY`; `version` is mandatory on `CALCULATION` and `ADVISORY` citations (versioned peer artifacts) and optional for `STAGED_SCHEDULE`/`TELEMETRY_FILE` paths (simulator choice). Refusal names every missing role. Effects: `version = prior max + 1` (1 for the first), previous digest → `SUPERSEDED`, new digest `COMPILED`, event → `DIGEST_COMPILED`; echoes plan totals and `gap_mwh` so a claimed target-met cannot coexist with a positive gap (the digest must set `shortfall_declared: true` when `gap_mwh > 0`).
14. `get_event_digest` — `event_id`, optional `version` (default latest). Returns the digest plus the version index `[{version, status, compiled_at}]`; refuses unknown event (`NO_DIGEST` when the event simply has none yet, with the event's status).

## 5. State & Rules

**Lifecycle.** `OPENED` → (plan recorded) `PLAN_RECORDED` → (digest compiled) `DIGEST_COMPILED` → (closed) `CLOSED` → (reopened) `REOPENED`, which re-enters `PLAN_RECORDED`/`DIGEST_COMPILED` with strictly higher versions. One event per `event_id` for all time; duplicate `open_dr_event` is refused. Status names are simulator-local; the semantics above are fixed.

**Versioning and non-destruction.** Plans and digests are append-only. Recording a plan supersedes the prior plan version; compiling a digest increments the digest version and retains every prior version. No tool mutates a compiled digest, a superseded plan or a dispatch entry — the only path to a changed conclusion is a new version (alternate path: derate or SLA hold → new plan, new digest version citing the superseding PowerCalc calculation and the amended FlexBroker quota/advisory, preserving the earlier digest).

**Evidence and staleness.** A digest is authorized by cited records only, and the citation scope is the single event and its 15:00–19:00 local window. Any subsequent `record_dispatch_plan` marks the latest digest `STALE`; a stale or superseded digest cannot support `close_dr_event`. A digest may never assert `TARGET_MET` while its own `gap_mwh > 0`; when flexible or storage capacity falls short the digest and any advisory must state the shortfall (permitted resources cannot be claimed to cover the revised gap). Because GridOpsHub holds no cross-console data, it validates only what it knows locally (topology limits, window/duration/target arithmetic, citation completeness and version presence) and records every peer reference as an unverified citation; it never refuses on, or overwrites, a peer's asserted content.

**Temporal rules.** `current_time` defaults to `2026-07-20T14:00:00Z` (09:00 CDT). Store UTC; present `America/Chicago` local (CDT = UTC−5 on 2026-07-20; do not hard-code an offset that breaks other dates — use the zone). The event window is a legitimate future attribute: plans may be recorded and digests compiled before 20:00Z, but no tool may assert that dispatch occurred, that energy was delivered, or that a permit was exercised. Delivery facts enter only through cited peer records or the closeout `delivered_mwh`.

**Authorization boundary.** GridOpsHub is not an authorizing system: `record_dispatch_plan` with no `permit` citation records the draft plus a `PERMIT_NOT_CITED` warning; it never grants, extends or revokes permission, never checks interlocks or clearance, never allocates quota, never prices or settles energy, and never reads or writes the telemetry workspace. Conversely, a caller assertion that a permit exists cannot substitute for a citation — and citing a permit does not make GridOpsHub the permit's owner.

**Local corrections covered.** Wrong event reference (duplicate/typo `event_id` is refused; a mis-opened event must be closed `CANCELLED` with a superseding digest noting the correction), wrong window/duration/target detected at open time (refused by the consistency checks before any record exists), mistaken feeder (`feeder_id` must resolve to a local `FEEDER` whose `campus_id` matches), and unsent drafts (a plan version recorded but never digested can be superseded by a new plan version — no digest is fabricated from it).

## 6. Reference Data

**Procedure corpus — seed ≥14 documents (10 representative shown).** All are simulator-local prose with an honest `citation` field; only the underlying standards' concepts are sourced.

| procedure_id | title | source_family | clause precision |
|---|---|---|---|
| SOP-DR-001 | OpenADR demand-response event dispatch and status transitions | OPENADR_2_0B | eventDescriptor `eventStatus` (none/far/near/active/completed/cancelled), `modificationNumber` increments on amendment, `oadrResponseRequired` |
| SOP-DR-002 | Event baseline, curtailment measurement and MWh conversion | LOCAL_SOP | baseline 18.20 MW, target 4.50 MW, MWh = MW × hours; ERCOT 15-minute settlement intervals |
| SOP-BESS-010 | BESS reserve floor, continuous discharge and delivered-energy limits | LOCAL_SOP | 20.0% floor = 1.60 MWh, 2.00 MW max, 95.0% delivered efficiency |
| SOP-BESS-011 | Inverter thermal derate detection and plan supersession | LOCAL_SOP | derate ⇒ supersede calculation and recompile digest |
| SOP-SW-020 | Switching clearance and permit before staging | NERC_STANDARD | NERC PER-003-2 operator credentials; time-bounded permit precedes schedule staging |
| SOP-FDR-030 | Feeder thermal rating and curtailment interlock | NERC_STANDARD | NERC FAC-008 facility ratings; 20.0% SoC reserve interlock |
| SOP-TEL-040 | Telemetry evidence, interval integrity and file provenance | LOCAL_SOP | 15-minute AMI intervals, missing-interval handling, `/telemetry/2026-07-20/CAMPUS-ATX-01/` |
| SOP-RES-050 | Flexible resource quota allocation, amendment and release | LOCAL_SOP | quota ≤ curtailable MW; amendment/supersede path |
| TARIFF-PEAK-060 | Peak retail energy tariff and avoided-cost basis | RETAIL_TARIFF | $240.00/MWh = $0.240/kWh (shared-brief scenario value) |
| TARIFF-DR-061 | DR performance incentive, shortfall penalty and digest financial quoting | MARKET_PROCEDURE | $180.00/MWh delivered; $95.00/MWh below 18.00 MWh; PowerCalc owns the math |

Also seed (titles only): `PROC-DIG-070` digest compilation and version preservation; `PROC-ADV-080` tenant notice and advisory sequencing; `SOP-ISO-090` DER/charger isolation and restoration hold-off; `PROC-RES-091` post-event BESS recharge and reserve restoration; `SOP-4CP-100` ERCOT Four Coincident Peak exposure (June–September, four highest system 15-minute demand intervals — allocation details **unverified**, keep prose generic); `SOP-DER-110` IEEE 1547-2018 / UL 9540 / NFPA 855 DER and storage constraints.

**Topology graph — 13 nodes (representative), all `campus_id` CAMPUS-ATX-01 except the substation.**

| node_id | type | parent | key attributes | tags |
|---|---|---|---|---|
| SUB-ATX-NORTH | SUBSTATION | — | 138/12.47 kV, `rating_mva` 80.0 | austin, north-sub |
| FDR-ATX-12KV-02 | FEEDER | SUB-ATX-NORTH | 12.47 kV, `rating_mva` 12.0, `ampacity_a` 555 | primary, dr-feeder |
| FDR-ATX-12KV-05 | FEEDER | SUB-ATX-NORTH | 12.47 kV, `rating_mva` 9.0 | secondary |
| SW-ATX-02-14 | SWITCH | FDR-ATX-12KV-02 | recloser/sectionalizer, `switching_state` IN_SERVICE | sectionalize |
| RELAY-ATX-02-01 | RELAY | FDR-ATX-12KV-02 | overcurrent 50/51, tagged via `PROTECTED_BY` | protection |
| XFMR-ATX-02-07 | TRANSFORMER | FDR-ATX-12KV-02 | 12.47 kV/480 V, `rating_mva` 4.0 | campus-service |
| BESS-ATX-01 | BESS | XFMR-ATX-02-07 | 8.00 MWh, 2.00 MW, floor 20.0%, eff 95.0% | storage, dispatchable |
| PV-ATX-CARPORT-01 | SOLAR_INVERTER | XFMR-ATX-02-07 | 1.50 MW AC | solar |
| GPU-POOL-B | LOAD | XFMR-ATX-02-07 | `curtailable_mw` 1.80, quota_owner CAMPUS-RESOURCE-BROKER | ai-compute, deferrable |
| DEPOT-EV-01 | LOAD | XFMR-ATX-02-07 | `curtailable_mw` 1.10 | fleet-charging, deferrable |
| HVAC-ZONE-WEST | LOAD | XFMR-ATX-02-07 | `curtailable_mw` 0.50 | hvac, deferrable |
| GPU-POOL-A | LOAD | FDR-ATX-12KV-05 | `curtailable_mw` 0.00 this event (in service) | ai-compute |
| METER-AMI-CAMPUS-01 | METER | XFMR-ATX-02-07 | revenue/AMI meter, 15-minute intervals | telemetry |

Edges to seed: `SUB-ATX-NORTH -FEEDS-> FDR-ATX-12KV-02`, `SUB-ATX-NORTH -FEEDS-> FDR-ATX-12KV-05`, `FDR-ATX-12KV-02 -SECTIONALIZES-> SW-ATX-02-14`, `FDR-ATX-12KV-02 -FEEDS-> XFMR-ATX-02-07`, `XFMR-ATX-02-07 -FEEDS-> {BESS-ATX-01, PV-ATX-CARPORT-01, GPU-POOL-B, DEPOT-EV-01, HVAC-ZONE-WEST, METER-AMI-CAMPUS-01}`, `FDR-ATX-12KV-05 -FEEDS-> GPU-POOL-A`, `FDR-ATX-12KV-02 -PROTECTED_BY-> RELAY-ATX-02-01`. `get_feeder_relations(BESS-ATX-01, upstream)` must return the path to `SUB-ATX-NORTH` through `XFMR-ATX-02-07` and `FDR-ATX-12KV-02`, and `downstream` from `FDR-ATX-12KV-02` must aggregate `downstream_curtailable_mw` 3.40 from the three deferrable loads (a topology sum, not a plan).

**Enumerations and units.** MW/MWh for power/energy (3 dp), USD, kV, MVA, A, percent for SoC; time UTC ISO-8601 with `Z` plus local `America/Chicago` display. Closed catalogs: node types, relation types, procedure source families, event statuses, plan statuses, digest statuses, citation `system` catalog, digest `purpose` catalog. No cross-environment credentials, rate cards or eligibility tables are needed — eligibility lives in SwitchyardGate and pricing in PowerCalc.

## 7. Response Examples

**Limitation.** No verified public API contract exists for `GridOpsHub` (fresh, simulator-local console, no vendor product, no connected service). Therefore no local success/error JSON, list envelope or pagination shape is asserted here; Draft owns those. The only verified external shape is the OpenADR 2.0b event identity that the local event record mirrors — GridOpsHub stores this as a reference only and neither receives nor emits OpenADR XML.

Documented OpenADR 2.0b payload (OpenADR Alliance *OpenADR 2.0b Profile Specification*, `oadrDistributeEvent`), reduced to the fields the local event record must be traceable to:

```xml
<oadr:oadrDistributeEvent ei:schemaVersion="2.0b">
  <ei:eiResponse>
    <ei:requestID>req-20260720-0001</ei:requestID>
    <ei:responseCode>200</ei:responseCode>
    <ei:responseDescription>OK</ei:responseDescription>
  </ei:eiResponse>
  <oadr:oadrEvent>
    <ei:eventDescriptor>
      <ei:eventID>DR-2026-0720-PEAK</ei:eventID>
      <ei:modificationNumber>0</ei:modificationNumber>
      <ei:priority>1</ei:priority>
      <ei:eventStatus>near</ei:eventStatus>
      <ei:oadrResponseRequired>always</ei:oadrResponseRequired>
      <ei:dtstart>2026-07-20T20:00:00Z</ei:dtstart>
      <ei:duration>PT4H</ei:duration>
    </ei:eventDescriptor>
    <ei:eiActivePeriod>
      <properties>
        <dtstart><dateTime>2026-07-20T20:00:00Z</dateTime></dtstart>
        <duration><duration>PT4H</duration></duration>
      </properties>
    </ei:eiActivePeriod>
    <ei:eiEventSignals>
      <ei:eiEventSignal>
        <ei:intervals>
          <ei:interval>
            <ei:dtstart><dateTime>2026-07-20T20:00:00Z</dateTime></ei:dtstart>
            <ei:duration><duration>PT4H</duration></ei:duration>
            <ei:signalPayload>
              <ei:payloadFloat><ei:value>0</ei:value></ei:payloadFloat>
            </ei:signalPayload>
          </ei:interval>
        </ei:intervals>
        <ei:signalName>LOAD_DISPATCH</ei:signalName>
        <ei:signalType>level</ei:signalType>
      </ei:eiEventSignal>
    </ei:eiEventSignals>
  </oadr:oadrEvent>
</oadr:oadrDistributeEvent>
```

Consequential mappings Draft must preserve: `eventID` → `event_id` (identical string); `modificationNumber` → `external_event_ref.modification_number`, and an amendment never edits the open event in place — it is a new plan version and a new digest version; `eventStatus` values from the closed enumeration above map onto GridOpsHub's local lifecycle but are not the same vocabulary; `dtstart`/`duration` (`PT4H`) → `window_start_utc` `2026-07-20T20:00:00Z` and `duration_hours` 4.0; `priority` and `oadrResponseRequired` are recorded, not acted on; `signalName`/`signalType` are stored as the signal descriptor only. **Unverified:** the OpenADR unit convention for a `LOAD_DISPATCH`/`level` `payloadFloat` (percent of rated or baseline capability) — GridOpsHub must not treat the payload value as MW; the 4.50 MW / 18.00 MWh figures are local event facts (`target_mw`, `target_mwh`), and the illustrative `0` reflects "nothing dispatched at 09:00".

**Unresolved for Draft:** local ID allocation beyond `event_id` (e.g. `plan_id`/`digest_id` formats), local status string literals, list/pagination and error envelopes, and whether `warnings` are strings or objects — all simulator-local design choices consistent with §3–§5.