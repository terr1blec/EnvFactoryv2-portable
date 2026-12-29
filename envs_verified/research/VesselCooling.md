## 1. Direction
VesselCooling fills the cooling-loop operator gap in the fictional **ChemReactorBench**: the session-scoped RX-2 loop record whose `OFF/ENGAGED` state, `FLOW_OK/FLOW_DEGRADED` health, immutable revision and append-only history are the only authorized cooling fact consumed by VesselState’s deterministic step and VesselTrip’s hold predicate.

## 2. Overview
**Source status.** No verified product, OpenAPI/Swagger specification, SDK, GitHub usage example or RFC defines this console. ChemReactorBench is a fictional offline training bench; the fixed facts come from the supplied shared brief, and generic process-control standards are cited only as domain analogs. All wire names, endpoints, field layouts and error envelopes are simulator-local and left to Draft. Generic practice treats a discrete flow switch/proof-of-flow signal as a permissive and expects current interlock evidence before disabling a protective action; see ISA-5.1-1984 (R1992), *Instrumentation Symbols and Identification*, and IEC 61511-1:2016, *Functional safety — Safety instrumented systems for the process industry sector*. These do not define the fictional codes or the bench contract.

At the Sable Point Process Works control-room training bench in Buffalo, New York, operator Ilse Brandt opens session **CRB-2026-0720-RX2** on vessel **RX-2** at **2026-07-20T14:00:00Z** = 10:00 America/New_York (EDT, UTC-4). The bench is offline and dimensionless: no materials, procedures, operating parameters or currency. The peer opening facts are inlet `SHUT`, inert latch not established, pressure band `NOMINAL` with flag `LOW`, relief `CLOSED`, interlock `CLEAR`, and no frozen target verdict. For this member the opening fact is the cooling loop `OFF`.

VesselCooling is the only writer of RX-2’s loop state and flow health. Ilse engages the loop and receives a cooling revision that pins `ENGAGED` with a discrete flow-health value. VesselState consumes that revision in its deterministic step; only `ENGAGED` with `FLOW_OK` permits the pressure band to fall. VesselTrip requires the same pair for `HOLD_VERIFIED` and scans cooling history for any accepted cooling change after the freeze. Disengagement is refused while the interlock is `LATCHED`. The cooling desk never changes pressure, temperature or relief, never computes the target verdict, and never marks the inert latch.

**Scope.** One loop per session/vessel; engagement; disengagement with presented interlock evidence; flow-health reading and readback; current and pinned-revision status; append-only history. **Exclusions:** real coolant, pumps, flow rates, setpoints, temperatures, pressures, procedures, currency; other desks’ behavior; target verification; admin/reset/undo endpoints; combined engage-and-step shortcuts.

**Observability and handoffs.** VesselCooling observes only its own loop state, flow health, revision, sequence and history, plus interlock status/revision when the operator presents it for disengagement. It does not observe the pressure flag, temperature band, relief state, inert latch or target verdict. Its outputs are the cooling revision snapshot for VesselState, the current/pinned status for VesselTelemetry and VesselTrip, the cooling component of the hold predicate, and the history that lets VesselTrip detect a post-target cooling change even if later reversed. Independent checks are a pinned-revision readback, the history’s `mutated` flag, and the unchanged revision/state after a refusal. The member is necessary because no other desk owns `ENGAGED` or `FLOW_OK`; without it the pressure band cannot be lawfully lowered and the hold cannot be verified.

## 3. Entities

### CoolingLoop
One record per `(session_id, vessel_id)`; the only loop in scope is session `CRB-2026-0720-RX2`, vessel `RX-2`.

| Field | Meaning and constraints |
|---|---|
| `session_id` | Fixed string `CRB-2026-0720-RX2`. |
| `vessel_id` | Fixed string `RX-2`. |
| `state` | Closed set `OFF` \| `ENGAGED`. Opening value `OFF` at `2026-07-20T14:00:00Z`. |
| `flow_health` | Closed set `FLOW_OK` \| `FLOW_DEGRADED`; **null or omitted while `OFF`**; non-null while `ENGAGED`. It is a discrete proof state, not a rate or engineering unit. Only `FLOW_OK` satisfies the cooling component of the hold. |
| `revision` | Opaque, immutable per-desk revision reference. Increments exactly once per accepted controlled-state change (engage, disengage, flow-health change). It does not change on refusals, no-ops or read-only calls. Old revisions remain resolvable. |
| `sequence` | Per-desk append-only audit sequence. Advances for every history entry, including refusals and no-ops. Distinct from `revision`; it orders evidence, not controlled-state versions. |
| `engaged_at` | Nullable timestamp. Set on successful engagement; cleared or retained as “current engagement start” only according to Draft’s local record layout. Opening value null. History preserves prior values. |
| `last_changed_at` | Timestamp of the last accepted controlled-state change. Opening value `2026-07-20T14:00:00Z`. |
| `relieves_pressure` | Optional derived read-only boolean: true only when `state == ENGAGED && flow_health == FLOW_OK`. It explains the causal precondition; it is not a pressure measurement and not the target verdict. |
| last presented interlock evidence | Local audit metadata only; the loop does not own the interlock. Used to reject a presented interlock revision older than the latest one the desk has recorded. |

