## 1. Direction

**WarehouseRobotSim** — the authoritative single-robot runtime for the fresh `WarehouseRobotics` ecosystem (no prior sketch exists; catalogue checked). It fills the gap "nothing in the catalogue models the mobile executor of a plan": the clock, pose, battery, load, map revision, scheduled closure and accepted-action trace that a planner must read and a verifier must replay.

## 2. Overview

The operator is the shift automation operator at Ridgeway Annex (Harborline Retail fulfilment, UTC). Two connected workflows are in scope: (a) **execute** — read Unit 14's versioned observation, apply `pickup`/`move`/`drop` one at a time from a caller-supplied route version bound to a map revision, let the deterministic tick-3 closure of A3 take effect at the tick it is scheduled for, and get typed refusals with zero mutation for stale or blocked steps; (b) **evidence** — export an initial-state basis plus the append-only trace of accepted actions so an independent verifier can replay adjacency, occupancy-by-tick-and-revision, energy, pickup-before-drop and final delivery. A pure `preview` capability lets the operator validate a step without mutating.

Source basis and limitation: **no vendor product or public HTTP API specification governs this contract.** The member is a simulator, so its tool surface is a simulator-local adaptation. Design behaviour is grounded in documented open-source environments — Farama's MiniGrid, in particular `DynamicObstaclesEnv` (observe → act → observe feedback loop, blocked forward moves as silent no-ops, seeded determinism, partial observability vs. full grid encoding), and ALFWorld/ALFRED (high-level `take … from` / `put … in` semantics with precondition-checked pickup and placement and no state change on invalid input). Business semantics for order-version monotonicity and battery-as-percentage are corroborated by the VDA 5050 AGV/AMR interface standard, used here as domain evidence only — the simulator is **not** VDA 5050-conformant and must not be described as such. MiniGrid's randomised obstacle motion is deliberately *replaced* by one deterministic, scheduled, observable closure; that substitution is the member's distinguishing behaviour, not a source fact.

Exclusions: no fleet/master-control, no other member, no accounts/roles/admin, no network, no wall-clock advance except through accepted actions, no cryptographic signing (integrity is version binding only).

## 3. Entities

**Robot unit (`Unit 14`)** — the single authoritative runtime record; offline; payload limit 10 kg (integer grams or kg decimal, fixed once).
- `tick` (int, starts 0; advances only on an accepted robot action).
- `pose` (cell key `(x, y)`, 0 ≤ x ≤ 5, 0 ≤ y ≤ 3; opening `(0,0)` = P1).
- `load` (null = empty, or a payload reference object `{tote_id, order_id, mass_kg}`; opening null).
- `battery` (int percentage points; opening 42; never negative; reserve 15 is a configured threshold).
- `map_revision` (int; opening 7; becomes 8 at tick 3 per the scheduled closure).
- `observation_version` (int; opening 118; monotonic; increments once per accepted state change, including a closure activation and a legitimate dispatch cancellation).
- `action_trace_version` (int; monotonic; increments once per appended trace entry).
- Configured unit traits echoed in observations so downstream tools never guess them: grid dimensions 6 × 4, four-neighbour moves, per-rule energy constants, reserve 15%, case identity (order 8842 / tote T-208, mass 3.2 kg), payload limit 10 kg, shift window 2026-07-20T14:00:00Z–14:20:00Z.

**Geometric map cell** — immutable per fixture, `{cell_key, geometry_label ∈ {free, shelf, dock}, weight ∈ ℤ≥1, dock_id?}`. `dock` cells: `(0,0)`=P1, `(5,0)`=D2. `(3,0)`=A3 is geometrically `free` — this is the distinction that makes the closure observable rather than structural. Brief fixes "ordinary aisle weight 1, dock approach weight 2" but **does not say which cells are "dock approach"**, so per-cell `weight` must live on the map record and be echoed to planner and verifier rather than re-derived from a shared guess (unresolved brief detail; Draft fixes once — see §5).

**Runtime occupancy overlay / map revision** — `{map_revision, applies_from_tick, changes: [{cell_key, runtime_label ∈ {free, shelf, dock, closed}}]}`, plus the full current label per cell. Revision 7 (tick 0–2) = active occupancy, A3 open. Revision 8 (from tick 3) = A3 `closed`. Runtime labels never overwrite geometry: the observation carries both layers. Revision history (revision → first tick in force → cell changes) is part of the export so replay can reconstruct occupancy per tick.

