## 1. Direction

**RackPower** — a simulated rack-PDU console for Meridian Data Centers' Building B, row B12, where a power technician reads per-outlet draw and host power derivation for `B12-N04`, and can only drive an outlet `OFF` when the same host/case already carries a *completed, still-valid drain attestation* and a *`HELD` maintenance lock bound to that attestation*. It is the only member that owns outlet state, host derivation and the outlet event history, and the only source of the power-side facts RackGuard's health probe and target predicate consume.

## 2. Overview

The operator is **Tomas Reyer, power technician**, at the PDU console for the redundant feed pair of host `B12-N04` (`PDU-B12A-04`, `PDU-B12B-04`) under maintenance case `MC-2026-0720-B12N04`. Two connected workflows: (a) *interlock-gated power-down* — after upstream drain completion and lock claim, each `OFF` transition is accepted only after the console re-evaluates the interlocks and publishes the causal effect (new outlet state, host derivation `HOST_PARTIAL` → `HOST_OFF`, bumped change revision, event record); (b) *refusal and post-target detection* — every refused `OFF`/`ON` returns the single missing condition without touching outlet state, derivation or revision, and every accepted change after the host first reaches both-feeds-`OFF` under the case is permanently flagged so RackGuard can fail the case even if the change is later reversed. Read-only views of the neighbouring host `B12-N03`, of untouched outlets on the same PDUs, and of the full append-only history remain available throughout.

**Source grounding.** Outlet state, per-outlet current and PDU resource modeling are grounded in the DMTF **Redfish `PowerDistribution` schema** (resources `/redfish/v1/PowerEquipment/RackPDUs/{id}/Outlets/{id}`, outlet `PowerState` with the Redfish `PowerState` enum On/Off/PoweringOn/PoweringOff/Paused/Unknown, and sensor excerpts `CurrentAmps`/`PowerWatts`/`Voltage` carrying `Reading`, `ReadingUnits`, `ReadingType`) plus the DMTF **Redfish Specification (DSP0266)** for error payloads (`@Message.ExtendedInfo`) and asynchronous operation tasks. Outlet *command/status/current* object modeling also matches the long-standing APC **PowerNet MIB** rack-PDU outlet control and status groups. **There is no vendor or standards interlock semantics**: no Redfish schema, PDU firmware API or SNMP MIB in these documents defines "drain attestation", "maintenance lock", "expected offline" or a case verdict. Those are the ecosystem's simulator contract, not vendor behavior, and are labelled as such below. Two further vendor facts worth preserving as *shape* but not as exact protocol here: real PDU outlet writes are frequently asynchronous (`PoweringOff` transitional state) and some vendors expose outlet changes as tasks — the simulator collapses transitions to a single settled state (adaptation).

**Scope.** One PDU pair, one in-scope host, the couple of neighbouring outlets needed to prove non-interference, the mirrored upstream evidence needed by the interlock, and the append-only outlet event history. Excluded: outlet power-on sequencing delays, outlet grouping/branch breaker modeling, energy/kWh billing, SNMP or Redfish wire protocol emulation, any drain/lock/probe/verdict operation (owned by RackDrain and RackGuard).

## 3. Entities

### 3.1 PDU (reference, read-only)
`pdu_id` (closed set: `PDU-B12A`, `PDU-B12B`), `name`, `nominal_voltage_v` = 208 (two legs of the 208Y/120 system, single-phase L-L to the rack), site metadata (`Meridian Data Centers`, Ashburn, Building B, row B12). Redfish analogue: one `PowerDistribution` resource per rack PDU with `EquipmentType` `RackPDU`. Opening: both PDUs energized; `PDU-B12A` carries the A-side feeds, `PDU-B12B` the B-side feeds.

### 3.2 Outlet (source-grounded record; writable state)
Per Redfish `PowerDistribution.Outlet`: `outlet_id` (e.g. `PDU-B12A-04`), `pdu_id`, `name`/`label` (`"B12-N04 feed A"`), `power_state` (closed set **ON | OFF**), `power_enabled` (boolean; all simulated outlets `true`; present because the Redfish outlet model carries `PowerEnabled` separately from `PowerState`), `current_amps` (number, **amperes**, one decimal, sensor-style instantaneous reading; `0.0` when `OFF`), `nominal_voltage_v` = 208, `status` health/state (`OK`/`Enabled`), `host_id` mapping, `last_changed_at` (UTC ISO-8601 with `Z`, `null` at opening), and `change_revision` of the owning host (see 3.3).