### CoolingHistoryEntry
Append-only, immutable. A history entry is created for every accepted action and every refused/no-op action. Refusal entries grow the audit history but do not mutate controlled cooling state or `revision`.

| Field | Meaning and constraints |
|---|---|
| `sequence` | Stable, monotonically increasing audit order. |
| `occurred_at` | Timestamp supplied as the request’s current time; at or after opening and non-decreasing relative to previous entries. No invented clock skew. |
| `action` | Local closed set; representative values: `OPENING`, `ENGAGE`, `DISENGAGE`, `FLOW_READING`. |
| `outcome` | `ACCEPTED` \| `REFUSED`; Draft may add a distinct no-op outcome if it documents it. |
| `mutated` | Boolean. True only when `state` or `flow_health` changed and `revision` advanced. False for refusals and no-ops. VesselTrip must use this to distinguish a refused attempt from a post-target change. |
| `revision_before`, `revision_after` | Revision references; equal when `mutated` is false. |
| `from_state`, `to_state` | `OFF`/`ENGAGED`; equal for non-mutating entries. |
| `from_flow_health`, `to_flow_health` | `FLOW_OK`/`FLOW_DEGRADED`, nullable when `OFF`; equal for non-mutating entries. |
| `requested_by` | Operator identity, e.g. `Ilse Brandt`; opening fixture may use a bench-fixture label. |
| `peer_evidence` | Nullable. For disengagement, records the presented `interlock_status` and `interlock_revision`. For a flow reading, records the reading reference and observation time. For engagement, no pressure or interlock evidence is required. |
| `reason_code`, `reason_text` | Present for refusals/no-ops; English explanation of the missing condition. |
| `source` | Local provenance, e.g. `BENCH_FLOW_SWITCH` for a recorded flow proof, `OPERATOR` for engage/disengage. |

### CoolingRevisionReference
A value object, not a separate table. It must pin at least `{session_id, vessel_id, revision, state, flow_health}` so VesselState can compute its deterministic step from the pinned cooling fact without reading this desk’s store. Draft may make it a self-describing token or a structured object. `flow_health` is null only when `state` is `OFF`; consumers must treat `OFF` as not relieving. Old revisions remain readable through the pinned-status capability.

### Relationships
One `CoolingLoop` has many `CoolingHistoryEntry` records. Each accepted revision maps to the history entry that caused it; the opening revision maps to the seeded opening entry. A revision reference is cited by VesselState steps, VesselTelemetry samples and VesselTrip predicate evidence. The loop owns only cooling state and flow health; interlock status/revision are peer-owned evidence, not authoritative cooling state.

## 4. Tools
Local names, argument names and response envelopes are Draft’s. Five focused capabilities are sufficient; do not add a separate permissions tool, a separate revision-lookup alias, a reset alias or a combined engage-and-step shortcut.

