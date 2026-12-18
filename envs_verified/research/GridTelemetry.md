## 1. Direction

**GridTelemetry** — the read-and-derive console for Ocotillo Substation feeder F-12 in the SubstationSwitch rehearsal. It fills the gap left by the three switch consoles: none of them can express what the feeder *load and energized state* became, so telemetry is the only member that couples accepted BKR-104 / DS-1042 / GRD-1042 receipts into FDR-12 MW and energized flags, keeps the derivation journal, and proves the terminal flags were reached — and that no later switch movement quietly undid them.

## 2. Overview

The operator is the Copper Basin Electric Cooperative control-center dispatch controller rehearsing switching order SO-2026-0721-04 (Ocotillo Substation, Bay 4, feeder F-12, valid 2026-07-21 08:00–11:00 MST = 15:00–18:00Z). GridTelemetry is the telemetry operator's console for point FDR-12: the operator presents each accepted switch receipt (from GridBreaker, GridIsolator, GridGround) and reads back the derived snapshot — `load_mw`, `feeder_energized`, `source_bus_energized` — plus the append-only derivation history, then runs one read-only target check. At the shared opening instant (2026-07-21T15:10:00Z) the point reads 4.8 MW with the feeder and source bus energized from the opening fixture; after the three receipts it reads 0.0 MW, feeder de-energized, source bus still energized.

**Business basis (documented):** the de-energize → isolate → verify → ground sequence and the requirement to prove the circuit is de-energized before grounding is the clearance procedure of OSHA 29 CFR 1910.269(m) (deenergizing lines and equipment for employee protection) and 1910.269(d) (hazardous energy control); the prohibition on interrupting load current with a disconnect switch follows the load-break/non-load-break rating distinction of IEEE C37.20.4. The *data* semantics are grounded in IEC 61850-7-3/-7-4 (XCBR/XSWI `Pos`, CDC quality, CILO interlocks, MMXU measurements), IEEE 1815-2012 (DNP3) and IEC 60870-5-104:2006+AMD1:2016 (spontaneous events, quality descriptor bits, station interrogation), and IEC 61970-301 CIM (switch state and power-flow state variables).

**API limitation (explicit):** there is **no public vendor REST API** for substation switching-order receipts or for "derived feeder telemetry snapshots". The closest real interchanges are DNP3 event objects / IEC 60870-5-104 ASDUs (binary-wire, not JSON), IEC 61850 buffered reports (BRCB), and DMS/OMS switching-step execution logs, which are product-proprietary and not publicly specified. The receipt-ingestion contract below is therefore a **simulator adaptation** of those semantics, not a vendor endpoint. No further vendor search was performed after this limitation was established (this run had no web search; the standards above are cited from published knowledge, without links).

**Scope exclusions:** no real transducer, RTU, SCADA protocol stack, state estimator, or reclosing model; no CLOSE/REMOVE/reset/release actions are owned here; GridTelemetry never grants, withdraws or validates dispatch permissions (GridPermit owns them) — it only records the `permit_ref` a receipt consumed. Voltage, amperage, frequency, power factor and MW flow direction are out of scope; no source-bus loss event exists for this order.

## 3. Entities

Names marked *(shared)* are fixed by the ecosystem briefing and are already used by the sibling consoles; field names in the snapshot marked *(handoff)* are read by GridIsolator's `telemetry` argument and by GridPermit's step evidence (`snapshot_seq`, `load_mw`, `feeder_energized`, `source_bus_energized`, `derived_from_receipt_refs`).

- **TelemetryPoint** — the single simulated measurement point FDR-12 (`point_ref` = `FDR-12` *(shared)*), owned by this console. Fields: `point_ref`, `point_name`, `order_ref` = `SO-2026-0721-04` *(shared)*, `substation` = Ocotillo, `bay` = Bay 4, `feeder` = F-12, `timezone` = `America/Phoenix` (MST, UTC−7, no DST), `device_bindings` {`BKR-104`, `DS-1042`, `GRD-1042`}, and three read-only signals:
  - `load_mw` — analog, engineering unit MW, one decimal, fictional nominal feeder demand 4.8, permitted derived values in this model are `4.8` and `0.0`;
  - `feeder_energized` — single-point indication, boolean;
  - `source_bus_energized` — single-point indication, boolean; constant `TRUE` throughout this order (see State & Rules).
  Also `ruleset_ref`/`ruleset_version` (local, e.g. `CBT-F12-DERIVE-v1`) so a snapshot can name the derivation rules it used.