**Scheduled closure event** — `{event_id, cell_key = A3, activation_tick = 3, status ∈ {scheduled, applied, cancelled}, resulting_map_revision = 8}`. Observable from tick 0 (this is what lets the operator see the closure *before* it happens); applies automatically when an accepted action brings `tick` to 3; may be cancelled by dispatch before activation (see §5).

**Payload / case** — `{tote_id = "T-208", order_id = 8842, mass_kg = 3.2, staged_at = P1, destination = D2, client = "Harborline Retail"}`. Staged at P1 at opening; identity is what `pickup` validates.

**Observation (versioned snapshot, pure read)** — `{observation_version, case identity, unit_id, tick, pose, load, battery, battery_reserve, map_revision, geometry (per-cell label + weight), runtime_occupancy (per-cell label, full grid), scheduled_events (incl. status and activation_tick), action_trace_version, config echo (energy rules, tick semantics, integrity mode)}`. This single record is the operand every other member consumes; the planner gets it verbatim, not field-by-field re-entry.

**Action request** — `{route_version, route_map_revision (the revision the route was planned against), step_index (optional lineage echo), expected_map_revision, expected_pose, expected_observation_version (optional), kind ∈ {pickup, move, drop}, destination (move only, cardinal neighbour), payload (pickup only: tote_id/order_id), and for drop the payload carried}`.

**Trace entry (append-only, robot-owned)** — `{sequence (1-based), tick_after, kind, from_pose, to_pose, pose_after, load_after, battery_after, map_revision_after, claimed_route_version, step_index}`. Only accepted actions appear; the tick-3 entry therefore carries `map_revision_after = 8` while its destination `(2,0)` is open under both revisions. `claimed_route_version` is explicitly a *caller claim* the robot echoes, not something it can authenticate (§5, integrity).

**Evidence export** — `{basis: {opening observation, geometry snapshot, revision history, scheduled-event rows, energy/tick rule constants, case identity}, trace: {trace_version, entries[]}, terminal observation, integrity: {mode: "version_binding", signature: null, limitations[]}}`. Basis + trace is what makes independent replay possible; it deliberately does not claim tamper-evidence.

## 4. Tools