| Capability | Required semantic inputs / evidence | Preconditions, effects and constraints | Refusals / no-ops |
|---|---|---|---|
| **Engage cooling loop** (local label e.g. `engage_cooling`) | `session_id`, `vessel_id`, `requested_by`, `current_time`; deterministic flow-health source (Draft may default a healthy bench to `FLOW_OK` or require a bench flow-proving reading/reference) | Allowed only from `OFF`. **No pressure-flag precondition and no interlock precondition**: engagement is protective and is allowed even when the peer pressure flag is `HIGH` or the interlock is `LATCHED`. On success: `state = ENGAGED`, `flow_health` set to the deterministic proof value, one new `revision`, one accepted history entry, response returns the new snapshot/revision. Optional pressure-flag evidence may be recorded for audit but must never gate. | If already `ENGAGED`: idempotent readback or `ALREADY_ENGAGED` refusal; no new revision and no flow-health change. Wrong session/vessel or out-of-order time refused. A refusal appends an audit entry with `mutated=false` and does not change controlled state. |
| **Disengage cooling loop** (e.g. `disengage_cooling`) | `session_id`, `vessel_id`, presented `interlock_status` (`CLEAR`/`LATCHED`), presented `interlock_revision`, `requested_by`, `current_time`, optional reason | Allowed only from `ENGAGED` and only with current presented interlock `CLEAR`. On success: `state = OFF`, `flow_health = null`, new `revision`, accepted history entry recording the peer interlock status/revision it was admitted against. The desk does not query VesselTrip; it records the operator’s current evidence. A presented interlock revision older than the latest one already recorded is stale evidence and is refused. | `interlock_status=LATCHED` → `INTERLOCK_LATCHED`; state `OFF` → `NOT_ENGAGED`; missing/older interlock evidence → stale/missing-evidence refusal. All refusals leave state, flow health and revision unchanged and append a non-mutating history entry. |
| **Record flow-health reading** (e.g. `record_flow_reading`) | `session_id`, `vessel_id`, `flow_health` (`FLOW_OK`/`FLOW_DEGRADED`), stable `reading_reference`, `observed_at`/`current_time`, `requested_by` | Allowed only while `ENGAGED`. This is the recommended simulator adaptation for the bench flow switch/proof-of-flow: it records an observed discrete health value, not an arbitrary equipment command. If health changes, one new `revision` and an accepted history entry; if health is unchanged, no-op with no new revision. `FLOW_DEGRADED` does not relieve pressure; `FLOW_OK` is the cooling condition that permits VesselState to lower the band. A later `FLOW_OK` reading is the normal restoration path and does not require disengagement. | While `OFF` → `FLOW_READING_REQUIRES_ENGAGED_LOOP`; invalid code, wrong scope or out-of-order time refused. Refusals do not change state/revision and append a non-mutating entry. |
| **Read cooling status / pinned revision** (e.g. `get_cooling_status`) | `session_id`, `vessel_id`; optional `revision`; optional current interlock evidence for permission display | Read-only. Returns the current loop snapshot, or the exact immutable snapshot pinned by the supplied revision: `state`, `flow_health` (null when `OFF`), `revision`, current/latest `sequence`, `engaged_at`, `last_changed_at`, dynamic permissions and derived `relieves_pressure`. Pinned-revision readback is what lets Telemetry/VesselTrip compare a sample’s echoed cooling flags with its cited revision. | Unknown/malformed revision or wrong scope refused; no mutation, no revision/sequence advance. |
| **List cooling history** (e.g. `get_cooling_history`) | `session_id`, `vessel_id`; optional sequence cursor/since, limit | Read-only. Returns append-only entries ordered by `sequence`, including accepted changes and refused attempts, with `mutated`, revision before/after, from/to values, peer evidence and reason codes. A stable sequence cursor supports post-target audit; pagination is Draft-owned. | Wrong scope or invalid cursor refused; no mutation, no revision/sequence advance. |

The desk does not add `undo`, `reset_history`, `reset_loop`, `engage_and_step`, `disengage_and_clear_interlock` or a separate `get_permissions` alias. Corrections are new accepted actions with new revisions; the original entries remain.

## 5. State & Rules

1. **Scope and opening.** There is exactly one cooling loop for session `CRB-2026-0720-RX2` and vessel `RX-2`. Seed it at `2026-07-20T14:00:00Z` as `state=OFF`, `flow_health=null/omitted`, an initial local revision/sequence, `engaged_at=null`, `last_changed_at=2026-07-20T14:00:00Z`, and an `OPENING` history entry. The opening entry is fixture evidence, not an operator mutation and not a post-target change. Every tool requires both shared identifiers and rejects a mismatched session or vessel.

2. **Engagement is protective and broadly permitted.** Engagement transitions only from `OFF`. It has **no pressure-flag precondition** and **no interlock precondition**; it must succeed when the peer pressure flag is `HIGH` and when the interlock is `LATCHED`, because cooling is protective. It does not require the inert latch, the inlet position or any peer reference. On success it sets `ENGAGED` with a deterministic flow-health value and issues one new revision. A healthy bench may default to `FLOW_OK`; Draft may instead require a bench flow-proving reading, but it must not randomize the result. Repeated engagement when already `ENGAGED` is a no-op or an explained refusal and must not create a new revision.