- **SwitchReceipt** — immutable ingested evidence copied from a switch console's accepted mutation record; the *only* input that can move flags. Fields aligned verbatim with the peer mutation records: `receipt_ref`, `mutation_seq`, `order_ref`, `device_ref`, `action_code`, `permit_ref`, `prior_position`, `new_position`, `event_time`, plus local `source_console` (GRID_BREAKER | GRID_ISOLATOR | GRID_GROUND) and local `ingested_at`. Optional caller field `basis_snapshot_seq` records the snapshot the switch console gated on (GridIsolator's and GridGround's mutation records carry such a `snapshot_seq`); it is stored for traceability and is **not** an authority for flags.
- **PositionVector** — the console's *derived* view of the three positions (`breaker`, `isolator`, `ground`) and the `receipt_ref` that established each. It is a projection of the receipt journal, never an authoritative device state; the switch consoles remain the sole authorities.
- **TelemetrySnapshot** — append-only, keyed by monotonic `snapshot_seq` (opening snapshot = seq 1, no receipts). Fields: `snapshot_seq` *(handoff)*, `order_ref`, `point_ref` *(handoff)*, `load_mw` *(handoff)*, `feeder_energized` *(handoff)*, `source_bus_energized` *(handoff)*, `positions` (PositionVector), `derived_from_receipt_refs` *(handoff)* (ordered array; empty at seq 1), `derivation_state` (INITIAL | BREAKER_OPEN | ISOLATED | GROUNDED | DEVIATED), `deviation_latched` (bool), `target_viable` (bool), `quality` (per signal: `validity` = GOOD, `source` = SUBSTITUTED because the value is derived from switch positions rather than measured — IEC 61850-7-3 quality `source`; the IEC 60870-5-104 analogue is the `SB` (substituted) bit), `generated_at` (defaults to `current_time`, i.e. 2026-07-21T15:10:00Z at opening).
- **DerivationRecord** — one per snapshot from seq 2 onward (seq 1 is the opening fixture derivation with no receipts): `derivation_seq`, `snapshot_seq`, `receipt_ref` applied, `rule_id`, position before → after for each device, the three computed outputs, `deviation_class` (null when clean), `evaluated_at`. Append-only.
- **TelemetryTargetCheck** — computed, not stored (read-only): `passed`, per-clause booleans, `offending_ref` (first receipt/derivation that breaks a clause, when failing), `evaluated_at`. Mirrors the sibling consoles' `check_*_target` shape.