Capabilities the operator needs (names/signatures/envelopes are Draft's; budget 4–6, five recommended):

1. **Read current observation** (pure). Returns the current versioned observation of Unit 14 with geometry, runtime occupancy, map revision, scheduled events, battery, load, trace version, config echo. Pure: never bumps any version. Optional input: an expected `observation_version` so a caller can detect that it is reading something other than what it assumed.
2. **Preview an action** (pure). Takes an action request (§3) and returns the decision that *would* be produced — `accepted` / `refused_stale_route` / `refused_blocked` plus a local `refusal_detail` and the projected post-state (pose, battery, load, tick, map revision) — while guaranteeing that tick, battery, pose, load, map revision, both versions and the trace are byte-identical afterwards. Required by the mandatory behaviour ("read/preview are pure").
3. **Apply one action** (mutating). Same request shape; on acceptance mutates exactly one tick, applies the scheduled event if the resulting tick is an activation tick, updates battery/load/pose, bumps `observation_version` and appends one trace entry (bumping `action_trace_version`), and returns the new observation plus the accepted step echo. On refusal returns a typed refusal with the *unchanged* authoritative versions so the caller can resync, and mutates nothing — no refusal log, no counter, no trace row (the shared workflow is explicit that the refusal is not in the successful-action trace; "nothing mutates" is best honoured by not writing at all).
4. **Export run evidence** (pure). Returns basis + trace + terminal observation + integrity mode (§3). This is the member → WarehouseTraceVerifier handoff; must use robot-returned values unchanged.
5. **Cancel the scheduled closure** (mutating, dispatch-side). Records status `cancelled` for the scheduled A3 event, requires `expected_map_revision` and the event still `scheduled` (tick < 3), bumps `observation_version`, does **not** advance tick, does **not** change `map_revision` (occupancy is unchanged, so no new revision is minted). This is the only way the shared workflow's documented "Alternate outcome" is reachable in an offline, single-environment world; it is a simulator-local construct because dispatch is not a caller (the shared robot action kinds remain `pickup`/`move`/`drop` only).

Deliberately omitted: telemetry/history getters beyond one observation read, map-editing endpoints, robot reset/recharge, multi-robot, and any endpoint whose only role is CRUD on trace entries or on the closure row.

## 5. State & Rules

**Tick semantics.** Tick is a monotone integer owned by the robot; it advances by exactly 1 per accepted `pickup`/`move`/`drop` and never otherwise. No wall-clock tolerance, no free-running clock, no "tick by time" tool. The brief fixes no tick↔clock mapping; keeping `current_time` at the supplied instant `2026-07-20T14:00:00Z` and exposing ticks as the authoritative counter is correct, and if Draft wants a human-readable time it may declare a fixed, documented duration (e.g. 1 tick = 60 s, so tick 3 = 14:03Z and tick 11 = 14:11Z, both inside the 14:00–14:20Z window). Simulator choice; must be echoed in the observation config.

**Scheduled closure activation.** The A3 event applies *within* the accepted action whose post-action tick equals 3 — i.e. the second accepted `move`, `(1,0) → (2,0)`, returns tick 3, `map_revision` 8, A3 `closed`. Consequences: the destination of that move is `(2,0)`, which is open under both revisions, so activation never retro-invalidates the accepted step; the trace entry records `map_revision_after = 8`; and the *next* action is validated under revision 8. (Modelling the entry into A3 as the tick-3 producer would be infeasible — it would require the forbidden cell to be open at arrival — so this ordering is the correct one.)

**Version binding of steps.** A route version and a map revision are different facts; a step is legal only under the revision it was planned against. Mismatch between the request's `route_map_revision` and the authoritative `map_revision`, or between `expected_map_revision` and the authoritative revision, or between `expected_pose` and the authoritative pose (i.e. the step was computed from a different state) is `refused_stale_route`. The demonstrated case is exactly this: at tick 3 the next step of route version 3 (bound to revision 7) is refused `refused_stale_route` even though A3 is also physically closed — so **staleness must be evaluated before occupancy**, otherwise the operator would see `refused_blocked` and the shared workflow's stated outcome would not be reproducible. Simulator choice, but it is required by the supplied workflow.

**Physical validation (after the version checks).** A `move` is accepted only if the destination is a cardinal neighbour of the current pose inside the 6 × 4 grid, the destination's runtime label is `free` or `dock` (never `shelf`, never `closed`), adjacency/occupancy are read from authoritative state rather than trusted from the request, and post-move battery remains ≥ the 15% reserve. Failure of any of these is `refused_blocked` with a local `refusal_detail` (e.g. `destination_closed`, `destination_occupied`, `not_cardinal_neighbour`, `off_grid`, `insufficient_battery`). The shared outcome vocabulary is closed (`accepted`, `refused_stale_route`, `refused_blocked`, `completed`), so finer reasons must ride in a separate field and must not be merged into it.

**Pickup/place validation.** `pickup` requires pose == P1 (a `dock` cell), `load` empty, payload mass 3.2 kg ≤ the 10 kg limit, and the supplied payload identity equal to the staged payload (T-208 / order 8842); mismatch → `refused_blocked` (`wrong_dock`, `already_loaded`, `payload_over_limit`, `payload_mismatch`). `drop` requires a non-empty load and pose == D2; a successful drop at D2 returns `completed` (the shared code distinct from plain `accepted`) with `load` null. Whether dropping at P1 or a non-destination dock is `accepted` (re-staging) or `refused_blocked` (`wrong_dock`) is a simulator choice — Draft should fix it once; the safe reading of "pick/place validate dock" plus the fixed P1→D2 task is that drop at D2 completes the order and a drop elsewhere does not.

**Energy.** Moves cost the weight of the entered cell times a declared per-unit rate in percentage points (proposed 1 pp per weighted unit); pickup/drop handling cost is 0 or a declared constant. The brief fixes the units (percentage points) and the 15% reserve but not the rate or the exact dock-approach cells, so the rate **and** the per-cell weights must be constants echoed in every observation and in the export basis, letting the verifier recompute expenditure without re-deriving a guess. Feasibility check to preserve: 9 accepted moves (2 on the opening leg, 7 on the detour) plus pickup and drop must leave delivery battery above 15% — with 1 pp per weighted unit and dock-approach cells costing 2, the run ends in the low twenties of percent, comfortably above reserve. Any Draft constants that put the detour below reserve would break the supplied workflow.

**Purity and no-mutation refusals.** Read and preview never change any field, including versions. A refusal by `apply one action` returns tick, pose, battery, load, `map_revision`, `observation_version` and `action_trace_version` unchanged, and appends nothing. This is the "unchanged trace" evidence the operator relies on.

**Determinism.** Same basis + same accepted action sequence ⇒ same states and same trace. No randomness, no seeds, no time-dependent decisions; this is a deliberate divergence from MiniGrid's per-step random obstacle motion.

**Correction coverage.** The trace is append-only: an accepted-but-undesired move cannot be edited or deleted. The recovery path is replanning from the current authoritative pose and revision (as the shared workflow does at tick 3), plus the dispatch cancellation of the not-yet-applied closure (tool 5) before tick 3. Wrong subject/reference/time inputs are caught before mutation: wrong payload identity, wrong dock, wrong expected pose/revision and out-of-window/never-scheduled events are refusals, so no known-wrong evidence is ever created and no "unsent" previewed step is ever present in the trace. Cancellation is only valid while the event is still `scheduled` and the expected revision matches; after activation it is `refused_stale_route` (the situation has moved on, and there is no accepted path to revision 7 with A3 closed).

**Integrity: version binding ≠ authentication.** Monotone `observation_version`, `map_revision` and `action_trace_version` behave like HTTP entity tags used with `If-Match`: they let a consumer detect that the thing it read is not the thing in force (optimistic concurrency), and nothing more — RFC 9110 §8.8.3 and §13.1.1. They do not prove who produced the record, and `claimed_route_version` in the trace is exactly the kind of caller-supplied field a version cannot protect. Tamper-evidence would require a signature (e.g. JWS, RFC 7515) over a canonical serialization; the export states `mode: "version_binding"`, `signature: null` and lists these limitations rather than implying authenticity. Draft must keep this framing instead of describing versions as proof of correctness.

**Domain corroboration (not this member's contract).** VDA 5050 (VDMA, "Interface for the communication between AGVs/AMRs and a master control", v2.x) treats an order as identified by `orderId` plus a monotonically increasing `orderUpdateId`, where a master update that does not advance the update id is not accepted for execution; it also reports `batteryState.batteryCharge` in percent and tracks per-action status values such as WAITING/RUNNING/FINISHED/FAILED with an `errors` array. That corroborates the separation of *route version* from *map version*, the percent battery unit, and "accepted vs. refused is a typed state transition" — but the sim's codes (`refused_stale_route`, `refused_blocked`, `completed`) and its revision-based binding are local, and the exact VDA 5050 rejection wording is not reproduced here (unverified detail).

## 6. Reference Data

Small, closed, and needed at start-up (per-cell weights are Draft's to fix, but the values must appear on the map record and in the export basis):

| Cell | Geometry label | Role | Weight |
|---|---|---|---|
| (0,0) | dock | P1 pickup dock, robot start | 1 (or 2 — unresolved, see below) |
| (1,0) | free | opening-route aisle | 1 — "dock approach" reading would make it 2 |
| (2,0) | free | aisle; holds pose at tick 3 | 1 |
| (3,0) | free (geometrically) / `closed` in runtime from tick 3 | A3 | 1 |
| (4,0) | free | opening-route aisle | 1 — "dock approach" reading would make it 2 |
| (5,0) | dock | D2 delivery dock | 1 (or 2) |
| (2,1),(2,2),(3,2),(3,1),(4,1) | free | detour cells of the alternate route | 1 |

The alternate route also implies `y` runs 0–3 and that those detour cells must be traversable `free`; the brief's third label `shelf` is admitted by the closed occupancy vocabulary but no opening fixture names a shelf cell, so Draft must place any shelf cells where neither the opening route nor the detour crosses them (representative: (0,2), (1,2), (4,3), (5,3)) — this is fixture choice, not a source fact, and must not be presented as a closed eligibility catalogue.

Closed shared vocabularies (use the full documented sets on every surface): action kinds `pickup`/`move`/`drop`; outcomes `accepted`/`refused_stale_route`/`refused_blocked`/`completed`; occupancy labels `free`/`shelf`/`dock`/`closed`. Units: distance in weighted grid units, battery in percentage points, reserve 15%.

Prerequisite state at `initial_time` 2026-07-20T14:00:00Z: robot at (0,0), load empty, battery 42, map revision 7, observation version 118, trace empty (trace version at its initial value), A3 runtime-open, closure event `scheduled` at tick 3 (→ revision 8), payload T-208 staged at P1 with order 8842 and mass 3.2 kg. Mutable peer-owned records do not exist here — the robot is the sole authority; the only "outside" arrivals are the caller's action requests and the dispatch cancellation, and both must come through tools 3/5 above rather than by editing state.

## 7. Response Examples

**Verified, but of the design-reference libraries, not of this member's wire.** WarehouseRobotSim's own JSON envelopes (observation/decision/export/pagination/error shapes) are simulator-local and unverified; Draft designs them from §3–§5.

MiniGrid (Farama Foundation; `minigrid` docs, Dynamic Obstacles page, and `minigrid/core/grid.py` / `minigrid/envs/dynamicobstacles.py`) — observation and step feedback the member's loop mirrors:

```python
obs = {"image": <uint8 ndarray, agent view>, "direction": 0, "mission": "get to the green goal square"}
obs, reward, terminated, truncated, info = env.step(action)   # 0 left, 1 right, 2 forward, ...
grid.encode().shape  # (width, height, 3): object/colour/state channels
```
Documented semantics worth preserving: `Direction.RIGHT.vec() == (1, 0)` (cardinal unit vectors; x grows right, y grows down); a forward move into a wall/blocking object leaves the agent in place and yields zero reward; the success reward is `1 - 0.9 * (step_count / max_steps)`; `DynamicObstaclesEnv` defaults to an 8 × 8 grid with four cross-shaped obstacles moving randomly each step (seeded, therefore reproducible), and partial observability (full layout only via the encoded grid). Exact obstacle count/type constants and the default action subset for that environment are not certain from memory and are not relied on.

ALFWorld (github.com/alfworld/alfworld; Shridhar et al., ALFWorld/ALFRED) — pickup/placement command feedback:

```
> take apple 1 from countertop 1     -> state changes only if the object is present and the hand is free
> put apple 1 in fridge 1            -> requires holding the object; receptacle must exist
> go to shelf 2                      -> invalid or precondition-failing commands return no-change feedback
env.get_admissible_commands          -> enumerated legal commands for the current state
```
Documented/precondition-checked semantics worth preserving: high-level `take … from <receptacle>` and `put … in/on <receptacle>` are validated against current state, and rejected commands leave the world unchanged. Exact feedback strings and the step return tuple for the current API version are not certain from memory.

VDA 5050 (VDMA, v2.x, business evidence only — not this member's contract):

```json
{"orderId": "…", "orderUpdateId": 4, "nodes": [/* nodeId, sequenceId, actions */],
 "edges": [/* startNodeId, endNodeId, maxSpeed, action */]}
{"orderId": "…", "orderUpdateId": 4, "lastNodeId": "…",
 "actionStates": [{"actionId": "…", "actionStatus": "RUNNING"}],
 "batteryState": {"batteryCharge": 42, "charging": false, "reach": 3100},
 "errors": []}
```
Used only to corroborate order-version monotonicity, percent battery and typed action outcomes; the simulator must not be described as VDA 5050-conformant, and the exact wording of the standard's rejection rule for non-advancing `orderUpdateId` remains unverified.

**Unresolved and handed to Draft:** (i) which cells carry the "dock approach weight 2" and whether dock cells themselves are weight 2 — fix per-cell `weight` on the map record and echo it; (ii) the battery rate per weighted unit and any pickup/drop handling cost, with the hard constraint that the seven-move detour plus the two-move opening leg leaves delivery battery above the 15% reserve; (iii) whether `drop` off D2 is accepted re-staging or `refused_blocked`; (iv) the tick↔clock presentation (recommend ticks authoritative, fixed documented duration if a clock is shown); (v) observation/decision/export JSON envelopes, `refusal_detail` vocabulary, and pagination — all local. No contract conflict was found between the supplied brief, the shared facts and the referenced sources; the only judgement call is modelling the dispatch cancellation as a local non-robot-action tool so the documented alternate outcome is reachable offline.