3. **Disengagement is inhibited by the interlock.** Disengagement transitions only from `ENGAGED`. It requires the operator to present the current interlock status and revision read from VesselTrip. If the presented status is `LATCHED`, refuse with `INTERLOCK_LATCHED`; if the loop is `OFF`, refuse with `NOT_ENGAGED`; if the evidence is missing or older than the latest interlock revision this desk has recorded, refuse as stale/missing evidence. On success set `OFF`, clear `flow_health` to null, issue one new revision, and record the exact peer interlock status/revision admitted against. The desk never independently queries VesselTrip, and a refusal never changes loop state or revision.

4. **Flow health is a discrete, owned proof state.** `flow_health` exists only while `ENGAGED`. A recorded reading of `FLOW_DEGRADED` keeps the loop engaged but does not relieve pressure; VesselState must not lower the band from that revision. A recorded reading of `FLOW_OK` is the only cooling value that permits the pressure band to fall. `FLOW_OK` can be restored by a new reading without disengaging, which is the normal recovery from degradation and remains available while the interlock is latched. Reading while `OFF` is refused because an idle loop cannot prove flow. A reading equal to current health is a no-op and does not advance the revision.

5. **Revision and sequence semantics.** `revision` is the controlled-state version and is immutable; `sequence` is audit order and advances for every entry, including refusals. Only accepted changes to `state` or `flow_health` advance `revision`. Old revisions remain readable and must return the exact pinned `state`/`flow_health` even after later changes. VesselState must use the pinned values carried by the cooling revision, not the latest loop state, so replaying the same inlet event plus the same cooling revision reproduces the same transition. A bare opaque revision that forces a hidden cross-desk read is not acceptable; the revision must be self-describing or accompanied by its pinned values.

6. **History, post-target detection and correction.** History is append-only and immutable. Accepted changes appear with `mutated=true` and a new revision; refusals/no-ops appear with `mutated=false` and unchanged revision. An engage → disengage → engage sequence, or a `FLOW_OK` → `FLOW_DEGRADED` → `FLOW_OK` sequence, leaves every entry visible even though the final state may match the target. VesselTrip uses the cooling history and revision high-water mark after the freeze to detect any accepted cooling change; it must not treat a non-mutating refusal as a violation. The cooling desk does not block post-target actions: if it prevented them, the required post-target violation evidence could not arise. Corrections are new actions, never edits or deletions. A mistaken engagement is corrected by disengagement when permitted; a mistaken flow reading is corrected by a new reading; both original entries remain.

7. **Dynamic permissions.** Permissions are evaluated at action time and exposed read-only in status. Engagement is allowed iff the loop is `OFF`, regardless of pressure or interlock. Disengagement is allowed iff the loop is `ENGAGED` and current interlock evidence is `CLEAR`; it is denied for `LATCHED`, for `OFF`, or when current interlock evidence is absent. Flow recording is allowed iff the loop is `ENGAGED`; it is denied when `OFF`. When status is read without interlock evidence, report the disengage permission as requiring current interlock evidence rather than claiming it is allowed. A target freeze is not a cooling permission input; the cooling desk continues to permit actions and records them, while VesselTrip owns the violation verdict.

8. **Time.** The default `current_time` is exactly `2026-07-20T14:00:00Z`; the opening fixture uses that instant. Recorded action times must be at or after opening and non-decreasing relative to the last history entry. Equal timestamps are allowed. A request whose time is earlier than the last recorded entry is refused with `TIME_OUT_OF_ORDER` and no controlled-state mutation. Do not invent clock skew, future-event tolerance or automatic clock advancement; use the supplied current time as the event time.

9. **Refusal and independent verification.** A refused transition names the missing condition in English and by local reason code, leaves `state`, `flow_health`, `engaged_at`, `last_changed_at` and `revision` unchanged, and appends a non-mutating audit entry. Wrong session/vessel, unknown revision, malformed flow code, stale interlock evidence, disengagement while `OFF`, flow reading while `OFF`, and out-of-order time are all refusals. Read-only status and history calls never append history, never advance `sequence` and never advance `revision`; re-reading cannot disturb a frozen target or hide a post-target change. After a refusal, an independent check can confirm the same state/revision and a new `mutated=false` history entry.