Notes: the outlet→host/case association is **DCIM asset reference data, not a PDU fact** — a real PDU knows outlet number and label, not which server it feeds. Currents are point-in-time sensor readings, not five-minute aggregates (only *traffic* uses five-minute windows). Active watts and power factor are deliberately **not** modeled: the brief fixes amperes at 208 V only, so `VA = current × 208` may be derived (Redfish `SensorCurrentExcerpt.ApparentVA` shape) but wattage must not be invented.

Opening values (fixed by shared facts): `PDU-B12A-04` **ON, 6.4 A**; `PDU-B12B-04` **ON, 5.9 A**.

### 3.3 Host power record (derived, read-only)
`host_id` (`B12-N04`; reference neighbour `B12-N03`), `outlet_ids` (exactly two feeds, A and B), `derivation` (closed set **HOST_ON | HOST_PARTIAL | HOST_OFF**), `feeds` (per-outlet state + current), `combined_current_amps` (sum, informational), `power_revision` (integer, **0 at opening**, incremented by exactly 1 per *accepted* outlet transition; unchanged by rejections), `last_change_at` (UTC, `null` at opening), `terminal_off_at` (UTC instant the derivation first reached `HOST_OFF` under the active case; `null` at opening), `post_terminal_mutations` (integer count of accepted transitions recorded at or after `terminal_off_at`; 0 at opening), and an **interlock summary** (3.6). Derivation rule: both feeds `ON` → `HOST_ON`; exactly one `ON` → `HOST_PARTIAL`; both `OFF` → `HOST_OFF`. `HOST_PARTIAL` is a legitimate transient state during the workflow and is not an error.

This record's `derivation`, `power_revision` and `last_change_at` are the "causal side effects published for downstream health observation": RackGuard's probe reads them and must only accept a probe whose `power_revision`/timestamp is at or after the latest accepted outlet change.

### 3.4 Outlet event (append-only, both outcomes)
`event_id`, `at` (UTC), `case_id`, `host_id`, `outlet_id`, `requested_state` (`ON`|`OFF`), `outlet_state_before`, `outlet_state_after` (`null` when refused), `derivation_before`, `derivation_after` (`null` when refused), `power_revision_after`, `result` (**ACCEPTED | REJECTED**), `reason_code` (refusal reason, `null` when accepted), `actor` (`"Tomas Reyer"` / power technician), optional `note`, and `post_target` (boolean: true when the accepted change occurred at or after `terminal_off_at`). Rejected events carry `post_target: false` and a `state_unchanged` indicator; they never bump `power_revision` and never alter derivation or outlet state. No event may be edited or deleted; corrections are new events.

Opening: **empty** (no outlet has ever changed state at 2026-07-20T14:00:00Z).

### 3.5 Mirrored upstream evidence (peer-owned; RackPower keeps only a projection)
Two records, both keyed on shared identifiers, both read-only for their owner and **validated, never trusted as a boolean**:

- **Drain attestation reference** — `attestation_id` (RackDrain-issued), `host_id`, `case_id`, `endpoint_ids` (must equal the host's endpoint set `EP-B12N04-API`, `EP-B12N04-JOBS` in pool `POOL-B12`), `sampling_revision`, `drain_status` (**COMPLETE | DRAINING | RESTORED** — shared drain code set; `DRAINING`/`RESTORED` are present precisely so an incomplete or invalidated handoff is representable), `issued_at`, `status_changed_at`. Terminal rule: `RESTORED` is terminal for that `attestation_id`; it can never be flipped back to `COMPLETE`.
- **Maintenance lock reference** — `lock_id` (RackGuard-issued), `host_id`, `case_id`, `attestation_id` (the exact attestation the lock was claimed against), `lock_state` (**HELD | RELEASED | NONE**), `technician` (`"Ellis Bhandari"`), `window_start`/`window_end` (`2026-07-20T14:00:00Z` / `2026-07-20T18:00:00Z`, informational), `obtained_at`, `released_at` (`null` while `HELD`). `RELEASED` is terminal for that `lock_id`.

Opening: **neither record exists** — no drain attestation has ever been issued and no lock was ever claimed. A `NONE` lock state is a *read-derived* absence, not a stored row.

Adapter note (single-member build): because only RackPower is built, these two projections are entered by the operator from the upstream members' outputs through local registration operations (§4). The operations accept **identifiers and bindings only** — never a caller-asserted "interlock ok" flag — and RackPower re-derives validity itself from its persisted projection and its own host/case reference data. In the running ecosystem the same facts arrive from RackDrain's attestation read and RackGuard's lock read; the field meanings above are unchanged.

### 3.6 Interlock summary (view, not stored state)
Derived each read/transition: `case_id`, `host_id`, `drain_status` (mirrored), `drain_valid` (bool), `drain_reason` (`DRAIN_INCOMPLETE` / `ATTESTATION_INVALID` / null), `lock_state` (mirrored, default `NONE`), `lock_bound_attestation_id`, `lock_valid` (bool), `lock_reason` (`LOCK_MISSING` / `LOCK_RELEASED` / `ATTESTATION_INVALID` / null), `power_off_ready` (bool = drain_valid ∧ lock_valid), `blocking_reason` (the single highest-priority missing condition, §5.2), and `evidence_as_of` (latest evidence timestamp read).

### 3.7 Case reference (read-only slice owned by RackGuard)
`case_id` `MC-2026-0720-B12N04`, `host_id` `B12-N04`, `customer` (`Alderway Payments`, production node), `work` (`NIC riser replacement`), `window_start`/`window_end`, `timezone` (`America/New_York`, EDT UTC-4). RackPower never mutates or reports case **phase** or verdict — that is RackGuard's exclusive output.

## 4. Tools

Six focused operations are sufficient; names/signatures/envelopes are Draft's choice. Each refers to §3 records and §5 rules without restating them.

**Read-only (always safe, including after the terminal state and after any violation):**
1. **List/read outlets** — all outlets on `PDU-B12A`/`PDU-B12B` (or one outlet): `power_state`, `current_amps`, `nominal_voltage_v`, `power_enabled`, `status`, `host_id`, per-outlet `last_changed_at`, owning host `power_revision`. This is the "read live outlet state" surface the health probe needs, and the independent non-interference check (neighbouring host and untouched outlets).
2. **Read host power** — `derivation`, both feeds with state and draw, `power_revision`, `last_change_at`, `terminal_off_at`, `post_terminal_mutations`, and the full interlock summary (§3.6) with `blocking_reason`. Must be answerable at opening (derivation `HOST_ON`, revision 0, drain/lock absent, `power_off_ready: false`, `blocking_reason: LOCK_MISSING` — see §5.2 ordering).
3. **Read outlet event history** — append-only events (§3.4), filterable by host/outlet/case/result, newest-first or oldest-first; contains accepted transitions, their causal side effects, refusals with their missing condition, and post-target flags. This is the "mutation history" and the "even if later undone" evidence trail.

**Evidence registration (local stand-ins for reading peer members; bindings validated against RackPower's own reference data):**
4. **Register/refresh drain attestation reference** — inputs: `attestation_id`, `host_id`, `case_id`, `endpoint_ids`, `sampling_revision`, `drain_status`, `issued_at`. Validates endpoint set equals the host's endpoint set, host belongs to the case, `case_id` matches the host's active case. Refusals: `HOST_MISMATCH`, `CASE_REF_MISMATCH`. A later call with a higher `sampling_revision` supersedes the previous revision (history retained); a `RESTORED` status is accepted and terminal (§5.3); attempting to move a `RESTORED` attestation back to `COMPLETE` is refused (`ATTESTATION_INVALID`). No outlet state changes; `power_revision` unchanged.
5. **Register/refresh maintenance lock reference** — inputs: `lock_id`, `host_id`, `case_id`, `attestation_id`, `lock_state` (`HELD`|`RELEASED`), `technician`, `window_start`, `window_end`, `obtained_at`. `HELD` is accepted only if the named attestation is the current, `COMPLETE`, still-valid attestation for the same host and case; refusals: `HOST_MISMATCH`, `CASE_REF_MISMATCH`, `ATTESTATION_INVALID`, `LOCK_ALREADY_HELD` (another lock already `HELD` for the same host+case); a stale lock whose attestation was later invalidated reads as invalid without needing a call (§5.4). `RELEASED` is accepted for the currently `HELD` lock and is terminal for that `lock_id`; re-claiming requires a new `lock_id`. No outlet state changes.

**Interlock-gated mutation:**
6. **Set outlet state** — inputs: `outlet_id`, `target_state` (`ON`|`OFF`), `case_id`, `actor`, optional `note`. Carries **no** permission/lock/attestation parameter: the operation re-reads its own projection and reference data. `OFF` is accepted only when §5.1/§5.2 hold; on acceptance it writes the new outlet state, recomputes derivation, increments `power_revision`, stamps `last_changed_at`, appends an `ACCEPTED` event with before/after states and (when applicable) sets/flags `terminal_off_at`/`post_target`. On refusal it appends a `REJECTED` event with the single `reason_code` and returns that reason plus the current (unchanged) outlet state, derivation and revision, and the interlock summary explaining what is missing. A request whose `target_state` equals the outlet's current state is a **request-validation error** (nothing to do), distinct from an interlock refusal and not one of the shared reason codes. Transitions are settled synchronously (no `PoweringOff` transient; documented adaptation).

Operations deliberately omitted: per-outlet energy, outlet group/branch control, PDU-level mains reads, outlet power-on delays, any case-verdict or probe operation, and any "reset/cycle outlet" convenience action (it would be an unrequested second state change).

## 5. State & Rules

### 5.1 Power-off interlock (simulator contract, not vendor behavior)
An `OFF` transition on either feed of `B12-N04` is accepted only when **all** of the following hold at the moment of the call, re-evaluated inside the operation:
1. The outlet belongs to the case's host, and the request's `case_id` equals the case bound to that host (`MC-2026-0720-B12N04`).
2. A drain attestation reference exists for the same `host_id` and `case_id`, with `drain_status = COMPLETE` and not invalidated, and with `endpoint_ids` matching the host's endpoint set (a handoff naming only one endpoint, or an unknown endpoint, is not a valid attestation).
3. A maintenance lock reference exists for the same `host_id` and `case_id` with `lock_state = HELD`, and its `attestation_id` is that same still-valid attestation.

A **started but unfinished drain is insufficient** (`drain_status = DRAINING` → `DRAIN_INCOMPLETE`), and a **drain request with no completion never counts**. `ON` transitions carry no interlock requirement (there is no upstream gate for re-energizing in this contract), but they are recorded, and any accepted transition at or after `terminal_off_at` sets `post_target: true` and increments `post_terminal_mutations` — including a later compensating `OFF`. That flag is permanent: RackPower never clears it, so "undone" changes stay detectable.

### 5.2 Refusal code selection (deterministic, single reason)
Exactly one `reason_code` is returned, chosen in this order, so the operator sees the first unmet condition rather than a list:
`HOST_MISMATCH` (outlet not a feed of the named/known host, or request host differs) → `CASE_REF_MISMATCH` (case not the one bound to that host) → `DRAIN_INCOMPLETE` (no attestation at all, or status `DRAINING`) → `ATTESTATION_INVALID` (attestation `RESTORED`/invalidated, or the lock is bound to a different, non-valid attestation, or `RESTORED`-to-`COMPLETE` rewrite attempted) → `LOCK_MISSING` (no lock record for host+case) → `LOCK_RELEASED` (lock for host+case exists but is `RELEASED`). `LOCK_ALREADY_HELD` is used only by the lock-registration operation. `PROBE_STALE` and `POST_TARGET_MUTATION` are RackGuard-side reasons; RackPower never manufactures `PROBE_STALE` (it publishes `power_revision`/`last_change_at` for RackGuard to apply freshness) and labels post-target changes with its own `post_target` flag rather than declaring the case failed. **A refusal mutates nothing**: outlet `power_state`, derivation, `power_revision`, `last_change_at`, `terminal_off_at` are all untouched; only one `REJECTED` history row is appended.

### 5.3 Restore, invalidation and re-arming
When RackDrain restores service, the mirror is refreshed with `drain_status = RESTORED` (§4 op 4). From that instant: the attestation is invalid (`drain_valid: false`), the bound lock reads as invalid (`lock_valid: false`, reason `ATTESTATION_INVALID`) without any lock call, and the next `OFF` is refused with `ATTESTATION_INVALID` — even though the outlet is still `ON` and the lock row still says `HELD`. Recovery follows the ecosystem rule: the technician releases the stale lock (`RELEASED`, terminal for that `lock_id`), a **fresh** drain is completed and registered under a new `attestation_id` with a higher `sampling_revision`, a **new** `lock_id` is claimed against it, and only then do the two `OFF` transitions pass. The abandoned attempt's events remain in the history. If the restore arrives after both feeds are already `OFF`, RackPower records no new outlet event (nothing transitions) and simply reports `drain_valid: false` in host read; failing the case is RackGuard's decision — RackPower only supplies the flag.

### 5.4 Evidence freshness, correction and terminality
Evidence is time-stamped and read at call time (`evidence_as_of`); there is no caching and no optimistic assumption that an old `HELD` lock or old `COMPLETE` attestation is still valid. Correction rules: an evidence row is superseded only by a **new revision appended to the history**, never rewritten; `RESTORED` (attestation) and `RELEASED` (lock) are terminal for their identifier; therefore correcting a mis-typed identifier, wrong host or wrong case (`HOST_MISMATCH`, `CASE_REF_MISMATCH`, or a lock bound to an attestation that does not exist → `ATTESTATION_INVALID`) means registering the correct reference, and a mistaken *release* cannot be undone — a new lock must be claimed. There is no path where a corrected reference retroactively validates a refused transition: refused events stay refused, and outlet state can only change through a new accepted operation.

### 5.5 Terminal state for this member
The member's requested terminal state is `derivation = HOST_OFF` for `B12-N04` with both feeds `OFF` under `MC-2026-0720-B12N04` (first reached at `terminal_off_at`). Reaching it must not trigger any extra action: the second `OFF` acceptance stops there, and success must be reported as "terminal state reached" without a follow-up reset, probe or release. Anything accepted after that instant is a `post_target` mutation; reads and history remain fully available and side-effect free. RackPower exposes the evidence; the `PASS`/`FAILED` verdict is not its output. **Simulator choice:** the approved window (14:00–18:00Z) is carried from the lock as informational and does **not** gate outlet transitions, because the shared reason code set contains no window reason; if a window gate is required, a shared code must be added rather than invented locally (marked unresolved for Draft).

## 6. Reference Data

| Table | Entries (representative) | Why needed |
|---|---|---|
| PDU pair | `PDU-B12A` (name "Rack PDU B12A", 208 V), `PDU-B12B` | Grouping for outlet lists and non-interference reads |
| Outlet→host asset map | `PDU-B12A-04`/`PDU-B12B-04` → `B12-N04` (feeds A/B); `PDU-B12A-03`/`PDU-B12B-03` → `B12-N03` (neighbour); `PDU-B12A-01`, `PDU-B12A-02`, `PDU-B12B-01`, `PDU-B12B-02` → other tenants, untouched | Local DCIM reference (not a PDU fact); proves untouched outlets and the unaffected neighbour |
| Opening outlet state | A-04 **ON 6.4 A**, B-04 **ON 5.9 A** (fixed by shared facts); B-03 ON 5.1 A / 5.0 A, other outlets ON with small draws (local fixture) | Reproduces the shared opening instant exactly |
| Host power records | `B12-N04` (feeds A-04/B-04, `HOST_ON`, revision 0, `last_change_at: null`, `terminal_off_at: null`); `B12-N03` (`HOST_ON`, revision 0) | Host read and downstream probe freshness |
| Case slice | `MC-2026-0720-B12N04`, host `B12-N04`, Alderway Payments, NIC riser replacement, 2026-07-20T14:00:00Z–18:00:00Z, America/New_York | Binding validation for outlets, evidence and transitions |
| Host endpoint set | `EP-B12N04-API`, `EP-B12N04-JOBS` in `POOL-B12` | Validates that a registered attestation was bound to the full endpoint set (a one-endpoint handoff must not open the interlock) |
| Closed code sets | power `ON`/`OFF`; derivation `HOST_ON`/`HOST_PARTIAL`/`HOST_OFF`; drain `NOT_REQUESTED`/`DRAINING`/`COMPLETE`/`RESTORED`; lock `NONE`/`HELD`/`RELEASED`; refusal `DRAIN_INCOMPLETE`, `ATTESTATION_INVALID`, `LOCK_MISSING`, `LOCK_RELEASED`, `LOCK_ALREADY_HELD`, `HOST_MISMATCH`, `CASE_REF_MISMATCH` (plus RackGuard-owned `PROBE_STALE`, `POST_TARGET_MUTATION` referenced only for interpretation) | Enum values must match the ecosystem verbatim; `health` and `case phase` codes are consumed but not produced here |
| Actors / units | `Tomas Reyer` (power technician, this operator); `Rosa Lindqvist`, `Ellis Bhandari` appear only as recorded actors on evidence; amperes at 208 V; UTC timestamps; five-minute windows apply to traffic only | Actor attribution on events; no unit mixing |

Mutable peer-owned evidence (drain attestations, locks) legitimately arrives only through §4 ops 4–5 and only by identifier+binding; seeded absence at opening is the correct opening state, not an empty eligibility catalog.

## 7. Response Examples

Only the Redfish shapes below are source-grounded; every local list/envelope/pagination/error JSON shape is left to Draft. **No public specification defines this simulator's interlock, attestation, lock, derivation or violation semantics**, so no source example can be given for those payloads.

Redfish `PowerDistribution` outlet read (DMTF `PowerDistribution` schema; values illustrative, opening currents from the shared facts):

```json
{
  "@odata.id": "/redfish/v1/PowerEquipment/RackPDUs/PDU-B12A/Outlets/4",
  "@odata.type": "#PowerDistribution.v1_2_0.Outlet",
  "Id": "4",
  "Name": "Outlet 4",
  "PowerState": "On",
  "PowerEnabled": true,
  "Status": { "State": "Enabled", "Health": "OK" },
  "CurrentAmps": { "Reading": 6.4, "ReadingType": "Current", "ReadingUnits": "A", "ApparentVA": 1331 },
  "Voltage": { "Reading": 208, "ReadingType": "Voltage", "ReadingUnits": "V" }
}
```

Consequential details to preserve: `PowerState` is the Redfish `PowerState` enum (`On`,`Off`,`PoweringOn`,`PoweringOff`,`Paused`,`Unknown`) and is vendor-/version-dependent as to writability (Redfish models the writable path variously as `Outlet.PowerState` or a vendor action; unverified for any specific product, so the simulator's own operation is used); `CurrentAmps.Reading` is a numeric sensor reading whose `ReadingUnits` is `"A"`, and an off outlet is expected to report `0`/absent rather than a stale draw; sensors may be `null` where unsupported — the simulator must not fabricate a measurement channel it does not model (no watts/power factor).

Redfish error body (Redfish Specification DSP0266), the documented pattern a refusal should resemble; **no standard `MessageId` exists for a maintenance interlock**, so the shared refusal reason code carries the specific meaning:

```json
{
  "error": {
    "code": "Base.1.15.GeneralError",
    "message": "A general error has occurred. See ExtendedInfo for more information.",
    "@Message.ExtendedInfo": [
      {
        "@odata.type": "#Message.v1_1_2.Message",
        "MessageId": "Base.1.15.PropertyValueNotInList",
        "Message": "The value Off for the property PowerState is not in the list of acceptable values.",
        "Severity": "Warning",
        "Resolution": "Choose a value from the enumeration."
      }
    ]
  }
}
```

Transitional/async behavior: Redfish allows `202 Accepted` with a `Location` task monitor and `PoweringOff` as a documented transitional state; the simulator settles outlet writes synchronously and returns the settled state plus causal side effects, which is a documented adaptation, not Redfish behavior.

**Open items for Draft (evidence gaps, not permission to invent):** (a) exact local operation/response envelopes for registration, transitions and history; (b) whether an approved-window gate is added to power-off (needs a new shared reason code — currently deliberately absent); (c) how refusal records are represented when the shared reason set is exhausted (request-validation errors such as "target equals current state" must stay outside the shared code set); (d) whether evidence registration is exposed as two operations or one generic one, as long as it never accepts a caller-asserted permission boolean.