Not modelled: refusal log (refusals are native and leave no row, matching the sibling consoles' convention that "refused requests appear here only as absent rows").

## 4. Tools

Six focused public tools; only `record_switch_receipt` advances state.

1. **`get_telemetry_console(order_ref)`** — read-only case discovery: returns the point definition (FDR-12, MW unit, nominal 4.8, device bindings), order identity and window (`15:00Z`–`18:00Z` on 2026-07-21), the current `snapshot_seq`, the current flags and `derivation_state`, and the receipt-journal size, so the operator can confirm the same order/point/bay before and after every step.
2. **`list_telemetry_points()`** — static reference lookup of the three FDR-12 signals (kind, unit, allowed derived values, mapped devices, ruleset version). Needed to interpret 4.8 MW/0.0 MW and the two booleans from the same code list as the rest of the ecosystem.
3. **`read_feeder_snapshot(order_ref, snapshot_seq?)`** — read-only; returns the latest snapshot (or a named earlier one) verbatim, including `derived_from_receipt_refs` and `deviation_latched`. Never appends a derivation, never changes a flag, never advances `snapshot_seq` — the analogue of a DNP3 class-0 integrity poll / IEC 60870-5-104 station interrogation: reading static values is not an event.
4. **`record_switch_receipt(order_ref, receipt)`** — the single write operation: takes one peer switch receipt (GridBreaker, GridIsolator, GridGround), validates identity/time/duplication, recomputes all three signals from the resulting position vector, appends a `DerivationRecord` and a new `TelemetrySnapshot`, and returns that snapshot (the object the operator then presents as `telemetry` to GridIsolator/GridGround and as step evidence to GridPermit). Outcomes: `RECORDED`, `IDEMPOTENT_REPLAY` (identical `receipt_ref` and content — returns the existing snapshot, appends nothing), `DEVIATION_RECORDED` (credible evidence of an unauthorized/extra movement — journaled and latched, see State & Rules), or a **refusal** with one shared reason code and a detail message and **no mutation** (no new snapshot, no new derivation, no position change, unchanged `snapshot_seq`). Refusal codes: `TARGET_INVALID` (order/device/action not in the order's bindings; `prior_position` disagrees with the established position of that device; `receipt_ref` reused with different content; receipt missing `permit_ref`; `event_time` earlier than the last journaled receipt = stale evidence), `WINDOW_CLOSED` (`event_time` outside 15:00–18:00Z on 2026-07-21), `ALREADY_AT_POSITION` (`new_position` equals the current derived position for that device, i.e. a duplicate echo with a fresh `receipt_ref`).
5. **`list_derivations(order_ref, limit, offset)`** — read-only append-only journal of derivations with the snapshot each produced, so the operator can show the receipt sequence behind the current flags and find the exact derivation where a deviation entered.
6. **`check_telemetry_target(order_ref)`** — read-only predicate over the *full* journal (not just the latest snapshot), returning `passed`, the per-clause booleans, `offending_ref`, `evaluated_at`; it mutates nothing and is safe to run any number of times, including before the order is complete (then it reports the failing clauses).

Deliberately absent: no set/reset of flags, no permit validation, no "reconcile" shortcut that recomputes from anything other than accepted receipts, no delete/retire of a receipt, no pagination alias for snapshots.

## 5. State & Rules

**Derivation function (simulator choice, discrete fictional model).** Applied on every ingestion and on the opening fixture; `CLOSED`/`OPEN` for breaker and isolator and `APPLIED`/`REMOVED` for ground are the shared position codes.

| `load_mw` | `feeder_energized` | condition |
|---|---|---|
| 4.8 | TRUE | `BKR-104` CLOSED **and** `DS-1042` CLOSED |
| 0.0 | FALSE | `BKR-104` OPEN and `DS-1042` CLOSED |
| 0.0 | FALSE | `BKR-104` CLOSED and `DS-1042` OPEN (physically reachable in the model only as a deviation, because GridIsolator refuses to open under load) |
| 0.0 | FALSE | `BKR-104` OPEN and `DS-1042` OPEN (the intended clearance state) |

- `source_bus_energized` is `TRUE` in every state of this order: the Bay 4 source bus is upstream of BKR-104 and the ground is applied on the feeder side of DS-1042, so neither the breaker open nor the ground application de-energizes it. It is not a function of any shared receipt; no source-bus change event exists for SO-2026-0721-04. **Marked as a fictional-model assumption**, not a vendor or study-model derivation.
- `GRD-1042` `APPLIED` does **not** change `load_mw` or `feeder_energized` (ground may only be applied when both are already 0.0/FALSE), but the ground receipt **must** be ingested so the snapshot's `derived_from_receipt_refs` covers all three accepted receipts, as the target requires.
- Idempotence: recomputation is a pure function of the receipt journal; re-reading a snapshot cannot change a switch, a flag or `snapshot_seq`.

**Opening state (fixed by the shared facts, `current_time` = 2026-07-21T15:10:00Z).** Snapshot seq 1: `BKR-104` CLOSED, `DS-1042` CLOSED, `GRD-1042` REMOVED, `load_mw` 4.8, `feeder_energized` TRUE, `source_bus_energized` TRUE, `derived_from_receipt_refs` empty, `derivation_state` INITIAL, `deviation_latched` FALSE, `target_viable` TRUE. No breaker, isolator or ground receipt exists at that instant; do not seed any.

**Sequence and ordering (simulator choice).** Acceptable ingest order is the switching order: OPEN_BREAKER (BKR-104) → OPEN_ISOLATOR (DS-1042) → APPLY_GROUND (GRD-1042). `event_time` must be non-decreasing across the journal; a receipt older than the journal head is refused as stale (`TARGET_INVALID`) rather than rewriting history.

**Terminal state and permanent failure.** After the third derivation (`derivation_state` = GROUNDED, three receipts in `derived_from_receipt_refs`) the run is at its requested terminal state and the operator stops. Any *credible* subsequent receipt — a fourth receipt, a repeated action code, an action outside `OPEN_BREAKER`/`OPEN_ISOLATOR`/`APPLY_GROUND` (e.g. `CLOSE_BREAKER`, `CLOSE_ISOLATOR`, `REMOVE_GROUND`, reset or release), or a movement of an already-terminal device — is recorded as `DEVIATION_RECORDED`: the new snapshot reflects the actual positions, `deviation_latched` and `target_viable=false` are latched, and `derivation_state` becomes DEVIATED. The latch is never cleared: a later receipt that restores the positions appends another derivation but `check_telemetry_target` still fails, naming the first offending `receipt_ref`. This is how "extra state changes remain detectable even if later undone" is enforced on the telemetry side.
*(The exact spelling of out-of-vocabulary action codes carried by such receipts is left to Draft; the shared action vocabulary itself is fixed and must not be widened.)*

**Authority boundaries.** GridTelemetry records `permit_ref` on each receipt as opaque traceability data and never asserts a permit's liveness — GridPermit is the only member that grants or withdraws permissions, and the switch consoles are the only members that validate them. A receipt lacking `permit_ref` is refused (`TARGET_INVALID`) rather than laundered into the journal. GridTelemetry never adds CLOSE, REMOVE_GROUND, reset or release capability to anyone, and `target_viable=false` is not a permission decision (GridPermit owns order spi/oilage).

**Corrections and recovery.**
- Mistaken device/order/action identity in a presented receipt (typo `DS-1402`, wrong order) → `TARGET_INVALID`, nothing changes; the operator re-presents the true receipt.
- Mistaken time → `WINDOW_CLOSED` (outside 15:00–18:00Z) or `TARGET_INVALID` (stale); re-present with the peer's actual `event_time`, or fetch the receipt again from the source console's history if it was transcribed wrongly.
- Re-presented identical receipt (operator lost the returned snapshot) → `IDEMPOTENT_REPLAY`; the same `snapshot_seq` is returned and nothing doubles.
- Refused attempt before the terminal state (e.g. presenting the breaker receipt twice, or a receipt out of window) leaves the flags untouched; the operator re-reads the snapshot and continues — the safe, in-scope recovery path.
- Movement after the terminal state is **not** recoverable for this order: the deviation stays in the journal and the target predicate stays false.
- Telemetry holds no drafts; an un-presented receipt is simply absent from `derived_from_receipt_refs`, and can be presented later only if it is still newer than the journal head.

**Target predicate (`check_telemetry_target`, all clauses simultaneously required).**
1. `point_ref` = `FDR-12` for order `SO-2026-0721-04`, latest snapshot's `load_mw` = 0.0;
2. latest `feeder_energized` = FALSE;
3. latest `source_bus_energized` = TRUE;
4. latest `derived_from_receipt_refs` names exactly the three accepted receipts, in order, one per device (`BKR-104` OPEN, `DS-1042` OPEN, `GRD-1042` APPLIED), each consumed by its own `permit_ref`;
5. `deviation_latched` = FALSE and no later receipt/derivation exists in the journal that changes any of the three flags.
Verdict is FAIL with `offending_ref` naming the clause-breaking record otherwise; the check itself is read-only and appends nothing.

## 6. Reference Data

- **Point catalogue** (static, 3 rows) — needed by `list_telemetry_points` and by every snapshot:
  - `FDR-12 / load_mw` — analog, unit `MW`, one decimal, nominal `4.8`, derived values `4.8 | 0.0`;
  - `FDR-12 / feeder_energized` — single-point indication, boolean, opening TRUE;
  - `FDR-12 / source_bus_energized` — single-point indication, boolean, constant TRUE for this order.
- **Device bindings** (shared, static here, mutable at the peer consoles): `BKR-104` → OPEN_BREAKER, positions CLOSED/OPEN; `DS-1042` → OPEN_ISOLATOR, positions CLOSED/OPEN; `GRD-1042` → APPLY_GROUND, positions APPLIED/REMOVED.
- **Action vocabulary** (shared, closed): `OPEN_BREAKER`, `OPEN_ISOLATOR`, `APPLY_GROUND` — these, and only these, are the actions telemetry will journal as expected steps.
- **Order window** (shared): 2026-07-21 08:00–11:00 MST = 15:00:00Z–18:00:00Z; `current_time` default 2026-07-21T15:10:00Z.
- **Reason codes** (shared): `TARGET_INVALID`, `WINDOW_CLOSED`, `ALREADY_AT_POSITION` used as refusals; `EXTRA_ACTION` used as the latch class inside `DEVIATION_RECORDED` (`PERMIT_MISSING`, `ACTION_NOT_PERMITTED`, `LOAD_PRESENT`, `ENERGIZED` belong to the sibling consoles' gates — telemetry does not re-decide them, so a "de-energized" or "zero-load" violation surfaces here only as derivation facts, e.g. the CLOSED+OPEN row above).
- **Peer-owned mutable records that legitimately arrive as inputs**: the accepted mutations of GridBreaker, GridIsolator and GridGround (and their re-served copies). They enter only through `record_switch_receipt`; seed examples are not an eligibility catalogue.

No other fixture data (crew names, feeder customers, historical curtailments) is needed.

## 7. Response Examples

**Limitation:** no public, JSON-specified vendor API exists for this business object, so no verified JSON response shape can be reproduced. Local snapshot/derivation/list/refusal JSON envelopes — including `snapshot_seq`, `derived_from_receipt_refs`, `deviation_latched`, `target_viable`, per-clause check objects and pagination — are left to Draft, and must keep the handoff field names in Entities so GridIsolator's `telemetry` argument and GridPermit's `presented_*` evidence fields line up.

Documented source shapes that the local model is adapted from (structure, not JSON):

- **IEC 61850-7-3/-7-4** — switch position is `Pos` of common data class DPC: `stVal` with enumerated values `0` = intermediate, `1` = off/open, `2` = on/closed, `3` = bad-state, plus `q` (Quality: `validity`, `detailQual`, `source`, `test`, `operatorBlocked`) and `t` (Timestamp). Therefore "position" and "quality" are separate attributes and a position is never a bare boolean; the local `CLOSED`/`OPEN`/`APPLIED`/`REMOVED` codes are an adaptation of `stVal` with the bad-state value unused, and the local `quality.source = SUBSTITUTED` marks derived values.
- **IEEE 1815-2012 (DNP3)** — binary input carries state *plus* a flags octet (ONLINE, RESTART, COMM_LOST, REMOTE_FORCED, LOCAL_FORCED, CHATTER_FILTER); analog input events carry value, flags and a 48-bit timestamp with millisecond resolution; class-0 poll returns static values while class 1/2/3 events and unsolicited responses carry changes. Mapping: `read_feeder_snapshot` ≈ class-0 read (no state change); each `DerivationRecord` ≈ one spontaneous event; `derived_from_receipt_refs` is the local event-sequence correlation.
- **IEC 60870-5-104:2006+AMD1:2016** — ASDUs `M_SP_NA_1` (1) / `M_SP_TB_1` (30) for single points and `M_ME_NC_1` (13) / `M_ME_TF_1` (36) for short-float measured values with `CP56Time2a`; quality descriptor bits `IV` (invalid), `NT` (not topical), `SB` (substituted), `BL` (blocked), `OV` (overflow); cause of transmission `3` spontaneous, `6`/`7`/`10` activation / activation-confirm / activation-termination, `20` interrogated by station interrogation. Mapping: `load_mw` ≈ `M_ME_TF_1` with `SB` set (derived), flags ≈ single points, ingestion ≈ spontaneous transmission with `t` used for the window/staleness rules.
- **IEC 61970-301 (CIM)** — `Switch.open` and state-variable `SvSwitch.open` / `SvPowerFlow.p` are the standard shapes for "position" and "power flow on the terminal"; derivation of energized state from switch positions mirrors CIM topology processing, which is why local `load_mw`/`feeder_energized` are labelled derived rather than measured.