10. **Failure and recovery.** A plausible failure is `FLOW_DEGRADED` after engagement: the loop remains `ENGAGED`, but VesselState cannot lower the pressure band and the hold fails on flow health. Recovery is a new `FLOW_OK` reading with a new revision, followed by a VesselState step using that revision; if the interlock is `LATCHED`, disengagement is refused and the loop stays available for recovery. A second failure is an attempted disengagement under `LATCHED` interlock: it is refused with no mutation; recovery is to clear the interlock in VesselTrip, re-read current `CLEAR` evidence, and retry if disengagement is actually wanted. The cooling history shows the degradation and restoration, or the refused attempt, so the recovery is auditable.

**Brief conflict to resolve in VesselState, not VesselCooling.** The supplied workflow says the first cooling-`OFF` step raises the pressure band one step from opening `NOMINAL`, which under the shared `NOMINAL/ELEVATED/HIGH` set reaches `ELEVATED`; Step 5’s relief reset and the late-cooling scenario say the first step returns `HIGH` with relief `OPEN`. VesselCooling’s contract is unaffected because it only supplies the cooling revision. VesselState Draft must make the band-transition table coherent—for example, require two cooling-`OFF` steps to reach `HIGH`, or define an explicit one-step `NOMINAL`→`HIGH` transition—without weakening the rule that only `ENGAGED` + `FLOW_OK` lowers the band. Do not use this inconsistency to relax the hold predicate or the cooling rule.

## 6. Reference Data

### Shared closed code sets used by this desk
| Code set | Values | Use |
|---|---|---|
| Cooling state | `OFF`, `ENGAGED` | Owned by VesselCooling. Opening `OFF`. |
| Flow health | `FLOW_OK`, `FLOW_DEGRADED` | Owned by VesselCooling; null/omitted when `OFF`. Only `FLOW_OK` satisfies the cooling component of the hold. |
| Interlock status | `CLEAR`, `LATCHED` | Peer-owned by VesselTrip; presented by the operator for disengagement. `LATCHED` refuses disengagement. |
| Session | `CRB-2026-0720-RX2` | Fixed shared identifier. |
| Vessel | `RX-2` | Fixed shared identifier. |

### Opening fixture
| Field | Opening value |
|---|---|
| `session_id` | `CRB-2026-0720-RX2` |
| `vessel_id` | `RX-2` |
| `state` | `OFF` |
| `flow_health` | `null`/omitted |
| `revision` | One stable local initial revision reference |
| `sequence` | One stable opening history sequence |
| `engaged_at` | `null` |
| `last_changed_at` | `2026-07-20T14:00:00Z` |
| history | One `OPENING` entry at `2026-07-20T14:00:00Z` |

### Representative local reason codes
These are simulator-local examples; Draft may close the set, but must not present them as vendor codes.

| Reason code | Condition |
|---|---|
| `INTERLOCK_LATCHED` | Disengagement requested with presented interlock `LATCHED`. |
| `NOT_ENGAGED` | Disengagement requested while loop is `OFF`. |
| `ALREADY_ENGAGED` | Engagement requested while loop is `ENGAGED` if Draft chooses refusal rather than idempotent readback. |
| `FLOW_READING_REQUIRES_ENGAGED_LOOP` | Flow reading requested while loop is `OFF`. |
| `STALE_INTERLOCK_EVIDENCE` | Presented interlock revision is older than the latest one recorded by this desk. |
| `SESSION_SCOPE_MISMATCH` / `VESSEL_SCOPE_MISMATCH` | Request uses the wrong shared identifier. |
| `TIME_OUT_OF_ORDER` | Request time is earlier than the last recorded entry. |

No currency, materials, engineering units or operating parameters are needed. Flow health is a discrete proof state, not a rate. The peer pressure flag, relief path, inert latch and temperature bands are not cooling lookup data and must not be used as cooling preconditions. Engagement needs only the shared identifiers and a deterministic flow-health source; disengagement needs current peer interlock evidence; flow recording needs `ENGAGED`; VesselState, Telemetry and Trip need the cooling revision and status; VesselTrip also needs the history.

## 7. Response Examples
No verified source response exists. ChemReactorBench is fictional and has no public OpenAPI/Swagger, SDK, vendor documentation or usage example defining a cooling-loop envelope; this report therefore does not supply fabricated vendor JSON, pagination structures or error bodies. The established semantic fields that any Draft response must preserve are in **Entities** (`state`, `flow_health` including its null-when-`OFF` rule, `revision`, `sequence`, timestamps, permissions, derived `relieves_pressure`) and **State & Rules** (`mutated`, revision before/after, peer interlock evidence, refusal reasons and no-mutation behavior). Draft owns the local JSON, list cursor/pagination and error envelope. Do not present a local response as source-verified.